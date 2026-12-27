# Data model and data boundaries

## Storage overview

- Local development: SQLite database at the repository root (`dellivery.db`) or
  `DATABASE_URL`.
- Deployment: PostgreSQL via `DATABASE_URL` (`psycopg` driver).
- ORM: SQLAlchemy 2.x models in `backend/app/models.py`.
- Migrations: Alembic in `backend/migrations/`; apply with
  `python -m scripts.migrate_db` from `backend/`.

## Entity relationship summary

```mermaid
erDiagram
    SHIPMENTS ||--o{ CONVERSATIONS : has
    SHIPMENTS ||--o{ TIMELINE_EVENTS : records
    CONVERSATIONS ||--o{ MESSAGES : contains
    CONVERSATIONS ||--o{ ACTION_RECORDS : attempts
    CONVERSATIONS ||--o{ TIMELINE_EVENTS : correlates
    CUSTOMER_SUPPRESSIONS ||--o{ SHIPMENTS : matches_hashed_customer
    INTEGRATION_STATES
```

## Tables

### `shipments`

One row per AWB.

| Column | Notes |
|---|---|
| `awb` (PK) | Carrier AWB; used as the redaction/pseudonymization boundary in operator views (`awb_masked`). |
| `ndr_id` | Latest TMS NDR event id. |
| `brand`, `reason_code`, `city` | NDR context; `reason_code` indexed. |
| `attempt_no`, `attempted_at` | Delivery attempt metadata from TMS. |
| `assigned_operator` | Set on human takeover, cleared on release/completion. |
| `customer_key_hash` | HMAC-SHA256 of normalized phone number using `APP_ENCRYPTION_KEY`; indexed. Required for cross-AWB suppression without storing raw phone numbers. |
| `language` | Preferred language (`en`, `hi`, `hinglish`, `ta`). |
| `status` | `open`/`closed`; indexed. |
| `created_at`, `updated_at` | UTC timestamps. |

### `conversations`

One row per outreach case. Multiple conversations can exist for an AWB across
separate NDR events; dedup rules prevent duplicates for the same active/needs-human
case or same `source_ndr_id`.

| Column | Notes |
|---|---|
| `id` (PK) | UUID string. |
| `awb` (FK) | Indexed reference to `shipments.awb`. |
| `source_ndr_id` | TMS NDR event id, indexed, used to avoid duplicate starts. |
| `language` | Current conversation language. |
| `status` | `active`, `needs_human`, `resolved`, `opted_out`; indexed. |
| `phase` | Workflow phase (`initial`, `collecting`, `collecting_address`, `confirming`, `complete`, etc.). |
| `pending_action` | Encrypted JSON (`EncryptedJSON`) holding proposed action and slots/address fields awaiting customer confirmation. |
| `tms_key_ciphertext` | Fernet-encrypted per-conversation TMS API key (evaluator key or configured polling key). Never returned to clients. |
| `reminder_count` | Persistent reminder counter; workflow only sends when `0`, and sets `1`. |
| `clarification_attempts` | Integer, default `0`; increments on each unresolved deterministic/model fallback turn and triggers human handoff at `LLM_MAX_CLARIFICATION_ATTEMPTS` (default 2). Resets on rules/model progress, release from human takeover or completion. |
| `next_reminder_at` | Reminder deadline; cleared on customer reply, takeover, opt-out, completion. |
| `human_takeover`, `opted_out` | Booleans. `opted_out` is also checked on every inbound message before any reply. |
| `created_at`, `resolved_at` | UTC timestamps used for median resolution time. |

### `messages`

| Column | Notes |
|---|---|
| `id` (PK) | Integer identity. |
| `conversation_id` (FK) | Indexed. |
| `role` | `assistant` or `customer`. |
| `actor` | `agent`, `customer`, or operator identifier. |
| `text` | Masked/redacted copy for operator views and indexing. Contact details, pincodes and known address values are masked. |
| `text_ciphertext` | Fernet ciphertext of the full original message; customer chat decrypts only its own thread. Nullable for legacy rows until migrated. |
| `created_at` | UTC timestamp. |

### `timeline_events`

Append-only audit trail for a shipment (no update/delete API). Indexed on `awb`,
`conversation_id`, `event_type`, `created_at`.

| Column | Notes |
|---|---|
| `id` (PK) | Integer identity. |
| `awb` (FK), `conversation_id` (FK, nullable) | Correlates events to shipment/case. |
| `event_type` | Dotted event name, e.g. `ndr.received`, `conversation.started`, `agent.decision`, `pincode.rejected`, `tms.address_update.completed`, `tms.write_unknown`, `opt_out.write_failed`, `human.takeover`, `reminder.sent_handoff`. |
| `detail` | JSON metadata (IDs, action type, status codes, alert flags; for `agent.decision`, concise `llm` metadata such as provider, model, prompt version, outcome, confidence, latency/attempt codes — never raw prompts, raw model output, chain-of-thought or customer message text). Serialized with sensitivity checks for operators. |
| `created_at` | UTC timestamp. |

### `action_records`

Write audit/ledger and idempotency store.

| Column | Notes |
|---|---|
| `id` (PK) | Integer identity. |
| `idempotency_key` (unique, indexed) | HMAC-SHA256 over `{awb}:{action}:{canonical_payload_json}` using `APP_ENCRYPTION_KEY`; stable across retries/conversations for the same action/payload. |
| `awb` (FK), `conversation_id` (FK) | Indexed. |
| `action_type` | `reattempt`, `address_update`, `prepaid`, `rto`, `opt_out`. |
| `status` | `pending`, `completed`, `failed`, `rejected`, `unknown`; indexed. |
| `payload` | Encrypted JSON of the validated write payload. Operator serializers redact sensitive fields (e.g., address line). |
| `response` | Encrypted JSON of the TMS response or reconciliation metadata. |
| `created_at`, `completed_at` | UTC timestamps. |

Actions are deduplicated in two layers: unique `idempotency_key` and a query that
blocks an existing `pending`/`completed`/`unknown` action for the same AWB and action
type across conversations.

### `customer_suppressions`

Permanent local opt-out registry keyed by `customer_key_hash` (PK). A separate
`opted_out_at` timestamp is stored. A conversation's STOP handling inserts this row
before attempting the TMS opt-out write so suppression survives TMS failures,
restarts and future NDR events for the same phone number.

### `integration_states`

Persistent integration health keyed by `name`: `status`
(`unknown`/`healthy`/`degraded`/etc.), `last_success_at`, `last_attempt_at`,
`last_error`, `detail` JSON, `updated_at`. Used by `/health/ready` and
`/api/v1/integrations/tms/health`; never stores API keys.

Brand overrides use a separate `brand-policy:` key with a digest of the exact
brand name. Each row's detail contains only the brand name and validated tone,
languages and action allowlist. The operator settings API reads or removes these
rows, and the workflow reads them before opening, replying, sending a reminder
or executing a recovery action. `updated_at` records the last edit. Full policy
edit history and per-operator identity are outside the current pilot.

### `alembic_version`

Migration head tracking. Migrations:

1. `0bb97becc396_initial_schema.py` — baseline tables.
2. `2f6b1d9a7c31_add_ops_fields.py` — adds shipment ops fields
   (`customer_key_hash`, `attempt_no`, `attempted_at`, `assigned_operator`) and
   `customer_suppressions`/`integration_states` tables.
3. `8945b22b7540_encrypt_legacy_customer_data.py` — encrypts legacy message text and
   pending action data and adds `messages.text_ciphertext`; requires
   `APP_ENCRYPTION_KEY`, which must remain stable.
4. `3a7c1d9e4b52_add_clarification_attempts.py` — adds guarded
   `conversations.clarification_attempts` (not null, server default `0`) for bounded
   repeated-unresolved handoff.

The migration runner validates an unversioned legacy schema before stamping the
baseline, allows known additive columns to be absent before adopting the legacy
schema, and fails loudly instead of silently skipping encrypted data.

## Encryption, hashing and redaction

- **`APP_ENCRYPTION_KEY` (Fernet):** encrypts per-conversation TMS keys, pending
  actions, action payloads/responses, and original message text. Losing/changing this
  key makes encrypted data unreadable; back it up in a secret manager and never commit
  it.
- **Customer key hashing:** normalizes phone digits and computes HMAC-SHA256 with
  `APP_ENCRYPTION_KEY`; raw phone numbers are not persisted by the application layer.
- **Operator redaction:** `app/serializers.py` and `mask_sensitive_text` mask AWB
  fragments, phone numbers, emails, 6-digit pincodes, addresses and sensitive action
  payload fields before returning data to the console. Customer chat decrypts only
  the requested conversation thread.
- **TMS API keys:** passed per evaluator request, held decrypted only in memory,
  persisted encrypted per conversation, and excluded from logs, error messages and
  operator API responses.
- **Model provider boundary:** deterministic `redact_for_model` masks phones, emails,
  UPI IDs, PAN/Aadhaar-style IDs, pincodes, URLs, long IDs and provided sensitive
  values before any model call. Hosted Gemini additionally refuses address-like
  messages. Providers receive only redacted text plus non-sensitive workflow context
  (language, reason code, phase, pending action type, IST calendar); they never
  receive AWB, TMS keys, raw message history or database identifiers. Prompt/model
  versions and outcome codes are audited; raw prompts, raw model responses and hidden
  reasoning are not persisted.
- **Logs:** request logs include method, path, status, duration and request id only;
  no API keys, phone numbers, addresses or raw message bodies. `tms_api_key` fields
  are never logged and model provider keys are never logged or returned by status
  endpoints.

## Data retention and deletion

The pilot does not yet implement automated retention jobs. Recommended production
policy before live customer traffic:

- Messages and timeline events: retain only as long as needed for customer service
  and audit; define a purge window (e.g., 90–180 days) with legal/privacy review.
- Action records and audit events: retain for audit/immutability, with sensitive
  payloads encrypted and redacted in operator views.
- Suppression registry: retain while honoring opt-out; it is needed to prevent
  re-contact and should outlive conversation records.
- Backups: encrypted, access-controlled, with a documented restore test. Deleting a
  conversation should also remove its encrypted per-conversation TMS key.
- Raw TMS exports (`data/raw/`) and `.env.local` are gitignored and must stay out of
  repository history and support bundles.

## Mapping to the master-spec entities

| Master-spec entity | Pilot implementation |
|---|---|
| Tenant / BrandConfig | Single-tenant deployment; brand/reason captured per shipment; brand-specific policy tables not yet implemented. |
| Shipment | `shipments`. |
| NdrEvent | NDR event fields on `shipments` plus `timeline_events` entries; no separate NDR event table yet. |
| Conversation / Message | `conversations`, `messages`. |
| RecoveryAction | `action_records`. |
| AuditEvent | `timeline_events` (append-only by API design). |
| ReminderJob | `conversations.reminder_count`/`next_reminder_at` polled by the reminder loop (in-process or `app.worker`); no separate job table yet. |
| OptOut | `conversations.opted_out` + `customer_suppressions`. |
| HumanIntervention | `conversations.human_takeover`, `shipments.assigned_operator`, and `human.takeover`/`human.released` timeline events. |
| ModelUsage | No dedicated usage table; provider/model/prompt-version/outcome/latency metadata is stored on `agent.decision` timeline events; in-process token/latency/error counters appear in metrics snapshots. The default deterministic provider makes zero model calls and cost reporting labels model cost as unconfigured/zero scope. |
| IngestionCursor | Not persisted; each polling cycle lists open NDR pages via TMS pagination and deduplicates by AWB/source NDR id. Add a cursor table if repeated full polls become too expensive. |
