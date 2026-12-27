# Local MVP checks · 26 December 2026

- The maintainer gate passed with 92 backend tests, one PostgreSQL-only skip,
  a Starlette deprecation warning, six frontend tests, Ruff, mypy, TypeScript,
  ESLint, API drift check, offline gold replay and Next.js production build.
- The deterministic gold test checks all 300 supplied cases. A separate
  dialogue-v3 Gemini-enabled replay matched 300/300 final action categories
  (94 English, 88 Hinglish, 69 Hindi and 49 Tamil). There were 93 accepted
  model calls. The rest of the workflow ran locally. The test used a simulated
  courier, in-memory database and fixed Monday. This was before the final v3.1
  changes. It does not establish free-form accuracy or production rescue rates.
- The v3.1 offline matrix passed 260 cases without early writes. The matrix
  combines 200 revisions with 60 interruptions and checks structured outcomes.
- The separate generated-customer test initially hit HTTP 429. Subsequent runs
  exposed a timing question clearing the proposal and an approval that needed
  another prompt. After fixes, the four-turn Hinglish run used Gemini for each
  turn. The model labeled the revision as acceptance, but the server blocked
  the write and updated the slot. The next question retained afternoon. Only
  the final consent generated one simulated write. The scenario is stochastic.
- Headless Chrome at 390 by 844 passed a three-turn isolated mock journey and
  the running local Practice chat with four customer turns. The latter used
  Saturday 26 December, an unavailable Sunday, Monday 28 December, a noon
  correction and a confirmation button. Neither test wrote to a live shipment.
- The installed Ollama qwen3:8b covered 13/13 expected synthetic substrings and
  flagged neither of two clean messages in 59.95 seconds for six turns. This
  smoke check measures substring recall only. It cannot certify privacy.
- GET /v1/ndr returned 200. Two inbox preparations encountered repeated HTTP
  500 responses from POST /v1/sandbox/ndr. Three active cases remained available
  (Hindi address, Hinglish COD and Tamil future delivery). The two missing cases
  are available as practice only until sandbox creation recovers. Public
  deployment and the unattended worker were deferred.

## Previous release evidence · 24 December 2026

| Check | Result |
|---|---|
| Backend pytest | 76 passed, one PostgreSQL-only test skipped locally. Starlette TestClient deprecation warning. |
| Frontend Vitest | Six tests passed. Limited coverage, no hosted browser acceptance. |
| Build | Next.js 16.5.3 production build passed with an example HTTPS rewrite destination. ESLint and TypeScript passed. |
| Python | Ruff and mypy passed. Local tests used isolated SQLite and deterministic mode. |
| Fresh migration | All four Alembic revisions applied on isolated SQLite for live smoke. |
| Offline evaluation | 300/300 outcomes, 183 simulated rescues, 91.04% language detection across 279 applicable examples. |
| Live sandbox | Fresh Demo Lab and evaluator re-attempts verified. Hindi corrected address, Tamil future slot, prepaid, RTO and opt-out verified against the timeline. Reminder count one. Configured-secret response check passed. |
| Skill | quick_validate.py passed. |
| Cloud | Public frontend, API, scheduler and Supabase database pending provider access. |

## Interactive demo and Gemini follow-up

- Backend suite passed with 79 tests and one PostgreSQL-only test skipped.
  Frontend lint, type checking, six tests, and the production build passed.
- Live Gemini returned an evening slot and requested fresh confirmation for a
  synthetic Hinglish correction. The mocked workflow also requires fresh
  confirmation when the model incorrectly marks the correction confirmed.
- Four interactive sandbox cases were saved to Supabase with agent opening
  messages. The separate live smoke suite passed address correction, re-attempt,
  prepaid, return, STOP and one-reminder checks on fresh sandbox shipments.

The live tests used the local FastAPI TestClient and the actual hosted sandbox.
The expanded smoke ran before the final optional brand controls. Rerun on the
deployed revision before submission. The 300 samples are available during
development. They provide no independent measure of hidden-case generalization.
The zero model inference cost applies only to the deterministic run.

## Reproduce

The Supabase database in AWS eu-west-1 now has all four Alembic migrations
applied through revision `3a7c1d9e4b52`. The local client connected through
the session pooler over TLS. The PostgreSQL `anon` role had SELECT privileges
on zero public tables when inspected. Vercel and scheduled jobs still need
hosted verification.

Local HTTP smoke passed for FastAPI readiness against Supabase, operator
authentication, the isolated replay, the Next.js landing page and the browser
origin preflight. The six frontend tests also passed.

Run the commands in README.md with no production credentials. For the explicitly
authorized sandbox suite use a fresh migrated database, set INPROCESS_WORKERS=false
and run `python -m scripts.smoke_live --confirm-live --all-scenarios` from backend.
This creates real sandbox shipments. Do not publish the resulting identifiers.

Record the release SHA, production URL, timestamp, cold and warm latency, scheduler
HTTP status, takeover result and evaluator timeline verification here after deployment.

## 26 December 2026 · Order identification

The local release gate passed with 98 backend tests, one PostgreSQL-only skip, six frontend tests, offline gold evaluation, static checks and production build. New tests cover all four languages, multiple items, event mismatches and separating recognition from payment consent. Read-only sandbox checks confirmed items on the NDR feed and their absence from shipment detail.

## Demo Lab simplification · 26 December 2026

The release gate passed with 98 backend tests, one PostgreSQL-only skip, six
frontend tests, static checks, API reference verification and Next.js build.
The mock refill test excludes resolved, handed-off, takeover and suppressed
cases and verifies the old records survive. A subsequent mobile sidebar CSS fix
was checked in Chrome at 320, 390 and 1280 pixels without page overflow. Three
active cards were present and the default Hinglish practice chat opened. The
fresh Hinglish sandbox attempt failed with 502 after upstream creation HTTP 500.

## Release cleanup · 26 December 2026

The backend suite passed 106 tests with the PostgreSQL integration test skipped
and one existing Starlette TestClient deprecation warning. Ruff, mypy and API
reference checks passed. The full release gate completed, including the offline
evaluation, ESLint, TypeScript, six Vitest tests and the Next.js production build.
The Windows shell sandbox
blocked asyncio loopback, so the backend gate was rerun with loopback available,
using isolated SQLite and mocked TMS. Vercel reported that the CLI is logged out.
Hosted API, new sandbox creation, scheduler and PostgreSQL checks remain open.

## Hosted pilot deployment · 26 December 2026

- Public frontend: https://ndr-redressal-agent.vercel.app/
- Public API: https://backend-jet-three-49.vercel.app/
- Backend deployment: `dpl_5hhmMdSGbZFukRdHnSe4QRH7s9nH`.
- Direct and proxied readiness, protected operator access, public preview and the
  public deployment probe passed. The operator config reported sandbox mode,
  evaluator enabled and Gemini configured. This check did not measure model quality.
- Both evaluator routes and the confirmed TMS reattempt passed for one fresh demo
  shipment. A separate sandbox shipment lookup matched the requested date and slot.
- A signed request from Supabase pg_net completed with HTTP 200 and fetched 50
  NDRs. The recurring worker was then enabled at five-minute intervals. Its first
  two automatic runs, at 16:25 and 16:30 UTC, returned HTTP 200 with worker status `ok`.
- The local release gate passed after the changes, including 107 backend tests,
  one PostgreSQL-only skip, six frontend tests, static checks, offline evaluation,
  API reference verification and the production frontend build.

## Release and G2 verification · 27 December 2026

- Local gate passed: 108 backend tests, one PostgreSQL-only skip, six frontend
  tests, static checks, API reference, and production build. The private
  300-case outcome regression passed. The independent public dialogue matrix
  passed 260 cases with zero early writes.
- Hosted backend `dpl_yCyADiNXGw7FLebaGda4LtX89vcg` and frontend
  `dpl_BTDy8LaxtbEoRoBzTxKJLu6uxXPr` were deployed directly from the working tree.
- Authenticated Chrome saved and read back a warm, English-only, no-action policy
  for a unique fictional brand, then reset it. The unauthenticated policy route
  returned 401. Readiness and the public simulated case passed. No live TMS write
  was made for the policy check.
- Hosted TMS reported healthy. The latest two inspected five-minute Cron runs at
  09:25 and 09:30 UTC returned HTTP 200 and worker status `ok`.
