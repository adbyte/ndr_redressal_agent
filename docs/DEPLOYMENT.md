# Same-day pilot release

Target topology only. Record verified URLs and the release SHA in TEST_REPORT.md after provisioning.

1. Use the public GitHub repository and a reviewed revision. Run the local gate and
   check both CI workflows, including the disposable PostgreSQL migration job.
2. Create a free Supabase project. Disable the public Data API for this database
   or isolate application tables from exposed schemas. Enable Cron, pg_net and Vault.
   Use the IPv4 transaction pooler URI on port 6543 for the hosted API. Use
   `postgresql+psycopg://`, URL-encode the password and require TLS with
   `sslmode=require`. Keep it server-side. Keep the session pooler on port 5432
   for local migrations. The hosted connection uses the Supabase pool directly
   and disables Psycopg prepared statements on the transaction port.
3. Import the repository into Vercel, root directory frontend, Next.js preset.
   Reserve the production hostname. Browser API requests use the frontend origin.
4. Import a second Vercel project using the backend directory and FastAPI preset.
   Keep the runtime dependencies and `app.main:app` entrypoint in `backend/pyproject.toml`.
   A Vercel build can finish without validating the app import. Check `/health/ready`
   on the production alias after each deployment.
   Set DATABASE_URL, TMS_API_KEY, APP_ENCRYPTION_KEY, OPS_API_TOKEN,
   SCHEDULER_TOKEN and FRONTEND_ORIGIN in the backend project. Use the existing
   encryption key for the migrated database. Set APP_ENV=sandbox,
   EVALUATOR_ENABLED=true and INPROCESS_WORKERS=false for the challenge pilot.
   Run Alembic separately before publishing each schema change.
5. Set API_ORIGIN in the frontend project to the Vercel backend HTTPS origin
   and redeploy the frontend. Allow public access to the landing page and exact
   evaluator endpoints. The public replay is separate from operator sign-in.
   Keep the operator token in the backend project.
6. In Supabase Vault add ndr_api_origin (backend Vercel origin without a trailing
   slash) and ndr_scheduler_token (backend SCHEDULER_TOKEN). Run deploy/schedule.sql.
   Verify two successful POST results five minutes apart in net._http_response.
   Cron job completion alone confirms enqueueing. Check response status and the
   console's last TMS sync timestamp. Investigate if no success for 15 minutes.
7. Run `python -m scripts.check_deployment https://YOUR-PRODUCTION-HOST` from backend.
   In incognito replay the timeout, then test authenticated queue, takeover, release,
   reminder and metrics. Confirm the evaluator flag by running both exact routes
   on a fresh test AWB using a sandbox key. Verify the TMS timeline independently.
   Repeat after an idle interval and with the development PC offline.
8. Before submission record the public URL, Git SHA, UTC check time and observed
   latency. Recheck availability through 31 January 2027. Track free quotas and
   cold starts. No uptime guarantee is assumed.

Use a persisted sandbox conversation for the hosted walkthrough. Practice rooms live
in a single process and can disappear on restart or when another function instance
handles the request. The public timeout preview is an isolated replay. Confirm new
sandbox shipment creation before relying on it for the walkthrough.

## Rollback

Unschedule ndr-worker using the SQL comment in deploy/schedule.sql. Disable the
evaluator flag and stop new writes. Record outstanding action IDs and reconcile
before retrying. Revert frontend and backend to the previous compatible deployment.
For incompatible schema changes restore a pre-release database backup with its
matching encryption key. Recheck health and pending actions before resuming jobs.
