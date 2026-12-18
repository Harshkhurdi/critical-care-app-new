"use client";

import { useEffect, useState } from "react";
import { Badge, InlineBanner, Panel, TableSkeleton, TextLink, safeSource, type Tone } from "./dashboard-ui";
import {
  ASSISTED_PORTAL_KEYS,
  deriveCoverageMode,
  getIndirectSourceKeys,
  parentConnectorLabel,
} from "./lib/api";
import type { CoverageMode, CoverageSourcesResponse, UpstreamStatus } from "./lib/types";
import "./tender-visibility.css";

type Cell = {
  region: string;
  region_key: string;
  equipment: string;
  equipment_key: string;
  configured_sources: string[];
  implemented_sources: string[];
  checked_sources: string[];
  access_limits: string[];
  executed_regional_queries: number;
  outstanding_regional_queries: number;
  regional_pages_processed: number;
  regional_pages_remaining: number;
  candidates: number;
  confirmed_equipment: number;
  verified_delivery: number;
  verified_active: number;
  result?: string;
  last_verified_status?: string | null;
};

type Matrix = {
  scope_scan: { status: string; started_at: string } | null;
  rows: Cell[];
  basis: string;
};

type RequiredSource = {
  key: string;
  name: string;
  group: string;
  url: string | null;
  registered: boolean;
  classification: keyof typeof automationLabels;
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

type SourceMatrix = {
  rows: RequiredSource[];
  basis: string;
  totals: CoverageSourcesResponse["totals"];
};

const automationLabels = {
  automated_validated: "Automated and validated",
  automated_partial: "Automated with gaps",
  manual_only: "Manual-only",
  shared_publication: "Shared official publication",
  permission_required: "Permission required",
  blocked_by_portal: "Blocked by portal",
  temporarily_unavailable: "Temporarily unavailable",
  no_relevant_route: "No relevant route found",
  not_implemented: "Unimplemented",
  user_disabled: "Excluded from automation",
};

const attention = new Set([
  "automated_partial",
  "manual_only",
  "permission_required",
  "blocked_by_portal",
  "temporarily_unavailable",
  "not_implemented",
]);

type CoverageCategoryKey =
  | "automated_http"
  | "automated_playwright"
  | "captcha_assisted"
  | "indirect_gem_nic"
  | "dead_disallowed";

const COVERAGE_CATEGORIES: Record<
  CoverageCategoryKey,
  { label: string; pillClass: string }
> = {
  automated_http: { label: "Automated HTTP", pillClass: "coverage-cat-http" },
  automated_playwright: { label: "Automated Playwright", pillClass: "coverage-cat-playwright" },
  captcha_assisted: { label: "CAPTCHA-Assisted", pillClass: "coverage-cat-captcha" },
  indirect_gem_nic: { label: "Indirect GeM/NIC", pillClass: "coverage-cat-indirect" },
  dead_disallowed: { label: "Dead/Disallowed", pillClass: "coverage-cat-dead" },
};

const CAPTCHA_PORTAL_KEYS = new Set([
  "cppp",
  "cppp-epublish",
  "punjab-eproc",
  "chandigarh-etenders",
  "hp-etenders",
  "jk-etenders",
  "haryana-etenders",
  "uttarakhand-etenders",
]);

function describeEvidenceRoute(
  source: RequiredSource,
  mode: CoverageMode,
): { label: string; tone: Tone; detail?: string } {
  if (mode === "direct_automated") {
    if (source.document_route) {
      return {
        label: "Auto listings + Auto PDFs",
        tone: "ok",
      };
    }
    return {
      label: "Auto listings + Manual PDF",
      tone: "info",
      detail:
        CAPTCHA_PORTAL_KEYS.has(source.key) || source.captcha_observed
          ? "Listing scans are automated; document downloads are CAPTCHA-gated."
          : "Listing scans are automated; documents require manual retrieval.",
    };
  }
  if (mode === "interactive_handoff") {
    return {
      label: "Interactive Handoff",
      tone: "accent",
      detail: "On-demand headed-browser check plus shared portal monitoring.",
    };
  }
  if (mode === "covered_via_shared_portal") {
    return {
      label: "Covered via Shared Portal",
      tone: "info",
    };
  }
  return {
    label: "Manual Only",
    tone: "warn",
    detail: "Automated crawling disallowed; manual portal lookup only.",
  };
}

function deriveCoverageCategory(source: RequiredSource): CoverageCategoryKey {
  if (source.coverage_mode === "interactive_handoff" || ASSISTED_PORTAL_KEYS.has(source.key)) {
    return "captcha_assisted";
  }
  const isAutomated = ["automated_validated", "automated_partial"].includes(source.classification);
  if (CAPTCHA_PORTAL_KEYS.has(source.key) || (isAutomated && source.captcha_observed)) {
    return "captcha_assisted";
  }
  const methodsText = source.discovery_methods.join(" ").toLowerCase();
  if (isAutomated && (methodsText.includes("playwright") || methodsText.includes("browser"))) {
    return "automated_playwright";
  }
  if (isAutomated) {
    return "automated_http";
  }
  if (
    source.coverage_mode === "covered_via_shared_portal" ||
    source.classification === "shared_publication" ||
    source.shared_with ||
    (source.indirect_sources && source.indirect_sources.length > 0)
  ) {
    return "indirect_gem_nic";
  }
  return "dead_disallowed";
}

const scanDate = new Intl.DateTimeFormat("en-IN", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "Asia/Kolkata",
});

function formatScanTimestamp(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : `${scanDate.format(parsed)} IST`;
}

export function CoverageMatrix() {
  const [matrix, setMatrix] = useState<Matrix | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoadFailed(false);
    void fetch("/backend/coverage/matrix", { cache: "no-store", signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("Coverage is unavailable");
        return response.json() as Promise<Matrix>;
      })
      .then(setMatrix)
      .catch(() => {
        if (!controller.signal.aborted) setLoadFailed(true);
      });
    return () => controller.abort();
  }, [revision]);

  return (
    <Panel title="Regional equipment coverage">
      {loadFailed ? (
        <div className="panel-body">
          <InlineBanner
            tone="warn"
            title="Regional coverage could not be loaded"
            detail="Check that the local backend is running and retry."
            onRetry={() => setRevision((v) => v + 1)}
          />
        </div>
      ) : null}
      {!matrix && !loadFailed ? <TableSkeleton rows={6} columns={6} /> : null}
      {matrix ? (
        <>
          <div className="coverage-meta-strip">
            <span>{matrix.basis}</span>
            <span className="coverage-meta-timestamp">
              {matrix.scope_scan
                ? `Scan started ${formatScanTimestamp(matrix.scope_scan.started_at)} (${matrix.scope_scan.status}).`
                : "No scan has run yet."}
            </span>
          </div>
          <div
            className="table-scroll"
            tabIndex={0}
            role="region"
            aria-label="Regional equipment coverage table"
          >
            <table aria-label="Regional equipment coverage">
              <thead>
                <tr>
                  <th scope="col">Region</th>
                  <th scope="col">Equipment</th>
                  <th scope="col" className="num-col">
                    Candidates
                  </th>
                  <th scope="col" className="num-col">
                    Confirmed equipment
                  </th>
                  <th scope="col" className="num-col">
                    Verified delivery
                  </th>
                  <th scope="col" className="num-col">
                    Verified active
                  </th>
                  <th scope="col">Regional discovery</th>
                </tr>
              </thead>
              <tbody>
                {matrix.rows.map((row) => (
                  <tr key={`${row.region_key}:${row.equipment_key}`}>
                    <th scope="row">{row.region}</th>
                    <td>{row.equipment}</td>
                    <td className={`num-col${row.candidates ? "" : " num-muted"}`}>
                      {row.candidates}
                    </td>
                    <td className={`num-col${row.confirmed_equipment ? "" : " num-muted"}`}>
                      {row.confirmed_equipment}
                    </td>
                    <td className={`num-col${row.verified_delivery ? "" : " num-muted"}`}>
                      {row.verified_delivery}
                    </td>
                    <td className={`num-col${row.verified_active ? "" : " num-muted"}`}>
                      {row.verified_active > 0 ? (
                        <span className="coverage-active-pill">{row.verified_active}</span>
                      ) : (
                        row.verified_active
                      )}
                    </td>
                    <td>
                      <details>
                        <summary>
                          {row.regional_pages_processed} pages checked ·{" "}
                          {row.regional_pages_remaining} remaining
                        </summary>
                        {row.result ? <p>{row.result}</p> : null}
                        {row.last_verified_status ? (
                          <p>
                            Last verified status{" "}
                            {formatScanTimestamp(row.last_verified_status)}
                          </p>
                        ) : null}
                        <p>
                          {row.executed_regional_queries} queries checked ·{" "}
                          {row.outstanding_regional_queries} outstanding
                        </p>
                        <dl>
                          <dt>Configured sources</dt>
                          <dd>{row.configured_sources.join(", ") || "None"}</dd>
                          <dt>Implemented sources</dt>
                          <dd>{row.implemented_sources.join(", ") || "None"}</dd>
                          <dt>Checked sources</dt>
                          <dd>{row.checked_sources.join(", ") || "None"}</dd>
                        </dl>
                        {row.access_limits.length ? (
                          <ul>
                            {row.access_limits.map((limit) => (
                              <li key={limit}>{limit}</li>
                            ))}
                          </ul>
                        ) : null}
                      </details>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : null}
    </Panel>
  );
}

export function SourceRequirements() {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<SourceMatrix | null>(null);
  const [error, setError] = useState(false);
  const [filter, setFilter] = useState("all");
  const [categoryFilter, setCategoryFilter] = useState<"all" | CoverageCategoryKey>("all");
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setError(false);
    void fetch("/backend/coverage/sources", { cache: "no-store", signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("Source coverage is unavailable.");
        return response.json() as Promise<SourceMatrix>;
      })
      .then((matrix) => {
        if (!controller.signal.aborted) {
          setData(matrix);
          setError(false);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(true);
      });
    return () => controller.abort();
  }, [open, revision]);

  const rows =
    data?.rows.filter((source) => {
      const cat = deriveCoverageCategory(source);
      if (categoryFilter !== "all" && cat !== categoryFilter) return false;
      if (filter === "attention") {
        return attention.has(source.classification) || Boolean(source.last_error);
      }
      if (filter === "eligible") return source.can_resume;
      return filter === "all" || source.classification === filter;
    }) ?? [];

  const categoryCounts = (Object.keys(COVERAGE_CATEGORIES) as CoverageCategoryKey[]).reduce(
    (acc, key) => {
      acc[key] = data?.rows.filter((row) => deriveCoverageCategory(row) === key).length ?? 0;
      return acc;
    },
    {} as Record<CoverageCategoryKey, number>,
  );

  return (
    <Panel title="Required procurement sources">
      <div className="coverage-category-legend" aria-label="Source access categories">
        {(Object.entries(COVERAGE_CATEGORIES) as [CoverageCategoryKey, { label: string; pillClass: string }][]).map(
          ([key, meta]) => (
            <span key={key} className={`coverage-cat-pill ${meta.pillClass}`}>
              {meta.label}
              {data ? ` (${categoryCounts[key]})` : ""}
            </span>
          ),
        )}
      </div>

      <details className="panel-disclosure" onToggle={(event) => setOpen(event.currentTarget.open)}>
        <summary>View source-completeness matrix</summary>
        <div className="panel-disclosure-body">
          {error ? (
            <InlineBanner
              tone="warn"
              title="Required source coverage could not be loaded"
              detail="Retry to fetch the source-completeness matrix from the local backend."
              onRetry={() => setRevision((v) => v + 1)}
            />
          ) : null}
          {!data && !error ? <TableSkeleton rows={5} columns={5} /> : null}
          {data ? (
            <>
              <div className="coverage-sources-toolbar">
                <p className="panel-note">{data.basis}</p>
                <div className="scan-actions">
                  <label className="panel-filter-row">
                    Access category{" "}
                    <select
                      aria-label="Filter by access category"
                      value={categoryFilter}
                      onChange={(event) =>
                        setCategoryFilter(event.target.value as "all" | CoverageCategoryKey)
                      }
                    >
                      <option value="all">All categories</option>
                      {(Object.entries(COVERAGE_CATEGORIES) as [CoverageCategoryKey, { label: string }][]).map(
                        ([key, meta]) => (
                          <option key={key} value={key}>
                            {meta.label}
                          </option>
                        ),
                      )}
                    </select>
                  </label>
                  <label className="panel-filter-row">
                    Filter procurement sources{" "}
                    <select value={filter} onChange={(event) => setFilter(event.target.value)}>
                      <option value="all">All sources</option>
                      <option value="attention">Requiring attention</option>
                      <option value="eligible">Eligible remaining work</option>
                      {Object.entries(automationLabels).map(([key, label]) => (
                        <option key={key} value={key}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
              </div>
              <dl className="coverage-totals-strip">
                <div>
                  <dd>{typeof data.totals.registered === "number" ? data.totals.registered : 0}</dd>
                  <dt>registered</dt>
                </div>
                {Object.entries(automationLabels).map(([key, label]) => {
                  const totalValue = data.totals[key];
                  return (
                    <div key={key}>
                      <dd>{typeof totalValue === "number" ? totalValue : 0}</dd>
                      <dt>{label.toLowerCase()}</dt>
                    </div>
                  );
                })}
              </dl>
              {rows.length === 0 ? (
                <p className="panel-note">No sources match this filter.</p>
              ) : null}
              <div
                className="table-scroll panel-table-wrap"
                tabIndex={0}
                role="region"
                aria-label="Source-completeness matrix"
              >
                <table aria-label="Required procurement sources">
                  <thead>
                    <tr>
                      <th scope="col">Source</th>
                      <th scope="col">Registry and automation</th>
                      <th scope="col">Discovery scope</th>
                      <th scope="col">Saved tenders</th>
                      <th scope="col">Evidence routes</th>
                      <th scope="col">Last successful listing check</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((source) => {
                      const url = safeSource(source.url);
                      const coverageMode = deriveCoverageMode(source);
                      const indirectKeys = getIndirectSourceKeys(source);
                      const evidenceRoute = describeEvidenceRoute(source, coverageMode);
                      const manual = [
                        "manual_only",
                        "shared_publication",
                        "permission_required",
                        "temporarily_unavailable",
                      ].includes(source.classification);
                      const category = COVERAGE_CATEGORIES[deriveCoverageCategory(source)];
                      return (
                        <tr key={source.key}>
                          <th scope="row">
                            {url ? (
                              <a href={url} target="_blank" rel="noreferrer">
                                {source.name}
                              </a>
                            ) : (
                              source.name
                            )}
                            <div>{source.group}</div>
                          </th>
                          <td>
                            <div
                              style={{
                                display: "flex",
                                flexWrap: "wrap",
                                gap: "5px",
                                alignItems: "center",
                                marginBlockStart: 0,
                                marginBlockEnd: "5px",
                              }}
                            >
                              <span className={`coverage-cat-pill ${category.pillClass}`}>
                                {category.label}
                              </span>
                              {source.upstream_status ? (
                                <Badge tone="warn">{source.upstream_status.label}</Badge>
                              ) : null}
                            </div>
                            {source.registered ? "Registered" : "Unregistered"} ·{" "}
                            {automationLabels[source.classification]}
                            {source.upstream_status ? (
                              <div className="panel-note" style={{ marginBlockStart: "4px" }}>
                                {source.upstream_status.detail}
                              </div>
                            ) : null}
                            {source.shared_with ? (
                              <div>
                                Published through{" "}
                                {data.rows.find((row) => row.key === source.shared_with)?.name ||
                                  parentConnectorLabel(source.shared_with)}
                              </div>
                            ) : null}
                            {indirectKeys.length > 0 ? (
                              <div className="connector-pill-row" style={{ marginBlockStart: "5px" }}>
                                {indirectKeys.map((key) => (
                                  <span key={key} className="connector-pill connector-pill-static">
                                    {parentConnectorLabel(key)}
                                  </span>
                                ))}
                              </div>
                            ) : null}
                            {source.captcha_observed ? (
                              <div>CAPTCHA observed on a checked route</div>
                            ) : null}
                          </td>
                          <td>
                            {source.discovery_methods.join(" · ") ||
                              "No dedicated automated listing"}
                            {source.scan_scope && source.scan_started_at ? (
                              <div>
                                {source.scan_scope.replaceAll("_", " ")} scan ·{" "}
                                {formatScanTimestamp(source.scan_started_at)} ·{" "}
                                {source.completed_pages} of {source.expected_pages} pages checked ·{" "}
                                {source.remaining_pages} remaining
                              </div>
                            ) : null}
                            <div>
                              {source.pagination_observed
                                ? "Pagination validated"
                                : "No saved pagination check"}
                            </div>
                            {source.method_checks.length ? (
                              <details>
                                <summary>Checks by listing method</summary>
                                <ul>
                                  {source.method_checks.map((check) => (
                                    <li key={check.method}>
                                      {check.method} · {check.pages_in_last_successful_scan} pages ·{" "}
                                      {formatScanTimestamp(check.last_successful_validation)}
                                    </li>
                                  ))}
                                </ul>
                              </details>
                            ) : null}
                            {source.limits.length ? (
                              <details>
                                <summary>Scope and limits</summary>
                                <ul>
                                  {source.limits.map((limit) => (
                                    <li key={limit}>{limit}</li>
                                  ))}
                                </ul>
                              </details>
                            ) : null}
                            {manual ? (
                              <details>
                                <summary>Open portal and import tender</summary>
                                <p>
                                  Use the official tender or procurement section. Search by issuing
                                  authority, tender reference or equipment name where the portal
                                  provides those filters. Check the original and any corrigenda.
                                </p>
                                <p>
                                  {source.manual_check_date
                                    ? `${coverageMode === "manual_only" ? "Manual source review" : "Latest source audit"} ${source.manual_check_date} IST.`
                                    : "No dated source audit is recorded."}{" "}
                                  {source.unresolved_tasks} outstanding assistance tasks.
                                </p>
                                <div className="scan-actions">
                                  {url ? (
                                    <a
                                      className="text-link"
                                      href={url}
                                      target="_blank"
                                      rel="noreferrer"
                                    >
                                      Open official portal
                                    </a>
                                  ) : null}
                                  <TextLink to="review-queue">Import downloaded tender</TextLink>
                                </div>
                              </details>
                            ) : null}
                          </td>
                          <td className="cell-tabular">
                            {source.candidates} candidates · {source.confirmed_equipment} confirmed
                            equipment · {source.verified_active} verified active
                          </td>
                          <td>
                            <Badge tone={evidenceRoute.tone}>{evidenceRoute.label}</Badge>
                            {evidenceRoute.detail ? (
                              <div style={{ marginBlockStart: "4px" }}>{evidenceRoute.detail}</div>
                            ) : null}
                            {coverageMode === "covered_via_shared_portal" && indirectKeys.length > 0 ? (
                              <div className="connector-pill-row" style={{ marginBlockStart: "5px" }}>
                                {indirectKeys.map((key) => (
                                  <span key={key} className="connector-pill connector-pill-static">
                                    {parentConnectorLabel(key)}
                                  </span>
                                ))}
                              </div>
                            ) : null}
                            {source.primary_source_originals_saved ? (
                              <div>Official original saved on a tender attributed to this source</div>
                            ) : null}
                            {source.corrigendum_route ? (
                              <div>Supported corrigendum checks</div>
                            ) : null}
                          </td>
                          <td className="cell-tabular">
                            {source.last_successful_validation
                              ? formatScanTimestamp(source.last_successful_validation)
                              : "No completed listing checkpoint"}
                            {source.last_error ? <div>{source.last_error}</div> : null}
                            {source.next_action ? <div>{source.next_action}</div> : null}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          ) : null}
        </div>
      </details>
    </Panel>
  );
}
