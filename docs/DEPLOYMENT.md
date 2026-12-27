# Deployment and release checklist

[Guest console](https://ndr-redressal-agent.vercel.app/demo) · [Frontend readiness](https://ndr-redressal-agent.vercel.app/health/ready) · [Backend readiness](https://backend-jet-three-49.vercel.app/health/ready)

## Deploy the pilot

1. Review and record the Git revision. Run the local release gate and confirm frontend and backend CI, including disposable PostgreSQL. Keep `.env.local`, `.private-docs/`, `data/raw/`, `.local-stack/` and database files out of the release.
2. In Supabase, keep app tables outside public Data API access. Enable Cron, `pg_net` and Vault. Apply Alembic with the TLS session pooler on port 5432. For the hosted API use the TLS transaction pooler on port 6543, with URL-encoded credentials and a `postgresql+psycopg://` URL. The API disables Psycopg prepared statements on that port.
3. Import the repository in Vercel twice. Use `backend` with FastAPI and `frontend` with Next.js. Keep the FastAPI entrypoint and dependencies in `backend/pyproject.toml`.
4. Add the variables below to Production and deploy both projects. Use the existing encryption key for a populated database. Set the frontend's API origin before building.
5. In Supabase Vault, set `ndr_api_origin` to the backend HTTPS origin and `ndr_scheduler_token` to the backend scheduler token. Run [deploy/schedule.sql](../deploy/schedule.sql) to enable the five-minute `ndr-worker`.

| Project | Variables |
|---|---|
| Backend credentials | `DATABASE_URL`, `APP_ENCRYPTION_KEY`, `OPS_API_TOKEN`, `TMS_API_KEY`, `SCHEDULER_TOKEN`. Optional `GEMINI_API_KEY` if the model is enabled. |
| Backend policy | `APP_ENV=sandbox`, `EVALUATOR_ENABLED=true` for the authorized challenge deployment, `INPROCESS_WORKERS=false`, and `FRONTEND_ORIGIN` set to the Next.js HTTPS origin. Optional `LLM_PROVIDER`, `GEMINI_MODEL`, `BRAND_POLICIES` and cost inputs. |
| Frontend | Server-side `API_ORIGIN` set to the FastAPI HTTPS origin. The browser uses same-origin paths. |

## Before sharing or rehearsing

- [ ] Record the public URL, Git SHA, Vercel deployment IDs, check time and observed latency. Direct CLI deployments can differ from GitHub. Compare the revision before a Git-triggered deploy.
- [ ] Run `python -m scripts.check_deployment https://ndr-redressal-agent.vercel.app` from `backend/`. In a fresh browser, open the guest queue, conversation, ledger and timeline. Confirm the operator API returns 401 without a token.
- [ ] In a protected operator tab, inspect queue age and sorting, one conversation, brand Settings, TMS health and the last successful sync.
- [ ] Check two Cron runs five minutes apart. Verify HTTP 200 and worker status `ok` in `net._http_response`. Cron enqueue success alone does not prove ingestion. Confirm one automatic simulator reminder through its audit event.
- [ ] If authorized, create a fresh sandbox shipment and exercise both evaluator routes. Confirm the exact simulated customer proposal, then verify the independent TMS projection. Rehearse the guest fixture fallback in case sandbox creation is unavailable.
- [ ] Check both public links after an idle period and with the local PC off. Monitor service quotas and availability for the required live-link window.

## Diagnose and roll back

| Symptom | Check first |
|---|---|
| Frontend opens, preview or health route returns 404 | Confirm `API_ORIGIN` and redeploy the frontend. Local Next.js dev proxies to port 8000 by default. |
| Vercel shows Ready, but backend requests return 500 | Inspect function logs and make sure the runtime dependencies are packaged. |
| Readiness reports database failure | Check database health, TLS, pooler mode, credentials and Alembic revision. Avoid the session pooler for hosted request traffic. |
| Worker shows stale sync or timeouts | Check `net._http_response`, Vault origin and token, and TMS rate limits. Investigate when no tick succeeds for 15 minutes. |
| Practice room expires | Start another local practice room. For a hosted walkthrough use the stateless guest replay or a persisted sandbox conversation. |

Unschedule the worker using the comment in [schedule.sql](../deploy/schedule.sql), disable the evaluator flag if needed and reconcile outstanding actions before replaying any write. Revert frontend and backend to compatible revisions. Restore a database backup and matching encryption key only if required by an incompatible migration. Recheck readiness and pending actions before resuming the scheduler.
