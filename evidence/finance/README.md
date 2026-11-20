# Accounting evidence — epics E04 (ledger), E04b (statements, close, imports), E04c (equity, cash flow, drill-down), E04d (notes, schedules, package), E05 (parties, receivables, aging, reconciliation), E06 (payables, subledger parity), E07 (the approval kernel), E10 (the procure-to-pay month), E14 (the order-to-cash month), E15 (provenance), E16 (a year of closes), E17 (the period lock's edges), E18 (the package a client receives), E19 (two writers, one ledger), E20 (what a date means), E21 (the lock's second door), E22 (the report at a date) and E23 (what the close does not see)

Everything in this directory is **raw captured output**. Nothing is written by hand; each file
is the complete stdout of the command named in the table below, captured on 18 November 2026.

| File | Produced by | Engine | Result |
|---|---|---|---|
| `ledger_invariants.txt` | `node rls_finance.test.mjs` (`tools/run_platform_checks.sh`) | PostgreSQL **18.6** (PGlite, WASM) | **49 assertions, all PASS** |
| `ledger_negative_controls.txt` | `node rls_finance_control.test.mjs` | PostgreSQL **18.6** (PGlite, WASM) | **22 assertions** — each guard is proven load-bearing, including the period lock's two doors (epics E17 and E21) |
| `approval_gate_cost.txt` | `./tools/run_gate_checks.sh` (epic E38, ADR-0047) | PostgreSQL **16.2**, runtime role `app_rw` | **what the approval gate costs a posting**: 11 statements and ~8–9 ms p50 per posting against 9 and ~7.3–7.6 ms before it — two reads (the tenant's business day, then the policy), about 5 % of a ~7.5 ms posting; a refusal costs 3 statements and 2 ms and writes nothing. Three cells (no policy / a policy that does not apply / a policy at the amount) and the book afterwards: 2,200 entries, debits equal credits. **E39 later removed one of those two reads and the write path's read-back — a posting is now nine statements and the gate is one read when no policy exists; see `posting_at_scale.txt`** |
| `posting_at_scale.txt` | `./tools/run_write_checks.sh` (epic E39, ADR-0048) | PostgreSQL **16.2**, runtime role `app_rw` | **what a posting costs at production size**: nine statements, **p50 8.61 ms on a 300,808-entry book against 9.48 ms on a 2,808-entry one** — nothing in a posting grows with the book. With the deployed shape (two writers on 2 vCPU) the same book sustains **226 postings/s, p50 8.50 ms, p95 11.19 ms**, against the ≥ 200/s and p95 < 120 ms target; one writer reaches 133/s, so the target is a property of the process shape. Also the 29 shape pins (nine statements, no read-back of the entry, no calendar read without a policy, refusals write nothing) |
| `pytest_accounting.txt` | `pytest tests/unit/test_finance_contracts.py tests/unit/test_statement_maths.py tests/unit/test_analytics_maths.py tests/unit/test_notes_maths.py tests/api/test_finance_authorisation.py tests/api/test_finance_reporting_authorisation.py tests/unit/test_schema_model_drift.py tests/unit/test_package_checks.py tests/unit/test_clock.py tests/unit/test_aging_as_of_maths.py tests/api/test_aging_as_of_route.py tests/unit/test_close_steps.py` (the full list is the `pytest_accounting` stage of `tools/run_platform_checks.sh`) | none (no database) | **350 passed** — includes the dated-aging algebra and `?as_of=` route contract (epic E22) and the close's eight-step list and draft summary (epic E23) |
| `integration_accounting_core.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **23 passed** |
| `reporting_invariants.txt` | `node rls_reporting.test.mjs` | PostgreSQL **18.6** (PGlite) | **38 assertions, all PASS** |
| `reporting_negative_controls.txt` | `node rls_reporting_control.test.mjs` | PostgreSQL **18.6** (PGlite) | **12 assertions** — each reporting guard is proven load-bearing |
| `integration_statements_and_close.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **19 passed** |
| `analytics_invariants.txt` | `node rls_analytics.test.mjs` | PostgreSQL **18.6** (PGlite) | **18 assertions, all PASS** |
| `analytics_negative_controls.txt` | `node rls_analytics_control.test.mjs` | PostgreSQL **18.6** (PGlite) | **19 assertions** — each new guard is proven load-bearing |
| `integration_analytics_and_drilldown.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **11 passed** |
| `migration_0005.txt` | `alembic upgrade head` on an empty database | PostgreSQL **16.2** | **0001 → 0005**, three columns and three indexes |
| `notes_invariants.txt` | `node rls_notes.test.mjs` | PostgreSQL **18.6** (PGlite) | **23 assertions, all PASS** |
| `notes_negative_controls.txt` | `node rls_notes_control.test.mjs` | PostgreSQL **18.6** (PGlite) | **16 assertions** — each note guard is proven load-bearing |
| `integration_notes_and_package.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **17 passed** |
| `migration_0006.txt` | `alembic upgrade head` on an empty database | PostgreSQL **16.2** | **0001 → 0006**, notes tables RLS-forced, no `DELETE` on `fin.note` |
| `ar_invariants.txt` | `node rls_ar.test.mjs` | PostgreSQL **18.6** (PGlite) | **41 assertions, all PASS** — RLS on six tables, the invoice → receipt → credit-note flow, subledger = ledger at every step |
| `ar_negative_controls.txt` | `node rls_ar_control.test.mjs` | PostgreSQL **18.6** (PGlite) | **22 assertions, 5 controls** — each receivables guard is proven load-bearing |
| `integration_ar_documents.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **35 passed** |
| `migration_0007.txt` | `alembic upgrade head` on an empty database | PostgreSQL **16.2** | **0001 → 0007**, six tables RLS-forced, no `DELETE` on party/document/allocation, 10 guard triggers, downgrade refused |
| `approval_invariants.txt` | `node rls_approval.test.mjs` | PostgreSQL **18.6** (PGlite) | **33 assertions, all PASS** — RLS forced on both tables, no `DELETE`, the column-scoped decision grant, and the maker≠checker refusal with no service present |
| `approval_control.txt` | `node rls_approval_control.test.mjs` | PostgreSQL **18.6** (PGlite) | **20 assertions, all PASS** — the migration ships zero policies, `0` is a legal threshold, one threshold per action/currency/date, a retired policy keeps its row |
| `pytest_approval.txt` | `pytest tests/unit/test_approval_maths.py tests/api/test_approval_authorisation.py` | none (no database) | **37 passed** — threshold boundaries, effective dating, the four states, and the permission split (an approval is not a posting permission) |
| `integration_approval_flow.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **29 passed** — request → approve → pay, rejection leaving the bill untouched, a grown bill, the journal and period-close gates, and the audit rows |
| `integration_o2c_flow.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **13 passed** — one November of selling, walked whole against hand-computed figures (epic E14) |
| `integration_trace_flow.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **15 passed** — every source kind traced back to its document, and every break reported (epic E15) |
| `integration_year_close.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **12 passed** — twelve monthly closes plus the year beside them: the annual statement is 60,000 and not nil, retained earnings accumulates to 66,000 and **falls** in December, comparatives carry 6,000, and the trial balance still ties (epic E16, defect D-77) |
| `integration_period_boundaries.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **15 passed** — a year locked *before* its twelve transfers and still reaching E16's figures, the lock still refusing trading, the door's three near-misses, and the calendar's edges (epic E17, defect D-84) |
| `integration_package.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **8 passed** — the year-end package assembled after twelve closes: every schedule ties, the four statements agree with each other (`RESULT_TIES`, `SHEET_TIES`), a doctored set is withheld, and the same book before the closes says the same thing (epic E18, defect D-85) |
| `integration_concurrency.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw`, **six concurrent connections** | **8 passed** — four writers hand out entry numbers 1…40 with no gap and no duplicate, four writers declare one month and one wins, a posting racing the close is **refused** instead of landing around it (defect D-86), the lock is proven by a cancelled wait, idempotency holds under a race, two tenants keep their own sequence, and a run reports its steps in the checklist's order (defect D-87) |
| `integration_business_day.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw`, clock frozen at 2026-01-31T19:30Z | **10 passed** — one instant is 1 February in Dhaka and 31 January in London, a reversal with no date lands on the tenant's day, reports default to the tenant's day and say so, effective dating follows it, the GR/IR cut-off follows it, an unknown region cannot become a tenant, and instants stay UTC (epic E20, defect D-88) |
| `integration_locked_reversal.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **9 passed** — a reversal of a closed month is recorded and the month's figures do not move, a mark naming nothing (or a manual entry, a draft, or another entry's reversal) is refused, a reversal still cannot be *posted* into a locked month, and double reversal stays refused (epic E21, defect D-89) |
| `migration_0016.txt` | `alembic upgrade head` on an empty database, then `alembic downgrade -1` | PostgreSQL **16.2** | **0001 → 0016**, both trigger functions present, and a downgrade refused without an explicit decision (it would restore D-89) |
| `integration_close_both_sides.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **11 passed** — payables reconciled at the period end (`subledger of -3000`, difference 0), a manual line to `2000` failing the step and blocking the lock, a tenant owing nobody SKIPPED with its reason, a December payment leaving November alone, a draft bill or invoice blocking the close and being named, and posting it letting the same close pass (epic E23, defects D-90 and D-91) |
| `close_before_e23.txt` | the same eleven tests run in a worktree at `7b0a909` | PostgreSQL **16.2** | **9 failed, 2 passed** — the two blind spots measured: there is no `AP_RECONCILED` step to assert and a draft document is not counted. The two that pass are the limits kept on purpose (a draft outside the month, a draft refused by a closed period) |
| `integration_aging_at_a_date.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **7 passed** — one book with December business already in it: the receivable is 10,000 on 27 November, 8,000 on 30 November and 6,000 on 31 December, each reconciled against a plain-SQL read of `1200` at that date; a December receipt does not move November's aging; November closes carrying 8,000 while the whole book says 6,000; `as_of=None` still reports the whole book; a December posting is refused by December and invisible to November; and the payables side is symmetric in ledger sign (epic E22, defect D-83) |
| `aging_before_e22.txt` | the same seven tests run in a worktree at `9637b66` | PostgreSQL **16.2** | **6 failed, 1 passed** — the defect measured, not argued: the pre-fix aging prints 6,000 for a month that ended at 8,000, the close passes while naming 6,000, and `reconciliation(as_of=…)` does not exist. The one that passes is `as_of=None` is still the whole book |
| `migration_0015.txt` | `alembic upgrade head` on an empty database, then both downgrade paths | PostgreSQL **16.2** | **0001 → 0015**, one trigger function replaced, the door visible in `pg_get_functiondef`, downgrade refused without the flag and clean with it |
| `migration_0009.txt` | `alembic upgrade head` on an empty database, then both downgrade paths | PostgreSQL **16.2** | **0001 → 0009**, both tables RLS-forced, no `DELETE`, 4 permissions (2 human-only), downgrade refused without the flag and clean with it |

## What is proven, and how

Each line below maps an invariant to the assertion that would fail if the code were wrong.
The exact PASS line is in the files above.

| Invariant | Where it is enforced | Evidence |
|---|---|---|
| **INV-01 balanced per currency** | `fin.assert_entry_balanced` on every posted entry (deferred constraint trigger) + the database's own trigger when the schema is bypassed | `ledger_invariants.txt` — *an unbalanced entry is refused*; `integration_accounting_core.txt::test_unbalanced_entry_is_refused_by_the_database` (raw SQL, schema bypassed) |
| **INV-02 no posted mutation** | `fin.guard_entry_immutable` / `fin.guard_line_immutable` triggers **and** the absence of any `DELETE` grant on `fin.journal_entry` / `fin.journal_line` | *a posted entry cannot be edited*, *a posted line cannot be edited*, *…cannot be deleted (no DELETE privilege at all)* |
| **INV-03 no cross-tenant posting** | `FORCE ROW LEVEL SECURITY` + `tenant_id = app.tenant_id` policy on all six ledger tables; the service resolves accounts and periods inside the tenant session | *tenant A cannot see tenant B accounts*, *tenant A cannot write an entry into tenant B* |
| **INV-04 (idempotent replay)** | `fin.journal_entry.idempotency_key` unique per tenant; the service returns the existing entry instead of posting twice | `integration_accounting_core.txt::test_replaying_an_idempotency_key_does_not_post_twice` |
| **INV-05 exact decimals** | `numeric(20,4)` amounts, `numeric(20,10)` rates, base amounts as `GENERATED` columns with `round(…,4)` | `…::test_money_stays_exact_with_repeating_decimals`, `…::test_foreign_currency_entry_uses_the_rate_for_base_amounts` |
| **INV-06 no posting to an unresolved account** | `fin.assert_line_valid` — unknown / summary / inactive account, closed R&D project, currency mismatch | *posting to a summary account is refused*; `…::test_posting_to_a_summary_account_is_refused` |
| **Period lock** | `fin.assert_period_open` on every entry insert/update; `fiscal_period` overlap trigger | *posting into a closed period is refused*, *overlapping fiscal periods are refused* |
| **Reversal-only correction** | `reverse_entry` writes a linked mirrored entry and marks the original `REVERSED`; a reversal cannot itself be reversed | *reversal nets the pair to zero without altering the original*; `…::test_a_reversal_cannot_be_reversed` |
| **AI cannot commit money** | `HUMAN_ONLY` catalogue, the request guard (`AUTH-AI-DENIED`) and `trg_user_role_ai_authority` in the database | `ledger_negative_controls.txt` control C; `pytest_accounting.txt` (AI-boundary cases) |
| **A statement never omits a balance** | `reporting.build_statement` refuses with `FIN-MAPPING-INCOMPLETE` while any account with a balance is unmapped | `integration_statements_and_close.txt::test_a_statement_refuses_while_a_balance_is_unmapped`; `pytest_accounting.txt` (statement-maths cases) |
| **The balance sheet balances** | accounting equation checked from account types, not captions; refuses with `FIN-STATEMENT-UNBALANCED` | `pytest_accounting.txt::test_an_unbalanced_balance_sheet_is_an_error_not_a_number`; integration `…balances_through_the_computed_result_line` |
| **A mapping cannot lie** | `fin.assert_mapping_valid` refuses cross-tenant, cross-statement and computed-line mappings | `reporting_invariants.txt` (four mapping refusals) |
| **A period closes only through a checklist** | `reporting.run_close` records four steps and locks the period only if all pass, in one transaction | integration `…is_refused_while_drafts_exist`, `…while_balances_are_unmapped`, `…locks_the_period_when_clean` |
| **One closure per period** | partial unique index `close_run_one_closed_idx` | `reporting_invariants.txt::a period cannot be closed twice`; `reporting_negative_controls.txt` control C |
| **Opening balances enter through the engine** | staged batch → validated → posted as a normal journal with idempotency; a posted batch is history | integration `…stage_then_post`, `…cannot_be_posted_twice`; `reporting_invariants.txt` (posted-batch immutability) |
| **Cash is a declared fact** | `fin.account.is_cash` + `account_cash_chk`; the service refuses a non-asset with `FIN-CASH-ACCOUNT-INVALID` | `analytics_invariants.txt::a liability cannot be flagged as cash`; `analytics_negative_controls.txt` control A; `integration_analytics_and_drilldown.txt::test_only_an_asset_can_be_flagged_as_cash` |
| **Cash flow reconciles to the bank** | `build_cash_flow_statement` compares its own arithmetic against the movement on `is_cash` accounts and refuses with `FIN-CASHFLOW-UNRECONCILED` | `integration_analytics_and_drilldown.txt::test_cash_flow_reconciles_to_the_movement_on_the_bank_account` (checked against a raw SQL sum); `pytest_accounting.txt` (analytic-maths cases) |
| **An unclassified section blocks the statement** | `FIN-CASHFLOW-UNCLASSIFIED`, never a silent default | `…::test_cash_flow_refuses_an_unclassified_section`; `analytics_invariants.txt` (a section may stay unclassified) |
| **Equity ties to the result** | `build_equity_statement` checks the range balances and that no account reports into the other statement; refuses with `FIN-EQUITY-UNRECONCILED` | `…::test_equity_ties_to_the_result_before_and_after_closing`; `pytest_accounting.txt` (both refusal paths) |
| **A schedule is trading, not the transfer** | the notes' own `_LEDGER_SQL` excludes closing entries from a profit-and-loss account's **range** and keeps them in its **cumulative** figure, so a revenue note ties after a close and retained earnings still accumulates | `integration_package.txt::test_the_notes_tie_after_the_closes` (defect D-85: the package was withheld after every close), `::test_a_package_before_the_closes_says_the_same_thing_about_the_trading` |
| **A package agrees with itself** | `notes.package_checks` compares the four statements pairwise (`RESULT_TIES`, `SHEET_TIES`) and a `FAILED` check withholds the set with `FIN-PACKAGE-UNRECONCILED` | `integration_package.txt::test_a_package_whose_statements_disagree_is_withheld`, `::test_a_sheet_that_presents_the_result_twice_is_withheld`; `pytest_accounting.txt` (both failure directions of each check) |
| **A posting is seen by the close or refused by it** | `reporting.run_close` and `service.close_period` take the period row `FOR UPDATE` before the first step; `service._find_period` takes it `FOR SHARE` | `integration_concurrency.txt::test_a_posting_cannot_land_between_the_checklist_and_the_lock` (defect D-86), `::test_the_close_waits_for_a_posting_that_is_already_in_flight`, `::test_a_posting_blocks_while_the_period_row_is_held` |
| **A closed month can be corrected without moving** | `fin.assert_period_open` admits a metadata-only `POSTED → REVERSED` update; `fin.guard_entry_immutable` demands the mark name the posted reversal of that entry | `integration_locked_reversal.txt::test_the_reversal_of_a_closed_month_is_recorded_and_the_month_does_not_move` (defect D-89), `::test_a_mark_that_names_nothing_is_refused`; `ledger_invariants.txt` (six assertions); `ledger_negative_controls.txt` control E (the door is the lock's, and one transition wide) |
| **A report is about the day it names** | an open amount at `as_of` is `sign × (total − allocated on or before it)`, in `open_amount_at_posting`'s sign; the ledger uses the same date; the aging report always passes its own; the close reconciles `period.ends_on` | `integration_aging_at_a_date.txt::test_the_receivable_as_it_stood_on_three_dates` (defect D-83), `::test_november_closes_although_december_has_already_happened`, `::test_the_payable_as_it_stood_on_two_dates`; `aging_before_e22.txt` (the same tests before the fix) |
| **The close sees both sides and the drafts** | `AP_RECONCILED` reconciles `fin.ap_document` against its declared control at `period.ends_on`, through the same helper as the receivable step; `NO_DRAFT_ENTRIES` counts and names draft invoices and bills dated in the period | `integration_close_both_sides.txt::test_a_month_with_payables_reconciles_them` (defect D-90), `::test_a_draft_bill_in_the_month_blocks_the_close` (defect D-91), `::test_a_payables_disagreement_blocks_the_lock`; `close_before_e23.txt`; `pytest_accounting.txt` (the eight-step list and the draft summary's bound) |
| **A date the product invents is the tenant's day** | `clock.tenant_business_date` resolves the day from the tenant's region; the region table is closed and provisioning refuses an unknown one (`TENANT-REGION-UNKNOWN`) | `integration_business_day.txt::test_a_reversal_with_no_date_is_dated_to_the_tenant_s_day` (defect D-88), `::test_a_report_asked_for_today_is_about_the_tenant_s_today`, `::test_a_region_with_no_known_zone_cannot_become_a_tenant`; `pytest_accounting.txt` (the clock's zone table and day boundaries) |
| **Entry numbers survive a race** | `fin.entry_sequence` increments inside the entry's own transaction (`INSERT … ON CONFLICT DO UPDATE … RETURNING`) | `integration_concurrency.txt::test_entry_numbers_are_unique_and_gapless_under_contention`, `::test_two_tenants_post_at_once_and_see_only_their_own` |
| **The lock stops trading, not the transfer** | `fin.assert_period_open` admits exactly one row into a locked period: `CLOSING`, naming that period, dated at its end. Every other write is refused with `FIN-PERIOD-CLOSED` | `integration_period_boundaries.txt::test_the_door_is_exactly_one_entry_wide`, `::test_a_locked_period_still_refuses_trading`; `ledger_negative_controls.txt` control D (the three near-misses, and the trading entry that posts once the function is replaced) |
| **A period locked too early can still be closed** | `post_closing_entries` accepts a locked period and transfers into it; the checklist's seventh step names an untransferred result | `integration_period_boundaries.txt::test_a_year_locked_before_its_transfers_still_shows_its_trading` (defect D-84), `::test_the_transfer_changed_what_the_lock_could_not`, `::test_a_period_closed_after_its_transfer_passes_the_step` |
| **A closing entry is not trading** | `reporting._MOVEMENT_SQL` excludes `source_type = 'CLOSING'` for the income statement (current and prior) and the cash flow, and includes it everywhere else; the parameter's default is *include* | `integration_year_close.txt::test_the_year_reports_its_trading_after_twelve_closes` (defect D-77: the annual statement read nil), `::test_the_annual_statement_is_the_sum_of_its_months`; the corrected `integration_statements_and_close.txt::test_closing_entry_moves_the_result_to_retained_earnings` and `integration_analytics_and_drilldown.txt::test_equity_ties_to_the_result_before_and_after_closing` |
| **A year is twelve periods, not a thirteenth close** | nothing in the engine defines a year; retained earnings accumulates through each period's closing entry, and the balance sheet balances at **every** month end | `integration_year_close.txt::test_the_sheet_balances_at_every_month_end_and_presents_the_result_once`, `::test_retained_earnings_accumulates_and_can_fall` |
| **A closing entry closes one period** | `closes_period_id` + `entry_closing_target_chk` + unique `closing_entry_one_per_period`; the entry is dated the period end | `…::test_closing_one_period_does_not_close_another` (defect D-19), `…::test_a_closing_entry_must_name_its_period`; `analytics_negative_controls.txt` controls D and E |
| **Every amount drills down** | `reporting.account_ledger` reads the posted lines of one account; its closing balance equals the statement line | `…::test_drilldown_shows_the_entries_behind_a_statement_line` (report and drill-down compared) |
| **Comparatives are validated too** | the comparison column runs through the same engine and the same refusals | `pytest_accounting.txt::test_comparatives_*`; `…::test_comparatives_put_two_periods_side_by_side` |
| **A note is the tenant's own words** | no disclosure text exists in the product; `note_body_chk` refuses an empty policy note | `integration_notes_and_package.txt::test_a_policy_note_carries_the_tenants_own_words`; `notes_invariants.txt::a policy note without text is refused`; control C |
| **A schedule agrees with its statement** | `notes._LEDGER_SQL` aggregates the posted lines independently of the statement engine; disagreement refuses with `FIN-NOTE-SCHEDULE-MISMATCH` | `pytest_accounting.txt` (schedule maths, both directions); `integration_notes_and_package.txt::test_a_schedule_is_the_accounts_behind_a_caption_and_it_ties` |
| **A note explains one statement's caption** | `fin.assert_note_section_valid` refuses cross-tenant, cross-statement, computed-line, duplicate-schedule and retired-note links | `notes_invariants.txt` (five refusals); control A |
| **A schedule cannot be emptied** | `fin.guard_note_sections` | `notes_invariants.txt`; control B |
| **A printed note is history** | `fin.note` has no `DELETE` grant; withdrawal is `is_active = false` | `notes_invariants.txt::a note can never be deleted outright`; `…::test_a_note_is_retired_not_deleted` |
| **A maker is never the checker** | `platform.assert_approval_decision_valid` on `approval_request`: `decided_by` may not equal `requested_by`, must equal the transaction's actor, must be `HUMAN`, and must hold the policy's permission | `approval_invariants.txt` — *a maker cannot decide their own request*, *a decision cannot be recorded in somebody else's name*, *an AI identity cannot decide*; `integration_approval_flow.txt::test_the_database_refuses_a_self_approval_with_the_service_bypassed` |
| **The threshold is the tenant's** | nothing ships in code: `0009` inserts no policy, and every gate outcome is `None` until a tenant writes a row | `approval_control.txt` — *the schema ships no default threshold*, *zero is a legal threshold*, *the same action, currency and date cannot carry two thresholds* |
| **A decision is final and an approval covers one amount** | terminal-state refusal in the same trigger; the frozen-field guard; the gate comparing the subject's current total with the request's amount | `approval_invariants.txt` — *a decision is final*, *the runtime role cannot even name the amount column once asked*; `integration_approval_flow.txt::test_a_bill_that_grows_after_approval_needs_a_new_approval` |
| **Approval is not authority** | a separate permission on every posting route, and a separate code | `pytest_approval.txt::test_an_approval_does_not_grant_the_posting_permission` |
| **An incomplete set says so** | `NotesCoverageOut` names the captions with a balance and no note; the package reports `complete` | `integration_notes_and_package.txt::test_coverage_says_which_captions_are_still_unexplained`, `…::test_the_package_reports_an_incomplete_set_instead_of_hiding_it` |

## Negative controls — why the guards matter

`ledger_negative_controls.txt` disables one guard at a time inside a transaction that is rolled
back, shows the forbidden operation **succeeds** while it is disabled, and shows it is refused
again afterwards:

`analytics_negative_controls.txt` does the same for the E04c guards: the cash flag, the cash-flow
vocabulary, the statement boundary, the one-closing-per-period index, and the period on a closing
entry (control E is defect D-19 returning).

* **A** — drop `trg_entry_immutable` → a posted entry can be rewritten (`description=tampered`).
* **B** — drop the balance triggers → an entry with debits 100 / credits 90 posts.
* **C** — drop `trg_user_role_ai_authority` → an AI actor is granted `finance.entry.post`.

`reporting_negative_controls.txt` does the same for the reporting layer:

* **A** — drop `trg_mapping_valid` → a revenue account is mapped to the balance sheet.
* **B** — drop `trg_import_batch_guard` → a posted opening-balance batch is rewritten.
* **C** — drop `close_run_one_closed_idx` → one period is closed twice.

Without this file, "the ledger is immutable" would describe a test rather than the software.

## Reproduce

```bash
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
./tools/run_platform_checks.sh          # writes the PGlite + unit/API artefacts above (incl. the approval pair)
.venv/bin/pip install -r backend/requirements-local-pg.txt
./tools/run_pg_integration_checks.sh    # starts PostgreSQL 16.2 locally, needs no Docker
```

Both scripts exit non-zero if any check fails.

## What this evidence does **not** establish

* **The chart of accounts is not authoritative.** It is a working localisation pack skeleton.
  No chart, VAT treatment or fiscal calendar has been validated by a named Bangladesh
  accountant or firm — that review is a precondition for real data (owner decision D-1 in
  `docs/reviews/EPIC_E04.md`).
* **No statutory reporting exists.** There is no VAT return, no withholding, no BFRS/IFRS
  statement set, no cash-flow or equity statement, no notes/schedules, and no history import
  beyond opening balances.
* **The statement skeleton is unverified.** Twelve generic sections and every account mapping
  must be approved by a named Bangladesh accountant before a statement is issued (D-17).
* **Closing is cumulative, not fiscal-year scoped** (D-19): the code takes a date and assumes
  no calendar.
* **Concurrency is partially shown, not proven at scale.** Entry numbering and period overlap
  are protected by row/advisory locks, and the suite runs sequentially; no load or multi-writer
  contention test has been executed.
* **The trial balance is a query, not a statement.** It is computed from posted lines only and
  is not reconciled to any external report.
* **Statements are single-currency** (functional currency). There is no reporting-currency
  translation (D-22).
