"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type {
  ConversationDetail,
  ConversationPage,
  ConversationSummary,
  OpsConfig,
} from "@/lib/types";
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

export default function ConversationsView({
  token,
  focusConversationId = null,
  onFocusConsumed,
  onOpenLedger,
}: {
  token: string;
  focusConversationId?: string | null;
  onFocusConsumed?: () => void;
  onOpenLedger: (awb: string) => void;
}) {
  const [config, setConfig] = useState<OpsConfig | null>(null);
  const [statusFilter, setStatusFilter] = useState("");
  const [languageFilter, setLanguageFilter] = useState("");
  const [needsHuman, setNeedsHuman] = useState(false);
  const [awbFilter, setAwbFilter] = useState("");
  const [awbInput, setAwbInput] = useState("");
  const [page, setPage] = useState(1);
  const [list, setList] = useState<ConversationPage | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(focusConversationId);
  const [detail, setDetail] = useState<ConversationDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(0);
  const [operator, setOperator] = useState("Ops desk");
  const [reason, setReason] = useState("Customer requested human assistance");
  const [reply, setReply] = useState("");

  useEffect(() => {
    const saved = window.sessionStorage.getItem("ops-operator");
    if (saved) setOperator(saved);
  }, []);

  useEffect(() => {
    window.sessionStorage.setItem("ops-operator", operator);
  }, [operator]);

  useEffect(() => {
    if (focusConversationId) {
      setSelectedId(focusConversationId);
      onFocusConsumed?.();
    }
    // Only react to a newly delivered focus id.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusConversationId]);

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

  const loadList = useCallback(
    async (quiet = false) => {
      if (!quiet) setLoading(true);
      try {
        const query = new URLSearchParams();
        query.set("page", String(page));
        query.set("per_page", "40");
        if (statusFilter) query.set("status", statusFilter);
        if (languageFilter) query.set("language", languageFilter);
        if (needsHuman) query.set("needs_human", "true");
        if (awbFilter) query.set("awb", awbFilter);
        const next = await apiRequest<ConversationPage>(`/api/v1/conversations?${query}`, {}, token);
        setList(next);
        setSelectedId((current) => {
          if (current) return current;
          return next.items[0]?.id ?? null;
        });
        setError("");
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "Could not load conversations");
      } finally {
        setLoading(false);
      }
    },
    [awbFilter, languageFilter, needsHuman, page, statusFilter, token],
  );

  useEffect(() => {
    void loadList();
    const timer = window.setInterval(() => void loadList(true), 8000);
    return () => window.clearInterval(timer);
  }, [loadList]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      return;
    }
    let active = true;
    setDetailLoading(true);
    apiRequest<ConversationDetail>(`/api/v1/conversations/${encodeURIComponent(selectedId)}`, {}, token)
      .then((next) => {
        if (active) setDetail(next);
      })
      .catch((cause) => {
        if (active) setError(cause instanceof Error ? cause.message : "Could not load conversation");
      })
      .finally(() => {
        if (active) setDetailLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectedId, token, refreshNonce]);

  function refreshAll() {
    setRefreshNonce((value) => value + 1);
    void loadList(true);
  }

  async function takeover() {
    if (!selectedId) return;
    setBusy(true);
    setNotice("");
    try {
      await apiRequest(
        `/api/v1/conversations/${encodeURIComponent(selectedId)}/takeover`,
        { method: "POST", body: JSON.stringify({ operator: operator.trim() || "Ops desk", reason }) },
        token,
      );
      setNotice("Human takeover active — automation is paused for this conversation.");
      refreshAll();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not take over the conversation");
    } finally {
      setBusy(false);
    }
  }

  async function release() {
    if (!selectedId) return;
    setBusy(true);
    setNotice("");
    try {
      await apiRequest(
        `/api/v1/conversations/${encodeURIComponent(selectedId)}/release`,
        { method: "POST", body: JSON.stringify({ operator: operator.trim() || "Ops desk", reason: "Handled by operator" }) },
        token,
      );
      setNotice("Conversation released back to automation.");
      refreshAll();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not release the conversation");
    } finally {
      setBusy(false);
    }
  }

  async function sendReply(event: FormEvent) {
    event.preventDefault();
    if (!selectedId || !reply.trim()) return;
    setBusy(true);
    setNotice("");
    try {
      await apiRequest(
        `/api/ops/conversations/${encodeURIComponent(selectedId)}/messages`,
        { method: "POST", body: JSON.stringify({ text: reply.trim(), operator: operator.trim() || "Ops desk" }) },
        token,
      );
      setReply("");
      setNotice("Reply added to the conversation.");
      refreshAll();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not send reply");
    } finally {
      setBusy(false);
    }
  }

  const canTakeover =
    detail && !detail.opted_out && detail.status !== "resolved" && !detail.human_takeover;
  const finalOutcome = detail && (detail.opted_out || detail.status === "resolved");

  return (
    <div className="view-stack">
      <Panel
        title="Conversations"
        subtitle={`${formatNumber(list?.total ?? 0)} conversations · simulator/evaluator traffic is labelled in the channel notice`}
        actions={
          <button className="secondary compact" onClick={refreshAll}>
            Refresh
          </button>
        }
      >
        <div className="filter-grid compact-grid">
          <label className="field">
            <span>Status</span>
            <select
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value);
                setPage(1);
              }}
            >
              <option value="">All statuses</option>
              {(config?.conversation_statuses ?? ["active", "needs_human", "resolved", "opted_out"]).map(
                (item) => (
                  <option key={item} value={item}>
                    {prettyKey(item)}
                  </option>
                ),
              )}
            </select>
          </label>
          <label className="field">
            <span>Language</span>
            <select
              value={languageFilter}
              onChange={(event) => {
                setLanguageFilter(event.target.value);
                setPage(1);
              }}
            >
              <option value="">All languages</option>
              {(config?.languages ?? ["en", "hi", "hinglish", "ta"]).map((item) => (
                <option key={item} value={item}>
                  {item.toUpperCase()}
                </option>
              ))}
            </select>
          </label>
          <label className="field field-wide">
            <span>Exact AWB</span>
            <input
              type="search"
              value={awbInput}
              onChange={(event) => setAwbInput(event.target.value)}
              placeholder="Filter by full AWB"
            />
          </label>
          <label className="check-field">
            <input type="checkbox" checked={needsHuman} onChange={(event) => { setNeedsHuman(event.target.checked); setPage(1); }} />
            <span>Needs human only</span>
          </label>
        </div>
      </Panel>

      {error && <ErrorBlock message={error} />}
      {notice && <InlineNotice tone="success">{notice}</InlineNotice>}

      {loading && !list ? (
        <LoadingBlock label="Loading conversations…" />
      ) : (
        <div className="master-detail conversation-layout">
          <section className="panel list-panel">
            <div className="conversation-list">
              {(list?.items ?? []).map((item: ConversationSummary) => (
                <button
                  key={item.id}
                  className={`conversation-row ${selectedId === item.id ? "selected" : ""}`}
                  onClick={() => {
                    setSelectedId(item.id);
                    setNotice("");
                  }}
                >
                  <div className="conversation-row-top">
                    <strong className="mono">{item.id.slice(0, 10)}…</strong>
                    <StatusPill value={item.status} />
                  </div>
                  <div className="conversation-row-meta">
                    <span className="mono">{item.awb}</span>
                    <span>{item.language.toUpperCase()}</span>
                    <span>{prettyKey(item.phase)}</span>
                    {item.reminder_count > 0 && <span>{item.reminder_count} reminder</span>}
                  </div>
                  {item.pending_action_type && (
                    <div className="conversation-row-pending">
                      Pending {reasonLabel(item.pending_action_type)}
                      {item.missing_fields.length > 0 && ` · missing ${item.missing_fields.join(", ")}`}
                    </div>
                  )}
                  {item.last_message && (
                    <p>
                      <span>{item.last_message.role === "customer" ? "Customer" : "Assistant"}:</span>{" "}
                      {item.last_message.text}
                    </p>
                  )}
                </button>
              ))}
              {!list?.items.length && <div className="empty-state">No conversations match these filters.</div>}
            </div>
            <div className="pagination">
              <button className="quiet compact" disabled={page <= 1} onClick={() => setPage((value) => Math.max(1, value - 1))}>
                ← Previous
              </button>
              <span>
                Page {page} of {Math.max(list?.total_pages ?? 1, 1)}
              </span>
              <button
                className="quiet compact"
                disabled={page >= Math.max(list?.total_pages ?? 1, 1)}
                onClick={() => setPage((value) => value + 1)}
              >
                Next →
              </button>
            </div>
          </section>

          <section className="panel detail-panel-wide">
            {!selectedId && <div className="empty-state">Select a conversation to inspect it.</div>}
            {selectedId && detailLoading && !detail && <LoadingBlock label="Loading conversation detail…" />}
            {detail && detail.id === selectedId && (
              <>
                <div className="detail-head">
                  <div>
                    <p className="eyebrow">CONVERSATION · {detail.language.toUpperCase()}</p>
                    <h2 className="mono">{detail.id}</h2>
                    <p className="muted">
                      {detail.awb}
                      {detail.shipment?.brand ? ` · ${detail.shipment.brand}` : ""}
                      {detail.shipment?.reason_code ? ` · ${reasonLabel(detail.shipment.reason_code)}` : ""}
                    </p>
                  </div>
                  <div className="detail-actions">
                    <a className="secondary compact link-button" href={`/chat/${detail.id}`} target="_blank" rel="noreferrer">
                      Simulator chat ↗
                    </a>
                    {canTakeover && (
                      <button className="primary compact" onClick={() => void takeover()} disabled={busy}>
                        {busy ? "Working…" : "Take over"}
                      </button>
                    )}
                    {detail.human_takeover && !finalOutcome && (
                      <button className="secondary compact" onClick={() => void release()} disabled={busy}>
                        Release to automation
                      </button>
                    )}
                  </div>
                </div>

                <div className="pill-row spaced">
                  <StatusPill value={detail.status} />
                  <StatusPill value={detail.phase} />
                  {detail.human_takeover && <span className="row-flag flag-warn">human takeover</span>}
                  {detail.opted_out && <span className="row-flag flag-muted">opted out</span>}
                  {detail.pending_confirmation && <span className="row-flag flag-info">awaiting confirmation</span>}
                  {detail.reminder_count > 0 && (
                    <span className="row-flag flag-info">{detail.reminder_count} reminder sent</span>
                  )}
                </div>

                {finalOutcome && (
                  <InlineNotice tone="info">
                    This conversation has a final outcome and cannot be taken over or resumed. Customer chat is
                    read-only.
                  </InlineNotice>
                )}
                {detail.pending_confirmation && (
                  <InlineNotice tone="warn">
                    A proposed TMS write is awaiting explicit customer confirmation. No write has been sent yet.
                  </InlineNotice>
                )}

                <div className="detail-columns">
                  <section className="subpanel">
                    <div className="section-title">
                      <h3>Messages ({detail.messages.length})</h3>
                      <span>Simulator channel</span>
                    </div>
                    <div className="message-list tall">
                      {detail.messages.map((message) => (
                        <div
                          key={message.id}
                          className={`message-row ${message.role === "customer" ? "from-customer" : "from-agent"}`}
                        >
                          <div className="message-bubble">
                            <span className="message-sender">
                              {message.actor === "agent" || message.role === "assistant"
                                ? message.actor === "agent" || message.actor === "assistant"
                                  ? "Dellivery assistant"
                                  : message.actor
                                : "Customer"}
                            </span>
                            <p>{message.text}</p>
                            <time>{formatDateTime(message.created_at)}</time>
                          </div>
                        </div>
                      ))}
                      {!detail.messages.length && <div className="empty-state">No messages yet.</div>}
                    </div>
                    <form className="reply-form" onSubmit={sendReply}>
                      <textarea
                        aria-label="Operator reply"
                        placeholder={
                          detail.human_takeover
                            ? "Reply as an operator…"
                            : detail.opted_out
                              ? "Customer opted out — messaging disabled"
                              : detail.status === "resolved"
                                ? "Conversation resolved — messaging disabled"
                                : "Take over to send a human reply"
                        }
                        value={reply}
                        onChange={(event) => setReply(event.target.value)}
                        disabled={!detail.human_takeover || detail.opted_out || detail.status === "resolved"}
                      />
                      <button
                        className="primary"
                        disabled={
                          busy ||
                          !detail.human_takeover ||
                          detail.opted_out ||
                          detail.status === "resolved" ||
                          !reply.trim()
                        }
                      >
                        Send reply
                      </button>
                    </form>
                    {canTakeover && (
                      <div className="inline-form">
                        <label className="field">
                          <span>Operator</span>
                          <input value={operator} onChange={(event) => setOperator(event.target.value)} maxLength={100} />
                        </label>
                        <label className="field field-wide">
                          <span>Takeover reason</span>
                          <input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={500} />
                        </label>
                      </div>
                    )}
                  </section>

                  <section className="subpanel inspector-stack">
                    <div className="section-title">
                      <h3>Decision inspector</h3>
                      <span>No hidden state</span>
                    </div>
                    <DetailList
                      items={[
                        ["Detected intent", detail.extracted_intent.intent ? reasonLabel(detail.extracted_intent.intent) : "—"],
                        ["Language", detail.language.toUpperCase()],
                        ["Missing fields", detail.missing_fields.length ? detail.missing_fields.join(", ") : "None"],
                        ["Next reminder", detail.next_reminder_at ? formatDateTime(detail.next_reminder_at) : "None scheduled"],
                        ["Last customer message", formatDateTime(detail.last_customer_message_at)],
                        ["Last assistant message", formatDateTime(detail.last_agent_message_at)],
                        [
                          "Shipment",
                          detail.shipment ? (
                            <button className="link-inline" onClick={() => onOpenLedger(detail.awb)}>
                              {detail.shipment.awb} · view ledger →
                            </button>
                          ) : (
                            detail.awb
                          ),
                        ],
                      ]}
                    />
                    {detail.pending_action && (
                      <div className="code-panel">
                        <span className="code-label">Pending action (redacted preview)</span>
                        <JsonBlock value={detail.pending_action} />
                      </div>
                    )}
                    {detail.extracted_intent.pending && (
                      <div className="code-panel">
                        <span className="code-label">Extracted fields</span>
                        <JsonBlock value={detail.extracted_intent.pending} />
                      </div>
                    )}

                    <div className="subsection">
                      <h3>Actions ({detail.actions.length})</h3>
                      {!detail.actions.length && <div className="empty-state compact">No TMS write for this conversation.</div>}
                      {detail.actions.map((action) => (
                        <div className="mini-card" key={action.id}>
                          <div className="mini-card-head">
                            <div>
                              <strong>{reasonLabel(action.action_type)}</strong>
                              <small>
                                {action.tms_response_status} · {action.reconciliation} ·{" "}
                                {formatDateTime(action.created_at)}
                              </small>
                            </div>
                            <StatusPill value={action.status_label} />
                          </div>
                        </div>
                      ))}
                    </div>

                    <div className="subsection">
                      <h3>Decision trace ({detail.decision_trace?.length ?? 0})</h3>
                      <div className="timeline-list">
                        {(detail.decision_trace ?? []).map((event) => (
                          <div className="timeline-event" key={event.id}>
                            <div className="timeline-marker" />
                            <div>
                              <strong>{prettyKey(event.event_type)}</strong>
                              <time>{formatDateTime(event.created_at)}</time>
                              {Object.keys(event.detail).length > 0 && (
                                <small>
                                  {Object.entries(event.detail)
                                    .map(([key, value]) => `${prettyKey(key)}: ${String(value)}`)
                                    .join(" · ")}
                                </small>
                              )}
                            </div>
                          </div>
                        ))}
                        {!detail.decision_trace?.length && (
                          <div className="empty-state compact">No decision events recorded.</div>
                        )}
                      </div>
                    </div>

                    <details className="disclosure">
                      <summary>Full shipment timeline ({detail.timeline?.length ?? 0} events)</summary>
                      <div className="timeline-list padded">
                        {(detail.timeline ?? []).map((event) => (
                          <div className="timeline-event" key={event.id}>
                            <div className="timeline-marker" />
                            <div>
                              <strong>{prettyKey(event.event_type)}</strong>
                              <time>{formatDateTime(event.created_at)}</time>
                            </div>
                          </div>
                        ))}
                      </div>
                    </details>
                  </section>
                </div>
              </>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
