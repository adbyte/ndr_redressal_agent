"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { apiRequest, rangeQuery } from "@/lib/api";
import type { CostSummary, Outcomes, Overview, Reasons } from "@/lib/types";
import {
  BarList,
  ErrorBlock,
  FunnelBars,
  InlineNotice,
  LoadingBlock,
  MetricBadge,
  MetricCard,
  Panel,
  RangePicker,
  StatusPill,
  VolumeColumns,
  formatCurrency,
  formatDuration,
  formatNumber,
  formatPercent,
  prettyKey,
  reasonLabel,
} from "@/components/ui";

export default function AnalyticsView({ token }: { token: string }) {
  const [rangeKey, setRangeKey] = useState("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [overview, setOverview] = useState<Overview | null>(null);
  const [reasons, setReasons] = useState<Reasons | null>(null);
  const [outcomes, setOutcomes] = useState<Outcomes | null>(null);
  const [costs, setCosts] = useState<CostSummary | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const query = useMemo(() => rangeQuery(rangeKey, dateFrom, dateTo), [rangeKey, dateFrom, dateTo]);

  const load = useCallback(
    async (quiet = false) => {
      if (!quiet) setLoading(true);
      setRefreshing(true);
      try {
        const [nextOverview, nextReasons, nextOutcomes, nextCosts] = await Promise.all([
          apiRequest<Overview>(`/api/v1/analytics/overview?${query}`, {}, token),
          apiRequest<Reasons>(`/api/v1/analytics/reasons?${query}`, {}, token),
          apiRequest<Outcomes>(`/api/v1/analytics/outcomes?${query}`, {}, token),
          apiRequest<CostSummary>(`/api/v1/analytics/costs?${query}`, {}, token),
        ]);
        setOverview(nextOverview);
        setReasons(nextReasons);
        setOutcomes(nextOutcomes);
        setCosts(nextCosts);
        setError("");
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "Could not load analytics");
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [query, token],
  );

  useEffect(() => {
    void load();
  }, [load]);

  if (loading && !overview) return <LoadingBlock label="Loading analytics…" />;
  if (!overview) {
    return <div className="view-stack">{error && <ErrorBlock message={error} />}</div>;
  }

  const meta = overview.metric_metadata ?? {};
  const cost = costs ?? overview.cost;
  const reasonMax = Math.max(...(reasons?.reasons ?? []).map((row) => row.count), 1);
  const trendRows = outcomes?.failure_and_handoff_trends ?? [];

  return (
    <div className="view-stack">
      <div className="toolbar">
        <RangePicker
          rangeKey={rangeKey}
          setRangeKey={setRangeKey}
          dateFrom={dateFrom}
          setDateFrom={setDateFrom}
          dateTo={dateTo}
          setDateTo={setDateTo}
          range={overview.range}
        />
        <button className="secondary" onClick={() => void load(true)} disabled={refreshing}>
          {refreshing ? "Refreshing…" : "Refresh"}
        </button>
      </div>

      {error && <ErrorBlock message={error} />}
      <InlineNotice tone="warn">
        <strong>Metric status:</strong> <MetricBadge status="actual" /> means observed in the database,{" "}
        <MetricBadge status="estimated" /> means derived from configured assumptions, and{" "}
        <MetricBadge status="unavailable" /> means there is not enough data or configuration. {overview.channel_note}
      </InlineNotice>

      <section className="metrics-grid">
        <MetricCard
          label="Contacted conversations"
          value={formatNumber(overview.contacted)}
          meta={meta.contacted}
          note={`${formatNumber(overview.total_ndrs)} NDRs in range`}
        />
        <MetricCard
          label="Customer response rate"
          value={formatPercent(overview.customer_response_rate)}
          meta={meta.customer_response_rate}
        />
        <MetricCard
          label="Verified rescued"
          value={formatNumber(overview.verified_rescued)}
          meta={meta.verified_rescued}
          note={`${formatPercent(overview.rescued_percent)} of contacted`}
          accent
        />
        <MetricCard
          label="Completed actions"
          value={formatNumber(overview.recovery_actions_completed)}
          meta={meta.recovery_actions_completed}
          note={`${formatNumber(overview.failed_actions)} failed · ${formatNumber(overview.unknown_actions)} unknown`}
        />
        <MetricCard
          label="Median resolution"
          value={formatDuration(overview.median_time_to_resolve_seconds)}
          meta={meta.median_time_to_resolve_seconds}
        />
        <MetricCard
          label="Human handoffs"
          value={formatNumber(overview.human_handoffs)}
          meta={meta.human_handoffs}
          note={`${formatNumber(overview.pending_human)} pending review`}
        />
        <MetricCard
          label="Opt-outs"
          value={formatNumber(overview.opt_out_count)}
          meta={meta.opt_out_count}
        />
        <MetricCard
          label="Re-attempt success"
          value={formatPercent(overview.reattempt_success_percent)}
          meta={meta.reattempt_success_percent}
        />
      </section>

      <div className="split-grid">
        <Panel title="Recovery funnel" subtitle={overview.range.label}>
          {outcomes ? <FunnelBars stages={outcomes.funnel} /> : <div className="empty-state">No data.</div>}
          {outcomes?.definitions.funnel && <p className="fine-print">{outcomes.definitions.funnel}</p>}
        </Panel>
        <Panel title="NDR volume over time" subtitle="UTC calendar days (up to 30 in range)">
          {outcomes ? <VolumeColumns points={outcomes.volume_over_time} /> : null}
          {outcomes?.definitions.volume_over_time && (
            <p className="fine-print">{outcomes.definitions.volume_over_time}</p>
          )}
        </Panel>
      </div>

      <Panel title="NDR reason distribution" subtitle="Created shipments by reason code">
        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>Reason</th>
                <th>NDRs</th>
                <th>Share</th>
                <th>Share bar</th>
                <th>Still open</th>
                <th>Verified rescued</th>
              </tr>
            </thead>
            <tbody>
              {(reasons?.reasons ?? []).map((row) => (
                <tr key={row.reason_code}>
                  <td><strong>{reasonLabel(row.reason_code)}</strong></td>
                  <td>{formatNumber(row.count)}</td>
                  <td>{formatPercent(row.share_percent)}</td>
                  <td className="bar-cell">
                    <div className="bar-track">
                      <div className="bar-fill" style={{ width: `${(row.count / reasonMax) * 100}%` }} />
                    </div>
                  </td>
                  <td>{formatNumber(row.open_count)}</td>
                  <td>{formatNumber(row.verified_rescued)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!reasons?.reasons.length && <div className="empty-state">No NDRs in this range.</div>}
        </div>
      </Panel>

      <div className="split-grid">
        <Panel
          title="Outcomes by language"
          subtitle={outcomes?.definitions.by_language ?? "Grouped by customer language"}
        >
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Language</th>
                  <th>Contacted</th>
                  <th>Responded</th>
                  <th>Resolved</th>
                  <th>Verified rescued</th>
                  <th>Response rate</th>
                  <th>Rescue rate</th>
                </tr>
              </thead>
              <tbody>
                {(outcomes?.by_language ?? []).map((row) => (
                  <tr key={row.language}>
                    <td><strong>{row.language.toUpperCase()}</strong></td>
                    <td>{formatNumber(row.contacted)}</td>
                    <td>{formatNumber(row.responded)}</td>
                    <td>{formatNumber(row.resolved)}</td>
                    <td>{formatNumber(row.verified_rescued)}</td>
                    <td>{formatPercent(row.response_rate_percent)}</td>
                    <td>{formatPercent(row.rescue_rate_percent)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!outcomes?.by_language.length && <div className="empty-state">No conversations in this range.</div>}
          </div>
        </Panel>

        <Panel title="Action outcomes" subtitle="Confirmed TMS writes grouped by action and status">
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Action</th>
                  <th>Status</th>
                  <th>Count</th>
                </tr>
              </thead>
              <tbody>
                {(outcomes?.action_outcomes ?? []).map((row) => (
                  <tr key={`${row.action_type}-${row.status}`}>
                    <td>{row.label}</td>
                    <td><StatusPill value={row.status} /></td>
                    <td>{formatNumber(row.count)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!outcomes?.action_outcomes.length && <div className="empty-state">No actions in this range.</div>}
          </div>
        </Panel>
      </div>

      <Panel
        title="Failure and handoff trends"
        subtitle={outcomes?.definitions.failure_and_handoff_trends ?? "UTC daily counts"}
      >
        <BarList
          items={trendRows.slice(-12).map((row) => {
            const parts = Object.entries(row)
              .filter(([key, value]) => key !== "date" && key !== "total" && typeof value === "number" && value > 0)
              .map(([key, value]) => `${prettyKey(key)}: ${value}`);
            return {
              label: String(row.date),
              value: Number(row.total),
              detail: parts.join(" · ") || "No events",
            };
          })}
          emptyText="No failure or handoff events in this range."
        />
      </Panel>

      <Panel
        title="Cost model"
        subtitle="Estimated only from configured rates and explicit assumptions"
        actions={<MetricBadge status={cost.status} />}
      >
        <div className="cost-cards">
          <div className="cost-card">
            <span className="kpi-label">Total estimated cost</span>
            <strong>{formatCurrency(cost.total_cost_inr)}</strong>
            <small>
              {cost.configured_components} of {cost.total_component_count} components configured
            </small>
          </div>
          <div className="cost-card">
            <span className="kpi-label">Cost per verified rescue</span>
            <strong>{formatCurrency(cost.cost_per_verified_rescue_inr)}</strong>
            <small>
              {formatNumber(cost.verified_rescued)} verified rescued · status {cost.cost_per_verified_rescue_status}
            </small>
          </div>
          <div className="cost-card">
            <span className="kpi-label">Review benchmark</span>
            <strong>{formatCurrency(cost.benchmark.amount_inr)}</strong>
            <small>{cost.benchmark.note}</small>
          </div>
        </div>
        <p className="fine-print">{cost.note}</p>
        <p className="fine-print"><strong>Formula:</strong> {cost.formula}</p>

        <div className="table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>Component</th>
                <th>Rate (₹)</th>
                <th>Unit</th>
                <th>Quantity</th>
                <th>Basis</th>
                <th>Assumption</th>
                <th>Cost (₹)</th>
              </tr>
            </thead>
            <tbody>
              {cost.components.map((component) => (
                <tr key={component.key}>
                  <td><strong>{component.label}</strong></td>
                  <td>{component.rate_inr === null ? <MetricBadge status="unavailable" /> : formatCurrency(component.rate_inr)}</td>
                  <td>{component.unit}</td>
                  <td>{formatNumber(component.quantity)}</td>
                  <td>{component.basis}</td>
                  <td className="wrapping-cell">{component.assumption}</td>
                  <td>{component.cost_inr === null ? "Not configured" : formatCurrency(component.cost_inr)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {cost.benchmark.is_review_benchmark && (
          <InlineNotice tone="info">
            The ₹{cost.benchmark.amount_inr} finance benchmark is a review trigger only — it is not a guaranteed
            cost, savings claim, or product promise.
          </InlineNotice>
        )}
      </Panel>

      <Panel title="Metric definitions" subtitle="Every metric carries its definition in the API response">
        <dl className="definition-grid">
          {Object.entries(overview.definitions ?? {}).map(([key, definition]) => (
            <div key={key}>
              <dt>{prettyKey(key)}</dt>
              <dd>{definition}</dd>
            </div>
          ))}
        </dl>
      </Panel>
    </div>
  );
}
