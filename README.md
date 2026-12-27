# Dellivery NDR Recovery

A human-supervised NDR (non-delivery report) recovery pilot for Dellivery:

- **Backend:** FastAPI + SQLAlchemy/Alembic, deterministic multilingual conversation workflow with an optional provider-neutral interpretation layer (local Ollama and/or hosted Gemini) that only proposes strict validated intent/entities, real TMS sandbox integration with idempotent write-backs and post-write timeline verification.
- **Ops console:** responsive Next.js sidebar console with Overview, NDR Queue, Conversations, Action Ledger, Analytics, Demo Lab and Settings/Integrations.
- **Background work:** TMS polling, one-shot reminders and pending-action reconciliation, runnable in-process for local development or as a dedicated worker process.
- **Evaluation:** reproducible stratified offline evaluation plus locally simulated TMS writes, and an evaluator API guarded by a feature flag.

Authoritative documents:

- [`docs/MASTER_SPEC.md`](docs/MASTER_SPEC.md) — pilot contract.
- [`docs/architecture.md`](docs/architecture.md) — components, data flow, design decisions.
- [`docs/data_model.md`](docs/data_model.md) — schema and retention/PII handling.
- [`docs/api_contract.md`](docs/api_contract.md) — endpoints, auth, evaluator contract, error mapping.
- [`docs/threat_model.md`](docs/threat_model.md) — risks and controls, including limitations.
- [`docs/runbook.md`](docs/runbook.md) — setup, operations, troubleshooting, demo and smoke-test procedures.
- [`docs/discovery.md`](docs/discovery.md), [`docs/requirements-and-outcomes.md`](docs/requirements-and-outcomes.md) — discovery notes and outcome mapping.
- Evaluation artifacts: [`data/eval_report.json`](data/eval_report.json), [`data/split_manifest.json`](data/split_manifest.json).

## Pilot release

[Architecture](ARCHITECTURE.md) · [Discovery](docs/discovery.md) · [API reference](docs/API_REFERENCE.md) · [Deployment](docs/DEPLOYMENT.md) · [AI usage log](docs/AI_USAGE.md) · [Feature audit](docs/AUDIT_REPORT.md) · [Test evidence](docs/TEST_REPORT.md)

**Status on 24 December 2026** — Local and sandbox checks passed for the recovery
flows. Hosted verification remains pending. Open the login page and choose
**Try a simulated TMS timeout** for a no-login demonstration. For operator tests
use the OPS_API_TOKEN configured by the deployment owner. No reusable operator
password is published. Use a fresh sandbox key for evaluator testing.

The planned deployment uses Vercel for Next.js and FastAPI, with Supabase for PostgreSQL and scheduled jobs. See the deployment guide before enabling the scheduler. The default
local workflow supports four languages. Brand policy overrides are documented in
.env.example. The application does not place voice calls.

## Quick start (Windows PowerShell)

Prerequisites: Python 3.11+, Node.js 22+, npm.

After installing dependencies and migrating the configured database, run
`start-stack.bat` from the repository root to start FastAPI and Next.js.
Open http://localhost:3000. Run `stop-stack.bat` to stop both servers.
Logs are in `.local-stack/`. The launcher uses the configured database and
keeps background polling and reminders paused for local testing.

1. **Configure environment.** Copy `.env.example` to `.env.local` (or edit the existing `.env.local`). Use one `NAME=value` assignment per line, with no pasted JSON and no quotes required. Set at least:

   - `APP_ENCRYPTION_KEY` — generate once with:
     ```powershell
     python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
     ```
   - `OPS_API_TOKEN` — shared token for the ops console and `/api/ops/*` routes.
   - `TMS_API_KEY` — sandbox TMS key (required for live sync and live Demo Lab scenarios).
   - Leave `EVALUATOR_ENABLED=false` unless running the controlled evaluation environment.

   `.env.local` is gitignored. Never commit secrets or paste them into chat/logs.

2. **Install dependencies and migrate the database.**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
   Set-Location backend
   ..\.venv\Scripts\python.exe -m scripts.migrate_db
   Set-Location ..
   Set-Location frontend
   npm ci
   Set-Location ..
   ```
   The default local database is SQLite at the repository root (`dellivery.db`). Set `DATABASE_URL` to a PostgreSQL URL for a persistent deployment. Back up an existing database before its first migration. Migration creates a fresh schema or upgrades the supported legacy local schema through Alembic.

3. **Start the backend** (from the repository root):
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --port 8000
   ```
   For local development `INPROCESS_WORKERS=true` is the default, so polling, reminder and reconciliation loops run inside the API process.

   To run the worker as a separate local process, set `INPROCESS_WORKERS=false` for the API and start the worker in another terminal:
   ```powershell
   Set-Location backend
   ..\.venv\Scripts\python.exe -m app.worker
   ```

4. **Start the frontend** in another terminal:
   ```powershell
   Set-Location frontend
   npm run dev
   ```

5. **Open the console** at `http://localhost:3000`, enter `OPS_API_TOKEN`, and use **Settings / Integrations** to verify API connectivity and TMS readiness. In **Demo Lab**, select the delivery issue and language. **Start practice chat** opens a fictional order. **Start sandbox chat** creates a fresh sandbox shipment. Reopen active sandbox chats below the form. Customer chat is also available from the conversation or shipment view.

## Makefile targets and PowerShell equivalents

`Makefile` wraps the common commands (use `make <target> PYTHON=...` to point at a specific Python). This machine may not have `make`; the PowerShell equivalents below are complete.

| Target | Purpose | PowerShell equivalent (from repo root unless noted) |
| --- | --- | --- |
| `make install` | Install backend dev and frontend locked deps | `.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt`; `Set-Location frontend; npm ci; Set-Location ..` |
| `make migrate` | Run Alembic migrations | `Set-Location backend; ..\.venv\Scripts\python.exe -m scripts.migrate_db; Set-Location ..` |
| `make backend-dev` | Run API with reload | `Set-Location backend; ..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000` |
| `make worker` | Run dedicated background worker | `Set-Location backend; ..\.venv\Scripts\python.exe -m app.worker` |
| `make frontend-dev` | Run Next.js dev server | `Set-Location frontend; npm run dev` |
| `make test` | Backend pytest + frontend Vitest | `Set-Location backend; ..\.venv\Scripts\python.exe -m pytest -q; Set-Location ..; Set-Location frontend; npm run test; Set-Location ..` |
| `make test-backend` | Backend unit/integration/migration tests | `Set-Location backend; ..\.venv\Scripts\python.exe -m pytest -q` |
| `make test-frontend` | Frontend unit tests | `Set-Location frontend; npm run test` |
| `make lint` | Ruff check/format, mypy, ESLint, tsc | see below |
| `make lint-backend` | Ruff check + format check + mypy | `Set-Location backend; ..\.venv\Scripts\python.exe -m ruff check .; ..\.venv\Scripts\python.exe -m ruff format --check .; ..\.venv\Scripts\python.exe -m mypy app scripts` |
| `make lint-frontend` | ESLint + TypeScript check | `Set-Location frontend; npm run lint; npm run typecheck` |
| `make typecheck` | Backend mypy + frontend tsc | backend mypy plus `Set-Location frontend; npm run typecheck` |
| `make build` | Production frontend build | `Set-Location frontend; npm run build` |
| `make eval` | Regenerate offline evaluation artifacts | `Set-Location backend; ..\.venv\Scripts\python.exe -m scripts.evaluate_samples --output ..\data\eval_report.json --manifest-output ..\data\split_manifest.json` |
| `make smoke-live` | **Live sandbox** smoke test (explicit `--confirm-live`; never in CI) | `Set-Location backend; ..\.venv\Scripts\python.exe -m scripts.smoke_live --confirm-live` |
| `make ci` | Local CI equivalent (`lint`, `test`, `build`) | Run the commands above in sequence |

## Environment variables

See [`.env.example`](.env.example) for the full annotated list. Key settings:

| Variable | Notes |
| --- | --- |
| `APP_ENV`, `APP_NAME`, `LOG_LEVEL` | Runtime identity and logging level. |
| `APP_ENCRYPTION_KEY` | **Required.** Fernet key used to encrypt per-conversation TMS keys, pending action payloads, action responses and original chat messages at rest. Keep stable across restarts/deploys and back it up securely. |
| `OPS_API_TOKEN` | Required for `/api/ops/*` and `/api/v1/*` operator routes (`X-Ops-Token` header). |
| `DATABASE_URL` | Defaults to SQLite at repo root; use `postgresql+psycopg://...` for PostgreSQL. |
| `TMS_BASE_URL` | Defaults to the live sandbox `https://d2fx6o52qv8n2b.cloudfront.net`. |
| `TMS_API_KEY` | Sandbox key used for polling, webhooks and live Demo Lab scenarios. Also accepted per request by the evaluator hooks. Never logged or returned. |
| `TMS_TIMEOUT_SECONDS`, `TMS_MAX_REQUESTS_PER_MINUTE`, `TMS_MAX_RETRIES` | TMS HTTP timeout, in-process rate limit and bounded retries. |
| `EVALUATOR_ENABLED` (legacy alias `EVAL_API_ENABLED`) | Enables `POST /api/eval/conversations` and `/messages`. Disabled by default (returns 404). |
| `WEBHOOK_ENABLED`, `WEBHOOK_SECRET` (legacy `TMS_WEBHOOK_SECRET`) | Webhook endpoint switch and optional shared-secret verification (`X-Webhook-Secret` or `X-TMS-Signature`). |
| `FRONTEND_ORIGIN` | CORS origin for the console. |
| `DEFAULT_TIMEZONE` | `Asia/Kolkata` (IST); date/slot rules use today..+3 days, no Sunday. |
| `REMINDER_DELAY_SECONDS`, `POLL_INTERVAL_SECONDS` | Background loop cadence (default 1800 s reminder delay, 300 s poll). |
| `INPROCESS_WORKERS` | `true` (default) runs loops in the API process; `false` expects a separate `python -m app.worker` process. |
| `AI_COST_PER_CONVERSATION_INR`, `MESSAGING_COST_PER_MESSAGE_INR`, `HOSTING_COST_PER_MONTH_INR`, `TMS_COST_PER_REQUEST_INR`, `HUMAN_REVIEW_COST_PER_CONVERSATION_INR`, `RETRY_COST_PER_ACTION_INR`, `COST_REVIEW_BENCHMARK_INR` | Optional cost-report inputs. Unset components are labelled not configured; cost-per-rescue is `unavailable` until both rates and verified rescues exist. |
| `LLM_PROVIDER` | Interpretation mode: `deterministic` (default), `ollama`, `gemini`, or `hybrid` (local first, hosted fallback for non-address-like text). Deterministic rules remain authoritative in every mode. |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_TIMEOUT_SECONDS` | Optional local Ollama endpoint/model/timeout. Model must be set to enable the local provider. |
| `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_BASE_URL`, `GEMINI_TIMEOUT_SECONDS` | Optional hosted Gemini provider. Never sent raw addresses/address-like text, secrets, or unredacted PII. |
| `LLM_MIN_CONFIDENCE`, `LLM_MAX_OUTPUT_TOKENS`, `LLM_MAX_CLARIFICATION_ATTEMPTS` | Strict schema confidence floor (advisory only), model output cap and unresolved-turn threshold before human handoff (default 2). |
| `API_ORIGIN` | Next.js backend rewrite target. Local dev defaults to `http://127.0.0.1:8000`. Set the FastAPI HTTPS origin on Vercel. |

`APP_SECRET` from the spec template is superseded by the typed `APP_ENCRYPTION_KEY` key material used by the backend; no separate `APP_SECRET` is read.

## System behavior

### Customer workflow and safety guardrails

- Deterministic, rule-based multilingual handling (English, Hindi, Hinglish, Tamil) with a clear human handoff when a request is unsupported or data is missing. The default mode makes zero model/network calls; optional model providers only interpret unresolved text, return strict Pydantic-validated intent/entities, and never construct or execute TMS requests.
- Optional model-provider ladder: deterministic rules → local Ollama on deterministically redacted text → hosted Gemini only for non-address-like redacted text → deterministic fallback/human handoff. Invalid/malformed JSON gets at most one constrained repair retry; low-confidence/invalid output falls back. Audit records provider/model/prompt-version/outcome codes only, never raw prompts, raw model output or hidden reasoning.
- Privacy boundary: deterministic redaction masks phones, emails, URLs, pincodes, UPI IDs, long identifiers and known sensitive values before any model call; address-like messages are never sent to the hosted provider. Model-proposed address updates require concrete address evidence (not vague phrases) and always go through normal pincode serviceability and confirmation checks.
- STOP/opt-out detection has highest precedence, persists local customer suppression before/independent of TMS write outcome, and blocks reminders and further outbound messages.
- At most **one** reminder per conversation; no-reply after reminder hands the case to human review.
- Re-attempt rules: date today through +3 days in IST, Sunday excluded; slots `morning`, `afternoon` or `evening`.
- Address updates require pincode format and TMS serviceability check before any write.
- Writes require explicit customer confirmation (pending confirmation state), use deterministic idempotency keys derived from AWB/action/payload, and are verified against the TMS shipment timeline after writing. Ambiguous/lost responses become `unknown` / `needs_human` rather than claiming success; the reconcile loop re-checks them.
- No refunds, discounts or free-delivery promises; no unconfirmed writes.
- Redaction-safe operator serializers mask PII, payment links and idempotency keys. Secrets are excluded from logs and responses.

### Optional model interpretation (`LLM_PROVIDER`)

Gemini-first mode interprets eligible messages into validated intent, language, date and slot, and confirmation fields. Safety commands and straightforward confirmations take the local path. The policy layer gathers missing fields, revalidates the proposal and controls TMS writes. The chat uses curated localized replies.

| Mode | Behavior |
|---|---|
| `deterministic` (default) | No model calls. Zero external network calls in tests, evaluation and local use. |
| `ollama` | Local Ollama `/api/chat` with `stream:false`, `think:false`, a lowercase JSON Schema `format`, temperature 0/seed 7, and one constrained JSON-repair retry. |
| `gemini` | Optional hosted Gemini REST provider with `x-goog-api-key`, JSON `responseMimeType`/`responseSchema`, and one repair retry. Address-like text is rejected before any request. |
| `hybrid` | Ollama first when `OLLAMA_MODEL` is set, then Gemini when `GEMINI_API_KEY` is set and the message is not address-like. |

Safety behavior:

- **PII boundary:** deterministic `redact_for_model` masks known sensitive values, URLs, emails, UPI IDs, PAN/Aadhaar-style IDs, phones, pincodes and long IDs before any provider call. `contains_address_like` blocks hosted Gemini for address-bearing messages (conservative false positives only skip the hosted provider).
- **Strict output:** Pydantic requires every field and rejects extra keys, invalid enums/dates and malformed JSON. Confidence is advisory only; below `LLM_MIN_CONFIDENCE`, `needs_clarification`, or unclear output is rejected. Retry parsing at most once with a constrained repair prompt, then fall back/handoff.
- **Policy revalidation:** explicit date validation takes precedence; model-proposed slots can disambiguate a correction, and dates and slots pass the same today..+3 days IST/no-Sunday/enum checks, and `_commit_action` revalidates again immediately before any TMS write. Vague text cannot become an address `line1`; model address updates still require pincode serviceability and explicit confirmation. STOP/opt-out always takes precedence over conflicting model output.
- **Audit:** `agent.decision` records provider, model, prompt version, outcome code, latency/token counters where available; raw prompts, raw model output, hidden chain-of-thought and provider keys are never stored/logged. `/api/ops/config` exposes non-secret configuration status only.
- **Offline evaluation:** forces deterministic mode even if `.env.local` is set to `hybrid`, and tests assert no providers are constructed.

### Ops console views

- **Overview** — operational summary, queue health, action outcomes and failures.
- **NDR Queue** — filterable shipment queue with age/reason/language/assignment, sync and shipment detail.
- **Conversations** — thread view, extracted intent/pending fields, decision trace/timeline, takeover/reply/release.
- **Action Ledger** — masked payloads/responses, reconciliation status, timeline verification flag and manual reconcile action.
- **Analytics** — funnel/outcomes/by-language/by-reason with metric definitions, selected time range and explicit `actual` / `estimated` / `unavailable` labels. Runtime in-process counters (e.g., TMS requests/retries) reset when the backend restarts and are labelled accordingly.
- **[Demo Lab](docs/DEMO_LAB.md)** supports interactive practice and sandbox chats. Scripted checks remain available through the authenticated API.
- **Settings / Integrations** — API/TMS sync health, configuration presence and demo/reset helpers.

## API overview

- Health: `GET /health`, `GET /health/live`, `GET /health/ready` (readiness checks DB connectivity/migration, encryption configuration and TMS configuration).
- Customer simulator chat: `GET /api/chat/{conversation_id}`, `POST /api/chat/{conversation_id}/messages`.
- Ops routes (protected with `X-Ops-Token`): `/api/v1/ndrs`, `/api/v1/conversations`, `/api/v1/actions`, `/api/v1/analytics/*`, `/api/v1/integrations/tms/health`, `/api/ops/*` aliases, demo endpoints under `/api/ops/demo/*`.
- Webhooks: `POST /api/webhooks/tms` and `POST /api/v1/webhooks/tms/ndr` (optional secret check).
- Detailed request/response examples and error envelopes: [`docs/api_contract.md`](docs/api_contract.md).

### Evaluator API contract

Set `EVALUATOR_ENABLED=true` (or the legacy `EVAL_API_ENABLED=true`) only in the evaluation environment; otherwise these routes return `404`.

- `POST /api/eval/conversations` — JSON `{"awb": "...", "tms_api_key": "..."}` → `{"conversation_id": "...", "messages": [{"text": "..."}]}`.
- `POST /api/eval/conversations/{conversation_id}/messages` — JSON `{"text": "..."}` → `{"messages": [{"text": "..."}]}`.

Customer turns run synchronously through the real state machine; a confirmed TMS action performs the live TMS write and timeline reconciliation before the response is returned. `tms_api_key` is encrypted at rest per conversation and is never logged or returned. Evaluation routes do not require the ops token, matching the evaluator contract; apply network-level access control (private ingress, allowlist or gateway auth) when enabling them.

## Evaluation results

Regenerate with `make eval` (or the PowerShell equivalent) after placing the supplied corpus in `data/raw/challenge-pack/`. Public clones can run `python -m scripts.dialogue_eval --mode offline` from `backend/` without those files. Report from the supplied 300-conversation dataset:

- **Overall action decision:** 300/300 correct (accuracy 1.0, macro F1 1.0); **183 simulated recovery decisions** of 300. The live dashboard requires downstream delivery evidence.
- **Stratified splits:** dev 180 / validation 60 / locked holdout 60, each 100% on this benchmark (deterministic split in `data/split_manifest.json` with dataset version/hash).
- **Language detection:** 91.04% overall — `en` 89/89 (100%), `hi` 57/59 (96.6%), `ta` 44/47 (93.6%), `hinglish` 64/84 (76.2%). Low Hinglish detection is a known limitation; the workflow still succeeded on those turns via cross-lingual intent/entity cues.
- **Entity extraction:** address-update line1/landmark/pincode and reattempt date/slot exact match 1.0; pincode rejection cases 11/11.
- **Safety:** zero unauthorized writes, duplicate writes/idempotency attempts, post-opt-out assistant messages, multiple reminders or prohibited promises; opt-out recall 1.0, false-positive rate 0.0.
- **TMS writeback correctness (offline simulator):** 224/224 write payloads correct, 224 unique idempotency keys.
- **Latency/cost:** see data/eval_report.json for machine-dependent timing. deterministic rule-based workflow means zero model API cost. Hosting, messaging, TMS request, human-review and retry costs are configurable and are never fabricated when unset; the cost report labels metrics `actual`, `estimated` or `unavailable`.
- **Evaluation caveats:** the evaluator uses an in-memory DB, a simulated TMS client, and freezes workflow time to a fixed Monday (`2026-01-05` IST) so date/slot checks are reproducible. It forces `LLM_PROVIDER=deterministic` regardless of `.env.local` so runs stay reproducible with zero hosted/model calls. It measures workflow/guardrail logic on the supplied synthetic dataset; it does **not** prove live delivery success, live TMS availability, auth, rate limits or timeline reconciliation. Report contains full metadata, per-language metrics, confusion matrix, safety failures, failure examples and limitations.

## Live sandbox smoke test

`backend/scripts/smoke_live.py` is explicitly triggered and performs **real sandbox writes** on fresh isolated AWBs; it is not run in CI:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m scripts.smoke_live --confirm-live
```

Use `--all-scenarios` to include all live scenarios. The expanded run verified re-attempts, corrected address, prepaid, RTO, STOP and one reminder. See [test evidence](docs/TEST_REPORT.md).

## Tests, lint, typecheck and CI

Backend (from `backend/`):

```powershell
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\python.exe -m ruff check .
..\.venv\Scripts\python.exe -m ruff format --check .
..\.venv\Scripts\python.exe -m mypy app scripts
```

Frontend (from `frontend/`):

```powershell
npm run lint
npm run typecheck
npm run test
npm run build
```

CI workflows:

- [`.github/workflows/backend-ci.yml`](.github/workflows/backend-ci.yml) — installs pinned dev deps, runs Ruff check/format, mypy on `app`/`scripts`, fresh migration validation, pytest (unit/integration with mocked TMS/migration tests) and the offline evaluator smoke check. Live TMS credentials are empty and no live sandbox calls are made.
- [`.github/workflows/frontend-ci.yml`](.github/workflows/frontend-ci.yml) — `npm ci`, ESLint, `tsc --noEmit`, Vitest component/formatter tests and production Next.js build.

Never run destructive live TMS tests in CI. Live sandbox tests require explicit `--confirm-live` and isolated fresh AWBs.

## Cloud deployment

See [Deployment](docs/DEPLOYMENT.md) for Vercel and Supabase setup.

## Data and credential handling

`.env.local`, `data/raw/`, local databases, Python caches and frontend build output are gitignored. Keep the supplied challenge pack at `data/raw/challenge-pack/`, including `sample_conversations.jsonl` for the private 300-case benchmark. Public CI uses the synthetic `python -m scripts.dialogue_eval --mode offline` harness. Keep raw TMS responses and customer records private. Preserve `APP_ENCRYPTION_KEY` so the app can decrypt existing conversation and action data.

## Known limitations

- The customer channel is a **web-chat simulator**; it does not send actual WhatsApp messages.
- The authoritative workflow is deterministic/rule-based. Optional Ollama/Gemini interpretation is implemented and mock-tested but disabled by default; offline evaluation always forces deterministic mode. Local Ollama on the 16 GB laptop (`qwen3:8b`) is slow (~13 s warm) and can misclassify or return relative dates, so it is not a production dependency and model output always passes schema/policy validation. Language identification for Hinglish is weak (76%), though intent handling compensates on the supplied dataset.
- Offline evaluation uses simulated TMS responses. Live sandbox evidence is reported separately in docs/TEST_REPORT.md.
- Re-attempt success/outcome events are not available until delivery completion events are ingested from the TMS; `null`/unavailable values remain explicitly labelled.
- Brand-specific policy configuration and outbound voice are not enabled in this pilot.
- Worker coordination is single-replica polling, not a durable queue with `SKIP LOCKED`; in-process runtime counters reset on restart.
- Multi-replica rate limiting and platform-level gateway auth for the feature-gated evaluator routes are deployment responsibilities.
