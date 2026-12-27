# Walkthrough rehearsal

Use the [public Guest Console](https://ndr-redressal-agent.vercel.app/demo) for the first minute. Have a separate signed-in operator tab and an authorized fresh sandbox shipment ready. Follow the [deployment checklist](DEPLOYMENT.md) first. Keep operator tokens, sandbox keys and conversation links out of the recording.

## Opening pitch

> A failed delivery gives the operator three questions: what did the customer agree to, what did we send, and what did the courier system confirm? This pilot keeps those answers together. It handles four languages, requires confirmation before consequential changes, and routes uncertain outcomes to the desk.

## 15–20 minute sequence

| Time | Show | What to say |
|---|---|---|
| 0–2 | Guest Queue → Conversation → Ledger → Timeline | A simulated timeout produced an unknown action and human review. The guest saw the evidence without access to real records. |
| 2–4 | [Architecture](../ARCHITECTURE.md), then protected Queue | One backend workflow handles simulator and evaluator turns. Sort oldest first and filter by age. Define age as elapsed time since the failed delivery attempt, with record creation as the fallback. |
| 4–8 | Demo Lab → fresh authorized address case | Enter a fictional complete address with PIN `411001`, then change it to `411021`. These were rejected and accepted respectively in a prior sandbox check. Check that the correction produces a proposal, then confirm. Inspect the PIN and action evidence on the timeline. |
| 8–11 | A separate fresh, authorized reattempt case | Choose a valid morning slot, ask for afternoon, then confirm that revised proposal. Match the requested date and slot to the independently observed TMS shipment projection. |
| 11–14 | Conversations and Settings | Show operator takeover, one automatic reminder from the audit trail, and a fictional brand with a narrow language/action policy. Reset the fictional policy after the demonstration. Explain STOP precedence and the absence of SMS or WhatsApp delivery. |
| 14–17 | Test evidence and analytics | Separate private gold replay, synthetic safety scenarios, live sandbox outcomes and downstream delivery measurement. Show what the cost model needs before INR per rescue is meaningful. |
| 17–20 | Tradeoffs, questions and contribution | Describe the failed Vercel startup or the connection pool outage, the evidence used to diagnose it, and the smallest fix that restored service. Explain how you checked AI-assisted work. |

Use one newly created authorized AWB per write scenario. Dates can be today or any of the following three days, excluding Sunday. A historical sandbox PIN result can change. If the sandbox fails during rehearsal, show the guest timeout and explain which live checks remain open. For the automatic reminder, use an existing redacted timeline entry, or prepare a fresh unanswered case before the walkthrough and allow its configured delay plus the next scheduler tick.

### Additional behaviors to know

- An order question returns matched item and merchant context when it is available. A price question uses verified amount information only. If the total is unavailable, the agent points the customer to the merchant's order confirmation and resumes the delivery discussion.
- COD conversion requires explicit consent. Ambiguous refusal gets one clarification before a possible return proposal. STOP suppresses locally before attempting courier opt-out. Abuse and requests for unsupported discounts or refunds use controlled responses.
- Native Hindi and Tamil replies, age filtering, and brand policies are different demonstrations. Keep at least one short example ready for each. Keep all personal addresses fictional.

## Questions to rehearse

**What if the agent reschedules the wrong slot?**

Pause the case, compare the confirmed proposal against the dispatched payload and TMS evidence, then check for a duplicate before any corrective action. Use human review if the evidence is incomplete. Reproduce the discrepancy on a synthetic case and add a regression.

**What does Gemini control?**

It can interpret an eligible redacted turn or propose entities and consent against a versioned proposal. Policy validates the current proposal, brand rules and safety constraints. The TMS adapter alone executes the authorized action. Address-like content stays off the hosted interpretation path.

**What would you measure in week one?**

Time to first outreach, reply and handoff rates, verified actions, duplicate or unconfirmed writes, post-STOP contact, and time to resolution. Track actual delivery and RTO after a sufficient follow-up window. Compare representative reason, language and brand cohorts before attributing a change to the pilot.

**What did you leave out?**

Production messaging and voice, individual operator roles, and full tenancy isolation. The deployed workload is a sandbox pilot. Robust attribution of a TMS event to a newer ambiguous write is a gap to close before scaling.

**What is your next useful feature?**

A brand policy preview could replay old and proposed policies on fictional cases before saving, showing which languages would hand off and which actions would be blocked. A reschedule evidence panel could compare customer consent, submitted payload and observed courier result. Both are proposed.
