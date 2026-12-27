"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { OpsConfig, ShipmentDetail, ShipmentPage, ShipmentRow } from "@/lib/types";
import {
  DetailList,
  ErrorBlock,
  InlineNotice,
  LoadingBlock,
  Panel,
  StatusPill,
  formatAge,
  formatDateTime,
  formatNumber,
  decisionSummary, prettyKey,
  reasonLabel,
} from "@/components/ui";

type QueueFilters = {
  search: string;
  status: string;
  reason: string;
  brand: string;
  language: string;
  needs_human: boolean;
  action_status: string;
  outcome: string;
  date_from: string;
  date_to: string;
  min_age_minutes: string;
  sort: "" | "oldest";
};

const emptyFilters: QueueFilters = {
  search: "",
  status: "",
  reason: "",
  brand: "",
  language: "",
  needs_human: false,
  action_status: "",
  outcome: "",
  date_from: "",
  date_to: "",
  min_age_minutes: "",
  sort: "",
};

export default function QueueView({
  token,
  initialNeedsHuman = false,
  focusAwb = null,
  onOpenConversation,
}: {
  token: string;
  initialNeedsHuman?: boolean;
  focusAwb?: string | null;
  onOpenConversation: (conversationId: string) => void;
}) {
  const [config, setConfig] = useState<OpsConfig | null>(null);
  const [filters, setFilters] = useState<QueueFilters>({
    ...emptyFilters,
    needs_human: initialNeedsHuman,
  });
  const [searchInput, setSearchInput] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<ShipmentPage | null>(null);
  const [selectedAwb, setSelectedAwb] = useState<string | null>(focusAwb);
  const [detail, setDetail] = useState<ShipmentDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [error, setError] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(0);
  const [queueCheckedAt, setQueueCheckedAt] = useState(() => Date.now());
  const selectedConversationStatus = data?.items.find((item) => item.awb === selectedAwb)?.conversation_status;

  useEffect(() => {
    if (focusAwb) setSelectedAwb(focusAwb);
  }, [focusAwb]);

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
      setFilters((current) =>
        current.search === searchInput ? current : { ...current, search: searchInput },
      );
      setPage(1);
    }, 350);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const loadList = useCallback(
    async (quiet = false) => {
      if (!quiet) setLoading(true);
      setRefreshing(true);
      try {
        const query = new URLSearchParams();
        query.set("page", String(page));
        query.set("per_page", "40");
        if (filters.search.trim()) query.set("search", filters.search.trim());
        if (filters.status) query.set("status", filters.status);
        if (filters.reason) query.set("reason", filters.reason);
        if (filters.brand) query.set("brand", filters.brand);
        if (filters.language) query.set("language", filters.language);
        if (filters.needs_human) query.set("needs_human", "true");
        if (filters.action_status) query.set("action_status", filters.action_status);
        if (filters.outcome) query.set("outcome", filters.outcome);
        if (filters.date_from) query.set("date_from", filters.date_from);
        if (filters.date_to) query.set("date_to", filters.date_to);
        if (filters.min_age_minutes) query.set("min_age_minutes", filters.min_age_minutes);
        if (filters.sort) query.set("sort", filters.sort);
        const next = await apiRequest<ShipmentPage>(`/api/v1/ndrs?${query}`, {}, token);
        setData(next);
        setQueueCheckedAt(Date.now());
        setSelectedAwb((current) => {
          if (current) return current;
          return next.items[0]?.awb ?? null;
        });
        setError("");
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "Could not load the NDR queue");
      } finally {
        setLoading(false);
        setRefreshing(false);
      }
    },
    [filters, page, token],
  );

  useEffect(() => {
    void loadList();
    const timer = window.setInterval(() => void loadList(true), 12000);
    return () => window.clearInterval(timer);
  }, [loadList]);

  useEffect(() => {
    if (!selectedAwb) {
      setDetail(null);
      return;
    }
    let active = true;
    setDetailLoading(true);
    apiRequest<ShipmentDetail>(`/api/v1/ndrs/${encodeURIComponent(selectedAwb)}`, {}, token)
      .then((next) => {
        if (active) {
          setDetail(next);
          setError("");
        }
      })
      .catch((cause) => {
        if (active) setError(cause instanceof Error ? cause.message : "Could not load NDR detail");
      })
      .finally(() => {
        if (active) setDetailLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectedAwb, token, refreshNonce, selectedConversationStatus]);

  function updateFilter<K extends keyof QueueFilters>(key: K, value: QueueFilters[K]) {
    setFilters((current) => ({ ...current, [key]: value }));
    setPage(1);
  }

  function clearFilters() {
    setFilters(emptyFilters);
    setSearchInput("");
    setPage(1);
  }

  const activeFilterCount = Object.entries(filters).filter(([key, value]) => {
    if (key === "needs_human") return Boolean(value);
    return Boolean(String(value).trim());
  }).length;

  const items: ShipmentRow[] = data?.items ?? [];

  return (
    <div className="view-stack">
      <Panel
        title="NDR queue"
        subtitle={`${formatNumber(data?.total ?? 0)} shipments match the current filters`}
        actions={
          <button
            className="secondary compact"
            onClick={() => {
              setRefreshNonce((value) => value + 1);
              void loadList(true);
            }}
            disabled={refreshing}
          >
            {refreshing ? "Refreshing…" : "Refresh"}
          </button>
        }
      >
        <div className="filter-grid">
          <label className="field">
            <span>NDR age</span>
            <select value={filters.min_age_minutes} onChange={(event) => updateFilter("min_age_minutes", event.target.value)}>
              <option value="">Any age</option>
              <option value="30">30 minutes or more</option>
              <option value="120">2 hours or more</option>
              <option value="1440">24 hours or more</option>
            </select>
          </label>
          <label className="field">
            <span>Sort by</span>
            <select value={filters.sort} onChange={(event) => updateFilter("sort", event.target.value === "oldest" ? "oldest" : "")}>
              <option value="">Recently updated</option>
              <option value="oldest">Oldest NDR first</option>
            </select>
          </label>
          <label className="field field-wide">
            <span>Search AWB</span>
            <input
              type="search"
              value={searchInput}
              onChange={(event) => setSearchInput(event.target.value)}
              placeholder="Full or partial AWB"
            />
          </label>
          <label className="field">
            <span>Shipment status</span>
            <select value={filters.status} onChange={(event) => updateFilter("status", event.target.value)}>
              <option value="">All</option>
              {(config?.statuses ?? ["open", "closed"]).map((item) => (
                <option key={item} value={item}>
                  {prettyKey(item)}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Reason</span>
            <select value={filters.reason} onChange={(event) => updateFilter("reason", event.target.value)}>
              <option value="">All reasons</option>
              {(config?.reasons ?? []).map((item) => (
                <option key={item} value={item}>
                  {reasonLabel(item)}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Brand</span>
            <select value={filters.brand} onChange={(event) => updateFilter("brand", event.target.value)}>
              <option value="">All brands</option>
              {(config?.brands ?? []).map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Language</span>
            <select
              value={filters.language}
              onChange={(event) => updateFilter("language", event.target.value)}
            >
              <option value="">All languages</option>
              {(config?.languages ?? ["en", "hi", "hinglish", "ta"]).map((item) => (
                <option key={item} value={item}>
                  {item.toUpperCase()}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Action status</span>
            <select
              value={filters.action_status}
              onChange={(event) => updateFilter("action_status", event.target.value)}
            >
              <option value="">Any action status</option>
              {(config?.action_statuses ?? ["pending", "completed", "failed", "rejected", "unknown"]).map(
                (item) => (
                  <option key={item} value={item}>
                    {prettyKey(item)}
                  </option>
                ),
              )}
            </select>
          </label>
          <label className="field">
            <span>Outcome</span>
            <select
              value={filters.outcome}
              onChange={(event) => updateFilter("outcome", event.target.value)}
            >
              <option value="">Any outcome</option>
              {(config?.outcomes ?? []).map((item) => (
                <option key={item} value={item}>
                  {reasonLabel(item)}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Created from</span>
            <input
              type="date"
              value={filters.date_from}
              onChange={(event) => updateFilter("date_from", event.target.value)}
            />
          </label>
          <label className="field">
            <span>Created to</span>
            <input
              type="date"
              value={filters.date_to}
              onChange={(event) => updateFilter("date_to", event.target.value)}
            />
          </label>
          <label className="check-field">
            <input
              type="checkbox"
              checked={filters.needs_human}
              onChange={(event) => updateFilter("needs_human", event.target.checked)}
            />
            <span>Needs human review only</span>
          </label>
          <div className="filter-actions">
            <button className="quiet compact" onClick={clearFilters} disabled={!activeFilterCount}>
              Clear filters ({activeFilterCount})
            </button>
          </div>
        </div>
      </Panel>

      {error && <ErrorBlock message={error} />}

      {loading && !data ? (
        <LoadingBlock label="Loading NDR queue…" />
      ) : (
        <div className="master-detail">
          <section className="panel table-panel">
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>AWB</th>
                    <th>Brand / city</th>
                    <th>Reason</th>
                    <th>Lang</th>
                    <th>Attempt</th>
                    <th>NDR age</th>
                    <th>Status</th>
                    <th>Conversation</th>
                    <th>Recovery</th>
                    <th>Action</th>
                    <th>Operator</th>
                    <th>Updated</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((row) => (
                    <tr
                      key={row.awb}
                      className={`clickable-row ${selectedAwb === row.awb ? "selected-row" : ""}`}
                      onClick={() => setSelectedAwb(row.awb)}
                    >
                      <td>
                        <strong className="mono">{row.awb_masked}</strong>
                        {row.needs_human && <span className="row-flag flag-warn">needs human</span>}
                        {row.opted_out && <span className="row-flag flag-muted">opted out</span>}
                      </td>
                      <td>
                        {row.brand || "Unknown brand"}
                        <small>{row.city || "City unknown"}</small>
                      </td>
                      <td>{reasonLabel(row.reason_code)}</td>
                      <td>{row.language?.toUpperCase() || "—"}</td>
                      <td>{row.attempt_no ?? "—"}</td>
                      <td>{formatAge(row.ndr_age_seconds)}</td>
                      <td>
                        <StatusPill value={row.status} />
                      </td>
                      <td>{row.conversation_status ? <StatusPill value={row.conversation_status} /> : "—"}</td>
                      <td>
                        <span className="small-text">
                          {row.recovery_status ? prettyKey(row.recovery_status) : "—"}
                        </span>
                      </td>
                      <td>
                        {row.action_status ? (
                          <StatusPill value={row.action_status} />
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                      <td>{row.assigned_operator || "—"}</td>
                      <td>{formatDateTime(row.updated_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!items.length && (
                <div className="empty-state">
                  No NDRs match these filters. Try clearing filters or syncing TMS from Settings.
                </div>
              )}
            </div>
            <div className="pagination">
              <button
                className="quiet compact"
                disabled={page <= 1}
                onClick={() => setPage((value) => Math.max(1, value - 1))}
              >
                ← Previous
              </button>
              <span>
                Page {page} of {Math.max(data?.total_pages ?? 1, 1)}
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
            {!selectedAwb && <div className="empty-state">Select an NDR to inspect it.</div>}
            {selectedAwb && detailLoading && !detail && <LoadingBlock label="Loading NDR detail…" />}
            {selectedAwb && detail && detail.shipment.awb === selectedAwb && (
              <>
                <div className="detail-head">
                  <div>
                    <p className="eyebrow">SHIPMENT · {detail.shipment.brand || "BRAND"}</p>
                    <h2 className="mono">{detail.shipment.awb}</h2>
                    <p className="muted">
                      {reasonLabel(detail.shipment.reason_code)} · {detail.shipment.city || "City unknown"}
                    </p>
                  </div>
                  <div className="pill-row">
                    <StatusPill value={detail.shipment.status} />
                    <StatusPill value={detail.recovery_status} />
                  </div>
                </div>

                <DetailList
                  items={[
                    ["NDR ID", detail.shipment.ndr_id || "—"],
                    ["Attempt", detail.shipment.attempt_no ?? "—"],
                    ["Attempted at", formatDateTime(detail.shipment.attempted_at)],
                    ["NDR age", formatAge(detail.shipment.ndr_age_seconds)],
                    ["Language", (detail.shipment.language || "—").toUpperCase()],
                    ["Assigned operator", detail.shipment.assigned_operator || "—"],
                    ["Suppressed locally", detail.shipment.suppressed ? "Yes" : "No"],
                    ["Created", formatDateTime(detail.shipment.created_at)],
                  ]}
                />

                {detail.shipment.suppressed && (
                  <InlineNotice tone="warn">
                    Customer is on the permanent local suppression list. Automation must not contact them
                    again.
                  </InlineNotice>
                )}

                <div className="subsection">
                  <h3>Conversations ({detail.conversations.length})</h3>
                  {!detail.conversations.length && <div className="empty-state compact">No conversation yet.</div>}
                  {detail.conversations.map((conversation) => (
                    <div className="mini-card" key={conversation.id}>
                      <div className="mini-card-head">
                        <div>
                          <strong className="mono">{conversation.id.slice(0, 12)}…</strong>
                          <small>
                            {conversation.language.toUpperCase()} · {prettyKey(conversation.phase)} ·{" "}
                            {conversation.messages.length} messages
                          </small>
                        </div>
                        <StatusPill value={conversation.status} />
                      </div>
                      {conversation.last_message && (
                        <p className="mini-quote">
                          <span>{conversation.last_message.role === "customer" ? "Customer" : "Assistant"}:</span>{" "}
                          {conversation.last_message.text}
                        </p>
                      )}
                      <div className="mini-card-actions">
                        {conversation.reminder_count > 0 && <span className="muted">Reminder recorded in chat</span>}
                        {detail.shipment.status === "open" && !detail.shipment.suppressed &&
                          conversation.status === "active" && !conversation.opted_out &&
                          !conversation.human_takeover && !conversation.reminder_count &&
                          !conversation.last_customer_message_at && conversation.next_reminder_at &&
                          <span className="muted">
                            {Date.parse(conversation.next_reminder_at) <= queueCheckedAt
                              ? "Reminder due on the next scheduled run"
                              : `Automatic reminder scheduled for ${formatDateTime(conversation.next_reminder_at)}`}
                          </span>}
                        <button
                          className="secondary compact"
                          onClick={() => onOpenConversation(conversation.id)}
                        >
                          Open conversation →
                        </button>
                        <a
                          className="quiet compact link-button"
                          href={`/chat/${conversation.id}`}
                          target="_blank"
                          rel="noreferrer"
                        >
                          Simulator chat ↗
                        </a>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="subsection">
                  <h3>Recovery actions ({detail.actions.length})</h3>
                  {!detail.actions.length && <div className="empty-state compact">No TMS write yet.</div>}
                  {detail.actions.map((action) => (
                    <div className="mini-card" key={action.id}>
                      <div className="mini-card-head">
                        <div>
                          <strong>{reasonLabel(action.action_type)}</strong>
                          <small>
                            {formatDateTime(action.created_at)} · {action.reconciliation}
                          </small>
                        </div>
                        <StatusPill value={action.status_label} />
                      </div>
                    </div>
                  ))}
                </div>

                <div className="subsection">
                  <h3>Timeline ({detail.timeline.length})</h3>
                  <div className="timeline-list">
                    {detail.timeline.map((event) => (
                      <div className="timeline-event" key={event.id}>
                        <div className="timeline-marker" />
                        <div>
                          <strong>{prettyKey(event.event_type)}</strong>
                          <time>{formatDateTime(event.created_at)}</time>
                          {Object.keys(event.detail).length > 0 && (
                            <small>
                              {decisionSummary(event.detail)}
                            </small>
                          )}
                        </div>
                      </div>
                    ))}
                    {!detail.timeline.length && <div className="empty-state compact">No timeline events.</div>}
                  </div>
                </div>
              </>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
