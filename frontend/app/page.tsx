"use client";

import { FormEvent, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { OpsConfig } from "@/lib/types";
import PublicPreview from "@/components/public-preview";
import AnalyticsView from "@/components/analytics-view";
import ConversationsView from "@/components/conversations-view";
import DemoView from "@/components/demo-view";
import LedgerView from "@/components/ledger-view";
import OverviewView from "@/components/overview-view";
import QueueView from "@/components/queue-view";
import SettingsView from "@/components/settings-view";

type ViewId =
  | "overview"
  | "queue"
  | "conversations"
  | "ledger"
  | "analytics"
  | "demo"
  | "settings";

type NavItem = {
  id: ViewId;
  label: string;
  group: string;
  title: string;
  description: string;
};

const NAV_ITEMS: NavItem[] = [
  {
    id: "overview",
    label: "Overview",
    group: "Operations",
    title: "Recovery overview",
    description: "Pilot performance, funnel, NDR reasons and honest metric status labels.",
  },
  {
    id: "queue",
    label: "NDR Queue",
    group: "Operations",
    title: "NDR queue",
    description: "Filter open delivery exceptions, inspect timeline evidence and route to a human.",
  },
  {
    id: "conversations",
    label: "Conversations",
    group: "Operations",
    title: "Conversations",
    description: "Inspect decisions, pending confirmations and take over for human replies.",
  },
  {
    id: "ledger",
    label: "Action Ledger",
    group: "Operations",
    title: "Action ledger",
    description: "Audit every TMS write, idempotency key, response and reconciliation result.",
  },
  {
    id: "analytics",
    label: "Analytics",
    group: "Insights",
    title: "Analytics & cost",
    description: "Time-ranged funnels, language outcomes, reason distribution and estimated cost model.",
  },
  {
    id: "demo",
    label: "Demo Lab",
    group: "Insights",
    title: "Demo Lab",
    description: "Run labelled scenarios against the real sandbox or the local timeout fixture.",
  },
  {
    id: "settings",
    label: "Settings & Integrations",
    group: "Configuration",
    title: "Settings & integrations",
    description: "TMS health, runtime configuration, cost rates and workflow guardrails.",
  },
];

const GROUPS = ["Operations", "Insights", "Configuration"];

function NavIcon({ id }: { id: ViewId }) {
  const paths: Record<ViewId, string> = {
    overview: "M3 3h7v7H3V3zm11 0h7v4h-7V3zM3 14h7v7H3v-7zm11-3h7v10h-7V11z",
    queue: "M4 5h16v3H4V5zm0 6h16v3H4v-3zm0 6h10v3H4v-3z",
    conversations: "M4 4h16v11H9l-5 4V4zm4 4h8v2H8V8zm0 4h5v2H8v-2z",
    ledger: "M6 3h10l4 4v14H6V3zm2 7h8v2H8v-2zm0 4h8v2H8v-2zm7-9v4h4",
    analytics: "M4 20V10h4v10H4zm6 0V4h4v16h-4zm6 0v-7h4v7h-4z",
    demo: "M9 3h6v2h2v4l4 9a2 2 0 0 1-2 3H5a2 2 0 0 1-2-3l4-9V5h2V3zm0 10h6l2 5H7l2-5z",
    settings: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zm9 4-2.1-.6a7 7 0 0 0-.7-1.7l1.1-1.9-2.1-2.1-1.9 1.1a7 7 0 0 0-1.7-.7L13 4h-3l-.6 2.1a7 7 0 0 0-1.7.7L5.8 5.7 3.7 7.8l1.1 1.9a7 7 0 0 0-.7 1.7L2 12v3l2.1.6a7 7 0 0 0 .7 1.7l-1.1 1.9 2.1 2.1 1.9-1.1a7 7 0 0 0 1.7.7L10 23h3l.6-2.1a7 7 0 0 0 1.7-.7l1.9 1.1 2.1-2.1-1.1-1.9a7 7 0 0 0 .7-1.7L22 15v-3z",
  };
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className="nav-icon">
      <path d={paths[id]} fill="currentColor" />
    </svg>
  );
}

export default function OpsPage() {
  const [token, setToken] = useState("");
  const [tokenInput, setTokenInput] = useState("");
  const [authError, setAuthError] = useState("");
  const [booting, setBooting] = useState(true);
  const [authBusy, setAuthBusy] = useState(false);
  const [activeView, setActiveView] = useState<ViewId>("overview");
  const [queueNeedsHuman, setQueueNeedsHuman] = useState(false);
  const [focusConversation, setFocusConversation] = useState<string | null>(null);
  const [ledgerAwb, setLedgerAwb] = useState<string | null>(null);

  useEffect(() => {
    const saved = window.sessionStorage.getItem("ops-token");
    if (!saved) {
      setBooting(false);
      return;
    }
    apiRequest<OpsConfig>("/api/ops/config", {}, saved)
      .then(() => {
        setTokenInput(saved);
        setToken(saved);
      })
      .catch(() => {
        window.sessionStorage.removeItem("ops-token");
        setAuthError("Your saved session token was rejected. Enter a valid ops token.");
      })
      .finally(() => setBooting(false));
  }, []);

  useEffect(() => {
    const hash = window.location.hash.replace("#", "");
    if (NAV_ITEMS.some((item) => item.id === hash)) {
      setActiveView(hash as ViewId);
    }
  }, []);

  async function connect(event: FormEvent) {
    event.preventDefault();
    const cleaned = tokenInput.trim();
    if (!cleaned) {
      setAuthError("Enter the ops access token.");
      return;
    }
    setAuthBusy(true);
    setAuthError("");
    try {
      await apiRequest<OpsConfig>("/api/ops/config", {}, cleaned);
      window.sessionStorage.setItem("ops-token", cleaned);
      setToken(cleaned);
    } catch (cause) {
      setAuthError(cause instanceof Error ? cause.message : "Could not reach the backend");
    } finally {
      setAuthBusy(false);
    }
  }

  function signOut() {
    window.sessionStorage.removeItem("ops-token");
    setToken("");
    setTokenInput("");
    setFocusConversation(null);
    setLedgerAwb(null);
  }

  function navigate(view: ViewId) {
    setActiveView(view);
    window.history.replaceState(null, "", `#${view}`);
  }

  function openQueue(needsHuman = false) {
    setQueueNeedsHuman(needsHuman);
    navigate("queue");
  }

  function openConversation(conversationId: string) {
    setFocusConversation(conversationId);
    navigate("conversations");
  }

  function openLedger(awb: string) {
    setLedgerAwb(awb);
    navigate("ledger");
  }

  if (booting) {
    return (
      <main className="login-shell">
        <div className="login-card small-card">
          <div className="brand-mark">D</div>
          <p className="eyebrow">DELLIVERY · LAST-MILE OPERATIONS</p>
          <h1>Opening console…</h1>
        </div>
      </main>
    );
  }

  if (!token) {
    return (
      <main className="login-shell">
        <div className="login-layout">
          <section className="login-card">
            <div className="brand-mark">D</div>
            <p className="eyebrow">DELLIVERY · LAST-MILE OPERATIONS</p>
            <h1>NDR recovery control center</h1>
            <p className="muted">
              Inspect NDR exceptions, human-supervised customer conversations, verified TMS write-backs and cost
              reporting. The ops token stays in this browser session only and is never logged.
            </p>
            <form onSubmit={connect}>
              <label htmlFor="ops-token">Ops access token</label>
              <input
                id="ops-token"
                type="password"
                autoComplete="current-password"
                value={tokenInput}
                onChange={(event) => setTokenInput(event.target.value)}
                placeholder="Enter OPS_API_TOKEN"
              />
              <button className="primary full" type="submit" disabled={authBusy}>
                {authBusy ? "Verifying…" : "Open console"}
              </button>
            </form>
            <PublicPreview />
            {authError && <p className="error" role="alert">{authError}</p>}
            <p className="login-footnote">
              Evaluator keys are never shown in this console. TMS writes require explicit customer confirmation.
            </p>
          </section>
          <aside className="login-aside">
            <p className="eyebrow">PILOT GUARDRAILS</p>
            <h2>Human-supervised recovery, not blind automation.</h2>
            <ul>
              <li>STOP opt-outs are honored before any TMS write and permanently suppress the customer.</li>
              <li>At most one reminder per conversation; any customer reply cancels it.</li>
              <li>No refunds, discounts or free-delivery promises.</li>
              <li>Writes are verified against the TMS timeline; ambiguous outcomes become human review.</li>
              <li>Simulator traffic is labelled separately from live provider messaging.</li>
            </ul>
          </aside>
        </div>
      </main>
    );
  }

  const current = NAV_ITEMS.find((item) => item.id === activeView) ?? NAV_ITEMS[0];

  return (
    <div className="console-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-mark small">D</div>
          <div>
            <strong>Dellivery</strong>
            <span>NDR recovery console</span>
          </div>
        </div>
        <nav className="sidebar-nav" aria-label="Console views">
          {GROUPS.map((group) => (
            <div className="nav-group" key={group}>
              <span className="nav-group-label">{group}</span>
              {NAV_ITEMS.filter((item) => item.group === group).map((item) => (
                <button
                  key={item.id}
                  className={`nav-item ${activeView === item.id ? "active" : ""}`}
                  onClick={() => {
                    if (item.id === "queue") setQueueNeedsHuman(false);
                    if (item.id === "ledger") setLedgerAwb(null);
                    navigate(item.id);
                  }}
                >
                  <NavIcon id={item.id} />
                  <span>{item.label}</span>
                </button>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          <button className="quiet compact sidebar-signout" onClick={signOut}>
            Sign out
          </button>
        </div>
      </aside>

      <div className="console-main">
        <header className="console-topbar">
          <div className="topbar-title">
            <p className="eyebrow">{current.group.toUpperCase()}</p>
            <h1>{current.title}</h1>
            <p className="muted">{current.description}</p>
          </div>
          <div className="top-actions">
            <span className="channel-badge" title="Customer turns are simulator/evaluator traffic; no WhatsApp provider is configured.">
              Simulator channel
            </span>
            <span className="heading-date">
              {new Intl.DateTimeFormat("en-IN", { dateStyle: "medium" }).format(new Date())}
            </span>
            <button className="secondary compact top-signout" onClick={signOut}>
              Sign out
            </button>
          </div>
        </header>

        <main className="console-content">
          {activeView === "overview" && (
            <OverviewView
              token={token}
              onOpenQueue={openQueue}
              onOpenAnalytics={() => navigate("analytics")}
            />
          )}
          {activeView === "queue" && (
            <QueueView
              token={token}
              initialNeedsHuman={queueNeedsHuman}
              onOpenConversation={openConversation}
            />
          )}
          {activeView === "conversations" && (
            <ConversationsView
              token={token}
              focusConversationId={focusConversation}
              onFocusConsumed={() => setFocusConversation(null)}
              onOpenLedger={openLedger}
            />
          )}
          {activeView === "ledger" && <LedgerView token={token} presetAwb={ledgerAwb} />}
          {activeView === "analytics" && <AnalyticsView token={token} />}
          {activeView === "demo" && <DemoView token={token} onOpenConversation={openConversation} />}
          {activeView === "settings" && <SettingsView token={token} />}
        </main>
        <footer className="console-footer">
          Human-supervised automation · STOP requests are always honored · No discounts or refunds are promised ·
          TMS writes are verified, never assumed
        </footer>
      </div>
    </div>
  );
}
