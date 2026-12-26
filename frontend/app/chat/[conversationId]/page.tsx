"use client";

import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import { apiRequest } from "@/lib/api";

type ChatMessage = { role: string; actor: string; text: string; created_at: string };
type Chat = {
  conversation_id: string;
  status: string;
  proposal_version?: number;
  reply_options?: string[];
  channel?: string;
  channel_notice?: string;
  language?: string;
  human_takeover?: boolean;
  messages: ChatMessage[];
};

export default function CustomerChatPage() {
  const params = useParams<{ conversationId: string }>();
  const conversationId = params.conversationId;
  const [chat, setChat] = useState<Chat | null>(null);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);

  const [outgoing, setOutgoing] = useState("");
  const room = useRef<HTMLDivElement>(null);
  const sequence = useRef(0);
  const busy = useRef(false);
  const draftVersion = useRef<number | null>(null);

  const refresh = useCallback(async () => {
    const request = ++sequence.current;
    try {
      const next = await apiRequest<Chat>(`/api/chat/${encodeURIComponent(conversationId)}`);
      if (request === sequence.current) setChat(next);
    } catch (cause) {
      if (request === sequence.current) setError(cause instanceof Error ? cause.message : "Could not load this conversation");
    }
  }, [conversationId]);

  useEffect(() => {
    const poll = async () => {
      if (!document.hidden && !busy.current) await refresh();
    };
    void poll();
    const timer = window.setInterval(poll, 8000);
    document.addEventListener("visibilitychange", poll);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", poll);
    };
  }, [refresh]);

  useEffect(() => {
    const list = room.current;
    if (list) list.scrollTop = list.scrollHeight;
  }, [chat?.messages.length, outgoing]);

  async function submit(value: string, version: number) {
    if (!value || busy.current || !chat) return;
    busy.current = true;
    sequence.current++;
    setError("");
    setSending(true);
    setOutgoing(value);
    setText("");
    try {
      await apiRequest('/api/chat/' + encodeURIComponent(conversationId) + '/messages', {
        method: "POST",
        headers: { "X-Proposal-Version": String(version) },
        body: JSON.stringify({ text: value }),
      });
      await refresh();
    } catch (cause) {
      await refresh();
      setError(cause instanceof Error ? cause.message : "Check the latest messages before trying again.");
    } finally {
      draftVersion.current = null;
      busy.current = false;
      setSending(false);
      setOutgoing("");
    }
  }

  function send(event: FormEvent) {
    event.preventDefault();
    void submit(text.trim(), draftVersion.current ?? chat?.proposal_version ?? 0);
  }

  const confirmText = ({ hi: "हाँ, सही है", ta: "ஆம், சரி", hinglish: "Haan, theek hai" } as Record<string,string>)[chat?.language ?? ""] ?? "Yes, confirm";
  const optedOut = chat?.status === "opted_out";

  return (
    <main className="chat-page">
      <section className="chat-card">
        <header className="chat-header">
          <div className="brand-mark small">D</div>
          <div>
            <strong>Dellivery support</strong>
            <span>Delivery assistance</span>
          </div>
          <span className="secure-label">{chat?.channel === "practice" ? "Practice" : "Web chat"}</span>
        </header>
        <div className="chat-intro">
          <span className="eyebrow">DELIVERY UPDATE</span>
          <h1>Let&apos;s get your delivery sorted</h1>
          <p>
            Share only the details needed for your delivery.
          </p>
        </div>
        <p className="chat-channel-note">
          {chat?.channel_notice ?? "Web chat simulator — messages are not sent through WhatsApp."}
        </p>
        <div ref={room} className="customer-messages" aria-live="polite">
          {chat?.messages.map((message, index) => (
            <div
              key={`${message.created_at}-${index}`}
              className={`customer-message ${message.role === "customer" ? "mine" : "theirs"}`}
            >
              <p>{message.text}</p>
              <time>
                {new Date(message.created_at).toLocaleTimeString("en-IN", {
                  hour: "2-digit",
                  minute: "2-digit",
                })}
              </time>
            </div>
          ))}
          {outgoing && <>
            <div className="customer-message mine"><p>{outgoing}</p></div>
            <div role="status" className="customer-message theirs">{chat?.human_takeover ? "Sending…" : "Checking your request…"}</div>
          </>}
          {!chat?.messages.length && <div className="empty-state">Loading your conversation…</div>}
          {chat?.human_takeover && (
            <div className="handoff-banner">Your conversation has been passed to support.</div>
          )}
          {chat?.status === "needs_human" && !chat.human_takeover && (
            <div className="handoff-banner">Our operations team will review this conversation.</div>
          )}
          {chat?.status === "resolved" && (
            <div className="handoff-banner">{chat.channel === "practice" ? "Practice complete. No shipment was changed." : "Your delivery update is confirmed."}</div>
          )}
          {optedOut && (
            <div className="handoff-banner">You are opted out of further delivery messages.</div>
          )}
        </div>
        {chat && !sending && !text && (!!chat.proposal_version || !!chat.reply_options?.length) && (
          <div className="chat-choices">
            {(chat.proposal_version ? [confirmText] : chat.reply_options ?? []).map((option) => (
              <button key={option} className="secondary compact" onClick={() => void submit(option, chat.proposal_version ?? 0)}>{option}</button>
            ))}
          </div>
        )}
        <form className="customer-reply" onSubmit={send}>
          <textarea
            value={text}
            onChange={(event) => {
              if (!text) draftVersion.current = chat?.proposal_version ?? 0;
              setText(event.target.value);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }}
            placeholder="Type your reply…"
            aria-label="Your reply"
            disabled={optedOut || !chat} readOnly={sending}
          />
          <button className="primary" disabled={sending || !text.trim() || optedOut}>
            {sending ? "Sending…" : "Send"}
          </button>
        </form>
        {error && <p className="error chat-error">{error}</p>}
        <p className="chat-footnote">Reply STOP at any time to opt out.</p>
      </section>
    </main>
  );
}
