"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiRequest } from "@/lib/api";
import { ErrorBlock, LoadingBlock, Panel, reasonLabel } from "@/components/ui";

const reasons: Record<string, string> = {
  CUSTOMER_NOT_REACHABLE: "Customer unreachable",
  ADDRESS_ISSUE: "Incorrect address",
  COD_NOT_READY: "Cash on delivery unavailable",
  FUTURE_DELIVERY_REQUESTED: "Later delivery requested",
  CUSTOMER_REFUSED: "Customer refused delivery",
};
const languages: Record<string, string> = { hinglish: "Hinglish", en: "English", hi: "Hindi", ta: "Tamil" };

type Inbox = {
  sandbox_enabled: boolean;
  items: {
    awb: string;
    conversation_id: string;
    chat_url: string;
    language: string;
    reason_code: string;
    status: string;
    initial_message: string | null;
  }[];
  failed?: { reason_code: string; language: string }[];
};
type Mode = "practice" | "ndr" | "refill";

export default function DemoView({ token, onOpenConversation }: {
  token: string;
  onOpenConversation: (id: string) => void;
}) {
  const [inbox, setInbox] = useState<Inbox | null>(null);
  const [reason, setReason] = useState("CUSTOMER_NOT_REACHABLE");
  const [language, setLanguage] = useState("hinglish");
  const [busy, setBusy] = useState<Mode | null>(null);
  const [error, setError] = useState("");
  const [loadError, setLoadError] = useState(false);
  const request = useRef<AbortController | null>(null);
  const starting = useRef(false);

  const refresh = useCallback(async () => {
    if (document.hidden || starting.current || request.current) return;
    const controller = new AbortController();
    request.current = controller;
    try {
      const data = await apiRequest<Inbox>("/api/ops/demo/inbox", { signal: controller.signal }, token);
      if (!controller.signal.aborted) {
        setInbox(data);
        setLoadError(false);
      }
    } catch {
      if (!controller.signal.aborted) setLoadError(true);
    } finally {
      if (request.current === controller) request.current = null;
    }
  }, [token]);

  useEffect(() => {
    void refresh();
    const interval = window.setInterval(refresh, 15000);
    window.addEventListener("focus", refresh);
    window.addEventListener("pageshow", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      request.current?.abort();
      request.current = null;
      window.clearInterval(interval);
      window.removeEventListener("focus", refresh);
      window.removeEventListener("pageshow", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [refresh]);

  async function start(mode: Mode) {
    if (starting.current) return;
    starting.current = true;
    request.current?.abort();
    request.current = null;
    setBusy(mode);
    setError("");
    try {
      if (mode === "refill") {
        const data = await apiRequest<Inbox>("/api/ops/demo/inbox", { method: "POST" }, token);
        setInbox(data);
        setLoadError(false);
        if (data.failed?.length) {
          setError("The sandbox could not open " + data.failed.map(item => reasons[item.reason_code]).join(", ") + ". You can still practice these chats.");
        }
        return;
      }
      const chat = await apiRequest<{ chat_url: string }>("/api/ops/demo/" + mode, {
        method: "POST",
        body: JSON.stringify({ reason_code: reason, language }),
      }, token);
      window.location.assign(chat.chat_url);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not start the chat. Please try again.");
    } finally {
      starting.current = false;
      setBusy(null);
    }
  }

  const active = inbox?.items.filter(item => item.status === "active") ?? [];
  return (
    <div className="view-stack">
      <Panel title="Start a new chat" subtitle="Choose a failed delivery. The agent sends the first message.">
        <div className="form-grid">
          <label className="field">
            <span>Delivery issue</span>
            <select value={reason} onChange={e => setReason(e.target.value)} disabled={!!busy}>
              {Object.entries(reasons).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
            </select>
          </label>
          <label className="field">
            <span>Language</span>
            <select value={language} onChange={e => setLanguage(e.target.value)} disabled={!!busy}>
              {Object.entries(languages).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
            </select>
          </label>
          <div className="demo-start">
            <button className="primary" disabled={!!busy} onClick={() => void start("practice")}>
              {busy === "practice" ? "Starting…" : "Start practice chat"}
            </button>
            <small>Temporary chat with a fictional order. No courier updates.</small>
          </div>
          <div className="demo-start">
            <button className="secondary" disabled={!!busy || !inbox?.sandbox_enabled} onClick={() => void start("ndr")}>
              {busy === "ndr" ? "Creating…" : "Start sandbox chat"}
            </button>
            <small>{inbox && !inbox.sandbox_enabled ? "Sandbox access is unavailable." : "Creates a test shipment. Confirmed changes go to the sandbox."}</small>
          </div>
        </div>
        {error && <ErrorBlock message={error} />}
      </Panel>

      <Panel title="Active sandbox chats" subtitle="Find completed chats and handoffs in Conversations."
        actions={<div className="button-row">
          <button className="secondary compact" disabled={!!busy || !inbox?.sandbox_enabled} onClick={() => void start("refill")}>
            {busy === "refill" ? "Preparing…" : "Fill missing demo chats"}
          </button>
          <button className="quiet compact" disabled={!!busy} onClick={() => void refresh()}>Refresh</button>
        </div>}>
        {loadError ? <ErrorBlock message="Could not refresh active chats. Try Refresh." /> :
          !inbox ? <LoadingBlock label="Loading active chats…" /> :
          !active.length ? <div className="empty-state compact">No active sandbox chats. Start one above or fill the demo inbox.</div> :
          <div className="demo-inbox">
            {active.map(item => (
              <article className="demo-chat" key={item.conversation_id}>
                <div>
                  <strong>{reasons[item.reason_code] ?? reasonLabel(item.reason_code)}</strong>
                  <small>{languages[item.language] ?? item.language} · {item.awb}</small>
                </div>
                <p>{item.initial_message}</p>
                <div className="button-row">
                  <a className="primary compact link-button" href={item.chat_url} target="_blank" rel="noreferrer">Reply as customer</a>
                  <button className="quiet compact" onClick={() => onOpenConversation(item.conversation_id)}>View timeline</button>
                </div>
              </article>
            ))}
          </div>}
      </Panel>
    </div>
  );
}
