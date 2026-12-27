# API contract

Base URL locally: `http://localhost:8000`. All JSON unless noted. CORS allows
`FRONTEND_ORIGIN` (default `http://localhost:3000`).

## Authentication and conventions

- **Ops endpoints:** require header `X-Ops-Token: <OPS_API_TOKEN>`. If
  `OPS_API_TOKEN` is unset the API returns `503`; an invalid/missing token returns
  `401`.
- **Customer chat endpoints:** public simulator endpoints, rate-limited per client
  host/path; no customer login is implemented (conversation UUID is the access key).
- **Evaluator endpoints:** available only when `EVALUATOR_ENABLED=true` (or legacy
  `EVAL_API_ENABLED=true`); otherwise `404`. Exact paths and response fields are part
  of the assessment contract.
- **Webhooks:** optional shared secret via `X-Webhook-Secret` or `X-TMS-Signature`
  when `WEBHOOK_SECRET`/`TMS_WEBHOOK_SECRET` is set.
- **Error envelope** (HTTP errors/validation):

  ```json
  {
    "detail": "message",
    "error": {
      "code": "NOT_FOUND",
      "message": "message",
      "request_id": "uuid",
      "details": {}
    }
  }
  ```

  `X-Request-ID` is echoed on responses; request bodies are limited to 256 KB for
  POST/PUT/PATCH. Public chat/webhook routes are rate limited.

Pagination shape used by list endpoints:

```json
{"items": [], "count": 0, "total": 0, "page": 1, "per_page": 50, "total_pages": 0}
```

`per_page` is 1–100 (default 50), `page >= 1`.

## Evaluator contract (exact)

### Start or resume conversation

`POST /api/eval/conversations`

Request:

```json
{"awb": "string", "tms_api_key": "string"}
```

Response (`200`):

```json
{
  "conversation_id": "uuid",
  "messages": [{"text": "opening message"}]
}
```

Behavior:

- Uses the supplied key only for this request and stores it Fernet-encrypted on the
  conversation; never logs/returns it.
- Fetches the AWB NDR via `GET /v1/ndr?awb={awb}`; unknown AWB → `404`, invalid key /
  TMS auth failure → `502` ("TMS authentication failed"), other TMS failures → `502`.
- Resumes an existing active, non-opted-out conversation for the same AWB and source
  NDR id by returning its original opening message; otherwise creates a new
  conversation with a localized opening message.
- Feature flag disabled → `404`.
- Missing/empty fields or malformed JSON → `422` validation envelope.

### Send customer message

`POST /api/eval/conversations/{conversation_id}/messages`

Request: `{"text": "string"}` (1–4000 chars).

Response (`200`):

```json
{"messages": [{"text": "assistant reply"}]}
```

Behavior:

- Persists inbound message, processes intent/entities/policy, advances workflow.
- Executes authorized TMS writes synchronously and verifies the shipment timeline
  before returning success copy. Ambiguous results become human-review state and a
  safe reply (no success claim).
- STOP returns a single opt-out confirmation and suppresses future replies; repeated
  messages after opt-out return `{"messages": []}`.
- Unknown conversation → `404`; disabled flag → `404`; malformed/empty text → `422`.

### Refusal, RTO, and human approval

- “I never ordered this” and other order-denial statements are treated as ambiguous:
  ask once whether the customer still wants delivery or wants the order returned.
- A clear refusal requires a separate customer confirmation before the RTO TMS write.
  If the answer remains ambiguous after that clarification, hand the case to an
  operator without writing RTO.
- The pilot does not require an additional supervisor approval for every RTO. The
  customer's explicit confirmation is the write gate; TMS verification is still
  required before reporting success.

### Order and payment-amount questions

- Questions asking which order/product the delivery is about return the matching
  NDR's saved brand/items and ask whether the customer recognizes it. Common Hindi
  and Hinglish spellings such as “kya order kia tha” are handled locally; model
  topic guesses alone cannot turn an unrelated delivery reply into an order prompt.
- Questions asking how much is due are treated separately from order identification.
  The current delivery context does not provide a verified order total, so the reply
  directs the customer to the store's order confirmation/details instead of guessing.
- A payment-amount question does not confirm or clear a pending delivery/payment
  proposal; the existing workflow asks for the missing details or confirmation again.
  For a COD-not-ready case with no pending proposal, it returns to the COD recovery
  choice (online payment or another delivery day) after explaining where to check
  the order total. Other NDR reasons return to the relevant delivery details.

## Customer chat simulator

- `GET /api/chat/{conversation_id}` — returns `conversation_id`, `status`, `language`,
  `human_takeover`, `channel: "simulator"`, `channel_notice` (explicitly says web chat
  simulator, not WhatsApp), and `messages` with `role`, `actor`, decrypted `text`,
  `created_at`.
- `POST /api/chat/{conversation_id}/messages` — body `{"text": "string"}`; same
  response shape as evaluator messages endpoint. Messages to opted-out conversations
  return no replies.
- The simulator GET includes localized `reply_options` for missing dates or slots
  and `proposal_version`, zero when no versioned proposal awaits confirmation.
  The web client sends the displayed version in the optional `X-Proposal-Version`
  POST header. A stale draft receives HTTP 409 without a write. STOP takes precedence.
  The two evaluator routes retain their original request and response fields.

## Health

| Route | Response |
|---|---|
| `GET /health` | `{"status":"ok"}` |
| `GET /health/live` | `{"status":"alive","service":"...","version":"0.2.0"}` |
| `GET /health/ready` | `{status, checks:{database,encryption,tms}, checked_at}`; `503` if database check fails. Includes configured booleans and TMS state/base URL (no secrets). |

## Ops endpoints

Every route below requires `X-Ops-Token`. `/api/v1/*` and `/api/ops/*` aliases are
provided for most routes as noted.

### NDR queue and shipment detail

- `GET /api/ops/shipments` or `GET /api/v1/ndrs`
  - Query: `status` (open/closed), `reason`, `brand`, `language`, `needs_human`,
    `action_status`, `outcome`, `search` (partial AWB), `min_age_minutes` (positive integer),
    `sort=oldest` (by failed-at timestamp, falling back to creation), `date_from`,
    `date_to`, `page`, `per_page`.
  - Returns paginated shipment rows with masked AWB (`awb_masked`), reason, city,
    language, status, conversation id/status, `needs_human`, `human_takeover`,
    `opted_out`, `recovery_status`, `outcome`, `action_status`, `ndr_age_seconds`,
    `created_at`/`updated_at`.
- `GET /api/ops/shipments/{awb}` — shipment detail: `shipment`, `recovery_status`,
  `conversations` (with messages, pending action, workflow, actions, decision trace),
  `actions`, `timeline`. Sensitive payload fields/messages are redacted.
- `GET /api/v1/ndrs/{identifier}` — lookup by AWB or NDR ID; same detail shape.
- `POST /api/ops/sync` — poll TMS open NDRs (all pages). Returns
  `{fetched, new_shipments, new_conversations, duplicates}`; `503` if
  `TMS_API_KEY`/`APP_ENCRYPTION_KEY` missing, `502` on TMS failure.

### Conversations and human takeover

- `GET /api/v1/conversations` — query `status`, `language`, `needs_human`,
  `human_takeover`, `awb`, `page`, `per_page`; paginated conversation summaries with
  masked last message, pending action type, missing fields, workflow flags.
- `GET /api/v1/conversations/{conversation_id}` or
  `GET /api/ops/conversations/{conversation_id}` — full detail including timeline,
  decision trace, shipment summary, actions (`tms_action_history`) and redacted
  pending/extracted intent.
- `POST /api/v1/conversations/{conversation_id}/messages` — body
  `{"text":"...", "operator": null|"name", "as_operator": false}`. With
  `as_operator: true` or `operator` set: requires human takeover, appends an
  operator-authored assistant message, rejects opted-out conversations with `409`.
  Otherwise processes text as customer input through the workflow.
- `POST /api/ops/conversations/{id}/takeover` and `/api/v1/.../takeover` — body
  `{"operator":"name","reason":"..."}`. Marks `needs_human`, sets
  `human_takeover=true`, assigns operator, clears reminder timer, logs
  `human.takeover`; `409` if opted out/resolved.
- `POST /api/v1/conversations/{id}/release` and `/api/ops/.../release` — body
  `{"operator":"name","reason":"..."}`. Returns to `active` automation only if not
  final/opted out; schedules reminder only if none sent; logs `human.released`.
- `POST /api/ops/conversations/{id}/messages` — body `{"text":"...","operator":"name"}`
  operator reply; requires human takeover; `409` if not taken over or opted out.

### Action ledger and reconciliation

- `GET /api/v1/actions` or `GET /api/ops/actions` — query `status`, `action_type`,
  `awb`, `page`, `per_page`. Paginated `ActionSummary` items with masked idempotency
  key, redacted payload/response, TMS response status, reconciliation state,
  `timeline_verified`, actor and policy result.
- `GET /api/v1/actions/{id}` or `/api/ops/actions/{id}` — one action summary.
- `POST /api/v1/actions/{id}/reconcile` or `/api/ops/actions/{id}/reconcile` —
  re-check a `pending`/`unknown` action against shipment projection/timeline; returns
  `{reconciled, action}`. Completed actions return idempotently; `failed`/`rejected`
  return `409`. Never invents success.

### Analytics, metrics, config and integration health

All analytics endpoints accept `range=24h|7d|30d|all|custom` (aliases: `time_range`)
plus `date_from`/`date_to` (ISO date/date-time, UTC boundaries). Each response carries
the selected `range` and metric definitions/status metadata.

- `GET /api/ops/metrics` — all-time overview metrics with definitions and
  `metric_metadata` (`actual`/`estimated`/`unavailable`).
- `GET /api/v1/analytics/overview` (or `/api/ops/analytics/overview`) — overview:
  totals, contacted, response rate, completed actions, verified rescued, human
  handoffs, median resolution, reattempt success (`null` until delivery completion is
  ingested), opt-outs, failure/unknown counts, cost snapshot, definitions, metadata,
  channel note.
- `GET /api/v1/analytics/reasons` (or `/api/ops/...`) — reason distribution with
  share, open count, verified rescued.
- `GET /api/v1/analytics/outcomes` (or `/api/ops/...`) — funnel, volume over time,
  failure/handoff trends, language performance, action outcomes, definitions.
- `GET /api/v1/analytics/costs` (or `/api/ops/...`) — estimated cost components with
  configured rates/assumptions, total, cost per verified rescue and status, review
  benchmark caveat, formula and note.
- `GET /api/ops/config` — UI options (reasons, brands, languages, statuses, actions),
  configured cost rates, channel mode (`simulator`), eval flag, TMS base URL,
  environment and non-secret `llm` configuration status (mode, configured flags,
  model names, confidence/clarification bounds, PII boundary and prompt version).
  No secrets or provider keys.
- `GET /api/v1/integrations/tms/health` or `/api/ops/integrations/tms/health` — TMS
  sync health with configured flags, base URL, rate/retry/timeout settings, runtime
  metrics snapshot, checked timestamp.

### Demo Lab

- `GET /api/ops/demo/scenarios` — `{scenarios, live_enabled}`. Each scenario has
  `id`, `title`, `description`, `mode` (`live_sandbox` or `fixture_simulated`),
  `label`, `reason_code`, `language`, `turns`, `reminder`.
- `POST /api/ops/demo/ndr` — body `{reason_code, language, customer_name}`; creates a
  fresh non-real NDR in the TMS sandbox via `POST /v1/sandbox/ndr`, starts a
  conversation, returns `{mode, label, awb, ndr_id, reason_code, language,
  conversation_id, initial_message, chat_url}`. `503` without credentials, `422`
  unsupported reason/language, `502` on TMS failure.
- `POST /api/ops/demo/run` — body `{scenario_id}`; runs scripted turns (live sandbox
  scenarios create a fresh sandbox NDR and perform real TMS write-backs; fixture
  scenario is local-only and makes no TMS write). Returns full transcript, steps,
  actions, timeline, final state and an explicit mode/label. Live results are never
  fabricated: TMS errors return `502`.

## Webhooks

`POST /api/webhooks/tms` and `POST /api/v1/webhooks/tms/ndr`

- Body: NDR event object or `{"data": {...}}` containing at least `awb`.
- If a webhook secret is configured, header `X-Webhook-Secret` or
  `X-TMS-Signature` must match; otherwise `401`.
- Returns `{"status":"accepted","duplicate":bool,"new_shipment":bool,"new_conversation":bool}`.
- Duplicate event (same AWB + source NDR id or existing active case) is acknowledged
  with `duplicate: true`; suppression/opt-out prevents new conversations.
- Missing AWB → `400`; missing TMS/encryption config → `503`; `WEBHOOK_ENABLED=false`
  → `404`.

## Request schemas and limits

- `EvalStartRequest`: `awb` 1–100 chars, `tms_api_key` non-empty.
- `CustomerMessageRequest`: `text` 1–4000 chars.
- `TakeoverRequest` / `ReleaseRequest`: `operator` 1–100, `reason` 1–500.
- `OpsReplyRequest`: `text` 1–4000, `operator` 1–100.
- `DemoNdrRequest`: `reason_code`, `language`, `customer_name` bounded.
- `DemoRunRequest`: `scenario_id` 1–80.
- Public chat/webhook requests are rate-limited per client/path; body limit 256 KB
  for mutating methods.

## Response field notes

- `verified_rescued` and its alias `rescued` count distinct AWBs with a completed
  re-attempt, address update or prepaid conversion AND a matching downstream TMS
  shipment snapshot with status DELIVERED. Pending recovery actions are reported
  separately as awaiting_delivery. A bounded poll checks three oldest candidates
  each cycle. Re-attempt success rates remain unavailable without cohort tracking.
- `human_handoffs` counts conversations with human takeover/handoff events; pending
  human counts `needs_human`/takeover cases not yet resolved.
- Cost per verified rescue is `null`/unavailable unless at least one cost component
  rate is configured and a verified rescue exists. The ₹10 benchmark is a review
  trigger only.
- Simulator traffic is identified by `channel_mode: "simulator"` and channel notes;
  no WhatsApp/SMS delivery is claimed.

## Brand policies

- `GET /api/ops/brand-policies` requires the operator token. Returns `defaults` and `overrides` keyed by exact brand name. Each override contains `policy` and `source` (`environment` or `saved`).
- `PUT /api/ops/brand-policies?brand=...` requires the operator token and a full body with `tone`, `languages`, and `actions`. Tone is `standard` or `warm`. At least one of `en`, `hi`, `hinglish`, or `ta` is required. Allowed action values are `reattempt`, `address_update`, `prepaid`, and `rto`. An empty action list blocks recovery writes. The response has the same shape as GET.
- `DELETE /api/ops/brand-policies?brand=...` clears the saved override and returns the resulting configuration. Resolution uses a saved override, then environment policy, then pilot defaults. STOP always applies. The action is checked again immediately before execution.

## PIN serviceability and due reminders

- Address recovery verifies PIN serviceability through the sandbox TMS before requesting confirmation. It rejects an out-of-area PIN and requests a correction. Unavailable or ambiguous checks hand off for review. A short-lived check is scoped to the proposed PIN. The timeline records a successful check without echoing the PIN.
- `POST /api/ops/conversations/{conversation_id}/reminder` requires the operator token and uses the same persistent one-reminder guard as the worker. It records the standard reminder in the web simulator and moves the case to human review. It returns 409 when the reminder is early, already sent, or the conversation is ineligible. Replies, STOP or customer suppression, closed shipments, and human takeover prevent a reminder. No external messaging provider is called.

## Public preview and scheduler

- POST /api/preview takes no body and requires no sign-in. It replays a fixed lost-response case in disposable SQLite. Returns opening, reply, status and events plus a synthetic case with shipment, conversation messages, action summary and timeline event names. No TMS or hosted model calls. The guest console at `/demo` uses this route exclusively; operator endpoints require separate authorization.
- POST /internal/worker/tick on the backend only requires Authorization Bearer with SCHEDULER_TOKEN. Unauthenticated requests receive 404. Disabled mode or missing TMS configuration returns 503. A concurrent transaction returns busy. A successful batch returns reminder count, reconciliation totals and poll counts. This operation can persist reminders and import sandbox shipments.
- Scheduled ingestion reads page one plus at most one rotating backlog page, with up to 25 records per page. The next backlog page is recorded after successful processing. The manual sync stays available for a full scan.
- POST /api/eval/conversations returns 409 when a previously bound shipment belongs to a different key. Validation responses omit submitted values.

## Interactive demo inbox

- GET /api/ops/demo/inbox requires the operator token. Returns sandbox_enabled and
  items containing only active, non-suppressed demo chats on open shipments with no
  takeover. Each includes language, status, saved opening and customer simulator link.
  Finished records remain available through Conversations.
- POST /api/ops/demo/inbox requires the operator token and a configured sandbox.
  Prepares five presets across English, Hindi, Hinglish and Tamil, including refusal,
  reusing active cases. Creates sandbox NDRs and saves agent openings. It returns
  the available items and any failed presets so an operator can retry. A customer
  must enter the simulator to continue a conversation.

- POST /api/ops/demo/practice accepts a supported reason_code and language with
  the operator token. Returns channel, chat_url and initial_message. The URL is a
  private capability. Only use fictional customer inputs. GET and POST use the
  same simulator routes with a practice-prefixed ID. Practice uses separate,
  in-memory SQLite and a simulated courier. No sandbox credentials, real actions,
  shared queue or reminder worker. PINs 999999 and 000000 simulate rejection.
  Access after an hour idle, process restart or eviction returns HTTP 410. Capacity
  is 24 rooms per process. Use a single process for local practice.

## 26 December 2026 · Order identification

New chat and evaluator openings may identify the brand and NDR items. Order questions use saved details or a read-only lookup matching both AWB and NDR ID. Recognition alone does not authorize a TMS action. The payload shapes and evaluator routes are unchanged.
