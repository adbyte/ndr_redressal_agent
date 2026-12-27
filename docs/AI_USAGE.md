# AI usage and verification

Codex assisted with assignment analysis, deployment planning, code edits, regression
tests, sandbox diagnosis, documentation and the maintenance skill. It used the
existing code, pilot files, local test results and sandbox responses. The candidate
should review the actual diff, reproduce key tests and explain each decision before
certifying authorship. Record any additional tools used during earlier development.

AI judgment examples for the interview

- A first hosting proposal used a laptop worker. The unattended January requirement
  led to a cloud scheduler design. Hosted behavior still needs verification.
- Local tests accepted an address fixture that the real sandbox rejected. A live
  serviceability check and corrected demonstration established the difference.
- The runtime defaults to deterministic rules. Optional Gemini interpretation is
  isolated from action execution. Live-model evidence is recorded separately in TEST_REPORT.md.
- Confirmations, dates, opt-outs, idempotency and timeline verification stay under
  application control. The offline score is reported separately from real outcomes.

## 26 December 2026 · Conversation agent

Codex helped design and implement structured decision memory, proposal checks, the privacy benchmark, browser controls and simulation harnesses. Gemini interpreted synthetic turns and separately generated fictional customers. Qwen3 8B participated only in a synthetic privacy experiment. A timing detour and a repeated preference exposed consent handling gaps during live-model simulation. The policy engine blocked an attempted early acceptance on a revision.

## 26 December 2026 · Order identification

Codex traced a Hinglish question to the generic redirect and added a verified order lookup. Gemini can classify paraphrases with dialogue-v3.2. The application provides product facts and handles direct order questions locally.

## 26 December 2026 · Order-price questions

Codex traced the repeated order-identification reply to ambiguous model topic
classification and incomplete local Hinglish matching. It added local order/amount
question routing, a distinct payment question topic, validation of model order-topic
guesses, and tests for the reported exchange. All added regression inputs are
synthetic; no real customer records were used.

## 26 December 2026 · RTO and voice review

Codex compared refusal/RTO behavior and the optional voice outcome against the
assignment materials. The user chose customer confirmation (no per-RTO supervisor
gate) and deferred telephony because no provider is selected. Codex updated the
clarification flow, tests and roadmap; no outbound calls, recordings or real customer
data were used.

## 26 December 2026 · Demo Lab

Codex simplified Demo Lab and extended the mock inbox test for active-only results, history retention and replacement chats. The public demo instructions now live in the walkthrough.

## Release review and brand policy editor

Codex reviewed the tracked files, moved the supplied pack outside the public tree,
wrote the discovery and architecture handoff, and extended the existing brand
policy engine with a protected editor and regression checks. It proposed a
read-only reschedule evidence review and a synthetic policy preview as optional
follow-ups. The release checks use synthetic cases and the private supplied corpus.

## What to verify in the walkthrough

Explain one design decision and one failure you investigated. Concrete evidence
includes the model's mistaken acceptance of a slot revision, the policy gate
that blocked it, and the hosted connection exhaustion fixed by switching the
API to the transaction pooler. Pair each claim with a test, timeline or hosted
check. Mention that the model is optional and the courier action path uses
application policy and explicit customer consent.

## 27 December 2026 · CI reproducibility

Codex traced a clean GitHub Actions failure to the offline dialogue harness
requiring the application's encryption key even though it runs against synthetic
inputs and disposable SQLite. The harness now supplies a newly generated
test-only Fernet key. No runtime configuration, customer data, or production
credential behavior changed. The local release gate and GitHub Actions run
52115231493 passed after the fix. The candidate should review the diff and
reproduce the offline command before certifying the change.
