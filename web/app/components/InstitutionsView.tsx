"use client";

import { ArrowUpRight, Building2, ChevronDown, ExternalLink, Loader2, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import {
  Badge,
  Empty,
  InlineBanner,
  Panel,
  TableSkeleton,
  TextLink,
  count,
  labelOf,
  safeSource,
  type Tone,
} from "../dashboard-ui";
import { useDebouncedValue } from "../hooks/useDebouncedValue";
import {
  ASSISTED_PORTAL_KEYS,
  FALLBACK_ASSISTED_PORTALS,
  deriveCoverageMode,
  fetchCoverageSources,
  fetchPaginatedTenders,
  getIndirectSourceKeys,
  isAbortError,
  launchInteractiveSourceCheck,
  parentConnectorLabel,
} from "../lib/api";
import { displayedDeadline } from "../lib/format";
import type {
  AssistanceTask,
  CoverageMode,
  CoverageSourceRow,
  Dimension,
  Tender,
  UpstreamStatus,
} from "../lib/types";
import { TenderDetailDrawer } from "./TenderDetailDrawer";

type ModeFilter = "all" | CoverageMode;

const FILTER_CHIPS: { key: ModeFilter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "direct_automated", label: "Direct Automated" },
  { key: "covered_via_shared_portal", label: "Covered via GeM/NIC" },
  { key: "interactive_handoff", label: "Interactive Handoff" },
  { key: "manual_only", label: "Manual Only" },
];

const MODE_BADGE: Record<CoverageMode, { label: string; tone: Tone }> = {
  direct_automated: { label: "Auto listings + Auto PDFs", tone: "ok" },
  covered_via_shared_portal: { label: "Covered via Shared Portal", tone: "info" },
  interactive_handoff: { label: "Interactive Handoff", tone: "accent" },
  manual_only: { label: "Manual Only", tone: "warn" },
};

type InstitutionCard = {
  id: string;
  sourceKey: string | null;
  name: string;
  regionOrGroup: string | null;
  url: string | null;
  coverageMode: CoverageMode;
  documentRoute?: boolean;
  upstreamStatus?: UpstreamStatus | null;
  parentKeys: string[];
  note: string | null;
  activeCount: number;
  totalCount: number;
  matchingTenders: Tender[];
  isAssistedPortal: boolean;
};

type LaunchFeedback = {
  loading?: boolean;
  task?: AssistanceTask;
  message?: string;
  error?: string;
};

function normalizeMatchText(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
}

export function InstitutionsView({
  overviewTenders,
  regions = [],
  onChanged,
}: {
  overviewTenders: Tender[];
  regions?: Dimension[];
  onChanged?: () => void;
}) {
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search, 250);
  const [modeFilter, setModeFilter] = useState<ModeFilter>("all");
  const [remoteTenders, setRemoteTenders] = useState<Tender[] | null>(null);
  const [coverageRows, setCoverageRows] = useState<CoverageSourceRow[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [selectedTender, setSelectedTender] = useState<Tender | null>(null);
  const [launchFeedback, setLaunchFeedback] = useState<Record<string, LaunchFeedback>>({});
  const [focusedConnector, setFocusedConnector] = useState<string | null>(null);

  // Load lightweight /backend/coverage/sources with clean fallback
  useEffect(() => {
    const controller = new AbortController();
    void fetchCoverageSources(controller.signal)
      .then((res) => {
        if (!controller.signal.aborted && Array.isArray(res?.rows)) {
          setCoverageRows(res.rows);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setCoverageRows((prev) => prev ?? []);
        }
      });
    return () => controller.abort();
  }, [revision]);

  // If overview came from lightweight /overview/summary without tenders, fetch from /backend/tenders
  useEffect(() => {
    if (overviewTenders.length > 0) {
      setRemoteTenders(null);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError("");
    void fetchPaginatedTenders(
      { page: 1, page_size: 200, q: debouncedSearch || undefined },
      controller.signal,
    )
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

  const coverageNames = useMemo(
    () => new Map((coverageRows ?? []).map((row) => [row.key, row.name])),
    [coverageRows],
  );

  // Build unified directory combining cataloged procurement authorities + discovered institutions
  const institutions = useMemo<InstitutionCard[]>(() => {
    const discoveredTenders = tenders.filter((tender) => tender.buckets.includes("discovered"));

    // Index tenders by normalized institution name and by normalized source name
    const tendersByInstitution = new Map<
      string,
      { name: string; region: string | null; items: Tender[]; active: number }
    >();
    const tendersBySource = new Map<string, Tender[]>();

    for (const tender of discoveredTenders) {
      if (tender.source) {
        const srcKey = normalizeMatchText(tender.source);
        const list = tendersBySource.get(srcKey) ?? [];
        list.push(tender);
        tendersBySource.set(srcKey, list);
      }
      if (tender.institution) {
        const instKey = normalizeMatchText(tender.institution);
        const existing = tendersByInstitution.get(instKey);
        const isActive = tender.buckets.includes("verified_active");
        if (existing) {
          existing.items.push(tender);
          existing.active += Number(isActive);
        } else {
          tendersByInstitution.set(instKey, {
            name: tender.institution,
            region: tender.region,
            items: [tender],
            active: Number(isActive),
          });
        }
      }
    }

    const cards: InstitutionCard[] = [];
    const representedNames = new Set<string>();
    const representedKeys = new Set<string>();

    if (coverageRows && coverageRows.length > 0) {
      for (const row of coverageRows) {
        const normName = normalizeMatchText(row.name);
        representedNames.add(normName);
        representedKeys.add(row.key);

        const instMatches = tendersByInstitution.get(normName)?.items ?? [];
        const srcMatches = tendersBySource.get(normName) ?? [];
        const mergedMap = new Map<string, Tender>();
        for (const t of [...instMatches, ...srcMatches]) {
          mergedMap.set(t.key ?? `${t.source}:${t.id}`, t);
        }
        const matchingTenders = [...mergedMap.values()];
        const coverageMode = deriveCoverageMode(row);
        const parentKeys = getIndirectSourceKeys(row);
        const isAssistedPortal =
          ASSISTED_PORTAL_KEYS.has(row.key) || coverageMode === "interactive_handoff";

        const activeCount = Math.max(
          row.verified_active,
          matchingTenders.filter((t) => t.buckets.includes("verified_active")).length,
        );
        const totalCount = Math.max(row.candidates, matchingTenders.length);

        const upstreamStatus = row.upstream_status ?? null;

        let note: string | null = null;
        if (upstreamStatus?.detail) {
          note = upstreamStatus.detail;
        } else if (coverageMode === "covered_via_shared_portal") {
          note =
            row.next_action ||
            "Actively monitored through shared official procurement feeds (GeM and NIC state eTenders).";
        } else if (isAssistedPortal) {
          const fallbackPortal = FALLBACK_ASSISTED_PORTALS.find((p) => p.source_key === row.key);
          note =
            fallbackPortal?.reason ??
            row.next_action ??
            "Protected institutional portal. Launch a headed browser session on demand or track via GeM / NIC feeds.";
        } else if (coverageMode === "manual_only") {
          note = row.next_action || row.last_error || "Manual checking only.";
        } else if (row.last_error) {
          note = row.last_error;
        }

        cards.push({
          id: `source:${row.key}`,
          sourceKey: row.key,
          name: row.name,
          regionOrGroup: row.group || null,
          url: safeSource(row.url),
          coverageMode,
          documentRoute: Boolean(row.document_route),
          upstreamStatus,
          parentKeys,
          note,
          activeCount,
          totalCount,
          matchingTenders,
          isAssistedPortal,
        });
      }
    }

    // Ensure all 6 interactive-handoff portals are represented even if coverage endpoint hasn't loaded
    if (coverageRows !== null) {
      for (const portal of FALLBACK_ASSISTED_PORTALS) {
        if (representedKeys.has(portal.source_key)) continue;
        const normName = normalizeMatchText(portal.name);
        representedKeys.add(portal.source_key);
        representedNames.add(normName);
        cards.push({
          id: `source:${portal.source_key}`,
          sourceKey: portal.source_key,
          name: portal.name,
          regionOrGroup: "Assisted institutional portal",
          url: safeSource(portal.entry_url),
          coverageMode: "interactive_handoff",
          parentKeys: portal.indirect_sources,
          note: portal.reason,
          activeCount: 0,
          totalCount: 0,
          matchingTenders: [],
          isAssistedPortal: true,
        });
      }
    }

    // Add discovered institutions from tenders that aren't already in coverageRows
    for (const [normKey, entry] of tendersByInstitution.entries()) {
      if (representedNames.has(normKey)) continue;
      const sourceNames = [...new Set(entry.items.map((t) => t.source).filter(Boolean))];
      cards.push({
        id: `inst:${normKey}`,
        sourceKey: null,
        name: entry.name,
        regionOrGroup: entry.region ? labelOf(entry.region) : null,
        url: null,
        coverageMode: "covered_via_shared_portal",
        parentKeys: [],
        note: sourceNames.length ? `Observed in ${sourceNames.join(", ")}` : null,
        activeCount: entry.active,
        totalCount: entry.items.length,
        matchingTenders: entry.items,
        isAssistedPortal: false,
      });
    }

    const modeRank: Record<CoverageMode, number> = {
      direct_automated: 0,
      covered_via_shared_portal: 1,
      interactive_handoff: 2,
      manual_only: 3,
    };

    return cards.sort(
      (a, b) =>
        b.activeCount - a.activeCount ||
        b.totalCount - a.totalCount ||
        modeRank[a.coverageMode] - modeRank[b.coverageMode] ||
        a.name.localeCompare(b.name, "en-IN"),
    );
  }, [coverageRows, tenders]);

  const modeCounts = useMemo(() => {
    const counts: Record<ModeFilter, number> = {
      all: institutions.length,
      direct_automated: 0,
      covered_via_shared_portal: 0,
      interactive_handoff: 0,
      manual_only: 0,
    };
    for (const entry of institutions) {
      counts[entry.coverageMode] += 1;
    }
    return counts;
  }, [institutions]);

  const shortlist = useMemo(() => {
    const needle = debouncedSearch.toLowerCase().trim();
    return institutions.filter((entry) => {
      if (modeFilter !== "all" && entry.coverageMode !== modeFilter) return false;
      if (focusedConnector) {
        const matchesConnector =
          entry.sourceKey === focusedConnector || entry.parentKeys.includes(focusedConnector);
        if (!matchesConnector) return false;
      }
      if (!needle) return true;
      const parentLabels = entry.parentKeys.map((k) => parentConnectorLabel(k, coverageNames)).join(" ");
      return `${entry.name} ${entry.regionOrGroup ?? ""} ${entry.sourceKey ?? ""} ${parentLabels} ${entry.upstreamStatus?.label ?? ""}`
        .toLowerCase()
        .includes(needle);
    });
  }, [institutions, modeFilter, focusedConnector, debouncedSearch, coverageNames]);

  async function handleLaunchInteractiveCheck(sourceKey: string) {
    if (launchFeedback[sourceKey]?.loading) return;
    setLaunchFeedback((prev) => ({
      ...prev,
      [sourceKey]: { loading: true },
    }));
    try {
      const task = await launchInteractiveSourceCheck(sourceKey);
      setLaunchFeedback((prev) => ({
        ...prev,
        [sourceKey]: {
          loading: false,
          task,
          message:
            task.session_message ||
            "Headed browser window launched. Complete any verification directly in the official portal window.",
        },
      }));
    } catch (err) {
      setLaunchFeedback((prev) => ({
        ...prev,
        [sourceKey]: {
          loading: false,
          error:
            err instanceof Error
              ? err.message
              : "Could not launch the interactive browser check.",
        },
      }));
    }
  }

  function handleSelectParentConnector(parentKey: string) {
    setModeFilter("all");
    setSearch("");
    setFocusedConnector((prev) => (prev === parentKey ? null : parentKey));
  }

  return (
    <Panel
      title="Institution directory"
      subtitle="Procurement authorities, automated feed coverage, indirect GeM/NIC monitoring, and on-demand interactive checks."
    >
      <div className="inst-toolbar">
        <div className="inst-filter-chips" role="group" aria-label="Filter institutions by coverage mode">
          {FILTER_CHIPS.map((chip) => (
            <button
              key={chip.key}
              type="button"
              className="inst-filter-chip"
              aria-pressed={modeFilter === chip.key}
              onClick={() => {
                setModeFilter(chip.key);
                setFocusedConnector(null);
              }}
            >
              <span>{chip.label}</span>
              <strong>{count(modeCounts[chip.key])}</strong>
            </button>
          ))}
        </div>

        <div className="inst-search-row">
          <label className="search-field">
            <Search size={17} aria-hidden />
            <input
              aria-label="Search institutions"
              placeholder="Search institutions, regions, or parent portals"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </label>
          {focusedConnector ? (
            <div className="inst-connector-filter-banner" role="status">
              <span>
                Showing connector &amp; covered authorities:{" "}
                <strong>{parentConnectorLabel(focusedConnector, coverageNames)}</strong>
              </span>
              <button
                type="button"
                className="button button-sm"
                onClick={() => setFocusedConnector(null)}
              >
                Clear connector filter
              </button>
            </div>
          ) : null}
        </div>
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
        <ul className="inst-list">
          {shortlist.map((entry) => {
            const badge =
              entry.coverageMode === "direct_automated"
                ? entry.documentRoute === false
                  ? { label: "Auto listings + Manual PDF", tone: "info" as Tone }
                  : { label: "Auto listings + Auto PDFs", tone: "ok" as Tone }
                : MODE_BADGE[entry.coverageMode];
            const feedback = entry.sourceKey ? launchFeedback[entry.sourceKey] : undefined;
            const isExpanded = expandedId === entry.id;

            return (
              <li
                key={entry.id}
                className={`inst-card${
                  focusedConnector && entry.sourceKey === focusedConnector ? " inst-card-parent" : ""
                }`}
              >
                <div className="inst-card-main">
                  <div className="inst-card-header">
                    <div className="inst-card-title-group">
                      <strong>{entry.name}</strong>
                      <span className="inst-card-meta">
                        {entry.regionOrGroup ? entry.regionOrGroup : "Regional authority"} ·{" "}
                        {count(entry.totalCount)} tender{entry.totalCount === 1 ? "" : "s"} ·{" "}
                        <span className="inst-active-count">{count(entry.activeCount)} active</span>
                      </span>
                    </div>
                    <div
                      style={{
                        display: "flex",
                        flexWrap: "wrap",
                        gap: "6px",
                        alignItems: "center",
                        justifyContent: "flex-end",
                      }}
                    >
                      {entry.upstreamStatus ? (
                        <Badge tone="warn">{entry.upstreamStatus.label}</Badge>
                      ) : null}
                      <Badge tone={badge.tone}>{badge.label}</Badge>
                    </div>
                  </div>

                  {entry.note ? <p className="inst-card-note">{entry.note}</p> : null}

                  {entry.parentKeys.length > 0 ? (
                    <div className="connector-pill-row" aria-label="Parent procurement connectors">
                      <span className="connector-pill-label">
                        {entry.isAssistedPortal ? "Also covered via:" : "Covered via:"}
                      </span>
                      {entry.parentKeys.map((parentKey) => (
                        <button
                          key={parentKey}
                          type="button"
                          className={`connector-pill${
                            focusedConnector === parentKey ? " connector-pill-active" : ""
                          }`}
                          onClick={() => handleSelectParentConnector(parentKey)}
                        >
                          {parentConnectorLabel(parentKey, coverageNames)}
                        </button>
                      ))}
                    </div>
                  ) : null}

                  <div className="inst-card-actions">
                    {entry.isAssistedPortal && entry.sourceKey ? (
                      <button
                        type="button"
                        className="button button-sm scan-primary"
                        disabled={Boolean(feedback?.loading)}
                        onClick={() => void handleLaunchInteractiveCheck(entry.sourceKey!)}
                      >
                        {feedback?.loading ? (
                          <Loader2 size={14} className="spinning" aria-hidden />
                        ) : (
                          <ExternalLink size={14} aria-hidden />
                        )}
                        {feedback?.loading ? "Launching…" : "Launch Interactive Check"}
                      </button>
                    ) : null}

                    {entry.matchingTenders.length > 0 ? (
                      <button
                        type="button"
                        className="button button-sm"
                        aria-expanded={isExpanded}
                        onClick={() => setExpandedId(isExpanded ? null : entry.id)}
                      >
                        {isExpanded ? "Hide tenders" : `Inspect tenders (${entry.matchingTenders.length})`}
                        <ChevronDown
                          size={14}
                          className={isExpanded ? "chevron-rotated" : undefined}
                          aria-hidden
                        />
                      </button>
                    ) : null}

                    {entry.url ? (
                      <a
                        className="button button-sm"
                        href={entry.url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        Official Portal
                        <ArrowUpRight size={13} aria-hidden />
                      </a>
                    ) : null}
                  </div>

                  {feedback && !feedback.loading ? (
                    <div
                      className={`inst-launch-feedback${
                        feedback.error ? " inst-launch-feedback-error" : ""
                      }`}
                      role={feedback.error ? "alert" : "status"}
                    >
                      {feedback.error ? (
                        <span>{feedback.error}</span>
                      ) : (
                        <>
                          <span>
                            {feedback.task?.session_state ? (
                              <strong>{labelOf(feedback.task.session_state)}: </strong>
                            ) : null}
                            {feedback.message}
                          </span>
                          <TextLink to="assistance">Open Human Assistance</TextLink>
                        </>
                      )}
                    </div>
                  ) : null}

                  {isExpanded && entry.matchingTenders.length > 0 ? (
                    <ul className="inst-tender-drilldown" aria-label={`Tenders for ${entry.name}`}>
                      {entry.matchingTenders.slice(0, 12).map((tender) => (
                        <li key={tender.key ?? `${tender.source}:${tender.id}`}>
                          <button
                            type="button"
                            className="table-title"
                            onClick={() => setSelectedTender(tender)}
                          >
                            {tender.title}
                          </button>
                          <div className="inst-tender-meta">
                            <code className="cell-mono">{tender.id}</code>
                            <span>{tender.source}</span>
                            <span>{displayedDeadline(tender)}</span>
                          </div>
                        </li>
                      ))}
                      {entry.matchingTenders.length > 12 ? (
                        <li className="inst-tender-more">
                          <TextLink to="tenders">
                            View all {entry.matchingTenders.length} tenders in Tender Register
                          </TextLink>
                        </li>
                      ) : null}
                    </ul>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      ) : (
        <Empty
          icon={Building2}
          title={institutions.length ? "No matching institutions" : "No institution profiles available"}
        >
          {institutions.length
            ? "Try clearing the coverage filter or broadening your search."
            : "Institution coverage depends on the buyer and delivery records collected so far."}
        </Empty>
      )}

      {selectedTender ? (
        <TenderDetailDrawer
          tender={selectedTender}
          regions={regions}
          onClose={() => setSelectedTender(null)}
          onChanged={() => {
            setRevision((v) => v + 1);
            onChanged?.();
          }}
        />
      ) : null}
    </Panel>
  );
}
