"use client";

import {
  Activity, ArrowDown, ArrowUp, ArrowUpRight, Building2, CalendarClock,
  CircleCheck, CircleHelp, ClipboardCheck, Download, FileSearch, FileText,
  Gauge, HeartPulse, Layers3, LayoutGrid, MapPin, Menu, Monitor,
  Moon, Radar, RefreshCw, ScanLine, Search, Settings2, ShieldCheck, Sun, Syringe, TriangleAlert,
  X, Zap, type LucideIcon,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { Badge, Empty, Panel, TextLink, count, keyOf, labelOf, numberFormat, safeSource, statusTone, type Source, type Tone } from "./dashboard-ui";
import { ScanMonitor, ScanTimeline, SourceRecovery, scanMode, useScanWorkspace } from "./scan-workspace";
import { ManualTenderImport, TenderEvidence } from "./tender-evidence";
import { ScanAssistance } from "./scan-assistance";
import { StorageSettings } from "./storage-settings";
import { TenderInsights } from "./tender-insights";
import { CoverageMatrix, SourceRequirements } from "./coverage-matrix";
import { AttachmentMonitor } from "./attachment-monitor";
import { ScanSchedule } from "./scan-schedule";
import { VerificationJobs } from "./verification-jobs";
import { DispositionExplanation, TenderLifecycle, TenderReasons, TenderStatusTabs, defaultTenderSelection, readTenderSelection, tenderHref, tenderScopeLabel, verificationLabel, type TenderCounts, type TenderSelection } from "./tender-visibility";

type Check = { name: string; status: string; detail: string };
type RuntimeIdentity = {
  canonical_project_path: string;
  git_revision: string;
  backend_version: string;
  alembic_revision: string;
  parser_version: string;
  worker_identity: string;
  database_identity: string;
};
type Health = { status: "ready" | "degraded"; checks: Check[]; runtime_identity?: RuntimeIdentity };
type Dimension = { key: string; label: string; active?: number | null; candidates?: number | null; confirmed?: number | null };
type TenderDimensions = {
  equipment?: string;
  geography?: string;
  lifecycle?: string;
  workflow?: string;
  legal?: string;
};
type Tender = {
  key?: string; id: string; title: string; source: string; published: string | null; deadline: string | null;
  url: string | null; region: string | null; category: string | null; status: string;
  buyer?: string | null; institution?: string | null; quantity?: number | null; checked?: string | null;
  listing_reference_only?: boolean; synthesized_title?: boolean; deadline_date?: string | null;
  reported_deadline_date?: string | null; buckets: string[]; verification_reasons: string[];
  submission_opens_at?: string | null; submission_closes_at?: string | null;
  submission_window_checked_at?: string | null; submission_window_url?: string | null;
  procurement_stage?: string | null;
  gte_reported_closing?: string | null;
  original_closing_under_review?: string | null;
  review_under?: string | null;
  equipment_verification: string; geography_verification: string; deadline_verification: string;
  confirmed_relevant?: boolean; recently_discovered?: boolean; recently_extended?: boolean;
  candidate_category_keys?: string[]; confirmed_category_keys?: string[]; region_keys?: string[];
  verified_equipment_regions?: Record<string, string[]>;
  material_review?: boolean; closing_24h?: boolean; closing_3?: boolean; closing_7?: boolean; closing_14?: boolean;
  primary_disposition?: string | null;
  dimensions?: TenderDimensions | null;
  secondary_badges?: string[];
  confirmed_equipment?: boolean;
  target_region_confirmed?: boolean;
  watchlist_buyer?: string | null;
  disposition_explanation?: string;
};
type Counts = Partial<Record<"active" | "closing_24h" | "closing_3" | "closing_7" | "closing_14" | "review" |
  "newly_discovered" | "recently_extended" | "source_failures" | "captcha_required", number | null>>;
type Scan = { status: string; detail?: string; updated_at?: string };
type Overview = {
  counts: Counts; categories: Dimension[]; regions: Dimension[]; sources: Source[]; tenders?: Tender[];
  buckets: TenderCounts;
  confirmed_relevant?: number | null;
  confirmed_equipment?: number | null;
  target_region_confirmed?: number | null;
  disposition_counts?: Partial<Record<string, number | null>>;
  scan?: Scan | null; scan_status?: string | null; status?: string; detail?: string;
  coverage?: {
    observed_sources: number; source_failures: number; captcha_required: number;
    newly_discovered: number; recently_extended: number;
    material_review?: number; last_successful_scan?: string | null; last_official_verification?: string | null;
    scan_schedule?: string;
  };
};
type NavLink = { key: string; label: string; icon: LucideIcon; group: string };
const navigation: NavLink[] = [
  { key: "overview", label: "Overview", icon: LayoutGrid, group: "Workspace" },
  { key: "tenders", label: "Tenders", icon: FileText, group: "Workspace" },
  { key: "scan-monitor", label: "Scan Monitor", icon: Radar, group: "Workspace" },
  { key: "review-queue", label: "Review Queue", icon: ClipboardCheck, group: "Workspace" },
  { key: "institutions", label: "Institutions", icon: Building2, group: "Intelligence" },
  { key: "coverage", label: "Coverage & Recovery", icon: Layers3, group: "Intelligence" },
  { key: "assistance", label: "Human Assistance", icon: CircleHelp, group: "Intelligence" },
  { key: "activity", label: "Activity", icon: Activity, group: "Intelligence" },
  { key: "insights", label: "Insights", icon: Gauge, group: "Intelligence" },
  { key: "settings", label: "Settings", icon: Settings2, group: "Preferences" },
];

const equipment = [
  { key: "ventilators", label: "Ventilators", icon: Activity },
  { key: "defibrillators", label: "Defibrillators", icon: Zap },
  { key: "patient_monitors", label: "Patient monitors", icon: Monitor },
  { key: "c_arms", label: "C-arm imaging", icon: ScanLine },
  { key: "pumps", label: "Syringe and infusion pumps", icon: Syringe },
];
const targetRegions = [
  { key: "punjab", label: "Punjab" },
  { key: "chandigarh", label: "Chandigarh" },
  { key: "himachal_pradesh", label: "Himachal Pradesh" },
  { key: "jammu_kashmir", label: "Jammu and Kashmir" },
  { key: "haryana", label: "Haryana" },
  { key: "uttarakhand", label: "Uttarakhand" },
];

const reviewStatuses = ["review", "pending_review", "needs_review", "unresolved", "unknown"];

const dateFormat = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeZone: "Asia/Kolkata" });
const timeFormat = new Intl.DateTimeFormat("en-IN", { timeStyle: "medium", timeZone: "Asia/Kolkata" });
const deadlineFormat = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" });
const dateKeyFormat = new Intl.DateTimeFormat("sv-SE", { dateStyle: "short", timeZone: "Asia/Kolkata" });
const EMPTY_TENDERS: Tender[] = [];

function tenderStatus(value: string) {
  return reviewStatuses.includes(keyOf(value)) ? "Needs review" : labelOf(value);
}

function tenderIsListingOnly(tender: Tender) {
  return tender.listing_reference_only ?? (tender.id.startsWith("listing:") || (
    reviewStatuses.includes(keyOf(tender.status)) && tender.id.toLowerCase().endsWith(".pdf")
  ));
}

function formattedDate(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : dateFormat.format(date);
}

function deadlineDate(tender: Tender) {
  if (tender.deadline_date) return tender.deadline_date;
  if (!tender.deadline) return null;
  const date = new Date(tender.deadline);
  return Number.isNaN(date.getTime()) ? null : dateKeyFormat.format(date);
}

function displayedDeadline(tender: Tender) {
  if (tender.original_closing_under_review || tender.gte_reported_closing && tender.deadline_verification === "conflicting") return "Closing time under review";
  if (tender.deadline) {
    const date = new Date(tender.deadline);
    return Number.isNaN(date.getTime()) ? tender.deadline : `${deadlineFormat.format(date)} IST`;
  }
  if (tender.deadline_verification === "published_window" && tender.submission_closes_at) {
    return submissionTime(tender.submission_closes_at);
  }
  if (tender.deadline_date) return formattedDate(tender.deadline_date);
  if (tender.reported_deadline_date) return `${formattedDate(tender.reported_deadline_date)} (listed)`;
  return "Deadline unknown";
}

function submissionTime(value: string) {
  return `${deadlineFormat.format(new Date(value))} IST`;
}

function deadlineNote(tender: Tender) {
  if (tender.deadline_verification === "published_window") return "Published submission window";
  if (tender.deadline) return null;
  if (tender.deadline_date) return "Time unverified";
  if (tender.reported_deadline_date) return "Listed date pending verification";
  return null;
}

function daysRemaining(tender: Tender) {
  const date = deadlineDate(tender);
  if (!date) return "—";
  const days = Math.round((Date.parse(date) - Date.parse(dateKeyFormat.format(new Date()))) / 86_400_000);
  return Number.isNaN(days) ? "—" : String(days);
}

function Metric({ title, value, unavailable, icon: Icon, prominent = false, compact = false, detail, to }: {
  title: string; value?: number | null; unavailable: string; icon: LucideIcon; prominent?: boolean; compact?: boolean; detail?: string; to: string;
}) {
  const Element = value == null ? "article" : "a";
  const showDetail = value == null || Boolean(detail) || !compact;
  return (
    <Element href={value == null ? undefined : to} className={`metric${prominent ? " metric-primary" : ""}${compact ? " metric-compact" : ""}`}>
      <div className="metric-top"><h2>{title}</h2><span className="metric-icon"><Icon size={compact ? 15 : 17} strokeWidth={1.7} aria-hidden /></span></div>
      <div className="metric-value" aria-label={value == null ? unavailable : undefined}>{count(value)}</div>
      {showDetail ? <p>{value == null ? unavailable : detail}</p> : null}
    </Element>
  );
}

function Breakdown({ title, subtitle, rows, icon, destination, rowHref }: {
  title: string; subtitle: string; rows: (Dimension & { icon?: LucideIcon })[];
  icon?: LucideIcon; destination?: string; rowHref?: (row: Dimension) => string;
}) {
  const highest = Math.max(0, ...rows.map((row) => row.active ?? 0));
  return (
    <Panel title={title} subtitle={subtitle} action={destination ? <TextLink to={destination}>View tenders</TextLink> : null}>
      <ul className="breakdown">
        {rows.map((row) => {
          const Icon = row.icon ?? icon ?? MapPin;
          return (
            <li key={row.key}>
              <span className="row-icon"><Icon size={17} strokeWidth={1.65} aria-hidden /></span>
              <span className="dimension-label">{row.label}</span>
              {highest > 0 && row.active != null ? (
                <span className="dimension-track" aria-hidden>
                  <span style={{ width: `${100 * row.active / highest}%` }} />
                </span>
              ) : null}
              {rowHref && row.active != null ? <a className="dimension-count" href={rowHref(row)} aria-label={`${row.label}, ${count(row.active)} verified active tenders`}>{count(row.active)}</a> :
                <span className="dimension-count" aria-label={row.active == null ? "Count unavailable" : undefined}>{count(row.active)}</span>}
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

function EquipmentBreakdown({ rows }: { rows: (Dimension & { icon: LucideIcon })[] }) {
  return <Panel title="Equipment groups" subtitle="Discovered candidates and confirmed equipment" action={<TextLink to="tenders">View tenders</TextLink>}>
    <ul className="breakdown equipment-visibility">
      {rows.map(({ key, label, icon: Icon, candidates, confirmed }) => <li key={key}>
        <span className="row-icon"><Icon size={17} strokeWidth={1.65} aria-hidden /></span>
        <span className="dimension-label">{label}</span>
        <div className="equipment-visibility-counts">
          {([["Candidates", candidates, undefined], ["Confirmed", confirmed, "confirmed"]] as const).map(([countLabel, value, scope]) =>
            value == null ? <span key={countLabel} aria-label={`${label} ${countLabel.toLowerCase()} count unavailable`}><strong>—</strong><small>{countLabel}</small></span> :
            <a key={countLabel} href={tenderHref({ bucket: "discovered", category: key, scope })} aria-label={`${label}, ${count(value)} ${countLabel === "Candidates" && value === 1 ? "candidate" : countLabel.toLowerCase()}`}><strong>{count(value)}</strong><small>{countLabel}</small></a>,
          )}
        </div>
      </li>)}
    </ul>
  </Panel>;
}

function SourceList({ sources }: { sources: Source[] }) {
  if (sources.length === 0) return <Empty icon={Layers3} title="Source registry unavailable">Registry entries will appear when the local backend returns them.</Empty>;
  return (
    <ul className="source-list">
      {sources.map((source) => {
        const url = safeSource(source.url);
        return (
          <li key={source.key}>
            <span className="row-icon"><Building2 size={17} strokeWidth={1.65} aria-hidden /></span>
            <div className="source-info">
              {url ? <a href={url} target="_blank" rel="noreferrer">{source.name}<ArrowUpRight size={14} aria-hidden /></a> : <strong>{source.name}</strong>}
              {source.region ? <span>{labelOf(source.region)}</span> : null}
              {source.detail ? <p>{source.detail}</p> : null}
            </div>
            <Badge tone={statusTone[keyOf(source.status)]}>{labelOf(source.status)}</Badge>
          </li>
        );
      })}
    </ul>
  );
}

function formatDiagnosticReport(health: Health): string {
  const lines = [
    `CriticalCare Tender Intelligence — Local Diagnostic Report`,
    `Status: ${health.status}`,
  ];
  if (health.runtime_identity) {
    const id = health.runtime_identity;
    lines.push(
      `Canonical project path: ${id.canonical_project_path}`,
      `Git revision: ${id.git_revision}`,
      `Backend version: ${id.backend_version}`,
      `Alembic revision: ${id.alembic_revision}`,
      `Parser version: ${id.parser_version}`,
      `Worker identity: ${id.worker_identity}`,
      `Database identity: ${id.database_identity}`,
    );
  }
  lines.push("Checks:");
  for (const check of health.checks) {
    lines.push(`- ${check.name} [${check.status}]: ${check.detail}`);
  }
  return lines.join("\n");
}

function SystemChecks({ health }: { health: Health | null }) {
  const [copied, setCopied] = useState("");

  if (!health?.checks.length) {
    return <Empty icon={ShieldCheck} title="Readiness checks unavailable">Start the local application and select Refresh to check its services.</Empty>;
  }

  async function copyReport() {
    if (!health) return;
    try {
      await navigator.clipboard.writeText(formatDiagnosticReport(health));
      setCopied("Diagnostic report copied.");
    } catch {
      setCopied("Clipboard access unavailable.");
    }
  }

  const identity = health.runtime_identity;

  return (
    <>
      <ul className="checks">
        {health.checks.map((check) => (
          <li key={check.name}>
            <div><strong>{labelOf(check.name)}</strong><p>{check.detail}</p></div>
            <Badge tone={statusTone[keyOf(check.status)]}>{labelOf(check.status)}</Badge>
          </li>
        ))}
      </ul>
      {identity ? (
        <details style={{ marginTop: "0.75rem" }}>
          <summary>Runtime identity · {identity.alembic_revision} · {identity.parser_version}</summary>
          <dl className="storage-readouts" style={{ marginTop: "0.5rem" }}>
            <div><dt>Project path</dt><dd><code>{identity.canonical_project_path}</code></dd></div>
            <div><dt>Git revision</dt><dd><code>{identity.git_revision}</code></dd></div>
            <div><dt>Backend version</dt><dd>{identity.backend_version}</dd></div>
            <div><dt>Alembic revision</dt><dd><code>{identity.alembic_revision}</code></dd></div>
            <div><dt>Parser version</dt><dd><code>{identity.parser_version}</code></dd></div>
            <div><dt>Worker identity</dt><dd>{identity.worker_identity}</dd></div>
            <div><dt>Database identity</dt><dd>{identity.database_identity}</dd></div>
          </dl>
        </details>
      ) : null}
      <div className="storage-actions" style={{ marginTop: "0.75rem" }}>
        <button className="button" type="button" onClick={() => void copyReport()}>Copy Diagnostic Report</button>
        {copied ? <span role="status" className="panel-note">{copied}</span> : null}
      </div>
    </>
  );
}

function quoteCsv(value: string | number | null | undefined) {
  const text = value == null ? "" : String(value);
  const safe = /^[\s]*[=+@-]/.test(text) ? `'${text}` : text;
  return `"${safe.replaceAll('"', '""')}"`;
}

function downloadTenderExport(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function exportCsv(rows: Tender[]) {
  const fields = [
    ["Tender title", "Equipment category", "Tender ID or listing reference", "Buyer", "Institution", "Region", "Quantity", "Publication date", "Effective deadline", "Verification status", "Source", "Last checked", "Official URL", "Reference type", "Title source", "GTE listing closing time", "Document closing time under review"],
    ...rows.map((tender) => [tender.title, tender.category, tender.id, tender.buyer, tender.institution, tender.region, tender.quantity, tender.published, tender.deadline ?? tender.deadline_date, tender.status, tender.source, tender.checked, tender.url, tenderIsListingOnly(tender) ? "Listing reference" : "Tender ID", tender.synthesized_title ? "Generated summary" : "", tender.gte_reported_closing, tender.original_closing_under_review]),
  ];
  const csv = fields.map((row) => row.map(quoteCsv).join(",")).join("\r\n");
  downloadTenderExport(new Blob([csv], { type: "text/csv;charset=utf-8" }), "criticalcare-tenders.csv");
}

function TenderDetails({ tender, regions, onClose, onChanged, onOpenPrimary }: {
  tender: Tender; regions: Dimension[]; onClose: () => void; onChanged: () => void; onOpenPrimary?: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialog.current?.showModal(); }, []);
  const url = safeSource(tender.url);
  const submissionSource = safeSource(tender.submission_window_url ?? null);
  const details = [
    [tenderIsListingOnly(tender) ? "Provisional listing reference" : "Tender ID", tender.id], ["Equipment", tender.category], ["Buyer", tender.buyer],
    ["Institution", tender.institution],
    ...(tender.watchlist_buyer ? [["Watchlist buyer", tender.watchlist_buyer]] : []),
    ["Region", tender.region ?? "Region unverified"], ["Quantity", tender.quantity ?? "Quantity unknown"],
    ["Published", tender.published ? formattedDate(tender.published) : "Publication date unknown"], ["Deadline", displayedDeadline(tender)],
    ...(tender.procurement_stage ? [["Procurement stage", tender.procurement_stage]] : []),
    ...(tender.gte_reported_closing ? [["GTE listing closing time", tender.gte_reported_closing]] : []),
    ...(tender.original_closing_under_review ? [["Document closing under review",
      /^\d{4}-\d{2}-\d{2}$/.test(tender.original_closing_under_review)
        ? formattedDate(tender.original_closing_under_review)
        : submissionTime(tender.original_closing_under_review)]] : []),
    ...(tender.submission_opens_at && tender.submission_closes_at ? [
      ["Published submission opens", submissionTime(tender.submission_opens_at)],
      ["Published submission closes", submissionTime(tender.submission_closes_at)],
      ["Submission window checked", tender.submission_window_checked_at ? submissionTime(tender.submission_window_checked_at) : null],
    ] : []),
    ...(tender.primary_disposition ? [["Primary disposition", labelOf(tender.primary_disposition)]] : []),
    ["Equipment verification", verificationLabel(tender.dimensions?.equipment ?? tender.equipment_verification)],
    ["Delivery region verification", verificationLabel(tender.dimensions?.geography ?? tender.geography_verification)],
    ["Deadline verification", verificationLabel(tender.deadline_verification)],
    ...(tender.dimensions?.lifecycle ? [["Lifecycle stage", labelOf(tender.dimensions.lifecycle)]] : []),
    ...(tender.dimensions?.workflow ? [["Workflow state", labelOf(tender.dimensions.workflow)]] : []),
    ...(tender.dimensions?.legal ? [["Legal verification", labelOf(tender.dimensions.legal)]] : []),
    ["Source", tender.source], ["Last checked", tender.checked ? formattedDate(tender.checked) : "Pending official check"],
  ];
  return (
    <dialog ref={dialog} className="tender-dialog" onCancel={onClose} aria-labelledby="tender-detail-title">
      <header><h2 id="tender-detail-title">{tender.title}</h2><button className="icon-button" type="button" aria-label="Close tender details" onClick={onClose}><X size={19} /></button></header>
      <TenderLifecycle buckets={tender.buckets} primaryDisposition={tender.primary_disposition} />
      <DispositionExplanation explanation={tender.disposition_explanation} />
      {tender.synthesized_title ? <p className="tender-context">Short label generated from the official listing.</p> : null}
      {deadlineNote(tender) ? <p className="tender-context">{deadlineNote(tender)}</p> : null}
      <dl>{details.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? "Unknown"}</dd></div>)}</dl>
      {submissionSource ? <a className="text-link" href={submissionSource}
        target="_blank" rel="noreferrer">Official submission window</a> : null}
      <TenderReasons reasons={tender.verification_reasons} />
      {onOpenPrimary ? <button className="button" type="button" onClick={onOpenPrimary}>Open primary review</button> : null}
      {tender.id === "GEM/2026/B/8005002" && tender.material_review && !tender.review_under ? <section className="tender-reasons-section">
        <h3>Questions awaiting buyer clarification</h3>
        <ul className="tender-reasons">
          <li>Does the revised ATC page 1 require a maximum flow of 1,200 mL/h, or must the pump also satisfy the GeM catalog values of 1,500 or 2,000 mL/h or higher? Confirm how clause 7 applies to bolus flow.</li>
          <li>Should the CAMC quote follow the revised 3–5% range in clause 16 of the ATC, including GST?</li>
        </ul>
        <a className="text-link" href="https://aiimsrishikesh.edu.in/images/upload_documents/GeM-Bidding-Corr-9856752-3.pdf" target="_blank" rel="noreferrer">Official 4 November corrigendum</a>
      </section> : null}
      {url ? <a className="text-link" href={url} target="_blank" rel="noreferrer">Open official notice <ArrowUpRight size={15} /></a> : null}
      {tender.key ? <TenderEvidence tenderId={tender.key} regions={regions} key={tender.key} onChanged={onChanged} /> : null}
    </dialog>
  );
}

const pageSize = 12;
const tableFields = [
  ["title", "Tender title"], ["category", "Equipment"], ["id", "ID / listing reference"], ["buyer", "Buyer"],
  ["institution", "Institution"], ["region", "Region"], ["quantity", "Total quantity"], ["published", "Published"],
  ["deadline", "Deadline"], ["remaining", "Days left"], ["status", "Verification"], ["source", "Source"], ["checked", "Last checked"],
] as const;
type TableSort = (typeof tableFields)[number][0];
const tenderFilterSelects = [
  ["region", "Region"], ["source", "Source"], ["buyer", "Buyer"],
  ["institution", "Institution"], ["status", "Verification status"],
] as const;
type TenderFilters = {
  query: string; exactReference: boolean; categories: string[];
  region: string; source: string; buyer: string; institution: string; watchlist: string; status: string;
  deadlineFrom: string; deadlineTo: string;
};
type TenderSort = { key: TableSort; reverse: boolean };
type SavedTenderView = { name: string; filters: TenderFilters; sort: TenderSort; tenderHash?: string };
const defaultFilters: TenderFilters = {
  query: "", exactReference: false, categories: [], region: "", source: "",
  buyer: "", institution: "", watchlist: "", status: "", deadlineFrom: "", deadlineTo: "",
};
const defaultSort: TenderSort = { key: "deadline", reverse: false };
const excelRowLimit = 10_000;

function savedViewsFromStorage(key: string): SavedTenderView[] {
  try {
    const saved: unknown = JSON.parse(window.localStorage.getItem(key) ?? "[]");
    if (!Array.isArray(saved)) return [];
    return saved.flatMap((entry) => {
      if (typeof entry?.name !== "string" || !entry.name) return [];
      if (entry.tenderHash !== undefined && typeof entry.tenderHash !== "string") return [];
      if (!entry.filters || typeof entry.filters !== "object") return [];
      const hydrated = { ...defaultFilters, ...entry.filters };
      const validFilters = Object.entries(defaultFilters).every(([field, initial]) =>
        Array.isArray(initial)
          ? Array.isArray(hydrated[field]) && hydrated[field].every((value: unknown) => typeof value === "string")
          : typeof hydrated[field] === typeof initial,
      );
      if (!validFilters || typeof entry.sort?.reverse !== "boolean" || !tableFields.some(([field]) => field === entry.sort.key)) return [];
      return [{ name: entry.name, filters: hydrated as TenderFilters, sort: entry.sort as TenderSort, ...(entry.tenderHash ? { tenderHash: entry.tenderHash } : {}) }];
    });
  } catch {
    return [];
  }
}

function splitValues(value?: string | null) {
  return value?.split(", ").filter(Boolean) ?? [];
}

function useTenderSearch(query: string, exact: boolean) {
  const [result, setResult] = useState<{ query: string; ranks: Map<string, number> } | null>(null);
  useEffect(() => {
    if (!query || exact) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(`/backend/tenders/search?q=${encodeURIComponent(query)}`, {
          cache: "no-store", signal: controller.signal,
        });
        if (!response.ok) return;
        const data: { ids: string[] } = await response.json();
        if (!controller.signal.aborted) {
          setResult({ query, ranks: new Map(data.ids.map((id, index) => [id, index])) });
        }
      } catch {
        // Local matching remains available while PostgreSQL search is unavailable.
      }
    }, 250);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [query, exact]);
  return !exact && result?.query === query ? result.ranks : null;
}

type RegisterState = "loading" | "unavailable" | "stale" | "ready";

function selectionMatches(tender: Tender, selection: TenderSelection) {
  const inBucket = tender.buckets.includes(selection.bucket)
    || (selection.bucket !== "discovered" && tender.primary_disposition === selection.bucket);
  if (!inBucket) return false;
  const { category, region, scope } = selection;
  if (selection.bucket === "verified_active" && tender.verified_equipment_regions) {
    const links = tender.verified_equipment_regions;
    if (category && !(category in links)) return false;
    if (region && !(category ? links[category] : Object.values(links).flat()).includes(region)) return false;
  } else {
    if (region && !tender.region_keys?.includes(region)) return false;
    if (category && !((scope === "confirmed" || scope === "target_confirmed") ? tender.confirmed_category_keys : tender.candidate_category_keys)?.includes(category)) return false;
  }
  if (scope === "confirmed") return Boolean(tender.confirmed_equipment ?? tender.confirmed_relevant);
  if (scope === "target_confirmed") {
    return Boolean(
      tender.target_region_confirmed ?? (
        (tender.confirmed_equipment ?? tender.confirmed_relevant) &&
        ((tender.region_keys?.length ?? 0) > 0 || Object.keys(tender.verified_equipment_regions ?? {}).length > 0)
      ),
    );
  }
  if (scope === "watchlist") return Boolean(tender.watchlist_buyer);
  if (scope) return Boolean(tender[scope]);
  return true;
}

function RegisterEmpty({ state, filtered, reviewOnly, selection, discovered, awaiting, scanStatus, scanUnavailable, hasSourceIssues, onClear, onRefresh }: {
  state: RegisterState; filtered: boolean; reviewOnly: boolean; selection: TenderSelection; discovered?: number | null;
  awaiting?: number | null; scanStatus: string | null; scanUnavailable: boolean; hasSourceIssues: boolean;
  onClear: () => void; onRefresh: () => void;
}) {
  if (state === "loading") return <Empty title="Loading tender records">Reading the local register.</Empty>;
  if (state === "unavailable" || state === "stale") return <Empty title="Tender data unavailable">
    The local API could not return current tender records. Check the backend and database readiness.
    <span className="tender-empty-action"><button type="button" className="button" onClick={onRefresh}>Retry loading tenders</button></span>
  </Empty>;
  if (filtered) return <Empty title="No matching tenders">Change your search or clear the current filters.
    <span className="tender-empty-action"><button type="button" className="button" onClick={onClear}>Clear tender filters</button></span>
  </Empty>;
  if (reviewOnly) return <Empty title="No stored review candidates">Open the tender register to inspect all discovered candidates.
    <span className="tender-empty-action"><TextLink to="tenders">All Discovered</TextLink></span>
  </Empty>;
  if (selection.bucket === "verified_active" && (awaiting ?? 0) > 0) return <Empty title="Candidates await verification">
    No verified active tenders were found in the checked scope. Open the candidates to see which requirements remain.
    <span className="tender-empty-action"><TextLink to={tenderHref({ bucket: "awaiting_verification" }).slice(1)}>Awaiting Verification</TextLink></span>
    {hasSourceIssues ? <span className="tender-empty-action"><TextLink to="coverage">Check source access and recovery</TextLink></span> : null}
  </Empty>;
  if (scanStatus && ["queued", "running", "retrying", "pausing", "cancelling"].includes(keyOf(scanStatus))) return <Empty title="A scan is in progress">
    Candidates appear as the scanner saves results.
    <span className="tender-empty-action"><TextLink to="scan-monitor">Open Scan Monitor</TextLink></span>
  </Empty>;
  if (hasSourceIssues) return <Empty title="Some sources could not be checked">
    No tenders match this status in the available source results. Review access blocks and retryable failures.
    <span className="tender-empty-action"><TextLink to="coverage">Open Coverage &amp; Recovery</TextLink></span>
  </Empty>;
  if (!discovered && !scanStatus) return <Empty title={scanUnavailable ? "Scan status unavailable" : "No scan has been run"}>
    {scanUnavailable ? "Check the Scan Monitor for current access to scan history." : "Start a scan to discover candidates from official sources."}
    <span className="tender-empty-action"><TextLink to="scan-monitor">Open Scan Monitor</TextLink></span>
  </Empty>;
  if (selection.bucket === "verified_active") return <Empty title="No qualifying verified active tenders">
    The checked scope has no tenders with sufficient evidence of current active procurement.
    <span className="tender-empty-action"><TextLink to="tenders">All Discovered</TextLink></span>
  </Empty>;
  return <Empty title={selection.bucket === "discovered" ? "No candidates found in the checked scope" : "No tenders with this status"}>
    Inspect the latest scan to see which sources and pages were checked.
    <span className="tender-empty-action"><TextLink to="scan-monitor">Open Scan Monitor</TextLink></span>
  </Empty>;
}

function TenderTable({ tenders, categories, regions, state, counts, selection, scanStatus, scanUnavailable, hasSourceIssues, reviewOnly = false, onChanged }: {
  tenders: Tender[]; categories: Dimension[]; regions: Dimension[]; state: RegisterState;
  counts: TenderCounts; selection: TenderSelection; scanStatus: string | null; scanUnavailable: boolean; hasSourceIssues: boolean;
  reviewOnly?: boolean; onChanged: () => void;
}) {
  const [filters, setFilters] = useState(defaultFilters);
  const [sort, setSort] = useState(defaultSort);
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<Tender | null>(null);
  const [views, setViews] = useState<SavedTenderView[]>([]);
  const [viewName, setViewName] = useState("");
  const [selectedView, setSelectedView] = useState("");
  const [viewMessage, setViewMessage] = useState("");
  const [excelLoading, setExcelLoading] = useState(false);
  const [exportError, setExportError] = useState("");
  const storageKey = reviewOnly ? "criticalcare-review-views-v1" : "criticalcare-tender-views-v1";
  useEffect(() => { setViews(savedViewsFromStorage(storageKey)); }, [storageKey]);
  const currentHash = tenderHref(selection);
  useEffect(() => { setPage(0); }, [currentHash]);
  const scopeLabel = tenderScopeLabel(selection,
    selection.category && (categories.find((category) => category.key === selection.category)?.label ?? labelOf(selection.category)),
    selection.region && (regions.find((region) => region.key === selection.region)?.label ?? labelOf(selection.region)));

  const search = filters.query.toLowerCase().trim();
  const terms = search ? search.split(/\s+/) : [];
  const searchRanks = useTenderSearch(search, filters.exactReference);
  const selectedTenders = reviewOnly ? tenders : tenders.filter((tender) => selectionMatches(tender, selection));
  const watchlistOptions = [...new Set([
    ...selectedTenders.flatMap((row) => row.watchlist_buyer ? [row.watchlist_buyer] : []),
    ...(filters.watchlist && filters.watchlist !== "__any__" ? [filters.watchlist] : []),
  ])].sort((a, b) => a.localeCompare(b, "en-IN"));
  const optionValues = (key: (typeof tenderFilterSelects)[number][0] | "category") => {
    const chosen = key === "category" ? filters.categories : [filters[key]];
    const observed = selectedTenders.flatMap((row) => {
      if (key === "category" || key === "region") return splitValues(row[key]);
      const value = row[key];
      return value ? [value] : [];
    });
    return [...new Set([...observed, ...chosen])].filter(Boolean).sort((a, b) => a.localeCompare(b, "en-IN"));
  };
  const field = (tender: Tender, key: TableSort) => key === "remaining" || key === "deadline" ? deadlineDate(tender) : tender[key];
  const filtered = selectedTenders.filter((tender) => {
    if (filters.exactReference && search && tender.id.toLowerCase() !== search) return false;
    if (filters.categories.length && !splitValues(tender.category).some((value) => filters.categories.includes(value))) return false;
    if (filters.region && !splitValues(tender.region).includes(filters.region)) return false;
    if (filters.watchlist === "__any__" && !tender.watchlist_buyer) return false;
    if (filters.watchlist && filters.watchlist !== "__any__" && tender.watchlist_buyer !== filters.watchlist) return false;
    if (tenderFilterSelects.some(([key]) => key !== "region" && filters[key] && filters[key] !== tender[key])) return false;
    if (filters.deadlineFrom || filters.deadlineTo) {
      const date = deadlineDate(tender);
      if (!date || (filters.deadlineFrom && date < filters.deadlineFrom) || (filters.deadlineTo && date > filters.deadlineTo)) return false;
    }
    if (filters.exactReference || !search || (tender.key && searchRanks?.has(tender.key))) return true;
    const searchable = [tender.title, tender.id, tender.source, tender.buyer, tender.institution, tender.watchlist_buyer, tender.category, tender.region, tender.disposition_explanation].filter(Boolean).join(" ").toLowerCase();
    return terms.every((term) => searchable.includes(term));
  }).sort((left, right) => {
    if (search) {
      const leftExact = left.id.toLowerCase() === search;
      const rightExact = right.id.toLowerCase() === search;
      if (leftExact !== rightExact) return leftExact ? -1 : 1;
      if (searchRanks && searchRanks.size > 0) {
        const lr = left.key ? searchRanks.get(left.key) : undefined;
        const rr = right.key ? searchRanks.get(right.key) : undefined;
        if (lr != null && rr != null && lr !== rr) return lr - rr;
        if (lr != null || rr != null) return lr != null ? -1 : 1;
      }
    }
    const a = field(left, sort.key);
    const b = field(right, sort.key);
    if (a == null || b == null) return a == null ? (b == null ? 0 : 1) : -1;
    const direction = sort.reverse ? -1 : 1;
    return direction * String(a).localeCompare(String(b), "en-IN", { numeric: true });
  });
  const pageCount = Math.ceil(filtered.length / pageSize);
  const current = Math.min(page, Math.max(0, pageCount - 1));
  const hasAllKeys = filtered.every((tender) => Boolean(tender.key));
  const excelBlocked = filtered.length > excelRowLimit || !hasAllKeys;
  const hasFilters = Object.entries(filters).some(([name, value]) =>
    Array.isArray(value) ? value.length > 0 : value !== defaultFilters[name as keyof TenderFilters],
  );

  function clearFilters() {
    setFilters(defaultFilters);
    setSelectedView("");
    setPage(0);
    if (!reviewOnly && scopeLabel) window.location.hash = tenderHref({ bucket: selection.bucket });
  }

  function updateFilters(values: Partial<TenderFilters>) {
    setFilters((previous) => ({ ...previous, ...values }));
    setPage(0);
    setSelectedView("");
  }

  function persistViews(next: SavedTenderView[]) {
    setViews(next);
    try {
      window.localStorage.setItem(storageKey, JSON.stringify(next));
      return true;
    } catch {
      return false;
    }
  }

  function saveView() {
    const name = viewName.trim();
    if (!name) return;
    if (views.some((entry) => entry.name.toLowerCase() === name.toLowerCase())) {
      setViewMessage("Choose a different name for this view.");
      return;
    }
    const saved = persistViews([...views, { name, filters, sort, ...(reviewOnly ? {} : { tenderHash: currentHash }) }]);
    setSelectedView(name);
    setViewName("");
    setViewMessage(saved ? "View saved." : "View saved for this page session.");
  }

  function applyView(name: string) {
    setSelectedView(name);
    setViewMessage("");
    const view = views.find((entry) => entry.name === name);
    if (!view) return;
    setFilters(view.filters);
    setSort(view.sort);
    setPage(0);
    if (!reviewOnly) window.location.hash = view.tenderHash?.startsWith("#tenders?") ? view.tenderHash : "#tenders";
  }

  async function exportExcel() {
    if (excelLoading || !filtered.length || excelBlocked) return;
    setExcelLoading(true);
    setExportError("");
    try {
      const response = await fetch("/backend/tenders/export", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids: filtered.map((tender) => tender.key) }),
        signal: AbortSignal.timeout(30_000),
      });
      if (!response.ok) {
        const error = await response.json().catch(() => null);
        throw new Error(typeof error?.detail === "string" ? error.detail : `The export API returned HTTP ${response.status}.`);
      }
      downloadTenderExport(await response.blob(), "criticalcare-tenders.xlsx");
    } catch (error) {
      setExportError(error instanceof Error ? error.message : "The Excel export could not be downloaded.");
    } finally {
      setExcelLoading(false);
    }
  }

  return (
    <Panel title={reviewOnly ? "Review candidates" : "Tender register"} action={
      <div className="tender-export-actions">
        <button className="button" type="button" disabled={!filtered.length} onClick={() => exportCsv(filtered)}><Download size={16} aria-hidden /> Export CSV</button>
        <button className="button" type="button" disabled={!filtered.length || excelLoading || excelBlocked} onClick={() => void exportExcel()}><Download size={16} aria-hidden />{excelLoading ? "Preparing Excel…" : "Export Excel"}</button>
      </div>
    }>
      {reviewOnly ? <ManualTenderImport onImported={onChanged} /> : null}
      {!reviewOnly ? <TenderStatusTabs selection={selection} counts={counts} /> : null}
      <div id={reviewOnly ? undefined : "tender-tab-results"} role={reviewOnly ? undefined : "tabpanel"} aria-labelledby={reviewOnly ? undefined : `tender-tab-${selection.bucket}`}>
      {!reviewOnly && scopeLabel ? <div className="tender-scope">
        <strong>{scopeLabel}</strong><TextLink to={tenderHref({ bucket: selection.bucket }).slice(1)}>Clear overview selection</TextLink>
      </div> : null}
      <div className="table-tools">
        <label className="search-field"><Search size={17} aria-hidden /> <input value={filters.query} maxLength={240} placeholder="Search tenders or IDs" aria-label="Search tenders or IDs" onChange={(event) => updateFilters({ query: event.target.value })} /></label>
        <label className="tender-filter-check"><input type="checkbox" checked={filters.exactReference} onChange={(event) => updateFilters({ exactReference: event.target.checked })} />Exact reference</label>
        <button type="button" className="button" onClick={clearFilters}>Clear filters</button>
      </div>
      <details className="tender-controls">
        <summary>Filters{filters.categories.length ? ` · ${filters.categories.length} equipment groups` : ""}</summary>
        <div className="tender-filters">
          <fieldset className="tender-category-filter"><legend>Equipment groups</legend>
            {optionValues("category").length ? optionValues("category").map((category) => (
              <label className="tender-filter-check" key={category}><input type="checkbox" checked={filters.categories.includes(category)} onChange={(event) =>
                updateFilters({ categories: event.target.checked ? [...filters.categories, category] : filters.categories.filter((value) => value !== category) })} />{labelOf(category)}</label>
            )) : <p>No equipment groups recorded.</p>}
          </fieldset>
          <div className="tender-filter-grid">
            {tenderFilterSelects.map(([key, label]) => <label key={key}>{label}
              <select value={filters[key]} onChange={(event) => updateFilters({ [key]: event.target.value })}>
                <option value="">Any</option>
                {optionValues(key).map((option) => <option key={option} value={option}>{key === "status" ? tenderStatus(option) : option}</option>)}
              </select>
            </label>)}
            <label>Watchlist buyer
              <select value={filters.watchlist} onChange={(event) => updateFilters({ watchlist: event.target.value })}>
                <option value="">Any</option>
                <option value="__any__">Any watchlist buyer ({count(selectedTenders.filter((row) => Boolean(row.watchlist_buyer)).length)})</option>
                {watchlistOptions.map((option) => <option key={option} value={option}>{option}</option>)}
              </select>
            </label>
            <label>Deadline from (IST)<input type="date" value={filters.deadlineFrom} max={filters.deadlineTo || undefined} onChange={(event) => updateFilters({ deadlineFrom: event.target.value })} /></label>
            <label>Deadline to (IST)<input type="date" value={filters.deadlineTo} min={filters.deadlineFrom || undefined} onChange={(event) => updateFilters({ deadlineTo: event.target.value })} /></label>
          </div>
        </div>
      </details>
      <details className="tender-controls">
        <summary>Saved views{selectedView ? ` · ${selectedView}` : ""}</summary>
        <div className="tender-views">
          <select aria-label="Saved view" value={selectedView} onChange={(event) => applyView(event.target.value)}>
            <option value="">Choose a view</option>
            {views.map((view) => <option key={view.name} value={view.name}>{view.name}</option>)}
          </select>
          <button type="button" className="button" disabled={!selectedView} onClick={() => {
            const saved = persistViews(views.filter((entry) => entry.name !== selectedView));
            setSelectedView("");
            setViewMessage(saved ? "View removed." : "View removed for this page session.");
          }}>Remove view</button>
          <input aria-label="New view name" placeholder="New view name" maxLength={80} value={viewName} onChange={(event) => { setViewName(event.target.value); setViewMessage(""); }} />
          <button type="button" className="button" disabled={!viewName.trim()} onClick={saveView}>Save current view</button>
          {viewMessage ? <p role="status">{viewMessage}</p> : null}
        </div>
      </details>
      {exportError ? <p className="tender-table-message" role="alert">{exportError}</p> : null}
      {excelBlocked ? <p className="tender-table-message">{hasAllKeys ? "Filter to 10,000 or fewer tenders to export Excel." : "Excel export requires a stored record identifier for every result."}</p> : null}
      {filtered.length === 0 ? <RegisterEmpty state={state} filtered={hasFilters || Boolean(scopeLabel && !reviewOnly)} reviewOnly={reviewOnly}
        selection={selection} discovered={counts.discovered} awaiting={counts.awaiting_verification} scanStatus={scanStatus}
        scanUnavailable={scanUnavailable} hasSourceIssues={hasSourceIssues} onClear={clearFilters} onRefresh={onChanged} /> : (
        <>
          <div className="table-scroll" tabIndex={0} role="region" aria-label="Tender table">
            <table>
              <thead><tr>{tableFields.map(([key, label]) => <th key={key} scope="col" className={key === "quantity" || key === "remaining" ? "cell-numeric" : undefined} aria-sort={sort.key === key ? (sort.reverse ? "descending" : "ascending") : "none"}>
                <button type="button" onClick={() => { setSort({ key, reverse: sort.key === key && !sort.reverse }); setSelectedView(""); setPage(0); }}>
                  {label}{sort.key === key ? (sort.reverse ? <ArrowDown size={12} /> : <ArrowUp size={12} />) : null}
                </button>
              </th>)}</tr></thead>
              <tbody>{filtered.slice(current * pageSize, (current + 1) * pageSize).map((tender) => (
                <tr key={tender.key ?? `${tender.source}:${tender.id}`}>
                  <td><button className="table-title" type="button" onClick={() => setSelected(tender)}>{tender.title}</button>
                    {tender.synthesized_title ? <small className="tender-context">Generated listing label</small> : null}</td>
                  <td>{tender.category ? labelOf(tender.category) : "Equipment unknown"}<small className="tender-context">{verificationLabel(tender.equipment_verification)}</small></td>
                  <td className="cell-mono">{tender.id}{tenderIsListingOnly(tender) ? <small className="tender-context">Provisional listing reference</small> : null}</td><td>{tender.buyer ?? "Buyer unknown"}</td>
                  <td>{tender.institution ?? "Institution unknown"}</td><td>{tender.region ?? "Region unknown"}<small className="tender-context">{verificationLabel(tender.geography_verification)}</small></td><td className="cell-numeric">{tender.quantity ?? "Quantity unknown"}</td>
                  <td className="cell-tabular">{tender.published ? formattedDate(tender.published) : "Publication date unknown"}</td><td className="cell-tabular">{displayedDeadline(tender)}
                    {tender.submission_opens_at && (tender.buckets.includes("verified_upcoming") || tender.buckets.includes("published_upcoming")) ?
                      <small className="tender-context">Submissions open {submissionTime(tender.submission_opens_at)}{tender.submission_closes_at ?
                        ` · Published close ${submissionTime(tender.submission_closes_at)}` : ""}</small> : null}
                    {deadlineNote(tender) ? <small className="tender-context">{deadlineNote(tender)}</small> : null}</td><td className="cell-numeric">{daysRemaining(tender)}</td>
                  <td className="tender-verification-cell"><TenderLifecycle buckets={tender.buckets} primaryDisposition={tender.primary_disposition} /><TenderReasons reasons={tender.verification_reasons} compact />{!tender.verification_reasons.length ? <DispositionExplanation explanation={tender.disposition_explanation} /> : null}</td>
                  <td>{tender.source}{safeSource(tender.url) ? <a className="text-link tender-official-link" href={safeSource(tender.url) ?? undefined} target="_blank" rel="noreferrer" aria-label={`Open official notice for ${tender.id}`}>Official notice <ArrowUpRight size={13} aria-hidden /></a> : <small className="tender-context">Official URL unavailable</small>}</td>
                  <td className="cell-tabular">{tender.checked ? formattedDate(tender.checked) : "Pending official check"}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          <footer className="table-pagination">
            <span>{numberFormat.format(filtered.length)} results · Page {current + 1} of {pageCount}</span>
            <div><button type="button" className="button" disabled={!current} onClick={() => setPage(current - 1)}>Previous</button>
              <button type="button" className="button" disabled={current + 1 >= pageCount} onClick={() => setPage(current + 1)}>Next</button></div>
          </footer>
        </>
      )}
      </div>
      {selected ? <TenderDetails tender={(selected.key && tenders.find((tender) => tender.key === selected.key)) || selected} regions={regions} onClose={() => setSelected(null)} onChanged={onChanged}
        onOpenPrimary={selected.review_under ? () => {
          const primary = tenders.find((tender) => tender.key === selected.review_under);
          if (primary) setSelected(primary);
        } : undefined} /> : null}
    </Panel>
  );
}

function currentRoute(hash: string) {
  const [requested, query = ""] = hash.slice(1).split("?", 2);
  const view = navigation.some((item) => item.key === requested) ? requested : "overview";
  return { view, selection: view === "tenders" ? readTenderSelection(query) : defaultTenderSelection };
}

async function readEndpoint<T>(endpoint: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(`/backend/${endpoint}`, { cache: "no-store", signal });
  if (!response.ok) throw new Error(`${endpoint} returned HTTP ${response.status}`);
  return await response.json() as T;
}

async function readOverview(signal: AbortSignal) {
  const overview = await readEndpoint<Overview>("overview", signal);
  if (!overview?.counts || !Array.isArray(overview.tenders) || !Array.isArray(overview.categories) ||
      !Array.isArray(overview.regions) || !Array.isArray(overview.sources) || typeof overview.buckets?.discovered !== "number" ||
      overview.tenders.some((tender) => !Array.isArray(tender?.buckets) || !Array.isArray(tender.verification_reasons))) {
    throw new Error("The local overview did not return the tender register.");
  }
  return overview;
}

function Institutions({ tenders }: { tenders: Tender[] }) {
  const [search, setSearch] = useState("");
  const institutions = new Map<string, { name: string; region: string | null; active: number }>();
  for (const tender of tenders) {
    if (!tender.institution) continue;
    const key = tender.institution.toLowerCase();
    const existing = institutions.get(key);
    const isActive = tender.buckets.includes("verified_active");
    if (existing) existing.active += Number(isActive);
    else institutions.set(key, { name: tender.institution, region: tender.region, active: Number(isActive) });
  }
  const shortlist = [...institutions.values()].filter((entry) =>
    `${entry.name} ${entry.region ?? ""}`.toLowerCase().includes(search.toLowerCase().trim()),
  );
  return (
    <Panel title="Institution directory" subtitle="Institutions identified in stored tender records.">
      <div className="table-tools"><label className="search-field"><Search size={17} aria-hidden /><input aria-label="Search institutions" placeholder="Search institutions" value={search} onChange={(event) => setSearch(event.target.value)} /></label></div>
      {shortlist.length ? <ul className="checks">{shortlist.map((entry) => (
        <li key={entry.name}><div><strong>{entry.name}</strong><p>{entry.region ? labelOf(entry.region) : "Region unavailable"}</p></div><span>{entry.active} active</span></li>
      ))}</ul> : <Empty icon={Building2} title={institutions.size ? "No matching institutions" : "No institution profiles available"}>Institution coverage depends on the buyer and delivery records collected so far.</Empty>}
    </Panel>
  );
}

function DashboardOverview({ overview, health, scan, categories, regions, observedSources, failures, captcha, unavailable }: {
  overview: Overview | null; health: Health | null; scan: Scan | null; categories: (Dimension & { icon: LucideIcon })[];
  regions: Dimension[]; observedSources: number | null; failures?: number | null; captcha?: number | null; unavailable: string;
}) {
  const counts = overview?.counts;
  const buckets = overview?.buckets;
  const dispositions = overview?.disposition_counts;
  const discoveredTotal = buckets?.discovered;
  const confirmedEquipment = overview?.confirmed_equipment ?? overview?.confirmed_relevant;
  const targetRegionConfirmed = overview?.target_region_confirmed ?? (
    overview?.tenders
      ? overview.tenders.filter((tender) =>
          tender.buckets.includes("discovered") && (
            tender.target_region_confirmed ?? (
              (tender.confirmed_equipment ?? tender.confirmed_relevant) && (tender.region_keys?.length ?? 0) > 0
            )
          ),
        ).length
      : null
  );
  const resolvedInventory = [
    ["Outside Target Region", buckets?.outside_target ?? dispositions?.outside_target ?? null, tenderHref({ bucket: "outside_target" })],
    ["Non-qualifying", buckets?.non_qualifying ?? dispositions?.non_qualifying ?? null, tenderHref({ bucket: "non_qualifying" })],
    ["Reverse Auction", buckets?.reverse_auction ?? dispositions?.reverse_auction ?? null, tenderHref({ bucket: "reverse_auction" })],
    ["Human Review", buckets?.human_review ?? dispositions?.human_review ?? null, tenderHref({ bucket: "human_review" })],
    ["External Evidence", buckets?.external_blocked ?? dispositions?.external_blocked ?? null, tenderHref({ bucket: "external_blocked" })],
    ["Expired", buckets?.expired ?? null, tenderHref({ bucket: "expired" })],
    ["Cancelled / Withdrawn", buckets?.cancelled ?? null, tenderHref({ bucket: "cancelled" })],
  ] as const;
  const closingWatch = [
    ["Closing within 24 hours", counts?.closing_24h, CalendarClock, tenderHref({ bucket: "verified_active", scope: "closing_24h" })],
    ["Closing within 3 days", counts?.closing_3, CalendarClock, tenderHref({ bucket: "verified_active", scope: "closing_3" })],
    ["Closing within 7 days", counts?.closing_7, CalendarClock, tenderHref({ bucket: "verified_active", scope: "closing_7" })],
    ["Closing within 14 days", counts?.closing_14, CalendarClock, tenderHref({ bucket: "verified_active", scope: "closing_14" })],
  ] as const;
  const alertWatch = [
    ["Extensions recorded", overview?.coverage?.recently_extended, CalendarClock, tenderHref({ bucket: "discovered", scope: "recently_extended" })],
    ["Amendments awaiting review", overview?.coverage?.material_review, FileText, tenderHref({ bucket: "discovered", scope: "material_review" })],
    ["Pending review", counts?.review, ClipboardCheck, "#review-queue"],
    ["Observed source failures", failures, TriangleAlert, "#coverage"],
    ["Reported CAPTCHA tasks", captcha, CircleHelp, "#assistance"],
  ] as const;
  return (
    <>
      <section className="kpi-overview" aria-label="Tender metrics">
        <div className="kpi-group">
          <p className="kpi-group-label">Procurement Opportunities &amp; Discovery</p>
          <div className="metric-grid">
            <Metric title="Discovered candidates" value={discoveredTotal} icon={FileText} prominent unavailable={unavailable} detail="Unique canonical tender records" to={tenderHref(defaultTenderSelection)} />
            <Metric title="Confirmed Equipment" value={confirmedEquipment} icon={CircleCheck} unavailable={unavailable} detail={discoveredTotal != null ? `of ${count(discoveredTotal)} discovered · all regions` : "Qualifying equipment verified"} to={tenderHref({ bucket: "discovered", scope: "confirmed" })} />
            <Metric title="Verified active" value={buckets?.verified_active} icon={ShieldCheck} unavailable={unavailable} detail={targetRegionConfirmed != null ? `${count(targetRegionConfirmed)} target-region confirmed` : "Equipment, region and active status verified"} to={tenderHref({ bucket: "verified_active" })} />
            <Metric title="Likely active" value={buckets?.likely_active} icon={CalendarClock} unavailable={unavailable} detail="Current listing evidence, verification pending" to={tenderHref({ bucket: "likely_active" })} />
          </div>
        </div>
        <div className="kpi-group">
          <p className="kpi-group-label">Verification Workload &amp; Discovery Metrics</p>
          <div className="metric-strip">
            <Metric title="Awaiting verification" value={buckets?.awaiting_verification} icon={ClipboardCheck} compact unavailable={unavailable} detail="Unresolved official evidence. See Verification Workspace for eligible work." to={tenderHref({ bucket: "awaiting_verification" })} />
            <Metric title="Target-Region Confirmed" value={targetRegionConfirmed} icon={MapPin} compact unavailable={unavailable} detail={confirmedEquipment != null ? `of ${count(confirmedEquipment)} confirmed equipment` : "Equipment + target delivery"} to={tenderHref({ bucket: "discovered", scope: "target_confirmed" })} />
            <Metric title="Deadline unknown" value={buckets?.deadline_unknown} icon={CircleHelp} compact unavailable={unavailable} detail="Overlapping date-less records" to={tenderHref({ bucket: "deadline_unknown" })} />
            <Metric title="Recently discovered" value={overview?.coverage?.newly_discovered} icon={FileSearch} compact unavailable={unavailable} detail="Past seven days" to={tenderHref({ bucket: "discovered", scope: "recently_discovered" })} />
          </div>
        </div>
        <div className="kpi-group">
          <p className="kpi-group-label">Resolved Inventory &amp; Hold Dispositions</p>
          <div className="disposition-summary-strip" aria-label="Resolved inventory and holds">
            {resolvedInventory.map(([label, value, href]) => (
              value == null ? (
                <span key={label} className="disposition-pill"><span>{label}</span><strong aria-label="Count unavailable">—</strong></span>
              ) : (
                <a key={label} href={href} className="disposition-pill"><span>{label}</span><strong>{count(value)}</strong></a>
              )
            ))}
          </div>
        </div>
      </section>

      <div className="scan-strip">
        <span className="scan-icon"><Radar size={20} strokeWidth={1.65} aria-hidden /></span>
        <div><strong>Current scan</strong><p>{scan?.detail ?? (scan?.updated_at ? `Updated ${formattedDate(scan.updated_at)}` : "No scan status has been reported by the backend.")}</p></div>
        <Badge tone={scan ? statusTone[keyOf(scan.status)] : "neutral"}>{scan ? labelOf(scan.status) : "No status reported"}</Badge>
        <TextLink to="scan-monitor">Scan Monitor</TextLink>
      </div>

      <div className="split-grid">
        <EquipmentBreakdown rows={categories} />
        <Breakdown title="Regional coverage" subtitle="Verified active tenders by delivery region" rows={regions} icon={MapPin}
          rowHref={(row) => tenderHref({ bucket: "verified_active", region: row.key })} />
      </div>

      <Panel title="Watchlist" subtitle="Upcoming deadlines, recent changes and source access">
        <div className="watch-section">
          <h3 className="watch-section-title">Closing soon</h3>
          <div className="watch-grid watch-grid-4">
            {closingWatch.map(([label, value, Icon, href]) => (
              <div key={label}><span><Icon size={15} aria-hidden />{label}</span>
                {value == null ? <strong aria-label="Count unavailable">—</strong> : <a href={href} aria-label={`${label}, ${count(value)}`}><strong>{count(value)}</strong></a>}
              </div>
            ))}
          </div>
        </div>
        <div className="watch-section">
          <h3 className="watch-section-title">Changes &amp; source alerts</h3>
          <div className="watch-grid watch-grid-5">
            {alertWatch.map(([label, value, Icon, href]) => (
              <div key={label}><span><Icon size={15} aria-hidden />{label}</span>
                {value == null ? <strong aria-label="Count unavailable">—</strong> : <a href={href} aria-label={`${label}, ${count(value)}`}><strong>{count(value)}</strong></a>}
              </div>
            ))}
          </div>
        </div>
        {overview?.coverage ? <dl className="scan-facts watch-meta">
          <div><dt>Last completed scan</dt><dd>{overview.coverage.last_successful_scan ? submissionTime(overview.coverage.last_successful_scan) : "Unavailable"}</dd></div>
          <div><dt>Latest active tender check</dt><dd>{overview.coverage.last_official_verification ? submissionTime(overview.coverage.last_official_verification) : "Unavailable"}</dd></div>
          <div><dt>Scan schedule</dt><dd>{overview.coverage.scan_schedule ? <TextLink to="settings">{labelOf(overview.coverage.scan_schedule)}</TextLink> : "Unavailable"}</dd></div>
        </dl> : null}
      </Panel>

      <div className="split-grid">
        <Panel title="System readiness" subtitle="Latest checks from the local backend" action={<TextLink to="settings">Settings</TextLink>}>
          <SystemChecks health={health} />
        </Panel>
        <Panel title="Source coverage" subtitle={overview ? `${overview.sources.length} cataloged${observedSources == null ? "" : ` · ${count(observedSources)} observed`}` : "Official procurement source registry"} action={<TextLink to="coverage">All sources</TextLink>}>
          <SourceList sources={overview?.sources.slice(0, 4) ?? []} />
        </Panel>
      </div>
    </>
  );
}

type AssistanceDiagnostics = {
  workflow_validation_status: string;
  live_session_validation_status: string;
  session_continuation_supported: boolean;
  independent_source_isolation: boolean;
  healthy_sources_continue: boolean;
  live_captcha_events_recorded: number;
  blocked_captcha_hosts: string[];
  latest_scan_status: string | null;
  completed_healthy_sources: number;
  continuing_healthy_sources: number;
  summary: string;
};

function AssistanceWorkflowDiagnostics() {
  const [diag, setDiag] = useState<AssistanceDiagnostics | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    void fetch("/backend/assistance", { cache: "no-store", signal: controller.signal })
      .then((response) => (response.ok ? response.json() : null))
      .then((data: { workflow_diagnostics?: AssistanceDiagnostics } | null) => {
        if (!controller.signal.aborted && data?.workflow_diagnostics) setDiag(data.workflow_diagnostics);
      })
      .catch(() => { /* Primary CAPTCHA panel handles API errors. */ });
    return () => controller.abort();
  }, []);
  if (!diag) return null;
  return (
    <Panel title="CAPTCHA workflow &amp; source isolation" subtitle="Distinction between automated fixture verification and live portal sessions.">
      <div className="scan-body">
        <p>{diag.summary}</p>
        <dl className="scan-facts" aria-label="CAPTCHA workflow diagnostics">
          <div><dt>Workflow verification</dt><dd>Fixture-tested ({labelOf(diag.workflow_validation_status)})</dd></div>
          <div><dt>Live session validation</dt><dd>{diag.live_session_validation_status === "no_live_captcha_observed" ? "No live CAPTCHA observed (not live-session validated)" : "Live CAPTCHA observed · manual portal handling only"}</dd></div>
          <div><dt>Browser session continuation</dt><dd>{diag.session_continuation_supported ? "Supported" : "Not performed (manual download &amp; import only)"}</dd></div>
          <div><dt>Independent healthy sources</dt><dd>{diag.healthy_sources_continue ? `Continue automatically (${count(diag.completed_healthy_sources)} completed in latest scan)` : "Paused"}</dd></div>
          <div><dt>Recorded CAPTCHA tasks</dt><dd>{count(diag.live_captcha_events_recorded)}</dd></div>
          <div><dt>CAPTCHA-held hosts</dt><dd>{diag.blocked_captcha_hosts.length ? diag.blocked_captcha_hosts.join(", ") : "None"}</dd></div>
        </dl>
      </div>
    </Panel>
  );
}

const subtitles: Record<string, string> = {
  overview: "Discovered and verified medical equipment procurement across six target regions.",
  tenders: "Find and inspect tender records stored in the local database.",
  "scan-monitor": "Run a scan and monitor saved listing checkpoints.",
  "review-queue": "Inspect records that require evidence or manual review.",
  institutions: "Explore the buyers and delivery institutions identified in tender records.",
  coverage: "Inspect official sources, observed access and recovery status.",
  assistance: "Review procurement portals that require human verification.",
  activity: "Review events recorded by the local scanner.",
  insights: "Explore verified opportunities, source yield and the verification backlog.",
  settings: "Manage your display preference and inspect local service readiness.",
};

export default function Home() {
  const [{ view, selection }, setRoute] = useState({ view: "overview", selection: defaultTenderSelection });
  const [mobile, setMobile] = useState(false);
  const [theme, setTheme] = useState("system");
  const [health, setHealth] = useState<Health | null>(null);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [healthError, setHealthError] = useState(false);
  const [overviewError, setOverviewError] = useState(false);
  const [loading, setLoading] = useState(true);
  const [lastChecked, setLastChecked] = useState<string | null>(null);
  const mainRef = useRef<HTMLElement>(null);
  const request = useRef<AbortController | null>(null);
  const scanWorkspace = useScanWorkspace(["scan-monitor", "coverage", "activity"].includes(view));

  const refresh = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    const timeout = window.setTimeout(() => controller.abort("timeout"), 7500);
    const result = await Promise.allSettled([
      readEndpoint<Health>("health", controller.signal),
      readOverview(controller.signal),
    ]);
    window.clearTimeout(timeout);
    if (request.current !== controller) return;
    const [healthResult, overviewResult] = result;
    if (healthResult.status === "fulfilled") setHealth(healthResult.value);
    if (overviewResult.status === "fulfilled") setOverview(overviewResult.value);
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
    setRoute(currentRoute(window.location.hash));
    const onHashChange = (event: HashChangeEvent) => {
      const hash = window.location.hash;
      if (hash === "#main-content") return;
      const next = currentRoute(hash);
      setRoute(next);
      setMobile(false);
      if (next.view !== currentRoute(new URL(event.oldURL).hash).view) {
        mainRef.current?.focus({ preventScroll: true });
        window.scrollTo(0, 0);
      }
    };
    window.addEventListener("hashchange", onHashChange);
    void refresh();
    const poll = window.setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, 30_000);
    return () => {
      window.removeEventListener("hashchange", onHashChange);
      window.clearInterval(poll);
      request.current?.abort();
      request.current = null;
    };
  }, [refresh]);

  useEffect(() => {
    if (overview || loading) return;
    const timer = window.setTimeout(() => {
      if (document.visibilityState === "visible") void refresh();
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [overview, loading, refresh]);

  useEffect(() => {
    if (!mobile) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMobile(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobile]);

  function changeTheme(value: string) {
    setTheme(value);
    if (value === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = value;
    try { window.localStorage.setItem("criticalcare-theme", value); } catch { /* The session preference still applies. */ }
  }

  const current = navigation.find((item) => item.key === view) ?? navigation[0];
  const tenders = overview?.tenders ?? EMPTY_TENDERS;
  const liveScan = scanWorkspace.scan;
  const scan = liveScan ? {
    status: liveScan.status,
    detail: `${scanMode(liveScan.mode)} · ${count(liveScan.pages_completed)} / ${count(liveScan.pages_total)} planned pages completed${scanWorkspace.loadError ? " · Last available snapshot" : ""}`,
  } : overview?.scan ?? (overview?.scan_status ? { status: overview.scan_status } : null);
  const unavailable = loading && !lastChecked ? "Loading local records" : "Count unavailable";
  const status = healthError ? "Backend unreachable" : health?.status === "ready" ? "Data services ready" : health ? "Setup needed" : "Checking services";
  const readinessTone: Tone = healthError ? "bad" : health?.status === "ready" ? "ok" : health ? "warn" : "neutral";
  const categories = (overview?.categories?.length ? overview.categories : equipment).map((category, index) => ({
    ...category,
    icon: equipment.find((item) => keyOf(item.key) === keyOf(category.key))?.icon ?? equipment[index]?.icon ?? Activity,
  }));
  const regions = overview?.regions?.length ? overview.regions : targetRegions;
  const sources = overview?.sources ?? [];
  const observedSources = overview?.coverage?.observed_sources ?? null;
  const failures = overview?.coverage?.source_failures ?? overview?.counts?.source_failures ?? null;
  const captcha = overview?.coverage?.captcha_required ?? overview?.counts?.captcha_required ?? null;
  const registerState: RegisterState = overviewError ? (overview ? "stale" : "unavailable") : overview ? "ready" : "loading";
  const registerProps = {
    categories, regions, state: registerState, counts: overview?.buckets ?? {}, onChanged: refresh,
    scanStatus: scan?.status ?? null, scanUnavailable: Boolean(scanWorkspace.loadError || liveScan === undefined),
    hasSourceIssues: (failures ?? 0) > 0 || (captcha ?? 0) > 0 || Boolean(liveScan?.sources.some((source) =>
      ["failed", "error", "unavailable", "blocked", "blocked_captcha", "rate_limited", "access_denied"].includes(keyOf(source.status)),
    )),
  };
  const jobs = (view === "review-queue" || view === "scan-monitor") ? <Panel title="Verification Workspace" subtitle="Prioritized automatic verification queue, batch scopes and operator controls">
    <VerificationJobs tenderLabels={new Map(tenders.flatMap((tender) => tender.key ? [[tender.key, tender.title] as const] : []))} onFinished={refresh} />
  </Panel> : null;

  let content: ReactNode;
  switch (view) {
    case "tenders":
      content = <TenderTable {...registerProps} tenders={tenders} selection={selection} />;
      break;
    case "review-queue":
      content = <>{jobs}<TenderTable {...registerProps} tenders={tenders.filter((tender) => !tender.review_under && (reviewStatuses.includes(keyOf(tender.status)) || tender.material_review))} selection={defaultTenderSelection} reviewOnly key="review" /></>;
      break;
    case "scan-monitor":
      content = <><ScanMonitor workspace={scanWorkspace} sources={sources} />{jobs}<AttachmentMonitor /></>;
      break;
    case "institutions":
      content = <Institutions tenders={tenders.filter((tender) => tender.buckets.includes("discovered"))} />;
      break;
    case "coverage":
      content = <><CoverageMatrix /><SourceRecovery workspace={scanWorkspace} sources={sources} observedSources={observedSources} /><SourceRequirements /></>;
      break;
    case "assistance":
      content = <><ScanAssistance /><AssistanceWorkflowDiagnostics /></>;
      break;
    case "activity":
      content = <ScanTimeline scan={scanWorkspace.scan} />;
      break;
    case "insights":
      content = <><div className="split-grid">
        <Breakdown title="By equipment group" subtitle="Verified active tenders" rows={categories} />
        <Breakdown title="By delivery region" subtitle="Verified active tenders" rows={regions} />
      </div><TenderInsights /></>;
      break;
    case "settings":
      content = <>
        <div className="split-grid">
          <Panel title="Appearance" subtitle="Applies to this browser"><div className="field-row">
            <label htmlFor="theme">Theme</label><select id="theme" value={theme} onChange={(event) => changeTheme(event.target.value)}>
              <option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option>
            </select>
          </div></Panel>
          <Panel title="System readiness" subtitle="Latest local service checks"><SystemChecks health={health} /></Panel>
        </div>
        <StorageSettings />
        <ScanSchedule />
      </>;
      break;
    default:
      content = <DashboardOverview overview={overview} health={health} scan={scan} categories={categories} regions={regions} observedSources={observedSources} failures={failures} captcha={captcha} unavailable={unavailable} />;
  }

  return (
    <div className="app-shell">
      <a className="skip-link" href="#main-content">Skip to content</a>
      {mobile ? <button type="button" className="nav-overlay" aria-hidden="true" tabIndex={-1} onClick={() => setMobile(false)} /> : null}
      <header className="top-header">
        <div className="top-bar-row">
          <div className="top-bar-inner">
            <a className="wordmark" href="#overview" onClick={() => setMobile(false)}>
              <span className="mark"><HeartPulse size={20} strokeWidth={1.85} aria-hidden /></span>
              <span className="wordmark-text"><strong>CriticalCare</strong><small>Tender Intelligence</small></span>
            </a>
            <div className="top-bar-utilities">
              <span className="local-pill"><ShieldCheck size={14} strokeWidth={1.8} aria-hidden />Local · macOS</span>
              <Badge tone={readinessTone}>{status}</Badge>
              <button type="button" className="icon-button theme-button" aria-label="Toggle light and dark theme" onClick={() => changeTheme(getComputedStyle(document.documentElement).colorScheme === "dark" ? "light" : "dark")}>
                <Moon className="moon" size={17} aria-hidden /><Sun className="sun" size={17} aria-hidden />
              </button>
              <button type="button" className="icon-button menu-button" aria-expanded={mobile} aria-controls="workspace-navigation" aria-label={mobile ? "Close navigation" : "Open navigation"} onClick={() => setMobile(!mobile)}>
                {mobile ? <X size={20} /> : <Menu size={20} />}
              </button>
            </div>
          </div>
        </div>
        <nav id="workspace-navigation" aria-label="Workspace navigation" className={`top-nav ${mobile ? "top-nav-open" : ""}`}>
          <div className="top-nav-inner">
            {["Workspace", "Intelligence", "Preferences"].map((group) => (
              <div className="top-nav-group" key={group}>
                <p className="top-nav-group-label">{group}</p>
                <div className="top-nav-links">
                  {navigation.filter((item) => item.group === group).map(({ key, label, icon: Icon }) => (
                    <a key={key} href={`#${key}`} aria-current={view === key ? "page" : undefined} onClick={() => setMobile(false)}>
                      <Icon size={15} strokeWidth={1.75} aria-hidden /><span>{label}</span>
                    </a>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </nav>
      </header>

      <main className="workspace-content" id="main-content" tabIndex={-1} ref={mainRef}>
        <div className="page-heading">
          <div><h1>{current.label}</h1><p>{subtitles[view]}</p></div>
          <div className="page-actions">
            {lastChecked ? <span className="last-checked">Checked {timeFormat.format(new Date(lastChecked))} IST</span> : null}
            <button type="button" className="button refresh-button" disabled={loading} onClick={() => { void refresh(); void scanWorkspace.refresh(); }}>
              <RefreshCw size={16} className={loading ? "spinning" : ""} aria-hidden />{loading ? "Checking…" : "Refresh"}
            </button>
          </div>
        </div>

        {healthError || overviewError || health?.status === "degraded" ? (
          <div className="readiness-alert" role="status">
            <span className="alert-icon"><TriangleAlert size={20} strokeWidth={1.7} aria-hidden /></span>
            <div><strong>{healthError ? "Local backend is unreachable" : overviewError ? "Tender data could not be refreshed" : "Some local services need attention"}</strong>
              <p>{healthError ? "Run start.command from the project folder, then refresh this page." : overviewError ? "Check the local API and database readiness, then refresh." : health?.checks.find((check) => ["failed", "warning", "waiting"].includes(check.status))?.detail ?? "Open Settings to inspect local service checks."}{(healthError || overviewError) && overview ? " Counts are from the last available response." : ""}</p>
            </div>
            {view !== "settings" ? <TextLink to="settings">Check readiness</TextLink> : null}
          </div>
        ) : null}

        <div className="page-content" id={view}>
          {overview || view === "tenders" || view === "review-queue" ? content : (
            <Panel title={loading ? "Starting CriticalCare" : "Local service readiness"}>
              <ul className="checks">
                <li><div><strong>Next.js frontend</strong><p>This local dashboard loaded.</p></div><Badge tone="ok">Ready</Badge></li>
              </ul>
              <SystemChecks health={health} />
            </Panel>
          )}
        </div>
        <footer className="page-footer"><span><CircleCheck size={15} strokeWidth={1.7} aria-hidden /> Official-source data when verified</span><TextLink to="coverage">Coverage and recovery</TextLink></footer>
      </main>
    </div>
  );
}
