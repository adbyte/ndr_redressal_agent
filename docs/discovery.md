# Dellivery NDR Rescue Pilot — Discovery

## Users and current workflow

- **COD customer:** needs a quick, understandable way to resolve a failed delivery in their preferred language.
- **NDR desk (40 agents, Gurugram):** currently calls customers from a spreadsheet, reaches about 35%, and often reaches them after return processing has started.
- **Ops leadership / brands:** need lower RTO, visible case outcomes, controlled promises, and a clear cost per rescued shipment.
- **TMS and courier teams:** need one accurate, confirmed action per shipment so courier runs are not double-booked.

An NDR is a non-delivery report after an unsuccessful attempt. The business brief says about 18% of COD shipments fail on the first attempt; the pilot-brand RTO baseline is separately 31%. Each RTO costs a brand about ₹150–₹200.

## Pilot goal and measures

The pilot should contact each NDR customer within 30 minutes, resolve eligible cases in a language the customer understands, write confirmed outcomes to the TMS, and allow an operator to take over.

**Four-week success targets**

- Pilot-brand RTO rate: 31% to below 24%.
- Re-attempt success: above 70%.
- Median time to resolve: under two hours.
- Ops visibility: every case has a traceable conversation, outcome, and write-back state.
- Cost: report cost per rescued shipment and explain any value above ₹10.

Measure contact rate, confirmed resolution, rescued shipment count/rate, re-attempt success, time to resolve, handoff volume, write failures/duplicates, STOP compliance, and estimated AI/communication cost separately. Do not equate first-attempt COD failure with pilot-brand RTO.

## Scope

- Ingest NDRs by paginated polling; use webhooks as a faster signal, not the sole source.
- Resolve: unreachable/future delivery (valid slot), address issue (complete address and serviceable pincode), COD not ready (prepaid with consent), and refusal (confirm then RTO).
- Support English, Hindi, Hinglish, and Tamil, including native-script Hindi and Tamil.
- Write confirmed outcomes idempotently; keep an event timeline per shipment.
- Provide customer chat, ops filters/detail/timeline, metrics, and human takeover.
- Honor STOP with an opt-out write and suppression; send at most one no-reply reminder; close abusive exchanges politely.

## Non-scope

- Replacing the TMS, courier app, or NDR desk.
- Refunds, discounts, free delivery, autonomous policy exceptions, or scheduling outside today to three days ahead (excluding Sunday).
- A real WhatsApp/voice provider in the first vertical slice; the assessment channel is a web chat.
- Fine-tuning a model. Start with a controlled state machine and a single optional model provider behind a PII-redaction boundary.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Dropped webhooks, paginated feed, 30 RPM limit, intermittent 500/429 | Poll all pages, shared limiter, bounded retry/backoff, honor `Retry-After`, and monitor sync lag. |
| Lost write response could produce a duplicate courier booking | Reuse a durable idempotency key across retries; persist action intent/result and test ambiguous failures. |
| Wrong/unserviceable address or unconfirmed slot | Validate required fields, check pincode serviceability, summarize action, and require customer confirmation before write. |
| PII disclosure in model prompts/logs or public repo | Keep credentials and raw TMS exports local; avoid logging message bodies; redact before optional model use; expose ops data only behind an ops token. |
| STOP, abuse, or no reply handled incorrectly | Suppress after STOP, close abuse without a write, send one reminder only, and route unresolved cases to ops. |
| Model misreads a multilingual message | Use explicit outcome validation, a deterministic state machine, native-language templates, and human handoff on uncertainty. |
| Five-day scope overrun | Deliver a single full vertical slice first, then broaden reason/language coverage and improve the console. |

## Pilot operating decisions

- A re-attempt requires date, slot, policy validation, and explicit confirmation.
- Customer intent is not a successful outcome until the TMS write is confirmed.
- Unknown pincode-serviceability responses fail closed and go to ops.
- The reminder delay is configurable; default local pilot assumption is 30 minutes, followed by ops handoff.
- The local demo uses SQLite; deployments should use PostgreSQL and a persistent worker/queue for polling and reminders.
