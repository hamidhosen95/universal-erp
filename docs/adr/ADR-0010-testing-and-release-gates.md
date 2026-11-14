# ADR-0010 — Test strategy, accounting invariants and non-negotiable release gates

| Field | Value |
|---|---|
| Status | PROPOSED |
| Date | 14 November 2026 |
| Related | `docs/qa/TEST_STRATEGY.md`, ADR-0004 |

## Context

The owner's rules are explicit: "provide actual test evidence, not claims", "never describe incomplete features as production-ready", "never deploy without passing acceptance gates". In an agent-led delivery model this must be mechanical, because an agent can otherwise reason its way to an optimistic conclusion.

## Decision

1. **Test pyramid, all in CI:** unit (domain rules) → integration (module + real PostgreSQL, no mocks of the database) → contract (OpenAPI schema diff + event schema) → E2E (Playwright on the critical journeys) → data/invariant → performance → security (including cross-tenant) → migration (upgrade from the previous released version) → DR/restore.
2. **Invariant suite runs on every commit** and is the product's spine:
   - `SUM(debit) = SUM(credit)` per voucher, per book, per currency (also enforced by DB trigger — the test proves the trigger exists and fires);
   - no posting to a closed period;
   - subledger totals = control account balances for AP, AR, inventory, fixed assets, tax, payroll, projects;
   - inventory quantity and value reconcile to GL;
   - no document number gaps in `STRICT` sequences;
   - no orphan lines; every posted voucher has a source document;
   - no cross-tenant read/write;
   - reversals link to originals and preserve history;
   - duplicate API/webhook delivery produces one financial effect.
3. **Property-based tests** for valuation (random transaction streams must leave inventory value = GL balance to the paisa), FX rounding, tax rounding and sequence integrity.
4. **Golden-file tests** for every financial statement, tax return and payroll computation; expected outputs are prepared independently (accountant spreadsheet, reviewed and committed with a signature line).
5. **Evidence, not claims:** every phase gate requires a committed artefact under `evidence/<phase>/` containing the command run, the full output, the commit SHA and the date. A gate cannot be marked passed without it. This ADR is itself accompanied by `evidence/phase0/`.
6. **Release gates (all must pass, no override without written owner approval):** full CI green; invariant suite green; cross-tenant security suite green; migration up/down tested on a production-sized dataset; backup restore drill executed and timed; load test within published budgets; no open severity-1/2 defects; licence scan clean; accessibility check on changed screens; documentation and release notes updated; module status register updated.
7. **Definition of Done** per specification §33 is enforced by a PR template with a checklist; a story marked done without tests or evidence is reopened automatically by the CI gate that looks for matching test files.

## Consequences

- CI takes 20–35 minutes at maturity; accepted as the price of financial correctness.
- Some golden files will need regeneration when requirements change — each regeneration requires accounting review and is recorded in the ADR log.
- Agents get unambiguous feedback: a failing invariant is a hard stop, not a judgement call.
