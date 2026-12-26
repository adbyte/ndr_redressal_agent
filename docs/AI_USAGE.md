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
  isolated from action execution. No live Gemini evaluation is claimed.
- Confirmations, dates, opt-outs, idempotency and timeline verification stay under
  application control. The offline score is reported separately from real outcomes.
