import { useEffect, useRef, useState } from "react";
import { Badge, count, labelOf, type Tone } from "./dashboard-ui";
import "./tender-visibility.css";

const labels = {
  verify: "Verify Tender",
  verify_eligible: "Verify All Eligible Candidates",
  verify_all_eligible: "Verify All Eligible Candidates",
  verify_target_candidates: "Verify Target Candidates",
  verify_likely_active: "Verify Likely Active",
  verify_deadline_unknown: "Verify Deadline Unknown",
  verify_recently_discovered: "Verify Recently Discovered",
  retry_incomplete: "Retry Incomplete Verification",
  recheck_status: "Recheck Official Status",
  recheck_corrigenda: "Recheck Corrigenda",
  retry_failures: "Retry Eligible Failures",
  retry_eligible_failures: "Retry Eligible Failures",
  resume_incomplete: "Resume Incomplete Verification",
  verify_closest: "Verify Closest Candidates",
  reprocess_saved: "Reprocess Saved Documents",
  reprocess_saved_documents: "Reprocess Saved Documents",
  pause_verification: "Pause Verification",
  resume_verification: "Resume Verification",
  cancel_verification: "Cancel Active Jobs",
  reconcile_queue: "Reconcile Stranded Queue",
} as const;
type Action = keyof typeof labels;
const singleActions = ["verify", "recheck_status", "recheck_corrigenda"] as const;
const batchActions = [
  "verify_eligible",
  "verify_target_candidates",
  "verify_likely_active",
  "verify_deadline_unknown",
  "verify_recently_discovered",
  "retry_failures",
  "reprocess_saved",
  "resume_incomplete",
] as const;
const states = ["queued", "running", "complete", "partial", "blocked", "failed"] as const;
type State = (typeof states)[number];
const stageLabels = {
  document: "Original tender document",
  related: "Linked notice or amendment",
  bilaspur_listing: "AIIMS Bilaspur listing",
  rishikesh_listing: "AIIMS Rishikesh listing",
  hll_listing: "HLL Lifecare listing",
  chamba_submission: "Chamba submission window",
  gte_status: "GeM GTE status",
  ra_status: "GeM reverse-auction status",
  gem_cancellation: "GeM cancellation notice",
  gem_status: "GeM ongoing status and corrigenda",
} as const;
const classificationLabels = {
  automatically_retryable: "Automatically retryable",
  recoverable_saved: "Recoverable from saved",
  waiting_external: "Waiting external",
  human_action: "Human action",
  buyer_clarification: "Buyer clarification",
  final_disposition: "Final disposition",
} as const;
type ErrorClassification = keyof typeof classificationLabels;
const classificationTone: Record<ErrorClassification, Tone> = {
  automatically_retryable: "warn",
  recoverable_saved: "neutral",
  waiting_external: "warn",
  human_action: "warn",
  buyer_clarification: "warn",
  final_disposition: "ok",
};
const priorityLabels: Record<string, string> = {
  urgent: "P1 Urgent",
  potential_commercial: "P2 Commercial",
  unresolved: "P3 Unresolved",
  historical: "P4 Historical",
};
type StageState = State | "excluded" | "not_reached";
type Stage = { kind: keyof typeof stageLabels; state: StageState; code: string | null; detail: string };
type Job = {
  id: number; tender_id: string; action: Action; state: State; reason: string | null;
  error_code?: string | null;
  created_at: string; started_at?: string | null; finished_at?: string | null;
  steps?: Stage[]; steps_truncated?: boolean; lease_expired?: boolean;
  paused?: boolean; priority_tier?: number; priority_label?: string | null;
  error_classification?: ErrorClassification | null;
};
type QueueSummary = {
  pending: number;
  paused: number;
  eligible: number;
  running: number;
  completed: number;
  partial?: number;
  blocked?: number;
  failed: number;
  externally_blocked: number;
  human_review: number;
  buyer_clarification: number;
};
type Snapshot = {
  jobs: Job[];
  counts: Partial<Record<State, number>>;
  paused?: boolean;
  summary?: QueueSummary;
  error_classifications?: Partial<Record<ErrorClassification, number>>;
};
const recoveryLabels = {
  retryable_stage: "Eligible for an unfinished-stage retry",
  saved_original_needs_evidence: "Saved original with evidence gaps",
  requires_review: "Needs human review",
  needs_original: "Needs an official original",
  needs_official_status_or_amendment: "Needs status or amendment evidence",
  in_progress: "Queued or running",
  verified_active: "Verified active",
  outside_regions: "Confirmed outside target regions",
  closed_or_expired: "Closed, cancelled, withdrawn, or expired",
  excluded: "Excluded records",
} as const;
type RecoveryCounts = Partial<Record<keyof typeof recoveryLabels, number>>;
const statusTone: Record<State, Tone> = { queued: "neutral", running: "ok", complete: "ok", partial: "warn", blocked: "warn", failed: "bad" };
const stageTone: Record<StageState, Tone> = { ...statusTone, excluded: "warn", not_reached: "neutral" };
const timeFormat = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" });

function isPending(state: State) {
  return state === "queued" || state === "running";
}

async function jobResponse<T>(response: Response): Promise<T> {
  const body = await response.json().catch(() => null);
  if (!response.ok || !body) {
    throw new Error(typeof body?.detail === "string" ? body.detail : `The verification API returned HTTP ${response.status}.`);
  }
  return body as T;
}

function JobStages({ job }: { job: Job }) {
  if (!job.steps?.length) {
    if (!job.steps) return null;
    return <p>{isPending(job.state) ? "Stage results will appear as the worker starts checking sources." : "This job has no recorded stages."}</p>;
  }

  return <details>
    <summary>Verification stages ({job.steps.length}{job.steps_truncated ? "+" : ""})</summary>
    <dl>
      {job.steps.map((stage, index) => <div key={index}>
        <dt>{stageLabels[stage.kind] ?? labelOf(stage.kind)} <Badge tone={stageTone[stage.state]}>{labelOf(stage.state)}</Badge></dt>
        <dd><p>{stage.detail}{stage.code ? <> <code>{stage.code}</code></> : null}</p></dd>
      </div>)}
    </dl>
    {job.steps_truncated ? <p>Showing the first {job.steps.length} stages.</p> : null}
  </details>;
}

function RecoverySummary({ revision }: { revision: number }) {
  const [open, setOpen] = useState(false);
  const [counts, setCounts] = useState<RecoveryCounts | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    void fetch("/backend/verification/gaps", { cache: "no-store", signal: controller.signal })
      .then((response) => jobResponse<{ recovery_counts: RecoveryCounts }>(response))
      .then((report) => { setCounts(report.recovery_counts); setError(""); })
      .catch((failure) => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [open, revision]);
  return <details onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>Current verification work</summary>
    {error ? <p role="alert">{error}</p> : counts ? <>
      <p>Each stored record appears once. Job totals below include repeated attempts.</p>
      <dl className="verification-job-counts verification-recovery-grid">{Object.entries(recoveryLabels).map(([key, label]) =>
        <div key={key}><dt>{label}</dt><dd>{count(counts[key as keyof RecoveryCounts] ?? 0)}</dd></div>)}</dl>
    </> : <p role="status">Loading current verification work…</p>}
  </details>;
}

export function VerificationJobs({ tenderId, tenderLabels, onFinished }: {
  tenderId?: string; tenderLabels?: ReadonlyMap<string, string>; onFinished: () => void;
}) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [readError, setReadError] = useState("");
  const [message, setMessage] = useState<{ text: string; error?: boolean } | null>(null);
  const [busy, setBusy] = useState<Action | null>(null);
  const [revision, setRevision] = useState(0);
  const previousJobs = useRef<Map<number, State> | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: number;
    let request: AbortController;
    const parameters = new URLSearchParams({ limit: "50" });
    if (tenderId) parameters.set("tender_id", tenderId);

    async function load() {
      request = new AbortController();
      const timeout = window.setTimeout(() => request.abort(), 7500);
      let pollDelay = 15_000;
      try {
        const response = await fetch(`/backend/verification/jobs?${parameters}`, { cache: "no-store", signal: request.signal });
        const next = await jobResponse<Snapshot>(response);
        if (cancelled) return;
        const previous = previousJobs.current;
        previousJobs.current = new Map(next.jobs.map((job) => [job.id, job.state]));
        if (previous && next.jobs.some((job) => !isPending(job.state) && previous.get(job.id) !== job.state)) onFinished();
        setSnapshot(next);
        setReadError("");
        if ((next.counts.queued ?? 0) || (next.counts.running ?? 0)) pollDelay = 2500;
      } catch (error) {
        if (!cancelled) setReadError(error instanceof Error ? error.message : "Verification progress could not be loaded.");
      } finally {
        window.clearTimeout(timeout);
        if (!cancelled) timer = window.setTimeout(load, pollDelay);
      }
    }

    void load();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      request?.abort();
    };
  }, [tenderId, revision, onFinished]);

  async function enqueue(action: Action) {
    if (busy) return;
    setBusy(action);
    setMessage(null);
    try {
      const response = await fetch("/backend/verification/jobs", {
        method: "POST", headers: { "Content-Type": "application/json" }, signal: AbortSignal.timeout(15_000),
        body: JSON.stringify({ action, ...(action === "verify_closest" ? { limit: 20 } : {}), ...(tenderId ? { tender_id: tenderId } : {}) }),
      });
      const data = await jobResponse<{ queued: number; eligible: number; affected?: number; paused?: boolean }>(response);
      if (action === "pause_verification") {
        setMessage({ text: data.affected ? `Verification queue paused (${count(data.affected)} queued job(s) held).` : "Verification queue paused." });
      } else if (action === "resume_verification") {
        setMessage({ text: data.affected ? `Verification queue resumed (${count(data.affected)} job(s) ready).` : "Verification queue resumed." });
      } else if (action === "cancel_verification") {
        setMessage({ text: data.affected ? `Cancelled ${count(data.affected)} active verification job(s).` : "No queued or running verification jobs to cancel." });
      } else {
        const jobText = data.queued === 1 ? "job" : "jobs";
        setMessage({ text: data.queued ? `${count(data.queued)} verification ${jobText} queued.` : data.eligible ? "Eligible work is already queued or running." : "No records are eligible for this action." });
      }
      setRevision((value) => value + 1);
    } catch (error) {
      setMessage({ text: error instanceof Error ? error.message : "The verification request could not be recorded.", error: true });
    } finally {
      setBusy(null);
    }
  }

  const queuePaused = Boolean(snapshot?.paused);
  const activeCount = (snapshot?.counts.queued ?? 0) + (snapshot?.counts.running ?? 0);
  const summary = snapshot?.summary;
  const classificationEntries = snapshot?.error_classifications
    ? (Object.entries(classificationLabels) as [ErrorClassification, string][])
        .map(([key, label]) => [key, label, snapshot.error_classifications?.[key] ?? 0] as const)
        .filter(([, , value]) => value > 0)
    : [];

  return <div className="verification-jobs">
    <div className="verification-job-actions">
      {(tenderId ? singleActions : batchActions).map((action) => <button key={action}
        className={action === "verify_eligible" ? "button scan-primary" : "button"} type="button"
        disabled={Boolean(busy)} onClick={() => void enqueue(action)}>{busy === action ? "Queuing…" : labels[action]}</button>)}
      {!tenderId ? <a className="text-link" href="/backend/verification/gaps">Verification gap report</a> : null}
    </div>
    {!tenderId ? <div className="verification-control-bar" aria-label="Verification queue controls">
      <div className="verification-control-status">
        <span>Queue status</span>
        <Badge tone={queuePaused ? "warn" : (summary?.running ?? snapshot?.counts.running ?? 0) > 0 ? "ok" : "neutral"}>
          {queuePaused ? "Paused" : (summary?.running ?? snapshot?.counts.running ?? 0) > 0 ? "Running" : "Automatic"}
        </Badge>
      </div>
      <div className="verification-control-buttons">
        <button className="button" type="button" disabled={Boolean(busy) || queuePaused}
          onClick={() => void enqueue("pause_verification")}>{busy === "pause_verification" ? "Pausing…" : labels.pause_verification}</button>
        <button className="button" type="button" disabled={Boolean(busy) || !queuePaused}
          onClick={() => void enqueue("resume_verification")}>{busy === "resume_verification" ? "Resuming…" : labels.resume_verification}</button>
        <button className="button" type="button" disabled={Boolean(busy) || activeCount === 0}
          onClick={() => void enqueue("cancel_verification")}>{busy === "cancel_verification" ? "Cancelling…" : labels.cancel_verification}</button>
      </div>
    </div> : null}
    {message ? <p className="verification-job-message" role={message.error ? "alert" : "status"}>{message.text}</p> : null}
    {readError ? <div className="verification-job-message" role="status">
      <p>{readError}{snapshot ? " Showing the last successful update." : ""}</p>
      <button className="button" type="button" onClick={() => setRevision((value) => value + 1)}>Retry progress</button>
    </div> : null}
    {!tenderId ? <RecoverySummary revision={revision} /> : null}
    {snapshot && !tenderId ? (
      summary ? (
        <div className="verification-workspace-summary">
          <dl className="verification-job-counts verification-state-strip" aria-label="Verification queue summary">
            <div><dt>Pending</dt><dd>{count(summary.pending)}</dd></div>
            <div><dt>Eligible to queue</dt><dd>{count(summary.eligible)}</dd></div>
            <div><dt>Running</dt><dd>{count(summary.running)}</dd></div>
            <div><dt>Completed</dt><dd>{count(summary.completed)}</dd></div>
            <div><dt>Failed</dt><dd>{count(summary.failed)}</dd></div>
            <div><dt>Paused</dt><dd>{count(summary.paused)}</dd></div>
          </dl>
          <dl className="verification-hold-strip" aria-label="Verification holds and backlog breakdown">
            <div><dt>Externally blocked</dt><dd>{count(summary.externally_blocked)}</dd></div>
            <div><dt>Human review</dt><dd>{count(summary.human_review)}</dd></div>
            <div><dt>Buyer clarification</dt><dd>{count(summary.buyer_clarification)}</dd></div>
            {classificationEntries.map(([key, label, value]) => (
              <div key={key}><dt>{label}</dt><dd>{count(value)}</dd></div>
            ))}
          </dl>
        </div>
      ) : (
        <dl className="verification-job-counts verification-state-strip" aria-label="Verification attempts">
          {states.map((state) => <div key={state}><dt>{labelOf(state)}</dt><dd>{count(snapshot.counts[state] ?? 0)}</dd></div>)}
        </dl>
      )
    ) : null}
    {snapshot?.jobs.length ? <details open={!tenderId}>
      <summary>Recent verification jobs ({snapshot.jobs.length})</summary>
      <ul className="verification-job-list">{snapshot.jobs.map((job) => {
        const time = job.finished_at ?? job.started_at ?? job.created_at;
        const formatted = Number.isNaN(Date.parse(time)) ? null : timeFormat.format(new Date(time));
        const cls = job.error_classification && job.error_classification in classificationLabels
          ? job.error_classification : null;
        return <li key={job.id}>
          <div className="verification-job-main">
            <div className="verification-job-heading">
              <strong>{labels[job.action] ?? labelOf(job.action)}</strong>
              {job.priority_label && priorityLabels[job.priority_label] ? (
                <span className="verification-priority-pill">{priorityLabels[job.priority_label]}</span>
              ) : null}
              {cls ? <Badge tone={classificationTone[cls]}>{classificationLabels[cls]}</Badge> : null}
            </div>
            {!tenderId ? <p className="verification-job-tender">{tenderLabels?.get(job.tender_id) ?? job.tender_id}</p> : null}
            {job.lease_expired ? <p>The worker lease expired. Waiting for a worker to resume this job.</p> : job.reason ? <p>{job.reason}</p> : null}
            {formatted ? <time dateTime={time}>{formatted} IST</time> : null}
            <JobStages job={job} />
          </div>
          <Badge tone={job.paused ? "warn" : job.lease_expired ? "warn" : statusTone[job.state]}>
            {job.paused ? "Paused" : job.lease_expired ? "Awaiting worker" : labelOf(job.state)}
          </Badge>
        </li>;
      })}</ul>
    </details> : snapshot ? <p className="verification-job-message">No verification jobs have been recorded.</p> : !readError ? <p className="verification-job-message" role="status">Loading verification progress…</p> : null}
  </div>;
}
