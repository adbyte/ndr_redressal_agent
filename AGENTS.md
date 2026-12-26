# NDR development

Use the ndr-project-maintainer skill in .agents/skills for changes to this pilot.
Read docs/PROJECT_CONTEXT.md and the complete docs/MASTER_SPEC.md first. Follow
frontend/AGENTS.md for Next.js changes. Preserve exact evaluator paths and response
fields. The competition requires a solo build and an honest AI usage log.

Keep local secrets, live responses and customer records outside Git. Use mocked
clients by default. Live smoke runs require explicit sandbox authorization and fresh
shipments. Never submit competition links for the user.

After each change, record the outcome, affected behavior, tests and remaining risks
in docs/DEVELOPMENT_LOG.md. Refresh project context, API reference, AI usage and
release evidence where relevant. Run the skill's release checks before deployment.
