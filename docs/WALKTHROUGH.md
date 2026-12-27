# Twenty-minute walkthrough rehearsal

## Main demo

Start with the [guest console](https://ndr-redressal-agent.vercel.app/demo) in a fresh browser. Inspect the simulated timeout from queue to conversation, ledger and timeline. Then switch to the protected operator console for a real sandbox case. See the [release and demo checklist](RELEASE_CHECKLIST.md) for the preflight.

Open **Demo Lab → Active sandbox chats**, choose the **Hindi incorrect address** case
and click **Reply as customer**. Use **Fill missing demo chats** if the inbox is empty.
Point out the agent's first message, already saved in the simulator. Type
customer replies yourself, starting with a fictional address, landmark and PIN.
Try an unserviceable PIN, correct it, and confirm the revised address. Open the
shipment timeline and action ledger to show the verified write-back.

The work queue is the entry point for an existing failure imported through TMS
sync. The evaluator has a separate entry point that loads an existing AWB with
the evaluator's sandbox key. Both use the same chat and action workflow. The
scripted scenario cards replay predefined customer turns for repeatable checks.
The public timeout replay is a fixture. The customer channel in this pilot is
the web chat. In Settings, show a fictional brand's opening tone, supported languages and action allowlist. Explain that the workflow checks the latest policy at execution and STOP applies to every brand.

| Minutes | Show | Explain |
|---|---|---|
| 0–2 | discovery.md | 40 operators, 35% contact, 31% pilot RTO, ₹150–200 return cost |
| 2–5 | Architecture diagram and FastAPI handlers | Why one workflow serves chat and evaluation |
| 5–9 | Hindi address then Tamil slot | Reject invalid pincode, collect fields, confirm before writing |
| 9–12 | Ledger and simulated timeout | Stable HMAC key, retry budget, timeline evidence and unknown state |
| 12–15 | STOP and human takeover | Safety precedence, encrypted state and optional AI boundary |
| 15–17 | Dashboard | Contact rate, time to resolve and cost assumptions |
| 17–20 | Test report and actual diff | Sandbox issues, limitations and choices checked by the developer |

## Wrong reschedule role-play

“I’ll pause automation for this shipment, check the confirmed slot against the
conversation and courier timeline, and have an operator verify the correction
with the customer. I’ll check for a duplicate booking before making any further
change. I’ll share the affected shipment count and resolution once verified.”

Trace the event IDs, retries, timezone conversion, customer consent and payload.
Reproduce the failure on a synthetic shipment, add a regression test and verify the
courier timeline before resuming automation.

## First week

Track time to first contact, reply and handoff rates, confirmed actions, duplicate
actions, opt-out violations, unknown writes, median resolution and total cost per
verified rescue. Compare delivered re-attempts and RTO by brand and failure reason
against a comparable cohort once final delivery events are available.

## Three-line submission draft

Dellivery NDR Rescue helps operators resolve failed deliveries in English, Hinglish, Hindi and Tamil through a WhatsApp-style web chat.
FastAPI and Next.js combine customer confirmation, idempotent sandbox writes, timeline verification and human takeover.
Next I would connect final delivery events to measure actual RTO reduction and cost per successful delivery.

## 26 December 2026 · Conversation agent

Use the sequence in AGENT_GUIDE.md. Show the third-turn ETA question preserving the afternoon slot, then confirm. Distinguish the local practice result from the TMS timeline of a fresh authorized sandbox demo. Explain why the local model benchmark did not become a mandatory runtime dependency.
