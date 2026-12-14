import type { LucideIcon } from "lucide-react";
import type { Source } from "../dashboard-ui";
import type { TenderCounts, TenderSelection } from "../tender-visibility";

export type Check = {
  name: string;
  status: string;
  detail: string;
};

export type RuntimeIdentity = {
  canonical_project_path: string;
  git_revision: string;
  backend_version: string;
  alembic_revision: string;
  parser_version: string;
  worker_identity: string;
  database_identity: string;
};

export type Health = {
  status: "ready" | "degraded";
  checks: Check[];
  runtime_identity?: RuntimeIdentity;
};

export type Dimension = {
  key: string;
  label: string;
  active?: number | null;
  candidates?: number | null;
  confirmed?: number | null;
};

export type EquipmentDimension = Dimension & { icon: LucideIcon };

export type TenderDimensions = {
  equipment?: string;
  geography?: string;
  lifecycle?: string;
  workflow?: string;
  legal?: string;
};

export type TenderClarification = {
  question?: string;
  text?: string;
  source_url?: string | null;
  label?: string | null;
};

export type Tender = {
  key?: string;
  id: string;
  title: string;
  source: string;
  published: string | null;
  deadline: string | null;
  url: string | null;
  region: string | null;
  category: string | null;
  status: string;
  buyer?: string | null;
  institution?: string | null;
  quantity?: number | null;
  checked?: string | null;
  listing_reference_only?: boolean;
  synthesized_title?: boolean;
  deadline_date?: string | null;
  reported_deadline_date?: string | null;
  buckets: string[];
  verification_reasons: string[];
  submission_opens_at?: string | null;
  submission_closes_at?: string | null;
  submission_window_checked_at?: string | null;
  submission_window_url?: string | null;
  procurement_stage?: string | null;
  gte_reported_closing?: string | null;
  original_closing_under_review?: string | null;
  review_under?: string | null;
  equipment_verification: string;
  geography_verification: string;
  deadline_verification: string;
  confirmed_relevant?: boolean;
  recently_discovered?: boolean;
  recently_extended?: boolean;
  candidate_category_keys?: string[];
  confirmed_category_keys?: string[];
  region_keys?: string[];
  verified_equipment_regions?: Record<string, string[]>;
  material_review?: boolean;
  closing_24h?: boolean;
  closing_3?: boolean;
  closing_7?: boolean;
  closing_14?: boolean;
  primary_disposition?: string | null;
  dimensions?: TenderDimensions | null;
  secondary_badges?: string[];
  confirmed_equipment?: boolean;
  target_region_confirmed?: boolean;
  watchlist_buyer?: string | null;
  disposition_explanation?: string;
  clarifications?: TenderClarification[];
};

export type Counts = Partial<
  Record<
    | "active"
    | "closing_24h"
    | "closing_3"
    | "closing_7"
    | "closing_14"
    | "review"
    | "newly_discovered"
    | "recently_extended"
    | "source_failures"
    | "captcha_required",
    number | null
  >
>;

export type ScanSummaryBrief = {
  status: string;
  detail?: string;
  updated_at?: string;
};

export type OverviewCoverage = {
  observed_sources: number;
  source_failures: number;
  captcha_required: number;
  newly_discovered: number;
  recently_extended: number;
  material_review?: number;
  last_successful_scan?: string | null;
  last_official_verification?: string | null;
  scan_schedule?: string;
};

export type Overview = {
  counts: Counts;
  categories: Dimension[];
  regions: Dimension[];
  sources: Source[];
  tenders?: Tender[];
  buckets: TenderCounts;
  confirmed_relevant?: number | null;
  confirmed_equipment?: number | null;
  target_region_confirmed?: number | null;
  disposition_counts?: Partial<Record<string, number | null>>;
  scan?: ScanSummaryBrief | null;
  scan_status?: string | null;
  status?: string;
  detail?: string;
  coverage?: OverviewCoverage;
};

export type PaginatedTendersResponse = {
  items: Tender[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
};

export type TendersQueryParams = {
  page: number;
  page_size: number;
  q?: string;
  status?: string;
  source?: string;
  region?: string;
  sort?: "closing_at" | "published_at" | "title" | "source";
  order?: "asc" | "desc";
};

export type RateContractValidity = "active" | "expired" | "unknown";

export type RateContractItem = {
  id: string;
  sr_no?: number;
  item_name: string;
  vendor: string | null;
  approved_price: number | string | null;
  approved_price_text?: string | null;
  currency?: string | null;
  unit?: string | null;
  valid_from?: string | null;
  valid_to?: string | null;
  validity_status?: RateContractValidity | string | null;
  tender_reference?: string | null;
  rc_number?: string | null;
  underlying_tender_code?: string | null;
  tracked_categories?: string[];
  source_url?: string | null;
  fetched_at?: string | null;
  // Optional fallback aliases if catalogue adapts field names
  catalogue_item?: string | null;
  rate?: number | string | null;
  price?: number | string | null;
  supplier?: string | null;
  manufacturer?: string | null;
};

export type RateContractsResponse = {
  items: RateContractItem[];
  total: number;
  page: number;
  page_size: number;
  pages?: number;
  last_refreshed_at?: string | null;
};

export type RateContractsRefreshResponse = {
  status: "completed" | "failed" | string;
  fetched?: number;
  message?: string;
  last_refreshed_at?: string | null;
};

export type AssistanceSessionState =
  | "open"
  | "bootstrapping"
  | "awaiting_captcha"
  | "retrying"
  | "resolved"
  | "retry_failed"
  | "captcha_rejected"
  | "browser_unavailable"
  | "manual_only";

export type AssistanceTargetContext = {
  organisation?: string | null;
  tender_ref?: string | null;
  page_key?: string | null;
  page_number?: number | null;
  description?: string | null;
};

export type AssistanceTask = {
  id: string;
  scan_id: string;
  source_key: string;
  name: string;
  url: string | null;
  page_number: number | null;
  page_key: string | null;
  reason: string;
  detected_at: string;
  status: "open" | "deferred" | "resolved";
  last_checkpoint: number | null;
  session_state?: AssistanceSessionState;
  session_message?: string | null;
  session_updated_at?: string | null;
  session_continuation_supported?: boolean;
  entry_url?: string | null;
  target_context?: AssistanceTargetContext | null;
};

export type AssistanceSessionPoll = {
  task_id: string;
  session_state: AssistanceSessionState;
  session_message: string | null;
  session_updated_at: string | null;
};

export type AssistanceDiagnostics = {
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

export type AssistanceResponse = {
  tasks: AssistanceTask[];
  workflow_diagnostics?: AssistanceDiagnostics;
};

export type NavViewKey =
  | "overview"
  | "tenders"
  | "rate-contracts"
  | "scan-monitor"
  | "review-queue"
  | "institutions"
  | "coverage"
  | "assistance"
  | "activity"
  | "insights"
  | "settings";

export type NavLink = {
  key: NavViewKey;
  label: string;
  icon: LucideIcon;
  group: "Workspace" | "Intelligence" | "Preferences";
};

export type RouteState = {
  view: NavViewKey;
  selection: TenderSelection;
};

export type RegisterState = "loading" | "unavailable" | "stale" | "ready";
