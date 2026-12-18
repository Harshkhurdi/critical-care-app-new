"use client";

import { ArrowDown, ArrowUp, ArrowUpRight, Download, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import {
  Empty,
  InlineBanner,
  Panel,
  TableSkeleton,
  TextLink,
  count,
  keyOf,
  labelOf,
  numberFormat,
  safeSource,
} from "../dashboard-ui";
import { useDebouncedValue } from "../hooks/useDebouncedValue";
import {
  ACTIVE_PIPELINE_STAGES,
  ApiError,
  fetchFullOverview,
  fetchPaginatedTenders,
  fetchTenderById,
  formatCompactInr,
  formatInr,
  isAbortError,
  notifyPipelineUpdated,
  updateTenderPipeline,
} from "../lib/api";
import { ALL_PIPELINE_STAGE_OPTIONS, getPipelineStageMeta } from "../lib/pipeline-stages";
import {
  daysRemaining,
  deadlineDate,
  deadlineNote,
  displayedDeadline,
  downloadTenderExport,
  exportCsv,
  formattedDate,
  reviewStatuses,
  submissionTime,
  tenderIsListingOnly,
  tenderStatus,
} from "../lib/format";
import type {
  Dimension,
  PipelineFilterStage,
  PipelineStage,
  RegisterState,
  Tender,
  TenderPipelineSummary,
} from "../lib/types";
import { ManualTenderImport } from "../tender-evidence";
import {
  DispositionExplanation,
  TenderLifecycle,
  TenderReasons,
  TenderStatusTabs,
  tenderHref,
  tenderScopeLabel,
  verificationLabel,
  type TenderCounts,
  type TenderSelection,
} from "../tender-visibility";
import { TenderDetailDrawer } from "./TenderDetailDrawer";
import type { SelectedTenderHint } from "../verification-jobs";

const tableFields = [
  ["title", "Tender title"],
  ["category", "Equipment"],
  ["id", "ID / listing reference"],
  ["buyer", "Buyer"],
  ["institution", "Institution"],
  ["region", "Region"],
  ["quantity", "Total quantity"],
  ["published", "Published"],
  ["deadline", "Deadline"],
  ["remaining", "Days left"],
  ["status", "Verification"],
  ["source", "Source"],
  ["checked", "Last checked"],
] as const;

type TableSort = (typeof tableFields)[number][0];

const tenderFilterSelects = [
  ["region", "Region"],
  ["source", "Source"],
  ["buyer", "Buyer"],
  ["institution", "Institution"],
  ["status", "Verification status"],
] as const;

type TenderFilters = {
  query: string;
  exactReference: boolean;
  categories: string[];
  region: string;
  source: string;
  buyer: string;
  institution: string;
  watchlist: string;
  status: string;
  pipelineStage: PipelineFilterStage | "";
  deadlineFrom: string;
  deadlineTo: string;
};

type TenderSort = { key: TableSort; reverse: boolean };
type SavedTenderView = { name: string; filters: TenderFilters; sort: TenderSort; tenderHash?: string };

const defaultFilters: TenderFilters = {
  query: "",
  exactReference: false,
  categories: [],
  region: "",
  source: "",
  buyer: "",
  institution: "",
  watchlist: "",
  status: "",
  pipelineStage: "",
  deadlineFrom: "",
  deadlineTo: "",
};

const PIPELINE_FILTER_OPTIONS: ReadonlyArray<{ value: PipelineFilterStage | ""; label: string }> = [
  { value: "", label: "All Statuses" },
  { value: "shortlisted", label: "Noted" },
  { value: "submitted", label: "Quoted" },
  { value: "won", label: "Won" },
  { value: "lost", label: "Lost" },
  { value: "active_pipeline", label: "Noted & Quoted" },
  { value: "none", label: "Not set" },
];

const defaultSort: TenderSort = { key: "deadline", reverse: false };
const excelRowLimit = 10_000;
const DEFAULT_PAGE_SIZE = 12;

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
          ? Array.isArray(hydrated[field]) &&
            hydrated[field].every((value: unknown) => typeof value === "string")
          : typeof hydrated[field] === typeof initial,
      );
      if (
        !validFilters ||
        typeof entry.sort?.reverse !== "boolean" ||
        !tableFields.some(([field]) => field === entry.sort.key)
      ) {
        return [];
      }
      return [
        {
          name: entry.name,
          filters: hydrated as TenderFilters,
          sort: entry.sort as TenderSort,
          ...(entry.tenderHash ? { tenderHash: entry.tenderHash } : {}),
        },
      ];
    });
  } catch {
    return [];
  }
}

function splitValues(value?: string | null) {
  return value?.split(", ").filter(Boolean) ?? [];
}

function mapSortToServer(sort: TableSort): "closing_at" | "published_at" | "title" | "source" {
  if (sort === "published") return "published_at";
  if (sort === "title") return "title";
  if (sort === "source") return "source";
  return "closing_at";
}

function isServerSortKey(sort: TableSort): boolean {
  return sort === "deadline" || sort === "published" || sort === "title" || sort === "source";
}

function parseTimestampOrDate(value?: string | null): number | null {
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isNaN(parsed) ? null : parsed;
}

function tenderSortValue(tender: Tender, key: TableSort): string | number | null {
  if (key === "remaining") {
    const days = daysRemaining(tender);
    return /^-?\d+$/.test(days) ? Number(days) : null;
  }
  if (key === "deadline") {
    const ts = parseTimestampOrDate(tender.deadline);
    if (ts != null) return ts;
    const date = deadlineDate(tender);
    return date ? parseTimestampOrDate(`${date}T23:59:59+05:30`) : null;
  }
  if (key === "published") return parseTimestampOrDate(tender.published);
  if (key === "checked") return parseTimestampOrDate(tender.checked);
  if (key === "quantity") {
    return typeof tender.quantity === "number" && Number.isFinite(tender.quantity)
      ? tender.quantity
      : null;
  }
  if (key === "status") {
    return (tender.primary_disposition || tender.status || "").trim() || null;
  }
  const raw = tender[key];
  if (typeof raw === "string") return raw.trim() || null;
  return raw ?? null;
}

function compareTenderSort(left: Tender, right: Tender, sort: TenderSort): number {
  const a = tenderSortValue(left, sort.key);
  const b = tenderSortValue(right, sort.key);
  if (a == null || b == null) return a == null ? (b == null ? 0 : 1) : -1;
  const direction = sort.reverse ? -1 : 1;
  if (typeof a === "number" && typeof b === "number") {
    return direction * (a - b);
  }
  return direction * String(a).localeCompare(String(b), "en-IN", { numeric: true });
}

function useLegacyTenderSearch(query: string, exact: boolean, enabled: boolean) {
  const [result, setResult] = useState<{ query: string; ranks: Map<string, number> } | null>(null);
  useEffect(() => {
    if (!enabled || !query || exact) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(`/backend/tenders/search?q=${encodeURIComponent(query)}`, {
          cache: "no-store",
          signal: controller.signal,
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
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query, exact, enabled]);
  return enabled && !exact && result?.query === query ? result.ranks : null;
}

function selectionMatches(tender: Tender, selection: TenderSelection) {
  const inBucket =
    tender.buckets.includes(selection.bucket) ||
    (selection.bucket !== "discovered" && tender.primary_disposition === selection.bucket);
  if (!inBucket) return false;
  const { category, region, scope } = selection;
  if (selection.bucket === "verified_active" && tender.verified_equipment_regions) {
    const links = tender.verified_equipment_regions;
    if (category && !(category in links)) return false;
    if (region && !(category ? links[category] : Object.values(links).flat()).includes(region)) {
      return false;
    }
  } else {
    if (region && !tender.region_keys?.includes(region)) return false;
    if (
      category &&
      !(
        scope === "confirmed" || scope === "target_confirmed"
          ? tender.confirmed_category_keys
          : tender.candidate_category_keys
      )?.includes(category)
    ) {
      return false;
    }
  }
  if (scope === "confirmed") return Boolean(tender.confirmed_equipment ?? tender.confirmed_relevant);
  if (scope === "target_confirmed") {
    return Boolean(
      tender.target_region_confirmed ??
        ((tender.confirmed_equipment ?? tender.confirmed_relevant) &&
          ((tender.region_keys?.length ?? 0) > 0 ||
            Object.keys(tender.verified_equipment_regions ?? {}).length > 0)),
    );
  }
  if (scope === "watchlist") return Boolean(tender.watchlist_buyer);
  if (scope) return Boolean(tender[scope]);
  return true;
}

function RegisterEmpty({
  state,
  filtered,
  reviewOnly,
  selection,
  discovered,
  awaiting,
  scanStatus,
  scanUnavailable,
  hasSourceIssues,
  onClear,
  onRefresh,
}: {
  state: RegisterState;
  filtered: boolean;
  reviewOnly: boolean;
  selection: TenderSelection;
  discovered?: number | null;
  awaiting?: number | null;
  scanStatus: string | null;
  scanUnavailable: boolean;
  hasSourceIssues: boolean;
  onClear: () => void;
  onRefresh: () => void;
}) {
  if (state === "loading") {
    return <Empty title="Loading tender records">Reading the local register.</Empty>;
  }
  if (state === "unavailable" || state === "stale") {
    return (
      <Empty title="Tender data unavailable">
        The local API could not return current tender records. Check the backend and database readiness.
        <span className="tender-empty-action">
          <button type="button" className="button" onClick={onRefresh}>
            Retry loading tenders
          </button>
        </span>
      </Empty>
    );
  }
  if (filtered) {
    return (
      <Empty title="No matching tenders">
        Change your search or clear the current filters.
        <span className="tender-empty-action">
          <button type="button" className="button" onClick={onClear}>
            Clear tender filters
          </button>
        </span>
      </Empty>
    );
  }
  if (reviewOnly) {
    return (
      <Empty title="No stored review candidates">
        Open the tender register to inspect all discovered candidates.
        <span className="tender-empty-action">
          <TextLink to="tenders">All Discovered</TextLink>
        </span>
      </Empty>
    );
  }
  if (selection.bucket === "verified_active" && (awaiting ?? 0) > 0) {
    return (
      <Empty title="Candidates await verification">
        No verified active tenders were found in the checked scope. Open the candidates to see which
        requirements remain.
        <span className="tender-empty-action">
          <TextLink to={tenderHref({ bucket: "awaiting_verification" }).slice(1)}>
            Awaiting Verification
          </TextLink>
        </span>
        {hasSourceIssues ? (
          <span className="tender-empty-action">
            <TextLink to="coverage">Check source access and recovery</TextLink>
          </span>
        ) : null}
      </Empty>
    );
  }
  if (
    scanStatus &&
    ["queued", "running", "retrying", "pausing", "cancelling"].includes(keyOf(scanStatus))
  ) {
    return (
      <Empty title="A scan is in progress">
        Candidates appear as the scanner saves results.
        <span className="tender-empty-action">
          <TextLink to="scan-monitor">Open Scan Monitor</TextLink>
        </span>
      </Empty>
    );
  }
  if (hasSourceIssues) {
    return (
      <Empty title="Some sources could not be checked">
        No tenders match this status in the available source results. Review access blocks and retryable
        failures.
        <span className="tender-empty-action">
          <TextLink to="coverage">Open Coverage &amp; Recovery</TextLink>
        </span>
      </Empty>
    );
  }
  if (!discovered && !scanStatus) {
    return (
      <Empty title={scanUnavailable ? "Scan status unavailable" : "No scan has been run"}>
        {scanUnavailable
          ? "Check the Scan Monitor for current access to scan history."
          : "Start a scan to discover candidates from official sources."}
        <span className="tender-empty-action">
          <TextLink to="scan-monitor">Open Scan Monitor</TextLink>
        </span>
      </Empty>
    );
  }
  if (selection.bucket === "verified_active") {
    return (
      <Empty title="No qualifying verified active tenders">
        The checked scope has no tenders with sufficient evidence of current active procurement.
        <span className="tender-empty-action">
          <TextLink to="tenders">All Discovered</TextLink>
        </span>
      </Empty>
    );
  }
  return (
    <Empty
      title={
        selection.bucket === "discovered"
          ? "No candidates found in the checked scope"
          : "No tenders with this status"
      }
    >
      Inspect the latest scan to see which sources and pages were checked.
      <span className="tender-empty-action">
        <TextLink to="scan-monitor">Open Scan Monitor</TextLink>
      </span>
    </Empty>
  );
}

export type TendersViewProps = {
  tenders: Tender[];
  categories: Dimension[];
  regions: Dimension[];
  sourceOptions?: string[];
  state: RegisterState;
  counts: TenderCounts;
  selection: TenderSelection;
  scanStatus: string | null;
  scanUnavailable: boolean;
  hasSourceIssues: boolean;
  reviewOnly?: boolean;
  requestedTenderId?: string | null;
  requestedTenderHint?: SelectedTenderHint | null;
  onClearRequestedTender?: () => void;
  onChanged: () => void;
};

export function TendersView({
  tenders: fallbackTenders,
  categories,
  regions,
  sourceOptions = [],
  state,
  counts,
  selection,
  scanStatus,
  scanUnavailable,
  hasSourceIssues,
  reviewOnly = false,
  requestedTenderId,
  requestedTenderHint,
  onClearRequestedTender,
  onChanged,
}: TendersViewProps) {
  const [filters, setFilters] = useState(defaultFilters);
  const [sort, setSort] = useState(defaultSort);
  const [page, setPage] = useState(0);
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
  const [selected, setSelected] = useState<Tender | null>(null);
  const [views, setViews] = useState<SavedTenderView[]>([]);
  const [viewName, setViewName] = useState("");
  const [selectedView, setSelectedView] = useState("");
  const [viewMessage, setViewMessage] = useState("");
  const [excelLoading, setExcelLoading] = useState(false);
  const [exportError, setExportError] = useState("");
  const [pipelineOverrides, setPipelineOverrides] = useState<Record<string, TenderPipelineSummary>>({});
  const [shortlistingIds, setShortlistingIds] = useState<Record<string, boolean>>({});
  const [pipelineActionError, setPipelineActionError] = useState("");

  // Server pagination state (/backend/tenders)
  const [serverMode, setServerMode] = useState<"unknown" | "enabled" | "fallback">("unknown");
  const [serverItems, setServerItems] = useState<Tender[]>([]);
  const [serverTotal, setServerTotal] = useState(0);
  const [serverPages, setServerPages] = useState(0);
  const [serverLoading, setServerLoading] = useState(false);
  const [serverError, setServerError] = useState("");
  const [serverRevision, setServerRevision] = useState(0);

  const debouncedQuery = useDebouncedValue(filters.query.trim(), 300);
  const storageKey = reviewOnly ? "criticalcare-review-views-v1" : "criticalcare-tender-views-v1";

  useEffect(() => {
    setViews(savedViewsFromStorage(storageKey));
  }, [storageKey]);

  const currentHash = tenderHref(selection);
  useEffect(() => {
    setPage(0);
  }, [currentHash]);

  const scopeLabel = tenderScopeLabel(
    selection,
    selection.category &&
      (categories.find((category) => category.key === selection.category)?.label ??
        labelOf(selection.category)),
    selection.region &&
      (regions.find((region) => region.key === selection.region)?.label ??
        labelOf(selection.region)),
  );

  // Determine if client-only refinement filters beyond /backend/tenders params are active
  const hasClientOnlyRefinements = Boolean(
    filters.exactReference ||
      filters.categories.length > 0 ||
      filters.buyer ||
      filters.institution ||
      filters.watchlist ||
      filters.deadlineFrom ||
      filters.deadlineTo,
  );
  const needsGlobalClientSort =
    !hasClientOnlyRefinements &&
    !isServerSortKey(sort.key) &&
    (serverMode !== "enabled" || serverTotal <= 200);
  const useClientPagingOnServer = hasClientOnlyRefinements || needsGlobalClientSort;

  // Query server-paginated /backend/tenders unless fallback overview.tenders already handled an unavailable endpoint
  const effectiveStatusParam = reviewOnly
    ? filters.status || "review"
    : filters.status || selection.bucket;
  const effectiveRegionParam = filters.region || (!reviewOnly ? selection.region : undefined) || undefined;
  const effectiveCategoryParam = (!reviewOnly && selection.category) || undefined;
  const effectiveScopeParam = (!reviewOnly && selection.scope) || undefined;
  const effectiveSourceParam = filters.source || undefined;
  const effectivePipelineStageParam: PipelineFilterStage | undefined = filters.pipelineStage || undefined;
  const effectiveServerSort = mapSortToServer(sort.key);
  const effectiveServerOrder: "asc" | "desc" = sort.reverse ? "desc" : "asc";

  useEffect(() => {
    // If we already detected /backend/tenders is not wired and we have overview.tenders fallback, skip re-hitting 404 on every keystroke
    if (serverMode === "fallback" && fallbackTenders.length > 0) return;

    const controller = new AbortController();
    setServerLoading(true);
    setServerError("");

    const requestPageSize = useClientPagingOnServer ? 200 : pageSize;
    const requestPage = useClientPagingOnServer ? 1 : page + 1;

    void fetchPaginatedTenders(
      {
        page: requestPage,
        page_size: requestPageSize,
        q: debouncedQuery || undefined,
        status: effectiveStatusParam,
        source: effectiveSourceParam,
        region: effectiveRegionParam,
        category: effectiveCategoryParam,
        scope: effectiveScopeParam,
        pipeline_stage: effectivePipelineStageParam,
        sort: effectiveServerSort,
        order: effectiveServerOrder,
      },
      controller.signal,
    )
      .then((response) => {
        if (controller.signal.aborted) return;
        setServerMode("enabled");
        setServerItems(response.items);
        setServerTotal(response.total);
        setServerPages(response.pages);
        setServerError("");
        setPipelineOverrides({});
      })
      .catch((error) => {
        if (controller.signal.aborted || isAbortError(error)) return;
        if (error instanceof ApiError && [404, 405, 501].includes(error.status)) {
          setServerMode("fallback");
          setServerError("");
        } else if (fallbackTenders.length > 0) {
          setServerMode("fallback");
          setServerError("");
        } else {
          setServerError(
            error instanceof Error
              ? error.message
              : "The tender register could not be loaded from /backend/tenders.",
          );
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setServerLoading(false);
      });

    return () => controller.abort();
  }, [
    serverMode,
    fallbackTenders.length,
    page,
    pageSize,
    debouncedQuery,
    effectiveStatusParam,
    effectiveSourceParam,
    effectiveRegionParam,
    effectiveCategoryParam,
    effectiveScopeParam,
    effectivePipelineStageParam,
    effectiveServerSort,
    effectiveServerOrder,
    useClientPagingOnServer,
    serverRevision,
  ]);

  const useServerDirect = serverMode === "enabled";
  const search = debouncedQuery.toLowerCase();
  const terms = search ? search.split(/\s+/) : [];
  const searchRanks = useLegacyTenderSearch(search, filters.exactReference, !useServerDirect);

  const baseTenders = useMemo(() => {
    if (useServerDirect) {
      return reviewOnly ? serverItems.filter((tender) => !tender.review_under) : serverItems;
    }
    return reviewOnly
      ? fallbackTenders.filter(
          (tender) =>
            !tender.review_under &&
            (reviewStatuses.includes(keyOf(tender.status)) || tender.material_review),
        )
      : fallbackTenders.filter((tender) => selectionMatches(tender, selection));
  }, [useServerDirect, serverItems, fallbackTenders, reviewOnly, selection]);

  const watchlistOptions = useMemo(
    () =>
      [
        ...new Set([
          ...baseTenders.flatMap((row) => (row.watchlist_buyer ? [row.watchlist_buyer] : [])),
          ...(filters.watchlist && filters.watchlist !== "__any__" ? [filters.watchlist] : []),
        ]),
      ].sort((a, b) => a.localeCompare(b, "en-IN")),
    [baseTenders, filters.watchlist],
  );

  const optionValues = (key: (typeof tenderFilterSelects)[number][0] | "category") => {
    const chosen = key === "category" ? filters.categories : [filters[key]];
    const observed = baseTenders.flatMap((row) => {
      if (key === "category" || key === "region") return splitValues(row[key]);
      const value = row[key];
      return value ? [value] : [];
    });
    const extra =
      key === "region"
        ? regions.map((r) => r.label)
        : key === "source"
          ? sourceOptions
          : key === "category"
            ? categories.map((c) => c.label)
            : [];
    return [...new Set([...observed, ...extra, ...chosen])]
      .filter(Boolean)
      .sort((a, b) => a.localeCompare(b, "en-IN"));
  };

  const clientFiltered = useMemo(() => {
    // When using pure server pagination without extra client-only filters, keep server order for server-sortable columns
    // and sort the fetched rows client-side when a non-server column is selected.
    if (useServerDirect && !useClientPagingOnServer) {
      if (isServerSortKey(sort.key)) {
        return baseTenders;
      }
      return [...baseTenders].sort((left, right) => compareTenderSort(left, right, sort));
    }

    return baseTenders
      .filter((tender) => {
        if (filters.exactReference && search && tender.id.toLowerCase() !== search) return false;
        if (
          filters.categories.length &&
          !splitValues(tender.category).some((value) => filters.categories.includes(value))
        ) {
          return false;
        }
        if (filters.region && !splitValues(tender.region).includes(filters.region)) return false;
        if (filters.watchlist === "__any__" && !tender.watchlist_buyer) return false;
        if (
          filters.watchlist &&
          filters.watchlist !== "__any__" &&
          tender.watchlist_buyer !== filters.watchlist
        ) {
          return false;
        }
        if (
          tenderFilterSelects.some(
            ([key]) => key !== "region" && filters[key] && filters[key] !== tender[key],
          )
        ) {
          return false;
        }
        if (filters.pipelineStage) {
          const pipeline = (tender.key && pipelineOverrides[tender.key]) || tender.pipeline;
          const stage: PipelineStage = pipeline?.pipeline_stage ?? "none";
          if (filters.pipelineStage === "active_pipeline") {
            if (!ACTIVE_PIPELINE_STAGES.has(stage)) return false;
          } else if (stage !== filters.pipelineStage) {
            return false;
          }
        }
        if (filters.deadlineFrom || filters.deadlineTo) {
          const date = deadlineDate(tender);
          if (
            !date ||
            (filters.deadlineFrom && date < filters.deadlineFrom) ||
            (filters.deadlineTo && date > filters.deadlineTo)
          ) {
            return false;
          }
        }
        if (useServerDirect) return true;
        if (filters.exactReference || !search || (tender.key && searchRanks?.has(tender.key))) {
          return true;
        }
        const searchable = [
          tender.title,
          tender.id,
          tender.source,
          tender.buyer,
          tender.institution,
          tender.watchlist_buyer,
          tender.category,
          tender.region,
          tender.disposition_explanation,
        ]
          .filter(Boolean)
          .join(" ")
          .toLowerCase();
        return terms.every((term) => searchable.includes(term));
      })
      .sort((left, right) => {
        if (search && !useServerDirect) {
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
        const a = left;
        const b = right;
        return compareTenderSort(a, b, sort);
      });
  }, [
    useServerDirect,
    useClientPagingOnServer,
    baseTenders,
    filters,
    pipelineOverrides,
    search,
    searchRanks,
    terms,
    sort,
  ]);

  const isPureServerPaged = useServerDirect && !useClientPagingOnServer;
  const totalCount = isPureServerPaged ? serverTotal : clientFiltered.length;
  const pageCount = isPureServerPaged
    ? Math.max(1, serverPages || Math.ceil(serverTotal / pageSize))
    : Math.max(0, Math.ceil(clientFiltered.length / pageSize));
  const current = isPureServerPaged ? page : Math.min(page, Math.max(0, pageCount - 1));
  const visibleRows = isPureServerPaged
    ? clientFiltered
    : clientFiltered.slice(current * pageSize, (current + 1) * pageSize);

  const exportRows = isPureServerPaged ? visibleRows : clientFiltered;
  const hasAllKeys = exportRows.every((tender) => Boolean(tender.key));
  const excelBlocked = exportRows.length > excelRowLimit || !hasAllKeys;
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
    const saved = persistViews([
      ...views,
      { name, filters, sort, ...(reviewOnly ? {} : { tenderHash: currentHash }) },
    ]);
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
    if (!reviewOnly) {
      window.location.hash = view.tenderHash?.startsWith("#tenders?") ? view.tenderHash : "#tenders";
    }
  }

  async function exportExcel() {
    if (excelLoading || !exportRows.length || excelBlocked) return;
    setExcelLoading(true);
    setExportError("");
    try {
      const response = await fetch("/backend/tenders/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids: exportRows.map((tender) => tender.key) }),
        signal: AbortSignal.timeout(30_000),
      });
      if (!response.ok) {
        const error = await response.json().catch(() => null);
        throw new Error(
          typeof error?.detail === "string"
            ? error.detail
            : `The export API returned HTTP ${response.status}.`,
        );
      }
      downloadTenderExport(await response.blob(), "criticalcare-tenders.xlsx");
    } catch (error) {
      setExportError(
        error instanceof Error ? error.message : "The Excel export could not be downloaded.",
      );
    } finally {
      setExcelLoading(false);
    }
  }

  function handleRetryAll() {
    setServerMode("unknown");
    setServerRevision((value) => value + 1);
    onChanged();
  }

  function effectivePipeline(tender: Tender): TenderPipelineSummary | null {
    if (tender.key && pipelineOverrides[tender.key]) {
      return pipelineOverrides[tender.key];
    }
    return tender.pipeline ?? null;
  }

  async function handleStatusChange(tender: Tender, nextStage: PipelineStage) {
    const tenderKey = tender.key;
    if (!tenderKey || shortlistingIds[tenderKey]) return;
    const current = effectivePipeline(tender);
    const previousOverride = pipelineOverrides[tenderKey];
    const optimistic: TenderPipelineSummary = {
      pipeline_stage: nextStage,
      emd_amount_inr: current?.emd_amount_inr ?? null,
      emd_exempt: Boolean(current?.emd_exempt),
      pre_bid_meeting_at: current?.pre_bid_meeting_at ?? null,
      assigned_owner: current?.assigned_owner ?? null,
      estimated_value_inr: current?.estimated_value_inr ?? null,
      quoted_value_inr: current?.quoted_value_inr ?? null,
      checklist_done: current?.checklist_done ?? 0,
      checklist_total: current?.checklist_total ?? 5,
    };

    setPipelineActionError("");
    setShortlistingIds((prev) => ({ ...prev, [tenderKey]: true }));
    setPipelineOverrides((prev) => ({ ...prev, [tenderKey]: optimistic }));

    try {
      const updated = await updateTenderPipeline(tenderKey, { pipeline_stage: nextStage });
      const checklistDone = Object.values(updated.checklist_json ?? {}).filter(Boolean).length;
      const synced: TenderPipelineSummary = {
        pipeline_stage: updated.pipeline_stage,
        emd_amount_inr: updated.emd_amount_inr,
        emd_exempt: updated.emd_exempt,
        pre_bid_meeting_at: updated.pre_bid_meeting_at,
        assigned_owner: updated.assigned_owner,
        estimated_value_inr: updated.estimated_value_inr,
        quoted_value_inr: updated.quoted_value_inr,
        checklist_done: checklistDone,
        checklist_total: 5,
      };
      setPipelineOverrides((prev) => ({ ...prev, [tenderKey]: synced }));
      notifyPipelineUpdated();
      onChanged();
    } catch (error) {
      setPipelineOverrides((prev) => {
        const next = { ...prev };
        if (previousOverride) next[tenderKey] = previousOverride;
        else delete next[tenderKey];
        return next;
      });
      setPipelineActionError(
        error instanceof Error ? error.message : "Could not update bid status.",
      );
    } finally {
      setShortlistingIds((prev) => {
        const next = { ...prev };
        delete next[tenderKey];
        return next;
      });
    }
  }

  const effectiveRegisterState: RegisterState =
    state === "unavailable" || state === "stale"
      ? state
      : serverError && visibleRows.length === 0
        ? "unavailable"
        : serverLoading && visibleRows.length === 0 && !fallbackTenders.length
          ? "loading"
          : state;

  const allKnownTenders = useServerDirect ? serverItems : fallbackTenders;

  useEffect(() => {
    if (!requestedTenderId) return;
    const match =
      allKnownTenders.find((t) => t.key === requestedTenderId) ??
      fallbackTenders.find((t) => t.key === requestedTenderId) ??
      (requestedTenderHint?.bidNumber
        ? allKnownTenders.find((t) => t.id === requestedTenderHint.bidNumber)
        : undefined);
    if (match) {
      setSelected(match);
      onClearRequestedTender?.();
      return;
    }

    const controller = new AbortController();
    const targetId = requestedTenderId;
    async function resolveTender() {
      try {
        const direct = await fetchTenderById(targetId, controller.signal);
        if (!controller.signal.aborted) {
          setSelected(direct);
          onClearRequestedTender?.();
          return;
        }
      } catch {
        if (controller.signal.aborted) return;
      }
      try {
        if (requestedTenderHint?.bidNumber) {
          const res = await fetchPaginatedTenders(
            { page: 1, page_size: 20, q: requestedTenderHint.bidNumber, status: "discovered" },
            controller.signal,
          );
          const found =
            res.items.find((item) => item.key === targetId) ??
            res.items.find((item) => item.id === requestedTenderHint.bidNumber);
          if (found && !controller.signal.aborted) {
            setSelected(found);
            onClearRequestedTender?.();
            return;
          }
        }
      } catch {
        if (controller.signal.aborted) return;
      }
      try {
        const full = await fetchFullOverview(controller.signal);
        const found = full.tenders?.find((item) => item.key === targetId);
        if (found && !controller.signal.aborted) {
          setSelected(found);
          onClearRequestedTender?.();
          return;
        }
      } catch {
        if (controller.signal.aborted) return;
      }
      if (!controller.signal.aborted) {
        setSelected({
          key: targetId,
          id: requestedTenderHint?.bidNumber ?? targetId,
          title: requestedTenderHint?.title ?? "Untitled tender",
          source: requestedTenderHint?.sourceName ?? "Official portal",
          published: null,
          deadline: requestedTenderHint?.closingDate ?? null,
          url: requestedTenderHint?.officialUrl ?? null,
          region: null,
          category: null,
          status: "review",
          buckets: ["discovered"],
          verification_reasons: [],
          equipment_verification: "pending",
          geography_verification: "pending",
          deadline_verification: "pending",
        });
        onClearRequestedTender?.();
      }
    }
    void resolveTender();
    return () => controller.abort();
  }, [requestedTenderId, requestedTenderHint, allKnownTenders, fallbackTenders, onClearRequestedTender]);

  return (
    <Panel
      title={reviewOnly ? "Review candidates" : "Tender register"}
      action={
        <div className="tender-export-actions">
          <button
            className="button"
            type="button"
            disabled={!exportRows.length}
            onClick={() => exportCsv(exportRows)}
          >
            <Download size={16} aria-hidden /> Export CSV
          </button>
          <button
            className="button"
            type="button"
            disabled={!exportRows.length || excelLoading || excelBlocked}
            onClick={() => void exportExcel()}
          >
            <Download size={16} aria-hidden />
            {excelLoading ? "Preparing Excel…" : "Export Excel"}
          </button>
        </div>
      }
    >
      {reviewOnly ? <ManualTenderImport onImported={handleRetryAll} /> : null}
      {!reviewOnly ? <TenderStatusTabs selection={selection} counts={counts} /> : null}

      <div
        id={reviewOnly ? undefined : "tender-tab-results"}
        role={reviewOnly ? undefined : "tabpanel"}
        aria-labelledby={reviewOnly ? undefined : `tender-tab-${selection.bucket}`}
      >
        {!reviewOnly && scopeLabel ? (
          <div className="tender-scope">
            <strong>{scopeLabel}</strong>
            <TextLink to={tenderHref({ bucket: selection.bucket }).slice(1)}>
              Clear overview selection
            </TextLink>
          </div>
        ) : null}

        <div className="table-tools">
          <label className="search-field">
            <Search size={17} aria-hidden />
            <input
              value={filters.query}
              maxLength={240}
              placeholder="Search tenders or IDs"
              aria-label="Search tenders or IDs"
              onChange={(event) => updateFilters({ query: event.target.value })}
            />
          </label>
          <label className="tender-filter-check">
            <input
              type="checkbox"
              checked={filters.exactReference}
              onChange={(event) => updateFilters({ exactReference: event.target.checked })}
            />
            Exact reference
          </label>
          <label className="table-inline-select">
            <span>Pipeline</span>
            <select
              aria-label="Filter by bid pipeline stage"
              value={filters.pipelineStage}
              onChange={(event) =>
                updateFilters({ pipelineStage: event.target.value as PipelineFilterStage | "" })
              }
            >
              {PIPELINE_FILTER_OPTIONS.map((opt) => (
                <option key={opt.value || "all"} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="button" onClick={clearFilters}>
            Clear filters
          </button>
          <div className="table-tools-group">
            <label className="table-inline-select">
              <span>Per page</span>
              <select
                aria-label="Results per page"
                value={pageSize}
                onChange={(event) => {
                  setPageSize(Number(event.target.value));
                  setPage(0);
                }}
              >
                <option value={12}>12</option>
                <option value={25}>25</option>
                <option value={50}>50</option>
                <option value={100}>100</option>
              </select>
            </label>
          </div>
        </div>

        <details className="tender-controls">
          <summary>
            Filters
            {filters.categories.length ? ` · ${filters.categories.length} equipment groups` : ""}
          </summary>
          <div className="tender-filters">
            <fieldset className="tender-category-filter">
              <legend>Equipment groups</legend>
              {optionValues("category").length ? (
                optionValues("category").map((category) => (
                  <label className="tender-filter-check" key={category}>
                    <input
                      type="checkbox"
                      checked={filters.categories.includes(category)}
                      onChange={(event) =>
                        updateFilters({
                          categories: event.target.checked
                            ? [...filters.categories, category]
                            : filters.categories.filter((value) => value !== category),
                        })
                      }
                    />
                    {labelOf(category)}
                  </label>
                ))
              ) : (
                <p>No equipment groups recorded.</p>
              )}
            </fieldset>
            <div className="tender-filter-grid">
              {tenderFilterSelects.map(([key, label]) => (
                <label key={key}>
                  {label}
                  <select
                    value={filters[key]}
                    onChange={(event) => updateFilters({ [key]: event.target.value })}
                  >
                    <option value="">Any</option>
                    {optionValues(key).map((option) => (
                      <option key={option} value={option}>
                        {key === "status" ? tenderStatus(option) : option}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
              <label>
                Watchlist buyer
                <select
                  value={filters.watchlist}
                  onChange={(event) => updateFilters({ watchlist: event.target.value })}
                >
                  <option value="">Any</option>
                  <option value="__any__">
                    Any watchlist buyer (
                    {count(baseTenders.filter((row) => Boolean(row.watchlist_buyer)).length)})
                  </option>
                  {watchlistOptions.map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Deadline from (IST)
                <input
                  type="date"
                  value={filters.deadlineFrom}
                  max={filters.deadlineTo || undefined}
                  onChange={(event) => updateFilters({ deadlineFrom: event.target.value })}
                />
              </label>
              <label>
                Deadline to (IST)
                <input
                  type="date"
                  value={filters.deadlineTo}
                  min={filters.deadlineFrom || undefined}
                  onChange={(event) => updateFilters({ deadlineTo: event.target.value })}
                />
              </label>
            </div>
          </div>
        </details>

        <details className="tender-controls">
          <summary>Saved views{selectedView ? ` · ${selectedView}` : ""}</summary>
          <div className="tender-views">
            <select
              aria-label="Saved view"
              value={selectedView}
              onChange={(event) => applyView(event.target.value)}
            >
              <option value="">Choose a view</option>
              {views.map((view) => (
                <option key={view.name} value={view.name}>
                  {view.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="button"
              disabled={!selectedView}
              onClick={() => {
                const saved = persistViews(views.filter((entry) => entry.name !== selectedView));
                setSelectedView("");
                setViewMessage(saved ? "View removed." : "View removed for this page session.");
              }}
            >
              Remove view
            </button>
            <input
              aria-label="New view name"
              placeholder="New view name"
              maxLength={80}
              value={viewName}
              onChange={(event) => {
                setViewName(event.target.value);
                setViewMessage("");
              }}
            />
            <button type="button" className="button" disabled={!viewName.trim()} onClick={saveView}>
              Save current view
            </button>
            {viewMessage ? <p role="status">{viewMessage}</p> : null}
          </div>
        </details>

        {serverError ? (
          <div className="panel-section-pad">
            <InlineBanner
              tone="warn"
              title="Tender query failed"
              detail={serverError}
              onRetry={handleRetryAll}
            />
          </div>
        ) : null}

        {exportError ? (
          <p className="tender-table-message" role="alert">
            {exportError}
          </p>
        ) : null}
        {pipelineActionError ? (
          <p className="tender-table-message" role="alert">
            {pipelineActionError}
          </p>
        ) : null}
        {excelBlocked && exportRows.length > 0 ? (
          <p className="tender-table-message">
            {hasAllKeys
              ? "Filter to 10,000 or fewer tenders to export Excel."
              : "Excel export requires a stored record identifier for every result."}
          </p>
        ) : null}

        {serverLoading && visibleRows.length === 0 && effectiveRegisterState === "loading" ? (
          <TableSkeleton rows={6} columns={6} />
        ) : visibleRows.length === 0 ? (
          <RegisterEmpty
            state={effectiveRegisterState}
            filtered={hasFilters || Boolean(scopeLabel && !reviewOnly)}
            reviewOnly={reviewOnly}
            selection={selection}
            discovered={counts.discovered}
            awaiting={counts.awaiting_verification}
            scanStatus={scanStatus}
            scanUnavailable={scanUnavailable}
            hasSourceIssues={hasSourceIssues}
            onClear={clearFilters}
            onRefresh={handleRetryAll}
          />
        ) : (
          <>
            <div className="table-scroll" tabIndex={0} role="region" aria-label="Tender table">
              <table>
                <thead>
                  <tr>
                    <th scope="col" style={{ inlineSize: "120px" }}>
                      Bid status
                    </th>
                    {tableFields.map(([key, label]) => (
                      <th
                        key={key}
                        scope="col"
                        className={key === "quantity" || key === "remaining" ? "cell-numeric" : undefined}
                        aria-sort={
                          sort.key === key ? (sort.reverse ? "descending" : "ascending") : "none"
                        }
                      >
                        <button
                          type="button"
                          onClick={() => {
                            setSort({ key, reverse: sort.key === key && !sort.reverse });
                            setSelectedView("");
                            setPage(0);
                          }}
                        >
                          {label}
                          {sort.key === key ? (
                            sort.reverse ? (
                              <ArrowDown size={12} aria-hidden />
                            ) : (
                              <ArrowUp size={12} aria-hidden />
                            )
                          ) : null}
                        </button>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {visibleRows.map((tender) => {
                    const pipeline = effectivePipeline(tender);
                    const stage: PipelineStage = getPipelineStageMeta(pipeline?.pipeline_stage).value;
                    const isBusy = Boolean(tender.key && shortlistingIds[tender.key]);
                    return (
                    <tr key={tender.key ?? `${tender.source}:${tender.id}`}>
                      <td>
                        {tender.key ? (
                          <select
                            className="bid-status-select"
                            data-status={stage}
                            aria-label={`Bid status for ${tender.id}`}
                            value={stage}
                            disabled={isBusy}
                            onClick={(event) => event.stopPropagation()}
                            onChange={(event) => {
                              event.stopPropagation();
                              void handleStatusChange(tender, event.target.value as PipelineStage);
                            }}
                          >
                            {ALL_PIPELINE_STAGE_OPTIONS.map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {opt.value === "none" ? "—" : opt.label}
                              </option>
                            ))}
                          </select>
                        ) : null}
                      </td>
                      <td>
                        <button
                          className="table-title"
                          type="button"
                          onClick={() => setSelected(tender)}
                        >
                          {tender.title}
                        </button>
                        {pipeline?.emd_exempt || pipeline?.emd_amount_inr != null ? (
                          <div className="pipeline-card-pills tender-title-cell-pills">
                            {pipeline?.emd_exempt ? (
                              <span className="pipeline-progress-pill">EMD Exempt</span>
                            ) : pipeline?.emd_amount_inr != null ? (
                              <span
                                className="pipeline-progress-pill"
                                title={`EMD ${formatInr(pipeline.emd_amount_inr)}`}
                              >
                                EMD {formatCompactInr(pipeline.emd_amount_inr)}
                              </span>
                            ) : null}
                          </div>
                        ) : null}
                        {tender.synthesized_title ? (
                          <small className="tender-context">Generated listing label</small>
                        ) : null}
                      </td>
                      <td>
                        {tender.category ? labelOf(tender.category) : "Equipment unknown"}
                        <small className="tender-context">
                          {verificationLabel(tender.equipment_verification)}
                        </small>
                      </td>
                      <td className="cell-mono">
                        {tender.id}
                        {tenderIsListingOnly(tender) ? (
                          <small className="tender-context">Provisional listing reference</small>
                        ) : null}
                      </td>
                      <td>{tender.buyer ?? "Buyer unknown"}</td>
                      <td>{tender.institution ?? "Institution unknown"}</td>
                      <td>
                        {tender.region ?? "Region unknown"}
                        <small className="tender-context">
                          {verificationLabel(tender.geography_verification)}
                        </small>
                      </td>
                      <td className="cell-numeric">{tender.quantity ?? "Quantity unknown"}</td>
                      <td className="cell-tabular">
                        {tender.published ? formattedDate(tender.published) : "Publication date unknown"}
                      </td>
                      <td className="cell-tabular">
                        {displayedDeadline(tender)}
                        {tender.submission_opens_at &&
                        (tender.buckets.includes("verified_upcoming") ||
                          tender.buckets.includes("published_upcoming")) ? (
                          <small className="tender-context">
                            Submissions open {submissionTime(tender.submission_opens_at)}
                            {tender.submission_closes_at
                              ? ` · Published close ${submissionTime(tender.submission_closes_at)}`
                              : ""}
                          </small>
                        ) : null}
                        {deadlineNote(tender) ? (
                          <small className="tender-context">{deadlineNote(tender)}</small>
                        ) : null}
                      </td>
                      <td className="cell-numeric">{daysRemaining(tender)}</td>
                      <td className="tender-verification-cell">
                        <TenderLifecycle
                          buckets={tender.buckets}
                          primaryDisposition={tender.primary_disposition}
                        />
                        <TenderReasons reasons={tender.verification_reasons} compact />
                        {!tender.verification_reasons.length ? (
                          <DispositionExplanation explanation={tender.disposition_explanation} />
                        ) : null}
                      </td>
                      <td>
                        {tender.source}
                        {safeSource(tender.url) ? (
                          <a
                            className="text-link tender-official-link"
                            href={safeSource(tender.url) ?? undefined}
                            target="_blank"
                            rel="noreferrer"
                            aria-label={`Open official notice for ${tender.id}`}
                          >
                            Official notice <ArrowUpRight size={13} aria-hidden />
                          </a>
                        ) : (
                          <small className="tender-context">Official URL unavailable</small>
                        )}
                      </td>
                      <td className="cell-tabular">
                        {tender.checked ? formattedDate(tender.checked) : "Pending official check"}
                      </td>
                    </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <footer className="table-pagination">
              <span>
                {numberFormat.format(totalCount)} results · Page {current + 1} of{" "}
                {Math.max(1, pageCount)}
                {serverLoading ? " · Updating…" : ""}
              </span>
              <div>
                <button
                  type="button"
                  className="button"
                  disabled={current <= 0 || serverLoading}
                  onClick={() => setPage((value) => Math.max(0, value - 1))}
                >
                  Previous
                </button>
                <button
                  type="button"
                  className="button"
                  disabled={current + 1 >= pageCount || serverLoading}
                  onClick={() => setPage((value) => value + 1)}
                >
                  Next
                </button>
              </div>
            </footer>
          </>
        )}
      </div>

      {selected ? (
        <TenderDetailDrawer
          tender={
            (selected.key && allKnownTenders.find((tender) => tender.key === selected.key)) ||
            selected
          }
          regions={regions}
          onClose={() => setSelected(null)}
          onChanged={handleRetryAll}
          onOpenPrimary={
            selected.review_under
              ? () => {
                  const primary = allKnownTenders.find(
                    (tender) => tender.key === selected.review_under,
                  );
                  if (primary) setSelected(primary);
                }
              : undefined
          }
        />
      ) : null}
    </Panel>
  );
}
