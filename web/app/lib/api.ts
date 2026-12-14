import type {
  AssistanceResponse,
  AssistanceSessionPoll,
  AssistanceTask,
  Health,
  Overview,
  PaginatedTendersResponse,
  RateContractsRefreshResponse,
  RateContractsResponse,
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

  const onExternalAbort = () => controller.abort(externalSignal?.reason);
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort(externalSignal.reason);
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }
  if (timeoutMs && timeoutMs > 0) {
    timer = window.setTimeout(() => controller.abort("timeout"), timeoutMs);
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
      timeoutMs: 7500,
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
