# Deployment and demo checklist

[Public guest console](https://ndr-redressal-agent.vercel.app/demo) · [Public readiness](https://ndr-redressal-agent.vercel.app/health/ready) · [Release evidence](TEST_REPORT.md)

## 1. Review the release revision

- [ ] Review the diff, including deleted files, and confirm the public index excludes `.env.local`, `data/raw/`, `.local-stack/`, databases, build output, and customer exports.
- [ ] Keep the supplied challenge pack in `data/raw/challenge-pack/`. It was tracked in an older revision. A working-tree cleanup leaves prior commits intact. Confirm redistribution terms and handle any history remediation separately before widening access.
- [ ] Run `python .agents/skills/ndr-project-maintainer/scripts/verify_release.py` with the backend environment. Its synthetic dialogue matrix runs with no private corpus. With the local corpus present, it also runs the private benchmark. Read lint, tests, API drift, and frontend build results.
- [ ] Check the PostgreSQL CI job, then record the reviewed commit and Vercel deployment IDs. A direct CLI deployment and a Git-triggered deployment may differ until the reviewed changes are committed.

## 2. Verify hosting and access

- [ ] Confirm both readiness endpoints are 200. Verify opening the public console in an incognito tab without an ops token. Inspect queue, conversation, ledger and timeline.
- [ ] Verify the real operator console in a separate authenticated tab. Check its queue, conversation, settings and TMS sync timestamp. The public URL should return 401 for protected APIs without credentials.
- [ ] Check Supabase Cron twice, five minutes apart. Confirm both worker HTTP responses report `ok`. Cron enqueue success alone does not verify ingestion.
- [ ] Verify the environment is sandbox, key presence is reported, and the public URLs run with the local PC off. Review free-tier quotas and availability through the required live-link window.
- [ ] Rehearse the exact evaluator start and message routes on one newly created, authorized sandbox shipment. Confirm date and slot, then inspect the independent TMS projection. If fresh sandbox creation fails, label the guest fallback as simulated.

## 3. Demo sequence

1. **Start as a reviewer.** Use `/demo`, open the failed delivery, read the customer's reply and inspect the unknown action in the ledger and timeline.
2. **Show the live path.** In the authenticated console, open a fresh approved sandbox case. Change a proposed slot, explicitly confirm the corrected slot, and show the TMS evidence. Use one authorized fresh AWB for each new write scenario.
3. **Show brand configuration.** In Settings, choose a fictional brand and set warm tone, one allowed language and a narrow action list. Confirm it is saved, explain its precedence and show reset. The controls apply to the exact TMS brand. Keep real pilot brands unchanged in rehearsal.
4. **Show the guardrails.** Explain STOP precedence, an unserviceable PIN or refusal handoff, and why the timeout case is still unknown. Sort the queue oldest first and show the automatic reminder status. For a reminder that has run, show the simulator message and the handoff in the timeline.
5. **Show what is measured.** Open the test report. Separate simulated accuracy, sandbox write evidence, and the real-world RTO outcome that needs a cohort.

## Remaining work and bonus decision

| Priority | Gap | Decision |
|---|---|---|
| P0 | Verify the exact release SHA and service health after each deploy | Complete before relying on the live link. |
| P1 | Verify stale or unrelated timeline events cannot validate an ambiguous newer write | Exercise this before expanding beyond the sandbox. Direct projection matches and action-specific evidence are stronger than old event text. |
| P1 | Production channel, operator roles and multi-tenant ownership | Keep the current rollout as an authenticated sandbox pilot. |
| P1 | Real delivery and cost outcomes | Establish eligible cohorts, channel delivery evidence and measured costs before claiming improvement. |
| P2 | **Review this reschedule** | Add an operator ledger panel comparing the confirmed proposal, submitted date/slot and independently observed TMS evidence. Show “Needs review” when any link is missing and use existing takeover. No corrective write from this panel. |
| P2 | Brand policy preview | Replay the old and proposed configuration against fictional conversations before saving. Show which languages would hand off and which actions would be blocked. |

The bonus panel complements the guest timeout example. It would let the desk answer a disputed reschedule quickly on an actual sandbox case. Build it after the mandatory hosted checks pass. Outbound voice remains outside this release.
