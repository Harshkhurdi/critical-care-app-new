"use client";

import {
  ArrowUpRight,
  CheckCircle2,
  CircleHelp,
  ExternalLink,
  KeyRound,
  Loader2,
  RefreshCw,
  RotateCcw,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Badge, Empty, InlineBanner, Panel, TextLink, count, labelOf, safeSource, type Tone } from "./dashboard-ui";
import {
  FALLBACK_ASSISTED_PORTALS,
  fetchAssistance,
  isAbortError,
  launchCaptchaSession,
  launchInteractiveSourceCheck,
  parentConnectorLabel,
  pollCaptchaSession,
  postAssistanceAction,
  retryCaptchaSession,
} from "./lib/api";
import type {
  AssistanceDiagnostics,
  AssistanceSessionState,
  AssistanceTask,
  AssistedPortal,
} from "./lib/types";

type TaskAction = "defer" | "reopen" | "resolve";

const ACTIVE_SESSION_STATES = new Set<AssistanceSessionState>([
  "bootstrapping",
  "awaiting_captcha",
  "retrying",
]);

const RETRYABLE_SESSION_STATES = new Set<AssistanceSessionState>([
  "awaiting_captcha",
  "captcha_rejected",
  "retry_failed",
]);

const dateTime = new Intl.DateTimeFormat("en-IN", {
  dateStyle: "medium",
  timeStyle: "medium",
  timeZone: "Asia/Kolkata",
});

function sessionStatusMeta(
  state: AssistanceSessionState | undefined,
  taskStatus: AssistanceTask["status"],
): { label: string; tone: Tone; spinning?: boolean } {
  if (taskStatus === "resolved" || state === "resolved") {
    return { label: "Resolved", tone: "ok" };
  }
  switch (state) {
    case "bootstrapping":
      return { label: "Bootstrapping fresh session", tone: "info", spinning: true };
    case "awaiting_captcha":
      return { label: "Waiting for CAPTCHA in browser window", tone: "warn" };
    case "retrying":
      return { label: "Retrying scan checkpoint", tone: "info", spinning: true };
    case "captcha_rejected":
      return { label: "CAPTCHA rejected — re-enter in browser window", tone: "bad" };
    case "retry_failed":
      return { label: "Retry failed", tone: "bad" };
    case "browser_unavailable":
      return { label: "Browser unavailable", tone: "bad" };
    case "manual_only":
      return { label: "Manual retrieval", tone: "warn" };
    case "open":
    default:
      return {
        label: taskStatus === "deferred" ? "Deferred" : "Open — ready to launch",
        tone: taskStatus === "deferred" ? "neutral" : "warn",
      };
  }
}

function stepState(
  sessionState: AssistanceSessionState | undefined,
  taskStatus: AssistanceTask["status"],
  step: 1 | 2 | 3 | 4,
): "idle" | "active" | "done" | "error" {
  if (taskStatus === "resolved" || sessionState === "resolved") return "done";
  if (sessionState === "browser_unavailable") return step === 1 ? "error" : "idle";
  if (sessionState === "bootstrapping") return step === 1 ? "active" : "idle";
  if (sessionState === "awaiting_captcha") {
    if (step === 1) return "done";
    if (step === 2) return "active";
    return "idle";
  }
  if (sessionState === "captcha_rejected") {
    if (step === 1) return "done";
    if (step === 2) return "error";
    return "idle";
  }
  if (sessionState === "retrying") {
    if (step <= 2) return "done";
    if (step === 3) return "active";
    return "idle";
  }
  if (sessionState === "retry_failed") {
    if (step <= 2) return "done";
    if (step === 3) return "error";
    return "idle";
  }
  return "idle";
}

export function ScanAssistance({
  onTasksChanged,
}: {
  onTasksChanged?: (openCount: number) => void;
}) {
  const [tasks, setTasks] = useState<AssistanceTask[] | null>(null);
  const [assistedPortals, setAssistedPortals] = useState<AssistedPortal[]>(FALLBACK_ASSISTED_PORTALS);
  const [diagnostics, setDiagnostics] = useState<AssistanceDiagnostics | null>(null);
  const [revision, setRevision] = useState(0);
  const [busyTaskId, setBusyTaskId] = useState<string | null>(null);
  const [busySourceKey, setBusySourceKey] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState<string | null>(null);
  const [notice, setNotice] = useState("");

  const onTasksChangedRef = useRef(onTasksChanged);
  onTasksChangedRef.current = onTasksChanged;
  const tasksRef = useRef<AssistanceTask[] | null>(null);
  tasksRef.current = tasks;

  useEffect(() => {
    const controller = new AbortController();
    let current = true;
    void fetchAssistance(controller.signal)
      .then((result) => {
        if (!current) return;
        setTasks(result.tasks);
        if (Array.isArray(result.assisted_portals) && result.assisted_portals.length > 0) {
          setAssistedPortals(result.assisted_portals);
        } else {
          setAssistedPortals(FALLBACK_ASSISTED_PORTALS);
        }
        if (result.workflow_diagnostics) setDiagnostics(result.workflow_diagnostics);
        setError("");
        onTasksChangedRef.current?.(result.tasks.filter((task) => task.status === "open").length);
      })
      .catch((failure: unknown) => {
        if (!current || isAbortError(failure)) return;
        setError(
          failure instanceof Error ? failure.message : "The assistance queue could not be loaded.",
        );
      });
    return () => {
      current = false;
      controller.abort();
    };
  }, [revision]);

  // Poll GET /backend/assistance/{id}/session (~2s) while any task has an active CAPTCHA session
  const activeSessionIds = (tasks ?? [])
    .filter((task) => task.session_state && ACTIVE_SESSION_STATES.has(task.session_state))
    .map((task) => task.id)
    .join(",");

  useEffect(() => {
    if (!activeSessionIds) return;
    const ids = activeSessionIds.split(",").filter(Boolean);
    const controller = new AbortController();
    let stopped = false;
    let inFlight = false;

    async function pollAll() {
      if (stopped || inFlight || document.visibilityState !== "visible") return;
      inFlight = true;
      try {
        let anyBecameResolved = false;
        for (const id of ids) {
          if (stopped || controller.signal.aborted) return;
          try {
            const polled = await pollCaptchaSession(id, controller.signal);
            if (stopped || controller.signal.aborted) return;

            const existingTask = tasksRef.current?.find((task) => task.id === id);
            if (polled.session_state === "resolved" && existingTask?.status !== "resolved") {
              anyBecameResolved = true;
            }

            setTasks((previous) => {
              if (!previous) return previous;
              return previous.map((task) =>
                task.id === id
                  ? {
                      ...task,
                      session_state: polled.session_state,
                      session_message: polled.session_message,
                      session_updated_at: polled.session_updated_at,
                      status: polled.session_state === "resolved" ? "resolved" : task.status,
                    }
                  : task,
              );
            });
          } catch {
            // Transient poll failures are ignored while the active loop continues
          }
        }
        if (anyBecameResolved && !stopped) {
          setNotice("CAPTCHA session resolved and scan checkpoint updated.");
          setRevision((value) => value + 1);
        }
      } finally {
        inFlight = false;
      }
    }

    const interval = window.setInterval(() => {
      void pollAll();
    }, 2000);

    return () => {
      stopped = true;
      controller.abort();
      window.clearInterval(interval);
    };
  }, [activeSessionIds]);

  function replaceTask(updated: AssistanceTask) {
    setTasks((previous) => {
      if (!previous) return [updated];
      const exists = previous.some((item) => item.id === updated.id);
      const next = exists
        ? previous.map((item) => (item.id === updated.id ? { ...item, ...updated } : item))
        : [updated, ...previous];
      onTasksChangedRef.current?.(next.filter((task) => task.status === "open").length);
      return next;
    });
  }

  async function handleLaunchInteractivePortal(portal: AssistedPortal) {
    if (busySourceKey || busyTaskId) return;
    setBusySourceKey(portal.source_key);
    setError("");
    setNotice("");
    try {
      const updated = await launchInteractiveSourceCheck(portal.source_key);
      replaceTask({
        ...updated,
        name: updated.name || updated.source_name || portal.name,
      });
      setNotice(
        updated.session_message ||
          `Launched interactive browser check for ${portal.name}. Complete verification directly in the opened official portal window.`,
      );
    } catch (failure) {
      setError(
        failure instanceof Error
          ? failure.message
          : `Could not launch interactive check for ${portal.name}.`,
      );
    } finally {
      setBusySourceKey(null);
    }
  }

  async function handleLaunchCaptcha(task: AssistanceTask) {
    if (busyTaskId) return;
    setBusyTaskId(task.id);
    setError("");
    setNotice("");
    try {
      const updated = await launchCaptchaSession(task.id);
      replaceTask(updated);
      setNotice(
        updated.session_message ||
          "Browser window launched. Type the CAPTCHA directly in the official portal window, then click 'I Entered CAPTCHA — Retry Now'.",
      );
    } catch (failure) {
      setError(
        failure instanceof Error
          ? failure.message
          : "Could not start the assisted CAPTCHA browser session.",
      );
    } finally {
      setBusyTaskId(null);
    }
  }

  async function handleRetryNow(task: AssistanceTask) {
    if (busyTaskId) return;
    setBusyTaskId(task.id);
    setError("");
    setNotice("");
    try {
      const updated = await retryCaptchaSession(task.id);
      replaceTask(updated);
      if (updated.session_state === "resolved" || updated.status === "resolved") {
        setNotice("Scan checkpoint succeeded and the CAPTCHA task is now resolved.");
        setRevision((v) => v + 1);
      } else {
        setNotice(
          updated.session_message ||
            "Retry triggered inside the live portal session. Monitoring status…",
        );
      }
    } catch (failure) {
      setError(
        failure instanceof Error
          ? failure.message
          : "Could not retry the blocked scan checkpoint.",
      );
    } finally {
      setBusyTaskId(null);
    }
  }

  async function act(task: AssistanceTask, action: TaskAction) {
    if (busyTaskId) return;
    setBusyTaskId(task.id);
    setError("");
    setNotice("");
    try {
      const result = await postAssistanceAction(task.id, action);
      setTasks(result.tasks);
      if (result.workflow_diagnostics) setDiagnostics(result.workflow_diagnostics);
      onTasksChangedRef.current?.(result.tasks.filter((item) => item.status === "open").length);
      setConfirm(null);
      setNotice("Manual task updated.");
    } catch (failure) {
      setError(
        failure instanceof Error ? failure.message : "The task update could not be confirmed.",
      );
    } finally {
      setBusyTaskId(null);
    }
  }

  return (
    <>
      <Panel
        title="CAPTCHA tasks"
        subtitle="Launch a headed portal session, enter the CAPTCHA in the opened browser window, and retry the scan checkpoint."
        action={
          <button
            type="button"
            className="button"
            disabled={Boolean(busyTaskId)}
            onClick={() => setRevision((value) => value + 1)}
          >
            <RefreshCw size={15} aria-hidden />
            Refresh tasks
          </button>
        }
      >
        <div className="scan-body">
          <p>
            CAPTCHAs are always solved by you directly inside the visible official portal browser
            window. CriticalCare never auto-solves CAPTCHAs and keeps session cookies strictly in
            memory.
          </p>
          <div className="scan-actions">
            <TextLink to="tenders">Open tenders</TextLink>
            <TextLink to="coverage">Source health and recovery</TextLink>
          </div>
          {error ? (
            <InlineBanner
              tone="bad"
              title="Assistance request failed"
              detail={error}
              onRetry={() => setRevision((v) => v + 1)}
            />
          ) : null}
          {notice ? (
            <InlineBanner tone="info" title="Session update" detail={notice} />
          ) : null}
        </div>

        {tasks?.length ? (
          <ul className="scan-assistance-list">
            {tasks.map((task) => {
              const safePortalUrl = safeSource(task.entry_url ?? task.url);
              const date = new Date(task.detected_at);
              const updatedDate = task.session_updated_at ? new Date(task.session_updated_at) : null;
              const sessionState = task.session_state ?? "open";
              const statusMeta = sessionStatusMeta(sessionState, task.status);
              const isTaskBusy = busyTaskId === task.id;
              const isSessionRunning =
                sessionState === "bootstrapping" || sessionState === "retrying";
              const canRetryNow =
                task.status !== "resolved" && RETRYABLE_SESSION_STATES.has(sessionState);
              const continuationSupported =
                task.session_continuation_supported ??
                diagnostics?.session_continuation_supported ??
                true;
              const ctx = task.target_context;

              return (
                <li key={task.id}>
                  <div className="scan-assistance-header">
                    <div>
                      <strong>{task.name}</strong>
                      <p>{task.reason}</p>
                    </div>
                    <div className="scan-actions">
                      <Badge tone={statusMeta.tone}>
                        {statusMeta.spinning ? (
                          <Loader2 size={12} className="spinning" aria-hidden />
                        ) : null}
                        {statusMeta.label}
                      </Badge>
                      {statusMeta.label.toLowerCase() !== labelOf(task.status).toLowerCase() ? (
                        <Badge
                          tone={
                            task.status === "open"
                              ? "warn"
                              : task.status === "resolved"
                                ? "ok"
                                : "neutral"
                          }
                        >
                          {labelOf(task.status)}
                        </Badge>
                      ) : null}
                    </div>
                  </div>

                  {/* Live 4-step CAPTCHA workflow progress indicator */}
                  <ol className="captcha-stepper" aria-label="CAPTCHA resolution steps">
                    <li
                      className="captcha-step"
                      data-state={stepState(sessionState, task.status, 1)}
                    >
                      <span className="captcha-step-num">1</span>
                      <span>Bootstrap session</span>
                    </li>
                    <li
                      className="captcha-step"
                      data-state={stepState(sessionState, task.status, 2)}
                    >
                      <span className="captcha-step-num">2</span>
                      <span>Type CAPTCHA in browser</span>
                    </li>
                    <li
                      className="captcha-step"
                      data-state={stepState(sessionState, task.status, 3)}
                    >
                      <span className="captcha-step-num">3</span>
                      <span>Retry scan checkpoint</span>
                    </li>
                    <li
                      className="captcha-step"
                      data-state={stepState(sessionState, task.status, 4)}
                    >
                      <span className="captcha-step-num">4</span>
                      <span>Resolved</span>
                    </li>
                  </ol>

                  {sessionState === "awaiting_captcha" || sessionState === "captcha_rejected" ? (
                    <div className="captcha-instruction-banner" role="status">
                      <KeyRound size={18} aria-hidden />
                      <div>
                        <strong>
                          {sessionState === "captcha_rejected"
                            ? "CAPTCHA was rejected — please re-enter it in the browser window"
                            : "Type the CAPTCHA directly in the opened official portal browser window"}
                        </strong>
                        <p>
                          {task.session_message ||
                            "Once you have typed and submitted the CAPTCHA on the official portal, click 'I Entered CAPTCHA — Retry Now' below to continue the scan."}
                        </p>
                      </div>
                    </div>
                  ) : task.session_message ? (
                    <p className="panel-note" role="status">
                      {task.session_message}
                    </p>
                  ) : null}

                  <dl className="scan-facts">
                    <div>
                      <dt>Affected listing page</dt>
                      <dd>{ctx?.page_number ?? task.page_number ?? "Unavailable"}</dd>
                    </div>
                    <div>
                      <dt>Last completed checkpoint</dt>
                      <dd>{task.last_checkpoint ?? "None in this run"}</dd>
                    </div>
                    <div>
                      <dt>Session status</dt>
                      <dd>{statusMeta.label}</dd>
                    </div>
                    <div>
                      <dt>Detected</dt>
                      <dd>
                        {Number.isNaN(date.getTime()) ? (
                          "—"
                        ) : (
                          <time dateTime={task.detected_at}>{dateTime.format(date)} IST</time>
                        )}
                      </dd>
                    </div>
                    {updatedDate && !Number.isNaN(updatedDate.getTime()) ? (
                      <div>
                        <dt>Session updated</dt>
                        <dd>
                          <time dateTime={task.session_updated_at ?? undefined}>
                            {dateTime.format(updatedDate)} IST
                          </time>
                        </dd>
                      </div>
                    ) : null}
                  </dl>

                  {/* Primary CAPTCHA Actions */}
                  {task.status !== "resolved" ? (
                    <div className="scan-actions">
                      <button
                        type="button"
                        className="button scan-primary"
                        disabled={
                          isTaskBusy ||
                          Boolean(busyTaskId) ||
                          isSessionRunning ||
                          !continuationSupported
                        }
                        onClick={() => void handleLaunchCaptcha(task)}
                      >
                        {isTaskBusy && !canRetryNow ? (
                          <Loader2 size={15} className="spinning" aria-hidden />
                        ) : (
                          <ExternalLink size={15} aria-hidden />
                        )}
                        {sessionState === "awaiting_captcha" || sessionState === "captcha_rejected"
                          ? "Relaunch Browser Session"
                          : "Solve CAPTCHA & Retry"}
                      </button>

                      {canRetryNow ? (
                        <button
                          type="button"
                          className="button scan-primary"
                          disabled={isTaskBusy || Boolean(busyTaskId)}
                          onClick={() => void handleRetryNow(task)}
                        >
                          {isTaskBusy ? (
                            <Loader2 size={15} className="spinning" aria-hidden />
                          ) : (
                            <RotateCcw size={15} aria-hidden />
                          )}
                          I Entered CAPTCHA — Retry Now
                        </button>
                      ) : null}

                      {!continuationSupported ? (
                        <small>
                          Playwright Chromium is unavailable on this host; use the manual fallback
                          below.
                        </small>
                      ) : null}
                    </div>
                  ) : (
                    <div className="scan-actions">
                      <Badge tone="ok">
                        <CheckCircle2 size={13} aria-hidden />
                        Checkpoint verified
                      </Badge>
                    </div>
                  )}

                  {/* Secondary tucked-away fallback section */}
                  <details className="captcha-fallback-details">
                    <summary>Manual portal fallback, target context &amp; task controls</summary>
                    <div className="captcha-fallback-body">
                      {ctx ? (
                        <dl className="scan-facts">
                          {ctx.organisation ? (
                            <div>
                              <dt>Organisation</dt>
                              <dd>{ctx.organisation}</dd>
                            </div>
                          ) : null}
                          {ctx.tender_ref ? (
                            <div>
                              <dt>Tender reference</dt>
                              <dd className="cell-mono">{ctx.tender_ref}</dd>
                            </div>
                          ) : null}
                          {ctx.page_key ? (
                            <div>
                              <dt>Page key</dt>
                              <dd className="cell-mono">{ctx.page_key}</dd>
                            </div>
                          ) : null}
                          {ctx.description ? (
                            <div>
                              <dt>Context</dt>
                              <dd>{ctx.description}</dd>
                            </div>
                          ) : null}
                        </dl>
                      ) : null}

                      <div className="scan-actions">
                        {safePortalUrl ? (
                          <a
                            className="button"
                            href={safePortalUrl}
                            target="_blank"
                            rel="noreferrer"
                          >
                            Open Portal Root
                            <ArrowUpRight size={15} aria-hidden />
                          </a>
                        ) : null}
                        <TextLink to="review-queue">Import downloaded PDF manually</TextLink>
                        {task.status === "open" ? (
                          <button
                            className="button"
                            type="button"
                            disabled={Boolean(busyTaskId)}
                            onClick={() => void act(task, "defer")}
                          >
                            Defer
                          </button>
                        ) : null}
                        {task.status === "deferred" ? (
                          <button
                            className="button"
                            type="button"
                            disabled={Boolean(busyTaskId)}
                            onClick={() => void act(task, "reopen")}
                          >
                            Reopen task
                          </button>
                        ) : null}
                        {task.status !== "resolved" && confirm !== task.id ? (
                          <button
                            className="button"
                            type="button"
                            disabled={Boolean(busyTaskId)}
                            onClick={() => setConfirm(task.id)}
                          >
                            Mark Manual Task Complete
                          </button>
                        ) : null}
                      </div>

                      {confirm === task.id && task.status !== "resolved" ? (
                        <div className="scan-confirm">
                          <p>
                            Record the manual task as complete. The portal restriction and scan
                            checkpoints stay in place.
                          </p>
                          <div className="scan-actions">
                            <button
                              type="button"
                              className="button"
                              onClick={() => setConfirm(null)}
                            >
                              Keep task open
                            </button>
                            <button
                              type="button"
                              className="button scan-primary"
                              disabled={Boolean(busyTaskId)}
                              onClick={() => void act(task, "resolve")}
                            >
                              Record completion
                            </button>
                          </div>
                        </div>
                      ) : null}
                    </div>
                  </details>
                </li>
              );
            })}
          </ul>
        ) : (
          <Empty
            icon={CircleHelp}
            title={
              tasks
                ? "No recorded CAPTCHA tasks"
                : error
                  ? "Assistance queue unavailable"
                  : "Loading assistance tasks"
            }
          >
            {tasks
              ? "When a scanner detects a CAPTCHA, the affected operation appears here."
              : error
                ? "Refresh tasks to try again."
                : "Reading recorded tasks from the local backend."}
          </Empty>
        )}
      </Panel>

      <Panel
        title="On-Demand Interactive Portal Checks"
        subtitle="WAF-protected institutional websites where operators can launch a visible Chromium check on demand. Notices are also monitored automatically via GeM and NIC feeds."
      >
        <div className="assisted-portals-grid">
          {assistedPortals.map((portal) => {
            const linkedTask =
              (tasks ?? []).find(
                (t) => t.source_key === portal.source_key && t.status !== "resolved",
              ) ?? (tasks ?? []).find((t) => t.source_key === portal.source_key);
            const isLaunching = busySourceKey === portal.source_key;
            const linkedState = linkedTask?.session_state;
            const linkedMeta = linkedTask
              ? sessionStatusMeta(linkedState, linkedTask.status)
              : null;
            const isSessionRunning =
              linkedState === "bootstrapping" || linkedState === "retrying";
            const canRetryLinked = Boolean(
              linkedTask &&
                linkedTask.status !== "resolved" &&
                linkedState &&
                RETRYABLE_SESSION_STATES.has(linkedState),
            );
            const safeEntryUrl = safeSource(portal.entry_url);
            const continuationSupported =
              linkedTask?.session_continuation_supported ??
              diagnostics?.session_continuation_supported ??
              true;

            return (
              <article key={portal.source_key} className="assisted-portal-card">
                <div className="assisted-portal-card-top">
                  <div>
                    <h3>{portal.name}</h3>
                    <code className="cell-mono assisted-portal-key">{portal.source_key}</code>
                  </div>
                  {linkedMeta ? (
                    <Badge tone={linkedMeta.tone}>
                      {linkedMeta.spinning ? (
                        <Loader2 size={12} className="spinning" aria-hidden />
                      ) : null}
                      {linkedMeta.label}
                    </Badge>
                  ) : (
                    <Badge tone="accent">Interactive Handoff</Badge>
                  )}
                </div>

                <p className="assisted-portal-reason">{portal.reason}</p>

                {portal.indirect_sources.length > 0 ? (
                  <div className="connector-pill-row" aria-label="Indirect automated coverage">
                    <span className="connector-pill-label">Automated coverage via:</span>
                    {portal.indirect_sources.map((srcKey) => (
                      <span key={srcKey} className="connector-pill connector-pill-static">
                        {parentConnectorLabel(srcKey)}
                      </span>
                    ))}
                  </div>
                ) : null}

                {linkedTask?.session_message ? (
                  <p className="assisted-portal-session-msg" role="status">
                    {linkedTask.session_message}
                  </p>
                ) : null}

                <div className="scan-actions">
                  <button
                    type="button"
                    className="button button-sm scan-primary"
                    disabled={
                      isLaunching ||
                      Boolean(busySourceKey) ||
                      Boolean(busyTaskId) ||
                      isSessionRunning ||
                      !continuationSupported
                    }
                    onClick={() => void handleLaunchInteractivePortal(portal)}
                  >
                    {isLaunching ? (
                      <Loader2 size={14} className="spinning" aria-hidden />
                    ) : (
                      <ExternalLink size={14} aria-hidden />
                    )}
                    {isLaunching ? "Launching…" : "Launch Interactive Check"}
                  </button>

                  {canRetryLinked && linkedTask ? (
                    <button
                      type="button"
                      className="button button-sm"
                      disabled={Boolean(busyTaskId) || Boolean(busySourceKey)}
                      onClick={() => void handleRetryNow(linkedTask)}
                    >
                      <RotateCcw size={14} aria-hidden />
                      I Entered CAPTCHA — Retry Now
                    </button>
                  ) : null}

                  {safeEntryUrl ? (
                    <a
                      className="button button-sm"
                      href={safeEntryUrl}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Open Portal
                      <ArrowUpRight size={13} aria-hidden />
                    </a>
                  ) : null}
                </div>
              </article>
            );
          })}
        </div>
      </Panel>

      {diagnostics ? <AssistanceWorkflowDiagnostics diag={diagnostics} /> : null}
    </>
  );
}

export function AssistanceWorkflowDiagnostics({ diag }: { diag: AssistanceDiagnostics }) {
  return (
    <Panel
      title="CAPTCHA workflow & source isolation"
      subtitle="Distinction between automated fixture verification and live portal sessions."
    >
      <div className="scan-body">
        <p>{diag.summary}</p>
        <dl className="scan-facts" aria-label="CAPTCHA workflow diagnostics">
          <div>
            <dt>Workflow verification</dt>
            <dd>Fixture-tested ({labelOf(diag.workflow_validation_status)})</dd>
          </div>
          <div>
            <dt>Live session validation</dt>
            <dd>
              {diag.live_session_validation_status === "no_live_captcha_observed"
                ? "No live CAPTCHA observed yet"
                : labelOf(diag.live_session_validation_status)}
            </dd>
          </div>
          <div>
            <dt>Headed browser session continuation</dt>
            <dd>
              {diag.session_continuation_supported
                ? "Supported (Playwright Chromium available)"
                : "Unavailable (manual download & import fallback)"}
            </dd>
          </div>
          <div>
            <dt>Independent healthy sources</dt>
            <dd>
              {diag.healthy_sources_continue
                ? `Continue automatically (${count(diag.completed_healthy_sources)} completed in latest scan)`
                : "Paused"}
            </dd>
          </div>
          <div>
            <dt>Recorded CAPTCHA tasks</dt>
            <dd>{count(diag.live_captcha_events_recorded)}</dd>
          </div>
          <div>
            <dt>CAPTCHA-held hosts</dt>
            <dd>{diag.blocked_captcha_hosts.length ? diag.blocked_captcha_hosts.join(", ") : "None"}</dd>
          </div>
        </dl>
      </div>
    </Panel>
  );
}
