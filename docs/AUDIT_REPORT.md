# Pilot release audit · 24 December 2026

**Release decision — hold submission until public checks pass.** This review covers
the assignment, existing documentation, implementation paths and test evidence.
It is not an exhaustive line-by-line review or an official score.

## Current outcome check

| Assignment outcome | Current evidence | Remaining work |
|---|---|---|
| M1 — Discovery | The note covers users, the manual workflow, baseline and target metrics, scope and risks. | Verify the final print layout fits two pages. |
| M2 — TMS integration | Pagination, retry/backoff, throttling and lost-response deduplication are covered by tests. Fresh sandbox actions were verified against TMS timelines. | Check throttling and concurrency on the hosted backend. |
| M3 — Conversation agent | Four interactive sandbox chats start with localized outreach. Structured interpretation, corrections, confirmation, opt-out and a single reminder are covered by tests. | Run unscripted customer chats in all four languages. Verify scheduled outreach and reminders with the local PC off. |
| M4 — Write-back and timeline | Latest live sandbox smoke passed re-attempt, address, prepaid and RTO. The ledger verifies the resulting TMS state. | Repeat through the submitted URL, including both evaluator routes and lost-response recovery. |
| M5 — Ops console | Shipment filters, conversations, operator takeover, and metrics are implemented. A confirmed action and a verified delivered rescue have separate counts. | Verify hosted operator access and one incognito journey. Real RTO and re-attempt success require downstream delivery outcomes. |
| M6 — Safety | Local tests cover masking, STOP, refusal of refunds or discounts, consent and safe error messages. Address collection stays local. | Check provider logs and rendered data in the hosted configuration. |
| G1 — Evaluation and cost | The 300-sample offline harness and configurable cost calculation exist. | Record pilot costs and real delivered rescues before quoting INR per rescue. |
| G2 — Brand settings | Brand policy supports opening tone, languages and allowed actions. | Verify representative policies on the final configuration. |
| Bonus | Native Hindi and Tamil replies and PIN serviceability have sandbox evidence. | Outbound voice is absent and optional. |

The latest release is running locally on migrated Supabase. Vercel publication,
the public evaluator routes, hosted operator credentials and recurring Supabase
Cron are the remaining release gates. Confirm two consecutive scheduled runs and
check the public demo with the local stack stopped. Publish the reviewed working
tree so the submitted GitHub revision matches the deployed revision.

## Initial traceability baseline

The following checklist uses one point per demonstrated check, no credit for
unverified checks. It measures evidence coverage, not expected competition marks.
The entries below record the original review before the Supabase setup and
interactive inbox follow-up.

| Area | Rubric | Checked locally or in sandbox | Missing evidence | Coverage |
|---|---:|---|---|---:|
| M1 discovery | 10 | Users and process, metrics, scope, risks | Two-page print verification | 4/5 |
| M2 integration | 15 | Pagination tests, retry tests, limiter tests, lost response deduplication, real timeline | Sustained hosted operation | 5/6 |
| M3 agent | 20 | Four languages, slot, address, prepaid, refusal, abuse, reminder | Hidden customer turns | 7/8 |
| M4 outcomes | 15 | Re-attempt, address, prepaid, RTO, timeline reconciliation | Hosted replay after restart | 5/6 |
| M5 console | 15 | Queue API, conversation API, takeover tests, metrics tests | Incognito browser journey, hosted operator access | 4/6 |
| M6 safety | 10 | Redaction tests, commercial guards, STOP, response leak tests | Hosted log inspection | 4/5 |
| Engineering | 15 | Local migrations, automated suites, frontend build, docs, public repository | PostgreSQL execution, public URL, unattended scheduler | 5/8 |

Initial evidence coverage is **34/44 (77.3%)**. This is a conservative release
checklist, not a weighted implementation estimate. The live-link condition applies
to every mandatory category. A platform outage can block grading of working code.

## Findings and fixes

| Priority | Observation and reproduction | Mitigation and remaining test |
|---|---|---|
| P0 | Resume the same AWB with another tenant key. The old handler could replace the stored key. | Reject conflicting credentials with 409. Test covers sequential conflict. AWB remains global. |
| P0 | Omit AWB in an evaluator start body containing a key. Validation could echo the request. | Return field location and type only. Regression test uses a sentinel. |
| P0 | A sleeping local PC interrupts reminders. | Cloud tick, database lock and five-minute schedule prepared. Verify two successful hosted batches and reboot recovery. |
| P1 | Hindi demo corrected to 411001, which the sandbox reports unserviceable. | Confirm rejection then submit serviceable 411021. Verified on fresh sandbox data. |
| P1 | Run STOP before the reminder scenario. Eight synthetic shipments shared one contact hash. | Synthetic Demo Lab contacts are isolated. Reminder simulation now targets its own conversation. Repeat passed. |
| P1 | Raw request paths can expose shipment IDs and customer links. | Log route templates, start local Uvicorn with --no-access-log and silence HTTPX info. Inspect provider logs separately. |
| P1 | Per-process limiter and conversation lock cannot coordinate multiple web replicas. | Use one process. Add distributed coordination before scale-out. |
| P1 | Cold start, sandbox backoff and reconciliation can exceed a proxy timeout. | Test the actual public evaluator after idle periods. Review retries and timeline before replay. |
| P2 | Hinglish identified on 64/84 eligible cases. | Review Roman-script classification on new examples before making broader accuracy claims. |

## Additional features

G1 has simulated accuracy and a cost model with configurable rates. Actual customer
delivery and fully loaded INR costs require events and pricing inputs. G2 has
per-brand opening tone, action restrictions and language handoff. Native Hindi,
Tamil and pincode checks ran against the sandbox. Outbound voice is deferred.
See [test evidence](TEST_REPORT.md) and [remaining work](ROADMAP.md).

### Metric correction

The original console counted a completed action as a rescue. The updated poller
records matched DELIVERED snapshots. Tests distinguish a completed action from
delivery and ensure an already delivered shipment is not counted again. Live
delivery completion still requires downstream data from the sandbox.

## 26 December 2026 · Conversation agent

The interactive agent now supports five demo presets and isolated practice. Local release checks and a live-model simulation are recorded in TEST_REPORT.md. Sandbox creation returned repeated HTTP 500 errors during the inbox refill. Hosted checks and downstream delivery outcome measurement remain open.
