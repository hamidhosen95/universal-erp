# EPIC E26 — The deliveries that came before the declaration

**Delivered 19 November 2026.** Gate: `EPIC_E26_CATCH_UP_PLAN.md` (status: delivered). Decision record: **ADR-0035**
(extending ADR-0019, ADR-0012, ADR-0029, ADR-0033, ADR-0034). Engine chapter: `docs/finance/ACCOUNTING_ENGINE.md` §32.
Evidence: `evidence/procurement/grir_catch_up.txt`, `evidence/procurement/grir_catch_up_before_e26.txt`,
`evidence/procurement/grir_invariants.txt`, `evidence/procurement/grir_control.txt`.

## What the epic is

E09 opened the accrual with a rule and a refusal in the same function — *a GR/IR account is declared before the first
delivery, not after it* — and filed the consequence as **D-61: receipts taken before a declaration are never accrued.**
Severity: Low (greenfield). The remedy it named was *"a migration-time backfill that posts the accrual into an **open**
period"*.

The refusal was right. What E09 did not notice is that the sentence has no second half, so a tenant that received one
pallet before it decided to accrue had no honest move:

```text
recorded        100 × 120.00 received on 5 November, nothing declared   →  no entry, no accrual
declaration     PROC-GRIR-ACCOUNT-INVALID: 1 order line(s) hold received quantity that was never accrued
could have done un-receive the goods (a −100 correction says the pallet never came — it came),
                edit declared_at (no product path; the row is the audit record),
                or never turn the accrual on — and the bill then debits 2100 into a debit balance
```

**The product was stuck, and being stuck is worse than being wrong**: it teaches a person to work around the ledger.
This epic builds the backfill D-61 described, as an act rather than a migration script.

## The fix

A catch-up is a row per order line, grouped by a batch, and a posted journal per line that is **the accrual that
receipt would have made**: DR the order line's own account, CR the declared GR/IR account.

| Where | Change |
|---|---|
| `sql/105_gr_ir_catch_up.sql` | `prc.gr_ir_catch_up` (one row per line, `batch_id`, quantity, price, amount, date, reason, journal, person; `UNIQUE (entry_id)` and `UNIQUE (batch_id, order_line_id)`); `prc.gr_ir_stranded()` / `prc.gr_ir_caught_up()` recompute the bound from the documents; `prc.gr_ir_expected` gains the fifth arm `PRC_GRIR_CATCH_UP` (**−amount**, signed like a restore); `prc.assert_gr_ir_catch_up_valid` (identity, tenant, price, arithmetic, bound, then a **deferred** proof that the journal is posted and moves DR line / CR GR/IR); immutability and truncate triggers; RLS forced, one policy, `SELECT, INSERT` only |
| `sql/105_gr_ir_catch_up.sql` (the second half) | `prc.assert_control_account_valid` is re-declared **without** the `BEFORE INSERT` stale-delivery block, and that refusal becomes `trg_control_account_stale` — a `DEFERRABLE INITIALLY DEFERRED` constraint trigger asking *"does any line still hold received quantity that was never accrued?"* at commit, net of catch-ups (`prc.gr_ir_stale_lines`) |
| `migrations/versions/0019_gr_ir_catch_up.py` | `0018 → 0019`; downgrade refused without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` (it deletes the catch-ups, leaves the journals, and puts the unfixable refusal back), then re-applies `97`, `103` and `104` so the guard and the four-arm expectation return exactly as E25 left them |
| `app/procurement/grir.py` | `catch_up(...)` — one transaction that may declare and accrue together; `stranded_lines(...)` preview; `catch_up_list(...)`; `check_stale` on `_declare_in_session` and `_ask_about_stale_deliveries` so a lone declaration keeps E09's code and sentence at the door instead of a 500 at commit |
| `app/procurement/models.py`, `schemas.py`, `api.py` | `GrIrCatchUp`; the three new contracts; `GET /procurement/gr-ir/stranded`, `POST /procurement/gr-ir/catch-ups`, `GET /procurement/gr-ir/catch-ups` — **22 procurement routes**, from 19 |
| `app/platform/errors.py`, `permissions.py`, `sql/40_seed_permissions.sql` | `PROC-GRIR-CATCH-UP-INVALID` (422), `-OVER` (409), `-IMMUTABLE` (409): the vocabulary 21 → 24; `procurement.gr_ir.catch_up`, human-only (permissions 47, 28 human-only) |

The migration is **one act, one transaction**. `POST /gr-ir/catch-ups` takes `declare_account_code`, because the
declaration and the catch-up that clears its caveat must commit together: two requests cannot satisfy a commit-time
constraint whose escape is the second request. An empty `lines` list means *everything stranded* — the migration case;
naming lines is how a batch says which of them it is taking.

## The proof

`backend/tests/integration/test_grir_catch_up.py` — **19 tests**, PostgreSQL 16.2, on a book that delivered
100 × 120.00 with nothing declared (ledger `2100` = 0, schedule 0: the defect):

| Test | Asserts |
|---|---|
| `test_the_catch_up_posts_the_accrual_that_receipt_would_have_made` | DR `5000` 12,000 / CR `2100` 12,000 read from `fin.journal_line`, the tenant declared, nothing left stranded |
| `test_one_batch_one_journal_per_line_and_the_total_is_the_sum` | two lines, one batch, two journals, 22,000, ledger −22,000 |
| `test_the_reconciliation_ties_afterwards_and_the_close_passes` | −12,000 against a 12,000 schedule, difference 0, and `GRIR_RECONCILED` **PASSED** with the month `CLOSED` |
| `test_the_expected_movement_is_recomputed_for_the_fifth_kind` | `prc.gr_ir_expected(…,'PRC_GRIR_CATCH_UP',…)` = −12,000 from the database, and the arm is in the function |
| `test_the_declaration_alone_is_still_refused_with_e09s_sentence` | `PROC-GRIR-ACCOUNT-INVALID`, "never accrued", and nothing declared |
| `test_declaring_and_catching_up_is_one_transaction` | one control row and one catch-up row after the act |
| `test_a_partial_catch_up_cannot_declare_what_it_leaves_stranded` | named line 1 only → refused at commit; no declaration, no row, ledger 0 |
| `test_a_second_identically_shaped_catch_up_is_refused` | `nothing is stranded`; row count, journal count and ledger unchanged — **idempotent by refusal** |
| `test_naming_an_already_accrued_line_is_refused_rather_than_silently_ignored` | `PROC-GRIR-CATCH-UP-INVALID`, "never accrued" |
| `test_more_than_was_stranded_is_refused_before_a_journal_exists` | 120 against 100 → `PROC-GRIR-CATCH-UP-OVER` naming the 100, nothing posted |
| `test_the_database_refuses_more_than_was_stranded_with_the_service_bypassed` | the guard recomputes: a hand-inserted 150-unit row is refused by the DDL |
| `test_a_catch_up_into_a_closed_month_is_refused` | `FIN-PERIOD-CLOSED`; no declaration, no row, no entry — the act rolls back whole |
| `test_the_database_refuses_a_catch_up_row_whose_journal_was_never_posted` | the deferred proof: a DRAFT journal is `PROC-GRIR-CATCH-UP-INVALID` at commit |
| `test_the_database_refuses_a_catch_up_row_pointed_at_another_documents_journal` | "not the journal of catch-up …" — the row and the journal name each other |
| `test_a_catch_up_is_history_and_cannot_be_changed_or_removed` | `UPDATE`/`DELETE`/`TRUNCATE` refused by trigger as the owner; `permission denied` for `app_rw`; the row still reads 12,000 |
| `test_a_catch_up_without_a_declaration_says_how_to_declare_one` | `PROC-GRIR-NOT-DECLARED` naming `declare_account_code` |
| `test_a_reason_is_required_because_a_migration_without_one_is_a_vanished_month` | five characters → `PROC-GRIR-CATCH-UP-INVALID` |
| `test_the_preview_reports_what_was_stranded_and_whether_it_could_be_posted` | one line, 100 units, 12,000, `period_open`; clean afterwards |
| `test_the_catch_up_list_is_the_record_of_the_migration` | the list is the batch, with the reason |

`backend/tests/unit/test_grir_api.py` — **9 more**: the three routes exist (and the inventory test is corrected to
twenty-two, not weakened); a short reason is 422 before the service runs; an AI may read what is stranded and may not
accrue it (403, service never called); `201` carries the batch, its entries and the total; the default date is the
tenant's business day; over-accruing is `409` with its code; a closed period carries `FIN-PERIOD-CLOSED`; the list is
readable. `tests/unit/test_procurement_{api,maths}.py` were corrected for 22 routes and 24 codes.

**Measured against `7fa8296`: 28 fail** — the nineteen integration tests and the nine unit contracts, with the
pre-existing 29 in the same two files passing. Raw output:
`evidence/procurement/grir_catch_up_before_e26.txt` (28 failed, 29 passed) and `grir_catch_up.txt` (57 passed).

**The invariant harnesses.** `grir_invariants.txt` grew from 27 to **34** checks: the catch-up is the eighth `prc` table
with RLS forced and one policy, no rows without tenant context, `INSERT,SELECT` only, four triggers by name, the proof
deferred; `trg_control_account_stale` is `DEFERRABLE INITIALLY DEFERRED`; `prc.gr_ir_stale_lines` is net of catch-ups;
`prc.gr_ir_expected` carries the fifth arm. `grir_control.txt` grew to **15**: a fifth load-bearing guard — a
declaration after an un-accrued delivery is refused at commit, and with `trg_control_account_stale` dropped inside the
transaction the same statement goes through. `procurement_invariants.txt` moved to eight tables.

**Whole surface:** 1128 tests on PostgreSQL 16.2 (from 1100); `pytest_procurement.txt` 236 (from 208);
`integration_procurement.txt` 140 across the eight procurement integration files. The HTTP surface is 136
operations (from 133) and the permission catalogue 47 (28 human-only).

## What was learned

**A refusal written in the guard is a defect statement, and it is worth reading twice.** E09's message ended with *"a
GR/IR account is declared before the first delivery, not after it"* and shipped with an admitted hole two paragraphs
later. The message was accurate about the rule and silent about the consequence: a greenfield tenant could not adopt
the feature. Two epics later the register entry was still open, with *"Low (greenfield)"* next to it — the severity was
a property of the expected customer, not of the defect.

**A constraint that must hold at commit cannot be escaped by a second request.** The interesting part of this epic was
not the journal; it was realising that the deferred check and the catch-up are the same transaction, and that the API
therefore has to be one route. The alternative — leave the check eager and exempt catch-ups — would have removed the
guard that D-61 exists to justify.

**Third time: one implementation, two directions.** The catch-up posts the accrual's own legs through the same entry
builder, the same posting helper and a fifth arm of the same expectation. Writing a bespoke journal would have been
faster and would have been the fourth time two copies drifted (E19, E23, E25).

## Open, and not touched here

**D-93** (who may release, restore or catch up above an amount — a maker-checker threshold needs your policy), **D-73**
(`MEMBER` holds no `platform.job.read`), D-66's `/health/scheduler` half, email transport unproven — and **E07-8 /
`ORG-01`** (multi-company, carrying D-62: the GR/IR account is still tenant-wide), which needs your decision rather than
more code.

**Filed, not fixed (new this epic).**

| Id | Defect | Severity | What closes it |
|---|---|---|---|
| **D-94** | **A catch-up cannot be selective once the tenant is declared** — `lines` names a subset, but a tenant that is already declared cannot hold stranded quantity (the receipt guard accrues every receipt), so in practice the list either covers everything or the declaration is refused | Low | Nothing to build until a state exists where a declared tenant holds un-accrued receipts (e.g. a back-dated import with accruals switched off per batch). Named so the parameter's limit is written down rather than discovered |
| **D-95** | **`declared_at` is the only record of when a declaration began** — a tenant that declares and catches up in one act has a declaration older than its earliest accrual, and a report that asks *"when did we start accruing?"* has no column to read | Low | A `accrual_started_on` (or a first-accrual view) once a report needs it. Today the catch-up rows themselves answer the question, with their own dates |
