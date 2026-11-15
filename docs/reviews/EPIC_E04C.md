# Epic E04c — Equity, cash flow, comparatives and drill-down

| Field | Value |
|---|---|
| Epic | E04c — richer reporting over the accounting core (`FIN-01`/`FIN-02` reporting side) |
| Phase | P1 — platform foundation |
| Date | 14 November 2026 |
| Status | **IMPLEMENTED — awaiting review** (not `PRODUCTION_READY`; the statement skeleton and every cash-flow classification remain unverified by an accountant) |
| Evidence | `evidence/finance/` — `analytics_invariants.txt`, `analytics_negative_controls.txt`, `integration_analytics_and_drilldown.txt`, `migration_0005.txt`, `pytest_accounting.txt` |
| Decisions | ADR-0004 (accounting core), ADR-0013 (localisation packs), ADR-0006 (R&D dimension), ADR-0009 (numbering), ADR-0008 (AI drafts only) |
| Migrations | `0005_analytics` (applies `backend/sql/70_finance_analytics.sql`; the three columns also live in the base DDL) |

---

## 1. What was completed

| Area | Artefact | What it makes true |
|---|---|---|
| Cash is a fact | `fin.account.is_cash` + `account_cash_chk` | An account is cash only because a human said so, and only an **asset** can be. Nothing infers it from a name, a code or a range |
| Cash-flow classification | `fin.statement_section.cashflow_category` + `section_cashflow_chk` / `section_cashflow_statement_chk` | OPERATING / INVESTING / FINANCING, on balance-sheet sections only, tenant-owned and changeable (`POST /finance/sections/{code}/cashflow-category`) |
| Scoped closing | `fin.journal_entry.closes_period_id` + `entry_closing_target_chk` + `closing_entry_one_per_period` | A closing entry names the period it closes, the period is the range it clears, and one period has one live closing entry. **This is the fix for defect D-19** |
| Statement of changes in equity | `reporting.build_equity_statement` / `equity_statement`, `GET /finance/statements/equity` | Each equity account rolls forward (opening → movement → closing) and the change ties to the result for the period. Two independent groupings — account type and section — must agree, or the statement is **withheld** (`FIN-EQUITY-UNRECONCILED`) |
| Cash-flow statement | `reporting.build_cash_flow_statement` / `cash_flow_statement`, `GET /finance/statements/cash-flow` | Indirect method: result for the period plus the working-capital/investing/financing effect of every non-cash balance-sheet section, reconciled against the movement on the cash accounts. An unclassified section **blocks** the statement (`FIN-CASHFLOW-UNCLASSIFIED`) instead of being swept into operating |
| Comparatives | `prior_start`/`prior_end` on P&L, `prior_as_of` on the balance sheet, `prior` on `build_statement` | A second column from the same engine, over the union of both periods' lines — a line that only moved last period still appears, with zero this period |
| Drill-down | `reporting.account_ledger`, `GET /finance/accounts/{code}/ledger` | Every reported amount is one call away from the posted lines: entry number, date, description, source type, debit/credit in original and base currency, R&D project, memo, plus opening/closing balance |
| Guard rails | 5 new `FIN-*` codes | `FIN-EQUITY-UNRECONCILED`, `FIN-CASHFLOW-UNCLASSIFIED`, `FIN-CASHFLOW-NO-CASH-ACCOUNTS`, `FIN-CASHFLOW-UNRECONCILED`, `FIN-CASH-ACCOUNT-INVALID` |
| API | 5 new routes (32 finance routes total) | equity, cash flow, ledger, section classification, cash flag |
| Indexes | `entry_status_date_idx`, `line_account_entry_idx`, `closing_entry_one_per_period` | Ranged aggregation and the drill-down scan are indexed; the closing rule is enforced by the database, not by a service check |

## 2. What is working

* `POST /finance/accounts/{code}/cash-flag` marks an asset account as cash; the ledger then has
  exactly one definition of "cash" for every statement. A liability is refused
  (`422 FIN-CASH-ACCOUNT-INVALID`), and the database refuses it too (`account_cash_chk`).
* `POST /finance/sections/{code}/cashflow-category` reclassifies a balance-sheet section. The
  classification changes **presentation only** — the cash-flow statement reconciles to the cash
  movement under either classification, which is what makes it safe to let a tenant choose.
* `GET /finance/statements/cash-flow?start&end` returns `result_for_period`, the operating,
  investing and financing lines, the three subtotals, `net_cash_flow`, `cash_movement`,
  `reconciled: true` and the list of accounts it treated as cash.
* `GET /finance/statements/equity?start&end` returns per-account opening/movement/closing, the
  totals, the result for the period, the unclosed result at both ends of the range, and
  `reconciled: true`. Before a closing entry the result shows as unclosed; after it, retained
  earnings carries it and the result for the period is `0` — the same period, read two ways.
* `POST /finance/closing-entries` now takes `{"period_id": ...}`. The entry is dated the period
  end, clears only that period's profit-and-loss movement, and names the period in
  `closes_period_id`. A replay returns the same entry; a second, different closing entry for the
  same period is refused by a unique index.
* `GET /finance/statements/profit-and-loss?...&prior_start=&prior_end=` and
  `GET /finance/statements/balance-sheet?prior_as_of=` return `prior_amount` / `prior_total` /
  `prior_net_result` beside the current figures. Both columns are validated: a prior period with
  an unmapped balance refuses just as loudly as the current one.
* `GET /finance/accounts/{code}/ledger?start&end` returns the posted lines behind an account,
  with the entries that produced them, and an opening/closing balance that equals the statement
  line (asserted in the integration suite).
* An AI actor cannot classify a section or flag an account as cash (`403 AUTH-AI-DENIED`):
  classification is a human decision about tenant data.

## 3. Tests passed and failed

| Suite | Result |
|---|---|
| Full suite on PostgreSQL 16.2 | **276 passed, 0 failed** |
| Unit + API without a database | **216 passed, 60 skipped** |
| Analytics integration on PostgreSQL 16.2 as `app_rw` | **11 passed** |
| All integration suites (`tests/integration`) | **60 passed** (23 core + 19 statements/close + 11 analytics + 7 platform flows) |
| New analytic arithmetic, database-free (`tests/unit/test_analytics_maths.py`) | **11 passed** |
| Analytics invariants on a real engine (PostgreSQL 18.6, PGlite) | **18 assertions, all passed** |
| Analytics negative controls | **19 assertions, all passed** |
| Reporting invariants / negative controls (regression) | 38 / 11 assertions, all passed |
| Migration chain on an empty database (`alembic upgrade head`) | **0001 → 0005**, three columns and three indexes present |
| `ruff check`, `ruff format --check` | clean (63 files) |
| `mypy --strict` | clean (37 source files) |

Five negative controls prove the new guards are load-bearing; each disables one guard inside a
rolled-back transaction, shows the forbidden state becomes reachable, and shows it is refused
again afterwards (`evidence/finance/analytics_negative_controls.txt`):

| Control | Guard removed | What becomes possible |
|---|---|---|
| A | `account_cash_chk` | A payable is flagged as cash, so the cash-flow statement reconciles against a liability |
| B | `section_cashflow_chk` | A section stores a category the statement does not understand |
| C | `section_cashflow_statement_chk` | A profit-and-loss section joins the cash-flow reconciliation instead of the result |
| D | `closing_entry_one_per_period` | One period closes twice (two live closing entries) |
| E | `entry_closing_target_chk` | A closing entry loses its period — defect D-19 returns |

Three things were found by these tests during the epic:

* the first comparative merge dropped the balance sheet's computed result line, because a
  computed section has no lines to sum — the total now comes from the statement, not the list;
* `post_closing_entries` dated the entry at the caller's date, so a P&L report that stopped
  mid-period still showed "closed" figures; the entry now lands on the period end, and the
  integration test asserts both readings;
* a liability could be flagged as cash in the service layer before the flag was constrained in
  the database; the constraint and the API check now both exist, and control A shows which one
  does the work.

## 4. Known defects and risks

| # | Item | Severity | Position |
|---:|---|---|---|
| D-17 | **The statement skeleton is a structure, not a statutory format** | **High (statutory)** | Unchanged and now larger: the bootstrap also assigns default cash-flow categories. Every default — sections, mappings, categories — is unverified |
| D-18 | ~~No cash-flow / equity / notes~~ | Closed in part | Cash-flow and changes in equity now exist. **Notes and schedules do not**: there is no note model, no disclosure text, no cross-reference from a statement line to a note |
| D-19 | ~~Closing is cumulative, not fiscal-year scoped~~ | **Closed** | Closing is period-scoped, dated the period end, recorded on the entry, and unique per period. The fiscal-calendar decision is still needed to *define* the periods, but no closing can span two of them |
| D-25 | Cash-flow classification defaults are an accounting opinion | **High (statutory)** | `BS-ASSET-NONCURRENT → INVESTING`, `BS-LIABILITY-NONCURRENT → FINANCING` and so on are defensible but unverified. A tenant can change them; an accountant must |
| D-26 | The indirect statement has no interest/dividend/tax subtotals | Medium | The lines are the tenant's sections, not statutory captions: "finance costs" is not separated inside operating cash flow because that separation is a policy choice the localisation pack has to state |
| D-27 | Equity statement has no reserve/OCI components | Medium | Every equity account is a row; share capital, reserves, dividends and prior-period adjustments are **not distinguished**, because distinguishing them needs a component model (owner decision 2 below) |
| D-28 | Drill-down is a flat list, capped at 2 000 rows | Medium | No pagination, no grouping by entry, and `truncated: true` is the only signal that a range was larger than the cap |
| D-29 | Comparatives are caller-supplied dates | Low | There is no fiscal-year registry to derive "prior year" automatically, and no 4-column (current/prior/change/%) presentation — that is a rendering decision, and there is no frontend |
| D-30 | Notes, schedules and disclosure text are absent | High (statutory) | A complete set of financial statements includes notes. This epic was scoped to the four statements and the drill-down; notes are unbuilt and unestimated separately |
| D-22 | Statements remain single-currency (functional BDT) | Medium | Unchanged: base-currency amounts only, translated at posting time |
| D-23 | P&L scope totals | Low | Unchanged from E04b |

## 5. What remains

1. **Localisation validation (external, blocking).** The artefact to review grew by one page:
   sections, mappings **and the default cash-flow categories** all need a named Bangladesh
   firm's signature (D-17, D-25).
2. **Notes and schedules (D-30)** — a note model, disclosure text, and the cross-reference from
   a statement line to a note. This is the one part of the original E04c scope deliberately not
   built: it needs a validated statutory note list to be anything other than invented text.
3. **Fiscal year definition** — required now to make period creation and "prior year" automatic
   (D-29), and to keep the closing discipline honest across years.
4. **Frontend shell** — none of these statements has a screen; they are JSON.
5. **E02b** (MFA, reset, invitations) remains blocked on the email-provider decision.

## 6. Decisions requiring owner approval

1. **Cash-flow classification (new, blocking for the cash-flow statement).** Approve the default
   categories, or supply the firm's: is a long-term borrowing financing (current default) or is
   its interest operating? The statement reconciles either way; the presentation is the decision.
2. **Equity components.** Do we need share capital / reserves / dividends / prior-period
   adjustments as *distinct* rows (a component model), or is "one row per equity account" enough
   for the pilot? The current model is the latter and it is a real limitation (D-27).
3. **Prior-period adjustments.** Posting a correction to a prior period changes that period's
   result and its equity; nothing currently distinguishes a correction from ordinary trading.
   Policy needed before the first one happens.
4. **Drill-down exposure.** The ledger endpoint returns every line of an account, including
   entries from periods a user might not otherwise see. Should drill-down require an additional
   permission, or is `finance.entry.read` enough?
5. **Notes scope.** Confirm that notes/schedules (D-30) are a separate epic, so the E04 reporting
   slice can be closed.

Standing decisions still open from E04b: validate the skeleton and mapping (D-17), fiscal year
definition, period re-open policy, statement captions, import scope; and from E02: email
provider, chart shape, draft lifecycle, AI draft-only rule.

## 7. Estimated remaining cost and effort

| Item | Effort | Cost at plan rate |
|---|---|---|
| E04c — equity, cash flow, comparatives, drill-down **as built** | 1.5 weeks | ≈ $10k of the ≈ $15k budgeted |
| Notes and schedules (D-30) — the not-built remainder | 1–1.5 weeks | ≈ $6k |
| Localisation validation of sections, mappings **and categories** (external) | 1 week of their time + 2 days of ours | ≈ $4k (to be quoted) |
| E02b — MFA, verification, reset, invitations | 1.5–2 weeks | ≈ $11k |
| Frontend shell (login, users, journal entry, statements) | 2–3 weeks | ≈ $14k |

E04c consumed roughly **1.5 person-weeks** (≈ $10k). The reconciliation work paid for itself
twice: the cash-flow identity and the equity tie-out found the closing-date defect (D-19) that
three previous test suites had not. The v1.0 plan (≈ $580k / 14 months) is unchanged, and
**0 of 187 modules are `PRODUCTION_READY`**.
