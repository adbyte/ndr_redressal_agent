# Development log

## 21–22 December 2026

Git history records initial setup and the local infrastructure scaffold. The working
tree then contained substantial uncommitted backend, frontend and test work.
Earlier implementation dates cannot be reliably reconstructed from the working tree.

## 24 December 2026

- Audited assignment requirements and tested the pre-existing application. Baseline
  was 72 backend and six frontend tests. Verified repository creation after unlock.
- Added evaluator key conflict checks, validation redaction, safer route logging and
  regression tests. Public evaluator wire shapes remain unchanged.
- Added an isolated timeout replay at login, Vercel rewrites, Render configuration,
  authenticated scheduled jobs, reminder row claiming and PostgreSQL CI coverage.
- Extended live smoke to all scripted scenarios. Corrected the Hindi pincode and
  isolated synthetic identities after reproducing STOP suppression in the next demo.
- Added brand-specific tone and policy controls, a generated API inventory, deployment
  probe, docs, CI drift check and project skill. No new database revision was needed.
- See TEST_REPORT.md for evidence. Provider provisioning and hosted acceptance remain open.

For each future change record date, rationale, touched behavior, test evidence, data
migration or rollback implications and the next unresolved risk.

## Supabase setup

- Connected to the new Supabase project in AWS eu-west-1 through its session
  pooler. Replaced the duplicate local database settings with one psycopg URI
  requiring TLS. Applied and verified all four Alembic revisions on the empty
  database. PostgreSQL state is ready for the Vercel backend setup.

## Local verification and repository cleanup

- Removed the Dockerfiles, container ignore files, Compose manifest and Render
  blueprint. Local development uses Uvicorn and Next.js directly. The cloud
  deployment guide and scheduler origin check now target Vercel and Supabase.
- Checked the local API against the migrated Supabase database. Readiness,
  operator authentication and the isolated public replay passed.
- Added Windows start and stop batch files for the local API and web console.
  The launcher waits for readiness and tracks its own processes for shutdown.

## Address chat and demo walkthrough

- Recognize PIN code and postal code labels, retain address fields that follow
  a PIN, and request fresh confirmation when collected details change. Keep
  serviceability checks and timeline verification in the action workflow.
- Keep address-issue conversations and pending address updates off Gemini
  alongside the message-level address guard. The local stack still defaults to
  deterministic interpretation.
- Use isolated synthetic contact identities in both interactive and scripted Demo
  Lab creation. Document the interactive walkthrough separately from scripted
  scenario replays.

## Polished multilingual inbox and Gemini interpretation

- Added a persistent four-language demo inbox. It prepares fresh sandbox
  failures and saves opening messages without submitting customer turns.
- Updated localized greetings, follow-up questions and confirmation copy.
  Check PIN serviceability before asking the customer to confirm the address.
- Enabled Gemini in the local environment for eligible conversational turns.
  The structured response can propose a revised slot. The workflow requires
  confirmation of that revised slot before attempting a write.
- Verified the configured Gemini model on a synthetic Hinglish correction and
  verified four active demo chats with saved openings in Supabase.

## Sidebar and release review

- Removed the sidebar safety copy and its unused styles. Navigation and sign-out
  remain in the sidebar.
- Updated the audit against mandatory and optional assignment outcomes using the
  current local, Supabase and sandbox evidence.
- Corrected rescue counting across the overview, breakdowns, queue and costs.
  A completed action awaits delivery. Polls rotate through three candidate AWBs
  and record delivery.verified only for matching delivered TMS snapshots.
