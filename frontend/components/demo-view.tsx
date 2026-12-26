"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
import type { DemoRun, DemoScenario, OpsConfig } from "@/lib/types";
import {
  DetailList,
  ErrorBlock,
  InlineNotice,
  JsonBlock,
  LoadingBlock,
  Panel,
  StatusPill,
  formatDateTime,
  prettyKey,
  reasonLabel,
} from "@/components/ui";

type ScenarioCatalog = { scenarios: DemoScenario[]; live_enabled: boolean };

type CreatedDemo = {
  mode: string;
  label: string;
  awb: string;
  ndr_id: string;
  reason_code: string;
  language: string;
  conversation_id: string;
  initial_message: string | null;
  chat_url: string;
};
type InboxCase = Pick<CreatedDemo, "awb" | "reason_code" | "language" | "conversation_id" | "initial_message" | "chat_url"> & {
  status: string;
};
type DemoInbox = { items: InboxCase[]; failed?: { reason_code: string; language: string }[] };

export default function DemoView({
  token,
  onOpenConversation,
}: {
  token: string;
  onOpenConversation: (conversationId: string) => void;
}) {
  const [catalog, setCatalog] = useState<ScenarioCatalog | null>(null);
  const [config, setConfig] = useState<OpsConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [runningId, setRunningId] = useState<string | null>(null);
  const [result, setResult] = useState<DemoRun | null>(null);
  const [creating, setCreating] = useState(false);
  const [created, setCreated] = useState<CreatedDemo | null>(null);
  const [inbox, setInbox] = useState<DemoInbox>({ items: [] });
  const [preparingInbox, setPreparingInbox] = useState(false);
  const [reasonCode, setReasonCode] = useState("ADDRESS_ISSUE");
  const [language, setLanguage] = useState("hi");
  const [customerName, setCustomerName] = useState("Demo Customer");

  const loadCatalog = useCallback(async () => {
    setLoading(true);
    try {
      const [scenarioData, configData, inboxData] = await Promise.all([
        apiRequest<ScenarioCatalog>("/api/ops/demo/scenarios", {}, token),
        apiRequest<OpsConfig>("/api/ops/config", {}, token),
        apiRequest<DemoInbox>("/api/ops/demo/inbox", {}, token),
      ]);
      setCatalog(scenarioData);
      setConfig(configData);
      setInbox(inboxData);
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load Demo Lab");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog]);

  async function runScenario(scenario: DemoScenario) {
    if (!window.confirm(
      scenario.mode === "live_sandbox"
        ? "This creates a fresh sandbox NDR and performs real TMS write-backs. Continue?"
        : "This runs a local fixture simulation only (no TMS write). Continue?",
    )) {
      return;
    }
    setRunningId(scenario.id);
    setError("");
    setResult(null);
    try {
      const next = await apiRequest<DemoRun>(
        "/api/ops/demo/run",
        { method: "POST", body: JSON.stringify({ scenario_id: scenario.id }) },
        token,
      );
      setResult(next);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Demo scenario failed");
    } finally {
      setRunningId(null);
    }
  }

  async function createDemoNdr(event: FormEvent) {
    event.preventDefault();
    setCreating(true);
    setError("");
    setCreated(null);
    try {
      const next = await apiRequest<CreatedDemo>(
        "/api/ops/demo/ndr",
        {
          method: "POST",
          body: JSON.stringify({
            reason_code: reasonCode,
            language,
            customer_name: customerName.trim() || "Demo Customer",
          }),
        },
        token,
      );
      setCreated(next);
      setInbox(await apiRequest<DemoInbox>("/api/ops/demo/inbox", {}, token));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not create a fresh sandbox NDR");
    } finally {
      setCreating(false);
    }
  }

  async function prepareInbox() {
    setPreparingInbox(true);
    setError("");
    try {
      const next = await apiRequest<DemoInbox>("/api/ops/demo/inbox", { method: "POST" }, token);
      setInbox(next);
      if (next.failed?.length) {
        setError("Some sandbox cases could not be created. The chats below are ready. Try again to fill the missing cases.");
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not prepare the demo inbox");
    } finally {
      setPreparingInbox(false);
    }
  }

  if (loading && !catalog) return <LoadingBlock label="Loading Demo Lab scenarios…" />;

  return (
    <div className="view-stack">
      {error && <ErrorBlock message={error} />}

      <Panel
        title="Customer demo inbox"
        subtitle="Open a failed delivery and reply as the customer. The agent has already sent the first message in the chat simulator."
      >
        <div className="button-row">
          <button className="primary" onClick={() => void prepareInbox()} disabled={preparingInbox || !catalog?.live_enabled}>
            {preparingInbox ? "Opening sandbox conversations…" : "Prepare demo inbox"}
          </button>
          <button className="secondary" onClick={() => void loadCatalog()} disabled={loading || preparingInbox}>
            Refresh
          </button>
        </div>
        {inbox.items.length === 0 && <p className="muted">Prepare sample failed deliveries in English, Hindi, Hinglish, and Tamil.</p>}
        <div className="scenario-grid">
          {inbox.items.map((item) => (
            <article className="result-card" key={item.conversation_id}>
              <div className="mini-card-head">
                <div>
                  <strong>{reasonLabel(item.reason_code)}</strong>
                  <small>{item.awb} · {item.language.toUpperCase()}</small>
                </div>
                <StatusPill value={item.status} />
              </div>
              <p>{item.initial_message ?? "This conversation was routed to operations."}</p>
              <div className="button-row">
                <a className="primary compact link-button" href={item.chat_url} target="_blank" rel="noreferrer">Reply as customer</a>
                <button className="secondary compact" onClick={() => onOpenConversation(item.conversation_id)}>View timeline</button>
              </div>
            </article>
          ))}
        </div>
      </Panel>
      {catalog && !catalog.live_enabled && (
        <InlineNotice tone="danger">
          Live sandbox scenarios are disabled because `TMS_API_KEY` or `APP_ENCRYPTION_KEY` is not configured.
          Only the local timeout fixture can run.
        </InlineNotice>
      )}

      <div className="split-grid">
        <Panel
          title="Create a fresh sandbox NDR"
          subtitle="Runs a real sandbox creation, then opens a conversation you can drive from the simulator chat"
        >
          <form className="form-grid" onSubmit={createDemoNdr}>
            <label className="field">
              <span>Reason code</span>
              <select value={reasonCode} onChange={(event) => setReasonCode(event.target.value)}>
                {(config?.reasons ?? ["CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "COD_NOT_READY", "CUSTOMER_REFUSED", "FUTURE_DELIVERY_REQUESTED"]).map(
                  (item) => (
                    <option key={item} value={item}>{reasonLabel(item)}</option>
                  ),
                )}
              </select>
            </label>
            <label className="field">
              <span>Language</span>
              <select value={language} onChange={(event) => setLanguage(event.target.value)}>
                {(config?.languages ?? ["en", "hi", "hinglish", "ta"]).map((item) => (
                  <option key={item} value={item}>{item.toUpperCase()}</option>
                ))}
              </select>
            </label>
            <label className="field field-wide">
              <span>Customer name (non-real demo)</span>
              <input value={customerName} onChange={(event) => setCustomerName(event.target.value)} maxLength={80} />
            </label>
            <div className="form-actions">
              <button className="primary" type="submit" disabled={creating || !config || !catalog?.live_enabled}>
                {creating ? "Creating in sandbox…" : "Create live sandbox NDR"}
              </button>
            </div>
          </form>
          {created && (
            <div className="result-card">
              <div className="mini-card-head">
                <div>
                  <p className="eyebrow">FRESH SANDBOX NDR</p>
                  <strong className="mono">{created.awb}</strong>
                  <small>{created.label}</small>
                </div>
                <span className="row-flag flag-live">live sandbox</span>
              </div>
              <DetailList
                items={[
                  ["NDR ID", created.ndr_id],
                  ["Reason", reasonLabel(created.reason_code)],
                  ["Language", created.language.toUpperCase()],
                  ["Opening message", created.initial_message || "—"],
                ]}
              />
              <div className="button-row">
                <button className="secondary compact" onClick={() => onOpenConversation(created.conversation_id)}>
                  Inspect conversation →
                </button>
                <a className="quiet compact link-button" href={created.chat_url} target="_blank" rel="noreferrer">
                  Open simulator chat ↗
                </a>
              </div>
            </div>
          )}
        </Panel>

        <Panel title="What the Demo Lab proves" subtitle="Safe evaluation without fake TMS claims">
          <ul className="check-list">
            <li>Hinglish, Hindi and Tamil customer turns flow through the same deterministic workflow.</li>
            <li>Pincode serviceability is checked by the real sandbox before an address update is proposed.</li>
            <li>Every write requires explicit customer confirmation and uses an idempotency key.</li>
            <li>Timeline verification decides verified success versus human review; timeouts never claim success.</li>
            <li>STOP takes precedence, suppresses locally, and still records TMS opt-out failures.</li>
            <li>Exactly one reminder is sent; later replies or stale schedules never trigger another.</li>
          </ul>
        </Panel>
      </div>

      <Panel
        title="Scenario catalog"
        subtitle={`${catalog?.scenarios.length ?? 0} scenarios · ${catalog?.scenarios.filter((item) => item.mode === "live_sandbox").length ?? 0} live sandbox · ${catalog?.scenarios.filter((item) => item.mode === "fixture_simulated").length ?? 0} local fixture`}
      >
        <div className="scenario-grid">
          {(catalog?.scenarios ?? []).map((scenario) => {
            const live = scenario.mode === "live_sandbox";
            const disabled = Boolean(runningId) || (live && !catalog?.live_enabled);
            return (
              <article className="scenario-card" key={scenario.id}>
                <div className="scenario-top">
                  <span className={`mode-badge ${live ? "mode-live" : "mode-fixture"}`}>
                    {live ? "Live sandbox" : "Local fixture"}
                  </span>
                  <span className="mono small-text">{scenario.language.toUpperCase()}</span>
                </div>
                <h3>{scenario.title}</h3>
                <p>{scenario.description}</p>
                <p className="scenario-label">{scenario.label}</p>
                <div className="scenario-turns">
                  {scenario.turns.length > 0 ? (
                    scenario.turns.map((turn, index) => (
                      <span key={`${scenario.id}-turn-${index}`}>{turn}</span>
                    ))
                  ) : (
                    <span>{scenario.reminder ? "No customer reply · reminder worker runs" : "Opening only"}</span>
                  )}
                </div>
                <div className="scenario-footer">
                  <span className="small-text">{reasonLabel(scenario.reason_code)}</span>
                  <button
                    className={live ? "primary compact" : "secondary compact"}
                    onClick={() => void runScenario(scenario)}
                    disabled={disabled}
                  >
                    {runningId === scenario.id ? "Running…" : live ? "Run live sandbox" : "Run local simulation"}
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      </Panel>

      {runningId && <LoadingBlock label="Running scenario through the real workflow…" />}

      {result && (
        <Panel
          title={`Result · ${result.title}`}
          subtitle={result.description}
          actions={
            <div className="button-row">
              <button className="secondary compact" onClick={() => onOpenConversation(result.conversation_id)}>
                Inspect conversation →
              </button>
              <a className="secondary compact link-button" href={`/chat/${result.conversation_id}`} target="_blank" rel="noreferrer">
                Simulator chat ↗
              </a>
            </div>
          }
        >
          <InlineNotice tone={result.mode === "live_sandbox" ? "info" : "warn"}>
            <strong>{result.mode === "live_sandbox" ? "Live sandbox execution:" : "Local fixture simulation:"}</strong>{" "}
            {result.label}. AWB <span className="mono">{result.awb}</span>
            {result.ndr_id ? ` · NDR ${result.ndr_id}` : ""}
          </InlineNotice>

          <div className="result-summary">
            <DetailList
              items={[
                ["Mode", result.mode],
                ["AWB", result.awb],
                ["Conversation", <span className="mono" key="conversation">{result.conversation_id}</span>],
                ["Final status", <StatusPill value={result.final_state.status} key="status" />],
                ["Phase", prettyKey(result.final_state.phase)],
                ["Language", result.final_state.language.toUpperCase()],
                ["Human takeover", result.final_state.human_takeover ? "Yes" : "No"],
                ["Opted out", result.final_state.opted_out ? "Yes" : "No"],
                ["Reminders sent", String(result.final_state.reminder_count)],
                ["Missing fields", result.final_state.missing_fields.length ? result.final_state.missing_fields.join(", ") : "None"],
              ]}
            />
          </div>

          <div className="subsection">
            <h3>Step-by-step transcript</h3>
            <div className="demo-steps">
              {result.steps.map((step, index) => (
                <article className="demo-step" key={`${result.conversation_id}-step-${index}`}>
                  <div className="demo-step-head">
                    <span className="step-index">{index + 1}</span>
                    <strong>{step.customer_message ?? (step.reminder_sent ? "Reminder worker" : "Initial outreach")}</strong>
                    {step.status && <StatusPill value={step.status} />}
                  </div>
                  {step.assistant_messages.map((message, messageIndex) => (
                    <div className="assistant-bubble" key={`${index}-message-${messageIndex}`}>
                      {message}
                    </div>
                  ))}
                  {!step.assistant_messages.length && <p className="muted">No assistant reply.</p>}
                  <div className="step-meta">
                    {step.phase && <span>Phase: {prettyKey(step.phase)}</span>}
                    {step.language && <span>Language: {step.language.toUpperCase()}</span>}
                    {step.reminder_sent && <span>Reminder sent</span>}
                    {step.missing_fields && step.missing_fields.length > 0 && (
                      <span>Missing: {step.missing_fields.join(", ")}</span>
                    )}
                  </div>
                  {step.pending_action && (
                    <div className="code-panel">
                      <span className="code-label">Pending action (redacted)</span>
                      <JsonBlock value={step.pending_action} />
                    </div>
                  )}
                  {step.actions && step.actions.length > 0 && (
                    <div className="step-actions">
                      {step.actions.map((action) => (
                        <span key={action.id} className="action-chip">
                          {reasonLabel(action.action_type)} · {action.status_label}
                        </span>
                      ))}
                    </div>
                  )}
                </article>
              ))}
            </div>
          </div>

          <div className="split-grid">
            <div className="subsection">
              <h3>Actions ({result.actions.length})</h3>
              {result.actions.map((action) => (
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
              {!result.actions.length && <div className="empty-state compact">No write was attempted.</div>}
            </div>
            <div className="subsection">
              <h3>Timeline events ({result.timeline.length})</h3>
              <div className="timeline-list">
                {result.timeline.slice(-8).map((event) => (
                  <div className="timeline-event" key={event.id}>
                    <div className="timeline-marker" />
                    <div>
                      <strong>{prettyKey(event.event_type)}</strong>
                      <time>{formatDateTime(event.created_at)}</time>
                    </div>
                  </div>
                ))}
                {!result.timeline.length && <div className="empty-state compact">No timeline events.</div>}
              </div>
            </div>
          </div>
        </Panel>
      )}
    </div>
  );
}
