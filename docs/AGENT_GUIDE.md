# Conversation agent guide

Updated 26 December 2026. Start the local app with start-stack.bat. The backend
does not hot reload. Restart both processes after Python or environment changes.

## Interactive walkthrough

Choose Demo Lab, Start a new chat, Customer unreachable and Hinglish.
Select Start practice chat. Use fictional details only. The real conversation engine is
active. The practice courier, PIN check and shipment are simulated. Practice uses
an isolated SQLite database per room, up to 24 rooms per process. A restart, eviction
or one hour without access ends a session. Keep the private link out of recordings.
Gemini still consumes quota when configured. Practice has no active reminder worker,
ops takeover, or impact on the shared queue, shipment KPIs or live TMS.

Try “kal subah”, then “12 bje ke bad karna”, “kitne baje?” and “haa theek hai”.
On Saturday the next day is Sunday, so select an allowed day before confirming.
The agent should preserve the preferred slot. Also try “haan lekin shaam ko”,
“pehle wala”, “discount dedo”, a native-script follow-up or STOP.

For sandbox evidence, use Fill missing demo chats or Start sandbox chat. Five
reason presets use four languages. A partial result lists available cases. Do not
describe a practice result as courier verification. Recheck the action ledger and
TMS timeline after any confirmed sandbox change.

## Turn ownership

1. FastAPI handles web and evaluator messages in app/main.py. Only the web client
   sends X-Proposal-Version. Zero means there was no active proposal. A stale
   version returns 409 before storage or execution, except for explicit STOP.
2. app/workflow.py loads state with a PostgreSQL row lock and a process lock.
   Suppression, STOP, takeover and direct safety checks precede ordinary dialogue.
   The workflow retains encrypted message bodies and encrypted pending parameters.
3. app/llm.py owns SYSTEM_PROMPT, dialogue-v3.2, schema checks and provider calls.
   The model receives the minimized current turn, eight structured decision
   summaries, IST calendar, workflow and pending proposal. It receives no raw
   transcript. Known identifiers are masked. Address-like turns and address
   workflows stay away from Gemini. Detection is heuristic and can miss novel PII.
   Never use real customer data to evaluate the system.
4. The model recommends an intent, speech act, changes, language, sentiment,
   question type and acknowledgment. Replies compose localized language with
   backend-verified facts. Raw provider prose never reaches a customer or tool.
   Simple confirmations and displayed choices may run locally. Low confidence,
   invalid output and outages use fallback or escalation. A Gemini 429 starts
   a bounded process-local cooldown. The optional Ollama adapter is independent
   of the synthetic privacy benchmark.
5. app/dialogue.py owns structured memory, semantic consent and WRITE_TOOLS.
   Proposal identity uses the inbound message primary key. The agent can restore a
   previous distinct slot and ask again. Semantic acceptance must refer to the
   active version, match its intent, have confidence of at least 0.90, contain no
   conflicting fields or condition and pass policy. Direct affirmative phrases
   use the current server proposal. The evaluator has no client version field.
6. The four recovery tools accept only server-owned arguments for reattempt,
   address update, prepaid conversion and RTO. Explicit opt-out is separate.
   PIN checks, brand restrictions, calendar checks, idempotency and reconciliation
   remain in the existing workflow, TMS client and action ledger. A completed
   action is distinct from a delivered shipment. The ops timeline exposes
   decisions, source, latency, proposal and consent evidence without raw prompts.

## Verification from backend

- python -m scripts.dialogue_eval runs 200 revision combinations and 60 interruption
  cases with a frozen Monday, fake courier and isolated SQLite. The interruption
  oracle checks absence of a write, not the wording of the reply.
- python -m scripts.evaluate_samples runs the full deterministic assignment harness.
- python -m scripts.dialogue_eval --mode gold runs the 300 supplied examples
  with Gemini eligible and compares action categories. Use --limit for a sample.
  --mode gemini runs the additional cases with Gemini eligible. Check the actual
  accepted provider calls separately. Quota errors and local fallback can affect results.
- python -m scripts.customer_simulator --language hinglish uses a separate Gemini
  request per synthetic customer turn. The oracle checks the proposal after each
  turn and requires one afternoon reattempt. The simulator has no real courier.
- python -m scripts.privacy_probe evaluates six fixed synthetic messages against
  loopback Ollama. The default model is qwen3:8b. Use --model qwen3:1.7b only if installed.
- Use the maintainer release script for lint, types, tests, API drift and Next build.

## Rollback

No migration was introduced. Disable model calls with LLM_PROVIDER=deterministic
and restart to isolate provider issues. Revert frontend and backend together if
rolling back chat headers. Clear the browser draft before resuming a pending case.
Existing ledger records and opt-outs must remain intact.

## 26 December 2026 · Order identification

The dialogue-v3.2 order topic and direct multilingual order questions use NDR items, never model guesses. The encrypted order.context event is scoped to a conversation. Older chats check both AWB and NDR ID before caching product facts. If unavailable, identify the brand or tracking suffix and disclose missing product information. A yes to recognition resumes the pending question. A no requests human review.
