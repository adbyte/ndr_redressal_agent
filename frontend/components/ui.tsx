import type { ReactNode } from "react";
import type { MetricMeta, RangeInfo } from "@/lib/types";

export function reasonLabel(value: string): string {
  return value
    .replaceAll("_", " ")
    .toLowerCase()
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined) return "N/A";
  return value.toLocaleString("en-IN");
}

export function formatCurrency(value: number | null | undefined): string {
  if (value === null || value === undefined) return "N/A";
  return `₹${value.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

export function formatAge(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  if (seconds < 86400) return `${(seconds / 3600).toFixed(1)}h`;
  return `${(seconds / 86400).toFixed(1)}d`;
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "N/A";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  return `${(seconds / 3600).toFixed(1)}h`;
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
}

export function prettyKey(value: string): string {
  return value.replaceAll(".", " ").replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function StatusPill({ value }: { value: string }) {
  const normalized = (value || "unknown").toLowerCase().replaceAll(" ", "_");
  return <span className={`status-pill status-${normalized.replaceAll("_", "-")}`}>{value.replaceAll("_", " ")}</span>;
}

export function MetricBadge({ status }: { status: MetricMeta["status"] | string }) {
  return <span className={`metric-badge metric-${status}`}>{status}</span>;
}

export function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined) return "N/A";
  return `${value.toLocaleString("en-IN", { maximumFractionDigits: 1 })}%`;
}

export function Panel({
  title,
  subtitle,
  actions,
  children,
  className = "",
}: {
  title: string;
  subtitle?: string;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`panel ${className}`}>
      <div className="panel-head">
        <div>
          <h2>{title}</h2>
          {subtitle && <p>{subtitle}</p>}
        </div>
        {actions}
      </div>
      {children}
    </section>
  );
}

export function MetricCard({
  label,
  value,
  meta,
  note,
  accent = false,
}: {
  label: string;
  value: string;
  meta?: MetricMeta;
  note?: string;
  accent?: boolean;
}) {
  return (
    <article className={`metric-card ${accent ? "metric-accent" : ""}`}>
      <div className="metric-top">
        <span>{label}</span>
        {meta && <MetricBadge status={meta.status} />}
      </div>
      <strong>{value}</strong>
      {note && <small className="metric-note">{note}</small>}
      {meta && <p className="metric-definition">{meta.definition}</p>}
      <span className="metric-range">Range: {meta?.time_range ?? "—"}</span>
    </article>
  );
}

export function RangePicker({
  rangeKey,
  setRangeKey,
  dateFrom,
  setDateFrom,
  dateTo,
  setDateTo,
  range,
}: {
  rangeKey: string;
  setRangeKey: (value: string) => void;
  dateFrom: string;
  setDateFrom: (value: string) => void;
  dateTo: string;
  setDateTo: (value: string) => void;
  range?: RangeInfo;
}) {
  return (
    <div className="range-picker">
      <label>
        Time range
        <select value={rangeKey} onChange={(event) => setRangeKey(event.target.value)}>
          <option value="24h">Last 24 hours</option>
          <option value="7d">Last 7 days</option>
          <option value="30d">Last 30 days</option>
          <option value="all">All time</option>
          <option value="custom">Custom dates</option>
        </select>
      </label>
      {rangeKey === "custom" && (
        <>
          <label>
            From
            <input type="date" value={dateFrom} onChange={(event) => setDateFrom(event.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={dateTo} onChange={(event) => setDateTo(event.target.value)} />
          </label>
        </>
      )}
      {range && <span className="range-caption">{range.label} · UTC</span>}
    </div>
  );
}

export function BarList({
  items,
  emptyText = "No data in this range.",
  valueFormatter = (value: number) => value.toLocaleString("en-IN"),
}: {
  items: Array<{ label: string; value: number; detail?: string; secondary?: string }>;
  emptyText?: string;
  valueFormatter?: (value: number) => string;
}) {
  const max = Math.max(...items.map((item) => item.value), 1);
  if (!items.length) return <div className="empty-state">{emptyText}</div>;
  return (
    <div className="bar-list">
      {items.map((item) => (
        <div className="bar-row" key={item.label}>
          <div className="bar-row-head">
            <span>{item.label}</span>
            <strong>{valueFormatter(item.value)}</strong>
          </div>
          <div className="bar-track">
            <div className="bar-fill" style={{ width: `${Math.max((item.value / max) * 100, item.value ? 2 : 0)}%` }} />
          </div>
          {(item.detail || item.secondary) && (
            <small>
              {item.detail}
              {item.detail && item.secondary ? " · " : ""}
              {item.secondary}
            </small>
          )}
        </div>
      ))}
    </div>
  );
}

export function FunnelBars({ stages }: { stages: Array<{ stage: string; value: number }> }) {
  const max = Math.max(...stages.map((stage) => stage.value), 1);
  return (
    <div className="funnel">
      {stages.map((stage, index) => (
        <div className="funnel-row" key={stage.stage}>
          <span className="funnel-index">{index + 1}</span>
          <div className="funnel-main">
            <div className="bar-row-head">
              <span>{stage.stage}</span>
              <strong>{stage.value.toLocaleString("en-IN")}</strong>
            </div>
            <div className="bar-track">
              <div className="bar-fill funnel-fill" style={{ width: `${Math.max((stage.value / max) * 100, stage.value ? 2 : 0)}%` }} />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

export function VolumeColumns({ points }: { points: Array<{ date: string; total: number; open: number }> }) {
  if (!points.length) return <div className="empty-state">No NDR volume recorded in this range.</div>;
  const max = Math.max(...points.map((point) => point.total), 1);
  return (
    <div className="columns-wrap">
      <div className="columns">
        {points.slice(-14).map((point) => (
          <div className="column-item" key={point.date} title={`${point.date}: ${point.total} total, ${point.open} open`}>
            <div className="column-stack">
              <div className="column-total" style={{ height: `${Math.max((point.total / max) * 100, point.total ? 4 : 0)}%` }}>
                <div className="column-open" style={{ height: `${point.total ? (point.open / point.total) * 100 : 0}%` }} />
              </div>
            </div>
            <span>{point.date.slice(5)}</span>
          </div>
        ))}
      </div>
      <div className="chart-legend">
        <span><i className="legend-open" /> Open</span>
        <span><i className="legend-total" /> Total</span>
      </div>
    </div>
  );
}

export function InlineNotice({
  tone = "info",
  children,
}: {
  tone?: "info" | "warn" | "danger" | "success";
  children: ReactNode;
}) {
  return <div className={`inline-notice notice-${tone}`}>{children}</div>;
}

export function LoadingBlock({ label = "Loading live backend data…" }: { label?: string }) {
  return <div className="loading-block">{label}</div>;
}

export function ErrorBlock({ message }: { message: string }) {
  return <div className="alert" role="alert">{message}</div>;
}

export function JsonBlock({ value }: { value: unknown }) {
  return <pre className="json-block">{JSON.stringify(value, null, 2)}</pre>;
}

export function DetailList({ items }: { items: Array<[string, ReactNode]> }) {
  return (
    <dl className="detail-list">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

export function decisionSummary(detail: Record<string, unknown>): string {
  const labels = Object.entries(detail)
    .filter(([, value]) => value != null && typeof value !== "object" && value !== "unknown")
    .map(([key, value]) => {
      if (key === "version") return "Proposal #" + String(value);
      if (key === "latency_ms") return String(value) + " ms";
      return prettyKey(key) + " " + String(value).replaceAll("_", " ");
    });
  const model = detail.llm;
  if (model && typeof model === "object") {
    const { confidence, outcome, model: name } = model as Record<string, unknown>;
    if (typeof name === "string") labels.push(name);
    if (typeof confidence === "number") labels.push(Math.round(confidence * 100) + "% confidence");
    if (typeof outcome === "string") labels.push(prettyKey(outcome));
  }
  return labels.join(" · ");
}
