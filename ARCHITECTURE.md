# Dellivery NDR Rescue

```mermaid
flowchart LR
  Browser[Ops console and customer simulator] --> V[Vercel Next.js]
  Evaluator --> V
  V -->|API and health rewrites| A[Vercel FastAPI]
  Cron[Supabase Cron] -->|private token| A
  A --> W[Workflow and policy]
  W --> P[(PostgreSQL)]
  W -->|read, act, reconcile| T[Sandbox TMS]
  W -. optional redacted intent .-> G[Gemini]
```

This is the target cloud topology. See [release evidence](docs/TEST_REPORT.md) for actual coverage.

## Ownership and data flow

The polling client follows the TMS next-page pointer. It stores normalized shipment
state, starts conversations and schedules reminders. The evaluator opens a shipment
with its own key. Customer messages advance the same state machine in both channels.
Structured fields are checked before a confirmation can create an action. The operator
can take over. STOP overrides automation and creates a suppression record.

A shipment (AWB primary key) has conversations, messages via conversation ID,
timeline events and action records. Each action has a unique idempotency key derived
from the shipment, action and canonical payload. A durable intent precedes the write.
The timeline is checked before reporting success. Unknown outcomes stay visible for
reconciliation. Customer contact hashes support suppression. Sensitive messages,
payloads and credentials use application encryption. Integration state records sync health.

## Trade-offs

- A modular monolith keeps synchronous evaluator calls and timeline verification together.
  The in-memory TMS limiter and conversation lock are local to each process.
  Verify contention and rate limits for the Vercel deployment before release.
- A PostgreSQL transaction lock excludes overlapping cron batches. Reminder row locks
  protect due work. The local worker uses the same workflow without a cloud scheduler.
- An AWB collision across credentials returns 409. Supporting independent overlapping
  AWB namespaces requires tenant-qualified database keys throughout.
- Deterministic policy keeps consent and actions inspectable, with weaker coverage for
  novel phrasing. The optional model cannot issue TMS requests.
- Free hosting can delay cold requests. A verified rescue action is an intermediate
  operational signal. Only later delivery events prove actual re-attempt success.

See [module design](docs/architecture.md), [storage](docs/data_model.md),
[API reference](docs/API_REFERENCE.md) and [threat model](docs/threat_model.md).
