# Dellivery NDR Recovery Engine

Turn a failed delivery into a customer-approved next step that an operator and the courier system can verify. The pilot covers English, Hinglish, Hindi and Tamil. It exposes a public demo, a protected operator console and a separate sandbox evaluator API.

**[Explore the public demo](https://ndr-redressal-agent.vercel.app/demo)**. Open the queue item, customer conversation, action ledger and timeline. The demo uses a simulated courier timeout and needs no token.

## Review and test access

| Access | How to enter |
|---|---|
| Public reviewer | Open the demo link in an incognito window. No account, token, or test login is required. |
| Local operator | Set your own `OPS_API_TOKEN` in `.env.local`, then enter that value under **Operator sign-in**. |
| Hosted operator | Use an operator token provided privately by the deployment owner. There is no public shared operator login. |
| Evaluator | Use a fresh AWB and its sandbox tenant key on the exact evaluator API routes. No operator login is required. |

## What the pilot does

| Surface | What to try |
|---|---|
| **Customer web chat** | Identify the order, reschedule, correct an address after a sandbox PIN check, convert COD to prepaid or confirm refusal for RTO. Clarifications and revisions preserve the current proposal without authorizing a write. |
| **Operator console** | Use the NDR queue and age filters, inspect conversations and evidence, take over exceptions, reconcile actions and review analytics. Settings supports exact-brand tone, language and action policies. |
| **Demo Lab** | Run isolated practice or open an authenticated, freshly created sandbox case. The two modes are labeled separately. |
| **Evaluator API** | Start with a sandbox AWB and its owner's sandbox key, then drive the same conversation workflow. Use the exact routes and response shape in the API reference. |
| **Automatic operations** | A cloud worker polls NDRs, records at most one due reminder in simulator chat, reconciles TMS outcomes and checks for downstream delivery. |

The application keeps STOP precedence, human takeover and customer confirmation at the action boundary. Optional Gemini or Ollama interpretation can propose intent or entities. The workflow authorizes and verifies the action. The guest console cannot read live records and does not make TMS writes.

**Feature status:** Guest console, operator tools, age filters, automatic simulator reminders, and brand policies are deployed. The sandbox has separate write-back evidence. Production messaging, outbound voice, individual operator roles, and measured RTO improvement are open. See [test evidence and limitations](docs/TEST_REPORT.md).

## Reviewer deliverables

| Document | What it contains |
|---|---|
| [Discovery](docs/discovery.md) | Operational problem, users, scope, baselines and pilot measures |
| [Architecture](ARCHITECTURE.md) | System flow, components, context, data, guardrails and deployment limits |
| [API reference](docs/API_REFERENCE.md) | Endpoint inventory, evaluator contract and authentication |
| [Deployment and release checklist](docs/DEPLOYMENT.md) | Setup, configuration, verification, recovery and rollback |
| [Test evidence and limitations](docs/TEST_REPORT.md) | Automated, simulated, sandbox and hosted results, plus remaining risks |
| [Walkthrough](docs/WALKTHROUGH.md) | Demo sequence, sample turns, tradeoffs and questions to rehearse |
| [AI usage](docs/AI_USAGE.md) | Development assistance, human verification and runtime AI scope |

## Run locally

Use Python 3.12 and Node.js 22. From the repo root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
if (-not (Test-Path .env.local)) { Copy-Item .env.example .env.local }
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Set a local `APP_ENCRYPTION_KEY` and `OPS_API_TOKEN` in the ignored `.env.local`. Preserve the existing encryption key when using a database that already contains encrypted records. Add a sandbox `TMS_API_KEY` only for authorized integration work. The [environment template](.env.example) describes the optional settings.

```powershell
Push-Location backend
..\.venv\Scripts\python.exe -m scripts.migrate_db
Pop-Location
Push-Location frontend
npm ci
Pop-Location
.\start-stack.bat
```

Open [localhost:3000](http://localhost:3000/). The launcher leaves local polling and reminders paused. Use `stop-stack.bat` when finished. Logs are in ignored `.local-stack/`. On other platforms, start FastAPI with `python -m uvicorn app.main:app --app-dir backend --port 8000` and run `npm run dev` in `frontend/`. Set `INPROCESS_WORKERS=false` when a separate worker or Cron is already responsible for the same database.

## Evaluate

- Run the local release gate with `python .agents/skills/ndr-project-maintainer/scripts/verify_release.py` using the backend environment. The public synthetic harness can also run with `python -m scripts.dialogue_eval --mode offline` from `backend/`.
- If you have the supplied corpus, place it under ignored `data/raw/challenge-pack/`. `make eval` or `python -m scripts.evaluate_samples` regenerates the private evaluation. The public repo retains the [aggregate report](data/eval_report.json) and [split manifest](data/split_manifest.json).
- Follow the [deployment checklist](docs/DEPLOYMENT.md) for hosted checks and authorized fresh-sandbox testing. The pilot uses web simulator messages. WhatsApp, SMS and voice are outside the deployed channel scope. A confirmed reschedule and a verified delivery are separate measures.
