"use client";

import {
  BadgeIndianRupee,
  CalendarClock,
  CircleCheck,
  CircleHelp,
  ClipboardCheck,
  FileSearch,
  FileText,
  MapPin,
  Radar,
  ShieldCheck,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import { Badge, Panel, TextLink, count, keyOf, labelOf, statusTone } from "../dashboard-ui";
import { formattedDate, submissionTime } from "../lib/format";
import type {
  Dimension,
  EquipmentDimension,
  Health,
  Overview,
  ScanSummaryBrief,
} from "../lib/types";
import { defaultTenderSelection, tenderHref } from "../tender-visibility";
import { Breakdown, EquipmentBreakdown, SourceList, SystemChecks } from "./SystemChecks";

function Metric({
  title,
  value,
  unavailable,
  icon: Icon,
  prominent = false,
  compact = false,
  detail,
  to,
}: {
  title: string;
  value?: number | null;
  unavailable: string;
  icon: LucideIcon;
  prominent?: boolean;
  compact?: boolean;
  detail?: string;
  to: string;
}) {
  const Element = value == null ? "article" : "a";
  const showDetail = value == null || Boolean(detail) || !compact;
  return (
    <Element
      href={value == null ? undefined : to}
      className={`metric${prominent ? " metric-primary" : ""}${compact ? " metric-compact" : ""}`}
    >
      <div className="metric-top">
        <h2>{title}</h2>
        <span className="metric-icon">
          <Icon size={compact ? 15 : 17} strokeWidth={1.7} aria-hidden />
        </span>
      </div>
      <div className="metric-value" aria-label={value == null ? unavailable : undefined}>
        {count(value)}
      </div>
      {showDetail ? <p>{value == null ? unavailable : detail}</p> : null}
    </Element>
  );
}

export function OverviewView({
  overview,
  health,
  scan,
  categories,
  regions,
  observedSources,
  failures,
  captcha,
  unavailable,
}: {
  overview: Overview | null;
  health: Health | null;
  scan: ScanSummaryBrief | null;
  categories: EquipmentDimension[];
  regions: Dimension[];
  observedSources: number | null;
  failures?: number | null;
  captcha?: number | null;
  unavailable: string;
}) {
  const counts = overview?.counts;
  const buckets = overview?.buckets;
  const dispositions = overview?.disposition_counts;
  const discoveredTotal = buckets?.discovered;
  const confirmedEquipment = overview?.confirmed_equipment ?? overview?.confirmed_relevant;
  const targetRegionConfirmed =
    overview?.target_region_confirmed ??
    (overview?.tenders
      ? overview.tenders.filter(
          (tender) =>
            tender.buckets.includes("discovered") &&
            (tender.target_region_confirmed ??
              ((tender.confirmed_equipment ?? tender.confirmed_relevant) &&
                (tender.region_keys?.length ?? 0) > 0)),
        ).length
      : null);

  const resolvedInventory = [
    [
      "Outside Target Region",
      buckets?.outside_target ?? dispositions?.outside_target ?? null,
      tenderHref({ bucket: "outside_target" }),
    ],
    [
      "Non-qualifying",
      buckets?.non_qualifying ?? dispositions?.non_qualifying ?? null,
      tenderHref({ bucket: "non_qualifying" }),
    ],
    [
      "Reverse Auction",
      buckets?.reverse_auction ?? dispositions?.reverse_auction ?? null,
      tenderHref({ bucket: "reverse_auction" }),
    ],
    [
      "Human Review",
      buckets?.human_review ?? dispositions?.human_review ?? null,
      tenderHref({ bucket: "human_review" }),
    ],
    [
      "External Evidence",
      buckets?.external_blocked ?? dispositions?.external_blocked ?? null,
      tenderHref({ bucket: "external_blocked" }),
    ],
    ["Expired", buckets?.expired ?? null, tenderHref({ bucket: "expired" })],
    ["Cancelled / Withdrawn", buckets?.cancelled ?? null, tenderHref({ bucket: "cancelled" })],
  ] as const;

  const closingWatch = [
    [
      "Closing within 24 hours",
      counts?.closing_24h,
      CalendarClock,
      tenderHref({ bucket: "verified_active", scope: "closing_24h" }),
    ],
    [
      "Closing within 3 days",
      counts?.closing_3,
      CalendarClock,
      tenderHref({ bucket: "verified_active", scope: "closing_3" }),
    ],
    [
      "Closing within 7 days",
      counts?.closing_7,
      CalendarClock,
      tenderHref({ bucket: "verified_active", scope: "closing_7" }),
    ],
    [
      "Closing within 14 days",
      counts?.closing_14,
      CalendarClock,
      tenderHref({ bucket: "verified_active", scope: "closing_14" }),
    ],
  ] as const;

  const alertWatch = [
    [
      "Extensions recorded",
      overview?.coverage?.recently_extended,
      CalendarClock,
      tenderHref({ bucket: "discovered", scope: "recently_extended" }),
    ],
    [
      "Amendments awaiting review",
      overview?.coverage?.material_review,
      FileText,
      tenderHref({ bucket: "discovered", scope: "material_review" }),
    ],
    ["Pending review", counts?.review, ClipboardCheck, "#review-queue"],
    ["Observed source failures", failures, TriangleAlert, "#coverage"],
    ["Reported CAPTCHA tasks", captcha, CircleHelp, "#assistance"],
  ] as const;

  return (
    <>
      <section className="kpi-overview" aria-label="Tender metrics">
        <div className="kpi-group">
          <p className="kpi-group-label">Procurement Opportunities &amp; Discovery</p>
          <div className="metric-grid">
            <Metric
              title="Discovered candidates"
              value={discoveredTotal}
              icon={FileText}
              prominent
              unavailable={unavailable}
              detail="Unique canonical tender records"
              to={tenderHref(defaultTenderSelection)}
            />
            <Metric
              title="Confirmed Equipment"
              value={confirmedEquipment}
              icon={CircleCheck}
              unavailable={unavailable}
              detail={
                discoveredTotal != null
                  ? `of ${count(discoveredTotal)} discovered · all regions`
                  : "Qualifying equipment verified"
              }
              to={tenderHref({ bucket: "discovered", scope: "confirmed" })}
            />
            <Metric
              title="Verified active"
              value={buckets?.verified_active}
              icon={ShieldCheck}
              unavailable={unavailable}
              detail={
                targetRegionConfirmed != null
                  ? `${count(targetRegionConfirmed)} target-region confirmed`
                  : "Equipment, region and active status verified"
              }
              to={tenderHref({ bucket: "verified_active" })}
            />
            <Metric
              title="Likely active"
              value={buckets?.likely_active}
              icon={CalendarClock}
              unavailable={unavailable}
              detail="Current listing evidence, verification pending"
              to={tenderHref({ bucket: "likely_active" })}
            />
          </div>
        </div>

        <div className="kpi-group">
          <p className="kpi-group-label">Verification Workload &amp; Discovery Metrics</p>
          <div className="metric-strip">
            <Metric
              title="Awaiting verification"
              value={buckets?.awaiting_verification}
              icon={ClipboardCheck}
              compact
              unavailable={unavailable}
              detail="Unresolved official evidence. See Verification Workspace for eligible work."
              to={tenderHref({ bucket: "awaiting_verification" })}
            />
            <Metric
              title="Target-Region Confirmed"
              value={targetRegionConfirmed}
              icon={MapPin}
              compact
              unavailable={unavailable}
              detail={
                confirmedEquipment != null
                  ? `of ${count(confirmedEquipment)} confirmed equipment`
                  : "Equipment + target delivery"
              }
              to={tenderHref({ bucket: "discovered", scope: "target_confirmed" })}
            />
            <Metric
              title="Deadline unknown"
              value={buckets?.deadline_unknown}
              icon={CircleHelp}
              compact
              unavailable={unavailable}
              detail="Overlapping date-less records"
              to={tenderHref({ bucket: "deadline_unknown" })}
            />
            <Metric
              title="Recently discovered"
              value={overview?.coverage?.newly_discovered}
              icon={FileSearch}
              compact
              unavailable={unavailable}
              detail="Past seven days"
              to={tenderHref({ bucket: "discovered", scope: "recently_discovered" })}
            />
          </div>
        </div>

        <div className="kpi-group">
          <p className="kpi-group-label">Resolved Inventory &amp; Hold Dispositions</p>
          <div className="disposition-summary-strip" aria-label="Resolved inventory and holds">
            {resolvedInventory.map(([label, value, href]) =>
              value == null ? (
                <span key={label} className="disposition-pill">
                  <span>{label}</span>
                  <strong aria-label="Count unavailable">—</strong>
                </span>
              ) : (
                <a key={label} href={href} className="disposition-pill">
                  <span>{label}</span>
                  <strong>{count(value)}</strong>
                </a>
              ),
            )}
          </div>
        </div>
      </section>

      <div className="scan-strip">
        <span className="scan-icon">
          <Radar size={20} strokeWidth={1.65} aria-hidden />
        </span>
        <div>
          <strong>Current scan</strong>
          <p>
            {scan?.detail ??
              (scan?.updated_at
                ? `Updated ${formattedDate(scan.updated_at)}`
                : "No scan status has been reported by the backend.")}
          </p>
        </div>
        <div className="quick-actions-strip">
          <Badge tone={scan ? statusTone[keyOf(scan.status)] : "neutral"}>
            {scan ? labelOf(scan.status) : "No status reported"}
          </Badge>
          <a className="button button-sm" href="#rate-contracts">
            <BadgeIndianRupee size={14} aria-hidden />
            Rate Contracts
          </a>
          <TextLink to="scan-monitor">Scan Monitor</TextLink>
        </div>
      </div>

      <div className="split-grid">
        <EquipmentBreakdown rows={categories} />
        <Breakdown
          title="Regional coverage"
          subtitle="Verified active tenders by delivery region"
          rows={regions}
          icon={MapPin}
          rowHref={(row) => tenderHref({ bucket: "verified_active", region: row.key })}
        />
      </div>

      <Panel title="Watchlist" subtitle="Upcoming deadlines, recent changes and source access">
        <div className="watch-section">
          <h3 className="watch-section-title">Closing soon</h3>
          <div className="watch-grid watch-grid-4">
            {closingWatch.map(([label, value, Icon, href]) => (
              <div key={label}>
                <span>
                  <Icon size={15} aria-hidden />
                  {label}
                </span>
                {value == null ? (
                  <strong aria-label="Count unavailable">—</strong>
                ) : (
                  <a href={href} aria-label={`${label}, ${count(value)}`}>
                    <strong>{count(value)}</strong>
                  </a>
                )}
              </div>
            ))}
          </div>
        </div>
        <div className="watch-section">
          <h3 className="watch-section-title">Changes &amp; source alerts</h3>
          <div className="watch-grid watch-grid-5">
            {alertWatch.map(([label, value, Icon, href]) => (
              <div key={label}>
                <span>
                  <Icon size={15} aria-hidden />
                  {label}
                </span>
                {value == null ? (
                  <strong aria-label="Count unavailable">—</strong>
                ) : (
                  <a href={href} aria-label={`${label}, ${count(value)}`}>
                    <strong>{count(value)}</strong>
                  </a>
                )}
              </div>
            ))}
          </div>
        </div>
        {overview?.coverage ? (
          <dl className="scan-facts watch-meta">
            <div>
              <dt>Last completed scan</dt>
              <dd>
                {overview.coverage.last_successful_scan
                  ? submissionTime(overview.coverage.last_successful_scan)
                  : "Unavailable"}
              </dd>
            </div>
            <div>
              <dt>Latest active tender check</dt>
              <dd>
                {overview.coverage.last_official_verification
                  ? submissionTime(overview.coverage.last_official_verification)
                  : "Unavailable"}
              </dd>
            </div>
            <div>
              <dt>Scan schedule</dt>
              <dd>
                {overview.coverage.scan_schedule ? (
                  <TextLink to="settings">{labelOf(overview.coverage.scan_schedule)}</TextLink>
                ) : (
                  "Unavailable"
                )}
              </dd>
            </div>
          </dl>
        ) : null}
      </Panel>

      <div className="split-grid">
        <Panel
          title="System readiness"
          subtitle="Latest checks from the local backend"
          action={<TextLink to="settings">Settings</TextLink>}
        >
          <SystemChecks health={health} />
        </Panel>
        <Panel
          title="Source coverage"
          subtitle={
            overview
              ? `${overview.sources.length} cataloged${
                  observedSources == null ? "" : ` · ${count(observedSources)} observed`
                }`
              : "Official procurement source registry"
          }
          action={<TextLink to="coverage">All sources</TextLink>}
        >
          <SourceList sources={overview?.sources.slice(0, 4) ?? []} />
        </Panel>
      </div>
    </>
  );
}
