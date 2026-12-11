"use client";

import { useEffect, useState } from "react";
import { Badge, Panel, count, labelOf } from "./dashboard-ui";
import "./storage-settings.css";

type LastExecution = {
  scan_id: string;
  mode: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  scheduled: boolean;
};

type Schedule = {
  frequency: "off" | "daily" | "weekly";
  mode: "quick" | "deep";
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

const date = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" });

function formatTimestamp(value?: string | null, fallback = "None recorded") {
  if (!value) return fallback;
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : `${date.format(parsed)} IST`;
}

export function ScanSchedule() {
  const [settings, setSettings] = useState<Schedule | null>(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void fetch("/backend/scans/schedule", { cache: "no-store", signal: controller.signal }).then((response) => {
      if (!response.ok) throw new Error("Schedule unavailable");
      return response.json();
    }).then((schedule: Schedule) => setSettings(schedule)).catch(() => {
      if (!controller.signal.aborted) setMessage("The local scan schedule is unavailable.");
    });
    return () => controller.abort();
  }, []);

  async function save(settings: Schedule) {
    setSaving(true);
    setMessage("");
    try {
      const { frequency, mode, local_time, weekday } = settings;
      const response = await fetch("/backend/scans/schedule", {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ frequency, mode, local_time, weekday }),
      });
      if (!response.ok) throw new Error("The scan schedule could not be saved.");
      setSettings(await response.json());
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
  const retryDetail = pendingRetries > 0 && (scanRetries > 0 || verifyRetries > 0)
    ? `${count(pendingRetries)} (${count(scanRetries)} scan · ${count(verifyRetries)} verification)`
    : count(pendingRetries);
  const lastExec = settings?.last_execution;
  const lastExecText = lastExec
    ? `${formatTimestamp(lastExec.started_at)} · ${labelOf(lastExec.mode)} (${labelOf(lastExec.status)})${lastExec.scheduled ? " · Scheduled" : " · Manual"}`
    : formatTimestamp(settings?.last_execution_at ?? settings?.last_enqueued_at);

  return <Panel
    title="Scheduled scans"
    subtitle="Scans run while CriticalCare is running on this Mac."
    action={settings ? (
      <Badge tone={enabled ? "ok" : "neutral"}>
        {enabled ? `Enabled (${labelOf(settings.frequency)})` : "Disabled (Off)"}
      </Badge>
    ) : null}
  >
    <div className="storage-panel-body">
    {settings ? <>
      <form className="schedule-form" onSubmit={(event) => { event.preventDefault(); void save(settings); }}>
        <label>Frequency<select value={settings.frequency} onChange={(event) =>
          setSettings({ ...settings, frequency: event.target.value as Schedule["frequency"] })}>
          <option value="off">Off</option><option value="daily">Daily</option><option value="weekly">Weekly</option>
        </select></label>
        <label>Scan mode<select value={settings.mode} onChange={(event) =>
          setSettings({ ...settings, mode: event.target.value as Schedule["mode"] })}>
          <option value="quick">Quick</option><option value="deep">Deep</option>
        </select></label>
        <label>Time (IST)<input type="time" required value={settings.local_time}
          onChange={(event) => setSettings({ ...settings, local_time: event.target.value })} /></label>
        {settings.frequency === "weekly" ? <label>Day of week<select value={settings.weekday}
          onChange={(event) => setSettings({ ...settings, weekday: Number(event.target.value) })}>
          {["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map((day, index) =>
            <option key={day} value={index}>{day}</option>)}
        </select></label> : null}
        <button className="button scan-primary" type="submit" disabled={saving}>Save scan schedule</button>
      </form>
      <dl className="storage-readouts" aria-label="Schedule runtime diagnostics">
        <div><dt>Schedule state</dt><dd>{enabled ? `Enabled · ${labelOf(settings.frequency)} (${labelOf(settings.mode)})` : "Disabled (off)"}</dd></div>
        <div><dt>Next scheduled execution</dt><dd>{enabled ? formatTimestamp(nextScheduled, "Pending calculation") : "Not scheduled (off)"}</dd></div>
        <div><dt>Last execution</dt><dd>{lastExecText}</dd></div>
        <div><dt>Last successful completion</dt><dd>{formatTimestamp(settings.last_successful_completion_at)}</dd></div>
        <div><dt>Missed executions</dt><dd>{count(settings.missed_executions ?? 0)}</dd></div>
        <div><dt>Pending retries</dt><dd>{retryDetail}</dd></div>
        <div><dt>Worker availability</dt><dd>{settings.worker_available
          ? `Available (${count(settings.active_workers ?? 1)} active${settings.worker_last_seen_at ? ` · seen ${formatTimestamp(settings.worker_last_seen_at)}` : ""})`
          : `Unavailable (0 active${settings.worker_last_seen_at ? ` · last seen ${formatTimestamp(settings.worker_last_seen_at)}` : ""})`}</dd></div>
      </dl>
      {settings.next_due_at || settings.last_enqueued_at ? (
        <div className="schedule-meta">
          {settings.next_due_at ? <span>Next scheduled scan {date.format(new Date(settings.next_due_at))} IST</span> : null}
          {settings.last_enqueued_at ? <span>Last scheduled scan queued {date.format(new Date(settings.last_enqueued_at))} IST</span> : null}
        </div>
      ) : null}
      {settings.due_waiting ? <p className="storage-status" role="status">A scheduled scan is overdue. Its slot stays pending until the local worker can start it.</p> : null}
    </> : null}
    {message ? <p className="storage-status" role="status">{message}</p> : null}
    </div>
  </Panel>;
}
