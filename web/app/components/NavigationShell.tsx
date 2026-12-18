"use client";

import {
  Activity,
  BadgeIndianRupee,
  Briefcase,
  Building2,
  CircleCheck,
  CircleHelp,
  ClipboardCheck,
  FileText,
  Gauge,
  HeartPulse,
  Layers3,
  LayoutGrid,
  Menu,
  Moon,
  Radar,
  RefreshCw,
  Settings2,
  ShieldCheck,
  Sun,
  TriangleAlert,
  X,
} from "lucide-react";
import { Fragment, useEffect, useState, type ReactNode, type RefObject } from "react";
import { Badge, TextLink, type Tone } from "../dashboard-ui";
import { timeFormat } from "../lib/format";
import type { Health, NavLink, NavViewKey } from "../lib/types";

export const navigation: NavLink[] = [
  { key: "overview", label: "Overview", icon: LayoutGrid, group: "Workspace" },
  { key: "tenders", label: "Tenders", icon: FileText, group: "Workspace" },
  { key: "pipeline", label: "Bid Pipeline", icon: Briefcase, group: "Workspace" },
  { key: "rate-contracts", label: "Rate Contracts", icon: BadgeIndianRupee, group: "Workspace" },
  { key: "scan-monitor", label: "Scan Monitor", icon: Radar, group: "Operations" },
  { key: "review-queue", label: "Review Queue", icon: ClipboardCheck, group: "Operations" },
  { key: "assistance", label: "Human Assistance", icon: CircleHelp, group: "Operations" },
  { key: "institutions", label: "Institutions", icon: Building2, group: "Directory & System" },
  { key: "coverage", label: "Coverage & Recovery", icon: Layers3, group: "Directory & System" },
  { key: "activity", label: "Activity", icon: Activity, group: "Directory & System" },
  { key: "insights", label: "Insights", icon: Gauge, group: "Directory & System" },
  { key: "settings", label: "Settings", icon: Settings2, group: "Directory & System" },
];

const navGroups: readonly NavLink["group"][] = [
  "Workspace",
  "Operations",
  "Directory & System",
];

export const viewSubtitles: Record<NavViewKey, string> = {
  overview: "Discovered and verified medical equipment procurement across six target regions.",
  tenders: "Find and inspect tender records stored in the local database.",
  pipeline: "Track Shortlisted, Preparing Docs, Quoted, Won, Lost, and No Bid tenders in one place.",
  "rate-contracts": "HMSCL approved rate contracts, vendor pricing, and validity windows.",
  "scan-monitor": "Run a scan and monitor saved listing checkpoints.",
  "review-queue": "Inspect records that require evidence or manual review.",
  institutions: "Explore the buyers and delivery institutions identified in tender records.",
  coverage: "Inspect official sources, observed access and recovery status.",
  assistance: "Solve live portal CAPTCHAs and monitor human verification sessions.",
  activity: "Review events recorded by the local scanner.",
  insights: "Explore verified opportunities, source yield and the verification backlog.",
  settings: "Manage your display preference, storage, scan schedule, and local service readiness.",
};

type NavigationShellProps = {
  view: NavViewKey;
  health: Health | null;
  healthError: boolean;
  overviewError: boolean;
  hasOverview: boolean;
  loading: boolean;
  lastChecked: string | null;
  openCaptchaCount: number;
  activeScanRunning: boolean;
  reviewCount?: number | null;
  pipelineActiveCount?: number | null;
  mainRef: RefObject<HTMLElement | null>;
  onRefresh: () => void;
  onChangeTheme: (next: string) => void;
  children: ReactNode;
};

export function NavigationShell({
  view,
  health,
  healthError,
  overviewError,
  hasOverview,
  loading,
  lastChecked,
  openCaptchaCount,
  activeScanRunning,
  reviewCount,
  pipelineActiveCount,
  mainRef,
  onRefresh,
  onChangeTheme,
  children,
}: NavigationShellProps) {
  const [mobile, setMobile] = useState(false);

  useEffect(() => {
    setMobile(false);
  }, [view]);

  useEffect(() => {
    if (!mobile) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMobile(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobile]);

  const current = navigation.find((item) => item.key === view) ?? navigation[0];
  const status = healthError
    ? "Backend unreachable"
    : health?.status === "ready"
      ? "Data services ready"
      : health
        ? "Setup needed"
        : "Checking services";
  const readinessTone: Tone = healthError
    ? "bad"
    : health?.status === "ready"
      ? "ok"
      : health
        ? "warn"
        : "neutral";

  const toggleTheme = () => {
    onChangeTheme(
      getComputedStyle(document.documentElement).colorScheme === "dark" ? "light" : "dark",
    );
  };

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>

      {mobile ? (
        <button
          type="button"
          className="nav-overlay"
          aria-hidden="true"
          tabIndex={-1}
          onClick={() => setMobile(false)}
        />
      ) : null}

      <header className="top-header">
        <div className="top-bar-row">
          <div className="top-bar-inner">
            <a className="wordmark" href="#overview" onClick={() => setMobile(false)}>
              <span className="mark mark-sm">
                <HeartPulse size={18} strokeWidth={2} aria-hidden />
              </span>
              <span className="wordmark-inline-text">
                <strong>CriticalCare</strong>
                <span className="wordmark-divider" aria-hidden="true" />
                <small>Tender Intelligence</small>
              </span>
            </a>

            <div className="top-bar-utilities">
              <span className="local-pill">
                <ShieldCheck size={13} strokeWidth={1.85} aria-hidden />
                Local · macOS
              </span>
              <Badge tone={readinessTone}>{status}</Badge>
              <button
                type="button"
                className="icon-button icon-button-sm theme-button"
                aria-label="Toggle light and dark theme"
                onClick={toggleTheme}
              >
                <Moon className="moon" size={15} aria-hidden />
                <Sun className="sun" size={15} aria-hidden />
              </button>
              <button
                type="button"
                className="icon-button icon-button-sm menu-button"
                aria-expanded={mobile}
                aria-controls="workspace-navigation"
                aria-label={mobile ? "Close navigation" : "Open navigation"}
                onClick={() => setMobile(!mobile)}
              >
                {mobile ? <X size={18} aria-hidden /> : <Menu size={18} aria-hidden />}
              </button>
            </div>
          </div>
        </div>

        <nav
          id="workspace-navigation"
          aria-label="Workspace navigation"
          className={`top-nav ${mobile ? "top-nav-open" : ""}`}
        >
          <div className="top-nav-inner">
            {navGroups.map((group, groupIndex) => (
              <Fragment key={group}>
                {groupIndex > 0 ? <span className="top-nav-sep" aria-hidden="true" /> : null}
                <div className="top-nav-group">
                  <p className="top-nav-group-label">{group}</p>
                  <ul className="top-nav-links">
                    {navigation
                      .filter((item) => item.group === group)
                      .map(({ key, label, icon: Icon }) => {
                        const showPipelineBadge =
                          key === "pipeline" &&
                          typeof pipelineActiveCount === "number" &&
                          pipelineActiveCount > 0;
                        const showCaptchaBadge = key === "assistance" && openCaptchaCount > 0;
                        const showScanLive = key === "scan-monitor" && activeScanRunning;
                        const showReviewBadge =
                          key === "review-queue" && typeof reviewCount === "number" && reviewCount > 0;
                        return (
                          <li key={key}>
                            <a
                              href={`#${key}`}
                              aria-current={view === key ? "page" : undefined}
                              onClick={() => setMobile(false)}
                            >
                              <Icon size={14} strokeWidth={1.8} aria-hidden />
                              <span className="top-nav-label">{label}</span>
                              {showPipelineBadge ? (
                                <span
                                  className="nav-badge nav-badge-teal"
                                  aria-label={`${pipelineActiveCount} tracked in bid pipeline`}
                                >
                                  {pipelineActiveCount}
                                </span>
                              ) : null}
                              {showScanLive ? (
                                <span className="nav-badge nav-badge-live" aria-label="Active scan running">
                                  <span className="nav-badge-dot" aria-hidden="true" />
                                  Live
                                </span>
                              ) : null}
                              {showCaptchaBadge ? (
                                <span
                                  className="nav-badge nav-badge-warn"
                                  aria-label={`${openCaptchaCount} open CAPTCHA tasks`}
                                >
                                  {openCaptchaCount}
                                </span>
                              ) : null}
                              {showReviewBadge ? (
                                <span className="nav-badge" aria-label={`${reviewCount} pending review`}>
                                  {reviewCount}
                                </span>
                              ) : null}
                            </a>
                          </li>
                        );
                      })}
                  </ul>
                </div>
              </Fragment>
            ))}
          </div>
        </nav>
      </header>

      <div className="workspace-main">
        <main className="workspace-content" id="main-content" tabIndex={-1} ref={mainRef}>
          <div className="page-heading">
            <div className="page-heading-text">
              <h1>{current.label}</h1>
              <p>{viewSubtitles[view]}</p>
            </div>
            <div className="page-actions">
              {lastChecked ? (
                <span className="last-checked">
                  Checked {timeFormat.format(new Date(lastChecked))} IST
                </span>
              ) : null}
              <button
                type="button"
                className="button refresh-button"
                disabled={loading}
                onClick={onRefresh}
              >
                <RefreshCw size={15} className={loading ? "spinning" : ""} aria-hidden />
                {loading ? "Checking…" : "Refresh"}
              </button>
            </div>
          </div>

          {healthError || overviewError || health?.status === "degraded" ? (
            <div className="readiness-alert" role="status">
              <span className="alert-icon">
                <TriangleAlert size={19} strokeWidth={1.75} aria-hidden />
              </span>
              <div>
                <strong>
                  {healthError
                    ? "Local backend is unreachable"
                    : overviewError
                      ? "Tender data could not be refreshed"
                      : "Some local services need attention"}
                </strong>
                <p>
                  {healthError
                    ? "Run start.command from the project folder, then refresh this page."
                    : overviewError
                      ? "Check the local API and database readiness, then refresh."
                      : health?.checks.find((check) =>
                          ["failed", "warning", "waiting"].includes(check.status),
                        )?.detail ?? "Open Settings to inspect local service checks."}
                  {(healthError || overviewError) && hasOverview
                    ? " Counts are from the last available response."
                    : ""}
                </p>
              </div>
              <div className="inline-banner-actions">
                <button
                  type="button"
                  className="button button-sm"
                  disabled={loading}
                  onClick={onRefresh}
                >
                  <RefreshCw size={14} aria-hidden />
                  Retry
                </button>
                {view !== "settings" ? <TextLink to="settings">Check readiness</TextLink> : null}
              </div>
            </div>
          ) : null}

          <div className="page-content" id={view}>
            {children}
          </div>

          <footer className="page-footer">
            <span>
              <CircleCheck size={14} strokeWidth={1.8} aria-hidden /> Official-source data when verified
            </span>
            <TextLink to="coverage">Coverage and recovery</TextLink>
          </footer>
        </main>
      </div>
    </div>
  );
}
