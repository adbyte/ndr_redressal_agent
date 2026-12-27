---
name: ndr-project-maintainer
description: Maintain the Dellivery NDR recovery application, evaluator API, TMS workflows, operator console, release documentation and deployment checks. Use for changes or audits in this repository.
---

# NDR maintenance

1. Read AGENTS.md, ARCHITECTURE.md, docs/discovery.md and docs/TEST_REPORT.md.
   Review .private-docs/PROJECT_CONTEXT.md and .private-docs/MASTER_SPEC.md if
   present. Check git status and preserve unrelated edits.
2. Trace the request from the Next.js view to the FastAPI handler, policy checks,
   encrypted state, action ledger and timeline. Inspect existing tests before editing.
3. Reproduce defects with synthetic inputs. Preserve STOP suppression, human control,
   tenant boundaries and durable idempotency. Never substitute real customer data.
4. Update backend/scripts/api_contract.txt for changed behavior. From backend, run
   `python -m scripts.api_reference` then `python -m scripts.api_reference --check`.
5. From the repository root run `python .agents/skills/ndr-project-maintainer/scripts/verify_release.py`
   using the backend environment. Verify actual provider status separately as described
   in docs/DEPLOYMENT.md. Local checks do not prove live readiness.
6. Record changed behavior, tests, limitations, AI assistance, schema changes and
   rollback steps in the relevant public deliverables. Keep the walkthrough current.
   Report blocked external checks separately from failures.
