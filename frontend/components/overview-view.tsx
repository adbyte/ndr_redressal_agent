"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { apiRequest, rangeQuery } from "@/lib/api";
import type { Outcomes, Overview, Reasons } from "@/lib/types";
import {
  BarList,
  ErrorBlock,
  FunnelBars,
  InlineNotice,
  LoadingBlock,
  MetricCard,
  Panel,
  RangePicker,
  VolumeColumns,
  formatCurrency,
  formatDuration,
  formatNumber,
  formatPercent,
  reasonLabel,
} from "@/components/ui";

export default function OverviewView({
  token,
  onOpenQueue,
  onOpenAnalytics,
}: {
  token: string;
  onOpenQueue: (needsHuman: boolean) => void;
  onOpenAnalytics: () => void;
}) {
  const [rangeKey, setRangeKey] = useState("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [overview, setOverview] = useState<Overview | null>(null);
  const [reasons, setReasons] = useState<Reasons | null>(null);
  const [outcomes, setOutcomes] = useState<Outcomes | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const query = useMemo(() => rangeQuery(rangeKey, dateFrom, dateTo), [rangeKey, dateFrom, dateTo]);

  const load = useCallback(
    async (quiet = false) => {
      if (!quiet) setLoading(true);
      setRefreshing(true);
      try {
        const [nextOverview, nextReasons, nextOutcomes] = await Promise.all([
          apiRequest<Overview>(`/api/v1/analytics/overview?${query}`, {}, token),
          apiRequest<Reasons>(`/api/v1/analytics/reasons?${query}`, {}, token),
          apiRequest<Outcomes>(`/api/v1/analytics/outcomes?${query}`, {}, token),
        ]);
        setOverview(nextOverview);
        setReasons(nextReasons);
        setOutcomes(nextOutcomes);
        setError("");
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "Could not load the overview");
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [query, token],
  );

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(true), 20000);
    return () => window.clearInterval(timer);
  }, [load]);

  if (loading && !overview) return <LoadingBlock label="Loading overview analytics…" />;
  if (!overview) {
    return (
      <div className="view-stack">
        {error && <ErrorBlock message={error} />}
      </div>
    );
  }

  const meta = overview.metric_metadata ?? {};
  const cost = overview.cost;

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
        <strong>Channel disclosure:</strong> {overview.channel_note} Evaluator and web simulator traffic is
        included and labelled separately from live provider messaging.
      </InlineNotice>

      <section className="metrics-grid">
        <MetricCard
          label="Open NDRs"
          value={formatNumber(overview.total_open_ndrs)}
          meta={meta.total_open_ndrs}
          note={`${formatNumber(overview.total_ndrs)} NDRs created in range`}
        />
        <MetricCard
          label="Contacted"
          value={formatNumber(overview.contacted)}
          meta={meta.contacted}
          note={`${formatNumber(overview.responded)} customer responses`}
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
          note={`${formatPercent(overview.rescued_percent)} of contacted conversations`}
          accent
        />
        <MetricCard
          label="Completed recovery actions"
          value={formatNumber(overview.recovery_actions_completed)}
          meta={meta.recovery_actions_completed}
          note="Timeline-verified TMS write-backs"
        />
        <MetricCard
          label="Median time to resolve"
          value={formatDuration(overview.median_time_to_resolve_seconds)}
          meta={meta.median_time_to_resolve_seconds}
        />
        <MetricCard
          label="Human handoffs"
          value={formatNumber(overview.human_handoffs)}
          meta={meta.human_handoffs}
          note={`${formatNumber(overview.pending_human)} awaiting ops now`}
        />
        <MetricCard
          label="Opt-outs"
          value={formatNumber(overview.opt_out_count)}
          meta={meta.opt_out_count}
          note="STOP is honored before any write"
        />
        <MetricCard
          label="Re-attempt success"
          value={formatPercent(overview.reattempt_success_percent)}
          meta={meta.reattempt_success_percent}
          note="Requires delivery completion events; scheduling is not proof of delivery"
        />
        <MetricCard
          label="Cost / verified rescue"
          value={formatCurrency(overview.cost_per_verified_rescue_inr)}
          meta={meta.cost_per_verified_rescue_inr}
          note={
            cost
              ? `${cost.configured_components}/${cost.total_component_count} cost components configured`
              : undefined
          }
        />
      </section>

      <div className="split-grid">
        <Panel
          title="Recovery funnel"
          subtitle="Ingestion → verified rescue for the selected range"
          actions={
            <button className="quiet compact" onClick={() => onOpenQueue(false)}>
              View queue →
            </button>
          }
        >
          {outcomes ? (
            <FunnelBars stages={outcomes.funnel} />
          ) : (
            <div className="empty-state">Funnel data is unavailable.</div>
          )}
        </Panel>

        <Panel title="NDR volume" subtitle="Created per UTC day (last 14 days in range)">
          {outcomes ? <VolumeColumns points={outcomes.volume_over_time} /> : null}
        </Panel>

        <Panel
          title="NDR reasons"
          subtitle="Share of NDRs created in range"
          actions={
            <button className="quiet compact" onClick={onOpenAnalytics}>
              Full analytics →
            </button>
          }
        >
          <BarList
            items={(reasons?.reasons ?? []).map((row) => ({
              label: reasonLabel(row.reason_code),
              value: row.count,
              detail: `${formatNumber(row.open_count)} open`,
              secondary: `${formatNumber(row.verified_rescued)} verified rescued`,
            }))}
          />
        </Panel>

        <Panel title="Cost snapshot" subtitle="Configured estimates only — never invented provider pricing">
          <div className="cost-snapshot">
            <div>
              <span className="kpi-label">Total estimated cost</span>
              <strong>{formatCurrency(cost?.total_cost_inr ?? null)}</strong>
              <span className="kpi-note">Status: {cost?.status ?? "unavailable"}</span>
            </div>
            <div>
              <span className="kpi-label">Cost per verified rescue</span>
              <strong>{formatCurrency(overview.cost_per_verified_rescue_inr)}</strong>
              <span className="kpi-note">
                {cost?.benchmark
                  ? `₹${cost.benchmark.amount_inr} review trigger (${cost.benchmark.is_review_benchmark ? "not a guarantee" : ""})`
                  : "Review benchmark only"}
              </span>
            </div>
            <div>
              <span className="kpi-label">Failed / unknown actions</span>
              <strong>
                {formatNumber(overview.failed_actions)} / {formatNumber(overview.unknown_actions)}
              </strong>
              <span className="kpi-note">Failed or ambiguous TMS writes are surfaced for ops review.</span>
            </div>
          </div>
          {cost?.note && <p className="fine-print">{cost.note}</p>}
        </Panel>
      </div>
    </div>
  );
}
