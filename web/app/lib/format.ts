import { keyOf, labelOf } from "../dashboard-ui";
import type { Health, Tender } from "./types";

export const reviewStatuses = ["review", "pending_review", "needs_review", "unresolved", "unknown"];

export const dateFormat = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeZone: "Asia/Kolkata" });
export const timeFormat = new Intl.DateTimeFormat("en-IN", { timeStyle: "medium", timeZone: "Asia/Kolkata" });
export const deadlineFormat = new Intl.DateTimeFormat("en-IN", {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "Asia/Kolkata",
});
export const dateKeyFormat = new Intl.DateTimeFormat("sv-SE", { dateStyle: "short", timeZone: "Asia/Kolkata" });

export function tenderStatus(value: string) {
  return reviewStatuses.includes(keyOf(value)) ? "Needs review" : labelOf(value);
}

export function tenderIsListingOnly(tender: Tender) {
  return (
    tender.listing_reference_only ??
    (tender.id.startsWith("listing:") ||
      (reviewStatuses.includes(keyOf(tender.status)) && tender.id.toLowerCase().endsWith(".pdf")))
  );
}

export function formattedDate(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : dateFormat.format(date);
}

export function submissionTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : `${deadlineFormat.format(date)} IST`;
}

export function deadlineDate(tender: Tender) {
  if (tender.deadline_date) return tender.deadline_date;
  if (!tender.deadline) return null;
  const date = new Date(tender.deadline);
  return Number.isNaN(date.getTime()) ? null : dateKeyFormat.format(date);
}

export function displayedDeadline(tender: Tender) {
  if (
    tender.original_closing_under_review ||
    (tender.gte_reported_closing && tender.deadline_verification === "conflicting")
  ) {
    return "Closing time under review";
  }
  if (tender.deadline) {
    const date = new Date(tender.deadline);
    return Number.isNaN(date.getTime()) ? tender.deadline : `${deadlineFormat.format(date)} IST`;
  }
  if (tender.deadline_verification === "published_window" && tender.submission_closes_at) {
    return submissionTime(tender.submission_closes_at);
  }
  if (tender.deadline_date) return formattedDate(tender.deadline_date);
  if (tender.reported_deadline_date) return `${formattedDate(tender.reported_deadline_date)} (listed)`;
  return "Deadline unknown";
}

export function deadlineNote(tender: Tender) {
  if (tender.deadline_verification === "published_window") return "Published submission window";
  if (tender.deadline) return null;
  if (tender.deadline_date) return "Time unverified";
  if (tender.reported_deadline_date) return "Listed date pending verification";
  return null;
}

export function daysRemaining(tender: Tender) {
  const date = deadlineDate(tender);
  if (!date) return "—";
  const days = Math.round((Date.parse(date) - Date.parse(dateKeyFormat.format(new Date()))) / 86_400_000);
  return Number.isNaN(days) ? "—" : String(days);
}

export function formatInrPrice(value: number | string | null | undefined, currency?: string | null): string {
  if (value == null || value === "") return "—";
  const numeric = typeof value === "number" ? value : Number(String(value).replace(/,/g, "").trim());
  if (!Number.isFinite(numeric)) return String(value);
  const code = (currency || "INR").toUpperCase();
  try {
    return new Intl.NumberFormat("en-IN", {
      style: "currency",
      currency: code,
      maximumFractionDigits: numeric % 1 === 0 ? 0 : 2,
    }).format(numeric);
  } catch {
    return `₹${new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 }).format(numeric)}`;
  }
}

export function quoteCsv(value: string | number | null | undefined) {
  const text = value == null ? "" : String(value);
  const safe = /^[\s]*[=+@-]/.test(text) ? `'${text}` : text;
  return `"${safe.replaceAll('"', '""')}"`;
}

export function downloadTenderExport(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function exportCsv(rows: Tender[]) {
  const fields = [
    [
      "Tender title",
      "Equipment category",
      "Tender ID or listing reference",
      "Buyer",
      "Institution",
      "Region",
      "Quantity",
      "Publication date",
      "Effective deadline",
      "Verification status",
      "Source",
      "Last checked",
      "Official URL",
      "Reference type",
      "Title source",
      "GTE listing closing time",
      "Document closing time under review",
    ],
    ...rows.map((tender) => [
      tender.title,
      tender.category,
      tender.id,
      tender.buyer,
      tender.institution,
      tender.region,
      tender.quantity,
      tender.published,
      tender.deadline ?? tender.deadline_date,
      tender.status,
      tender.source,
      tender.checked,
      tender.url,
      tenderIsListingOnly(tender) ? "Listing reference" : "Tender ID",
      tender.synthesized_title ? "Generated summary" : "",
      tender.gte_reported_closing,
      tender.original_closing_under_review,
    ]),
  ];
  const csv = fields.map((row) => row.map(quoteCsv).join(",")).join("\r\n");
  downloadTenderExport(new Blob([csv], { type: "text/csv;charset=utf-8" }), "criticalcare-tenders.csv");
}

export function formatDiagnosticReport(health: Health): string {
  const lines = [
    "CriticalCare Tender Intelligence — Local Diagnostic Report",
    `Status: ${health.status}`,
  ];
  if (health.runtime_identity) {
    const id = health.runtime_identity;
    lines.push(
      `Canonical project path: ${id.canonical_project_path}`,
      `Git revision: ${id.git_revision}`,
      `Backend version: ${id.backend_version}`,
      `Alembic revision: ${id.alembic_revision}`,
      `Parser version: ${id.parser_version}`,
      `Worker identity: ${id.worker_identity}`,
      `Database identity: ${id.database_identity}`,
    );
  }
  lines.push("Checks:");
  for (const check of health.checks) {
    lines.push(`- ${check.name} [${check.status}]: ${check.detail}`);
  }
  return lines.join("\n");
}
