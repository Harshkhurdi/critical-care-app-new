"use client";

import { Building2, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Empty, InlineBanner, Panel, TableSkeleton, labelOf } from "../dashboard-ui";
import { useDebouncedValue } from "../hooks/useDebouncedValue";
import { fetchPaginatedTenders, isAbortError } from "../lib/api";
import type { Tender } from "../lib/types";

export function InstitutionsView({ overviewTenders }: { overviewTenders: Tender[] }) {
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search, 250);
  const [remoteTenders, setRemoteTenders] = useState<Tender[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);

  // If overview came from lightweight /overview/summary without tenders, fetch from /backend/tenders
  useEffect(() => {
    if (overviewTenders.length > 0) {
      setRemoteTenders(null);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError("");
    void fetchPaginatedTenders({ page: 1, page_size: 200, q: debouncedSearch || undefined }, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setRemoteTenders(res.items);
          setError("");
        }
      })
      .catch((err) => {
        if (!controller.signal.aborted && !isAbortError(err)) {
          setError(err instanceof Error ? err.message : "Could not load institution records.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [overviewTenders.length, debouncedSearch, revision]);

  const tenders = overviewTenders.length > 0 ? overviewTenders : (remoteTenders ?? []);

  const institutions = useMemo(() => {
    const map = new Map<string, { name: string; region: string | null; active: number; total: number }>();
    for (const tender of tenders) {
      if (!tender.buckets.includes("discovered") || !tender.institution) continue;
      const key = tender.institution.toLowerCase();
      const existing = map.get(key);
      const isActive = tender.buckets.includes("verified_active");
      if (existing) {
        existing.active += Number(isActive);
        existing.total += 1;
      } else {
        map.set(key, {
          name: tender.institution,
          region: tender.region,
          active: Number(isActive),
          total: 1,
        });
      }
    }
    return [...map.values()].sort((a, b) => b.active - a.active || a.name.localeCompare(b.name, "en-IN"));
  }, [tenders]);

  const shortlist = useMemo(() => {
    const needle = debouncedSearch.toLowerCase().trim();
    if (!needle) return institutions;
    return institutions.filter((entry) =>
      `${entry.name} ${entry.region ?? ""}`.toLowerCase().includes(needle),
    );
  }, [institutions, debouncedSearch]);

  return (
    <Panel title="Institution directory" subtitle="Institutions identified in stored tender records.">
      <div className="table-tools">
        <label className="search-field">
          <Search size={17} aria-hidden />
          <input
            aria-label="Search institutions"
            placeholder="Search institutions or regions"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
      </div>
      {error ? (
        <div className="panel-body">
          <InlineBanner
            tone="warn"
            title="Institution records could not be refreshed"
            detail={error}
            onRetry={() => setRevision((v) => v + 1)}
          />
        </div>
      ) : null}
      {loading && !institutions.length ? (
        <TableSkeleton rows={5} columns={3} />
      ) : shortlist.length ? (
        <ul className="checks">
          {shortlist.map((entry) => (
            <li key={entry.name}>
              <div>
                <strong>{entry.name}</strong>
                <p>
                  {entry.region ? labelOf(entry.region) : "Region unavailable"} · {entry.total} tender
                  {entry.total === 1 ? "" : "s"}
                </p>
              </div>
              <span className="cell-tabular">{entry.active} active</span>
            </li>
          ))}
        </ul>
      ) : (
        <Empty
          icon={Building2}
          title={institutions.length ? "No matching institutions" : "No institution profiles available"}
        >
          Institution coverage depends on the buyer and delivery records collected so far.
        </Empty>
      )}
    </Panel>
  );
}
