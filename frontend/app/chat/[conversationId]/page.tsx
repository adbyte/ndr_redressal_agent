"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { apiRequest } from "@/lib/api";

type ChatMessage = { role: string; actor: string; text: string; created_at: string };
type Chat = {
  conversation_id: string;
  status: string;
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

  const refresh = useCallback(async () => {
    try {
      const next = await apiRequest<Chat>(`/api/chat/${encodeURIComponent(conversationId)}`);
      setChat(next);
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load this conversation");
    }
  }, [conversationId]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 2500);
    return () => window.clearInterval(timer);
  }, [refresh]);

  async function send(event: FormEvent) {
    event.preventDefault();
    const value = text.trim();
    if (!value) return;
    setSending(true);
    try {
      await apiRequest(`/api/chat/${encodeURIComponent(conversationId)}/messages`, {
        method: "POST",
        body: JSON.stringify({ text: value }),
      });
      setText("");
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Message could not be sent");
    } finally {
      setSending(false);
    }
  }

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
          <span className="secure-label">Secure chat</span>
        </header>
        <div className="chat-intro">
          <span className="eyebrow">DELIVERY UPDATE</span>
          <h1>Let&apos;s get your delivery sorted</h1>
          <p>
            Share only the information needed to resolve this delivery. We never promise discounts or refunds.
          </p>
        </div>
        <p className="chat-channel-note">
          {chat?.channel_notice ?? "Web chat simulator — messages are not sent through WhatsApp."}
        </p>
        <div className="customer-messages" aria-live="polite">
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
          {!chat?.messages.length && <div className="empty-state">Loading your conversation…</div>}
          {chat?.human_takeover && (
            <div className="handoff-banner">A support specialist has joined this conversation.</div>
          )}
          {chat?.status === "needs_human" && !chat.human_takeover && (
            <div className="handoff-banner">Our operations team will review this conversation.</div>
          )}
          {chat?.status === "resolved" && (
            <div className="handoff-banner">Your delivery update is confirmed.</div>
          )}
          {optedOut && (
            <div className="handoff-banner">You are opted out of further delivery messages.</div>
          )}
        </div>
        <form className="customer-reply" onSubmit={send}>
          <textarea
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder="Type your reply…"
            aria-label="Your reply"
            disabled={optedOut}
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
