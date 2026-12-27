# Current project context

Updated 26 December 2026. The [assignment outcomes](requirements-and-outcomes.md)
and [master specification](MASTER_SPEC.md) define the work. Target the earlier
26 December 23:59 IST deadline. The live link must last through 31 January 2027.

The hosted sandbox pilot uses Vercel for both the [operator console](https://ndr-redressal-agent.vercel.app/)
and the [FastAPI backend](https://backend-jet-three-49.vercel.app/), with Supabase PostgreSQL
and a five-minute Cron worker. A fresh sandbox reattempt passed through both public
evaluator routes and matched the independent TMS lookup. See [release evidence](TEST_REPORT.md)
for the deployed revision and verified checks.

Start with [architecture](../ARCHITECTURE.md) and [release evidence](TEST_REPORT.md).
The public homepage links to a guest console at `/demo`. Guests can inspect a
disposable timeout case in the queue, conversation, action ledger and timeline.
Operators authenticate separately to access real queue, messages, timeline, actions,
demo lab and analytics.
Customer chat uses a conversation link. Treat these links as sensitive capabilities.
Evaluator requests and chat share FastAPI workflow rules and TMS reconciliation.

Read [Agent guide](AGENT_GUIDE.md) for the current prompt, consent checks, tools and evaluation commands. Practice chat creates disposable synthetic conversations in a local process. Live inbox creation can fail independently.

The Demo Lab inbox has real sandbox failures with saved first messages. On 26 December three cases remained active. The TMS returned 500 during refill. Practice chat covers all five reasons independently. Open a
case and enter replies in the simulator. Demo Lab shows only active sandbox chats. Scripted checks are available through the API. See [Demo Lab](DEMO_LAB.md).
With Gemini enabled, eligible turns use structured intent classification before
rule-based interpretation. Explicit safety commands, sensitive address turns,
date validation, PIN serviceability and TMS execution remain local policy. Gemini may identify semantic consent against a versioned proposal. The application checks scope and consent before dispatch.
Curated replies cover English, Hinglish, Hindi and Tamil.

## Maintenance map

- backend/app/main.py owns HTTP contracts, ingestion and evaluator entry.
- workflow.py owns transitions, localized replies, confirmation, write intents,
  opt-out and reminder handoff. llm.py handles optional interpretation.
- tms.py handles retries and pagination. reconcile.py verifies shipment evidence.
- models.py, db.py and Alembic own storage. worker.py supports persistent and scheduled execution.
- frontend/components holds the console. Next.js rewrites same-origin API calls to
  the server-side `API_ORIGIN`. Local development defaults to the backend on port 8000.
- The [endpoint reference](API_REFERENCE.md) includes the maintained behavioral contract.
  Update api_contract.md then regenerate on API changes.
- [Development log](DEVELOPMENT_LOG.md), [audit](AUDIT_REPORT.md) and
  [roadmap](ROADMAP.md) capture release decisions. Update them with every meaningful change.

Operators can set brand overrides in Settings. Policies resolve by exact TMS
brand, with saved database settings ahead of `BRAND_POLICIES` JSON and pilot
defaults. Tone applies to new openings. Unsupported languages route to a human.
Disallowed actions are blocked before confirmation and at execution. STOP is unconditional.
The demo lab separates fictional customers because the sandbox reuses contact data.
Real customer opt-outs remain persistent.

## 26 December 2026 · Order identification

The first message now identifies the merchant and items when available. See app/order_context.py and the recognizing phase in workflow.py. Existing chats can recover missing details through a matched NDR lookup.

Order-identification questions are distinct from questions about the amount due.
Since the current delivery context has no verified total, amount questions direct the
customer to the store's order confirmation/details and do not confirm a pending action.
For COD-not-ready cases without a pending proposal, the response then asks whether the
customer prefers online payment or another delivery day, keeping the conversation tied
to its recovery goal.

RTO requires customer clarification when refusal is ambiguous, then explicit customer
confirmation and verified TMS write-back; there is no separate supervisor approval
gate by default. “Never ordered this” is not treated as an immediate RTO. Outbound
voice is deferred: no provider is configured, and no calls or call capture are active.
See [roadmap](ROADMAP.md) for the approved future-call constraints.
