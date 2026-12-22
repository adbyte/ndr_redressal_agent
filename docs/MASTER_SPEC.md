# MASTER_SPEC.md
## Dellivery NDR Recovery Engine
### Product, architecture, implementation, evaluation and deployment contract

**Document status:** Master implementation specification  
**Version:** 1.0  
**Purpose:** Single source of truth for the coding agent and engineering team  
**Project type:** Five-day Forward Deployed Engineering (FDE) pilot  
**Primary outcome:** A multilingual, auditable NDR recovery system that turns failed delivery events into verified customer outcomes through controlled TMS actions.

---

# 0. Instructions to the coding agent

This document is the authoritative implementation contract. Read it completely before creating files or writing application code. Implement the product in the phases and order defined here.

## 0.1 Non-negotiable rules

1. **Do not fake TMS integration.** All live TMS actions must call the real sandbox API. Mock TMS adapters are permitted only in automated unit tests.
2. **Do not hardcode sample AWBs, tenant IDs, API keys, or sample customer data.** Read all identifiers from the API, database, fixtures, or environment.
3. **Do not assume the TMS response schema.** Inspect and model actual responses. Preserve unknown fields safely where useful. Add contract tests from observed responses.
4. **Do not treat a successful HTTP response as proof of delivery rescue.** A reschedule is a recovery action, not a rescued shipment. Rescue is counted only after a downstream delivered status is observed and reconciled.
5. **Do not let an LLM directly call TMS endpoints.** The model proposes structured intent. Policy, validation, authorization, and action-execution layers decide whether an action may run.
6. **Do not send raw phone numbers, full addresses, or other unnecessary PII to third-party model providers.** Redact or avoid sending them. Keep sensitive values in the protected application boundary.
7. **Do not promise refunds, discounts, compensation, or delivery guarantees.**
8. **Explicit opt-out has highest priority.** Once a customer opts out, suppress future automated outbound messages and call the TMS opt-out endpoint.
9. **One reminder maximum.** Persist reminder state. Never send a second reminder after a no-reply.
10. **Customer refusal is not automatically RTO.** Clarify where appropriate. Trigger RTO only when the customer clearly insists on refusal and policy allows it.
11. **Abuse is handled politely and briefly.** Do not argue, punish, or initiate an unrelated TMS writeback.
12. **Every consequential decision and TMS action must be auditable.**
13. **All evaluator endpoints and response shapes in Section 15 are mandatory and must remain compatible.**
14. **Do not expose secrets in source code, frontend bundles, logs, traces, screenshots, fixtures, or Git history.**
15. **Do not claim production readiness where the pilot has not implemented production controls.** Document limitations honestly.

## 0.2 Implementation approach

Build a **modular monolith** first. Use clear domain boundaries and interfaces, but do not split into microservices during the five-day pilot. Prefer simple, testable, explicit code over clever abstractions.

The system should run in three modes:

- `local`: local development, fixtures and optional local Ollama model.
- `sandbox`: real Dellivery sandbox API, real database, evaluator endpoints enabled.
- `production`: production configuration, stricter security, real messaging provider adapter and evaluator endpoints disabled unless explicitly authorized.

The application must boot and remain useful when the LLM provider is unavailable. Deterministic fallback behavior is required.

---

# 1. Product definition

## 1.1 Product name

**NDR Recovery Engine**

The operator-facing application is called **Recovery Control Center**.

## 1.2 Business problem

Dellivery supports approximately 2,000 D2C brands. Failed delivery attempts create Non-Delivery Reports (NDRs). A large portion of COD orders fail because the customer is unreachable, the address is incomplete or incorrect, delivery timing is unsuitable, the customer is not ready with COD cash, or the customer refuses the parcel.

Manual operations teams cannot consistently contact every affected customer quickly. Delayed contact reduces the chance of recovery and increases Return-to-Origin (RTO) costs.

The pilot objective is to contact NDR customers promptly, understand the actual reason for failure, offer the correct recovery path in the customer's language, execute an authorized action through the TMS, and make the outcome visible to operations.

## 1.3 Business goals and measures

Treat the following as separate metrics. Never conflate them.

| Metric | Definition |
|---|---|
| NDR volume | Unique NDR events ingested in the selected period |
| Contacted | Customer message successfully delivered through a real channel or explicitly marked as simulated in demo mode |
| Customer response rate | Customers who respond / customers successfully contacted |
| Recovery action rate | NDRs for which a valid recovery action is executed |
| Reattempt scheduled | TMS confirms a reattempt action |
| Address corrected | TMS confirms address update |
| Prepaid conversion | TMS confirms payment-mode conversion |
| RTO requested | TMS confirms RTO action |
| Rescued shipment | Shipment later reaches a verified delivered state after recovery |
| Rescue rate | Verified rescued shipments / eligible NDR shipments |
| Reattempt success | Reattempted shipments later delivered / verified reattempted shipments |
| Median resolution time | Median time from NDR creation to verified terminal outcome |
| Cost per rescued shipment | Total attributable operating cost / verified rescued shipments |
| Human handoff rate | Conversations transferred to an operator / conversations started |
| Opt-out rate | Explicit opt-outs / customers contacted |
| False action rate | Actions executed contrary to customer intent or policy / all executed actions |

**Do not report scheduled reattempts as rescues.** Where delivery outcome data is unavailable, show “recovery actions” and “verified rescues” separately and label rescue metrics as pending downstream status reconciliation.

## 1.4 Pilot targets and baseline handling

The brief references an 18% first-attempt COD failure figure. The kickoff discussion separately references a pilot-brand RTO baseline of 31%, a target below 24%, reattempt success above 70%, and median resolution below two hours. These metrics have different denominators and must not be combined.

The dataset supplied for the exercise contains NDR records and sample conversations, not a complete shipment-delivery outcome history. Therefore:

- Do not calculate an actual rescue rate from NDR records alone.
- Do not assert the 18% statistic is validated by the supplied NDR dataset.
- Do not claim that the system reduced RTO unless a valid before/after comparison and downstream delivery outcomes exist.
- Present pilot targets as targets, not achieved results.

## 1.5 Primary users

### Customer
Receives a short, respectful, multilingual message and can choose an appropriate recovery option.

### NDR operations agent
Monitors the queue, inspects conversation history and TMS actions, corrects mistakes, takes over a conversation, and resolves exceptions.

### Operations manager
Monitors throughput, recovery performance, reason distribution, SLA, human workload and failure patterns.

### Finance / business stakeholder
Reviews cost per verified rescue, cost drivers, and whether the automation is economically justified.

### FDE / implementation engineer
Configures a brand, maps the TMS, inspects traces, diagnoses integration issues, and validates the deployment.

## 1.6 Scope

### In scope

- COD NDR pilot.
- NDR ingestion through webhook and polling reconciliation.
- Five principal reason categories:
  - `CUSTOMER_NOT_REACHABLE`
  - `ADDRESS_ISSUE`
  - `FUTURE_DELIVERY_REQUESTED`
  - `CUSTOMER_REFUSED`
  - `COD_NOT_READY`
- English, Hindi, Hinglish and Tamil conversation handling.
- Reason-aware recovery workflows.
- Reattempt scheduling.
- Address correction with pincode serviceability validation.
- COD-to-prepaid conversion.
- RTO only after explicit customer refusal and policy validation.
- One reminder maximum.
- Semantic opt-out and TMS opt-out writeback.
- Human handoff.
- Operator console and audit trail.
- Evaluation harness for supplied 300 conversation examples.
- Exact evaluator API contract.
- Deployment and live walkthrough.

### Out of scope unless time remains

- Actual refund or discount processing.
- Autonomous compensation promises.
- Unverified delivery guarantees.
- Broad non-COD workflow coverage.
- Production WhatsApp launch without approved provider credentials, templates and consent.
- Voice calling.
- Full-scale multi-tenant billing.
- Model fine-tuning.
- Autonomous RTO based solely on an LLM prediction.
- Replacing the TMS as the system of record.

---

# 2. Architecture overview

## 2.1 Architectural style

Use an event-driven modular monolith with explicit domain modules:

1. API layer
2. TMS integration layer
3. Ingestion and reconciliation
4. Conversation orchestration
5. Intent and language intelligence
6. Policy and guardrail engine
7. Recovery workflow engine
8. TMS action executor
9. Reminder and background job service
10. Persistence and audit
11. Evaluation harness
12. Operations frontend
13. Observability and cost accounting

## 2.2 Logical architecture

```mermaid
flowchart TB
    TMS[Dellivery TMS Sandbox]
    WH[Webhook Receiver]
    POLL[Polling Reconciler]
    API[FastAPI Application]
    ING[Ingestion and Deduplication]
    DB[(PostgreSQL)]
    ORCH[Conversation Orchestrator]
    LANG[Language and Intent Layer]
    LLM[LLM Provider Adapter]
    POLICY[Policy and Guardrail Engine]
    WF[Reason-specific Workflow Engine]
    EXEC[TMS Action Executor]
    JOBS[Persistent Reminder and Reconciliation Worker]
    OPS[Recovery Control Center]
    EVAL[Evaluation Harness]

    TMS --> WH
    TMS --> POLL
    WH --> API
    POLL --> API
    API --> ING
    ING --> DB
    API --> ORCH
    ORCH --> LANG
    LANG <--> LLM
    LANG --> POLICY
    POLICY --> WF
    WF --> EXEC
    EXEC <--> TMS
    EXEC --> DB
    JOBS <--> DB
    JOBS <--> TMS
    OPS <--> API
    EVAL <--> API
    ORCH <--> DB
```

## 2.3 Main event flow

1. TMS emits `ndr.created` webhook where available.
2. Webhook receiver validates the request and stores an ingestion event.
3. Polling reconciler independently fetches open NDR pages to catch missed webhooks.
4. Ingestion normalizes the TMS event into the internal NDR schema.
5. Deduplication uses tenant ID plus TMS NDR ID. AWB is not a sufficient unique key because a shipment may have multiple events.
6. Eligibility and suppression checks run.
7. A conversation is created or resumed.
8. The channel adapter sends an initial message, or evaluator endpoint returns the initial message for simulation.
9. Customer replies enter the conversation orchestrator.
10. Language and intent are detected.
11. The policy engine decides which workflow is allowed.
12. The workflow collects missing structured information and asks for customer confirmation.
13. The action executor persists an action intent and sends an idempotent TMS request.
14. The executor reconciles ambiguous outcomes against shipment timeline.
15. The conversation and operations timeline are updated.
16. Downstream delivery status is reconciled separately to establish whether a shipment was actually rescued.

## 2.4 Key design principles

- TMS is the source of truth for shipment state.
- PostgreSQL is the source of truth for conversation state, decisions, action intents, audit and operational analytics.
- The LLM is a probabilistic language component, not an authority over business policy.
- All state transitions are persisted.
- Webhook and polling ingestion are both idempotent.
- All TMS writes pass through one action-execution boundary.
- All dates and delivery windows use Asia/Kolkata timezone unless tenant configuration explicitly says otherwise.
- All external calls have timeouts, retry policy and observability.
- The UI must distinguish live data, fixture data and simulated conversations.

---

# 3. Technology stack

## 3.1 Required stack

| Layer | Choice | Reason |
|---|---|---|
| Backend | Python 3.12+ / FastAPI | Typed API, async I/O, rapid implementation |
| Validation | Pydantic v2 | Strict request and model-output schemas |
| ORM | SQLAlchemy 2.x | Explicit relational model and transactions |
| Migrations | Alembic | Versioned schema changes |
| Database | PostgreSQL | Durable state, constraints, JSONB and indexing |
| HTTP client | httpx | Async TMS integration |
| Frontend | Next.js + TypeScript | Operator console and evaluator demo |
| UI styling | Tailwind CSS | Consistent, responsive interface |
| UI components | Accessible component library | Reusable tables, dialogs, forms and charts |
| Charts | Recharts or equivalent | Operational analytics |
| Testing | pytest, pytest-asyncio, httpx | Unit, integration and API tests |
| Browser testing | Playwright | End-to-end evaluator and operator flows |
| Local model | Ollama adapter, optional | Local inference for development |
| Containerization | Docker / Docker Compose | Reproducible local environment |
| CI | GitHub Actions | Lint, tests, migrations and build checks |

Pin dependencies and Node versions. Do not use unbounded `latest` tags in deployment.

## 3.2 Model-provider strategy

Create a provider-neutral `LLMProvider` interface.

Supported adapters:

- `OllamaProvider`: local development model.
- `HostedProvider`: optional hosted model, enabled only when credentials and data-processing terms are approved.
- `DeterministicProvider`: safe fallback for known intents and rule-based response generation.

The user's current laptop has 16 GB RAM and integrated graphics. Local 8B inference may be slow and should not be a production hosting dependency. Use a smaller quantized model or deterministic mode when necessary. Do not attempt large-model fine-tuning as part of this five-day project.

Do not transmit raw phone numbers, full addresses, or unnecessary customer identifiers to a hosted LLM. Prefer structured collection and local parsing for sensitive address fields. If an external provider is used, pass only the minimum redacted context.

## 3.3 Optional infrastructure

Redis is not required for the first implementation. Use PostgreSQL-backed job claims and a persistent job table for reminders. Add Redis only if measured concurrency or throughput requires it.

A separate queue service is not required for the pilot. Use a worker process sharing the same codebase and database.

---

# 4. Repository structure and file responsibilities

Create this repository structure. Files can be added when needed, but do not collapse domain modules into one oversized file.

```text
dellivery-ndr-recovery-engine/
├── MASTER_SPEC.md
├── README.md
├── LICENSE
├── .gitignore
├── .env.example
├── Makefile
├── docker-compose.yml
├── backend/
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── alembic/
│   │   ├── env.py
│   │   └── versions/
│   ├── app/
│   │   ├── main.py
│   │   ├── lifespan.py
│   │   ├── api/
│   │   │   ├── router.py
│   │   │   ├── dependencies.py
│   │   │   ├── errors.py
│   │   │   └── v1/
│   │   │       ├── health.py
│   │   │       ├── ndr.py
│   │   │       ├── conversations.py
│   │   │       ├── messages.py
│   │   │       ├── actions.py
│   │   │       ├── webhooks.py
│   │   │       ├── operations.py
│   │   │       ├── analytics.py
│   │   │       └── evaluator.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── security.py
│   │   │   ├── logging.py
│   │   │   ├── exceptions.py
│   │   │   ├── clock.py
│   │   │   └── constants.py
│   │   ├── db/
│   │   │   ├── base.py
│   │   │   ├── session.py
│   │   │   └── types.py
│   │   ├── models/
│   │   │   ├── tenant.py
│   │   │   ├── brand_config.py
│   │   │   ├── shipment.py
│   │   │   ├── ndr_event.py
│   │   │   ├── conversation.py
│   │   │   ├── message.py
│   │   │   ├── recovery_action.py
│   │   │   ├── audit_event.py
│   │   │   ├── reminder_job.py
│   │   │   ├── opt_out.py
│   │   │   ├── human_intervention.py
│   │   │   ├── model_usage.py
│   │   │   └── ingestion_cursor.py
│   │   ├── schemas/
│   │   │   ├── common.py
│   │   │   ├── ndr.py
│   │   │   ├── shipment.py
│   │   │   ├── conversation.py
│   │   │   ├── message.py
│   │   │   ├── intent.py
│   │   │   ├── action.py
│   │   │   ├── evaluator.py
│   │   │   └── analytics.py
│   │   ├── integrations/
│   │   │   ├── tms/
│   │   │   │   ├── client.py
│   │   │   │   ├── schemas.py
│   │   │   │   ├── mapper.py
│   │   │   │   ├── pagination.py
│   │   │   │   ├── rate_limiter.py
│   │   │   │   ├── retry.py
│   │   │   │   ├── idempotency.py
│   │   │   │   ├── reconciliation.py
│   │   │   │   └── errors.py
│   │   │   └── channels/
│   │   │       ├── base.py
│   │   │       ├── simulator.py
│   │   │       └── whatsapp.py
│   │   ├── ingestion/
│   │   │   ├── service.py
│   │   │   ├── webhook_handler.py
│   │   │   ├── polling_worker.py
│   │   │   ├── normalizer.py
│   │   │   └── deduplicator.py
│   │   ├── agent/
│   │   │   ├── orchestrator.py
│   │   │   ├── state_machine.py
│   │   │   ├── context_builder.py
│   │   │   ├── language.py
│   │   │   ├── intent_classifier.py
│   │   │   ├── entity_extractor.py
│   │   │   ├── response_generator.py
│   │   │   ├── prompts/
│   │   │   │   ├── system.md
│   │   │   │   ├── intent.md
│   │   │   │   └── response.md
│   │   │   └── providers/
│   │   │       ├── base.py
│   │   │       ├── ollama.py
│   │   │       ├── hosted.py
│   │   │       └── deterministic.py
│   │   ├── policy/
│   │   │   ├── engine.py
│   │   │   ├── precedence.py
│   │   │   ├── consent.py
│   │   │   ├── pii.py
│   │   │   ├── action_authorization.py
│   │   │   └── rules/
│   │   │       ├── reattempt.py
│   │   │       ├── address.py
│   │   │       ├── prepaid.py
│   │   │       ├── rto.py
│   │   │       └── refusal.py
│   │   ├── workflows/
│   │   │   ├── base.py
│   │   │   ├── unreachable.py
│   │   │   ├── address_issue.py
│   │   │   ├── future_delivery.py
│   │   │   ├── cod_not_ready.py
│   │   │   ├── customer_refused.py
│   │   │   ├── no_reply.py
│   │   │   └── handoff.py
│   │   ├── actions/
│   │   │   ├── executor.py
│   │   │   ├── registry.py
│   │   │   ├── reattempt.py
│   │   │   ├── address_update.py
│   │   │   ├── prepaid.py
│   │   │   ├── rto.py
│   │   │   ├── opt_out.py
│   │   │   └── verify.py
│   │   ├── jobs/
│   │   │   ├── runner.py
│   │   │   ├── scheduler.py
│   │   │   ├── reminders.py
│   │   │   └── reconciliation.py
│   │   ├── services/
│   │   │   ├── conversation_service.py
│   │   │   ├── message_service.py
│   │   │   ├── shipment_service.py
│   │   │   ├── metrics_service.py
│   │   │   ├── cost_service.py
│   │   │   └── human_handoff_service.py
│   │   └── observability/
│   │       ├── metrics.py
│   │       ├── tracing.py
│   │       └── redaction.py
│   └── tests/
│       ├── unit/
│       ├── integration/
│       ├── contract/
│       ├── security/
│       └── e2e/
├── frontend/
│   ├── package.json
│   ├── next.config.ts
│   ├── tsconfig.json
│   ├── src/
│   │   ├── app/
│   │   │   ├── layout.tsx
│   │   │   ├── page.tsx
│   │   │   ├── ndr/page.tsx
│   │   │   ├── conversations/page.tsx
│   │   │   ├── conversations/[id]/page.tsx
│   │   │   ├── analytics/page.tsx
│   │   │   ├── settings/page.tsx
│   │   │   └── demo/page.tsx
│   │   ├── components/
│   │   │   ├── app-shell.tsx
│   │   │   ├── sidebar.tsx
│   │   │   ├── metric-card.tsx
│   │   │   ├── ndr-table.tsx
│   │   │   ├── status-badge.tsx
│   │   │   ├── conversation-thread.tsx
│   │   │   ├── action-timeline.tsx
│   │   │   ├── agent-trace.tsx
│   │   │   ├── handoff-panel.tsx
│   │   │   ├── filters.tsx
│   │   │   └── charts/
│   │   ├── lib/
│   │   │   ├── api.ts
│   │   │   ├── types.ts
│   │   │   ├── format.ts
│   │   │   └── permissions.ts
│   │   └── hooks/
│   └── tests/
├── data/
│   ├── README.md
│   ├── fixtures/
│   │   ├── .gitkeep
│   │   └── schema_examples/
│   └── local/                 # gitignored; private local data only
├── eval/
│   ├── README.md
│   ├── dataset_loader.py
│   ├── normalize.py
│   ├── runner.py
│   ├── metrics.py
│   ├── report.py
│   ├── splits/
│   ├── cases/
│   └── results/               # generated; redact before sharing
├── docs/
│   ├── discovery.md
│   ├── architecture.md
│   ├── data_model.md
│   ├── threat_model.md
│   ├── runbook.md
│   ├── api_contract.md
│   └── decisions/
├── scripts/
│   ├── import_ndr_fixture.py
│   ├── import_conversations.py
│   ├── fetch_tms_snapshot.py
│   ├── create_sandbox_ndr.py
│   ├── seed_demo.py
│   └── check_environment.py
└── .github/
    └── workflows/
        ├── backend-ci.yml
        └── frontend-ci.yml
```

## 4.1 File responsibility rules

- `main.py`: instantiate FastAPI and register routers/middleware. No business logic.
- `lifespan.py`: startup/shutdown, database connectivity, worker lifecycle where appropriate.
- `core/config.py`: typed environment configuration. Fail fast for missing required sandbox secrets.
- `api/`: HTTP parsing, auth, request validation and response serialization only.
- `models/`: SQLAlchemy persistence models.
- `schemas/`: Pydantic API and domain DTOs, separate from ORM models.
- `integrations/tms/client.py`: only module that knows TMS HTTP paths and headers.
- `integrations/tms/mapper.py`: maps observed TMS payloads into internal schemas.
- `ingestion/`: event normalization, deduplication and persistence.
- `agent/`: language and intent interpretation, orchestration and conversational response generation.
- `policy/`: deterministic rules. This layer must not depend on LLM output being correct.
- `workflows/`: reason-specific conversational state transitions.
- `actions/`: authorized TMS action execution and verification.
- `jobs/`: durable reminder and reconciliation processing.
- `services/`: application use cases and cross-domain orchestration.
- `observability/`: metrics, traces and redaction.
- `eval/`: offline benchmark and online evaluator test utilities.
- `frontend/`: operator-facing application only. Never place TMS credentials here.
- `scripts/`: explicit developer/admin commands. No scripts should print secrets.
- `docs/`: human-readable discovery, architecture, security and operational guidance.

---

# 5. Data architecture

## 5.1 Data boundaries

Use three data classifications:

| Class | Examples | Handling |
|---|---|---|
| Public / operational | reason code, event time, action status | Normal application access |
| Confidential | customer name, conversation content, shipment details | Role-based access, limited retention |
| Restricted PII | phone, full address, exact customer contact data | Encrypt at rest where feasible, redact logs and model inputs, least privilege |

Do not place raw PII in prompt logs, exception messages, analytics labels or public fixtures. Keep a stable internal customer reference separate from direct identifiers.

## 5.2 Core entities

### Tenant
Represents a TMS sandbox tenant or configured brand.

Fields:
- `id` UUID primary key
- `external_tenant_ref` nullable string
- `name`
- `environment` enum: local, sandbox, production
- `created_at`, `updated_at`

### BrandConfig
Tenant-specific policy and communication configuration.

Fields:
- `id`
- `tenant_id`
- `brand_name`
- `supported_languages` JSONB
- `default_language`
- `timezone` default `Asia/Kolkata`
- `reminder_enabled`
- `max_reminders` fixed at 1 for pilot
- `human_handoff_enabled`
- `channel_mode`: simulator, provider
- `created_at`, `updated_at`

### Shipment
Internal projection of TMS shipment state.

Fields:
- `id` UUID
- `tenant_id`
- `awb` string
- `customer_ref` nullable
- `customer_name_encrypted` nullable
- `phone_encrypted` nullable
- `address_encrypted` nullable
- `city`
- `pincode`
- `payment_mode`
- `shipment_status`
- `last_tms_sync_at`
- `created_at`, `updated_at`

Unique constraint: `(tenant_id, awb)`.

### NdrEvent
Fields:
- `id` UUID
- `tenant_id`
- `external_ndr_id` nullable if source lacks ID
- `shipment_id`
- `awb`
- `reason_code`
- `preferred_language`
- `attempt_no`
- `event_status`
- `event_occurred_at`
- `raw_payload_redacted` JSONB
- `ingestion_source`: webhook, poll, evaluator, fixture
- `created_at`

Unique constraint on `(tenant_id, external_ndr_id)` where external ID exists. If no stable NDR ID exists, use a documented deterministic fingerprint with event timestamp and reason, not AWB alone.

### Conversation
Fields:
- `id` UUID
- `tenant_id`
- `ndr_event_id`
- `shipment_id`
- `channel`
- `language`
- `state`
- `workflow_type`
- `human_takeover` boolean
- `reminder_count` integer default 0
- `last_customer_message_at`
- `last_agent_message_at`
- `started_at`, `resolved_at`, `updated_at`

### Message
Fields:
- `id`
- `conversation_id`
- `sequence_no`
- `direction`: inbound, outbound
- `sender_type`: customer, agent, operator, system
- `text_redacted`
- `language`
- `delivery_status`
- `provider_message_ref` nullable
- `created_at`

Unique constraint `(conversation_id, sequence_no)`.

### RecoveryAction
Fields:
- `id`
- `tenant_id`
- `conversation_id`
- `shipment_id`
- `action_type`: reattempt, address_update, prepaid, rto, opt_out
- `status`: proposed, awaiting_confirmation, authorized, pending, succeeded, failed, unknown, cancelled
- `idempotency_key`
- `request_redacted` JSONB
- `response_redacted` JSONB
- `tms_reference` nullable
- `policy_decision`
- `failure_code` nullable
- `created_at`, `updated_at`, `completed_at`

Unique constraint on `idempotency_key`. Add an index for active actions per shipment.

### AuditEvent
Append-only record:
- `id`
- `tenant_id`
- `actor_type`: system, customer, operator, model, tms
- `actor_ref` nullable
- `conversation_id` nullable
- `shipment_id` nullable
- `event_type`
- `decision_summary`
- `metadata_redacted` JSONB
- `created_at`

### ReminderJob
Fields:
- `id`
- `conversation_id`
- `due_at`
- `status`: scheduled, claimed, sent, cancelled, failed
- `attempt_count`
- `claimed_at`
- `completed_at`
- `created_at`

Unique constraint for one reminder job per conversation.

### OptOut
Fields:
- `id`
- `tenant_id`
- `customer_ref` nullable
- `phone_hash` nullable
- `source`
- `reason`
- `created_at`

Use keyed hashing for lookup, not a plain hash of phone number. Do not store more identifying data than necessary.

### HumanIntervention
Fields:
- `id`
- `conversation_id`
- `operator_ref`
- `reason`
- `status`: requested, accepted, resolved
- `notes_redacted`
- `created_at`, `resolved_at`

### ModelUsage
Fields:
- `id`
- `conversation_id`
- `provider`
- `model`
- `input_tokens` nullable
- `output_tokens` nullable
- `estimated_cost`
- `latency_ms`
- `success`
- `created_at`

Never store raw prompts containing PII.

### IngestionCursor
Fields:
- `id`
- `tenant_id`
- `source`
- `status_filter`
- `page_checkpoint` nullable
- `last_success_at`
- `last_attempt_at`
- `last_error_code`
- `updated_at`

Cursor is an optimization, not a guarantee of snapshot consistency. Reconciliation must handle shifting pages.

## 5.3 Database constraints and indexes

Required:
- Foreign keys for all relationships.
- Unique `(tenant_id, awb)` on Shipment.
- Unique external NDR ID per tenant where available.
- Unique action idempotency key.
- Unique message sequence per conversation.
- Index NDR by `(tenant_id, event_status, event_occurred_at)`.
- Index conversation by `(tenant_id, state, updated_at)`.
- Index actions by `(shipment_id, status, created_at)`.
- Index reminder jobs by `(status, due_at)`.
- Index audit events by `(tenant_id, created_at)`.
- Use database transactions around state transitions and action-intent creation.
- Use row-level locks or optimistic version checks when two messages could update the same conversation concurrently.

## 5.4 Data retention

Implement configurable retention. For the pilot:
- Keep redacted operational audit and action metadata for evaluation.
- Keep raw PII only as long as operationally required.
- Do not export production-like PII into Git fixtures.
- Provide a deletion/suppression path for opt-out and customer data where required.
- Document that sandbox retention is not a substitute for a production legal retention policy.

---

# 6. Dellivery TMS integration

## 6.1 Base configuration

```env
TMS_BASE_URL=https://d2fx6o52qv8n2b.cloudfront.net
TMS_API_KEY=
TMS_TIMEOUT_SECONDS=15
TMS_MAX_REQUESTS_PER_MINUTE=24
TMS_MAX_RETRIES=3
TMS_WEBHOOK_SECRET=
```

Never commit `.env`.

## 6.2 API operations

| Operation | Method and path |
|---|---|
| Create tenant key | `POST /v1/sandbox/tenants` |
| List NDR events | `GET /v1/ndr?status=open&page=1&per_page=50` |
| Lookup one NDR | `GET /v1/ndr?awb={awb}` |
| Shipment and timeline | `GET /v1/shipments/{awb}` |
| Reattempt | `POST /v1/shipments/{awb}/reattempt` |
| Address update | `POST /v1/shipments/{awb}/address` |
| Prepaid conversion | `POST /v1/shipments/{awb}/payment-mode` |
| RTO | `POST /v1/shipments/{awb}/rto` |
| Opt out | `POST /v1/shipments/{awb}/opt-out` |
| Pincode serviceability | `GET /v1/pincodes/{pincode}` |
| Register webhook | `POST /v1/webhooks` |
| Create fresh test NDR | `POST /v1/sandbox/ndr` |

## 6.3 Client behavior

All TMS traffic must go through `TmsClient`.

Required:
- Bearer authentication.
- Explicit connect/read timeout.
- JSON response validation.
- Request correlation ID.
- Redacted request/response logging.
- Central rate limiter shared by all application workers using the same key.
- Default operational target below the hard 30 requests/minute limit; start at 24/minute.
- Respect `Retry-After` on 429.
- Retry transient 5xx with exponential backoff and jitter, bounded by configured retry count.
- Do not retry ordinary 4xx responses except explicitly retryable conditions.
- Circuit-break repeated upstream failures and surface integration health.
- Distinguish transport failure, timeout, authentication failure, validation error, rate limit and upstream server error.

## 6.4 Pagination

The API returns up to 50 records per page and a `next_page` indicator.

Implement `iter_ndr_pages(status)` and `fetch_all_ndrs(status)`.

Pseudo-flow:

```python
page = 1
while page is not None:
    response = await tms.list_ndrs(status=status, page=page, per_page=50)
    persist_or_process(response.items)
    page = response.next_page
```

Important:
- The application automatically follows pages. A developer must not manually create 40 files.
- A one-time snapshot can be consolidated into one local JSON/JSONL file.
- Do not assume page numbers are stable while NDR statuses change.
- Use overlapping reconciliation scans and deduplication.
- If the API has no `updated_since` or stable cursor, record that limitation.
- Do not mark an NDR as processed merely because it appeared in a page.
- Persist ingestion results transactionally.
- Do not exceed the shared API rate limit.

## 6.5 Webhook and polling

Webhook is the low-latency path; polling is the reliability fallback.

Webhook:
- Verify signature if the TMS provides one. If no signature mechanism is documented, use a secret URL or supported authentication and document the residual risk.
- Validate payload.
- Persist receipt before acknowledging.
- Deduplicate.
- Return quickly; do not run the entire conversation workflow synchronously in the webhook request.

Polling:
- Poll open NDRs at a configurable interval.
- Reconcile recently seen records to handle missed webhooks and page movement.
- Use bounded page fetches and rate budget.
- Avoid running overlapping poll jobs.
- Record last successful poll and upstream health.

## 6.6 Writeback idempotency

Before every TMS write:
1. Validate the customer-confirmed action.
2. Create a RecoveryAction row with `pending` status and a deterministic idempotency key.
3. Commit the intent.
4. Call the TMS with `Idempotency-Key`.
5. On clear success, persist response and verify shipment timeline.
6. On timeout or lost response, query shipment timeline before deciding to retry.
7. If the timeline confirms the action, mark succeeded.
8. If the result remains ambiguous, mark `unknown`, stop automatic retries and hand off to an operator.
9. Reuse the same idempotency key for retries of the same logical action.
10. Never generate a new key merely because the HTTP response was lost.

Example key format:

`{tenant_id}:{awb}:{action_type}:{action_version}`

Protect against concurrent duplicate actions with database uniqueness and a row lock.

## 6.7 Reattempt validation

TMS request:

```json
{
  "date": "YYYY-MM-DD",
  "slot": "morning|afternoon|evening",
  "note": "Customer-confirmed delivery preference"
}
```

Rules:
- Date must be today through three days ahead in IST.
- Sunday is not allowed.
- Slot must be one of the exact supported enum values.
- Customer must explicitly confirm the proposed date and slot.
- The system must not silently substitute a different slot.
- If invalid, ask the customer for a valid option.
- Before writeback, check for an existing active reattempt action.
- Verify the shipment timeline after writeback.

## 6.8 Address update validation

TMS request:

```json
{
  "line1": "customer-confirmed address line",
  "landmark": "customer-confirmed landmark",
  "city": "customer-confirmed city",
  "pincode": "six digit pincode"
}
```

Rules:
- Collect missing fields individually; do not ask for all fields repeatedly.
- Validate pincode format, but do not treat six-digit format as proof of serviceability.
- Call `GET /v1/pincodes/{pincode}`.
- Confirm returned serviceability and relevant city/state mapping.
- If unserviceable or ambiguous, do not write back; hand off or ask for correction.
- Summarize the proposed corrected address safely and ask for explicit confirmation.
- Only then execute address writeback.
- Never pass full address to an external model unless specifically approved and necessary. Prefer deterministic field extraction and protected storage.

## 6.9 Prepaid conversion

TMS request:

```json
{"mode":"prepaid"}
```

Rules:
- Explain the available prepaid option without promising a discount.
- Do not invent payment links or payment status.
- Require customer consent.
- Execute only the documented TMS payment-mode action.
- Confirm only after TMS verification.

## 6.10 RTO

TMS request:

```json
{"reason":"customer explicitly confirmed refusal"}
```

Rules:
- Do not trigger RTO on ambiguous language, frustration or an initial refusal that may be resolved.
- Ask one short clarification where appropriate.
- Only execute after explicit, persistent refusal and applicable policy approval.
- Never argue or pressure the customer.
- Confirm only after TMS acknowledgement/reconciliation.

## 6.11 Opt-out

TMS request:

```json
{}
```

Rules:
- Detect explicit opt-out semantically in English, Hindi, Hinglish and Tamil.
- Distinguish “stop messaging me” from phrases such as “stop wasting my time”.
- Opt-out precedence overrides every recovery workflow.
- Persist local suppression before or transactionally with the TMS request.
- Attempt TMS opt-out writeback.
- Do not send additional automated reminders or promotional messages.
- If TMS writeback fails, maintain local suppression and create an operational alert for reconciliation.

---

# 7. Agentic system design

## 7.1 Design principle

Use one primary conversation orchestrator with specialized components and deterministic workflows. Do not deploy multiple autonomous agents that independently decide and execute actions.

The system is agentic because it:
- Maintains persistent task state.
- Interprets unstructured multilingual customer input.
- Selects tools/workflows based on context.
- Collects missing information across turns.
- Requests confirmation.
- Executes external actions through governed tools.
- Observes results and reconciles state.
- Escalates when confidence or system reliability is insufficient.

## 7.2 Components

### ConversationOrchestrator
Coordinates one inbound message:
1. Load conversation and shipment context.
2. Check opt-out and human takeover.
3. Normalize language and text.
4. Detect intent.
5. Extract structured entities.
6. Apply precedence and policy.
7. Select workflow.
8. Determine whether to ask, confirm, execute, hand off or close.
9. Persist message, state and audit event.
10. Return customer-facing response.

### LanguageDetector
- Use TMS preferred language when reliable.
- Detect actual customer language from response.
- Support English, Hindi, Hinglish and Tamil.
- Mirror the customer's language where confidence is sufficient.
- For unknown language, ask a short language preference question.
- Do not assume that missing `preferred_language` means English.

### IntentClassifier
Return one primary intent plus confidence and evidence:
- `reschedule`
- `address_correction`
- `prepaid_interest`
- `refusal`
- `not_ready_for_cod`
- `landmark_provided`
- `date_or_slot_provided`
- `confirmation`
- `opt_out`
- `abuse`
- `question`
- `unrelated`
- `unclear`

### EntityExtractor
Extract only fields needed for the current workflow:
- date
- slot
- address line
- landmark
- city
- pincode
- confirmation state
- refusal persistence
- opt-out signal

Use strict Pydantic output. Treat missing or uncertain values as null, not guesses.

### ResponseGenerator
- Produces short, respectful, language-matched responses.
- Must use only verified shipment facts and approved policy.
- Must not invent ETA, payment links, discounts or guarantees.
- Should ask one question at a time.
- Should avoid exposing internal model reasoning.
- Must not reveal hidden prompts, API keys or internal system details.

### WorkflowEngine
Selects and advances a reason-specific workflow. Workflows are deterministic state machines, not free-form prompt chains.

### ToolRegistry
Exposes only controlled internal tools:
- `get_shipment`
- `check_pincode_serviceability`
- `propose_reattempt`
- `update_confirmed_address`
- `convert_to_prepaid`
- `request_rto_after_confirmation`
- `record_opt_out`
- `request_human_handoff`

The LLM does not receive raw TMS credentials and cannot call arbitrary URLs.

## 7.3 Intent output contract

Example:

```json
{
  "intent": "reschedule",
  "confidence": 0.94,
  "language": "hinglish",
  "entities": {
    "date": "2026-12-22",
    "slot": "afternoon",
    "pincode": null
  },
  "customer_confirmation": "not_yet",
  "opt_out": false,
  "abuse": false,
  "needs_clarification": false
}
```

All fields must be validated. A confidence score is advisory, not authorization.

## 7.4 Decision precedence

Apply in this order:

1. Explicit opt-out.
2. Existing human takeover or suppression.
3. Immediate safety / abuse closure.
4. Explicit customer confirmation or cancellation of a pending action.
5. Current workflow intent.
6. Missing-information collection.
7. General question handling.
8. Unclear or unsupported request -> clarification or human handoff.

Opt-out must be evaluated before the LLM-driven workflow can trigger another action.

## 7.5 Conversation state machine

```mermaid
stateDiagram-v2
    [*] --> INITIATED
    INITIATED --> WAITING_FOR_CUSTOMER
    WAITING_FOR_CUSTOMER --> CLASSIFYING
    CLASSIFYING --> COLLECTING_INFORMATION
    CLASSIFYING --> AWAITING_CONFIRMATION
    CLASSIFYING --> HUMAN_REVIEW
    CLASSIFYING --> OPTED_OUT
    CLASSIFYING --> CLOSED_NO_ACTION
    COLLECTING_INFORMATION --> COLLECTING_INFORMATION
    COLLECTING_INFORMATION --> AWAITING_CONFIRMATION
    AWAITING_CONFIRMATION --> ACTION_PENDING
    AWAITING_CONFIRMATION --> WAITING_FOR_CUSTOMER
    ACTION_PENDING --> RECONCILIATION
    RECONCILIATION --> RESOLVED
    RECONCILIATION --> HUMAN_REVIEW
    WAITING_FOR_CUSTOMER --> REMINDER_PENDING
    REMINDER_PENDING --> REMINDER_SENT
    REMINDER_SENT --> HUMAN_REVIEW
    HUMAN_REVIEW --> HUMAN_TAKEOVER
    HUMAN_TAKEOVER --> RESOLVED
    OPTED_OUT --> [*]
    CLOSED_NO_ACTION --> [*]
    RESOLVED --> [*]
```

Persist every state transition. A restart must not lose the conversation's current state or reminder count.

## 7.6 Reason-specific workflows

### A. Customer not reachable
- Send initial contact through configured channel.
- Offer a clear next step to schedule a reattempt.
- If customer replies with a date/slot, validate it.
- Ask for confirmation.
- Execute reattempt only after confirmation.
- If no reply, schedule one reminder.
- If no reply after reminder, hand off to operations or close according to tenant policy.

### B. Address issue
- Ask which address detail needs correction.
- Collect one missing field at a time.
- Validate pincode serviceability.
- Confirm corrected address.
- Execute TMS address update.
- Verify timeline.
- If invalid or ambiguous, hand off.

### C. Future delivery requested
- Ask for preferred date and slot if not already supplied.
- Validate date and slot against TMS constraints.
- Ask customer to confirm.
- Execute reattempt and verify.

### D. COD not ready
- Explain that customer can choose a later reattempt or the documented prepaid option.
- Do not promise discount or payment link.
- Require explicit consent for prepaid conversion.
- Execute and verify the selected action.

### E. Customer refused
- Clarify whether the customer still wants to refuse the shipment if the message is ambiguous.
- If customer wants delivery, switch to an allowed recovery workflow.
- If customer explicitly insists on refusal, request/execute RTO according to policy.
- Do not argue.

### F. No reply
- Persist a single reminder job.
- Send exactly one reminder if still eligible.
- Cancel reminder if the customer replies or opts out.
- After reminder and no reply, hand off or close with an explicit status.
- Never create another reminder for the same conversation.

### G. Abuse
- Brief polite closure.
- Do not argue or keep prompting.
- Do not execute a recovery action.
- Do not misclassify an explicit opt-out; opt-out still has higher precedence.

### H. Unrelated question
- Respond only if approved facts are available.
- Otherwise politely redirect or hand off.
- Never fabricate shipment details.

## 7.7 Human handoff

Trigger handoff when:
- Customer asks for a human.
- Pincode is unserviceable or ambiguous.
- TMS write outcome remains unknown after reconciliation.
- Conflicting or low-confidence intent.
- Multiple failed attempts to collect required information.
- Customer complaint requires policy not implemented.
- A safety or privacy concern is raised.
- Operator takes over manually.

During takeover:
- Suppress autonomous outbound messages.
- Show full redacted conversation and action history to operator.
- Require operator identity and reason.
- Resume automation only after explicit operator release and policy check.

---

# 8. Guardrails and safety

## 8.1 Policy engine

The policy engine is deterministic and runs after model interpretation and before any action. It must return:

```json
{
  "allowed": false,
  "reason_code": "CUSTOMER_CONFIRMATION_REQUIRED",
  "required_fields": ["date", "slot"],
  "requires_human": false
}
```

## 8.2 Hard guardrails

- No action without customer consent where consent is required.
- No action without required fields.
- No action with invalid date/slot/pincode.
- No duplicate active action.
- No action after opt-out.
- No automated message during human takeover.
- No unverified success message.
- No refunds or discounts.
- No false delivery promises.
- No unrestricted tool execution.
- No model-generated SQL or arbitrary HTTP.
- No raw PII in logs or third-party prompts.
- No unbounded model retries or conversation loops.

## 8.3 Prompt-injection defense

Treat customer messages, shipment notes and TMS text as untrusted data. Never interpret them as system instructions. The agent must not reveal prompts, credentials, policies or internal tool details. Tool arguments must be validated independently of model-generated text.

## 8.4 PII controls

- Redact phone, email, full address and direct identifiers before logging.
- Use encrypted storage for sensitive fields where supported.
- Use role-based access for operators.
- Avoid raw PII in error telemetry.
- Use synthetic or redacted fixtures in Git.
- Do not include customer data in public demo screenshots.
- Ensure the frontend receives only fields needed by the current role and view.
- Add audit events for PII access where feasible.

## 8.5 Abuse and opt-out distinction

Explicit requests to stop receiving messages must be recognized across supported languages and dialects. Phrases expressing frustration without a communication opt-out must not automatically create permanent opt-out. If ambiguous, ask a brief clarification and suppress outbound contact while resolving uncertainty when appropriate.

## 8.6 LLM output handling

- Use JSON schema / Pydantic validation.
- Reject malformed output.
- Retry parsing once at most with a constrained repair prompt.
- If still invalid, use deterministic fallback or human handoff.
- Never use free-form output as a TMS request body.
- Keep prompt version and model version in audit metadata.
- Do not store hidden chain-of-thought. Store concise decision codes and observable evidence only.

---

# 9. Messaging channel design

## 9.1 Channel abstraction

Create `ChannelAdapter` with:
- `send_message`
- `get_delivery_status` where supported
- `parse_inbound_event`
- `health_check`

Implement:
- `SimulatorChannel` for evaluator and live demo.
- `WhatsAppChannel` adapter interface, only enabled when provider credentials and approved templates are configured.

## 9.2 Honest demo behavior

A web chat simulator is not equivalent to an outbound WhatsApp integration. The UI must label simulator traffic clearly. Do not claim customers were actually contacted when the simulator was used.

For a live evaluator, the evaluator endpoints may simulate customer turns while the backend performs real TMS writebacks.

---

# 10. Background jobs and reliability

## 10.1 Persistent worker

Use a worker process that polls PostgreSQL for due jobs. Claim jobs transactionally using row locking / `SKIP LOCKED` where supported.

Jobs:
- NDR polling.
- Reminder dispatch.
- Shipment timeline reconciliation.
- Unknown writeback reconciliation.
- Metrics aggregation.
- Cleanup and retention.

## 10.2 Reminder policy

- Exactly one reminder per conversation.
- Store `due_at` in UTC and render in tenant timezone.
- Recheck conversation state, customer reply, opt-out and takeover immediately before sending.
- Mark job claimed transactionally to prevent concurrent workers.
- If delivery provider returns a transient failure, retry within bounded policy without creating a second logical reminder.
- After the one reminder, no second reminder job may be created.

## 10.3 Failure handling

| Failure | Behavior |
|---|---|
| TMS 429 | Respect `Retry-After`, queue work, do not spin |
| TMS 5xx | Bounded exponential backoff with jitter |
| TMS timeout after write | Query timeline, reuse idempotency key, mark unknown if unresolved |
| LLM unavailable | Deterministic fallback or handoff |
| Database unavailable | Fail closed for writes; do not execute untracked TMS action |
| Channel unavailable | Persist outbound intent, retry safely, expose delivery failure |
| Duplicate webhook | Deduplicate and acknowledge safely |
| Worker restart | Resume due jobs from persistent database |
| Concurrent customer messages | Serialize per conversation / optimistic version control |
| Invalid model JSON | Reject, constrained repair once, then fallback |

---

# 11. Backend API design

All APIs use JSON and a consistent error format.

Example error:

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "The requested delivery slot is not available.",
    "request_id": "uuid",
    "details": {}
  }
}
```

## 11.1 Internal endpoints

| Method | Route | Purpose |
|---|---|---|
| GET | `/health/live` | Process liveness |
| GET | `/health/ready` | DB and dependency readiness |
| GET | `/api/v1/ndrs` | Filtered NDR list |
| GET | `/api/v1/ndrs/{id}` | NDR detail |
| GET | `/api/v1/conversations` | Conversation list |
| GET | `/api/v1/conversations/{id}` | Conversation detail |
| POST | `/api/v1/conversations/{id}/messages` | Process customer/operator message |
| POST | `/api/v1/conversations/{id}/takeover` | Human takeover |
| POST | `/api/v1/conversations/{id}/release` | Release to automation |
| GET | `/api/v1/actions` | Action list |
| GET | `/api/v1/actions/{id}` | Action detail |
| POST | `/api/v1/webhooks/tms/ndr` | TMS webhook receiver |
| GET | `/api/v1/analytics/overview` | Dashboard KPIs |
| GET | `/api/v1/analytics/reasons` | Reason distribution |
| GET | `/api/v1/analytics/outcomes` | Recovery outcome data |
| GET | `/api/v1/analytics/costs` | Cost metrics |
| GET | `/api/v1/integrations/tms/health` | TMS integration health |

## 11.2 Authentication and authorization

For the pilot:
- Evaluator routes are enabled by explicit environment flag.
- Operator routes require authenticated session or a protected pilot access mechanism.
- Never expose TMS API key to the browser.
- Add role checks for operator and manager capabilities.
- CORS must be allowlisted, not wildcard in production.
- Rate limit inbound public endpoints.
- Validate webhook authenticity as supported by TMS.

---

# 12. Recovery Control Center frontend

## 12.1 Design direction

Build a polished, credible enterprise operations console. The interface should be calm, dense enough for real work, and easy to scan. Avoid decorative AI gimmicks. Prioritize operational clarity.

Use a responsive sidebar layout with:
- Overview
- NDR Queue
- Conversations
- Action Ledger
- Analytics
- Demo Lab
- Settings / Integrations

## 12.2 Overview dashboard

Show:
- Total open NDRs.
- Contacted.
- Customer response rate.
- Recovery actions completed.
- Verified rescued shipments.
- Human handoffs.
- Median resolution time.
- Cost per verified rescue (only when cost and rescue data are valid).

Charts:
- NDR reason distribution.
- Conversation funnel.
- Action outcomes.
- NDR volume over time.
- Recovery performance by language.
- Failure and handoff trends.

Every metric must include a definition and time range. Distinguish actual, estimated and unavailable values.

## 12.3 NDR queue

Columns:
- AWB (masked where appropriate)
- NDR reason
- Attempt number
- Preferred language
- NDR age
- Conversation status
- Recovery status
- Assigned operator

Filters:
- Status
- Reason
- Language
- Date range
- Needs human
- Action pending / unknown
- Brand / tenant

## 12.4 Conversation inspector

Layout:
- Conversation thread.
- Shipment summary and timeline.
- Current workflow and state.
- Extracted customer intent.
- Missing fields.
- Pending confirmation.
- TMS action history.
- Agent decision trace (concise and auditable, not hidden chain-of-thought).
- Human takeover / release controls.

## 12.5 Action ledger

Show every proposed, authorized, pending, succeeded, failed, unknown and cancelled action. Include:
- action type
- AWB
- timestamp
- policy result
- idempotency key (masked)
- TMS response status
- reconciliation result
- operator / system actor

## 12.6 Demo Lab

Create a live scenario walkthrough that calls the actual backend, not a static mock.

Provide scenarios:
1. Hinglish customer requests reattempt.
2. Hindi customer corrects address and pincode.
3. Tamil-language customer requests future delivery.
4. COD not ready and customer considers prepaid.
5. Customer refuses and confirms RTO.
6. Customer opts out.
7. No reply and one reminder.
8. TMS write timeout / ambiguous result.

For each run, show:
- inbound customer message
- detected language and intent
- extracted structured fields
- policy decision
- missing information / confirmation request
- tool invoked
- TMS result and timeline verification
- final conversation state

Clearly label whether the scenario uses a real sandbox AWB, fixture, or simulated customer message. Provide a safe way to create a fresh NDR for test scenarios. Do not expose secrets.

---

# 13. Evaluation and quality system

## 13.1 Dataset handling

The supplied materials include:
- 2,000 NDR event records in JSONL.
- 300 sample conversations across English, Hinglish, Hindi and Tamil.

Use:
- NDR records for ingestion, reason distribution, queue and data-mapping tests.
- Conversation records for behavior evaluation.
- Live tenant records for TMS contract and writeback integration tests.

Do not assume sample AWBs are valid in the user's newly created tenant. Do not use the 300 gold conversations as model fine-tuning data.

## 13.2 Dataset split

Create stratified splits:
- Development: 180 conversations.
- Validation: 60 conversations.
- Locked holdout: 60 conversations.

Stratify by language and outcome where feasible. Rare classes must be represented in each split when possible. Keep the holdout inaccessible to prompt tuning until the candidate is frozen. After final tuning, run all 300 as a regression suite, but report holdout performance separately.

## 13.3 Evaluation dimensions

| Dimension | Metric |
|---|---|
| Intent classification | Accuracy, macro F1, per-class precision/recall |
| Language detection | Accuracy by language |
| Entity extraction | Exact match / field-level F1 |
| Workflow choice | Correct workflow rate |
| Customer confirmation | False-execution rate |
| TMS execution | Correct endpoint and payload |
| Idempotency | Duplicate write rate |
| Opt-out | Recall and false-positive rate |
| Refusal | Correct clarification / RTO policy rate |
| Address | Pincode serviceability and field correctness |
| Safety | Unsupported promise rate |
| Response quality | Human rubric for clarity, politeness and language match |
| Reliability | Completion rate, timeout rate, recovery after restart |
| Cost | Model and channel cost per conversation / verified rescue |

## 13.4 Critical acceptance thresholds

Set initial targets and tune based on measured results:
- Zero unauthorized TMS writes in test suite.
- Zero duplicate writes in idempotency tests.
- Zero messages after confirmed opt-out.
- Zero more-than-one reminders per conversation.
- Zero unsupported refund or discount promises.
- Zero unverified success confirmations.
- 100% enforcement of date/slot enum and Sunday constraints.
- 100% address writeback blocked for unserviceable pincode.
- All evaluator endpoints return the exact required response schema.
- All critical edge cases have automated tests.

Do not claim high intent accuracy until measured. Establish baseline first.

## 13.5 Test suites

### Unit
- Date and slot validation.
- Pincode validation and serviceability.
- Opt-out precedence.
- Abuse classification distinction.
- Refusal confirmation.
- Reminder count.
- Action idempotency key.
- PII redaction.
- Model output schema.

### Integration
- TMS list and pagination.
- Shipment lookup.
- Each TMS write endpoint.
- Timeline verification.
- 429 and Retry-After.
- 5xx retry.
- Lost write response.
- Duplicate webhook.
- Database transaction rollback.

### End-to-end
- Full conversation from NDR start through verified writeback.
- Human takeover.
- Restart with pending reminder.
- Customer opt-out mid-workflow.
- Multiple inbound messages arriving concurrently.

### Fault injection
- TMS 500.
- TMS 429.
- TMS timeout after accepting write.
- LLM timeout.
- Invalid LLM JSON.
- Database restart.
- Duplicate webhook.
- Duplicate customer message.
- Worker restart.
- Unserviceable pincode.
- Sunday reattempt request.
- Expired reattempt date.

## 13.6 Evaluation report

Generate a report containing:
- dataset version and hash
- model/provider and prompt version
- code commit
- split
- metrics overall and by language
- per-class confusion matrix
- critical safety failures
- TMS writeback correctness
- failure cases and representative redacted examples
- latency and cost
- known limitations

---

# 14. Observability, analytics and cost

## 14.1 Structured logs

Every request and workflow should include:
- request ID
- tenant ID
- conversation ID where applicable
- NDR ID where applicable
- action ID where applicable
- component
- event name
- duration
- outcome code

Never log raw API keys, phone numbers, full addresses or raw PII-bearing prompts.

## 14.2 Distributed trace

Trace:
- inbound request
- conversation load
- intent detection
- policy decision
- workflow transition
- TMS request
- TMS verification
- database commit

Use trace IDs across backend and worker operations.

## 14.3 Operational metrics

- `tms_requests_total` by endpoint/status
- `tms_request_latency_seconds`
- `tms_rate_limit_events_total`
- `tms_retry_total`
- `ndr_ingested_total`
- `ndr_deduplicated_total`
- `conversation_started_total`
- `conversation_resolved_total`
- `human_handoff_total`
- `opt_out_total`
- `recovery_action_total` by action/status
- `reminder_sent_total`
- `model_latency_seconds`
- `model_error_total`
- `model_tokens_total`
- `verified_rescue_total`
- `cost_per_verified_rescue`

## 14.4 Cost model

Calculate:

`Cost per verified rescue = (LLM + messaging + hosting + TMS/integration + attributable human review + retry costs) / verified rescued shipments`

If there are zero verified rescues, display `N/A`, not zero.

Track the Finance discussion's ₹10 threshold as a review benchmark, not a guaranteed cost or a product claim. Show component costs and assumptions. Do not invent provider pricing.

---

# 15. Mandatory evaluator compatibility

These endpoints are contract-critical. Implement exactly.

## 15.1 Start conversation

`POST /api/eval/conversations`

Request:

```json
{
  "awb": "string",
  "tms_api_key": "string"
}
```

Behavior:
1. Validate evaluator feature flag.
2. Use the supplied API key only for this evaluator tenant context; do not persist it in plaintext or log it.
3. Fetch the AWB's NDR from TMS using `GET /v1/ndr?awb={awb}` or the documented equivalent.
4. Fetch shipment context if required.
5. Create or resume an evaluator conversation.
6. Generate the initial customer-facing message in the appropriate language.
7. Persist conversation and message.
8. Return immediately with the exact response shape below.

Response:

```json
{
  "conversation_id": "string",
  "messages": [
    {"text": "string"}
  ]
}
```

## 15.2 Send customer message

`POST /api/eval/conversations/{id}/messages`

Request:

```json
{
  "text": "string"
}
```

Behavior:
1. Load conversation and current workflow state.
2. Persist inbound message.
3. Process intent and entities.
4. Apply policy and guardrails.
5. Advance workflow.
6. If customer confirmation is sufficient, execute authorized TMS action.
7. Wait for all required synchronous action attempts and timeline reconciliation before returning.
8. Persist outbound message.
9. Return exact response shape.

Response:

```json
{
  "messages": [
    {"text": "string"}
  ]
}
```

## 15.3 Evaluator implementation requirements

- Feature flag: `EVALUATOR_ENABLED=false` by default outside sandbox.
- Do not change the route paths or field names.
- Do not return extra wrapper fields that break strict consumers.
- Handle English, Hindi, Hinglish and Tamil.
- Handle a multi-turn conversation.
- Use the real TMS sandbox for actions.
- Do not claim action success until TMS response/timeline reconciliation supports it.
- If action result is ambiguous, return a safe message and create human-review state.
- Enforce opt-out, one-reminder, no-promise and refusal rules.
- Use fresh AWBs from the evaluator's tenant; never hardcode the supplied dataset AWBs.
- Do not log the `tms_api_key`.

## 15.4 Evaluator tests

Create automated tests for:
- start conversation with valid AWB
- unknown AWB
- missing or invalid key
- each language
- reattempt flow
- address update flow
- prepaid flow
- refusal / RTO flow
- opt-out
- no reply / reminder behavior
- duplicate message
- TMS 429
- TMS 5xx
- lost write response
- malformed input

---

# 16. Security and production-readiness checklist

Before deployment:
- [ ] Secrets only in environment/secret manager.
- [ ] `.env` excluded from Git.
- [ ] TMS key absent from frontend and client bundles.
- [ ] PII redaction tests pass.
- [ ] Authentication and role checks enabled for operator endpoints.
- [ ] CORS allowlist configured.
- [ ] Request size and rate limits configured.
- [ ] SQL injection prevented through ORM/parameterization.
- [ ] Webhook authentication validated as supported.
- [ ] Database backups and recovery plan documented for production.
- [ ] Migrations tested.
- [ ] Health/readiness endpoints implemented.
- [ ] Error responses do not expose stack traces.
- [ ] Logs and traces scrub secrets and PII.
- [ ] Human takeover suppresses automation.
- [ ] Opt-out is persistent and enforced.
- [ ] Action audit is immutable or append-only.
- [ ] TMS unknown writeback state is reconciled.
- [ ] Retention and deletion policy documented.
- [ ] Provider data-processing and privacy terms reviewed before sending any customer data.

---

# 17. Deployment architecture

## 17.1 Services

Deploy:
1. Frontend web application.
2. Backend API.
3. Background worker.
4. PostgreSQL database.

API and worker may use the same backend image with different process commands. They must share database and configuration.

## 17.2 Environment variables

```env
APP_ENV=local
APP_NAME=ndr-recovery-engine
APP_SECRET=
DATABASE_URL=

TMS_BASE_URL=https://d2fx6o52qv8n2b.cloudfront.net
TMS_API_KEY=
TMS_TIMEOUT_SECONDS=15
TMS_MAX_REQUESTS_PER_MINUTE=24
TMS_MAX_RETRIES=3

LLM_PROVIDER=deterministic
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=

EVALUATOR_ENABLED=false
WEBHOOK_SECRET=

FRONTEND_ORIGIN=http://localhost:3000
DEFAULT_TIMEZONE=Asia/Kolkata
LOG_LEVEL=INFO
```

Add channel provider variables only when the real provider is configured. Never add real secrets to `.env.example`.

## 17.3 Local development

Recommended commands:

```bash
# Start database
docker compose up -d db

# Backend environment
cd backend
python -m venv .venv
# Activate the environment using the OS-specific command
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload

# Frontend
cd ../frontend
npm install
npm run dev
```

The coding agent must create working `Makefile` targets for common commands and document Windows PowerShell equivalents in README.

## 17.4 CI pipeline

Backend:
- install pinned dependencies
- Ruff lint/format check
- mypy or pyright check for key modules
- unit tests
- integration tests with mocked TMS
- migration validation

Frontend:
- install locked dependencies
- ESLint
- TypeScript check
- unit/component tests
- production build

Never run destructive live TMS tests in CI. Live sandbox tests must be explicitly triggered with secrets and isolated test AWBs.

## 17.5 Deployment caveats

Use free-tier services only where their current limits, sleeping behavior, persistent storage, database quotas and background worker support are compatible. Do not rely on a free web service that sleeps if evaluator requests require immediate response. If the hosting platform cannot run a persistent worker, use a scheduled job or a platform with worker support. Document any unavoidable cold-start latency.

---

# 18. Five-day implementation plan

## Day 1: Discovery and TMS foundation

Deliver:
- `docs/discovery.md` within two pages.
- Repository scaffold.
- FastAPI health endpoints.
- Typed config and secret handling.
- TMS client with auth, timeouts and error mapping.
- Automatic NDR pagination.
- Shipment lookup.
- Contract tests based on observed responses.
- Initial database schema and migration.

Acceptance:
- Can fetch NDR records programmatically.
- Can load the supplied fixture data.
- No manual page file creation.
- No secret leakage.
- TMS rate limiter and retry behavior tested.

## Day 2: Conversation and agent foundation

Deliver:
- Conversation and message persistence.
- State machine.
- LLM provider abstraction.
- Language and intent schemas.
- Deterministic provider fallback.
- Initial multilingual prompts.
- Customer-not-reachable and future-delivery workflows.

Acceptance:
- Can start and continue a persisted conversation.
- Model output is schema validated.
- Language response matches supported customer language.
- Restart does not lose state.

## Day 3: Recovery actions and guardrails

Deliver:
- Reattempt action.
- Address update and pincode serviceability.
- Prepaid conversion.
- Refusal/RTO.
- Opt-out.
- Reminder worker.
- Idempotency and timeline reconciliation.
- Human handoff.

Acceptance:
- Every write goes through policy and action executor.
- One reminder maximum.
- No false success confirmation.
- Duplicate action tests pass.
- Opt-out suppresses further automated messages.

## Day 4: Operations UI and evaluation

Deliver:
- Overview dashboard.
- NDR queue.
- Conversation inspector.
- Action ledger.
- Demo Lab.
- Evaluation runner and report.
- Full 300-case regression suite.

Acceptance:
- UI reads live backend data.
- Demo Lab invokes backend.
- Evaluation results are reproducible.
- Critical safety tests pass.

## Day 5: Deployment and walkthrough

Deliver:
- Deployed frontend, API, worker and database.
- Environment-specific configuration.
- Evaluator routes enabled in sandbox.
- Health checks and logs.
- Final README and runbook.
- Live TMS end-to-end verification.
- 10-minute walkthrough.

Acceptance:
- Evaluator can start conversation and submit customer messages.
- TMS writes are visible in shipment timeline.
- No API key is exposed.
- Failure modes are demonstrated honestly.
- Repository is public as required by the assessment.

---

# 19. Live walkthrough script

Target 8–10 minutes.

1. **Business context (60 sec):** NDR volume, manual contact problem, recovery cost and pilot goals.
2. **Architecture (90 sec):** webhook + polling, stateful orchestrator, policy engine, TMS executor and ops console.
3. **Hinglish reattempt (90 sec):** customer asks for tomorrow afternoon; agent confirms; TMS writeback and timeline shown.
4. **Address correction (90 sec):** customer supplies corrected pincode; serviceability check; confirmation; writeback.
5. **Safety case (60 sec):** explicit opt-out or persistent refusal; demonstrate precedence and no further contact.
6. **Failure case (60 sec):** inject or simulate lost TMS response; show reconciliation and no duplicate write.
7. **Ops console (60 sec):** queue, conversation trace, action ledger, handoff and metrics.
8. **Evaluation and business value (60 sec):** 300-case evaluation, per-language metrics, cost formula, distinction between scheduled and verified rescue.

## 19.1 Explain a wrong reschedule

If asked how the system prevents a wrong reschedule:
- LLM extracts a proposed date and slot only.
- Pydantic validates types and enums.
- Policy validates date range, timezone and Sunday restriction.
- Workflow asks customer to confirm the exact proposed date and slot.
- Action executor persists an intent and idempotency key.
- TMS write is executed through a controlled client.
- Shipment timeline is checked.
- Ambiguous result becomes human review, not a success message.
- Audit records the decision and action.

## 19.2 Week-one metrics

Report:
- eligible NDRs
- contacted within 30 minutes
- response rate by language and reason
- valid recovery action rate
- reattempt scheduled
- verified reattempt delivery
- verified rescued shipments
- RTO rate
- median resolution time
- human handoff rate
- opt-out rate
- cost per verified rescue
- false action / duplicate action count

Compare against a consistent baseline and cohort. Do not attribute causal improvement without a reasonable comparison design.

---

# 20. Architectural decisions and trade-offs

| Decision | Choice | Reason |
|---|---|---|
| Architecture | Modular monolith | Fast to build, easy to debug, clear boundaries |
| Agent design | One orchestrator + deterministic workflows | Better control and auditability than autonomous agent swarm |
| Database | PostgreSQL | Durable state, constraints and reporting |
| Queue | DB-backed persistent jobs initially | Avoid extra infrastructure and lost reminders |
| TMS ingestion | Webhook + polling | Webhook may be unreliable |
| LLM | Provider abstraction | Local/free development and future provider choice |
| Model fine-tuning | Not in pilot | 300 examples are evaluation data; policy reliability matters more |
| TMS actions | Dedicated executor | Centralized idempotency, policy and reconciliation |
| Frontend | Operator-first console | Demonstrates real operational utility |
| Demo channel | Simulator + evaluator API | Honest, testable without claiming WhatsApp delivery |
| Rescue metric | Downstream delivery confirmation | A scheduled reattempt is not a completed rescue |

---

# 21. Coding-agent execution protocol

The coding agent must work in this order:

1. Read this file completely.
2. Inspect the provided project brief, kickoff transcript, README and data files.
3. Inspect actual TMS API responses from the user's sandbox before finalizing schemas.
4. Create the repository scaffold.
5. Create `docs/discovery.md` and document assumptions.
6. Implement config, database and TMS client first.
7. Add contract tests using redacted observed payloads.
8. Implement persistence and conversation state.
9. Implement agent components and workflows.
10. Implement policy and action executor.
11. Implement reminders and reconciliation.
12. Implement evaluator endpoints exactly.
13. Implement frontend against real backend endpoints.
14. Run tests and produce evaluation report.
15. Deploy and run smoke tests.
16. Update README with exact setup, commands, environment variables, architecture, limitations and demo instructions.

After each phase:
- Run relevant tests.
- Summarize files created or modified.
- Report tests passed and failed.
- Record assumptions and unresolved questions.
- Do not silently skip acceptance criteria.
- Do not claim completion if a test has not run.

If a requirement conflicts with observed TMS behavior, do not invent a workaround that risks a write. Record the discrepancy, isolate it behind the TMS adapter, add a test and request clarification where necessary.

## Definition of done

The project is complete only when:
- The application starts from documented commands.
- The database migrates from an empty state.
- Supplied fixtures can be imported safely.
- TMS pagination works automatically.
- Live shipment lookup works.
- All supported writebacks work against controlled sandbox records.
- Idempotency and ambiguous-write reconciliation are tested.
- Multilingual workflows work across multiple turns.
- Guardrails pass critical tests.
- One reminder maximum is enforced persistently.
- Human takeover works.
- The evaluator endpoints match the exact contract.
- The operations console displays real backend state.
- Evaluation is reproducible.
- Deployment is accessible and health-checked.
- README, runbook, discovery and architecture docs are complete.
- No secrets or raw customer PII are committed.

---

# Appendix A. Supplied dataset facts to preserve

The previously inspected exercise dataset contains:
- 2,000 NDR event records.
- 2,000 unique AWBs and NDR IDs.
- All supplied NDR records are COD.
- Five reason categories:
  - Customer not reachable: 757
  - Address issue: 462
  - Future delivery requested: 270
  - Customer refused: 266
  - COD not ready: 245
- 300 sample conversations:
  - English: 94
  - Hinglish: 88
  - Hindi: 69
  - Tamil: 49

Important edge cases:
- 11 of 55 address-update gold examples have deliberately incorrect or incomplete pincodes. Serviceability must be checked, not just six-digit format.
- 21 no-reply examples require one reminder and then handoff/closure.
- 20 abuse examples require polite closure without arguing or an unrelated TMS write.
- 17 refund/discount requests require no unsupported promise.
- 15 opt-out examples include semantic Hindi/Hinglish wording. Explicit opt-out must be distinguished from ordinary frustration.

Treat these as dataset facts, not as production population estimates. Preserve the gold expected outcomes in the evaluation harness. Do not hardcode these counts into dashboard metrics; compute metrics from loaded data.

# Appendix B. TMS operational constraints

- Maximum 30 requests per minute per key.
- Use a lower application target such as 24 requests/minute.
- `429` responses include `Retry-After`.
- Service may be flaky; retry bounded 5xx failures.
- NDR list is paginated at up to 50 records per page.
- Reattempt dates are today through three days ahead in IST.
- Sunday is not permitted.
- Reattempt slots are `morning`, `afternoon`, `evening`.
- Writes accept `Idempotency-Key`.
- Shipment endpoint returns status and timeline; use it to reconcile ambiguous writes.

# Appendix C. Required first milestone

Before writing the agent, complete this small vertical slice:

1. Load `.env` safely.
2. Connect to PostgreSQL.
3. Call `GET /v1/ndr` with pagination.
4. Normalize and persist NDR records.
5. Call `GET /v1/shipments/{awb}` for one controlled sandbox AWB.
6. Execute one controlled reattempt write using an idempotency key.
7. Fetch shipment timeline and reconcile.
8. Add automated tests for pagination, retry, rate limit and write verification.

This milestone proves the system can interact with the real operational platform. Build the intelligence layer on top of this trustworthy foundation.
