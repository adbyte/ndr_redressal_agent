"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { OpsConfig, TmsHealth } from "@/lib/types";
import BrandPolicies from "@/components/brand-policies";
import {
  DetailList,
  ErrorBlock,
  InlineNotice,
  LoadingBlock,
  Panel,
  StatusPill,
  formatDateTime,
  formatNumber,
  prettyKey,
} from "@/components/ui";

export default function SettingsView({ token }: { token: string }) {
  const [health, setHealth] = useState<TmsHealth | null>(null);
  const [config, setConfig] = useState<OpsConfig | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [syncing, setSyncing] = useState(false);

  const load = useCallback(
    async (quiet = false) => {
      if (!quiet) setLoading(true);
      setBusy(true);
      try {
        const [nextHealth, nextConfig] = await Promise.all([
          apiRequest<TmsHealth>("/api/v1/integrations/tms/health", {}, token),
          apiRequest<OpsConfig>("/api/ops/config", {}, token),
        ]);
        setHealth(nextHealth);
        setConfig(nextConfig);
        setError("");
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "Could not load settings");
      } finally {
        setLoading(false);
        setBusy(false);
      }
    },
    [token],
  );

  useEffect(() => {
    void load();
  }, [load]);

  async function syncTms() {
    setSyncing(true);
    setError("");
    setNotice("");
    try {
      const result = await apiRequest<Record<string, number>>("/api/ops/sync", { method: "POST" }, token);
      setNotice(
        `TMS sync complete: ${formatNumber(result.new_shipments ?? 0)} new shipments, ${formatNumber(result.new_conversations ?? 0)} conversations started, ${formatNumber(result.fetched ?? 0)} records fetched.`,
      );
      await load(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "TMS sync failed");
    } finally {
      setSyncing(false);
    }
  }

  if (loading && !health) return <LoadingBlock label="Loading integrations and settings…" />;

  const counters = health?.runtime_metrics?.counters ?? {};
  const labeled = health?.runtime_metrics?.labeled ?? {};
  const costRates = config?.cost_rates ?? {};

  return (
    <div className="view-stack">
      {error && <ErrorBlock message={error} />}
      {notice && <InlineNotice tone="success">{notice}</InlineNotice>}

      <div className="toolbar">
        <div>
          <p className="muted">Secrets are never returned by these endpoints. Only configuration presence and health state are shown.</p>
        </div>
        <div className="button-row">
          <button className="secondary" onClick={() => void load(true)} disabled={busy}>
            {busy ? "Refreshing…" : "Refresh"}
          </button>
          <button className="primary" onClick={() => void syncTms()} disabled={syncing || !health?.configured}>
            {syncing ? "Syncing TMS…" : "Sync NDRs from TMS"}
          </button>
        </div>
      </div>

      <BrandPolicies token={token} brands={config?.brands ?? []} />

      {!health ? (
        <div className="empty-state">Integration health is unavailable.</div>
      ) : (
        <>
          <div className="split-grid">
            <Panel
              title="TMS integration health"
              subtitle={`Base URL: ${health.base_url}`}
              actions={<StatusPill value={health.status} />}
            >
              <DetailList
                items={[
                  ["Status", health.status],
                  ["TMS API key configured", health.configured ? "Yes" : "No"],
                  ["Encryption key configured", health.encryption_configured ? "Yes" : "No"],
                  ["Webhook secret configured", health.webhook_secret_configured ? "Yes" : "No"],
                  ["Rate limit", `${health.rate_limit_per_minute} requests / minute`],
                  ["Max retries", String(health.max_retries)],
                  ["Timeout", `${health.timeout_seconds}s`],
                  ["Last success", formatDateTime(health.last_success_at)],
                  ["Last attempt", formatDateTime(health.last_attempt_at)],
                  ["Last error", health.last_error || "None"],
                  ["Checked at", formatDateTime(health.checked_at)],
                ]}
              />
              {health.status !== "healthy" && (
                <InlineNotice tone="warn">
                  TMS sync health is <strong>{health.status}</strong>. Last error code:{" "}
                  <code>{health.last_error || "none recorded"}</code>. Check credentials and sandbox availability
                  before retrying writes.
                </InlineNotice>
              )}
              {Object.keys(health.detail ?? {}).length > 0 && (
                <div className="code-panel">
                  <span className="code-label">Last sync detail</span>
                  <pre className="json-block">{JSON.stringify(health.detail, null, 2)}</pre>
                </div>
              )}
            </Panel>

            <Panel title="Runtime environment" subtitle="Non-secret deployment settings">
              <DetailList
                items={[
                  ["Environment", config?.environment ?? "—"],
                  ["TMS base URL", config?.tms_base_url ?? "—"],
                  ["Channel mode", config?.channel_mode ?? "—"],
                  ["LLM interpreter mode", config?.llm?.mode ?? "deterministic"],
                  ["Local interpreter configured", config?.llm?.local_configured ? `Yes (${config.llm.local_model})` : "No"],
                  ["Hosted interpreter configured", config?.llm?.hosted_configured ? `Yes (${config.llm.hosted_model})` : "No"],
                  ["LLM confidence threshold", config?.llm ? String(config.llm.min_confidence) : "—"],
                  ["LLM PII boundary", config?.llm?.pii_boundary ?? "Deterministic rules only"],
                  ["Evaluator API enabled", config?.eval_enabled ? "Yes" : "No"],
                  ["TMS write actions", (config?.actions ?? []).join(", ") || "—"],
                  ["Supported reasons", (config?.reasons ?? []).join(", ") || "—"],
                  ["Supported languages", (config?.languages ?? []).join(", ") || "—"],
                  ["Shipment statuses", (config?.statuses ?? []).join(", ") || "—"],
                  ["Conversation statuses", (config?.conversation_statuses ?? []).join(", ") || "—"],
                  ["Action statuses", (config?.action_statuses ?? []).join(", ") || "—"],
                ]}
              />
              <InlineNotice tone="warn">
                <strong>Channel disclosure:</strong> Customer chat and evaluator traffic run through the simulator
                channel. No WhatsApp or SMS provider is configured; outbound messages are stored locally and
                labelled as simulator traffic.
              </InlineNotice>
            </Panel>
          </div>

          <div className="split-grid">
            <Panel title="Configured cost rates" subtitle="Used only for estimated cost reporting; missing rates show N/A">
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Rate key</th>
                      <th>Value</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(costRates).map(([key, value]) => (
                      <tr key={key}>
                        <td>{prettyKey(key)}</td>
                        <td>{value === null || value === undefined ? "—" : `₹${value}`}</td>
                        <td>{value === null || value === undefined ? "Not configured" : "Configured"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="fine-print">
                Cost per verified rescue stays unavailable until at least one component rate is configured and at
                least one verified rescue exists. The ₹10 review benchmark is not a guarantee.
              </p>
            </Panel>

            <Panel title="Runtime metrics" subtitle="In-process counters since backend start; reset on restart">
              <div className="metrics-table-wrap">
                <table className="data-table compact-table">
                  <thead>
                    <tr>
                      <th>Counter</th>
                      <th>Value</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(counters).map(([key, value]) => (
                      <tr key={key}>
                        <td>{prettyKey(key)}</td>
                        <td>{formatNumber(value)}</td>
                      </tr>
                    ))}
                    {!Object.keys(counters).length && (
                      <tr>
                        <td colSpan={2}>No counters recorded yet.</td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
              {Object.keys(labeled).length > 0 && (
                <div className="labeled-metrics">
                  {Object.entries(labeled).map(([metric, values]) => (
                    <div key={metric} className="labeled-group">
                      <h4>{prettyKey(metric)}</h4>
                      <div className="chip-list">
                        {Object.entries(values).map(([label, value]) => (
                          <span className="metric-chip" key={`${metric}-${label}`}>
                            {label}: <strong>{formatNumber(value)}</strong>
                          </span>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          </div>
        </>
      )}

      <Panel title="Guardrails enforced by the workflow" subtitle="Pilot safety contract">
        <div className="guardrail-grid">
          <div><strong>STOP takes precedence</strong><p>English, Hindi, Hinglish and Tamil opt-out phrases permanently suppress the customer before any write; local suppression persists even if the TMS opt-out fails.</p></div>
          <div><strong>One reminder maximum</strong><p>A persistent counter prevents duplicate reminders; any customer reply cancels the scheduled reminder.</p></div>
          <div><strong>Confirmation before writes</strong><p>Every TMS write requires an explicit customer confirmation and is recorded with an idempotency key.</p></div>
          <div><strong>No forbidden promises</strong><p>The assistant never promises refunds, discounts or free delivery, and refuses to guess pincode serviceability.</p></div>
          <div><strong>Serviceability and slot checks</strong><p>Address updates verify pincodes with TMS first; re-attempts allow today through +3 days IST, exclude Sundays, and only use morning/afternoon/evening slots.</p></div>
          <div><strong>No fake success</strong><p>Writes are verified against the shipment timeline. Timeouts and unknown results become human-review cases instead of claimed successes.</p></div>
        </div>
      </Panel>
    </div>
  );
}
