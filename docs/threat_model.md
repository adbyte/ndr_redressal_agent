<!--  --># Threat model and security checklist

## Scope and assets

Assets to protect:

- TMS API keys (configured `TMS_API_KEY` and evaluator-supplied `tms_api_key`).
- `APP_ENCRYPTION_KEY` (encrypts TMS keys, messages, addresses and action payloads;
  also derives customer suppression hashes and action idempotency keys).
- `OPS_API_TOKEN`, webhook secret (`WEBHOOK_SECRET`/`TMS_WEBHOOK_SECRET`).
- Customer PII: phone numbers, addresses, pincodes, message contents, opt-out state.
- TMS integrity: which shipment actions are written and whether they are authorized,
  confirmed, idempotent and verified.
- Evaluation holdout data and eval report integrity.
- Operational availability of chat, ops console, polling, reminders and reconciliation.
- Customer message data sent to optional model providers (local Ollama and/or hosted Gemini).
- Model provider API key (`GEMINI_API_KEY`), when the hosted provider is enabled.

Trust boundaries:

1. Public internet → customer chat simulator API and TMS webhook.
2. Evaluation harness → feature-gated `/api/eval/*` routes.
3. Operator browser → ops endpoints protected by `X-Ops-Token`.
4. Backend → Dellivery TMS sandbox (outbound HTTPS with API key).
5. Backend → database (SQLite/PostgreSQL; encrypted sensitive columns).
6. Backend → optional model providers: local Ollama boundary and hosted Gemini boundary (only non-address-like, deterministically redacted text; hosted provider disabled by default).
7. Repository / CI → no live secrets or raw customer data.

## Threat table

| # | Threat | Actor / vector | Controls implemented | Residual risk / follow-up |
|---|---|---|---|---|
| 1 | TMS/ops/model secret leakage in repo, frontend bundle or logs | Misconfiguration, commit, log scrape | `.env.local`/`.env.*` gitignored; `.env.example` placeholders only; secrets never returned by ops endpoints; API keys not logged; `/api/ops/config` exposes only non-secret model configuration flags; frontend only stores ops token in `sessionStorage` and has no TMS/model key access; request logging excludes bodies and headers. | Local `.env.local` contains manually pasted malformed lines from setup; review and remove stray lines before sharing. Use secret manager in deployment. |
| 2 | Evaluator key exposure | Eval route error/log, DB dump | Eval routes feature-gated (`EVALUATOR_ENABLED`/legacy `EVAL_API_ENABLED`), return 404 when disabled; per-conversation key Fernet-encrypted at rest; not in response or logs; error handlers map TMS auth failures without echoing keys. | Evaluator endpoints have no separate authentication beyond feature flag; keep disabled outside controlled evaluation/sandbox and restrict network exposure. |
| 3 | PII exposure in operator UI, API, logs or model providers | Oversharing, DB access, log access, prompt leakage | Masked message copies in DB (`messages.text`), encrypted originals (`text_ciphertext`); serializers redact addresses/pincodes/phones/emails and action payload fields; `awb_masked`; request logs have no bodies; customer chat decrypts only own thread; deterministic `redact_for_model` masks phones/emails/UPI/PAN/Aadhaar-style IDs/pincodes/URLs/long IDs/known sensitive values before any model call; `contains_address_like` blocks hosted Gemini for address-bearing messages; raw prompts/model output/chain-of-thought are never stored or logged. | Local Ollama is local-only; hosted Gemini must stay disabled unless provider data-processing terms are approved. Deterministic redaction/address heuristics are conservative and may miss novel multilingual PII formats; review hosted enablement and add red-team tests before live external use. Local operator token is shared-secret single-role, not per-user RBAC; add SSO/RBAC for production. |
| 4 | Unauthorized TMS write (wrong action, unconfirmed action, out-of-policy slot/address) | Confused model, prompt injection, malicious user text | Deterministic rules run first and are authoritative; optional model output is strict Pydantic-validated intent/entities only and can never build/execute TMS requests or write directly; pending action requires explicit customer confirmation; model confirmation honored only in `confirming` phase for a ready pending action with compatible intent; `_commit_action` revalidates date today..+3 days IST, Sunday exclusion and slot enum immediately before write; model-proposed address updates reject vague line1 text; 6-digit pincode required and serviceability checked before address write; refusal requires confirmation; STOP/opt-out precedes conflicting model output; no free-text write paths. | Regex/model extraction may misclassify unusual phrasing; conservative templates, invalid-output fallback and repeated-unresolved human handoff exist, but multilingual red-team review with a live hybrid model is recommended. |
| 5 | Duplicate or lost-response write | TMS timeout/5xx, retry, user resends confirmation | HMAC idempotency key over AWB/action/payload reused across retries; DB unique constraint; duplicate pending/completed/unknown action blocked across conversations; unknown results marked `unknown`/`needs_human`; background/manual reconciliation checks shipment timeline; no success claimed without verified timeline/projection. Live smoke verified a real sandbox re-attempt writeback and timeline reconciliation; Demo Lab scenario 8 simulates lost-response timeout locally without touching the shared sandbox. | Injecting an ambiguous lost response into the shared sandbox is not safe; lost-response/reconciliation is covered by mocked tests and the labelled local fixture simulation. In-process duplicate handling relies on DB uniqueness; database transaction rollback/concurrency tests exist but high-concurrency PostgreSQL behavior should be load-tested. |
| 6 | Opt-out not honored (STOP ignored, messages after STOP, TMS opt-out failure) | Mixed-language STOP, TMS outage | STOP checked before all other branches across English/Hindi/Hinglish/Tamil; local suppression (`opted_out`, `customer_suppressions`) committed before TMS call; inbound handler returns no replies once opted out; evaluation probes post-opt-out messages; TMS failures raise timeline alerts while local suppression persists; new NDRs for suppressed customers are not contacted. | Operator cannot message opted-out conversations (409); ensure no future channel worker bypasses workflow. Broad STOP matching must avoid blocking legitimate messages like "stop wasting my time" (tested). |
| 7 | Reminder spam | Loop/restart/concurrency | `reminder_count == 0` filter and persistent counter set to 1; customer reply/takeover/opt-out clears timer; mark_reminders returns only eligible rows; unit tests cover one-reminder persistence. | Multi-replica workers could race unless row locking/queue is added; single worker/in-process loop assumption for pilot. |
| 8 | Unsupported promises (refund, discount, free delivery) | Customer pressure, model hallucination | Deterministic copy explicitly refuses promises in all supported languages; discount/refund requests routed to refusal branch without TMS write; model responses are not free-form customer copy (only strict intent fields, with discount_request mapped to refusal copy); offline evaluator scans messages; unit tests assert no promises. | Regex/model intent detection may miss novel multilingual phrasings; review copy and add red-team cases before production. |
| 9 | Prompt injection / model output schema abuse | Customer text, model output | Deterministic rules run first; customer text is treated as untrusted data; strict Pydantic/schema validation requires all fields, rejects extra keys/invalid enums; malformed output gets at most one constrained repair retry then fallback/handoff; confidence is advisory; model never constructs TMS requests and has no tools/credentials; deterministic redaction and hosted address-like skip; audit stores only concise provider/model/prompt-version/outcome metadata. | Optional model stack is mock-tested; a live hybrid red-team pass with adversarial multilingual prompts is still recommended before enabling hosted models in production. |
| 10 | Ops API unauthorized access / brute force | Internet attacker | `OPS_API_TOKEN` required via `X-Ops-Token`, constant-time comparison; 503 if unconfigured; public chat/webhook traffic rate-limited; ops endpoints CORS allowlisted to `FRONTEND_ORIGIN`; errors use structured envelope without stack traces. | Ops endpoints are not rate-limited per token in-process; add gateway/WAF rate limiting and rotate tokens. Token in `sessionStorage` is accessible to XSS. |
| 11 | Webhook spoofing or replay | Forged NDR webhook, duplicate delivery | Optional shared-secret headers (`X-Webhook-Secret`/`X-TMS-Signature`) compared in constant time when configured; duplicate events acknowledged by source NDR id; no direct conversation start if active/suppressed/opted out. | Webhook secret is optional (disabled if unset); enable in deployment. No HMAC body-signature timestamp/replay window; add per-provider signature verification before relying on webhooks alone. |
| 12 | Cross-site scripting / clickjacking in console or chat | Malicious message content | React escapes rendered message text; no `dangerouslySetInnerHTML`; links only rendered for server-provided TMS payment link starting `http(s)` in copy, Demo links are internal. | Add strict CSP/security headers at hosting layer; review payment links if provider becomes live. |
| 13 | SQL injection | Malicious query strings | SQLAlchemy ORM/parameterized queries; no string SQL with user input; pydantic bounds on inputs. | Keep raw SQL out of future code; run dependency scanning in CI. |
| 14 | Payload/DoS abuse | Large POST, chat flood | Request body size limit (256 KB for POST/PUT/PATCH); public chat/webhook per-IP/path rate limit; TMS client rate limit and circuit breaker; schema max lengths. | Public rate limiter is in-process and best-effort; multi-replica deployments need shared rate limit. Evaluator routes are excluded from public limits by design. |
| 15 | Key loss / rotation outage | Lost `APP_ENCRYPTION_KEY`, rotated key | Key required for encryption/decryption; migrations fail loudly if missing; README/runbook require backup and stable key. | No automated re-encryption/key-rotation tool. Rotating the key currently breaks existing ciphertext and idempotency/suppression hashes; treat as a planned migration with re-encryption. |
| 16 | Error responses exposing internals | Stack traces or secrets | Global handlers for `HTTPException` and validation errors return generic messages with code/request id; TMS errors mapped to 502 generic detail; logs use exception type or safe fields. | Review new endpoints for leaked detail strings; never interpolate API keys or PII into error messages. |
| 17 | Demo Lab causing uncontrolled sandbox pollution | Repeated live scenario clicks | Live scenarios explicitly require confirmation, show live-sandbox badge, create fresh AWBs via `/v1/sandbox/ndr`, and each result repeats mode/label; local fixture scenario is clearly marked and makes no TMS write. | Live buttons consume sandbox records and rate limit; use sparingly and never expose Demo Lab publicly without ops auth (currently ops-protected). |
| 18 | Holdout leakage / misleading evaluation claims | Tuning to test set, overstating offline results | Stratified splits (dev 180, validation 60, holdout 60) with manifest; report holdout separately; report labels offline TMS as simulated and lists limitations; dev/validation/holdout all reported. | Full 300 regression includes holdout; process discipline required to keep holdout locked during tuning. Offline 100% synthetic accuracy is not live pilot evidence. |
| 19 | Database loss/corruption | Disk failure, bad migration, SQLite file loss | Alembic migrations with legacy baseline validation; backup instructions in runbook; SQLite local file gitignored; encrypted sensitive fields. | No automated backup or point-in-time recovery configured in pilot. Configure managed PostgreSQL backups and test restore before live use. |
| 20 | Worker/loop failure or duplication | Crash, restart, multi-replica | Pending reminders and action `unknown` states are persisted in DB; reconciliation loop resumes work after restart; idempotency prevents duplicate writes; repeated unresolved model turns hand off after a bounded attempt count (`clarification_attempts`); model calls have bounded timeout/output/one repair retry. The API can delegate loops to a dedicated `python -m app.worker` process (`INPROCESS_WORKERS=false`). | Use one standalone worker locally. Cloud ticks use a PostgreSQL advisory lock, and reminder claims use row locks. If the API is hosted on a sleeping platform with in-process workers enabled, polling/reminders pause; deploy a persistent API/worker or scheduled job. |

## Security production-readiness checklist

Status against `docs/MASTER_SPEC.md` §16:

- [x] Secrets only in environment/secret manager (local `.env.local` ignored; none in repo).
- [x] `.env`/`.env.local` excluded from Git.
- [x] TMS key absent from frontend and client bundles.
- [x] PII redaction tests pass (`mask_sensitive_text`, serializer tests).
- [x] Authentication enabled for operator endpoints (`X-Ops-Token`); single role only.
- [x] CORS allowlist configured (`FRONTEND_ORIGIN`).
- [x] Request size and public rate limits configured; per-process only.
- [x] SQL injection prevented through ORM/parameterization.
- [~] Webhook authentication validated when secret is configured; optional and header-based.
- [ ] Database backups and recovery plan configured for production (documented in runbook; not yet automated).
- [x] Migrations tested (`test_migrations.py`).
- [x] Health/readiness endpoints implemented (`/health`, `/health/live`, `/health/ready`).
- [x] Error responses do not expose stack traces.
- [x] Logs scrub secrets and PII (no message bodies/headers logged; model audit metadata omits raw prompts/outputs/chain-of-thought).
- [x] Deterministic PII redaction before any model call; hosted provider skips address-like text (`test_llm.py`).
- [x] Human takeover suppresses automation.
- [x] Opt-out is persistent and enforced locally even if TMS opt-out fails.
- [~] Action audit is append-only by API surface; database-level immutability/retention not enforced.
- [x] TMS unknown writeback state is reconciled via timeline; mocked lost-response/reconciliation tests and live reattempt smoke pass.
- [ ] Retention and deletion policy implemented as automated job (documented, not automated).
- [ ] Provider data-processing/privacy terms reviewed (required before enabling hosted Gemini with customer data; llm provider defaults to deterministic).

## Pre-deployment actions

1. Remove stray/malformed lines from local `.env.local` and rotate any key that may
   have been pasted into logs or chat.
2. Set `OPS_API_TOKEN`, `APP_ENCRYPTION_KEY`, `WEBHOOK_SECRET`, and `EVALUATOR_ENABLED=false`
   outside controlled sandbox evaluation. Keep `LLM_PROVIDER=deterministic` unless
   hosted provider data-processing terms are approved and the redaction/address
   boundary has passed review.
3. Back up the database and `APP_ENCRYPTION_KEY`; test restore.
4. Run `python -m scripts.migrate_db`, full pytest suite, frontend typecheck/build,
   and the offline evaluator; record the report/hash.
5. Run one controlled sandbox smoke test on a fresh demo AWB, verify the write is
   visible in the TMS shipment timeline, and confirm no key appears in logs/responses.
