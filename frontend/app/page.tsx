"use client";

import Link from "next/link";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";

type Row = {
  awb: string;
  brand: string;
  reason_code: string;
  city: string;
  status: string;
  conversation_id: string | null;
  conversation_status: string | null;
  created_at: string;
};

type Metrics = {
  contacted: number;
  resolved: number;
  rescued: number;
  rescued_percent: number;
  median_time_to_resolve_seconds: number | null;
  reattempt_success_percent: number | null;
  cost_per_rescued_inr: number | null;
  pending_human: number;
};

type ShipmentPage = { items: Row[]; total: number; total_pages: number };

type Detail = {
  shipment: { awb: string; brand: string; reason_code: string; city: string; status: string };
  conversations: Array<{
    id: string;
    status: string;
    language: string;
    human_takeover: boolean;
    messages: Array<{ role: string; actor: string; text: string; created_at: string }>;
  }>;
  timeline: Array<{ event_type: string; detail: Record<string, unknown>; created_at: string }>;
};

const emptyMetrics: Metrics = {
  contacted: 0,
  resolved: 0,
  rescued: 0,
  rescued_percent: 0,
  median_time_to_resolve_seconds: null,
  reattempt_success_percent: null,
  cost_per_rescued_inr: null,
  pending_human: 0,
};

export default function OpsPage() {
  const [token, setToken] = useState("");
  const [tokenInput, setTokenInput] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [metrics, setMetrics] = useState<Metrics>(emptyMetrics);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [selectedAwb, setSelectedAwb] = useState("");
  const [reason, setReason] = useState("");
  const [brand, setBrand] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [totalRows, setTotalRows] = useState(0);
  const [reasons, setReasons] = useState<string[]>([]);
  const [brands, setBrands] = useState<string[]>([]);
  const [reply, setReply] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const saved = window.sessionStorage.getItem("ops-token");
    if (saved) {
      setToken(saved);
      setTokenInput(saved);
    }
  }, []);

  const load = useCallback(async (activeToken: string) => {
    setError("");
    try {
      const query = new URLSearchParams();
      if (reason) query.set("reason", reason);
      if (brand) query.set("brand", brand);
      if (statusFilter) query.set("status", statusFilter);
      query.set("page", String(page));
      query.set("per_page", "50");
      const [list, nextMetrics, filters] = await Promise.all([
        apiRequest<ShipmentPage>(`/api/ops/shipments?${query}`, {}, activeToken),
        apiRequest<Metrics>("/api/ops/metrics", {}, activeToken),
        apiRequest<{ reasons: string[]; brands: string[] }>("/api/ops/config", {}, activeToken),
      ]);
      setRows(list.items);
      setTotalRows(list.total);
      setTotalPages(Math.max(list.total_pages, 1));
      setMetrics(nextMetrics);
      setReasons(filters.reasons);
      setBrands(filters.brands);
      if (selectedAwb && list.items.some((item) => item.awb === selectedAwb)) {
        const nextDetail = await apiRequest<Detail>(`/api/ops/shipments/${encodeURIComponent(selectedAwb)}`, {}, activeToken);
        setDetail(nextDetail);
      } else if (list.items.length) {
        setSelectedAwb(list.items[0].awb);
        const nextDetail = await apiRequest<Detail>(`/api/ops/shipments/${encodeURIComponent(list.items[0].awb)}`, {}, activeToken);
        setDetail(nextDetail);
      } else {
        setDetail(null);
        setSelectedAwb("");
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load operations data");
    }
  }, [brand, page, reason, selectedAwb, statusFilter]);

  useEffect(() => {
    if (!token) return;
    void load(token);
    const timer = window.setInterval(() => void load(token), 8000);
    return () => window.clearInterval(timer);
  }, [token, load]);

  async function connect(event: FormEvent) {
    event.preventDefault();
    const cleaned = tokenInput.trim();
    if (!cleaned) return;
    window.sessionStorage.setItem("ops-token", cleaned);
    setToken(cleaned);
  }

  async function openShipment(awb: string) {
    setSelectedAwb(awb);
    if (!token) return;
    try {
      const next = await apiRequest<Detail>(`/api/ops/shipments/${encodeURIComponent(awb)}`, {}, token);
      setDetail(next);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load shipment");
    }
  }

  async function syncTms() {
    setBusy(true);
    try {
      await apiRequest("/api/ops/sync", { method: "POST" }, token);
      await load(token);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "TMS sync failed");
    } finally {
      setBusy(false);
    }
  }

  async function takeover() {
    const conversation = detail?.conversations.at(-1);
    if (!conversation) return;
    setBusy(true);
    try {
      await apiRequest(`/api/ops/conversations/${conversation.id}/takeover`, {
        method: "POST",
        body: JSON.stringify({ operator: "Ops desk" }),
      }, token);
      await load(token);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not take over");
    } finally {
      setBusy(false);
    }
  }

  async function sendReply(event: FormEvent) {
    event.preventDefault();
    const conversation = detail?.conversations.at(-1);
    if (!conversation || !reply.trim()) return;
    setBusy(true);
    try {
      await apiRequest(`/api/ops/conversations/${conversation.id}/messages`, {
        method: "POST",
        body: JSON.stringify({ text: reply.trim(), operator: "Ops desk" }),
      }, token);
      setReply("");
      await load(token);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not send reply");
    } finally {
      setBusy(false);
    }
  }

  if (!token) {
    return (
      <main className="login-shell">
        <form className="login-card" onSubmit={connect}>
          <div className="brand-mark">D</div>
          <p className="eyebrow">DELLIVERY · LAST-MILE OPERATIONS</p>
          <h1>Recovery control center</h1>
          <p className="muted">Enter the ops access token configured for this deployment. It stays in this browser session.</p>
          <label htmlFor="ops-token">Ops access token</label>
          <input id="ops-token" type="password" autoComplete="current-password" value={tokenInput} onChange={(event) => setTokenInput(event.target.value)} />
          <button className="primary full" type="submit">Open console</button>
          {error && <p className="error">{error}</p>}
        </form>
      </main>
    );
  }

  const activeConversation = detail?.conversations.at(-1);
  const formatSeconds = (seconds: number | null) => seconds === null ? "—" : seconds < 3600 ? `${Math.max(1, Math.round(seconds / 60))}m` : `${(seconds / 3600).toFixed(1)}h`;

  return (
    <main className="app-shell">
      <header className="topbar">
        <div className="brand-lockup"><div className="brand-mark small">D</div><div><strong>Dellivery</strong><span>NDR recovery</span></div></div>
        <div className="top-actions"><span className="live-dot">Live operations</span><button className="secondary" onClick={syncTms} disabled={busy}>{busy ? "Working…" : "Sync TMS"}</button><button className="quiet" onClick={() => { window.sessionStorage.removeItem("ops-token"); setToken(""); }}>Sign out</button></div>
      </header>

      <section className="page-heading">
        <div><p className="eyebrow">OPERATIONS OVERVIEW</p><h1>NDR recovery desk</h1><p className="muted">Resolve delivery exceptions with clear customer consent and TMS write-back.</p></div>
        <div className="heading-date">{new Intl.DateTimeFormat("en-IN", { dateStyle: "medium" }).format(new Date())}</div>
      </section>

      <section className="metrics-grid">
        <Metric label="Contacted" value={metrics.contacted.toLocaleString("en-IN")} note="NDR conversations started" />
        <Metric label="Resolved" value={metrics.resolved.toLocaleString("en-IN")} note="Confirmed outcomes written" />
        <Metric label="Rescued" value={`${metrics.rescued_percent}%`} note={`${metrics.rescued} deliveries saved`} accent />
        <Metric label="Median resolution" value={formatSeconds(metrics.median_time_to_resolve_seconds)} note="Target: under 2 hours" />
        <Metric label="Needs a human" value={metrics.pending_human.toLocaleString("en-IN")} note="Awaiting ops attention" />
        <Metric label="Model cost / rescue" value={metrics.cost_per_rescued_inr === null ? "—" : `₹${metrics.cost_per_rescued_inr}`} note="Model cost only · set usage rate" />
        <Metric label="Re-attempt success" value={metrics.reattempt_success_percent === null ? "—" : `${metrics.reattempt_success_percent}%`} note="Awaiting completion events" />
      </section>

      {error && <div className="alert" role="alert">{error}</div>}

      <section className="workbench">
        <aside className="queue-panel">
          <div className="queue-heading"><div><h2>Shipment queue</h2><span>{totalRows} cases</span></div><button className="icon-button" title="Refresh" onClick={() => void load(token)}>↻</button></div>
          <div className="filters">
            <label>Status<select value={statusFilter} onChange={(event) => { setStatusFilter(event.target.value); setPage(1); }}><option value="">All</option>{["open", "closed"].map((item) => <option key={item}>{item}</option>)}</select></label>
            <label>Reason<select value={reason} onChange={(event) => { setReason(event.target.value); setPage(1); }}><option value="">All reasons</option>{reasons.map((item) => <option key={item}>{item}</option>)}</select></label>
            <label>Brand<select value={brand} onChange={(event) => { setBrand(event.target.value); setPage(1); }}><option value="">All brands</option>{brands.map((item) => <option key={item}>{item}</option>)}</select></label>
          </div>
          <div className="queue-list">
            {rows.map((row) => <button key={row.awb} className={`queue-item ${selectedAwb === row.awb ? "selected" : ""}`} onClick={() => void openShipment(row.awb)}>
              <div className="queue-item-top"><strong>{row.awb}</strong><StatusPill value={row.conversation_status ?? row.status} /></div>
              <div className="queue-item-brand">{row.brand || "Unknown brand"} <span>·</span> {row.city || "City unknown"}</div>
              <div className="queue-item-reason">{row.reason_code.replaceAll("_", " ").toLowerCase()}</div>
            </button>)}
            {!rows.length && <div className="empty-state">No shipments found. Try syncing the TMS.</div>}
          </div>
          <div className="queue-pagination"><button className="quiet" disabled={page <= 1} onClick={() => setPage((value) => Math.max(1, value - 1))}>← Previous</button><span>Page {page} / {totalPages}</span><button className="quiet" disabled={page >= totalPages} onClick={() => setPage((value) => value + 1)}>Next →</button></div>
        </aside>

        <section className="detail-panel">
          {!detail ? <div className="empty-state centered">Select a shipment to review its conversation and timeline.</div> : <>
            <div className="detail-heading">
              <div><p className="eyebrow">SHIPMENT · {detail.shipment.brand || "BRAND"}</p><h2>{detail.shipment.awb}</h2><p className="muted">{detail.shipment.reason_code.replaceAll("_", " ").toLowerCase()} · {detail.shipment.city}</p></div>
              <div className="detail-actions">{activeConversation && <Link className="secondary link-button" href={`/chat/${activeConversation.id}`} target="_blank">Open customer chat ↗</Link>}<button className="primary" onClick={takeover} disabled={busy || !activeConversation || activeConversation.human_takeover}>Take over</button></div>
            </div>
            <div className="detail-columns">
              <section className="conversation-panel">
                <div className="section-title"><h3>Conversation</h3><span>{activeConversation?.language.toUpperCase() ?? "—"}</span></div>
                <div className="message-list">
                  {activeConversation?.messages.map((message, index) => <div key={`${message.created_at}-${index}`} className={`message-row ${message.role === "customer" ? "from-customer" : "from-agent"}`}>
                    <div className="message-bubble"><span className="message-sender">{message.actor === "agent" ? "Dellivery assistant" : message.actor}</span><p>{message.text}</p><time>{new Date(message.created_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}</time></div>
                  </div>)}
                  {!activeConversation?.messages.length && <div className="empty-state">No messages yet.</div>}
                </div>
                <form className="reply-form" onSubmit={sendReply}>
                  <textarea aria-label="Operator reply" placeholder={activeConversation?.human_takeover ? "Reply as ops…" : "Take over to send a reply"} value={reply} onChange={(event) => setReply(event.target.value)} disabled={!activeConversation?.human_takeover} />
                  <button className="primary" disabled={busy || !activeConversation?.human_takeover || !reply.trim()}>Send reply</button>
                </form>
              </section>
              <section className="timeline-panel">
                <div className="section-title"><h3>Shipment timeline</h3><span>{detail.timeline.length} events</span></div>
                <div className="timeline-list">
                  {detail.timeline.map((event, index) => <div className="timeline-event" key={`${event.event_type}-${index}`}><div className="timeline-marker" /><div><strong>{event.event_type.replaceAll(".", " ").replaceAll("_", " ")}</strong><time>{new Date(event.created_at).toLocaleString("en-IN", { dateStyle: "short", timeStyle: "short" })}</time>{Object.keys(event.detail).length > 0 && <small>{Object.entries(event.detail).map(([key, value]) => `${key}: ${String(value)}`).join(" · ")}</small>}</div></div>)}
                  {!detail.timeline.length && <div className="empty-state">Timeline events will appear here.</div>}
                </div>
              </section>
            </div>
          </>}
        </section>
      </section>
      <footer className="footer-note">Human-supervised automation · STOP requests are always honored · No discounts or refunds are promised</footer>
    </main>
  );
}

function Metric({ label, value, note, accent = false }: { label: string; value: string; note: string; accent?: boolean }) {
  return <article className={`metric-card ${accent ? "metric-accent" : ""}`}><span>{label}</span><strong>{value}</strong><small>{note}</small></article>;
}

function StatusPill({ value }: { value: string }) {
  const status = value.replaceAll("_", " ");
  return <span className={`status-pill status-${value.replaceAll("_", "-")}`}>{status}</span>;
}
