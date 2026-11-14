# ADR-0013 — Country and industry packs: effective-dated, versioned, source-cited, review-gated

| Field | Value |
|---|---|
| Status | PROPOSED |
| Date | 14 November 2026 |
| Related | `docs/localization/BANGLADESH.md`, ADR-0004 |

## Context

The specification forbids inventing statutory rates, requires every statutory value to be effective-dated and source-cited, marked `UNVERIFIED` until a qualified professional reviews it, and requires statutory output to be **blocked** when a required rule is unverified or expired. Bangladesh is the first pack.

## Decision

1. **A country pack is data plus, at most, thin process variants.** Directory `localization/<country>/` contains: rule tables (YAML/JSON with `effective_from`, `effective_to`, `source`, `verified_by`, `verified_on`, `status`), COA template, tax codes, document templates/print formats (Mushak forms etc.), statutory report definitions, calendar/holiday data, and an optional module of process variants. No country logic is hardcoded in core modules; a core module asks the *engine* for a rule.
2. **Rule lifecycle is a state machine:** `UNVERIFIED → UNDER_REVIEW → VERIFIED → SUPERSEDED → EXPIRED`, with reviewer identity, review date, source citation (gazette/SRO/act section) and a link to the reviewed document in the repository. Only `VERIFIED` and currently-effective rules may be used in a statutory output.
3. **Output blocking is enforced at the report/export boundary**, not by warning: generating a VAT return, a withholding certificate or a payroll statutory register fails with a specific error listing every unverified or expired rule it would depend on. Soft-blocking is not sufficient.
4. **Versioning and dating:** every rule set has a semantic version; each rule set changes on a new fiscal year via a new pack version; the transaction's document date selects the rule version (never "today's" rules for a backdated document).
5. **Every pack ships with a test pack**: worked examples with independently computed expected results (accountant-prepared), one golden file per statutory output, and a "no unverified rule is reachable" test.
6. **Industry packs follow the same discipline at the process level** and must pass a conformance suite plus a reference-customer scenario before release (spec §26 P10).

## Consequences

- Statutory correctness becomes a data-maintenance process with an auditable trail, which is what a tax authority expects and what the owner asked for.
- A pack can be updated for a Finance Act change without a product release — critical, because Bangladeshi rates change annually and sometimes mid-year.
- Cost: professional review is a recurring operating cost (budgeted in `docs/plan/BUDGET.md`), and the blocking behaviour will surface gaps loudly before a customer files. That is the intended behaviour.
