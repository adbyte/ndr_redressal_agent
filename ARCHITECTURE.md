# Dellivery NDR Recovery Engine

One recovery workflow serves the customer simulator, evaluator API, and operator console. PostgreSQL stores the decisions and action evidence. The TMS remains authoritative for courier state.

```mermaid
flowchart LR
  R[Reviewer] --> W[Next.js on Vercel]
  O[Authenticated operator] --> W
  C[Customer simulator or evaluator] --> W
  W -->|Same-origin API rewrites| A[FastAPI on Vercel]
  A -->|Public replay| I[Disposable SQLite]
  A -->|Recovery workflow and policy| P[(Supabase Postgres)]
  A -->|Sandbox reads and verified writes| T[Dellivery TMS]
  A -.->|Optional minimized interpretation| G[Gemini]
  S[Supabase Cron and Vault] -->|Authenticated tick| A
```

## Entry points and state

| Entry point | Identity and state | What it can do |
|---|---|---|
| Guest console at `/demo` | Public route. One isolated SQLite replay per request. | Inspect a synthetic queue item, conversation, action and timeline. |
| Operator console | `X-Ops-Token`. Reads and writes shared application state through protected endpoints. | Review exceptions, take over conversations, reconcile actions, edit brand policies and open authorized sandbox demos. |
| Customer simulator | Scoped conversation URL. | Read that conversation and send a turn. Treat the URL as a credential. |
| Evaluator | Feature-gated exact routes. A supplied sandbox key binds the shipment on start. | Load its sandbox shipment and drive the same customer workflow. |
| Worker | Supabase Vault supplies the backend scheduler token. | Poll sandbox NDRs, send simulator reminders, reconcile outstanding actions and refresh delivery outcomes. |

The browser calls same-origin Next.js rewrites. The Vercel backend connects to PostgreSQL through Supavisor's transaction pooler. Local development can use SQLite, and local migrations use the PostgreSQL session pooler. The scheduler invokes a five-minute worker tick independently of the development PC. PostgreSQL advisory locking prevents overlapping ticks. Each tick reads the first page and one rotating backlog page of up to 25 records each. Manual and local polling retain full pagination.

## Feature map

| Capability | Behavior and evidence |
|---|---|
| Ingestion and identity | Poll paginated NDRs, accept authenticated webhooks when configured, deduplicate the source event and retain normalized attempt metadata. A customer can ask which merchant or item the delivery concerns. The workflow avoids guessing an amount due. |
| Multilingual recovery | English, Hinglish, Hindi and Tamil share the same workflow. It supports delivery slots, address correction, online payment conversion for COD and confirmed refusal for RTO. |
| Address serviceability | Verify the proposed PIN through the TMS before confirmation. Reject unserviceable PINs and route failed lookups to review. A short-lived verification applies only to the proposed PIN. |
| Aging and follow-up | Queue filters and oldest-first sorting use the failed attempt timestamp, or creation time when it is missing. The cloud worker records one due reminder for an unanswered, eligible conversation. Reply, STOP, takeover and terminal state block it. |
| Human oversight | Operators inspect the conversation, decision trace and action ledger, then take over or release a case when appropriate. An ambiguous write stays visible as unknown until evidence confirms it. |
| Brand controls | Exact-brand tone, language and action policies apply consistently in new openings and active workflows. Changes persist in Postgres without redeploying. |
| Analytics and outcomes | Track handoffs, action states, demand by reason and language, and time to resolution. Separate verified delivered rescues from successful write-backs. Costs are estimated or unavailable when inputs are missing. |
| Sandbox and public evaluation | The protected Demo Lab can create a fresh sandbox shipment or start an isolated practice session. The public guest console presents a self-contained timeout fixture. The evaluator uses the same workflow with its own sandbox identity. |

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

### Persistence and failure handling

The primary records are shipments keyed by AWB, conversations, messages, action records, timeline events, customer suppression hashes and integration state. A unique idempotency key protects action records, while a conversation row lock guards concurrent changes on PostgreSQL. The out-of-process worker reads the same database and honors due-time, reply and suppression state. A deployment restart does not reset the reminder count or pending action ledger.

The adapter bounds retries and respects upstream rate limits. The workflow does not turn a transport timeout or HTTP success alone into successful delivery. Reconciliation checks the relevant action state and logs uncertainty. Older or unrelated courier events remain a known risk for ambiguous-write attribution. See [release evidence](docs/TEST_REPORT.md) for the verified scenarios and limits.

## Evaluation and meaningful limits

- Public CI runs unit and contract tests and a synthetic dialogue matrix. It needs neither the challenge corpus nor live credentials.
- The supplied 300-case gold replay, split manifest and observed results are separate evidence. Run it privately with the supplied data. Accuracy on that corpus does not establish generalization to hidden or free-form conversations.
- Live sandbox smoke tests use fresh authorized AWBs and verify exact proposals against the TMS. A simulated timeout does not establish a real upstream failure recovery.
- Pilot limits include a shared operator credential, locally scoped abuse/rate counters, practice rooms that can expire across instances, no real messaging channel and no loaded pilot comparison cohort. AWBs are globally keyed, so independent overlapping tenant namespaces need a tenant-qualified data model before broader deployment.
