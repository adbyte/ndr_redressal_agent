# Connection ownership

| Service | Configuration | Verification |
|---|---|---|
| GitHub | adbyte/ndr_redressal_agent, branch main | Public repository metadata and CI |
| Vercel | API_ORIGIN at build time | Same-origin /health/ready and /api/preview |
| Vercel FastAPI | Backend project, INPROCESS_WORKERS=false | Backend readiness and logs |
| Supabase | Session pooler DATABASE_URL, Vault, Cron, pg_net | Migration, scheduler lock and latest successful HTTP response |
| Operator | OPS_API_TOKEN via X-Ops-Token | Reject anonymous requests and verify authorized console |
| Worker | Separate SCHEDULER_TOKEN in Vault and Vercel backend | Bearer POST to backend only |
| Sandbox | TMS_API_KEY for polling and controlled demo, separate evaluator keys | Verified action timeline |
| Encryption | Stable APP_ENCRYPTION_KEY in backend secret store | Read an encrypted message after restart |
| Gemini | Optional server-only GEMINI_API_KEY and GEMINI_MODEL | Use synthetic prompts only after data-processing approval |

Default LLM_PROVIDER is deterministic. No external messaging provider is required.
Use the [deployment sequence](DEPLOYMENT.md). Never store real credentials here.
