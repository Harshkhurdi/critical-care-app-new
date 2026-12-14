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
import { Badge, Panel, count, keyOf } from "./dashboard-ui";
import { useHashState } from "./hooks/useHashState";
import { usePolling } from "./hooks/usePolling";
import {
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

export default function Home() {
  const mainRef = useRef<HTMLElement>(null);
  const requestRef = useRef<AbortController | null>(null);
  const selectRequestRef = useRef<AbortController | null>(null);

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
    if (overviewResult.status === "fulfilled") setOverview(overviewResult.value.overview);
    if (
      pipelineResult.status === "fulfilled" &&
      pipelineResult.value &&
      typeof pipelineResult.value.active_count === "number"
    ) {
      setPipelineSummary(pipelineResult.value);
    }
    setHealthError(healthResult.status === "rejected");
    setOverviewError(overviewResult.status === "rejected");

    if (healthResult.status === "fulfilled" || overviewResult.status === "fulfilled") {
      setLastChecked(new Date().toISOString());
    }
    setLoading(false);
  }, []);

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

  // Quick retry on initial startup if backend is still booting
  useEffect(() => {
    if (overview || loading) return;
    const timer = window.setTimeout(() => {
      if (document.visibilityState === "visible") void refresh();
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [overview, loading, refresh]);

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

  const unavailable = loading && !lastChecked ? "Loading local records" : "Count unavailable";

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

  const registerState: RegisterState = overviewError
    ? overview
      ? "stale"
      : "unavailable"
    : overview
      ? "ready"
      : "loading";

  const hasSourceIssues =
    (failures ?? 0) > 0 ||
    (captcha ?? 0) > 0 ||
    Boolean(
      liveScan?.sources.some((source) =>
        [
          "failed",
          "error",
          "unavailable",
          "blocked",
          "blocked_captcha",
          "rate_limited",
          "access_denied",
        ].includes(keyOf(source.status)),
      ),
    );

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
        <OverviewView
          overview={overview}
          health={health}
          scan={scan}
          categories={categories}
          regions={regions}
          observedSources={observedSources}
          failures={failures}
          captcha={captcha}
          unavailable={unavailable}
        />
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
      health={health}
      healthError={healthError}
      overviewError={overviewError}
      hasOverview={Boolean(overview)}
      loading={loading}
      lastChecked={lastChecked}
      openCaptchaCount={openCaptchaCount}
      activeScanRunning={activeScanRunning}
      reviewCount={overview?.counts?.review}
      pipelineActiveCount={pipelineSummary?.active_count ?? null}
      mainRef={mainRef}
      onRefresh={() => {
        void refresh();
        void scanWorkspace.refresh();
      }}
      onChangeTheme={changeTheme}
    >
      {canRenderWithoutOverview ? (
        content
      ) : (
        <Panel title={loading ? "Starting CriticalCare" : "Local service readiness"}>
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
