"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { ActionPage, ActionSummary, OpsConfig } from "@/lib/types";
import {
  DetailList,
  ErrorBlock,
  InlineNotice,
  JsonBlock,
  LoadingBlock,
  Panel,
  StatusPill,
  formatDateTime,
  formatNumber,
  prettyKey,
  reasonLabel,
} from "@/components/ui";

export default function LedgerView({
  token,
  presetAwb = null,
}: {
  token: string;
  presetAwb?: string | null;
}) {
  const [config, setConfig] = useState<OpsConfig | null>(null);
  const [statusFilter, setStatusFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [awbInput, setAwbInput] = useState(presetAwb ?? "");
  const [awbFilter, setAwbFilter] = useState(presetAwb ?? "");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<ActionPage | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [selected, setSelected] = useState<ActionSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(0);

  useEffect(() => {
    if (presetAwb) {
      setAwbInput(presetAwb);
      setAwbFilter(presetAwb);
      setPage(1);
    }
  }, [presetAwb]);

  useEffect(() => {
    let active = true;
    apiRequest<OpsConfig>("/api/ops/config", {}, token)
      .then((next) => {
        if (active) setConfig(next);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [token]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setAwbFilter(awbInput.trim());
      setPage(1);
    }, 350);
    return () => window.clearTimeout(timer);
  }, [awbInput]);

  const load = useCallback(
    async (quiet = false) => {
      if (!quiet) setLoading(true);
      try {
        const query = new URLSearchParams();
        query.set("page", String(page));
        query.set("per_page", "40");
        if (statusFilter) query.set("status", statusFilter);
        if (typeFilter) query.set("action_type", typeFilter);
        if (awbFilter) query.set("awb", awbFilter);
        const next = await apiRequest<ActionPage>(`/api/v1/actions?${query}`, {}, token);
        setData(next);
        setSelectedId((current) => {
          if (current !== null) return current;
          return next.items[0]?.id ?? null;
        });
        setError("");
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "Could not load the action ledger");
      } finally {
        setLoading(false);
      }
    },
    [awbFilter, page, statusFilter, token, typeFilter],
  );

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(true), 10000);
    return () => window.clearInterval(timer);
  }, [load]);

  useEffect(() => {
    if (selectedId === null) {
      setSelected(null);
      return;
    }
    let active = true;
    apiRequest<ActionSummary>(`/api/v1/actions/${selectedId}`, {}, token)
      .then((next) => {
        if (active) setSelected(next);
      })
      .catch((cause) => {
        if (active) setError(cause instanceof Error ? cause.message : "Could not load action detail");
      });
    return () => {
      active = false;
    };
  }, [selectedId, token, refreshNonce]);

  async function reconcile(id: number) {
    setBusy(true);
    setNotice("");
    try {
      const result = await apiRequest<{ reconciled: boolean; action: ActionSummary }>(
        `/api/v1/actions/${id}/reconcile`,
        { method: "POST" },
        token,
      );
      setSelected(result.action);
      setNotice(
        result.reconciled
          ? "Action reconciled against the TMS shipment timeline."
          : "No matching timeline event found yet; the action stays pending review.",
      );
      setRefreshNonce((value) => value + 1);
      await load(true);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not reconcile action");
    } finally {
      setBusy(false);
    }
  }

  const items = data?.items ?? [];

  return (
    <div className="view-stack">
      <Panel
        title="Action ledger"
        subtitle="Every TMS write intent, response, idempotency key and reconciliation state"
        actions={
          <button className="secondary compact" onClick={() => { setRefreshNonce((value) => value + 1); void load(true); }}>
            Refresh
          </button>
        }
      >
        <div className="filter-grid compact-grid">
          <label className="field">
            <span>Status</span>
            <select value={statusFilter} onChange={(event) => { setStatusFilter(event.target.value); setPage(1); }}>
              <option value="">All statuses</option>
              {(config?.action_statuses ?? ["pending", "completed", "failed", "rejected", "unknown"]).map((item) => (
                <option key={item} value={item}>{prettyKey(item)}</option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Action type</span>
            <select value={typeFilter} onChange={(event) => { setTypeFilter(event.target.value); setPage(1); }}>
              <option value="">All actions</option>
              {(config?.actions ?? ["reattempt", "address_update", "prepaid", "rto", "opt_out"]).map((item) => (
                <option key={item} value={item}>{reasonLabel(item)}</option>
              ))}
            </select>
          </label>
          <label className="field field-wide">
            <span>Exact AWB</span>
            <input type="search" value={awbInput} onChange={(event) => setAwbInput(event.target.value)} placeholder="Full AWB" />
          </label>
        </div>
        <p className="fine-print">
          Payloads and responses are redacted server-side before display: address lines, pincodes, phone numbers,
          payment links and secrets are never shown. Idempotency keys are masked.
        </p>
      </Panel>

      {error && <ErrorBlock message={error} />}
      {notice && <InlineNotice tone="info">{notice}</InlineNotice>}

      {loading && !data ? (
        <LoadingBlock label="Loading action ledger…" />
      ) : (
        <div className="master-detail">
          <section className="panel table-panel">
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>AWB</th>
                    <th>Action</th>
                    <th>Status</th>
                    <th>TMS response</th>
                    <th>Reconciliation</th>
                    <th>Idempotency key</th>
                    <th>Created</th>
                    <th>Completed</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((action) => (
                    <tr
                      key={action.id}
                      className={`clickable-row ${selectedId === action.id ? "selected-row" : ""}`}
                      onClick={() => { setSelectedId(action.id); setNotice(""); }}
                    >
                      <td>{action.id}</td>
                      <td className="mono">{action.awb}</td>
                      <td>{reasonLabel(action.action_type)}</td>
                      <td><StatusPill value={action.status_label} /></td>
                      <td>{prettyKey(action.tms_response_status)}</td>
                      <td>{prettyKey(action.reconciliation)}</td>
                      <td className="mono small-text">{action.idempotency_key_masked}</td>
                      <td>{formatDateTime(action.created_at)}</td>
                      <td>{formatDateTime(action.completed_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!items.length && (
                <div className="empty-state">No TMS actions recorded yet. Confirmed customer outcomes will appear here.</div>
              )}
            </div>
            <div className="pagination">
              <button className="quiet compact" disabled={page <= 1} onClick={() => setPage((value) => Math.max(1, value - 1))}>
                ← Previous
              </button>
              <span>
                {formatNumber(data?.total ?? 0)} actions · page {page} of {Math.max(data?.total_pages ?? 1, 1)}
              </span>
              <button
                className="quiet compact"
                disabled={page >= Math.max(data?.total_pages ?? 1, 1)}
                onClick={() => setPage((value) => value + 1)}
              >
                Next →
              </button>
            </div>
          </section>

          <aside className="panel detail-drawer">
            {!selected && <div className="empty-state">Select an action to inspect its audit record.</div>}
            {selected && (
              <>
                <div className="detail-head">
                  <div>
                    <p className="eyebrow">ACTION #{selected.id}</p>
                    <h2>{reasonLabel(selected.action_type)}</h2>
                    <p className="muted mono">{selected.awb}</p>
                  </div>
                  <StatusPill value={selected.status_label} />
                </div>

                <DetailList
                  items={[
                    ["Status", selected.status],
                    ["TMS response status", selected.tms_response_status],
                    ["Reconciliation", selected.reconciliation],
                    ["Timeline verified", selected.timeline_verified === null ? "Not reported" : selected.timeline_verified ? "Yes" : "No"],
                    ["Idempotency key", selected.idempotency_key_masked],
                    ["Actor", selected.actor],
                    ["Policy result", selected.policy_result],
                    ["Conversation", <span className="mono" key="conversation">{selected.conversation_id}</span>],
                    ["Created", formatDateTime(selected.created_at)],
                    ["Completed", formatDateTime(selected.completed_at)],
                  ]}
                />

                {(selected.status === "pending" || selected.status === "unknown") && (
                  <>
                    <InlineNotice tone="warn">
                      This write has not been verified against TMS. Reconcile before retrying; never blindly write
                      again.
                    </InlineNotice>
                    <button className="primary" onClick={() => void reconcile(selected.id)} disabled={busy}>
                      {busy ? "Checking TMS timeline…" : "Reconcile against TMS"}
                    </button>
                  </>
                )}

                <div className="code-panel">
                  <span className="code-label">Redacted payload</span>
                  <JsonBlock value={selected.payload} />
                </div>
                <div className="code-panel">
                  <span className="code-label">Redacted TMS response / evidence</span>
                  <JsonBlock value={selected.response} />
                </div>
              </>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
