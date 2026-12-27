# Development log

## 21–22 December 2026

Git history records initial setup and the local infrastructure scaffold. The working
tree then contained substantial uncommitted backend, frontend and test work.
Earlier implementation dates cannot be reliably reconstructed from the working tree.

## 24 December 2026

- Audited assignment requirements and tested the pre-existing application. Baseline
  was 72 backend and six frontend tests. Verified repository creation after unlock.
- Added evaluator key conflict checks, validation redaction, safer route logging and
  regression tests. Public evaluator wire shapes remain unchanged.
- Added an isolated timeout replay at login, Vercel rewrites, Render configuration,
  authenticated scheduled jobs, reminder row claiming and PostgreSQL CI coverage.
- Extended live smoke to all scripted scenarios. Corrected the Hindi pincode and
  isolated synthetic identities after reproducing STOP suppression in the next demo.
- Added brand-specific tone and policy controls, a generated API inventory, deployment
  probe, docs, CI drift check and project skill. No new database revision was needed.
- See TEST_REPORT.md for evidence. Provider provisioning and hosted acceptance remain open.

For each future change record date, rationale, touched behavior, test evidence, data
migration or rollback implications and the next unresolved risk.

## Supabase setup

- Connected to the new Supabase project in AWS eu-west-1 through its session
  pooler. Replaced the duplicate local database settings with one psycopg URI
  requiring TLS. Applied and verified all four Alembic revisions on the empty
  database. PostgreSQL state is ready for the Vercel backend setup.

## Local verification and repository cleanup

- Removed the Dockerfiles, container ignore files, Compose manifest and Render
  blueprint. Local development uses Uvicorn and Next.js directly. The cloud
  deployment guide and scheduler origin check now target Vercel and Supabase.
- Checked the local API against the migrated Supabase database. Readiness,
  operator authentication and the isolated public replay passed.
- Added Windows start and stop batch files for the local API and web console.
  The launcher waits for readiness and tracks its own processes for shutdown.

## Address chat and demo walkthrough

- Recognize PIN code and postal code labels, retain address fields that follow
  a PIN, and request fresh confirmation when collected details change. Keep
  serviceability checks and timeline verification in the action workflow.
- Keep address-issue conversations and pending address updates off Gemini
  alongside the message-level address guard. The local stack still defaults to
  deterministic interpretation.
- Use isolated synthetic contact identities in both interactive and scripted Demo
  Lab creation. Document the interactive walkthrough separately from scripted
  scenario replays.

## Polished multilingual inbox and Gemini interpretation

- Added a persistent four-language demo inbox. It prepares fresh sandbox
  failures and saves opening messages without submitting customer turns.
- Updated localized greetings, follow-up questions and confirmation copy.
  Check PIN serviceability before asking the customer to confirm the address.
- Enabled Gemini in the local environment for eligible conversational turns.
  The structured response can propose a revised slot. The workflow requires
  confirmation of that revised slot before attempting a write.
- Verified the configured Gemini model on a synthetic Hinglish correction and
  verified four active demo chats with saved openings in Supabase.

## Sidebar and release review

- Removed the sidebar safety copy and its unused styles. Navigation and sign-out
  remain in the sidebar.
- Updated the audit against mandatory and optional assignment outcomes using the
  current local, Supabase and sandbox evidence.
- Corrected rescue counting across the overview, breakdowns, queue and costs.
  A completed action awaits delivery. Polls rotate through three candidate AWBs
  and record delivery.verified only for matching delivered TMS snapshots.

## 26 December 2026 · Conversation agent

Implemented dialogue-v3.1, scoped tool inputs, chat proposal versions, private address handling, in-context revisions, localized choices, decision summaries, quota cooldown, additional replay commands and a disposable practice channel. No migration. See AGENT_GUIDE.md for operation and rollback and TEST_REPORT.md for evidence. Public deployment remains deferred.

## 26 December 2026 · Order identification

The NDR included items but the workflow discarded them. Added localized order identification, encrypted conversation-scoped facts, read-only lookup for older chats and a separate recognition step before resuming payment or other proposals. No migration. Roll back the application revision together and keep the encryption key. Previously saved replies remain unchanged.

## 26 December 2026 · Order-price questions

Reproduced that “kya order kia tha exactly?” could fall through to model interpretation
because the local order matcher required “kiya”; when a price question was then
misclassified as an order-identity question, the workflow repeated the product and
recognition prompt. Added local separation for order-identification and amount-due
questions, a structured `payment` question topic, and localized guidance to check the
store's order confirmation when the verified delivery context has no total. Amount
questions retain any pending action and cannot authorize a write. A model's
order-question topic is also checked against the customer's text, so an unrelated
delivery preference falls back to local date/slot handling. Roman-Hindi order and
amount questions also switch the reply language to Hinglish. Added focused
regressions for the reported exchange, pending confirmation, model-topic routing and
delivery preference. Deterministic `test_llm.py`, `test_api_workflow.py`,
`test_workflow_rules.py` and `test_workflow_edge_cases.py`: 72 passed; generated API
reference check passed. A default-provider run exposed intermittent model-dependent
behavior in an unrelated refusal test; its deterministic rerun passed. Ruff was
unavailable in the active Python environment.
The no-total answer now resumes the COD-specific recovery choice when no proposal is
pending: online payment or another delivery day. A pending proposal still gets its
own missing-detail or confirmation prompt.
No schema migration; rollback is an application/doc change. Remaining risk: the TMS
conversation context currently has no verified total amount, so the bot must not
quote one.

## 26 December 2026 · RTO and outbound voice review

Reviewed the brief's nine labeled outcomes and refusal/RTO policy. The initial
“never ordered this” response was advancing to RTO confirmation instead of first
clarifying whether the customer still wanted delivery. It now asks that clarification
once, allows a clear delivery or return choice, requires customer confirmation before
the RTO TMS write, and hands off unresolved replies without a write. Model
interpretation is bypassed for the CUSTOMER_REFUSED workflow. Per the user's decision,
there is no additional supervisor approval for every RTO.

Outbound voice is deferred because no provider or credentials are selected. Recorded
the future design in ROADMAP.md: operator-initiated for eligible cases, no calls to
opted-out customers, structured outcome and operator notes only, and no recording or
transcription without separate approval. No voice code or live calls were added.
Deterministic `test_llm.py`, `test_api_workflow.py`, `test_workflow_rules.py` and
`test_workflow_edge_cases.py`: 75 passed, including customer-confirmed RTO and
handoff-after-one-clarification cases. API reference check passed. No database
migration; telephony remains unimplemented until a provider and consent policy are
selected.

## 26 December 2026 · Demo Lab

Simplified Demo Lab to a new-chat form and active sandbox inbox. Removed scripted execution and proof text from the console. Filtered inactive, suppressed and taken-over cases server-side, and moved refill matching inside the lock. Removed transcript loading and the previous 24-row cutoff. No database migration. Roll back the API and UI together to restore the previous inventory. See DEMO_LAB.md for test coverage and API access.

Corrected mobile sidebar wrapping after browser testing exposed horizontal overflow. See TEST_REPORT.md.

## 26 December 2026 · Release cleanup

Removed the unused Postman workspace pointer and generated TypeScript build state.
Ignored local Vercel project metadata. Retained the spec-required Makefile, MIT
license, migrations, scheduler and evaluation fixtures. Codex also corrected a
type inconsistency in refusal handling and reformatted two existing test files.
No schema or endpoint changes. The release is still pending Vercel sign-in and
hosted evaluator, sandbox timeline and scheduler verification.

## Hosted connection setup

Confirmed the existing Supabase connection over TLS and Alembic revision
`3a7c1d9e4b52`. Enabled `pg_cron` and `pg_net`, generated a local scheduler token,
and saved the backend origin and scheduler token in Supabase Vault. Schedule the
worker once the hosted backend passes readiness and accepts an authenticated tick.
The public frontend rendered, but its proxied readiness returned 404. The backend
returned `FUNCTION_INVOCATION_FAILED`. Vercel CLI sign-in is required to inspect
function logs, configure production variables, and redeploy both projects.

After Vercel sign-in, saved `API_ORIGIN` and redeployed the frontend. The public
homepage returned 200, and frontend readiness now returns the backend's 500
instead of a local 404. Saved the public frontend origin and non-secret pilot
settings on the backend. Automatic approval review requires explicit approval
before transferring the six backend secrets to Vercel. Backend redeploy and
worker activation remain pending.

After the user authorized the destination, uploaded the six credentials as
sensitive Vercel Production variables. The runtime logs showed that the original
backend function had no FastAPI package. Declared Python runtime dependencies and
the application entrypoint in `backend/pyproject.toml` and deployed the corrected
backend. Both production aliases returned ready. Public preview and evaluator
validation passed. Authenticated metrics, shipments and Demo Lab inventory
returned HTTP 200 through the frontend. No schema or evaluator payload changes.

The first hosted worker tick timed out while processing the sandbox backlog.
Changed scheduled sync to fetch the first page and one rotating backlog page,
with 25 records per page and a saved cursor. Manual sync still scans the full
feed. The targeted backend checks passed with 15 tests and one PostgreSQL-only
skip. Supabase's signed worker probe returned HTTP 200, reported 50 NDR records,
and allowed the five-minute Cron job to be enabled. Both hosted evaluator routes
completed a confirmed reattempt for a new authenticated demo shipment. A separate
TMS shipment lookup matched the confirmed date and slot. No shipment delivery
outcome was inferred from that reattempt.

## Public entry and database recovery

Both deployed health routes reported HTTP 503 after Supabase's session pool
reached its client connection limit. Codex verified the transaction pooler and
switched the hosted backend to it. The hosted SQLAlchemy client now returns
connections directly to Supavisor and disables prepared statements on that port.
No schema change. Keep local Alembic on the session pooler. To roll back, revert
the backend deployment and update the connection URL together.

The landing page now opens with the public simulated timeout replay and a
collapsed operator sign-in. A transient API failure no longer discards a saved
operator session. Only a 401 or 403 clears it. Verified the guest entry in a fresh
Chrome profile, readiness and the guest replay, protected operator routes, queue,
metrics, conversations, ledger, analytics, Demo Lab and a healthy TMS sync.
Frontend lint and type checks and the two backend database tests passed.

## Guest console

The homepage's public demo link now opens `/demo`. It provides a queue,
conversation, action ledger and event timeline for one synthetic timeout case.
The browser reads a whitelisted case from the existing isolated preview endpoint.
Real operator endpoints still require authentication under MASTER_SPEC.md §11.2.
The public case used no hosted model, TMS credentials, live shipment or shared
database. No database migration or evaluator contract changes. The isolated
preview regression, frontend lint, TypeScript and API reference verification passed.
Deployed both projects and verified the homepage-to-console click and all four
guest views in a fresh Chrome profile. The public readiness route returned 200
and the live conversation list returned 401 without operator credentials.

## Guest preview routing

The local frontend called port 8000 directly, and the stale local backend still
returned the old preview response without `case`. Changed the browser client to
use the frontend origin and configured Next.js to proxy local development to
the loopback backend. The managed stack sets server-side `API_ORIGIN`. Restarted
both local processes and redeployed the frontend on Vercel. Frontend lint, type
checking and the Vercel build passed. No evaluator or database changes.
Allowed the numeric loopback hostname for local Next.js development assets.
Verified in Chrome that the demo and conversation render through same-origin
preview requests at `localhost:3000`, `127.0.0.1:3000`, and the public Vercel URL.

## Release review and G2 · 27 December 2026

Moved the supplied challenge pack to ignored `data/raw/challenge-pack/`, retained
aggregate evaluation evidence and changed public CI to run its own synthetic
matrix. Local owners with the private corpus still run the 300-case regression.
The cleanup does not remove data from older Git commits.

Added the protected Settings editor and persisted exact-brand overrides in
`integration_states`. A saved policy takes precedence over deployment settings.
Checks apply at openings, automated turns, reminders and action execution. STOP
remains unconditional. No schema change. To roll back a policy, reset its override;
to roll back the release, restore both Vercel revisions together and keep prior
credentials and database schema. See TEST_REPORT.md for local and hosted results.

## Queue aging and reminders

Added age thresholds and oldest-first sorting before queue pagination. Age is
measured from the failed attempt, with record creation as the fallback. Operators
can record a due reminder from the ticket using the scheduler's existing slot.
The path requires a protected operator session, shares the database lock and
persistent count with Cron, and checks that the shipment is open, unanswered,
unsuppressed and outside human takeover. The reminder remains simulator-only.
Release to automation no longer re-arms no-reply reminders after a customer turn.
Successful PIN checks now add an audit event without recording the PIN in it.
The sandbox returned serviceable for 411021 and out-of-area for 411001. A
transient failure on 999999 initially returned 503, then returned unserviceable
on a subsequent lookup. No schema or evaluator contract change.
Backend suite passed 109 tests with one PostgreSQL-only skip, and the public
dialogue matrix passed 260 cases with zero early writes. Frontend lint, type
checks, six tests and production build passed after moving the UI clock into
state. Deployed both projects. Verified age filtering and sorting in hosted
Chrome, the protected reminder endpoint, and queue readiness. The reminder
send and repeat refusal were exercised in the isolated API regression.

## Automatic reminder status

The queue shows the scheduled, due or recorded reminder state. It no longer
prompts an operator to trigger the worker's reminder. When the latest conversation
status changes in the refreshed queue, the selected ticket reloads its detail.
The hosted five-minute job was active and returned HTTP 200 on four consecutive
runs. The audit contained five scheduler-sourced reminders in the preceding day.
