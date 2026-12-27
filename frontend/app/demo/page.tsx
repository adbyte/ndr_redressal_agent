"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Panel, StatusPill, reasonLabel } from "@/components/ui";
import { apiRequest } from "@/lib/api";

type DemoCase = {
  shipment: { awb: string; brand: string; reason_code: string; city: string };
  conversation_status: string;
  messages: { role: string; text: string }[];
  action: { type: string; status: string; date: string | null; slot: string | null };
  timeline: string[];
};

const views = ["NDR queue", "Conversation", "Action ledger", "Timeline"] as const;
const eventLabels: Record<string, string> = {
  "ndr.received": "Failed delivery received",
  "tms.write_attempted": "Reschedule sent to the simulated TMS",
  "tms.write_unknown": "Courier response could not be verified",
  "demo.fixture_simulated": "Simulation completed",
};

export default function GuestConsole() {
  const [view, setView] = useState<(typeof views)[number]>("NDR queue");
  const [demo, setDemo] = useState<DemoCase>();
  const [failed, setFailed] = useState(false);
  const [run, setRun] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest<{ case: DemoCase }>("/api/preview", { method: "POST", signal: controller.signal })
      .then((data) => {
        if (!data.case) throw new Error("Demo case unavailable");
        setDemo(data.case);
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    return () => controller.abort();
  }, [run]);

  function restart() {
    setDemo(undefined);
    setFailed(false);
    setView("NDR queue");
    setRun((previous) => previous + 1);
  }

  return (
    <div className="console-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-mark small">D</div>
          <div><strong>Dellivery</strong><span>Guest console</span></div>
        </div>
        <nav className="sidebar-nav" aria-label="Demo console views">
          <div className="nav-group">
            {views.map((option) => (
              <button key={option} className={`nav-item${option === view ? " active" : ""}`}
                aria-current={option === view ? "page" : undefined} onClick={() => setView(option)}>
                {option}
              </button>
            ))}
          </div>
        </nav>
      </aside>
      <div className="console-main">
        <header className="console-topbar">
          <div className="topbar-title">
            <h1>{view}</h1>
            <p className="muted">Public demo · one simulated shipment. No customer records or live courier actions.</p>
          </div>
          <div className="top-actions">
            <button className="secondary compact" onClick={restart} disabled={!demo && !failed}>
              {failed ? "Retry demo" : "Replay case"}
            </button>
            <Link className="secondary compact" href="/">Back to home</Link>
          </div>
        </header>
        <main className="console-content">
          {!demo && <p role="status">{failed ? "The demo could not load. Try again." : "Running the demo scenario…"}</p>}
          {demo && view === "NDR queue" && (
            <Panel title="Failed delivery" subtitle={`${demo.shipment.brand} · ${demo.shipment.city}`}>
              <p><strong>{demo.shipment.awb}</strong></p>
              <p>{reasonLabel(demo.shipment.reason_code)} · <StatusPill value={demo.conversation_status} /></p>
              <p>The customer agreed to another attempt. The simulated courier timed out, so the case needs review.</p>
              <button className="primary" onClick={() => setView("Conversation")}>Open conversation</button>
            </Panel>
          )}
          {demo && view === "Conversation" && (
            <Panel title="Customer conversation" subtitle={demo.shipment.awb}>
              {demo.messages.map((message, index) => (
                <section className="subsection" key={index}>
                  <h3>{message.role === "customer" ? "Customer" : "Dellivery support"}</h3>
                  <p>{message.text}</p>
                </section>
              ))}
              <button className="secondary" onClick={() => setView("Action ledger")}>Inspect recovery action</button>
            </Panel>
          )}
          {demo && view === "Action ledger" && (
            <Panel title="Reschedule request" subtitle={demo.shipment.awb}>
              <p><StatusPill value={demo.action.status} /></p>
              <p>Requested delivery: {demo.action.date} · {demo.action.slot}</p>
              <p>The TMS did not confirm the requested change. The shipment was handed off for review.</p>
              <button className="secondary" onClick={() => setView("Timeline")}>View event timeline</button>
            </Panel>
          )}
          {demo && view === "Timeline" && (
            <Panel title="Recovery events" subtitle={demo.shipment.awb}>
              <ol>{demo.timeline.map((event, index) => (
                <li key={index}>{eventLabels[event] ?? reasonLabel(event.replaceAll(".", "_"))}</li>
              ))}</ol>
            </Panel>
          )}
        </main>
      </div>
    </div>
  );
}
