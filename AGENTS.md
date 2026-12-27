# NDR development

Use the ndr-project-maintainer skill in .agents/skills for changes to this pilot.
Read ARCHITECTURE.md, docs/discovery.md and docs/API_REFERENCE.md. If present,
also read .private-docs/PROJECT_CONTEXT.md and .private-docs/MASTER_SPEC.md.
Follow frontend/AGENTS.md for Next.js changes. Preserve evaluator paths and
response fields. The competition requires a solo build and an honest AI usage log.

Keep local secrets, live responses and customer records outside Git. Use mocked
clients by default. Live smoke runs require explicit sandbox authorization and fresh
shipments. Never submit competition links for the user.

After each change, record the outcome, affected behavior, tests and remaining risks
in the relevant public deliverable. Keep detailed internal notes in
.private-docs/DEVELOPMENT_LOG.md. Refresh API reference, AI usage and release
evidence as needed. Run the skill's release checks before deployment.
