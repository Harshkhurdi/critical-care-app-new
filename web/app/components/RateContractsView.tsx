"use client";

import {
  ArrowUpRight,
  BadgeIndianRupee,
  Building2,
  CalendarClock,
  CheckCircle2,
  RefreshCw,
  Search,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import {
  Badge,
  Empty,
  InlineBanner,
  Panel,
  TableSkeleton,
  count,
  labelOf,
  numberFormat,
  safeSource,
  type Tone,
} from "../dashboard-ui";
import { useDebouncedValue } from "../hooks/useDebouncedValue";
import {
  ApiError,
  fetchRateContracts,
  isAbortError,
  refreshRateContracts,
} from "../lib/api";
import { formatInrPrice, formattedDate, submissionTime } from "../lib/format";
import type { RateContractItem, RateContractsResponse } from "../lib/types";

type ValidityFilter = "all" | "active" | "expired";

const validityTone: Record<string, Tone> = {
  active: "ok",
  expired: "neutral",
  unknown: "warn",
};

function resolveItemName(item: RateContractItem): string {
  return item.item_name || item.catalogue_item || "Unnamed item";
}

function resolveVendor(item: RateContractItem): string {
  return item.vendor || item.supplier || item.manufacturer || "Vendor unlisted";
}

function resolvePrice(item: RateContractItem): number | string | null {
  return item.approved_price ?? item.rate ?? item.price ?? item.approved_price_text ?? null;
}

function resolveValidity(item: RateContractItem): string {
  return (item.validity_status || "unknown").toLowerCase();
}

export function RateContractsView() {
  const [query, setQuery] = useState("");
  const [vendor, setVendor] = useState("");
  const [validity, setValidity] = useState<ValidityFilter>("all");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);

  const [data, setData] = useState<RateContractsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ title: string; detail: string; notWired?: boolean } | null>(
    null,
  );
  const [refreshing, setRefreshing] = useState(false);
  const [refreshStatus, setRefreshStatus] = useState<{
    tone: "ok" | "bad" | "info";
    text: string;
  } | null>(null);
  const [revision, setRevision] = useState(0);

  const debouncedQuery = useDebouncedValue(query.trim(), 300);
  const debouncedVendor = useDebouncedValue(vendor.trim(), 300);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);

    void fetchRateContracts(
      {
        q: debouncedQuery || undefined,
        vendor: debouncedVendor || undefined,
        validity,
        page,
        page_size: pageSize,
      },
      controller.signal,
    )
      .then((result) => {
        if (controller.signal.aborted) return;
        setData(result);
        setError(null);
      })
      .catch((err) => {
        if (controller.signal.aborted || isAbortError(err)) return;
        if (err instanceof ApiError && [404, 405, 501].includes(err.status)) {
          setError({
            title: "HMSCL rate contracts endpoint is not yet connected",
            detail:
              "Waiting for /backend/rate-contracts rewrite and backend API wiring. Click Retry once the backend route is active.",
            notWired: true,
          });
        } else {
          setError({
            title: "Rate contracts could not be loaded",
            detail:
              err instanceof Error
                ? err.message
                : "The local backend did not return HMSCL rate contract records.",
          });
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [debouncedQuery, debouncedVendor, validity, page, pageSize, revision]);

  async function handleRefreshCatalogue() {
    if (refreshing) return;
    setRefreshing(true);
    setRefreshStatus(null);
    try {
      const result = await refreshRateContracts();
      if (result.status === "failed") {
        setRefreshStatus({
          tone: "bad",
          text: result.message || "HMSCL rate contract refresh reported a failure.",
        });
      } else {
        setRefreshStatus({
          tone: "ok",
          text:
            result.message ||
            `HMSCL rate contracts refreshed (${count(result.fetched ?? 0)} records synced).`,
        });
        setPage(1);
        setRevision((value) => value + 1);
      }
    } catch (err) {
      setRefreshStatus({
        tone: "bad",
        text:
          err instanceof Error
            ? err.message
            : "Could not trigger HMSCL rate contract refresh.",
      });
    } finally {
      setRefreshing(false);
    }
  }

  const items = data?.items ?? [];
  const total = data?.total ?? 0;
  const totalPages = Math.max(1, data?.pages ?? Math.ceil(total / pageSize));

  const vendorSuggestions = useMemo(() => {
    const names = new Set<string>();
    for (const item of items) {
      const name = resolveVendor(item);
      if (name && name !== "Vendor unlisted") names.add(name);
    }
    return [...names].sort((a, b) => a.localeCompare(b, "en-IN"));
  }, [items]);

  const activeOnPage = useMemo(
    () => items.filter((item) => resolveValidity(item) === "active").length,
    [items],
  );

  return (
    <>
      <section className="rate-contracts-kpis" aria-label="Rate contract summary metrics">
        <article className="metric metric-compact metric-primary">
          <div className="metric-top">
            <h2>Total rate contracts</h2>
            <span className="metric-icon">
              <BadgeIndianRupee size={15} aria-hidden />
            </span>
          </div>
          <div className="metric-value">{data ? count(data.total) : "—"}</div>
          <p>HMSCL catalogue records matching current filter</p>
        </article>
        <article className="metric metric-compact">
          <div className="metric-top">
            <h2>Active on page</h2>
            <span className="metric-icon">
              <CheckCircle2 size={15} aria-hidden />
            </span>
          </div>
          <div className="metric-value">{data ? count(activeOnPage) : "—"}</div>
          <p>Currently valid rate contracts visible</p>
        </article>
        <article className="metric metric-compact">
          <div className="metric-top">
            <h2>Vendors on page</h2>
            <span className="metric-icon">
              <Building2 size={15} aria-hidden />
            </span>
          </div>
          <div className="metric-value">{data ? count(vendorSuggestions.length) : "—"}</div>
          <p>Distinct approved suppliers in current view</p>
        </article>
        <article className="metric metric-compact">
          <div className="metric-top">
            <h2>Last refreshed</h2>
            <span className="metric-icon">
              <CalendarClock size={15} aria-hidden />
            </span>
          </div>
          <div className="metric-value" style={{ fontSize: "15px", marginBlockStart: "10px" }}>
            {data?.last_refreshed_at ? submissionTime(data.last_refreshed_at) : "Not yet synced"}
          </div>
          <p>Official HMSCL catalogue sync timestamp</p>
        </article>
      </section>

      <Panel
        title="Rate Contracts (HMSCL)"
        subtitle="Haryana Medical Services Corporation Ltd. approved equipment pricing and validity schedule."
        action={
          <button
            type="button"
            className="button scan-primary"
            disabled={refreshing}
            onClick={() => void handleRefreshCatalogue()}
          >
            <RefreshCw size={15} className={refreshing ? "spinning" : ""} aria-hidden />
            {refreshing ? "Refreshing HMSCL…" : "Refresh Catalogue"}
          </button>
        }
      >
        <div className="table-tools">
          <label className="search-field">
            <Search size={17} aria-hidden />
            <input
              value={query}
              maxLength={200}
              placeholder="Search item name, reference, or vendor"
              aria-label="Search rate contracts"
              onChange={(event) => {
                setQuery(event.target.value);
                setPage(1);
              }}
            />
          </label>

          <label className="search-field" style={{ maxInlineSize: "240px" }}>
            <Building2 size={16} aria-hidden />
            <input
              list="hmscl-vendor-options"
              value={vendor}
              maxLength={140}
              placeholder="Filter by vendor"
              aria-label="Filter by vendor"
              onChange={(event) => {
                setVendor(event.target.value);
                setPage(1);
              }}
            />
            <datalist id="hmscl-vendor-options">
              {vendorSuggestions.map((entry) => (
                <option key={entry} value={entry} />
              ))}
            </datalist>
          </label>

          <div className="segmented-control" role="group" aria-label="Contract validity filter">
            {(
              [
                ["all", "All"],
                ["active", "Active"],
                ["expired", "Expired"],
              ] as const
            ).map(([value, label]) => (
              <button
                key={value}
                type="button"
                aria-pressed={validity === value}
                onClick={() => {
                  setValidity(value);
                  setPage(1);
                }}
              >
                {label}
              </button>
            ))}
          </div>

          {(query || vendor || validity !== "all") ? (
            <button
              type="button"
              className="button"
              onClick={() => {
                setQuery("");
                setVendor("");
                setValidity("all");
                setPage(1);
              }}
            >
              Clear filters
            </button>
          ) : null}

          <div className="table-tools-group">
            <label className="table-inline-select">
              <span>Per page</span>
              <select
                aria-label="Rate contracts per page"
                value={pageSize}
                onChange={(event) => {
                  setPageSize(Number(event.target.value));
                  setPage(1);
                }}
              >
                <option value={25}>25</option>
                <option value={50}>50</option>
                <option value={100}>100</option>
              </select>
            </label>
          </div>
        </div>

        {refreshStatus ? (
          <div className="panel-section-pad">
            <InlineBanner
              tone={refreshStatus.tone}
              title={refreshStatus.tone === "bad" ? "Refresh unsuccessful" : "Catalogue updated"}
              detail={refreshStatus.text}
            />
          </div>
        ) : null}

        {error ? (
          <div className="panel-body">
            <InlineBanner
              tone={error.notWired ? "info" : "warn"}
              title={error.title}
              detail={error.detail}
              onRetry={() => setRevision((v) => v + 1)}
            />
          </div>
        ) : null}

        {loading && !data ? (
          <TableSkeleton rows={6} columns={6} />
        ) : items.length === 0 && !error ? (
          <Empty
            icon={BadgeIndianRupee}
            title={
              query || vendor || validity !== "all"
                ? "No matching rate contracts"
                : "No HMSCL rate contracts stored yet"
            }
          >
            {query || vendor || validity !== "all"
              ? "Adjust your search, vendor, or validity filter to view more contracts."
              : "Click Refresh Catalogue to fetch the latest approved rate contracts from the official HMSCL portal."}
          </Empty>
        ) : items.length > 0 ? (
          <>
            <div
              className="table-scroll"
              tabIndex={0}
              role="region"
              aria-label="HMSCL Rate Contracts table"
            >
              <table>
                <thead>
                  <tr>
                    <th scope="col">Equipment / Item</th>
                    <th scope="col">Vendor</th>
                    <th scope="col" className="cell-numeric">
                      Approved Price (INR)
                    </th>
                    <th scope="col">Unit</th>
                    <th scope="col">Validity Window</th>
                    <th scope="col">Status</th>
                    <th scope="col">Tender Reference</th>
                    <th scope="col">Official Source</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((item) => {
                    const statusKey = resolveValidity(item);
                    const href = safeSource(item.source_url);
                    return (
                      <tr key={item.id}>
                        <td className="rate-item-title">
                          {resolveItemName(item)}
                          {item.tracked_categories?.length ? (
                            <small className="tender-context">
                              {item.tracked_categories.map(labelOf).join(" · ")}
                            </small>
                          ) : null}
                        </td>
                        <td>{resolveVendor(item)}</td>
                        <td className="cell-numeric rate-price">
                          {formatInrPrice(resolvePrice(item), item.currency)}
                        </td>
                        <td>{item.unit || "—"}</td>
                        <td className="rate-validity-window">
                          {item.valid_from || item.valid_to
                            ? `${formattedDate(item.valid_from)} – ${formattedDate(item.valid_to)}`
                            : "Dates unlisted"}
                        </td>
                        <td>
                          <Badge tone={validityTone[statusKey] ?? "neutral"}>
                            {labelOf(statusKey)}
                          </Badge>
                        </td>
                        <td className="cell-mono">
                          {item.tender_reference || item.rc_number || "—"}
                          {item.rc_number && item.tender_reference && item.rc_number !== item.tender_reference ? (
                            <small className="tender-context">RC {item.rc_number}</small>
                          ) : null}
                        </td>
                        <td>
                          {href ? (
                            <a
                              className="text-link"
                              href={href}
                              target="_blank"
                              rel="noreferrer"
                            >
                              HMSCL notice
                              <ArrowUpRight size={13} aria-hidden />
                            </a>
                          ) : (
                            <span className="num-muted">Unavailable</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <footer className="table-pagination">
              <span>
                {numberFormat.format(total)} rate contract{total === 1 ? "" : "s"} · Page {page} of{" "}
                {totalPages}
                {loading ? " · Updating…" : ""}
              </span>
              <div>
                <button
                  type="button"
                  className="button"
                  disabled={page <= 1 || loading}
                  onClick={() => setPage((value) => Math.max(1, value - 1))}
                >
                  Previous
                </button>
                <button
                  type="button"
                  className="button"
                  disabled={page >= totalPages || loading}
                  onClick={() => setPage((value) => value + 1)}
                >
                  Next
                </button>
              </div>
            </footer>
          </>
        ) : null}
      </Panel>
    </>
  );
}
