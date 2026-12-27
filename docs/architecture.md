# Architecture and operating boundaries

The system is a modular monolith with a separate Next.js UI. FastAPI owns conversation state, policy, operator actions, and the TMS adapter. The [deployment diagram](../ARCHITECTURE.md) shows the hosted topology.

## Entry points and state

| Entry point | Identity and state | What it can do |
|---|---|---|
| Guest console at `/demo` | Public route. One isolated SQLite replay per request. | Inspect a synthetic queue item, conversation, action and timeline. |
| Operator console | `X-Ops-Token`. Reads and writes shared application state through protected endpoints. | Review exceptions, take over conversations, reconcile actions, edit brand policies and open authorized sandbox demos. |
| Customer simulator | Scoped conversation URL. | Read that conversation and send a turn. Treat the URL as a credential. |
| Evaluator | Feature-gated exact routes. A supplied sandbox key binds the shipment on start. | Load its sandbox shipment and drive the same customer workflow. |
| Worker | Supabase Vault supplies the backend scheduler token. | Poll sandbox NDRs, send simulator reminders, reconcile outstanding actions and refresh delivery outcomes. |

The browser calls same-origin Next.js rewrites. The Vercel backend connects to PostgreSQL through Supavisor's transaction pooler. Local development can use SQLite, and local migrations use the PostgreSQL session pooler. The scheduler invokes a five-minute worker tick independently of the development PC. PostgreSQL advisory locking prevents overlapping ticks. Each tick reads the first page and one rotating backlog page of up to 25 records each. Manual and local polling retain full pagination.

## Decision context and write path

1. Normalize the matched NDR and deduplicate its source event. Keep shipment reason, language, brand, encrypted order context and suppression state before opening the conversation.
2. Check STOP, operator control and abuse locally. Gather only the fields needed for the active request. The model, when enabled and eligible, receives minimized input and the applicable conversation and proposal context. Address-like inputs stay outside the hosted model path.
3. Validate the structured result. Freeze the candidate action and its version for confirmation. A clarification or an amount question does not authorize the pending action. Changes to date, slot or other fields require fresh confirmation.
4. Recheck brand action policy and execution constraints. Reattempts use IST and exclude Sunday. Address updates require PIN serviceability. A standalone acceptance only applies to the current valid proposal.
5. Persist an action intent and stable idempotency key, then call the TMS. Check the shipment projection or event evidence before claiming success. A timeout with unclear evidence moves to human review. Delivery metrics require a later verified delivered state.

### Brand policy

Operators configure `standard` or `warm` opening tone, one or more of the four supported languages, and an allowlist of recovery actions. The exact TMS brand name is the lookup key. A saved database override precedes the matching `BRAND_POLICIES` environment entry, then the pilot defaults. An empty action list disables recovery writes for the brand. STOP still applies. New openings and automated turns respect language coverage, including reminders. The executor checks the latest policy again before a write. Reset removes the saved override and restores its fallback.

## Module map and observability

| Module | Owns |
|---|---|
| `main.py`, `security.py` | HTTP contracts, credentials, request limits, redaction boundaries and operator access. |
| `workflow.py`, `dialogue.py`, `llm.py` | Workflow state, proposals and structured interpretation. Provider output has no direct TMS access. |
| `brand_policy.py`, `config.py` | Exact-brand resolution, validation, fallback and persistent operator overrides. |
| `tms.py`, `reconcile.py`, `worker.py` | Pagination, retry budgets, reconciliation and scheduler work. |
| `models.py`, `db.py`, migrations | Shipments, conversations, encrypted fields, action ledger and integration state. |
| `analytics.py`, `serializers.py` | Redacted operator views, measured versus estimated metrics, delivery attribution and costs. |
| `demo.py`, `practice.py` | Authorized sandbox demos, isolated public fixture and disposable practice sessions. |

Encrypted data includes conversation messages, TMS credentials and sensitive payloads. The operator views provide redacted evidence. The action ledger and timeline connect customer confirmation and TMS outcome. Sync health records the last successful poll and failure category. The server shares no operator token with the public guest console.

## Evaluation and meaningful limits

- Public CI runs unit and contract tests and a synthetic dialogue matrix. It needs neither the challenge corpus nor live credentials.
- The supplied 300-case gold replay, split manifest and observed results are separate evidence. Run it privately with the supplied data. Accuracy on that corpus does not establish generalization to hidden or free-form conversations.
- Live sandbox smoke tests use fresh authorized AWBs and verify exact proposals against the TMS. A simulated timeout does not establish a real upstream failure recovery.
- Pilot limits include a shared operator credential, locally scoped abuse/rate counters, practice rooms that can expire across instances, no real messaging channel and no loaded pilot comparison cohort. AWBs are globally keyed, so independent overlapping tenant namespaces need a tenant-qualified data model before broader deployment.

See the [API contract](api_contract.md), [data model](data_model.md), [threat model](threat_model.md) and [release gates](RELEASE_CHECKLIST.md).
