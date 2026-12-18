import type {
  AssistanceResponse,
  AssistanceSessionPoll,
  AssistanceTask,
  AssistedPortal,
  CoverageMode,
  CoverageSourceRow,
  CoverageSourcesResponse,
  Health,
  Overview,
  PaginatedTendersResponse,
  PipelineStage,
  PipelineSummary,
  RateContractsRefreshResponse,
  RateContractsResponse,
  Tender,
  TenderPipelinePatch,
  TenderPipelineRecord,
  TendersQueryParams,
} from "./types";

export class ApiError extends Error {
  status: number;
  endpoint: string;

  constructor(message: string, status: number, endpoint: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.endpoint = endpoint;
  }
}

export async function fetchJson<T>(
  path: string,
  init: RequestInit & { timeoutMs?: number } = {},
): Promise<T> {
  const { timeoutMs, signal: externalSignal, ...rest } = init;
  const controller = new AbortController();
  let timer: number | undefined;
  let timedOut = false;

  const onExternalAbort = () => controller.abort(externalSignal?.reason);
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort(externalSignal.reason);
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }
  if (timeoutMs && timeoutMs > 0) {
    timer = window.setTimeout(() => {
      timedOut = true;
      controller.abort("timeout");
    }, timeoutMs);
  }

  try {
    const response = await fetch(path, {
      cache: "no-store",
      ...rest,
      signal: controller.signal,
    });
    const text = await response.text();
    let payload: unknown = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = null;
      }
    }
    if (!response.ok) {
      const detail =
        payload && typeof payload === "object" && "detail" in payload && typeof (payload as { detail?: unknown }).detail === "string"
          ? (payload as { detail: string }).detail
          : `Request to ${path} returned HTTP ${response.status}.`;
      throw new ApiError(detail, response.status, path);
    }
    return payload as T;
  } catch (error) {
    if (timedOut && !externalSignal?.aborted) {
      throw new ApiError(`Request to ${path} timed out.`, 504, path);
    }
    throw error;
  } finally {
    if (timer !== undefined) window.clearTimeout(timer);
    if (externalSignal) externalSignal.removeEventListener("abort", onExternalAbort);
  }
}

export function isAbortError(error: unknown): boolean {
  if (!error) return false;
  if (error instanceof DOMException && error.name === "AbortError") return true;
  if (error instanceof Error && error.name === "AbortError") return true;
  return error === "timeout";
}

function validateOverviewPayload(overview: Overview | null | undefined, requireTenders = false): overview is Overview {
  if (
    !overview?.counts ||
    !Array.isArray(overview.categories) ||
    !Array.isArray(overview.regions) ||
    !Array.isArray(overview.sources) ||
    typeof overview.buckets?.discovered !== "number"
  ) {
    return false;
  }
  if (requireTenders) {
    if (
      !Array.isArray(overview.tenders) ||
      overview.tenders.some(
        (tender) => !Array.isArray(tender?.buckets) || !Array.isArray(tender.verification_reasons),
      )
    ) {
      return false;
    }
  }
  return true;
}

export async function fetchHealth(signal?: AbortSignal): Promise<Health> {
  return fetchJson<Health>("/backend/health", { signal, timeoutMs: 7500 });
}

/**
 * Fetches lightweight `/backend/overview/summary` first; gracefully falls back to
 * `/backend/overview` when `/summary` is not yet wired or returns 404/405.
 */
export async function fetchOverviewSummary(
  signal?: AbortSignal,
): Promise<{ overview: Overview; fromSummaryEndpoint: boolean }> {
  try {
    const summary = await fetchJson<Overview>("/backend/overview/summary", {
      signal,
      timeoutMs: 12_000,
    });
    if (validateOverviewPayload(summary, false)) {
      return { overview: summary, fromSummaryEndpoint: true };
    }
  } catch (error) {
    if (isAbortError(error) && signal?.aborted) throw error;
    // Only fall back when endpoint is not wired (404/405/501) or invalid summary payload
    if (error instanceof ApiError && ![404, 405, 501].includes(error.status)) {
      // Try legacy /backend/overview as a resilient dev fallback before throwing
      try {
        const legacy = await fetchJson<Overview>("/backend/overview", { signal, timeoutMs: 7500 });
        if (validateOverviewPayload(legacy, true)) {
          return { overview: legacy, fromSummaryEndpoint: false };
        }
      } catch {
        throw error;
      }
    }
  }

  const overview = await fetchJson<Overview>("/backend/overview", { signal, timeoutMs: 7500 });
  if (!validateOverviewPayload(overview, true)) {
    throw new Error("The local overview did not return the tender register.");
  }
  return { overview, fromSummaryEndpoint: false };
}

export async function fetchFullOverview(signal?: AbortSignal): Promise<Overview> {
  const overview = await fetchJson<Overview>("/backend/overview", { signal, timeoutMs: 10_000 });
  if (!validateOverviewPayload(overview, true)) {
    throw new Error("The local overview did not return the tender register.");
  }
  return overview;
}

export async function fetchPaginatedTenders(
  params: TendersQueryParams,
  signal?: AbortSignal,
): Promise<PaginatedTendersResponse> {
  const search = new URLSearchParams();
  search.set("page", String(params.page));
  search.set("page_size", String(params.page_size));
  if (params.q) search.set("q", params.q);
  if (params.status) search.set("status", params.status);
  if (params.source) search.set("source", params.source);
  if (params.region) search.set("region", params.region);
  if (params.category) search.set("category", params.category);
  if (params.scope) search.set("scope", params.scope);
  if (params.pipeline_stage) search.set("pipeline_stage", params.pipeline_stage);
  if (params.sort) search.set("sort", params.sort);
  if (params.order) search.set("order", params.order);

  const data = await fetchJson<PaginatedTendersResponse>(`/backend/tenders?${search.toString()}`, {
    signal,
    timeoutMs: 10_000,
  });
  if (!data || !Array.isArray(data.items) || typeof data.total !== "number") {
    throw new ApiError("Invalid paginated tenders response.", 502, "/backend/tenders");
  }
  return data;
}

export async function fetchTenderById(tenderId: string, signal?: AbortSignal): Promise<Tender> {
  const tender = await fetchJson<Tender>(`/backend/tenders/${encodeURIComponent(tenderId)}`, {
    signal,
    timeoutMs: 8500,
  });
  if (!tender || typeof tender.id !== "string" || !Array.isArray(tender.buckets)) {
    throw new ApiError("Invalid tender record response.", 502, `/backend/tenders/${tenderId}`);
  }
  return tender;
}

export async function fetchTenderPipeline(
  tenderId: string,
  signal?: AbortSignal,
): Promise<TenderPipelineRecord> {
  return fetchJson<TenderPipelineRecord>(
    `/backend/tenders/${encodeURIComponent(tenderId)}/pipeline`,
    {
      signal,
      timeoutMs: 8500,
    },
  );
}

export async function updateTenderPipeline(
  tenderId: string,
  patch: TenderPipelinePatch,
  signal?: AbortSignal,
): Promise<TenderPipelineRecord> {
  return fetchJson<TenderPipelineRecord>(
    `/backend/tenders/${encodeURIComponent(tenderId)}/pipeline`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
      signal,
      timeoutMs: 10_000,
    },
  );
}

export async function fetchPipelineSummary(signal?: AbortSignal): Promise<PipelineSummary> {
  return fetchJson<PipelineSummary>("/backend/pipeline/summary", {
    signal,
    timeoutMs: 8500,
  });
}

export function tenderCalendarUrl(tenderId: string): string {
  return `/backend/tenders/${encodeURIComponent(tenderId)}/calendar.ics`;
}

export function pipelineCalendarUrl(): string {
  return "/backend/pipeline/calendar.ics";
}

export function pipelineCsvUrl(): string {
  return "/backend/pipeline/export.csv";
}

export const PIPELINE_UPDATED_EVENT = "criticalcare:pipeline-updated";

export function notifyPipelineUpdated(): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(PIPELINE_UPDATED_EVENT));
  }
}

export const PIPELINE_STAGE_OPTIONS: ReadonlyArray<{ value: PipelineStage; label: string }> = [
  { value: "none", label: "Not set" },
  { value: "shortlisted", label: "Noted" },
  { value: "submitted", label: "Quoted" },
  { value: "won", label: "Won" },
  { value: "lost", label: "Lost" },
];

export const TRACKED_PIPELINE_STAGES: ReadonlyArray<Exclude<PipelineStage, "none">> = [
  "shortlisted",
  "submitted",
  "won",
  "lost",
];

export const ACTIVE_PIPELINE_STAGES: ReadonlySet<PipelineStage> = new Set<PipelineStage>([
  "shortlisted",
  "preparing_docs",
  "submitted",
]);

const PIPELINE_STAGE_LABELS: Record<PipelineStage, string> = {
  none: "Not set",
  shortlisted: "Noted",
  preparing_docs: "Noted",
  submitted: "Quoted",
  won: "Won",
  lost: "Lost",
  no_bid: "Lost",
};

export function normalizeDisplayStage(stage?: PipelineStage | null): PipelineStage {
  if (!stage || stage === "none") return "none";
  if (stage === "preparing_docs") return "shortlisted";
  if (stage === "no_bid") return "lost";
  return stage;
}

export function pipelineStageLabel(stage?: PipelineStage | null): string {
  if (!stage) return "Not set";
  return PIPELINE_STAGE_LABELS[stage] ?? stage;
}

const inrWholeFormatter = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});

export function formatInr(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return inrWholeFormatter.format(value);
}

export function formatCompactInr(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  const abs = Math.abs(value);
  const sign = value < 0 ? "-" : "";
  if (abs >= 1_00_00_000) {
    const cr = (abs / 1_00_00_000).toFixed(2).replace(/\.?0+$/, "");
    return `${sign}₹${cr}Cr`;
  }
  if (abs >= 1_00_000) {
    const lakh = (abs / 1_00_000).toFixed(2).replace(/\.?0+$/, "");
    return `${sign}₹${lakh}L`;
  }
  return inrWholeFormatter.format(value);
}

const istDatetimeFormatter = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Asia/Kolkata",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

export function isoToIstDatetimeLocal(value?: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const parts = istDatetimeFormatter.formatToParts(date);
  const part = (type: Intl.DateTimeFormatPartTypes) =>
    parts.find((entry) => entry.type === type)?.value ?? "";
  const year = part("year");
  const month = part("month");
  const day = part("day");
  const rawHour = part("hour");
  const hour = rawHour === "24" ? "00" : rawHour;
  const minute = part("minute");
  if (!year || !month || !day || !hour || !minute) return "";
  return `${year}-${month}-${day}T${hour}:${minute}`;
}

export function istDatetimeLocalToIso(localValue: string): string | null {
  const trimmed = localValue.trim();
  if (!trimmed) return null;
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(trimmed)) {
    return `${trimmed}:00+05:30`;
  }
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(trimmed)) {
    return `${trimmed}+05:30`;
  }
  return trimmed;
}

export async function fetchRateContracts(
  params: {
    q?: string;
    vendor?: string;
    validity?: "active" | "expired" | "all";
    page?: number;
    page_size?: number;
  },
  signal?: AbortSignal,
): Promise<RateContractsResponse> {
  const search = new URLSearchParams();
  if (params.q) search.set("q", params.q);
  if (params.vendor) search.set("vendor", params.vendor);
  if (params.validity) search.set("validity", params.validity);
  search.set("page", String(params.page ?? 1));
  search.set("page_size", String(params.page_size ?? 50));

  const data = await fetchJson<RateContractsResponse>(`/backend/rate-contracts?${search.toString()}`, {
    signal,
    timeoutMs: 10_000,
  });
  if (!data || !Array.isArray(data.items)) {
    throw new ApiError("Rate contracts payload was invalid.", 502, "/backend/rate-contracts");
  }
  return data;
}

export async function refreshRateContracts(signal?: AbortSignal): Promise<RateContractsRefreshResponse> {
  return fetchJson<RateContractsRefreshResponse>("/backend/rate-contracts/refresh", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
    signal,
    timeoutMs: 45_000,
  });
}

export async function fetchAssistance(signal?: AbortSignal): Promise<AssistanceResponse> {
  return fetchJson<AssistanceResponse>("/backend/assistance", { signal, timeoutMs: 7500 });
}

export async function postAssistanceAction(
  id: string,
  action: "defer" | "reopen" | "resolve",
  signal?: AbortSignal,
): Promise<AssistanceResponse> {
  return fetchJson<AssistanceResponse>(`/backend/assistance/${encodeURIComponent(id)}/actions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
    signal,
    timeoutMs: 10_000,
  });
}

export async function launchCaptchaSession(id: string, signal?: AbortSignal): Promise<AssistanceTask> {
  return fetchJson<AssistanceTask>(`/backend/assistance/${encodeURIComponent(id)}/launch-captcha`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
    signal,
    timeoutMs: 25_000,
  });
}

export async function retryCaptchaSession(id: string, signal?: AbortSignal): Promise<AssistanceTask> {
  return fetchJson<AssistanceTask>(`/backend/assistance/${encodeURIComponent(id)}/retry`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
    signal,
    timeoutMs: 30_000,
  });
}

export async function pollCaptchaSession(id: string, signal?: AbortSignal): Promise<AssistanceSessionPoll> {
  return fetchJson<AssistanceSessionPoll>(`/backend/assistance/${encodeURIComponent(id)}/session`, {
    signal,
    timeoutMs: 6000,
  });
}

export async function launchInteractiveSourceCheck(
  sourceKey: string,
  signal?: AbortSignal,
): Promise<AssistanceTask> {
  const raw = await fetchJson<AssistanceTask>(
    `/backend/assistance/sources/${encodeURIComponent(sourceKey)}/launch`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
      signal,
      timeoutMs: 25_000,
    },
  );
  return {
    ...raw,
    name: raw.name || raw.source_name || sourceKey,
  };
}

export async function fetchCoverageSources(
  signal?: AbortSignal,
): Promise<CoverageSourcesResponse> {
  return fetchJson<CoverageSourcesResponse>("/backend/coverage/sources", {
    signal,
    timeoutMs: 8500,
  });
}

export const ASSISTED_PORTAL_KEYS = new Set<string>([
  "gmch-sector32",
  "tmc",
  "hbch-punjab",
  "nhm-himachal",
  "himachal-district-hospitals",
  "defence-eproc",
]);

export const FALLBACK_ASSISTED_PORTALS: AssistedPortal[] = [
  {
    source_key: "gmch-sector32",
    name: "GMCH Sector 32, Chandigarh",
    entry_url: "https://gmch.gov.in/",
    portal_home_url: "https://gmch.gov.in/",
    indirect_sources: ["chandigarh-etenders", "gem"],
    reason:
      "gmch.gov.in blocks headless robots checks with HTTP 403. Open an interactive browser session to inspect notices directly; tenders are also tracked automatically via Chandigarh eTenders and GeM.",
  },
  {
    source_key: "tmc",
    name: "Tata Memorial Centre (TMC)",
    entry_url: "https://tmc.gov.in/m_events/Events/Tenders",
    portal_home_url: "https://tmc.gov.in/",
    indirect_sources: ["cppp", "gem"],
    reason:
      "tmc.gov.in enforces an F5 BIG-IP ASM WAF challenge against headless crawlers. Launch an interactive check in a visible browser window; central notices are also monitored via CPPP and GeM.",
  },
  {
    source_key: "hbch-punjab",
    name: "Homi Bhabha Cancer Hospital & Research Centre (Sangrur / New Chandigarh)",
    entry_url: "https://tmc.gov.in/m_events/Events/Tenders",
    portal_home_url: "https://hbchs.tmc.gov.in/",
    indirect_sources: ["cppp", "gem"],
    reason:
      "HBCH Sangrur and New Chandigarh route their tender listing to the WAF-protected TMC portal. Launch an interactive check filtered to Punjab units; notices are also monitored via CPPP and GeM.",
  },
  {
    source_key: "nhm-himachal",
    name: "National Health Mission, Himachal Pradesh",
    entry_url: "https://nhm.hp.gov.in/",
    portal_home_url: "https://nhm.hp.gov.in/",
    indirect_sources: ["hp-etenders", "gem"],
    reason:
      "nhm.hp.gov.in returns HTTP 403 to automated headless requests. Launch an interactive browser check when needed; state procurement notices are also monitored via HP eTenders and GeM.",
  },
  {
    source_key: "himachal-district-hospitals",
    name: "Himachal Pradesh District Hospitals (DDU Zonal Hospital Shimla)",
    entry_url: "https://dduzhshimla.hp.gov.in/",
    portal_home_url: "https://dduzhshimla.hp.gov.in/",
    indirect_sources: ["hp-etenders", "hll", "gem"],
    reason:
      "dduzhshimla.hp.gov.in returns HTTP 403 to automated headless requests. Launch an interactive check in a headed browser; equipment tenders are also covered via HP eTenders, HLL/HITES, and GeM.",
  },
  {
    source_key: "defence-eproc",
    name: "Defence eProcurement (defproc.gov.in)",
    entry_url: "https://defproc.gov.in/nicgep/app",
    portal_home_url: "https://defproc.gov.in/",
    indirect_sources: ["cppp", "gem"],
    reason:
      "defproc.gov.in tender search is CAPTCHA-gated and robots.txt is unverified. Launch an interactive headed-browser check for AFMS and Military Hospital bids; defence procurement is also monitored via CPPP and GeM.",
  },
];

const PARENT_CONNECTOR_NAMES: Record<string, string> = {
  gem: "GeM All Bids",
  "uttarakhand-etenders": "Uttarakhand eTenders",
  uktenders: "Uttarakhand eTenders",
  "uttarakhand-medical-education": "Uttarakhand DME",
  "hp-etenders": "HP eTenders",
  hptenders: "HP eTenders",
  "haryana-etenders": "Haryana eTenders",
  "punjab-eproc": "Punjab eProc",
  "chandigarh-etenders": "Chandigarh eTenders",
  "jk-etenders": "J&K eTenders",
  jkmscl: "JKMSCL",
  cppp: "CPPP",
  "cppp-epublish": "CPPP ePublish",
  hll: "HLL / HITES",
  "hll-lifecare": "HLL / HITES",
  hmscl: "HMSCL Rate Contracts",
  "gmc-mewat": "SHKM GMC Mewat",
  "shkm-gmc": "SHKM GMC Mewat",
};

export function normalizeConnectorKey(key: string): string {
  const cleaned = key.trim().toLowerCase();
  if (cleaned === "uktenders") return "uttarakhand-etenders";
  if (cleaned === "hptenders") return "hp-etenders";
  return cleaned;
}

export function parentConnectorLabel(
  key: string,
  nameMap?: ReadonlyMap<string, string>,
): string {
  const normalized = normalizeConnectorKey(key);
  return (
    PARENT_CONNECTOR_NAMES[normalized] ??
    PARENT_CONNECTOR_NAMES[key] ??
    nameMap?.get(normalized) ??
    nameMap?.get(key) ??
    key.replaceAll("-", " ").replace(/\b\w/g, (c) => c.toUpperCase())
  );
}

export function deriveCoverageMode(row: CoverageSourceRow): CoverageMode {
  if (
    row.coverage_mode === "direct_automated" ||
    row.coverage_mode === "covered_via_shared_portal" ||
    row.coverage_mode === "interactive_handoff" ||
    row.coverage_mode === "manual_only"
  ) {
    return row.coverage_mode;
  }
  if (ASSISTED_PORTAL_KEYS.has(row.key)) {
    return "interactive_handoff";
  }
  if (row.classification === "automated_validated" || row.classification === "automated_partial") {
    return "direct_automated";
  }
  if (
    row.classification === "shared_publication" ||
    Boolean(row.shared_with) ||
    (Array.isArray(row.indirect_sources) && row.indirect_sources.length > 0)
  ) {
    return "covered_via_shared_portal";
  }
  return "manual_only";
}

export function getIndirectSourceKeys(row: CoverageSourceRow): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  const push = (raw?: string | null) => {
    if (!raw) return;
    const normalized = normalizeConnectorKey(raw);
    if (!normalized || normalized === row.key || seen.has(normalized)) return;
    seen.add(normalized);
    result.push(normalized);
  };

  if (Array.isArray(row.indirect_sources)) {
    for (const item of row.indirect_sources) push(item);
  }
  if (row.shared_with) push(row.shared_with);

  if (result.length === 0 && ASSISTED_PORTAL_KEYS.has(row.key)) {
    const fallback = FALLBACK_ASSISTED_PORTALS.find((p) => p.source_key === row.key);
    for (const item of fallback?.indirect_sources ?? []) push(item);
  }

  return result;
}
