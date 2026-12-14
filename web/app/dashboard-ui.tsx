import { ArrowRight, FileSearch, RefreshCw, TriangleAlert, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

export const numberFormat = new Intl.NumberFormat("en-IN");

export type Source = {
  key: string;
  name: string;
  region: string | null;
  url: string | null;
  status: string;
  detail: string;
};

export type Tone = "ok" | "warn" | "neutral" | "bad" | "info" | "accent";

export const statusTone: Record<string, Tone> = {
  ready: "ok",
  verified: "ok",
  verified_active: "ok",
  verified_upcoming: "ok",
  active: "ok",
  healthy: "ok",
  successful: "ok",
  completed: "ok",
  confirmed_active: "ok",
  resolved: "ok",
  automated: "ok",
  automated_validated: "ok",
  automated_http: "ok",
  automated_playwright: "info",
  likely_active: "info",
  published_upcoming: "info",
  running: "info",
  bootstrapping: "info",
  retrying: "info",
  assisted: "accent",
  captcha_assisted: "accent",
  awaiting_captcha: "warn",
  human_review: "warn",
  buyer_clarification: "warn",
  manual_only: "warn",
  automated_partial: "warn",
  indirect_gem_nic: "neutral",
  shared_publication: "neutral",
  degraded: "warn",
  warning: "warn",
  blocked: "warn",
  blocked_captcha: "warn",
  captcha: "warn",
  captcha_required: "warn",
  captcha_rejected: "bad",
  waiting: "warn",
  review: "warn",
  pending_review: "warn",
  needs_review: "warn",
  rate_limited: "warn",
  expired: "neutral",
  failed: "bad",
  retry_failed: "bad",
  browser_unavailable: "bad",
  error: "bad",
  unavailable: "bad",
  cancelled: "bad",
  dead_disallowed: "bad",
  permission_required: "bad",
  shortlisted: "info",
  preparing_docs: "accent",
  submitted: "warn",
  won: "ok",
  lost: "bad",
  no_bid: "neutral",
};

export function count(value?: number | null) {
  return typeof value === "number" && Number.isFinite(value) ? numberFormat.format(value) : "—";
}

export function keyOf(value: string) {
  return value.toLowerCase().trim().replace(/[^a-z0-9]+/g, "_");
}

export function labelOf(value: string) {
  return value.trim().replaceAll("_", " ").replace(/^./, (char) => char.toUpperCase());
}

export function safeSource(url: string | null | undefined) {
  if (!url) return null;
  try {
    const candidate = new URL(url);
    return ["https:", "http:"].includes(candidate.protocol) ? candidate.href : null;
  } catch {
    return null;
  }
}

export function Badge({
  children,
  tone = "neutral",
  className = "",
}: {
  children: ReactNode;
  tone?: Tone;
  className?: string;
}) {
  return (
    <span className={`badge badge-${tone}${className ? ` ${className}` : ""}`}>
      <span className="status-dot" aria-hidden="true" />
      {children}
    </span>
  );
}

export function Panel({
  title,
  subtitle,
  action,
  children,
  className = "",
}: {
  title: string;
  subtitle?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`panel ${className}`}>
      <header className="panel-header">
        <div className="panel-header-text">
          <h2>{title}</h2>
          {subtitle ? <p>{subtitle}</p> : null}
        </div>
        {action ? <div className="panel-header-action">{action}</div> : null}
      </header>
      {children}
    </section>
  );
}

export function TextLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <a className="text-link" href={`#${to}`}>
      {children}
      <ArrowRight size={14} aria-hidden />
    </a>
  );
}

export function Empty({
  icon: Icon = FileSearch,
  title,
  children,
}: {
  icon?: LucideIcon;
  title: string;
  children: ReactNode;
}) {
  return (
    <div className="empty">
      <span className="empty-icon">
        <Icon size={22} strokeWidth={1.6} aria-hidden />
      </span>
      <strong>{title}</strong>
      <p>{children}</p>
    </div>
  );
}

export function InlineBanner({
  tone = "warn",
  title,
  detail,
  onRetry,
  retryLabel = "Retry",
  action,
}: {
  tone?: "warn" | "bad" | "info" | "ok";
  title: string;
  detail?: string;
  onRetry?: () => void;
  retryLabel?: string;
  action?: ReactNode;
}) {
  return (
    <div className={`inline-banner inline-banner-${tone}`} role={tone === "bad" ? "alert" : "status"}>
      <span className="alert-icon">
        <TriangleAlert size={18} strokeWidth={1.8} aria-hidden />
      </span>
      <div className="inline-banner-body">
        <strong>{title}</strong>
        {detail ? <p>{detail}</p> : null}
      </div>
      <div className="inline-banner-actions">
        {onRetry ? (
          <button type="button" className="button button-sm" onClick={onRetry}>
            <RefreshCw size={14} aria-hidden />
            {retryLabel}
          </button>
        ) : null}
        {action}
      </div>
    </div>
  );
}

export function TableSkeleton({ rows = 5, columns = 6 }: { rows?: number; columns?: number }) {
  return (
    <div className="skeleton-table" role="status" aria-label="Loading records">
      <div className="skeleton-row skeleton-header">
        {Array.from({ length: columns }).map((_, index) => (
          <span key={index} className="skeleton-bar" />
        ))}
      </div>
      {Array.from({ length: rows }).map((_, rowIndex) => (
        <div key={rowIndex} className="skeleton-row">
          {Array.from({ length: columns }).map((_, colIndex) => (
            <span
              key={colIndex}
              className="skeleton-bar"
              style={{ inlineSize: colIndex === 0 ? "85%" : colIndex % 2 === 0 ? "62%" : "72%" }}
            />
          ))}
        </div>
      ))}
    </div>
  );
}
