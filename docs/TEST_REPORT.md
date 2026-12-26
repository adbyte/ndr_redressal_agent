# Release evidence · 24 December 2026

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
