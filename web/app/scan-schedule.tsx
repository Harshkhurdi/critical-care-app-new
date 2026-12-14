"use client";

import { useEffect, useState } from "react";
import { Badge, InlineBanner, Panel, count, labelOf } from "./dashboard-ui";
import "./storage-settings.css";

type LastExecution = {
  scan_id: string;
  mode: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  scheduled: boolean;
};

type ScheduleMode = "quick" | "deep" | "comprehensive";

const SCHEDULE_REGIONS = [
  { key: "punjab", label: "Punjab" },
  { key: "chandigarh", label: "Chandigarh" },
  { key: "himachal-pradesh", label: "Himachal Pradesh" },
  { key: "jammu-and-kashmir", label: "Jammu and Kashmir" },
  { key: "haryana", label: "Haryana" },
  { key: "uttarakhand", label: "Uttarakhand" },
] as const;

type Schedule = {
  frequency: "off" | "daily" | "weekly";
  mode: ScheduleMode;
  regions?: string[] | null;
  local_time: string;
  weekday: number;
  enabled?: boolean;
  next_due_at: string | null;
  next_scheduled_execution?: string | null;
  due_waiting?: boolean;
  last_enqueued_at: string | null;
  last_execution?: LastExecution | null;
  last_execution_at?: string | null;
  last_successful_completion_at?: string | null;
  last_successful_scheduled_completion_at?: string | null;
  missed_executions?: number;
  pending_retries?: number;
  pending_scan_retries?: number;
  pending_verification_retries?: number;
  worker_available?: boolean;
  active_workers?: number;
  worker_last_seen_at?: string | null;
};

const date = new Intl.DateTimeFormat("en-IN", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "Asia/Kolkata",
});

function formatTimestamp(value?: string | null, fallback = "None recorded") {
  if (!value) return fallback;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : `${date.format(parsed)} IST`;
}

function modeLabel(mode: ScheduleMode | string) {
  if (mode === "quick") return "Quick";
  if (mode === "deep") return "Deep";
  if (mode === "comprehensive") return "Comprehensive";
  return labelOf(mode);
}

export function ScanSchedule() {
  const [settings, setSettings] = useState<Schedule | null>(null);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [message, setMessage] = useState("");
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoadError("");
    void fetch("/backend/scans/schedule", { cache: "no-store", signal: controller.signal })
      .then((response) => {
        if (!response.ok) throw new Error("The local scan schedule is unavailable.");
        return response.json();
      })
      .then((schedule: Schedule) => {
        if (!controller.signal.aborted) {
          setSettings({ ...schedule, regions: schedule.regions ?? [] });
        }
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setLoadError(err instanceof Error ? err.message : "The local scan schedule is unavailable.");
        }
      });
    return () => controller.abort();
  }, [revision]);

  function toggleRegion(regionKey: string) {
    if (!settings) return;
    const current = settings.regions ?? [];
    const next = current.includes(regionKey)
      ? current.filter((item) => item !== regionKey)
      : [...current, regionKey];
    setSettings({ ...settings, regions: next });
  }

  async function save(nextSettings: Schedule) {
    setSaving(true);
    setMessage("");
    try {
      const { frequency, mode, local_time, weekday } = nextSettings;
      const selectedRegions = (nextSettings.regions ?? []).filter(Boolean);
      const payload: Record<string, unknown> = {
        frequency,
        mode,
        local_time,
        weekday,
      };
      if (mode === "comprehensive") {
        payload.regions = selectedRegions.length > 0 ? selectedRegions : null;
      }

      const response = await fetch("/backend/scans/schedule", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : "The scan schedule could not be saved.",
        );
      }
      const updated = (await response.json()) as Schedule;
      setSettings({ ...updated, regions: updated.regions ?? [] });
      setMessage("Local scan schedule saved.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "The scan schedule could not be saved.");
    } finally {
      setSaving(false);
    }
  }

  const enabled = settings ? (settings.enabled ?? settings.frequency !== "off") : false;
  const nextScheduled = settings?.next_scheduled_execution ?? settings?.next_due_at ?? null;
  const pendingRetries = settings?.pending_retries ?? 0;
  const scanRetries = settings?.pending_scan_retries ?? 0;
  const verifyRetries = settings?.pending_verification_retries ?? 0;
  const retryDetail =
    pendingRetries > 0 && (scanRetries > 0 || verifyRetries > 0)
      ? `${count(pendingRetries)} (${count(scanRetries)} scan · ${count(verifyRetries)} verification)`
      : count(pendingRetries);
  const lastExec = settings?.last_execution;
  const lastExecText = lastExec
    ? `${formatTimestamp(lastExec.started_at)} · ${modeLabel(lastExec.mode)} (${labelOf(lastExec.status)})${lastExec.scheduled ? " · Scheduled" : " · Manual"}`
    : formatTimestamp(settings?.last_execution_at ?? settings?.last_enqueued_at);
  const selectedRegions = settings?.regions ?? [];
  const selectedRegionSummary =
    settings?.mode === "comprehensive"
      ? selectedRegions.length
        ? selectedRegions
            .map((key) => SCHEDULE_REGIONS.find((r) => r.key === key)?.label ?? labelOf(key))
            .join(", ")
        : "All 6 target regions"
      : null;

  return (
    <Panel
      title="Scheduled scans"
      subtitle="Scans run while CriticalCare is running on this Mac."
      action={
        settings ? (
          <Badge tone={enabled ? "ok" : "neutral"}>
            {enabled ? `Enabled (${labelOf(settings.frequency)})` : "Disabled (Off)"}
          </Badge>
        ) : null
      }
    >
      <div className="storage-panel-body">
        {loadError && !settings ? (
          <InlineBanner
            tone="warn"
            title="Scan schedule unavailable"
            detail={loadError}
            onRetry={() => setRevision((v) => v + 1)}
          />
        ) : null}

        {settings ? (
          <>
            <form
              className="schedule-form"
              onSubmit={(event) => {
                event.preventDefault();
                void save(settings);
              }}
            >
              <label>
                Frequency
                <select
                  value={settings.frequency}
                  onChange={(event) =>
                    setSettings({
                      ...settings,
                      frequency: event.target.value as Schedule["frequency"],
                    })
                  }
                >
                  <option value="off">Off</option>
                  <option value="daily">Daily</option>
                  <option value="weekly">Weekly</option>
                </select>
              </label>

              <label>
                Scan mode
                <select
                  value={settings.mode}
                  onChange={(event) => {
                    const nextMode = event.target.value as ScheduleMode;
                    setSettings({
                      ...settings,
                      mode: nextMode,
                      regions: nextMode === "comprehensive" ? (settings.regions ?? []) : [],
                    });
                  }}
                >
                  <option value="quick">Quick</option>
                  <option value="deep">Deep</option>
                  <option value="comprehensive">Comprehensive</option>
                </select>
              </label>

              <label>
                Time (IST)
                <input
                  type="time"
                  required
                  value={settings.local_time}
                  onChange={(event) =>
                    setSettings({ ...settings, local_time: event.target.value })
                  }
                />
              </label>

              {settings.frequency === "weekly" ? (
                <label>
                  Day of week
                  <select
                    value={settings.weekday}
                    onChange={(event) =>
                      setSettings({ ...settings, weekday: Number(event.target.value) })
                    }
                  >
                    {[
                      "Monday",
                      "Tuesday",
                      "Wednesday",
                      "Thursday",
                      "Friday",
                      "Saturday",
                      "Sunday",
                    ].map((day, index) => (
                      <option key={day} value={index}>
                        {day}
                      </option>
                    ))}
                  </select>
                </label>
              ) : null}

              <button className="button scan-primary" type="submit" disabled={saving}>
                {saving ? "Saving…" : "Save scan schedule"}
              </button>

              {settings.mode === "comprehensive" ? (
                <div className="schedule-regions-box" role="group" aria-label="Comprehensive scan regions">
                  <div className="schedule-regions-header">
                    <span>
                      Target regions ({selectedRegions.length === 0 ? "All 6 regions" : `${selectedRegions.length} selected`})
                    </span>
                    <div className="storage-actions">
                      <button
                        type="button"
                        className="button button-sm"
                        onClick={() => setSettings({ ...settings, regions: [] })}
                      >
                        All regions
                      </button>
                      <button
                        type="button"
                        className="button button-sm"
                        onClick={() =>
                          setSettings({
                            ...settings,
                            regions: SCHEDULE_REGIONS.map((region) => region.key),
                          })
                        }
                      >
                        Select all 6
                      </button>
                    </div>
                  </div>
                  <div className="region-chip-grid">
                    {SCHEDULE_REGIONS.map((region) => {
                      const checked = selectedRegions.includes(region.key);
                      return (
                        <label key={region.key} className="region-chip">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleRegion(region.key)}
                          />
                          <span>{region.label}</span>
                        </label>
                      );
                    })}
                  </div>
                </div>
              ) : null}
            </form>

            <dl className="storage-readouts" aria-label="Schedule runtime diagnostics">
              <div>
                <dt>Schedule state</dt>
                <dd>
                  {enabled
                    ? `Enabled · ${labelOf(settings.frequency)} (${modeLabel(settings.mode)})`
                    : "Disabled (off)"}
                </dd>
              </div>
              {selectedRegionSummary ? (
                <div>
                  <dt>Comprehensive regions</dt>
                  <dd>{selectedRegionSummary}</dd>
                </div>
              ) : null}
              <div>
                <dt>Next scheduled execution</dt>
                <dd>
                  {enabled
                    ? formatTimestamp(nextScheduled, "Pending calculation")
                    : "Not scheduled (off)"}
                </dd>
              </div>
              <div>
                <dt>Last execution</dt>
                <dd>{lastExecText}</dd>
              </div>
              <div>
                <dt>Last successful completion</dt>
                <dd>{formatTimestamp(settings.last_successful_completion_at)}</dd>
              </div>
              <div>
                <dt>Missed executions</dt>
                <dd>{count(settings.missed_executions ?? 0)}</dd>
              </div>
              <div>
                <dt>Pending retries</dt>
                <dd>{retryDetail}</dd>
              </div>
              <div>
                <dt>Worker availability</dt>
                <dd>
                  {settings.worker_available
                    ? `Available (${count(settings.active_workers ?? 1)} active${
                        settings.worker_last_seen_at
                          ? ` · seen ${formatTimestamp(settings.worker_last_seen_at)}`
                          : ""
                      })`
                    : `Unavailable (0 active${
                        settings.worker_last_seen_at
                          ? ` · last seen ${formatTimestamp(settings.worker_last_seen_at)}`
                          : ""
                      })`}
                </dd>
              </div>
            </dl>

            {settings.next_due_at || settings.last_enqueued_at ? (
              <div className="schedule-meta">
                {settings.next_due_at ? (
                  <span>Next scheduled scan {date.format(new Date(settings.next_due_at))} IST</span>
                ) : null}
                {settings.last_enqueued_at ? (
                  <span>
                    Last scheduled scan queued {date.format(new Date(settings.last_enqueued_at))} IST
                  </span>
                ) : null}
              </div>
            ) : null}

            {settings.due_waiting ? (
              <p className="storage-status" role="status">
                A scheduled scan is overdue. Its slot stays pending until the local worker can start
                it.
              </p>
            ) : null}
          </>
        ) : null}

        {message ? (
          <p className="storage-status" role="status">
            {message}
          </p>
        ) : null}
      </div>
    </Panel>
  );
}
