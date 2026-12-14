"use client";

import {
  Briefcase,
  CalendarClock,
  CalendarPlus,
  Download,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Empty, InlineBanner, Panel, TableSkeleton, count } from "../dashboard-ui";
import {
  PIPELINE_STAGE_OPTIONS,
  PIPELINE_UPDATED_EVENT,
  fetchPaginatedTenders,
  fetchPipelineSummary,
  isAbortError,
  normalizeDisplayStage,
  notifyPipelineUpdated,
  pipelineCalendarUrl,
  pipelineCsvUrl,
  pipelineStageLabel,
  tenderCalendarUrl,
  updateTenderPipeline,
} from "../lib/api";
import { daysRemaining, displayedDeadline } from "../lib/format";
import type {
  Dimension,
  PipelineStage,
  PipelineSummary,
  Tender,
} from "../lib/types";
import { TenderDetailDrawer } from "./TenderDetailDrawer";

type SimpleStage = "shortlisted" | "submitted" | "won" | "lost";
type PipelineFilterTab = "all" | SimpleStage;

const DISPLAY_STAGES: ReadonlyArray<SimpleStage> = [
  "shortlisted",
  "submitted",
  "won",
  "lost",
];

function dedupeTenders(lists: Tender[][]): Tender[] {
  const map = new Map<string, Tender>();
  for (const list of lists) {
    for (const item of list) {
      const id = item.key ?? `${item.source}:${item.id}`;
      if (!map.has(id)) map.set(id, item);
    }
  }
  return Array.from(map.values());
}

export function PipelineView({
  regions,
  onChanged,
  onSelectTender,
}: {
  regions: Dimension[];
  onChanged: () => void;
  onSelectTender?: (tender: Tender) => void;
}) {
  const [selectedTab, setSelectedTab] = useState<PipelineFilterTab>("all");
  const [summary, setSummary] = useState<PipelineSummary | null>(null);
  const [items, setItems] = useState<Tender[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [stageUpdating, setStageUpdating] = useState<Record<string, boolean>>({});
  const [actionError, setActionError] = useState("");
  const [localDrawerTender, setLocalDrawerTender] = useState<Tender | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);

  const openTender = useCallback(
    (tender: Tender) => {
      if (onSelectTender) {
        onSelectTender(tender);
      } else {
        setLocalDrawerTender(tender);
      }
    },
    [onSelectTender],
  );

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    async function load() {
      setLoading(true);
      setLoadError("");
      try {
        const nextSummary = await fetchPipelineSummary(controller.signal);
        if (!active || controller.signal.aborted) return;
        setSummary(nextSummary);

        const counts = nextSummary.stage_counts;
        const queries: Promise<{ items: Tender[] }>[] = [];

        if (selectedTab === "all") {
          const hasActive =
            (counts.shortlisted ?? 0) +
              (counts.preparing_docs ?? 0) +
              (counts.submitted ?? 0) >
            0;
          if (hasActive) {
            queries.push(
              fetchPaginatedTenders(
                { page: 1, page_size: 200, status: "all", pipeline_stage: "active_pipeline" },
                controller.signal,
              ),
            );
          }
          for (const stage of ["won", "lost", "no_bid"] as const) {
            if ((counts[stage] ?? 0) > 0) {
              queries.push(
                fetchPaginatedTenders(
                  { page: 1, page_size: 200, status: "all", pipeline_stage: stage },
                  controller.signal,
                ),
              );
            }
          }
        } else if (selectedTab === "shortlisted") {
          queries.push(
            fetchPaginatedTenders(
              { page: 1, page_size: 200, status: "all", pipeline_stage: "shortlisted" },
              controller.signal,
            ),
          );
          if ((counts.preparing_docs ?? 0) > 0) {
            queries.push(
              fetchPaginatedTenders(
                { page: 1, page_size: 200, status: "all", pipeline_stage: "preparing_docs" },
                controller.signal,
              ),
            );
          }
        } else if (selectedTab === "lost") {
          queries.push(
            fetchPaginatedTenders(
              { page: 1, page_size: 200, status: "all", pipeline_stage: "lost" },
              controller.signal,
            ),
          );
          if ((counts.no_bid ?? 0) > 0) {
            queries.push(
              fetchPaginatedTenders(
                { page: 1, page_size: 200, status: "all", pipeline_stage: "no_bid" },
                controller.signal,
              ),
            );
          }
        } else {
          queries.push(
            fetchPaginatedTenders(
              { page: 1, page_size: 200, status: "all", pipeline_stage: selectedTab },
              controller.signal,
            ),
          );
        }

        const results = queries.length ? await Promise.all(queries) : [];
        if (!active || controller.signal.aborted) return;
        const merged = dedupeTenders(results.map((r) => r.items)).filter(
          (tender) => (tender.pipeline?.pipeline_stage ?? "none") !== "none",
        );
        setItems(merged);
      } catch (error) {
        if (!active || controller.signal.aborted || isAbortError(error)) return;
        setLoadError(
          error instanceof Error
            ? error.message
            : "Could not load tracked tenders from the local API.",
        );
      } finally {
        if (active && !controller.signal.aborted) setLoading(false);
      }
    }

    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [selectedTab, reloadNonce]);

  useEffect(() => {
    const onUpdated = () => setReloadNonce((n) => n + 1);
    window.addEventListener(PIPELINE_UPDATED_EVENT, onUpdated);
    return () => window.removeEventListener(PIPELINE_UPDATED_EVENT, onUpdated);
  }, []);

  async function handleStageChange(tender: Tender, nextStage: PipelineStage) {
    const tenderKey = tender.key;
    if (!tenderKey || stageUpdating[tenderKey]) return;

    setActionError("");
    setStageUpdating((prev) => ({ ...prev, [tenderKey]: true }));
    try {
      await updateTenderPipeline(tenderKey, { pipeline_stage: nextStage });
      notifyPipelineUpdated();
      setReloadNonce((n) => n + 1);
      onChanged();
    } catch (error) {
      setActionError(
        error instanceof Error ? error.message : "Could not update bid status.",
      );
    } finally {
      setStageUpdating((prev) => {
        const next = { ...prev };
        delete next[tenderKey];
        return next;
      });
    }
  }

  const stageCounts = summary?.stage_counts;
  const notedCount = (stageCounts?.shortlisted ?? 0) + (stageCounts?.preparing_docs ?? 0);
  const quotedCount = stageCounts?.submitted ?? 0;
  const wonCount = stageCounts?.won ?? 0;
  const lostCount = (stageCounts?.lost ?? 0) + (stageCounts?.no_bid ?? 0);
  const totalTrackedCount = notedCount + quotedCount + wonCount + lostCount;

  const groupedByStage = useMemo(() => {
    const visibleStages: SimpleStage[] =
      selectedTab === "all" ? [...DISPLAY_STAGES] : [selectedTab];

    return visibleStages
      .map((stage) => ({
        stage,
        tenders: items.filter(
          (tender) => normalizeDisplayStage(tender.pipeline?.pipeline_stage) === stage,
        ),
      }))
      .filter((group) => group.tenders.length > 0);
  }, [items, selectedTab]);

  const stageTabs: ReadonlyArray<{ key: PipelineFilterTab; label: string; badge: number | null }> = [
    { key: "all", label: "All", badge: summary ? totalTrackedCount : null },
    { key: "shortlisted", label: "Noted", badge: summary ? notedCount : null },
    { key: "submitted", label: "Quoted", badge: summary ? quotedCount : null },
    { key: "won", label: "Won", badge: summary ? wonCount : null },
    { key: "lost", label: "Lost", badge: summary ? lostCount : null },
  ];

  return (
    <>
      <div className="pipeline-action-bar" role="region" aria-label="Bid status filters and exports">
        <div className="pipeline-stage-tabs" role="group" aria-label="Filter by bid status">
          {stageTabs.map((tab) => {
            const active = selectedTab === tab.key;
            return (
              <button
                key={tab.key}
                type="button"
                className={`pipeline-stage-tab${active ? " is-active" : ""}`}
                aria-pressed={active}
                onClick={() => setSelectedTab(tab.key)}
              >
                <span>{tab.label}</span>
                {tab.badge != null ? (
                  <span className="pipeline-stage-tab-count">{count(tab.badge)}</span>
                ) : null}
              </button>
            );
          })}
        </div>
        <div className="pipeline-export-actions">
          <a href={pipelineCalendarUrl()} download className="button button-sm">
            <CalendarPlus size={14} aria-hidden />
            Calendar (.ics)
          </a>
          <a href={pipelineCsvUrl()} download className="button button-sm">
            <Download size={14} aria-hidden />
            Export CSV
          </a>
        </div>
      </div>

      {loadError ? (
        <InlineBanner
          tone="warn"
          title="Bid pipeline data could not be loaded"
          detail={loadError}
          onRetry={() => setReloadNonce((n) => n + 1)}
        />
      ) : null}

      {actionError ? (
        <InlineBanner
          tone="bad"
          title="Could not update bid status"
          detail={actionError}
        />
      ) : null}

      {loading && items.length === 0 ? (
        <Panel title="Tracked Tenders" subtitle="Loading saved statuses…">
          <TableSkeleton rows={4} columns={4} />
        </Panel>
      ) : groupedByStage.length === 0 ? (
        <Panel title="Tracked Tenders">
          <Empty
            icon={Briefcase}
            title={
              selectedTab === "all"
                ? "No tenders marked yet"
                : `No tenders marked as ${pipelineStageLabel(selectedTab)}`
            }
          >
            {selectedTab === "all" ? (
              <>
                Mark any tender as Noted, Quoted, Won, or Lost from the Tenders table to track it here.{" "}
                <a className="button button-sm scan-primary" href="#tenders" style={{ marginInlineStart: 8 }}>
                  Browse Tenders
                </a>
              </>
            ) : (
              "Select another status tab above or mark a tender from the Tenders list."
            )}
          </Empty>
        </Panel>
      ) : (
        <div className="pipeline-board">
          {groupedByStage.map(({ stage, tenders }) => (
            <section
              key={stage}
              className="pipeline-stage-group"
              aria-label={`${pipelineStageLabel(stage)} tenders`}
            >
              <header className="pipeline-stage-header">
                <div className="pipeline-stage-header-left">
                  <span className={`badge badge-stage-${stage}`}>
                    <span className="status-dot" aria-hidden="true" />
                    {pipelineStageLabel(stage)}
                  </span>
                  <h3>{pipelineStageLabel(stage)}</h3>
                </div>
                <div className="pipeline-stage-meta">
                  <span>
                    {count(tenders.length)} {tenders.length === 1 ? "tender" : "tenders"}
                  </span>
                </div>
              </header>

              <div className="pipeline-card-grid">
                {tenders.map((tender) => {
                  const tenderKey = tender.key;
                  const daysStr = daysRemaining(tender);
                  const daysNum = /^-?\d+$/.test(daysStr) ? Number(daysStr) : null;
                  const isBusy = Boolean(tenderKey && stageUpdating[tenderKey]);
                  const institutionText = [tender.institution, tender.buyer].filter(Boolean).join(" · ");

                  return (
                    <article
                      key={tenderKey ?? `${tender.source}:${tender.id}`}
                      className="pipeline-card"
                      data-stage={stage}
                    >
                      <div className="pipeline-card-top">
                        <div style={{ minInlineSize: 0, flex: 1, display: "grid", gap: 4 }}>
                          <div className="pipeline-card-meta">
                            <code className="cell-mono">{tender.id}</code>
                            <span>{tender.source}</span>
                            {tender.region ? <span>{tender.region}</span> : null}
                          </div>
                          <button
                            type="button"
                            className="pipeline-card-title"
                            onClick={() => openTender(tender)}
                          >
                            {tender.title}
                          </button>
                          {institutionText ? (
                            <div className="pipeline-card-meta">
                              <span className="pipeline-institution-clamp" title={institutionText}>
                                {institutionText}
                              </span>
                            </div>
                          ) : null}
                        </div>

                        {tenderKey ? (
                          <div style={{ display: "flex", alignItems: "center", gap: 8, flex: "none" }}>
                            <select
                              className="bid-status-select"
                              data-status={stage}
                              aria-label={`Change bid status for ${tender.id}`}
                              value={stage}
                              disabled={isBusy}
                              onChange={(event) =>
                                void handleStageChange(tender, event.target.value as PipelineStage)
                              }
                            >
                              {PIPELINE_STAGE_OPTIONS.map((opt) => (
                                <option key={opt.value} value={opt.value}>
                                  {opt.value === "none" ? "Clear status" : opt.label}
                                </option>
                              ))}
                            </select>
                            <a
                              href={tenderCalendarUrl(tenderKey)}
                              download
                              className="button button-sm"
                              aria-label={`Download calendar event for ${tender.id}`}
                              title="Add to Calendar (.ics)"
                            >
                              <CalendarPlus size={14} aria-hidden />
                              .ics
                            </a>
                          </div>
                        ) : null}
                      </div>

                      <div className="pipeline-card-footer">
                        <div className="pipeline-card-pills">
                          <span className="pipeline-progress-pill">
                            <CalendarClock size={12} aria-hidden />
                            {displayedDeadline(tender)}
                            {daysNum != null
                              ? daysNum < 0
                                ? ` (${Math.abs(daysNum)}d overdue)`
                                : daysNum === 0
                                  ? " (Closes today)"
                                  : ` (${daysNum}d left)`
                              : ""}
                          </span>
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>
            </section>
          ))}
        </div>
      )}

      {localDrawerTender ? (
        <TenderDetailDrawer
          tender={localDrawerTender}
          regions={regions}
          onClose={() => setLocalDrawerTender(null)}
          onChanged={() => {
            setReloadNonce((n) => n + 1);
            onChanged();
          }}
        />
      ) : null}
    </>
  );
}
