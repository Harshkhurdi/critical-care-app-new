"use client";

import { Activity, Monitor, ScanLine, Syringe, Zap } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { AttachmentMonitor } from "./attachment-monitor";
import { InstitutionsView } from "./components/InstitutionsView";
import { NavigationShell } from "./components/NavigationShell";
import { OverviewView } from "./components/OverviewView";
import { PipelineView } from "./components/PipelineView";
import { RateContractsView } from "./components/RateContractsView";
import { Breakdown, SystemChecks } from "./components/SystemChecks";
import { TendersView } from "./components/TendersView";
import { TenderDetailDrawer } from "./components/TenderDetailDrawer";
import { CoverageMatrix, SourceRequirements } from "./coverage-matrix";
import { Badge, InlineBanner, Panel, TextLink, count, keyOf } from "./dashboard-ui";
import { useHashState } from "./hooks/useHashState";
import { usePolling } from "./hooks/usePolling";
import {
  ASSISTED_PORTAL_KEYS,
  ApiError,
  PIPELINE_UPDATED_EVENT,
  fetchFullOverview,
  fetchHealth,
  fetchOverviewSummary,
  fetchPaginatedTenders,
  fetchPipelineSummary,
  fetchTenderById,
} from "./lib/api";
import type { EquipmentDimension, Health, Overview, PipelineSummary, RegisterState, Tender } from "./lib/types";
import { ScanAssistance } from "./scan-assistance";
import { ScanSchedule } from "./scan-schedule";
import { ScanMonitor, ScanTimeline, SourceRecovery, scanMode, useScanWorkspace } from "./scan-workspace";
import { StorageSettings } from "./storage-settings";
import { TenderInsights } from "./tender-insights";
import { defaultTenderSelection } from "./tender-visibility";
import { VerificationJobs, type SelectedTenderHint } from "./verification-jobs";

const equipment = [
  { key: "VENTILATORS", label: "Ventilators", icon: Activity },
  { key: "DEFIBRILLATORS", label: "Defibrillators", icon: Zap },
  { key: "PATIENT_MONITORS", label: "Patient monitors", icon: Monitor },
  { key: "C_ARM", label: "C-arm imaging", icon: ScanLine },
  { key: "INFUSION_PUMPS", label: "Syringe and infusion pumps", icon: Syringe },
];

const EQUIPMENT_ICON_BY_KEY: Record<string, typeof Activity> = {
  ventilators: Activity,
  defibrillators: Zap,
  patient_monitors: Monitor,
  c_arm: ScanLine,
  c_arms: ScanLine,
  infusion_pumps: Syringe,
  pumps: Syringe,
};

const targetRegions = [
  { key: "punjab", label: "Punjab" },
  { key: "chandigarh", label: "Chandigarh" },
  { key: "himachal-pradesh", label: "Himachal Pradesh" },
  { key: "jammu-and-kashmir", label: "Jammu and Kashmir" },
  { key: "haryana", label: "Haryana" },
  { key: "uttarakhand", label: "Uttarakhand" },
];

const EMPTY_TENDERS: Tender[] = [];
const ACTIVE_SCAN_STATES = new Set(["queued", "running", "retrying", "pausing", "cancelling"]);
const STARTUP_RETRY_DELAYS_MS = [1500, 2000, 3000, 4000, 5000, 5000] as const;

const NON_FAILURE_SOURCE_STATUSES = new Set([
  "covered_via_shared_portal",
  "interactive_handoff",
  "shared_publication",
  "indirect_gem_nic",
  "upstream_degraded",
  "upstream_down",
]);

const UPSTREAM_DEGRADED_FALLBACK_KEYS = new Set([
  "bbmb-nangal",
  "gmsh-sector16",
  "slbsgmch-nerchowk",
  "gmc-anantnag",
]);

const BROKEN_SCAN_SOURCE_STATUSES = new Set([
  "failed",
  "error",
  "unavailable",
  "blocked",
  "blocked_captcha",
  "rate_limited",
  "access_denied",
]);

const UPSTREAM_DEGRADED_DETAIL_RE =
  /upstream|http\s*5\d\d|self-signed|expired\s+tls|ssl|unreachable|timed?\s*out|portal\s+down|503|502|500/i;

function isTransientStartupError(error: unknown): boolean {
  if (!error) return false;
  if (error instanceof ApiError) {
    return error.status === 502 || error.status === 503 || error.status === 504;
  }
  return error instanceof TypeError;
}

export default function Home() {
  const mainRef = useRef<HTMLElement>(null);
  const requestRef = useRef<AbortController | null>(null);
  const selectRequestRef = useRef<AbortController | null>(null);
  const hasLoadedOverviewRef = useRef(false);
  const startupRetryRef = useRef(0);

  const handleViewChange = useCallback(() => {
    mainRef.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, []);

  const {
    route: { view, selection },
  } = useHashState(handleViewChange);

  const [theme, setTheme] = useState("system");
  const [health, setHealth] = useState<Health | null>(null);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [pipelineSummary, setPipelineSummary] = useState<PipelineSummary | null>(null);
  const [healthError, setHealthError] = useState(false);
  const [overviewError, setOverviewError] = useState(false);
  const [startupRetryAttempt, setStartupRetryAttempt] = useState(0);
  const [startupRetrying, setStartupRetrying] = useState(false);
  const [loading, setLoading] = useState(true);
  const [lastChecked, setLastChecked] = useState<string | null>(null);
  const [openCaptchaOverride, setOpenCaptchaOverride] = useState<number | null>(null);
  const [requestedTender, setRequestedTender] = useState<{
    id: string;
    hint?: SelectedTenderHint;
  } | null>(null);
  const [standaloneTender, setStandaloneTender] = useState<Tender | null>(null);

  const scanWorkspace = useScanWorkspace(["scan-monitor", "coverage", "activity"].includes(view));

  const refresh = useCallback(async () => {
    requestRef.current?.abort();
    const controller = new AbortController();
    requestRef.current = controller;
    setLoading(true);

    const [healthResult, overviewResult, pipelineResult] = await Promise.allSettled([
      fetchHealth(controller.signal),
      fetchOverviewSummary(controller.signal),
      fetchPipelineSummary(controller.signal),
    ]);

    if (requestRef.current !== controller) return;

    if (healthResult.status === "fulfilled") setHealth(healthResult.value);
    if (
      pipelineResult.status === "fulfilled" &&
      pipelineResult.value &&
      typeof pipelineResult.value.active_count === "number"
    ) {
      setPipelineSummary(pipelineResult.value);
    }

    if (overviewResult.status === "fulfilled") {
      hasLoadedOverviewRef.current = true;
      startupRetryRef.current = 0;
      setStartupRetryAttempt(0);
      setStartupRetrying(false);
      setOverview(overviewResult.value.overview);
      setOverviewError(false);
      setHealthError(healthResult.status === "rejected");
    } else if (
      !hasLoadedOverviewRef.current &&
      isTransientStartupError(overviewResult.reason) &&
      startupRetryRef.current < STARTUP_RETRY_DELAYS_MS.length
    ) {
      const nextAttempt = startupRetryRef.current + 1;
      startupRetryRef.current = nextAttempt;
      setStartupRetryAttempt(nextAttempt);
      setStartupRetrying(true);
      setOverviewError(false);
      setHealthError(
        healthResult.status === "rejected" && !isTransientStartupError(healthResult.reason),
      );
    } else {
      setStartupRetrying(false);
      setOverviewError(true);
      setHealthError(healthResult.status === "rejected");
    }

    if (healthResult.status === "fulfilled" || overviewResult.status === "fulfilled") {
      setLastChecked(new Date().toISOString());
    }
    setLoading(false);
  }, []);

  const handleManualRefresh = useCallback(() => {
    if (!hasLoadedOverviewRef.current) {
      startupRetryRef.current = 0;
      setStartupRetryAttempt(0);
      setStartupRetrying(false);
    }
    void refresh();
    void scanWorkspace.refresh();
  }, [refresh, scanWorkspace]);

  useEffect(() => {
    const stored = document.documentElement.dataset.theme;
    if (stored) setTheme(stored);
    void refresh();
    return () => {
      requestRef.current?.abort();
      requestRef.current = null;
      selectRequestRef.current?.abort();
      selectRequestRef.current = null;
    };
  }, [refresh]);

  useEffect(() => {
    let summaryController: AbortController | null = null;
    const onPipelineUpdated = () => {
      summaryController?.abort();
      const controller = new AbortController();
      summaryController = controller;
      void fetchPipelineSummary(controller.signal)
        .then((nextSummary) => {
          if (
            !controller.signal.aborted &&
            nextSummary &&
            typeof nextSummary.active_count === "number"
          ) {
            setPipelineSummary(nextSummary);
          }
        })
        .catch(() => {
          // Transient summary refresh error leaves the last known badge count intact.
        });
    };
    window.addEventListener(PIPELINE_UPDATED_EVENT, onPipelineUpdated);
    return () => {
      window.removeEventListener(PIPELINE_UPDATED_EVENT, onPipelineUpdated);
      summaryController?.abort();
    };
  }, []);

  // Lightweight 30s KPI summary polling while tab is visible
  usePolling(refresh, 30_000, true);

  // Graceful startup retry with backoff while local PostgreSQL & API initialize
  useEffect(() => {
    if (overview || loading || !startupRetrying || startupRetryAttempt <= 0) return;
    if (startupRetryAttempt > STARTUP_RETRY_DELAYS_MS.length) return;
    const delayMs = STARTUP_RETRY_DELAYS_MS[startupRetryAttempt - 1] ?? 5000;
    let onVisible: (() => void) | null = null;
    const timer = window.setTimeout(() => {
      if (document.visibilityState === "visible") {
        void refresh();
      } else {
        onVisible = () => {
          if (document.visibilityState === "visible") {
            if (onVisible) document.removeEventListener("visibilitychange", onVisible);
            onVisible = null;
            void refresh();
          }
        };
        document.addEventListener("visibilitychange", onVisible);
      }
    }, delayMs);
    return () => {
      window.clearTimeout(timer);
      if (onVisible) document.removeEventListener("visibilitychange", onVisible);
    };
  }, [overview, loading, startupRetrying, startupRetryAttempt, refresh]);

  function changeTheme(value: string) {
    setTheme(value);
    if (value === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = value;
    try {
      window.localStorage.setItem("criticalcare-theme", value);
    } catch {
      // Session preference still applies even if storage is unavailable
    }
  }

  const tenders = overview?.tenders ?? EMPTY_TENDERS;
  const liveScan = scanWorkspace.scan;
  const scan = liveScan
    ? {
        status: liveScan.status,
        detail: `${scanMode(liveScan.mode)} · ${count(liveScan.pages_completed)} / ${count(
          liveScan.pages_total,
        )} planned pages completed${scanWorkspace.loadError ? " · Last available snapshot" : ""}`,
      }
    : overview?.scan ?? (overview?.scan_status ? { status: overview.scan_status } : null);

  const unavailable =
    (loading || startupRetrying) && !lastChecked ? "Loading local records" : "Count unavailable";

  const categories: EquipmentDimension[] = useMemo(
    () =>
      (overview?.categories?.length ? overview.categories : equipment).map((category, index) => ({
        ...category,
        icon:
          EQUIPMENT_ICON_BY_KEY[keyOf(category.key)] ??
          equipment[index]?.icon ??
          Activity,
      })),
    [overview?.categories],
  );

  const regions = overview?.regions?.length ? overview.regions : targetRegions;
  const sources = overview?.sources ?? [];
  const sourceNames = useMemo(() => sources.map((s) => s.name), [sources]);
  const observedSources = overview?.coverage?.observed_sources ?? null;
  const failures = overview?.coverage?.source_failures ?? overview?.counts?.source_failures ?? null;
  const captcha = overview?.coverage?.captcha_required ?? overview?.counts?.captcha_required ?? null;
  const openCaptchaCount = openCaptchaOverride ?? captcha ?? 0;
  const activeScanRunning = Boolean(scan?.status && ACTIVE_SCAN_STATES.has(keyOf(scan.status)));

  const isStartupWaiting = startupRetrying && !overview;

  const registerState: RegisterState = isStartupWaiting
    ? "loading"
    : overviewError
      ? overview
        ? "stale"
        : "unavailable"
      : overview
        ? "ready"
        : "loading";

  const nonFailureSourceKeys = useMemo(() => {
    const keys = new Set<string>(UPSTREAM_DEGRADED_FALLBACK_KEYS);
    for (const source of sources) {
      const statusKey = keyOf(source.status);
      if (
        NON_FAILURE_SOURCE_STATUSES.has(statusKey) ||
        ASSISTED_PORTAL_KEYS.has(source.key)
      ) {
        keys.add(source.key);
      }
    }
    return keys;
  }, [sources]);

  const upstreamDegradedSources = useMemo(
    () =>
      sources.filter((source) => {
        const statusKey = keyOf(source.status);
        if (statusKey === "upstream_degraded" || statusKey === "upstream_down") {
          return true;
        }
        return (
          UPSTREAM_DEGRADED_FALLBACK_KEYS.has(source.key) &&
          (BROKEN_SCAN_SOURCE_STATUSES.has(statusKey) ||
            statusKey === "degraded" ||
            UPSTREAM_DEGRADED_DETAIL_RE.test(source.detail ?? ""))
        );
      }),
    [sources],
  );

  const nonFailureFailedInOverview = useMemo(
    () =>
      sources.filter(
        (source) =>
          nonFailureSourceKeys.has(source.key) &&
          BROKEN_SCAN_SOURCE_STATUSES.has(keyOf(source.status)),
      ).length,
    [sources, nonFailureSourceKeys],
  );

  const localFailures =
    failures == null ? null : Math.max(0, failures - nonFailureFailedInOverview);

  const hasLiveScanSourceIssues = Boolean(
    liveScan?.sources.some((source) => {
      const statusKey = keyOf(source.status);
      if (
        NON_FAILURE_SOURCE_STATUSES.has(statusKey) ||
        nonFailureSourceKeys.has(source.key)
      ) {
        return false;
      }
      return BROKEN_SCAN_SOURCE_STATUSES.has(statusKey);
    }),
  );

  const hasSourceIssues =
    (localFailures ?? 0) > 0 ||
    (captcha ?? 0) > 0 ||
    hasLiveScanSourceIssues;

  const tenderLabelMap = useMemo(
    () => new Map(tenders.flatMap((tender) => (tender.key ? [[tender.key, tender.title] as const] : []))),
    [tenders],
  );

  const handleSelectTender = useCallback(
    async (tenderId: string, hint?: SelectedTenderHint) => {
      if (view === "review-queue" || view === "tenders") {
        setRequestedTender({ id: tenderId, hint });
        return;
      }
      selectRequestRef.current?.abort();
      const existing = tenders.find((item) => item.key === tenderId);
      if (existing) {
        setStandaloneTender(existing);
        return;
      }
      const controller = new AbortController();
      selectRequestRef.current = controller;
      try {
        const direct = await fetchTenderById(tenderId, controller.signal);
        if (selectRequestRef.current === controller && !controller.signal.aborted) {
          setStandaloneTender(direct);
          return;
        }
      } catch {
        if (controller.signal.aborted) return;
      }
      try {
        if (hint?.bidNumber) {
          const res = await fetchPaginatedTenders(
            {
              page: 1,
              page_size: 20,
              q: hint.bidNumber,
              status: "discovered",
            },
            controller.signal,
          );
          const found =
            res.items.find((item) => item.key === tenderId) ??
            res.items.find((item) => item.id === hint.bidNumber);
          if (found && selectRequestRef.current === controller && !controller.signal.aborted) {
            setStandaloneTender(found);
            return;
          }
        }
      } catch {
        if (controller.signal.aborted) return;
      }
      try {
        const full = await fetchFullOverview(controller.signal);
        const found = full.tenders?.find((item) => item.key === tenderId);
        if (found && selectRequestRef.current === controller && !controller.signal.aborted) {
          setStandaloneTender(found);
          return;
        }
      } catch {
        if (controller.signal.aborted) return;
      }
      if (selectRequestRef.current === controller && !controller.signal.aborted) {
        setStandaloneTender({
          key: tenderId,
          id: hint?.bidNumber ?? tenderId,
          title: hint?.title ?? "Untitled tender",
          source: hint?.sourceName ?? "Official portal",
          published: null,
          deadline: hint?.closingDate ?? null,
          url: hint?.officialUrl ?? null,
          region: null,
          category: null,
          status: "review",
          buckets: ["discovered"],
          verification_reasons: [],
          equipment_verification: "pending",
          geography_verification: "pending",
          deadline_verification: "pending",
        });
      }
    },
    [tenders, view],
  );

  const clearRequestedTender = useCallback(() => {
    setRequestedTender(null);
  }, []);

  const verificationWorkspacePanel =
    view === "review-queue" || view === "scan-monitor" ? (
      <Panel
        title="Verification Workspace"
        subtitle="Prioritized automatic verification queue, batch scopes and operator controls"
      >
        <VerificationJobs
          tenderLabels={tenderLabelMap}
          onFinished={refresh}
          onSelectTender={(id, hint) => void handleSelectTender(id, hint)}
        />
      </Panel>
    ) : null;

  let content: ReactNode;
  switch (view) {
    case "tenders":
      content = (
        <TendersView
          tenders={tenders}
          categories={categories}
          regions={regions}
          sourceOptions={sourceNames}
          state={registerState}
          counts={overview?.buckets ?? {}}
          selection={selection}
          scanStatus={scan?.status ?? null}
          scanUnavailable={Boolean(scanWorkspace.loadError || liveScan === undefined)}
          hasSourceIssues={hasSourceIssues}
          requestedTenderId={requestedTender?.id ?? null}
          requestedTenderHint={requestedTender?.hint ?? null}
          onClearRequestedTender={clearRequestedTender}
          onChanged={refresh}
        />
      );
      break;
    case "pipeline":
      content = (
        <PipelineView
          regions={regions}
          onChanged={refresh}
          onSelectTender={(t) => setStandaloneTender(t)}
        />
      );
      break;
    case "rate-contracts":
      content = <RateContractsView />;
      break;
    case "review-queue":
      content = (
        <>
          {verificationWorkspacePanel}
          <TendersView
            key="review"
            tenders={tenders}
            categories={categories}
            regions={regions}
            sourceOptions={sourceNames}
            state={registerState}
            counts={overview?.buckets ?? {}}
            selection={defaultTenderSelection}
            scanStatus={scan?.status ?? null}
            scanUnavailable={Boolean(scanWorkspace.loadError || liveScan === undefined)}
            hasSourceIssues={hasSourceIssues}
            reviewOnly
            requestedTenderId={requestedTender?.id ?? null}
            requestedTenderHint={requestedTender?.hint ?? null}
            onClearRequestedTender={clearRequestedTender}
            onChanged={refresh}
          />
        </>
      );
      break;
    case "scan-monitor":
      content = (
        <>
          <ScanMonitor workspace={scanWorkspace} sources={sources} />
          {verificationWorkspacePanel}
          <AttachmentMonitor />
        </>
      );
      break;
    case "institutions":
      content = <InstitutionsView overviewTenders={tenders} regions={regions} onChanged={refresh} />;
      break;
    case "coverage":
      content = (
        <>
          <CoverageMatrix />
          <SourceRecovery
            workspace={scanWorkspace}
            sources={sources}
            observedSources={observedSources}
          />
          <SourceRequirements />
        </>
      );
      break;
    case "assistance":
      content = <ScanAssistance onTasksChanged={setOpenCaptchaOverride} />;
      break;
    case "activity":
      content = <ScanTimeline scan={scanWorkspace.scan} />;
      break;
    case "insights":
      content = (
        <>
          <div className="split-grid">
            <Breakdown title="By equipment group" subtitle="Verified active tenders" rows={categories} />
            <Breakdown title="By delivery region" subtitle="Verified active tenders" rows={regions} />
          </div>
          <TenderInsights />
        </>
      );
      break;
    case "settings":
      content = (
        <>
          <div className="split-grid">
            <Panel title="Appearance" subtitle="Applies to this browser">
              <div className="field-row">
                <label htmlFor="theme">Theme</label>
                <select
                  id="theme"
                  value={theme}
                  onChange={(event) => changeTheme(event.target.value)}
                >
                  <option value="system">System</option>
                  <option value="light">Light</option>
                  <option value="dark">Dark</option>
                </select>
              </div>
            </Panel>
            <Panel title="System readiness" subtitle="Latest local service checks">
              <SystemChecks health={health} />
            </Panel>
          </div>
          <StorageSettings />
          <ScanSchedule />
        </>
      );
      break;
    default:
      content = (
        <>
          {upstreamDegradedSources.length > 0 ? (
            <InlineBanner
              tone="info"
              title={`Upstream portal outages (${count(upstreamDegradedSources.length)}) — monitored via shared portals`}
              detail={`${upstreamDegradedSources.map((source) => source.name).join(", ")} currently report upstream site issues. Their procurement notices continue to be monitored via GeM and state eTenders.`}
              action={<TextLink to="coverage">View coverage details</TextLink>}
            />
          ) : null}
          <OverviewView
            overview={overview}
            health={health}
            scan={scan}
            categories={categories}
            regions={regions}
            observedSources={observedSources}
            failures={localFailures}
            captcha={captcha}
            unavailable={unavailable}
          />
        </>
      );
  }

  const canRenderWithoutOverview =
    Boolean(overview) ||
    [
      "tenders",
      "pipeline",
      "review-queue",
      "rate-contracts",
      "scan-monitor",
      "assistance",
      "coverage",
      "insights",
      "settings",
    ].includes(view);

  return (
    <NavigationShell
      view={view}
      health={isStartupWaiting && health?.status === "degraded" ? null : health}
      healthError={isStartupWaiting ? false : healthError}
      overviewError={isStartupWaiting ? false : overviewError}
      hasOverview={Boolean(overview)}
      loading={loading}
      lastChecked={lastChecked}
      openCaptchaCount={openCaptchaCount}
      activeScanRunning={activeScanRunning}
      reviewCount={overview?.counts?.review}
      pipelineActiveCount={pipelineSummary?.active_count ?? null}
      mainRef={mainRef}
      onRefresh={handleManualRefresh}
      onChangeTheme={changeTheme}
    >
      {isStartupWaiting ? (
        <InlineBanner
          tone="info"
          title={`Waiting for local PostgreSQL & API startup… (attempt ${startupRetryAttempt}/${STARTUP_RETRY_DELAYS_MS.length})`}
          detail="Local services are still initializing. The dashboard will load automatically as soon as PostgreSQL and the API respond."
          onRetry={handleManualRefresh}
          retryLabel="Retry now"
        />
      ) : null}
      {canRenderWithoutOverview ? (
        content
      ) : (
        <Panel title={loading || isStartupWaiting ? "Starting CriticalCare" : "Local service readiness"}>
          <ul className="checks">
            <li>
              <div>
                <strong>Next.js frontend</strong>
                <p>This local dashboard loaded.</p>
              </div>
              <Badge tone="ok">Ready</Badge>
            </li>
          </ul>
          <SystemChecks health={health} />
        </Panel>
      )}
      {standaloneTender ? (
        <TenderDetailDrawer
          tender={standaloneTender}
          regions={regions}
          onClose={() => setStandaloneTender(null)}
          onChanged={refresh}
        />
      ) : null}
    </NavigationShell>
  );
}
