"use client";

import { ArrowUpRight, Building2, Layers3, MapPin, ShieldCheck, type LucideIcon } from "lucide-react";
import { useState } from "react";
import { Badge, Empty, Panel, TextLink, count, keyOf, labelOf, safeSource, statusTone, type Source } from "../dashboard-ui";
import { formatDiagnosticReport } from "../lib/format";
import type { Dimension, EquipmentDimension, Health } from "../lib/types";
import { tenderHref } from "../tender-visibility";

export function Breakdown({
  title,
  subtitle,
  rows,
  icon,
  destination,
  rowHref,
}: {
  title: string;
  subtitle: string;
  rows: (Dimension & { icon?: LucideIcon })[];
  icon?: LucideIcon;
  destination?: string;
  rowHref?: (row: Dimension) => string;
}) {
  const highest = Math.max(0, ...rows.map((row) => row.active ?? 0));
  return (
    <Panel
      title={title}
      subtitle={subtitle}
      action={destination ? <TextLink to={destination}>View tenders</TextLink> : null}
    >
      <ul className="breakdown">
        {rows.map((row) => {
          const Icon = row.icon ?? icon ?? MapPin;
          return (
            <li key={row.key}>
              <span className="row-icon">
                <Icon size={17} strokeWidth={1.65} aria-hidden />
              </span>
              <span className="dimension-label">{row.label}</span>
              {highest > 0 && row.active != null ? (
                <span className="dimension-track" aria-hidden>
                  <span style={{ width: `${(100 * row.active) / highest}%` }} />
                </span>
              ) : null}
              {rowHref && row.active != null ? (
                <a
                  className="dimension-count"
                  href={rowHref(row)}
                  aria-label={`${row.label}, ${count(row.active)} verified active tenders`}
                >
                  {count(row.active)}
                </a>
              ) : (
                <span
                  className="dimension-count"
                  aria-label={row.active == null ? "Count unavailable" : undefined}
                >
                  {count(row.active)}
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}

export function EquipmentBreakdown({ rows }: { rows: EquipmentDimension[] }) {
  return (
    <Panel
      title="Equipment groups"
      subtitle="Discovered candidates and confirmed equipment"
      action={<TextLink to="tenders">View tenders</TextLink>}
    >
      <ul className="breakdown equipment-visibility">
        {rows.map(({ key, label, icon: Icon, candidates, confirmed }) => (
          <li key={key}>
            <span className="row-icon">
              <Icon size={17} strokeWidth={1.65} aria-hidden />
            </span>
            <span className="dimension-label">{label}</span>
            <div className="equipment-visibility-counts">
              {(
                [
                  ["Candidates", candidates, undefined],
                  ["Confirmed", confirmed, "confirmed"],
                ] as const
              ).map(([countLabel, value, scope]) =>
                value == null ? (
                  <span
                    key={countLabel}
                    aria-label={`${label} ${countLabel.toLowerCase()} count unavailable`}
                  >
                    <strong>—</strong>
                    <small>{countLabel}</small>
                  </span>
                ) : (
                  <a
                    key={countLabel}
                    href={tenderHref({ bucket: "discovered", category: key, scope })}
                    aria-label={`${label}, ${count(value)} ${
                      countLabel === "Candidates" && value === 1
                        ? "candidate"
                        : countLabel.toLowerCase()
                    }`}
                  >
                    <strong>{count(value)}</strong>
                    <small>{countLabel}</small>
                  </a>
                ),
              )}
            </div>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function SourceList({ sources }: { sources: Source[] }) {
  if (sources.length === 0) {
    return (
      <Empty icon={Layers3} title="Source registry unavailable">
        Registry entries will appear when the local backend returns them.
      </Empty>
    );
  }
  return (
    <ul className="source-list">
      {sources.map((source) => {
        const url = safeSource(source.url);
        return (
          <li key={source.key}>
            <span className="row-icon">
              <Building2 size={17} strokeWidth={1.65} aria-hidden />
            </span>
            <div className="source-info">
              {url ? (
                <a href={url} target="_blank" rel="noreferrer">
                  {source.name}
                  <ArrowUpRight size={14} aria-hidden />
                </a>
              ) : (
                <strong>{source.name}</strong>
              )}
              {source.region ? <span>{labelOf(source.region)}</span> : null}
              {source.detail ? <p>{source.detail}</p> : null}
            </div>
            <Badge tone={statusTone[keyOf(source.status)]}>{labelOf(source.status)}</Badge>
          </li>
        );
      })}
    </ul>
  );
}

export function SystemChecks({ health }: { health: Health | null }) {
  const [copied, setCopied] = useState("");

  if (!health?.checks.length) {
    return (
      <Empty icon={ShieldCheck} title="Readiness checks unavailable">
        Start the local application and select Refresh to check its services.
      </Empty>
    );
  }

  async function copyReport() {
    if (!health) return;
    try {
      await navigator.clipboard.writeText(formatDiagnosticReport(health));
      setCopied("Diagnostic report copied.");
    } catch {
      setCopied("Clipboard access unavailable.");
    }
  }

  const identity = health.runtime_identity;

  return (
    <div className="panel-body">
      <ul className="checks" style={{ paddingInline: 0 }}>
        {health.checks.map((check) => (
          <li key={check.name}>
            <div>
              <strong>{labelOf(check.name)}</strong>
              <p>{check.detail}</p>
            </div>
            <Badge tone={statusTone[keyOf(check.status)]}>{labelOf(check.status)}</Badge>
          </li>
        ))}
      </ul>
      {identity ? (
        <details>
          <summary>
            Runtime identity · {identity.alembic_revision} · {identity.parser_version}
          </summary>
          <dl className="storage-readouts" style={{ marginTop: "0.75rem" }}>
            <div>
              <dt>Project path</dt>
              <dd>
                <code>{identity.canonical_project_path}</code>
              </dd>
            </div>
            <div>
              <dt>Git revision</dt>
              <dd>
                <code>{identity.git_revision}</code>
              </dd>
            </div>
            <div>
              <dt>Backend version</dt>
              <dd>{identity.backend_version}</dd>
            </div>
            <div>
              <dt>Alembic revision</dt>
              <dd>
                <code>{identity.alembic_revision}</code>
              </dd>
            </div>
            <div>
              <dt>Parser version</dt>
              <dd>
                <code>{identity.parser_version}</code>
              </dd>
            </div>
            <div>
              <dt>Worker identity</dt>
              <dd>{identity.worker_identity}</dd>
            </div>
            <div>
              <dt>Database identity</dt>
              <dd>{identity.database_identity}</dd>
            </div>
          </dl>
        </details>
      ) : null}
      <div className="storage-actions">
        <button className="button" type="button" onClick={() => void copyReport()}>
          Copy Diagnostic Report
        </button>
        {copied ? (
          <span role="status" className="panel-note">
            {copied}
          </span>
        ) : null}
      </div>
    </div>
  );
}
