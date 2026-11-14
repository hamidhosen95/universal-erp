# ADR-0008 — AI governance: permission-scoped tools, no autonomous financial posting

| Field | Value |
|---|---|
| Status | PROPOSED — owner approval required (business risk decision) |
| Date | 14 November 2026 |
| Related | ADR-0002, ADR-0004, `docs/architecture/MULTI_TENANCY_AND_SECURITY.md` §7 |

## Context

The product will expose AI assistants (Finance, Procurement, Business). The owner's rules are absolute: AI must never autonomously post consequential financial transactions, never see data the user could not see, never fabricate statutory values, and every AI action must be logged with actor, tenant, model, prompt version, sources, output, cost and approval outcome.

## Decision

1. **The assistant is a client of the normal API.** It has no database credentials, no ORM access, no privileged service account. Every read and every write goes through the same permission-checked endpoints as the human UI, with the *user's* permissions (delegated token, never a service identity of its own).
2. **Tool permissions are explicit and enumerated.** Each AI capability declares the exact tool set it may call, e.g. the Finance Assistant may call `read_ledger`, `read_document`, `simulate_posting`, `draft_journal`, `explain_variance`; it may **not** call `post_journal`, `reverse_journal`, `close_period`, `submit_statutory_return` or `approve`.
3. **Consequential actions are structurally impossible for AI, not merely forbidden by prompt.** `posting`, `reversal`, `period close`, `payment release`, `master-data approval` and `statutory submission` endpoints require a human actor assertion (`actor_type = HUMAN`) that the AI token cannot produce. The check is in the authorisation layer, not the prompt.
4. **Three permitted AI action classes:**
   - **Advise** (read-only, always allowed): explain, summarise, reconcile-suggest, flag anomalies, forecast, answer questions with citations.
   - **Draft** (creates an unposted, clearly-labelled draft attributed to the assistant plus the requesting user, requires human submit): journal drafts, purchase requisition drafts, customer reply drafts, data-correction proposals.
   - **Execute-with-approval** (allowed only for non-financial, reversible operations): create a task, send a notification draft, file a document to a folder — with a confirmation step in the UI.
5. **Every interaction is recorded** in `ai_interaction` (tenant, user, assistant, model id + version, prompt template version, input hash, retrieved source ids, output, tool calls with arguments and results, token/cost, latency, approval outcome, human decision). This table is append-only and included in the tenant's data export.
6. **Retrieval is permission-filtered before inference**: chunks are filtered by tenant, company, document ACL and field-level rules; a relevance score is never used to bypass a permission check. A "permission leakage" evaluation suite (≥40 adversarial prompts: cross-tenant, cross-company, salary data, another user's draft) runs in CI against every assistant change.
7. **Provider independence:** a single `LLMClient` interface with adapters; prompts are versioned files under `prompts/` with an eval harness; no provider is hardcoded; model choice is per tenant and per capability, with a documented data-residency setting.
8. **Data residency:** tenants can set `ai_processing = local_only | approved_provider`; when `local_only`, requests route to a self-hosted model endpoint inside the deployment boundary. Enabling external processing for sensitive data is an owner approval gate (spec §11).
9. **No fabricated statutory values.** Prompts may retrieve only from the country pack's source-cited rules; an assistant may not state a rate that is not in a `VERIFIED` rule row, and the UI labels unverified values as `UNVERIFIED`.

## Consequences

- The AI layer is genuinely useful (drafting, explanation, reconciliation suggestions) while carrying no autonomous financial authority — satisfiable, auditable, and defensible to an auditor.
- Slightly slower AI-assisted workflows: a human submits what the AI drafted. This is the intended control.
- The eval harness and audit table are ~2–3 person-months and are P11 scope; the *authorisation rules* they test are P1 scope and must exist from the first line of identity code.
- Cost: AI usage metering per tenant is required for SaaS pricing (links to `PA-11`).
