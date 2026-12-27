# Dellivery NDR recovery pilot

## The work to improve

A failed delivery starts a race between customer contact and return processing. The brief describes a 40-person desk in Gurugram working from spreadsheets. It reaches about 35% of customers, often after return processing has started. The customer needs to know which order this is and what can still change. The desk needs to see what the customer agreed to and what the courier system recorded.

The brief puts first-attempt COD failure at about 18% and pilot-brand RTO at 31%. Those figures use different denominators. A return costs the brand approximately ₹150–₹200 in two-way freight. These are supplied baselines, not measured outcomes of this build.

## Scope and decisions

| Failed-delivery reason | Recovery path | Point of operator intervention |
|---|---|---|
| Customer unreachable or future delivery requested | Collect an eligible day and time slot, then request confirmation. | Invalid or unclear request, unanswered reminder, or uncertain TMS result. |
| Address issue | Collect the relevant address fields, verify PIN serviceability, then request confirmation. | PIN check unavailable or address remains ambiguous. |
| COD not ready | Offer online payment or another delivery day. Confirm any payment conversion. | Unverified payment state or an unresolved request. |
| Customer refused | Clarify ambiguous refusal, then confirm return if the customer insists. | Unresolved refusal or a blocked brand action. |

English, Hinglish, Hindi and Tamil use one workflow. The interpreter can extract intent or recognize consent against a proposal. The application validates the proposal and owns execution. STOP suppresses future automation before attempting TMS opt-out. An unanswered conversation receives at most one reminder. Operators can pause automation and take over.

The public guest console shows an isolated timeout case without a token. The operator console and sandbox evaluator are separate surfaces. The pilot uses web chat and includes no live WhatsApp, SMS or voice delivery. The workflow does not promise refunds, discounts, free delivery, or a courier arrival time.

## Pilot scorecard

| Measure | Definition and source | Success criterion |
|---|---|---|
| Outreach within 30 minutes | Eligible failed deliveries with a real channel send within 30 minutes divided by eligible failures. Compare attempt and channel timestamps. | Brief objective. Simulator messages establish workflow timing only. |
| Reattempt delivery success | Verified downstream deliveries divided by confirmed reattempts with sufficient follow-up. Use shipment events and action ledger. | Above 70% after cohorts mature. |
| Return-to-origin rate | RTO shipments divided by eligible pilot shipments with sufficient follow-up. Compare like cohorts by reason and brand. | Below 24%, against the supplied 31% baseline. |
| Resolution and workload | Median time from NDR receipt to disposition, unresolved age, and human handoffs per started conversation. Use event timestamps and operator history. | Median under two hours. Baseline handoff volume first. |
| Cost per verified rescue | Available hosting, model, TMS, messaging and operator costs divided by verified delivered rescues. | Flag estimates and missing inputs. Review values above ₹10. |
| Safety | Count unconfirmed writes, duplicate writes, post-STOP contact and unsupported claims of success. | Zero in the pilot. |

Report these by reason and language where there is enough volume. A confirmed reattempt is an action. A later verified delivery is the outcome. A change in RTO needs a comparable cohort before attributing it to the system.

## Evidence and rollout

Start with synthetic workflows, then a fresh authorized sandbox shipment, then a small operator-supervised cohort with real channel delivery and verified outcomes. If the TMS is slow or the result is ambiguous, use the action ledger to review the confirmed request and recorded evidence before any retry. A single bad reschedule can double-book a courier, so the workflow records intent before sending and reconciles against the TMS.

The [test report](TEST_REPORT.md) separates the supplied 300-case benchmark, synthetic dialogue harness, verified sandbox actions and public deployment checks. The [deployment checklist](DEPLOYMENT.md) and [walkthrough](WALKTHROUGH.md) cover release gates and rehearsal.
