# Evaluation and release evidence

Each check answers a different question. Read the evidence by environment and use the [deployment checklist](DEPLOYMENT.md) to recheck the revision you plan to show.

| Evidence | Observed result | What it supports |
|---|---|---|
| Local backend suite | 110 passed, one PostgreSQL-only skip. Ruff, mypy and API reference checks passed. | Workflow, API contracts, migration paths, permissions and guardrails in the local test environment. |
| Local frontend gate | Six tests passed. ESLint, TypeScript and production build passed. | Component smoke coverage and a successful build. |
| Public synthetic dialogue matrix | 260/260 cases passed with zero early writes. English, Hindi, Tamil and Hinglish were covered. | Proposal revisions, interruptions and confirmation safety in a controlled simulation. |
| Private gold replay | 300/300 final action categories matched. 224/224 simulated TMS payloads matched, with 224 unique idempotency keys. | Reproducible performance on the supplied corpus. The corpus is available to developers and is not an independent hidden evaluation. |
| Sandbox end-to-end | Both hosted evaluator routes handled a fresh confirmed reattempt. An independent TMS lookup matched the exact date and slot. Earlier sandbox runs covered address correction, prepaid, RTO, opt-out and the reminder flow. | Real sandbox requests and verified action outcomes. Downstream delivery requires separate evidence. |
| PIN serviceability | The sandbox returned serviceable for `411021` and out of area for `411001`. `999999` first returned 503 and subsequently returned unserviceable. | Successful lookup and failure handling must be distinguished. No change is authorized after an ambiguous check. |
| Hosted operator and guest | Public readiness and guest replay passed. Operator APIs reject missing credentials. Browser checks exercised guest navigation, queue age and oldest-first sorting, and saving and resetting a fictional brand policy. | Useful demo access and protected operator features on the hosted app. |
| Automatic worker | The five-minute Cron job returned four successive HTTP 200 responses in the recorded check. The audit showed five scheduler-originated simulator reminders over the preceding day. | Hosted automation without a human nudge. Simulator recording does not prove external message delivery. |

## What the safety harness checks

The local tests check confirmation and revisions, opt-out persistence, post-reply reminder cancellation, exactly one reminder, invalid dates and PINs, unauthorized and duplicate writes, unsupported promises, encrypted storage, human takeover and ambiguous TMS outcomes. Unknown writes are reviewed without asserting success. The timeout replay is a fixture, so it does not test injecting a real lost response at the upstream sandbox.

The private harness uses a deterministic 180/60/60 split and a mocked courier. The aggregate [report](../data/eval_report.json) and [split manifest](../data/split_manifest.json) record provenance and class-level results. The earlier language-detection benchmark was 91.04% across eligible samples, with weaker Hinglish detection. The 300/300 result is for final action categories, which is a separate metric.

The live-model experiments showed how a model can misread a slot revision as consent and how application policy blocked that early write. Model usage, provider quota and synthetic privacy checks are described in [AI usage](AI_USAGE.md). These examples do not measure real-world language accuracy or establish a statistical privacy guarantee.

## Reproduce

From `backend/` with the backend environment:

```text
python -m scripts.dialogue_eval --mode offline
python -m scripts.evaluate_samples --data ../data/raw/challenge-pack/sample_conversations.jsonl
python -m scripts.api_reference --check
python -m scripts.check_deployment https://ndr-redressal-agent.vercel.app
```

The first, third and fourth commands work without the private pack. The local release gate runs the private regression when the corpus is present. Run live sandbox smoke only with explicit authorization and fresh shipments.

## Remaining gates

- Review old or unrelated TMS timeline evidence before trusting ambiguous-write verification outside the sandbox. Confirm status after cold starts and provider outages.
- Measure real channel delivery, mature downstream outcomes, attributable RTO and costs on a comparable cohort. Simulator records and sandbox reschedules cannot supply those business outcomes.

## Submission checklist verification

- GitHub reported the repository public and created on 21 December 2026 at
  12:28:30 UTC, after the stated brief unlock. The public remote had one branch
  and no tags at verification time.
- A credential-pattern scan of the reachable Git objects and current tracked or
  pending source found no matches. It also compared seven configured secret
  values or derived credential components locally. This is a scan result, not
  an assurance about unknown credential formats or unreachable objects.
- Fresh incognito Chrome opened the public demo from the homepage without an
  operator token. Public readiness passed and the operator API returned 401.
- The exact evaluator paths, response keys and eight internal tool names were
  checked against the supplied specification. The focused evaluator and operator
  suite passed 23 tests. The existing hosted sandbox write evidence predates this
  naming check.
- GitHub reported successful Vercel frontend and backend checks on `c40dc92`.
  The linked deployment details are [frontend](https://vercel.com/adbytes-projects/ndr-redressal-agent/8HFTJCt6oCafaok86vWVmYmhU4EW)
  and [backend](https://vercel.com/adbytes-projects/backend/oSR3di5MV4DnbnR1e59RjeG4yED3).
- Final HTTP probes returned 200 for the guest demo, frontend readiness and backend
  readiness. The public OpenAPI document contains both exact evaluator routes.

## 27 December 2026 · Clean-checkout CI fix

The public backend CI run at `b6c5290` failed only in the synthetic offline
dialogue evaluation: the harness created a conversation without configuring the
encryption key required by the normal application boundary. The harness now
generates a disposable Fernet key for its isolated SQLite run; this is test-only
and does not introduce a production fallback or use live customer data. The local
release gate then passed with 110 backend tests, one PostgreSQL-only skip, the
260-case offline matrix with zero early writes, Ruff, mypy, API reference drift
check, six frontend tests, TypeScript, ESLint, and production build. The GitHub
Actions rerun passed for commit `d0f261e` (run 52115231493). On 27 December, the
public guest page and frontend/backend readiness endpoints returned HTTP 200, and
the deployed OpenAPI document contained both required evaluator routes. These
checks do not identify a Vercel deployment ID or prove that this test-only commit
is the deployed application revision.
