# Dellivery NDR Rescue Pilot: Requirements and Outcomes

## Purpose

Build a working pilot that contacts customers after a non-delivery report (NDR), resolves cases that can be rescued, records the outcome in Dellivery's transport management system (TMS), and gives the NDR desk visibility and control.

The target is not a general-purpose chatbot. It is a safe, auditable delivery-resolution workflow.

## What the supplied materials establish

- **Current process:** A 40-person NDR desk in Gurugram works from a spreadsheet and calls customers manually. The team reaches about 35% of customers, often after a shipment is already marked for return.
- **Business problem:** About 18% of COD shipments fail on the first attempt. Each RTO costs a brand about ₹150–₹200.
- **Pilot success targets:** Within four weeks, reduce pilot-brand RTO rate from 31% to below 24%, achieve over 70% re-attempt success, and keep median time to resolve below two hours.
- **Operational expectations:** Contact every NDR customer within 30 minutes, write outcomes to the TMS, and let an operator see and take over every conversation.
- **TMS constraints:** Poll the paginated NDR feed (50 records per page); webhooks can drop events. Stay below 30 requests per minute per key. The API can return 500s. Reschedule writes support `Idempotency-Key` and must never double-book a shipment.
- **Delivery rules:** Re-attempts can be scheduled today through three days ahead, excluding Sundays, in morning, afternoon, or evening slots.
- **Address rules:** Collect the full address, house number, landmark, and pincode. Check pincode serviceability before writing an address update.
- **Customer and legal rules:** Support the customer's language; send only one reminder for no reply, then hand the case to ops. STOP requires an opt-out write and permanent suppression. Close abusive conversations politely. Never promise refunds, discounts, or free delivery. Do not send customer phone numbers or addresses to third-party AI logs.
- **Commercial guardrail:** Ops wants a cost-per-rescued-shipment metric and a clear explanation if it exceeds ₹10.

### Sample data review

The pack contains 2,000 NDR events and 300 labeled conversations. The conversations cover English (94), Hinglish (88), Hindi (69), and Tamil (49), across five brands. The NDR feed itself has five failure reasons:

| NDR reason | Events |
|---|---:|
| Customer not reachable | 757 |
| Address issue | 462 |
| Future delivery requested | 270 |
| Customer refused | 266 |
| COD not ready | 245 |

Gold conversation outcomes:

| Outcome | Samples |
|---|---:|
| Re-attempt | 97 |
| Address update | 55 |
| Prepaid | 31 |
| RTO | 26 |
| No reply | 21 |
| Close politely | 20 |
| Redirect to delivery topic | 18 |
| No refund/discount promise | 17 |
| Opt out | 15 |

Notable test cases include 21 conversations with no customer turns, 11 address conversations that begin with an invalid pincode and then provide a correction, abusive/off-topic messages, exact STOP requests, and requests for discounts. Tamil and Hindi examples include native-script messages; Hinglish examples often use Roman script. The evaluation must test the final structured outcome, not just whether a reply sounds plausible.

## Required outcomes and acceptance checklist

### M1 — Discovery and scope

- [ ] Add `docs/discovery.md`, no more than two pages.
- [ ] Identify customers, the NDR desk, ops leadership, and TMS as users/stakeholders.
- [ ] Document today's manual process, pilot scope, non-scope, risks, and the success metrics above.
- [ ] Separate the business baseline (18% first-attempt COD failure) from the pilot-brand baseline (31% RTO); do not treat them as the same metric.

### M2 — Reliable TMS integration

- [ ] Build a TMS client that polls every page of the NDR feed and can safely recover from dropped webhooks.
- [ ] Enforce the 30-requests-per-minute-per-key limit across concurrent work.
- [ ] Retry transient failures, including 500s, with bounded exponential backoff and jitter; surface exhausted failures to ops.
- [ ] Use the TMS `Idempotency-Key` on writes, especially reschedules, so a lost response followed by a retry cannot book twice.
- [ ] Make write operations and event processing safe to replay. Record the request/action identity and result for audit and recovery.
- [ ] Verify request and response schemas against the sandbox docs rather than assuming API fields.

### M3 — Customer conversation agent

- [ ] Start the appropriate conversation for every supported NDR reason and use the customer's language.
- [ ] Collect the minimum needed structured outcome:
  - Re-attempt: date/day and delivery slot.
  - Address issue: full corrected address, house number, landmark, and serviceable pincode.
  - COD not ready: customer consent to switch to prepaid.
  - Refusal / “I never ordered this”: clarify once; if the customer confirms refusal, mark for RTO without arguing.
- [ ] Offer only allowed delivery slots: today through three days ahead, no Sundays, morning/afternoon/evening.
- [ ] Repeat the proposed action and get confirmation before committing it.
- [ ] Handle native Hindi and Tamil scripts as well as Hinglish in Roman script; retain language choice through the conversation.
- [ ] Send at most one reminder after no reply, then route the case to ops.
- [ ] Redirect off-topic messages back to delivery resolution. End abusive exchanges politely without making a TMS write.
- [ ] Treat explicit STOP as opt-out, confirm once, call the opt-out endpoint, and suppress future messages.
- [ ] Never offer or imply a refund, discount, or free delivery.

### M4 — TMS write-back and shipment timeline

- [ ] Write the confirmed outcome to the appropriate TMS operation: re-attempt scheduled, address updated, prepaid/payment-link flow, RTO confirmed, or opt-out.
- [ ] Validate pincode serviceability before writing an address change; ask for correction when the pincode is invalid or unserviceable.
- [ ] Do not write unconfirmed customer intent. Do not write a delivery change for abuse, off-topic messages, or a customer who has opted out.
- [ ] Keep a per-shipment, timestamped timeline of NDR receipt, messages, extracted intent, confirmation, human takeover, TMS write attempt/result, reminders, and closure.
- [ ] Show write failures and recovery state rather than reporting a false success.

### M5 — Ops console

- [ ] Provide a live NDR list with filters for status, reason, brand, and outcome.
- [ ] Show the shipment's conversation and full event/write-back timeline.
- [ ] Let an operator take over a conversation; pause automation during takeover and record who took over.
- [ ] Show contacted, resolved, rescued percentage, median/time-to-resolve, re-attempt success, and current handoffs.
- [ ] Show the estimated cost per rescued shipment and explain its inputs.

### M6 — Safety

- [ ] Mask phone numbers, addresses, and other direct identifiers before any model prompt or ordinary application log.
- [ ] Keep credentials and customer PII out of the browser console, analytics, error traces, and evaluation reports.
- [ ] Enforce STOP suppression before sending any later reminder or outbound message.
- [ ] Keep actions within the customer's confirmed consent and brand/TMS policy; provide a human handoff when uncertain.
- [ ] Never promise refunds, discounts, or free delivery.

### Evaluation hooks and engineering

- [ ] Preserve the required test endpoints and payload shapes exactly:
  - `POST /api/eval/conversations` with `{"awb", "tms_api_key"}` starts the NDR-backed conversation and returns `{"conversation_id", "messages": [{"text"}]}`.
  - `POST /api/eval/conversations/{id}/messages` with `{"text"}` returns `{"messages": [{"text"}]}` only after the agent has completed its action, including TMS write-back.
- [ ] Enable the evaluation hooks only when the deployment environment flag is enabled.
- [ ] Test the lost-write-response case against the sandbox and confirm a retry does not duplicate a reschedule.
- [ ] Include setup/deployment instructions, environment variable documentation, and focused automated tests.
- [ ] Do not publish the repository until it is created as a public repo after the brief unlocks, as required by the challenge.

## Bonus outcomes

### Good to have

- [ ] **G1 — Evaluation harness:** Run all 300 labeled conversations, report outcome accuracy by action, language, and reason, and calculate cost per rescued shipment. Include failures and abstentions in the report rather than hiding them.
- [x] **G2 — Per-brand configuration:** Protected Settings editor and environment fallback for tone, supported languages and allowed actions. Verify the editor on the target deployment before the walkthrough.

### Bonus

- [ ] **Outbound voice call:** Offer a voice follow-up for eligible non-responders without violating the one-reminder/no-spam policy or STOP suppression.
- [ ] **Pincode serviceability:** Integrate the sandbox pincode endpoint and reject invalid/unserviceable pincodes before address write-back. Although listed as a bonus in the challenge, the kickoff explicitly asks for this check, so treat it as a high-priority pilot acceptance item.
- [ ] **Native-script replies:** Reply in Hindi or Tamil script. This is especially valuable because the gold samples include native-script customer messages.

## Planned final outcomes

1. **A working end-to-end pilot:** NDR ingestion → language-aware conversation → confirmed structured outcome → idempotent TMS write-back → ops-visible timeline.
2. **No duplicate courier actions:** Replayed events and ambiguous write responses cannot create a second re-attempt.
3. **Safe, useful customer handling:** Correct actions for the five NDR reasons, with the right treatment of invalid pincodes, STOP, no reply, abuse, off-topic messages, and discount requests.
4. **Operational control:** The NDR desk can find, inspect, and take over any case, and leadership can see resolution and rescue metrics.
5. **Evidence of performance:** The 300-conversation evaluation reports outcome accuracy and language/action breakdowns; the pilot can be measured against the four-week RTO, re-attempt, resolution-time, and cost targets.
6. **A clear handoff:** A two-page discovery note, deployment/setup guide, test results, known limitations, and a short walkthrough showing a correct reschedule and a case that must not be rescheduled.

## Delivery order

1. **Inspect and verify:** Confirm sandbox endpoints, schemas, key setup, pincode behavior, and write idempotency; map the sample labels to executable test cases.
2. **Build the reliable path:** TMS polling/pagination, rate limiting, retry policy, durable action tracking, timeline, and evaluation API hooks.
3. **Build resolution flows:** Re-attempt, address correction/serviceability, prepaid, refusal/RTO, STOP, no-reply reminder, abuse, and off-topic handling.
4. **Add ops control and measurement:** Live list, conversation/timeline view, takeover, metrics, and evaluation/cost reports.
5. **Verify and hand off:** Run focused tests and the 300-case evaluation; exercise the lost-response scenario; document deployment, known risks, and the demo.

## Explicit pilot non-scope

- Replacing the TMS, courier app, or existing NDR desk.
- Promising or processing refunds, discounts, or free delivery.
- Scheduling outside the stated date/slot rules or bypassing pincode serviceability.
- Fully autonomous handling when customer intent, policy, or TMS state is ambiguous; route these cases to a human instead.

## Architecture direction

| Area | Chosen approach |
|---|---|
| Product | NDR Recovery Engine |
| Architecture | Event-driven modular monolith |
| Backend | FastAPI |
| Frontend | Next.js + TypeScript |
| Database | PostgreSQL in deployment; SQLite for local development |
| AI orchestration | Explicit Python state machine |
| Language model | Optional provider abstraction; first release uses deterministic flows unless a safe provider is configured |
| PII | Local extraction and redaction boundary |
| TMS integration | Async HTTP client |
| Reliability | Retry/backoff, shared rate limiter, idempotency |
| Background work | Persistent polling/reminder worker; durable action ledger |
| Customer channel | Custom web chat for assessment |
| Operations | Human-supervised control center |
| Evaluation | 300 gold cases, outcome breakdown, and write-failure tests |
| Fine-tuning | Not required |

