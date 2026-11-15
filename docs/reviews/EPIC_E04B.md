# Epic E04b — Statements, period close and opening balances

| Field | Value |
|---|---|
| Epic | E04b — reporting layer over the accounting core (`FIN-01`/`FIN-02` reporting side) |
| Phase | P1 — platform foundation |
| Date | 14 November 2026 |
| Status | **IMPLEMENTED — awaiting review** (not `PRODUCTION_READY`; the statement skeleton is unverified) |
| Evidence | `evidence/finance/` — `reporting_invariants.txt`, `reporting_negative_controls.txt`, `integration_statements_and_close.txt`, `pytest_accounting.txt` |
| Decisions | ADR-0004 (accounting core), ADR-0013 (localisation packs), ADR-0006 (R&D dimension), ADR-0009 (numbering) |
| Migrations | `0004_statements_and_close` (applies `backend/sql/60_finance_reporting.sql`) |

---

## 1. What was completed

| Area | Artefact | What it makes true |
|---|---|---|
| Statement sections | `fin.statement_section` | A statement is built from tenant-owned sections — caption, statement, side, order. **No account number, caption, rate or form number is hard-coded** |
| Account mapping | `fin.account_mapping` + `fin.assert_mapping_valid` | One section per account, and the database refuses a mapping that crosses tenants, crosses statements (revenue into assets) or targets a computed line |
| Section immutability | `fin.guard_section` | A section that accounts already report into cannot change statement or role — balances cannot be moved between statements by editing a caption |
| Profit and loss | `reporting.build_statement` / `reporting.profit_and_loss` | Income − expense per section, with a **refusal** (`FIN-MAPPING-INCOMPLETE`) while any account with a balance is unmapped |
| Balance sheet | `reporting.balance_sheet` | The accounting equation is checked (`FIN-STATEMENT-UNBALANCED`) and the unclosed period result is presented once, as a computed line |
| Period close | `fin.close_run` + `fin.close_step`, `reporting.run_close` | A close is a **recorded four-step checklist**; the period locks only if every step passes, in the same transaction |
| Closing entries | `reporting.post_closing_entries` | Every profit-and-loss balance is zeroed into a mapped retained-earnings account by one posted entry; idempotent per date |
| Opening balances | `fin.import_batch` + `fin.import_row`, `reporting.stage_import`/`post_import` | Balances arrive as a staged, validated batch that posts **through the ordinary engine**; a rejected batch is recorded, not discarded |
| API | 13 new routes under `/api/v1/finance` | sections, mappings (set/clear), P&L, balance sheet, close run, closing entry, import stage/list/post |
| Contract | 11 new `FIN-*` codes | each mapped to a 4xx problem document and drift-tested against the DDL |

## 2. What is working

* `POST /finance/sections/bootstrap` installs a 12-line skeleton idempotently; a tenant may add
  its own sections with `POST /finance/sections`.
* `PUT /finance/mappings` maps an account; `DELETE /finance/mappings/{code}` un-maps it. A wrong
  mapping can always be fixed — mapping is configuration, not history.
* `GET /finance/statements/profit-and-loss?start&end` returns sections, per-account amounts and
  the net result; `GET /finance/statements/balance-sheet?as_of` returns the balance sheet and
  refuses to render if it does not balance.
* Both refuse with `409 FIN-MAPPING-INCOMPLETE` naming the unmapped accounts, rather than
  silently omitting them.
* `POST /finance/periods/{id}/close-run` records `PERIOD_OPEN`, `NO_DRAFT_ENTRIES`,
  `ALL_BALANCES_MAPPED`, `LEDGER_BALANCED`, then closes the period. A refused run returns
  `status: FAILED` **and leaves the period open**.
* `POST /finance/closing-entries` moves the result to retained earnings; afterwards the P&L is
  empty, the balance sheet balances without the computed line, and a replay returns the same
  entry instead of closing twice.
* `POST /finance/imports/opening` stages and validates; `POST /finance/imports/{id}/post` posts
  one `OPENING` journal through the same engine as everything else, and a second post is refused.
* An AI actor may stage opening balances (drafting) but may not post them, define sections, map
  accounts, close a period or post closing entries — `403 AUTH-AI-DENIED`.

## 3. Tests passed and failed

| Suite | Result |
|---|---|
| Full suite on PostgreSQL 16.2 | **246 passed, 0 failed** |
| Unit + API without a database | **197 passed, 49 skipped** |
| Statements/close integration on PostgreSQL 16.2 as `app_rw` | **19 passed** |
| Reporting invariants on a real engine (PostgreSQL 18.6, PGlite) | **39 assertions, all passed** |
| Reporting negative controls | **12 assertions, all passed** |
| Accounting unit + API + drift | **111 passed** |
| `ruff check`, `ruff format --check` | clean (60 files) |
| `mypy --strict` | clean (37 source files) |

Three defects were found by these tests during the epic, not after it:

* the balance sheet presented the unclosed result on the wrong side until the closing-entry
  direction was asserted end-to-end (`FIN-ENTRY-UNBALANCED` in a test, not in production);
* the import trigger read `OLD.status` on `INSERT`, which aborted every batch staging;
* a cross-tenant section reference was refused as `FIN-SECTION-UNKNOWN` rather than
  `FIN-SECTION-TYPE-MISMATCH` — RLS hides the row before the trigger can judge it, which is the
  better refusal and is now the asserted behaviour.

## 4. Known defects and risks

| # | Item | Severity | Position |
|---:|---|---|---|
| D-17 | **The statement skeleton is a structure, not a statutory format** | **High (statutory)** | Generic IFRS-aligned captions, unverified. A named Bangladesh accountant must approve sections **and** the account mapping before any statement is issued to a bank, tax authority or auditor |
| D-18 | No cash-flow statement, statement of changes in equity, or notes/schedules | High | These need a mapping model richer than "account → section" and belong to E04c |
| D-19 | Closing is cumulative, not fiscal-year scoped | **High** | `post_closing_entries` zeroes *all* P&L movement up to `as_of`. Without a fiscal-year definition it can close mid-year and reset the P&L. Mitigated by idempotency, an audit record and a required open period — but the fiscal-calendar decision (owner) is what fixes it properly |
| D-20 | No period re-open | Medium | By design: reopening is a new period, not an edit. A mistaken close currently needs a supervised database intervention, which is documented rather than automated |
| D-21 | Imports are opening balances only, JSON rows only | Medium | No history/trial-balance import, no CSV, 2 000-row cap, batch-level failure detail rather than per-row errors |
| D-22 | Statements are single-currency (functional BDT) | Medium | No reporting-currency translation; foreign-currency entries are translated at posting time only |
| D-23 | `total_debit`/`total_credit` on a P&L are scope totals | Low (contract clarity) | They do not balance on a P&L (the contra accounts are on the balance sheet). Documented in the tests; renaming belongs to a contract review |
| D-24 | Close checklist is four checks | Medium | Accrual review, cut-off, provisions and revaluation are not modelled — they need the operational modules and a reviewer's definition of "closed" |
| R-3 | Section ordering is tenant-defined numbers | Accepted | Sort order 0–9999; a proper statement designer belongs to the reporting epic |

## 5. What remains

1. **Localisation validation (external, blocking):** approve sections and the account mapping
   with a named Bangladesh firm — the same gate as D-8, now with a concrete artefact to review.
2. **E04c — richer reporting (2–3 weeks):** cash-flow, equity statement, notes/schedules,
   comparative periods, drill-down from a statement line to the underlying entries.
3. **Then the first operational module** (`FIN-05` receivables / `INV-14` sales): the first place
   a real invoice becomes a journal, and the first place these statements get tested with volume.
4. **E02b** (MFA, reset, invitations) remains blocked on the email-provider decision.

## 6. Decisions requiring owner approval

1. **Validate the skeleton and the mapping (blocking).** The 12 default sections and each
   account mapping need an accountant's signature before a statement leaves the building.
2. **Fiscal year definition (blocking for D-19).** Closing entries must land on the tenant's
   year end. The code takes a date and assumes nothing; the calendar has to be decided and, if
   it is the July–June year, stated as the validated default rather than left to convention.
3. **Period re-open policy.** Current behaviour: never. Options are a supervised reopen with
   its own audit record, or "open a new period and reverse" (current). This is a control
   decision, not a technical one.
4. **Statement captions.** Approve the generic IFRS-style captions as the starting point, or
   supply the firm's preferred wording for the localisation pack.
5. **Import scope.** Whether opening balances are enough for the pilot, or whether trial-balance
   history (with its own cut-off rules) must be importable before go-live.

## 7. Estimated remaining cost and effort

| Item | Effort | Cost at plan rate |
|---|---|---|
| E04c — cash-flow, equity statement, notes, comparatives | 2–3 weeks | ≈ $15k |
| Localisation validation of sections and mapping (external) | 1 week of their time + 2 days of ours | ≈ $4k (to be quoted) |
| E02b — MFA, verification, reset, invitations | 1.5–2 weeks | ≈ $11k |
| Frontend shell (login, users, journal entry, statements) | 2–3 weeks | ≈ $14k |

E04b consumed roughly **1.5 person-weeks** (≈ $11k of the ≈ $15k budgeted for this slice).
The v1.0 plan (≈ $580k / 14 months) is unchanged, and **0 of 187 modules are
`PRODUCTION_READY`**.
