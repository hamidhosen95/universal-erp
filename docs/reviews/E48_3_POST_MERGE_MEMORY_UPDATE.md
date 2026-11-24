# E48.3 post-merge note — fold into PROJECT_MEMORY.md

> This file is a staging note. `PROJECT_MEMORY.md` is the authoritative memory file and must be
> updated with the content below by the next session that holds the full file (it is too large to
> rewrite safely from a truncated read). After folding, delete this note.

## Status table (top of PROJECT_MEMORY.md) — updated values

| Field | Value |
|---|---|
| Last updated | **24 November 2026** |
| Current phase | P1 in progress. E01–E48(3) delivered; **PR #59 merged** (company-scoped procurement foundations: explicit company matching settings confirmed by a human against the exact policy version with no tenant fallback; company-owned purchase orders with immutable scope and same-company line accounts enforced in service and database; exact-company PO approval policies and requests; company-owned GR/IR control declarations with liability/ownership/balance guards; receipt-scope columns with exact parent equality; a company GR/IR posting gate; and the company-aware leg proof via `prc.gr_ir_expected_company`). Migrations 0035–0040 applied; company receipts remain blocked in service and database until accrual, release and reconciliation are company-scoped and verified. |
| Next phase | Continue E48: run the read-only `backend/tools/company_scope_preflight.py` against a production-equivalent database after migration 0040, retaining its JSON evidence (do not infer ownership or backfill without it); then company-period close consumers and company-scoped GR/IR release/catch-up/reconciliation, then remove the receipt guard. Then E49 (per-document-type company number series, ADR-0059) and E50 (mandatory maker-checker for every GR/IR write-off, restore and catch-up, ADR-0058). |
| Branch | `docs/post-e48-3-state` (this note); product work continues from merged `main` |
| ADRs | 59 (0001–0059) |
| Modules `PRODUCTION_READY` | 0 of 187 (unchanged) |

## Change-log row (append to §10)

| Date | Change | By |
|---|---|---|
| 24 Nov 2026 | E48.3 delivered (PR #59, reviewed and approved on the record): company-scoped procurement foundations — migrations 0035–0040, SQL 120–125. Company matching is explicit per-company with no tenant fallback and exact-version human confirmation; PO company ownership is immutable with same-company line accounts enforced in service and database; PO approval policies/requests are exact-company; company GR/IR declarations are company-owned liability accounts with balance/cross-company guards and a manual-posting block; receipt scope is carried and exactly matched but receipts stay blocked (`receipts_enabled: false`); the GR/IR leg proof resolves exact company scope and rejects legacy unscoped sources. All four CI jobs pass on the merge. Honest summary: a company can now be configured and read by company in procurement, but a company cannot receive goods yet. Filed follow-ups (non-blocking): the account rollup is not company-keyed so company balance reads scan journal rows (tech-debt item), mixed-scope tenants hit `ORG-ACCOUNT-COMPANY-CONFLICT` on legacy unscoped POs (runbook note), migration 0040's downgrade re-inlines the legacy leg-proof body, one redundant `session.refresh` in `_matching_setting_read`, and `declare_company` audit rows carry `entity_id=None`. Operational: a company tenant must set **and confirm** its matching policy before its first company bill can post. | CTO / architect agent |

## §1 epic list — add after the E48/finance-scope paragraph

**E48.3 — company-scoped procurement foundations:** the company scope that reached finance in
E48.2 has now reached procurement. A company's matching requirement is its own explicit
configuration — never inherited from the tenant — and it is inert until a human confirms the
**exact current version** of the policy; a change invalidates the confirmation and the resolver
fails closed with `ORG-COMPANY-CONFIG-INCOMPLETE`. A purchase order can name one company, the
ownership is immutable once written, and every line account must belong to that same company —
enforced in the service and again by a database trigger, with a negative-control test doing the
direct-SQL attack the trigger refuses. PO approval policies and requests resolve their exact
company scope, and a company request must name the same company as its subject. A company may
declare its own GR/IR account: an active postable LIABILITY of that exact company, never the
supplier control account, never re-pointed or withdrawn while it holds a balance, and manual
company journals into it are blocked at the `journal_entry` trigger. Receipts carry the order's
company and exactly match their parent and correction chains — but **a company cannot receive
goods yet**: both the service and the database refuse company receipts until the accrual,
release and reconciliation consumers are company-scoped, and every company response says
`receipts_enabled: false` out loud. The posting-time leg proof now branches: a company journal
proves against `prc.gr_ir_expected_company` over exact-company sources only, so a legacy
unscoped receipt is not a source in a company's books — tested — while the tenant path keeps its
historical semantics unchanged. What it does **not** do: no company receipt accrual journal, no
company-scoped write-off/restore/catch-up, no ADR-0058 maker-checker lifecycle on company
releases, no company-period close consumers, and no removal of the receipt guard.

## Open defect/tech-debt candidates (file with numbers when adopted)

1. `fin.account_rollup` is not company-keyed; company balance reads therefore scan exact
   company journal rows directly. Correct and honest today, but it is the reads-all-history
   shape E31/E32 fixed for drill-down — key the projection by company when company books grow.
2. Runbook: mixed-scope tenants ordering on company-owned accounts through legacy unscoped POs
   now receive `ORG-ACCOUNT-COMPANY-CONFLICT` (exact-equality, by design).
