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

export type PipelineStage =
  | "none"
  | "shortlisted"
  | "preparing_docs"
  | "submitted"
  | "won"
  | "lost"
  | "no_bid";

export type PipelineFilterStage = PipelineStage | "active_pipeline";

export type BidChecklist = {
  tech_specs_checked?: boolean;
  oem_maf_ready?: boolean;
  emd_arranged?: boolean;
  boq_priced?: boolean;
  docs_uploaded?: boolean;
};

export type TenderPipelineSummary = {
  pipeline_stage: PipelineStage;
  emd_amount_inr: number | null;
  emd_exempt: boolean;
  pre_bid_meeting_at: string | null;
  assigned_owner: string | null;
  estimated_value_inr?: number | null;
  quoted_value_inr?: number | null;
  checklist_done?: number;
  checklist_total?: number;
};

export type TenderPipelineRecord = {
  tender_id: string;
  pipeline_stage: PipelineStage;
  emd_amount_inr: number | null;
  emd_exempt: boolean;
  estimated_value_inr: number | null;
  quoted_value_inr: number | null;
  pre_bid_meeting_at: string | null;
  pre_bid_location: string | null;
  assigned_owner: string | null;
  internal_notes: string | null;
  costing_notes: string | null;
  checklist_json: BidChecklist;
  created_at: string | null;
  updated_at: string | null;
  suggested_emd_inr: number | null;
  suggested_pre_bid_at: string | null;
};

export type TenderPipelinePatch = {
  pipeline_stage?: PipelineStage;
  emd_amount_inr?: number | null;
  emd_exempt?: boolean;
  estimated_value_inr?: number | null;
  quoted_value_inr?: number | null;
  pre_bid_meeting_at?: string | null;
  pre_bid_location?: string | null;
  assigned_owner?: string | null;
  internal_notes?: string | null;
  costing_notes?: string | null;
  checklist_json?: BidChecklist;
};

export type PipelineUpcomingEvent = {
  tender_id: string;
  bid_number: string;
  title: string;
  institution: string | null;
  pipeline_stage: PipelineStage;
  event_type: "submission_deadline" | "pre_bid_meeting";
  event_at: string;
  location: string | null;
  emd_amount_inr: number | null;
  emd_exempt: boolean;
};

export type PipelineSummary = {
  stage_counts: Record<Exclude<PipelineStage, "none">, number>;
  active_count: number;
  total_active_emd_inr: number;
  total_active_estimated_value_inr: number;
  total_active_quoted_value_inr: number;
  upcoming_events_7d: number;
  upcoming_deadlines: PipelineUpcomingEvent[];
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
  pipeline?: TenderPipelineSummary | null;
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
  category?: string;
  scope?: string;
  pipeline_stage?: PipelineFilterStage | "";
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
  scan_id?: string | null;
  source_key: string;
  name: string;
  source_name?: string;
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

export type AssistedPortal = {
  source_key: string;
  name: string;
  entry_url: string;
  portal_home_url?: string | null;
  indirect_sources: string[];
  reason: string;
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
  assisted_portals?: AssistedPortal[];
  workflow_diagnostics?: AssistanceDiagnostics;
};

export type CoverageMode =
  | "direct_automated"
  | "covered_via_shared_portal"
  | "interactive_handoff"
  | "manual_only";

export type UpstreamStatus = {
  code: string;
  label: string;
  detail: string;
};

export type CoverageSourceRow = {
  key: string;
  name: string;
  group: string;
  url: string | null;
  registered: boolean;
  classification: string;
  shared_with: string | null;
  indirect_sources?: string[];
  coverage_mode?: CoverageMode;
  upstream_status?: UpstreamStatus | null;
  manual_check_date: string | null;
  unresolved_tasks: number;
  scan_scope: string | null;
  scan_started_at: string | null;
  expected_pages: number;
  completed_pages: number;
  remaining_pages: number;
  can_resume: boolean;
  candidates: number;
  confirmed_equipment: number;
  verified_active: number;
  last_error: string | null;
  next_action: string | null;
  discovery_methods: string[];
  pagination_observed: boolean;
  document_route: boolean;
  primary_source_originals_saved: boolean;
  corrigendum_route: boolean;
  captcha_observed: boolean;
  last_successful_validation: string | null;
  limits: string[];
  method_checks: {
    method: string;
    last_successful_validation: string;
    pages_in_last_successful_scan: number;
  }[];
};

export type CoverageSourcesResponse = {
  rows: CoverageSourceRow[];
  basis: string;
  totals: Record<string, number | Partial<Record<CoverageMode, number>>> & {
    registered?: number;
    coverage_modes?: Partial<Record<CoverageMode, number>>;
  };
};

export type NavViewKey =
  | "overview"
  | "tenders"
  | "pipeline"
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
  group: "Workspace" | "Operations" | "Directory & System";
};

export type RouteState = {
  view: NavViewKey;
  selection: TenderSelection;
};

export type RegisterState = "loading" | "unavailable" | "stale" | "ready";
