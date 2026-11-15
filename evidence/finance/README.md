# Accounting evidence — epics E04 (ledger) and E04b (statements, close, imports)

Everything in this directory is **raw captured output**. Nothing is written by hand; each file
is the complete stdout of the command named in the table below, captured on 14 November 2026.

| File | Produced by | Engine | Result |
|---|---|---|---|
| `ledger_invariants.txt` | `node rls_finance.test.mjs` (`tools/run_platform_checks.sh`) | PostgreSQL **18.6** (PGlite, WASM) | **44 assertions, all PASS** |
| `ledger_negative_controls.txt` | `node rls_finance_control.test.mjs` | PostgreSQL **18.6** (PGlite, WASM) | **11 assertions** — each guard is proven load-bearing |
| `pytest_accounting.txt` | `pytest tests/unit/test_finance_contracts.py tests/api/test_finance_authorisation.py tests/unit/test_schema_model_drift.py` | none (no database) | **71 passed** |
| `integration_accounting_core.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **23 passed** |
| `reporting_invariants.txt` | `node rls_reporting.test.mjs` | PostgreSQL **18.6** (PGlite) | **39 assertions, all PASS** |
| `reporting_negative_controls.txt` | `node rls_reporting_control.test.mjs` | PostgreSQL **18.6** (PGlite) | **12 assertions** — each reporting guard is proven load-bearing |
| `integration_statements_and_close.txt` | `./tools/run_pg_integration_checks.sh` | PostgreSQL **16.2**, runtime role `app_rw` | **19 passed** |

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

## Negative controls — why the guards matter

`ledger_negative_controls.txt` disables one guard at a time inside a transaction that is rolled
back, shows the forbidden operation **succeeds** while it is disabled, and shows it is refused
again afterwards:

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
./tools/run_platform_checks.sh          # writes the PGlite + unit/API artefacts above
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
