# Current project context

Updated 24 December 2026. The [assignment outcomes](requirements-and-outcomes.md)
and [master specification](MASTER_SPEC.md) define the work. Target the earlier
26 December 23:59 IST deadline. The live link must last through 31 January 2027.

Start with [architecture](../ARCHITECTURE.md) and [release evidence](TEST_REPORT.md).
The Next.js login has a disposable timeout replay. Operators authenticate with a
session token to access the queue, messages, timeline, actions, demo lab and analytics.
Customer chat uses a conversation link. Treat these links as sensitive capabilities.
Evaluator requests and chat share FastAPI workflow rules and TMS reconciliation.

The Demo Lab inbox has real sandbox failures with saved first messages. Open a
case and enter replies in the simulator. Scripted scenario cards are separate.
With Gemini enabled, eligible turns use structured intent classification before
rule-based interpretation. Explicit safety commands, sensitive address turns,
confirmations, dates, PIN serviceability and TMS execution remain local policy.
Curated replies cover English, Hinglish, Hindi and Tamil.

## Maintenance map

- backend/app/main.py owns HTTP contracts, ingestion and evaluator entry.
- workflow.py owns transitions, localized replies, confirmation, write intents,
  opt-out and reminder handoff. llm.py handles optional interpretation.
- tms.py handles retries and pagination. reconcile.py verifies shipment evidence.
- models.py, db.py and Alembic own storage. worker.py supports persistent and scheduled execution.
- frontend/components holds the console. frontend/lib/api.ts selects the origin.
- The [endpoint reference](API_REFERENCE.md) includes the maintained behavioral contract.
  Update api_contract.md then regenerate on API changes.
- [Development log](DEVELOPMENT_LOG.md), [audit](AUDIT_REPORT.md) and
  [roadmap](ROADMAP.md) capture release decisions. Update them with every meaningful change.

Brand overrides are opt-in via BRAND_POLICIES JSON, exact brand names, standard or
warm opening, language set and action allowlist. Unsupported languages route to
a human. Disallowed actions are blocked at execution. STOP is unconditional.
The demo lab separates fictional customers because the sandbox reuses contact data.
Real customer opt-outs remain persistent.
