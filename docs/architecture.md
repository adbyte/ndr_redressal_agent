# Architecture

## Summary

Dellivery NDR Recovery is a modular monolith pilot for human-supervised recovery of
non-delivery reports (NDRs). It combines a FastAPI backend, a deterministic
multilingual conversation workflow, a TMS adapter that verifies writes against the
shipment timeline, and a responsive Next.js operations console with a customer web
chat simulator.

The pilot deliberately does **not** use an autonomous agent swarm. The decision
engine is a deterministic state machine with explicit policy checks, localized
templates, structured payloads and auditable transitions. An optional
provider-neutral interpretation layer (`app/llm.py`) can be enabled for unresolved
text: deterministic rules always execute first and remain authoritative, models
only propose strict validated intent/entities, and hosted providers never receive
address-like text or unredacted PII.

## Logical architecture

```mermaid
flowchart LR
    TMS[Dellivery TMS sandbox<br/>/v1/ndr, /v1/shipments, writes] <-->|poll, webhook,<br/>write, verify| API
    subgraph Backend[FastAPI backend]
        API[main.py<br/>routes, auth, rate limits]
        WF[workflow.py<br/>state machine, policy, actions]
        LLM[llm.py<br/>provider-neutral interpretation]
        REC[reconcile.py<br/>timeline verification]
        TMSClient[tms.py<br/>retries, limiter, circuit breaker]
        SEC[security.py<br/>Fernet, HMAC redaction, ops token]
        ANA[analytics.py<br/>metrics, cost model]
        DEMO[demo.py<br/>scenarios]
        INT[integration_state.py<br/>sync health]
        DB[(SQLite / PostgreSQL)]
        API --> WF
        API --> ANA
        API --> DEMO
        WF --> REC
        WF --> LLM
        LLM -.->|optional redacted<br/>local/hosted| Models[Ollama / hosted Gemini]
        WF --> TMSClient
        API --> TMSClient
        WF --> SEC
        API --> SEC
        API --> INT
        WF --> DB
        API --> DB
        ANA --> DB
        REC --> DB
    end
    Console[Next.js ops console<br/>sidebar views] -->|X-Ops-Token| API
    Chat[Customer web chat simulator] -->|public chat API| API
    Eval[Evaluation harness] -->|feature-gated eval API| API
    Worker[In-process loop /<br/>same image as worker] -->|poll, reminders,<br/>reconcile| WF
```

### Runtime services

| Process | Command / role | Notes |
|---|---|---|
| Backend API | `uvicorn app.main:app --app-dir backend` | Serves ops, chat, evaluator-gated hooks, webhooks and health endpoints. Runs polling, reminder and reconciliation loops in-process only when `INPROCESS_WORKERS=true` (local default). |
| Background worker | `python -m app.worker` | Dedicated process running TMS polling, one-shot reminders and action reconciliation against the shared database/config. Set `INPROCESS_WORKERS=false` on the API when running it. |
| Frontend | `npm run dev` / `next build` in `frontend/` | Next.js App Router, client components, no external chart library. |
| Database | SQLite locally, PostgreSQL for deployment | Alembic migrations in `backend/migrations/`. |
| TMS sandbox | `https://d2fx6o52qv8n2b.cloudfront.net` | All live writes and reads use the real sandbox; no TMS responses are fabricated in Demo Lab live scenarios. |

## Module responsibilities

| Path | Responsibility |
|---|---|
| `backend/app/main.py` | FastAPI app, request context/request IDs, error envelope, CORS, body-size and public-traffic limits, ops auth, NDR/chat/eval/webhook/analytics/demo routes, optional in-process loop startup, TMS sync health updates. |
| `backend/app/worker.py` | Persistent background worker (`python -m app.worker`): TMS polling, reminder delivery and pending-action reconciliation loops sharing the database and configuration with the API. |
| `backend/app/workflow.py` | Conversation state machine, language detection, multilingual copy, intent/entity extraction, guardrails (STOP precedence, one reminder, no promises, confirmation), date/slot rules, TMS action execution, local opt-out suppression, reminder sending, action reconciliation, model fallback/application/handoff, repeated-unresolved handoff. |
| `backend/app/llm.py` | Provider-neutral `LLMProvider` interface with `DeterministicProvider`, optional local `OllamaProvider`, optional hosted `GeminiProvider`/`HostedProvider`, deterministic redaction/address-like guard, strict `IntentInterpretation` Pydantic contract, one constrained repair retry, safe attempt metadata and non-secret configuration status. |
| `backend/app/tms.py` | Async TMS client: API-key header, per-key sliding-window rate limiter, bounded retry/backoff, `Retry-After` handling, circuit breaker, paginated NDR listing, shipment lookup, pincode serviceability, sandbox NDR creation, idempotency-keyed writes, error mapping. |
| `backend/app/reconcile.py` | Confirms an action from the shipment projection/timeline (`REATTEMPT_SCHEDULED`, `ADDRESS_UPDATED`, prepaid/payment link, `RTO_CONFIRMED`, `CUSTOMER_OPTED_OUT`). A successful HTTP status alone is not success. |
| `backend/app/models.py` | SQLAlchemy models, `EncryptedJSON` type decorator, UTC timestamp helper. |
| `backend/app/security.py` | Fernet encryption/decryption, HMAC customer key hashing, PII masking, constant-time ops token check. |
| `backend/app/serializers.py` | Redaction-safe operator serializers for shipments, conversations, messages, actions and timeline events. |
| `backend/app/analytics.py` | Time-ranged overview, funnel, reason distribution, language outcomes, volume/trend series, action outcomes and cost model. Every metric includes definition and range metadata and an actual/estimated/unavailable status. |
| `backend/app/metrics.py` | In-process counters and labeled metrics snapshot (since process start). |
| `backend/app/integration_state.py` | Persistent TMS sync health state and last success/failure detail. |
| `backend/app/demo.py` | Demo Lab scenario catalog, fresh sandbox NDR creation, live scenario runner and clearly labeled local fixture simulation. |
| `backend/app/schemas.py` | Pydantic request models and bounds. |
| `backend/app/config.py` | Typed settings loaded from environment plus `.env.local`, including optional cost rates. |
| `backend/app/db.py` | Engine/session dependency, SQLite connect args, DB initialization helpers. |
| `backend/scripts/evaluate_samples.py` | Offline 300-conversation evaluator with stratified splits, confusion matrix, safety checks, entity extraction, latency and cost report. |
| `backend/scripts/migrate_db.py` | Creates fresh schema or validates/adopts the supported legacy schema, then runs Alembic migrations. |
| `frontend/app/page.tsx` | Ops console shell: token gate, hash-routed sidebar navigation, focus handoff between views. |
| `frontend/components/*-view.tsx` | Overview, NDR Queue, Conversations, Action Ledger, Analytics, Demo Lab, Settings/Integrations. |
| `frontend/app/chat/[conversationId]/page.tsx` | Customer web chat simulator with explicit channel notice. |

## Main event flows

### 1. NDR ingestion

1. TMS polling (`poll_loop` every `POLL_INTERVAL_SECONDS`) calls `GET /v1/ndr?status=open`
   across all pages through `TmsClient.list_ndrs`.
2. The webhook (`POST /api/webhooks/tms` or `/api/v1/webhooks/tms/ndr`) validates the
   shared secret when configured and saves the event immediately. A duplicate event
   is acknowledged without creating a second conversation.
3. `_save_ndr` upserts the shipment, stores attempt metadata and a keyed customer hash,
   and calls `start_conversation` unless an active/needs-human conversation already
   exists, the source NDR event was already seen, the AWB is opted out, or the
   customer's suppression key is present.
4. `start_conversation` encrypts the TMS key for that conversation, records
   `ndr.received`, persists a localized opening message, schedules the first reminder
   at `REMINDER_DELAY_SECONDS`, and records `conversation.started`.

### 2. Customer reply and action

1. `POST /api/chat/{id}/messages` or `POST /api/eval/conversations/{id}/messages`
   persists the inbound message (or returns no reply if opted out/human-controlled).
2. Language is detected (script/keyword heuristic) and guarded to supported values.
3. STOP is checked before every other branch. On STOP the customer is suppressed
   locally first, then the TMS opt-out write is attempted. Any TMS failure leaves an
   audit alert (`opt_out.write_failed/unknown`) but the local suppression and single
   opt-out confirmation remain in force.
4. Abuse, off-topic and refund/discount requests are handled by dedicated policy
   branches before workflow matching. No promise is made.
5. The deterministic resolver extracts dates/slots or address fields, validates
   them (today through +3 days IST, Sunday excluded, morning/afternoon/evening,
   6-digit pincode, required address fields) and asks for explicit confirmation.
   If the deterministic reply is unresolved, optional model interpretation may run
   (local Ollama → hosted Gemini only for non-address-like redacted text) and can
   only produce a validated intent/entities proposal; its confirmation is honored
   only for a ready pending action in `confirming` phase. Repeated unresolved turns
   hand off to a human after `LLM_MAX_CLARIFICATION_ATTEMPTS` (default 2).
6. Only an affirmative confirmation on a pending action invokes `_commit_action`;
   reattempt date/slot policy is revalidated immediately before the TMS write.
   The action executor computes an HMAC idempotency key over AWB/action/payload,
   persists a `pending` action record, calls the TMS write endpoint, then verifies
   the shipment projection/timeline.
7. Verified writes become `completed` and produce a success message. Definitive
   failures become `failed`/`rejected`. Timeouts, transport errors and unverified
   responses become `unknown` or `needs_human` and are reconciled later; no success
   is claimed.
8. Customer replies cancel a scheduled reminder. The reminder worker sends at most
   one reminder per conversation and then hands the case to ops.

### 3. Human takeover and reconciliation

- Operators can take over (`/takeover`), reply through the conversation endpoint,
  and release back to automation. Takeover pauses automation and clears the reminder
  timer. Opted-out and resolved conversations cannot be taken over or messaged.
- The reconciliation loop and `POST /api/.../actions/{id}/reconcile` re-check
  `pending`/`unknown` action records against the shipment projection. Only a
  confirmed timeline/projection state completes an action.

## Deterministic decision strategy

- **Intent/routing:** reason-specific flows for `CUSTOMER_NOT_REACHABLE`,
  `FUTURE_DELIVERY_REQUESTED`, `ADDRESS_ISSUE`, `COD_NOT_READY` and
  `CUSTOMER_REFUSED`, with multilingual regex/keyword extraction and confirmation
  gates.
- **Languages:** English, Hindi, Hinglish and Tamil copy templates. Customer turns
  with Devanagari/Tamil script are detected directly; romanized Hinglish uses keyword
  heuristics and otherwise falls back to the conversation language seeded from NDR
  metadata or city.
- **Model provider:** `LLM_PROVIDER=deterministic` (default) makes no model calls.
  Optional `ollama`, `gemini` or `hybrid` modes wire the provider-neutral
  `LLMProvider` adapters for unresolved turns only. Deterministic date/slot parsing
  overrides model entities; invalid/low-confidence/malformed output falls back or
  hands off; prompt/model versions and outcome codes are audited, never raw prompts,
  raw model output or hidden chain-of-thought. Hosted providers never receive
  address-like messages; redaction happens deterministically before model calls.
- **Offline evaluation:** always forces deterministic mode, independent of
  `.env.local`, and tests assert no provider is constructed.

## TMS integration contract

- Auth: API key sent as configured by `TmsClient`; per-conversation evaluator keys
  are encrypted at rest and never logged.
- Reads: `GET /v1/ndr` (paginated), `GET /v1/ndr?awb=...`, `GET /v1/shipments/{awb}`,
  `GET /v1/pincodes/{pincode}`.
- Demo: `POST /v1/sandbox/ndr` creates fresh non-real AWBs.
- Writes: `POST /v1/shipments/{awb}/{reattempt|address|payment-mode|rto|opt-out}` with
  an idempotency key header. Payloads are validated before any write.
- Resilience: per-key sliding-window limiter (default 24 requests/minute), bounded
  retries with backoff, `Retry-After` support, circuit breaker, request timeouts
  (default 15 s), and error mapping into the API error envelope.

## Evaluation architecture

The offline evaluator (`backend/scripts/evaluate_samples.py`) runs the same workflow
against an in-memory SQLite database and a deterministic offline TMS double. It
produces a stratified dev/validation/holdout split (180/60/60), per-split and overall
metrics, confusion matrix, entity extraction checks, safety checks, latency and a
cost model that explicitly labels offline TMS behavior as simulated. Live sandbox
contract correctness is covered separately by mocked HTTP tests and a controlled
manual smoke test.

## Trade-offs and known gaps

- The modular monolith and optional in-process loops are fast to build and debug.
  A dedicated worker process (`python -m app.worker`) is supported, but jobs are
  still claimed by polling the database rather than transactional `SKIP LOCKED`
  queues, so run one worker replica unless row-level claiming is added.
- The in-process TMS rate limiter and public traffic limiter are per process. Use a
  shared limiter (e.g., Redis or DB-backed) before scaling horizontally.
- The customer channel is a web chat simulator; no WhatsApp/SMS provider is
  configured and all UI labels say simulator.
- SQLite is used locally; PostgreSQL is expected for persistent deployment. Some
  queries use SQL-standard constructs and should be re-validated against the target
  PostgreSQL version in CI/staging.
- Reminder scheduling is stored on the conversation row rather than a separate
  `ReminderJob` table. This is sufficient for the pilot's one-reminder rule but does
  not yet support arbitrary multi-step retry schedules.
- Tenant scoping is single-tenant per deployment. `tenant_id` is not yet a column;
  strict multi-tenant isolation would require schema and auth changes.
- The optional model stack is implemented and unit-tested with mocked providers;
  a full live hybrid end-to-end run was not completed. Local 8B Ollama on the pilot
  laptop is slow and can misclassify/return non-ISO dates, so it is not a production
  dependency; deterministic mode remains the default and evaluation baseline.
- No external queue service is integrated; background work uses persistent database
  state polled by the API process or dedicated worker.
