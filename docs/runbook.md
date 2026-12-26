# Runbook

Operational procedures for the Dellivery NDR Recovery pilot. For architecture and
data details see `docs/architecture.md`, `docs/data_model.md`,
`docs/api_contract.md` and `docs/threat_model.md`.

## 1. Environment variables

Use one `NAME=value` per line in `.env.local` (gitignored) or deployment secrets.
Never paste real secrets into chat, tickets or commits.

| Variable | Required | Purpose |
|---|---|---|
| `TMS_API_KEY` | Live sync/demo | Configured sandbox TMS key used for polling, webhooks, chat actions and live Demo Lab scenarios. |
| `APP_ENCRYPTION_KEY` | Yes (except read-only health) | Fernet key for encrypting TMS keys, messages/actions, and deriving suppression/idempotency hashes. Must remain stable across restarts and deployments. |
| `OPS_API_TOKEN` | Yes for console | Shared secret for `X-Ops-Token` on ops endpoints. Console stores it in browser `sessionStorage`. |
| `DATABASE_URL` | Deployment | SQLite default locally; use PostgreSQL URL for deployment. |
| `TMS_BASE_URL` | Default provided | TMS sandbox base URL (`https://d2fx6o52qv8n2b.cloudfront.net`). |
| `TMS_TIMEOUT_SECONDS`, `TMS_MAX_RETRIES`, `TMS_MAX_REQUESTS_PER_MINUTE` | Defaults | TMS client resilience settings (15 s, 3, 24 rpm defaults). |
| `EVALUATOR_ENABLED` | Eval only | Enables exact `/api/eval/*` evaluator routes. Default `false`. Legacy `EVAL_API_ENABLED` is also honored. Never enable in public production. |
| `WEBHOOK_SECRET` (or `TMS_WEBHOOK_SECRET`) | Recommended | When set, webhooks require matching `X-Webhook-Secret` or `X-TMS-Signature` header. |
| `WEBHOOK_ENABLED` | Default `true` | Set `false` to return 404 for webhook routes. |
| `FRONTEND_ORIGIN` | Deployment | CORS allowlist for the console. |
| `REMINDER_DELAY_SECONDS`, `POLL_INTERVAL_SECONDS` | Defaults | Background loop cadence (1800 s reminder delay, 300 s poll). |
| `INPROCESS_WORKERS` | Default `true` | When `true` the API lifespan runs polling/reminder/reconciliation loops (convenient for local dev). When `false`, run `python -m app.worker` as a separate process sharing the database/config. |
| `APP_ENV`, `LOG_LEVEL`, `DEFAULT_TIMEZONE` | Deployment | App metadata/logging. Workflow date rules use `Asia/Kolkata` explicitly. |
| `LLM_PROVIDER` | Optional | `deterministic` (default, zero model calls), `ollama`, `gemini`, or `hybrid` (local first, hosted fallback for non-address-like redacted text). |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_TIMEOUT_SECONDS` | Optional | Local Ollama endpoint/model/timeout. Model must be set to enable the local adapter. |
| `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_BASE_URL`, `GEMINI_TIMEOUT_SECONDS` | Optional | Hosted Gemini endpoint/key/model/timeout. Address-like text is never sent. Keep deterministic unless provider privacy terms are approved. |
| `LLM_MIN_CONFIDENCE`, `LLM_MAX_OUTPUT_TOKENS`, `LLM_MAX_CLARIFICATION_ATTEMPTS` | Optional | Advisory confidence floor, output token cap and repeated-unresolved handoff threshold (defaults 0.75, 512, 2). |
| `AI_COST_PER_CONVERSATION_INR`, `MESSAGING_COST_PER_MESSAGE_INR`, `HOSTING_COST_PER_MONTH_INR`, `TMS_COST_PER_REQUEST_INR`, `HUMAN_REVIEW_COST_PER_CONVERSATION_INR`, `RETRY_COST_PER_ACTION_INR`, `COST_REVIEW_BENCHMARK_INR` | Optional | Configured rates for estimated cost reporting. Missing rates show as unavailable/not configured. |
| `NEXT_PUBLIC_API_BASE_URL` | Frontend | Backend base URL used by the browser (`http://localhost:8000` locally). |

Generate a Fernet key once and store it safely:

```powershell
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

## 2. First-time setup (Windows PowerShell)

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
Set-Location backend
python -m scripts.migrate_db
Set-Location ..
```

Start the backend (local development keeps `INPROCESS_WORKERS=true`, so polling,
reminders and reconciliation run inside the API process):

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --port 8000
```

To run the API and worker as separate local processes, set `INPROCESS_WORKERS=false`
on the API and start the worker in another terminal:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m app.worker
```

Start the frontend in a second terminal:

```powershell
Set-Location frontend
npm install
npm run dev
```

Open `http://localhost:3000`, enter `OPS_API_TOKEN`, and use **Settings & Integrations →
Sync NDRs from TMS** after configuring `TMS_API_KEY`. Customer chat is available at
`/chat/{conversation_id}` (the UI labels it as a web chat simulator, not WhatsApp).

PowerShell equivalents for the Makefile targets:

```powershell
# make install
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
Set-Location frontend; npm ci; Set-Location ..

# make test
Set-Location backend; ..\.venv\Scripts\python.exe -m pytest -q; Set-Location ..
Set-Location frontend; npm run test; Set-Location ..

# make eval
Set-Location backend; ..\.venv\Scripts\python.exe -m scripts.evaluate_samples --output ..\data\eval_report.json --manifest-output ..\data\split_manifest.json; Set-Location ..

# make migrate
Set-Location backend; ..\.venv\Scripts\python.exe -m scripts.migrate_db; Set-Location ..

# make lint (backend lint/format/type check + frontend ESLint/typecheck)
Set-Location backend
..\.venv\Scripts\python.exe -m ruff check .
..\.venv\Scripts\python.exe -m ruff format --check .
..\.venv\Scripts\python.exe -m mypy app scripts
Set-Location ..
Set-Location frontend
npm run lint
npm run typecheck
Set-Location ..

# make build
Set-Location frontend; npm run build; Set-Location ..

```

## 3. Database migrations and backups

- Run `python -m scripts.migrate_db` from `backend/` before starting the API and
  before every deployment. It creates a fresh schema or validates/adopts the
  supported legacy schema, then upgrades to Alembic head.
- **SQLite local backup:** stop writers or use the SQLite backup API; copy
  `dellivery.db` to a safe location. Restore by stopping the API and replacing the
  file. Never commit the database file.
- **PostgreSQL deployment:** use managed automated backups and enable
  point-in-time recovery where available. Before a migration, take a snapshot.
- **Encryption key backup:** back up `APP_ENCRYPTION_KEY` separately from database
  backups (secret manager). Without it, encrypted TMS keys, messages/actions and
  suppression hashes cannot be read and migration 3 fails. Rotating the key currently
  requires a planned re-encryption migration; do not simply swap it.
- Migration failure: the script raises and stops; do not stamp or skip migrations
  manually. Inspect the error, restore backup if needed, and verify schema with the
  tests in `backend/tests/test_migrations.py`.

## 4. Health checks

| Endpoint | Use |
|---|---|
| `GET /health` | Simple liveness (`{"status":"ok"}`). |
| `GET /health/live` | Process liveness with service/version. |
| `GET /health/ready` | Database connectivity + migrated ops schema (`integration_states`), encryption configured, TMS config/state. Returns 503 if DB/schema fails; 200 with `degraded` if encryption is missing. |
| `GET /api/v1/integrations/tms/health` (ops token) | Detailed sync health, last error, configuration presence, rate/retry settings and in-process metrics. |

Do not rely on a serverless platform that sleeps for evaluator requests; they must
return synchronously. Polling/reminders/reconciliation require a persistent API host
(in-process loops) or the dedicated `python -m app.worker` process sharing the same
database/config.

## 5. TMS sync health and failures

- **TMS 429:** client honors `Retry-After`, backs off, and increments rate-limit
  metrics. Health state may show `degraded` with last error; wait and retry sync.
- **TMS 401/403:** sync fails with 502 to caller and records `authentication_failed`.
  Verify `TMS_API_KEY` in the environment; do not paste it into logs/tickets.
- **TMS 5xx/timeout:** sync fails after bounded retries; health records last error.
  The circuit breaker prevents request storms. Retry once TMS recovers.
- **Lost write response / `unknown` action:** do not claim success. The action ledger
  shows `unknown`/`needs_human`. Run the reconciliation loop or use
  `POST /api/v1/actions/{id}/reconcile` (ops token). Only a confirmed shipment
  timeline/projection marks it `completed`; otherwise leave for human review.
- **Opt-out TMS failure:** local suppression is already committed and the customer
  conversation is `opted_out`. Timeline records `opt_out.write_failed`/`unknown` with
  `alert: reconcile_opt_out`. Reconcile or manually complete the TMS opt-out for the
  AWB; do not re-contact the customer.
- **Reminder worker restart:** reminders are due from `conversations.next_reminder_at`
  where `reminder_count == 0`, `status == active`, not opted out and not human
  takeover. Restarting resumes due reminders without exceeding one reminder per
  conversation.

## 6. Operator troubleshooting

- **Console token rejected:** confirm `OPS_API_TOKEN` is set and matches; token is
  per browser session and stored in `sessionStorage`. Sign out clears it.
- **Conversation stuck / needs human:** open Conversations or NDR Queue, take over
  (records operator and reason), reply, then release if returning to automation.
  Takeover clears the reminder timer; release re-schedules only if no reminder was
  already sent. Opted-out/resolved conversations cannot be taken over.
- **Wrong address/reattempt details:** inspect Action Ledger payload/response and
  status. If status is `rejected` the conversation stays in data collection; if
  `failed`/`unknown` the case goes to human review. Never edit the database directly
  to fake completion.
- **Demo Lab:** live scenarios create real sandbox NDRs via `POST /v1/sandbox/ndr`
  and perform real sandbox write-backs; use sparingly. The timeout scenario is a
  local fixture simulation and writes nothing to TMS. Both modes are labelled in API
  and UI.
- **Evaluator disabled:** `/api/eval/*` returns 404 by default. Enable
  `EVALUATOR_ENABLED=true` only in the controlled evaluation environment, then
  restart the API. Test with `curl` and placeholder values, never real keys in shell
  history if avoidable.
- **Optional model layer:** default `LLM_PROVIDER=deterministic` makes no model
  calls. Check non-secret status in the console Settings view or `GET /api/ops/config`
  (`llm.mode`, configured flags, prompt version). If enabling Ollama, confirm the
  daemon is reachable and `OLLAMA_MODEL` is set; if enabling Gemini, confirm the key
  via secret manager and that address-like messages are skipped for hosted calls.
  Invalid JSON gets one repair retry then deterministic fallback; repeated unresolved
  turns increment `clarification_attempts` and hand off to a human. Provider errors
  or timeouts fall back safely; check `agent.decision` timeline `llm` metadata for
  safe outcome codes (never raw prompts or model output). Offline evaluation always
  forces deterministic mode regardless of `.env.local`.

## 7. Evaluation rerun

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m scripts.evaluate_samples --output ..\data\eval_report.json --manifest-output ..\data\split_manifest.json
..\.venv\Scripts\python.exe -m pytest -q
```

The offline evaluator uses a simulated TMS double and an in-memory database; it does
not touch TMS. It reports dev/validation/holdout metrics separately. Results are
synthetic-benchmark evidence, not live pilot outcomes. `data/eval_report.json`
contains latency (machine-dependent) and code metadata.

## 8. Live sandbox smoke test procedure

Run only with explicit approval and a fresh sandbox AWB:

1. Confirm `.env.local` has valid `TMS_API_KEY`, `APP_ENCRYPTION_KEY`, `OPS_API_TOKEN`
   (one assignment per line), backend tests pass, the database is migrated, and
   `/health/ready` is ready.
2. Automated smoke (real sandbox writes, never run in CI):
   ```powershell
   Set-Location backend
   ..\.venv\Scripts\python.exe -m scripts.smoke_live --confirm-live
   ```
   It verifies `/health/ready`, runs the live Demo Lab `hinglish_reattempt`
   scenario on a fresh sandbox NDR, then exercises the exact evaluator contract
   on a second fresh sandbox AWB (schedule reattempt, confirm, synchronous write,
   timeline verification) and asserts no configured secret appears in any
   response. It prints only AWB/conversation/action IDs and check results.
3. Manual follow-up on fresh/controlled AWBs:
   - Create a fresh sandbox NDR from Demo Lab (via `POST /v1/sandbox/ndr`) or call
     the protected `POST /api/ops/demo/ndr`. Record only the new AWB/NDR id.
   - Confirm Action Ledger shows `completed` only after `timeline_verified: true`;
     TMS shipment timeline shows the corresponding event.
   - Run one STOP/opt-out probe and confirm local suppression + TMS opt-out state or
     recorded alert (`opt_out.write_failed`/`reconcile_opt_out`).
   - Verify `/api/v1/analytics/overview` and `/api/v1/actions` reflect the new records.
4. Do not repeatedly pollute the sandbox; use local mocked tests for iteration.

## 9. Deployment notes and rollback

- Recommended pilot topology: frontend web app + persistent FastAPI backend (or API
  plus worker process sharing DB/config) + managed PostgreSQL. Do not run polling,
  reminder and reconciliation loops as ordinary Vercel serverless functions.
- Build frontend with `npm run build`; serve with `npm start` or platform integration.
  Set `NEXT_PUBLIC_API_BASE_URL` to the deployed API URL and `FRONTEND_ORIGIN` on the
  backend to the deployed frontend origin.
- If the hosting platform sleeps or has cold starts, document latency and consider a
  platform with always-on worker support; avoid sleep for evaluator responsiveness.
- **Rollback:** deploy previous application image/build, restore the pre-migration DB
  backup if a migration is incompatible (forward-only Alembic migrations), and keep
  the same `APP_ENCRYPTION_KEY`. Verify `/health/ready`, login, queue and one read-only
  analytics call. Never roll back the encryption key independently of the database.
- **Incident logging:** capture request ID, timestamp and route; avoid copying
  customer messages, addresses or keys into incident notes.

## 10. Routine maintenance

- Rotate `OPS_API_TOKEN` periodically and after any suspected exposure; update the
  console session.
- Review TMS sync health and `unknown`/`failed` action ledger entries daily.
- Check database size/backups, expired/overdue human handoffs, and any timeline
  events with `alert` details (`reconcile_opt_out`, `human_review`,
  `pincode_serviceability_unavailable`).
- Keep dependencies updated and run backend Ruff/mypy/pytest, frontend ESLint/typecheck/
  tests/build in CI; never run live TMS tests in CI.
