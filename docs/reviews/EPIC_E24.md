# EPIC E24 — The accrual that will never reverse

**Delivered 18 November 2026.** Gate: `EPIC_E24_GR_IR_WRITE_OFF_PLAN.md` (status: delivered). Decision record:
**ADR-0033** (extending ADR-0019, ADR-0012, ADR-0029; amending ADR-0019's "nothing is written off"). Engine
chapter: `docs/finance/ACCOUNTING_ENGINE.md` §30. Evidence: `evidence/procurement/grir_write_off_before_e24.txt`,
`evidence/procurement/grir_write_off.txt`, `evidence/procurement/grir_invariants.txt`.

## What the epic is

E09 built the GR/IR accrual and wrote its own edge into the schema header, in the same paragraph as the rules it
enforced: *nothing is written off — an accrual that will never reverse stays in the open schedule for as long as it
stands (D-60) rather than disappearing into an adjustment nobody decided.* That was the right default. It was not a
complete product.

A delivery that is never invoiced leaves a credit standing on `2100` for ever. The schedule goes on valuing it, and
the reconciliation goes on **passing**, because the accrual and its control account agree with each other. Nothing
was wrong; something was missing. For seven epics no test failed, and the reason is the interesting one: the defect
is not an arithmetic error that a test can catch, it is an *absent verb*.

## The remedies that existed, and why none of them was one

| Remedy | What it costs |
|---|---|
| correction receipt of −100 units | `received_quantity` falls to 0 — to release the liability the product must say the goods never arrived |
| a matched bill for 0.00 | `invoice_match` carries a quantity; a zero-quantity match bills nothing |
| a manual journal against `2100` | refused by `prc.assert_grir_leg` — the guard E09 wrote precisely to stop it |

## The fix

**A write-off is a row and a posted journal that reverses the accrual where it was made: DR the declared GR/IR
account, CR the order line's own account, for `quantity × the order's price`.**

| Where | Change |
|---|---|
| `sql/103_gr_ir_write_off.sql` | the table (`order_line_id`, `quantity`, `unit_price`, `amount`, `written_off_on`, `reason` 8–500, `entry_id`, who and when); `prc.gr_ir_written_off(line, as_of)`; `prc.assert_gr_ir_write_off_valid()` run **twice** — an immediate `BEFORE INSERT` pass for the row's own arithmetic, and a **deferrable constraint trigger** at commit for the journal; `trg_gr_ir_write_off_immutable` for `UPDATE`/`DELETE`/`TRUNCATE`; `FORCE ROW LEVEL SECURITY` with one policy; `GRANT SELECT, INSERT` only; and `prc.gr_ir_expected` re-declared with the write-off as a third kind of document |
| `migrations/versions/0017_gr_ir_write_off.py` | `0016 → 0017`, downgrade refused without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` (it would restore D-60 and drop the who/when/why of every release; the posted journals stay) |
| `app/procurement/grir.py` | `WriteOff`, `write_off`, `write_off_list`; `open_schedule` subtracts releases **at its own date**, prints `written_off`, and drops a fully released line from the schedule |
| `app/procurement/schemas.py`, `api.py` | `POST`/`GET /procurement/gr-ir/write-offs` — 18 procurement routes, from 16 |
| `permissions.py`, `40_seed_permissions.sql` | `procurement.gr_ir.write_off`, **human-only** (ADR-0008); catalogue 45 → 46 |
| `errors.py` | `PROC-GRIR-WRITE-OFF-INVALID` (422), `-OVER` (409), `-IMMUTABLE` (409); the vocabulary 16 → 19 |

## The proof

`backend/tests/integration/test_grir_write_off.py` — **18 tests** on PostgreSQL 16.2, on a book that delivered
100 × 120.00 and accrued 12,000. The ones worth reading:

| Test | Asserts |
|---|---|
| `test_a_write_off_reverses_the_accrual_on_the_same_accounts` | read from `fin.journal_line` directly: `2100` DR 12,000 / `5000` CR 12,000; after it `2100` = 0, `5000` = 0, bank = 0 |
| `test_the_schedule_and_the_ledger_still_agree_afterwards` | before 12,000 / −12,000 / agrees; after 0 / 0 / difference 0 / agrees, `0 open line(s)` — both halves moved |
| `test_a_partial_write_off_leaves_the_rest_accrued` | 20 released → 2,400 off the liability, 9,600 still accrued, the line prints `written_off 20`, `outstanding 80` |
| `test_the_write_off_is_dated_so_a_later_schedule_still_sees_it` | a schedule as at the 10th is 12,000 although the release is dated the 20th (ADR-0031) |
| `test_the_close_still_reconciles_after_a_write_off` | `GRIR_RECONCILED` **PASSED** — "ledger 0 against a schedule of 0 (0 open line(s), difference 0)" — and the month closes |
| `test_more_than_is_outstanding_is_refused` | 120 against 100 → `PROC-GRIR-WRITE-OFF-OVER`, nothing moved |
| `test_a_backdated_write_off_cannot_release_units_a_later_one_already_released` | the bound counts everything ever released, not only what is dated earlier |
| `test_the_database_refuses_a_journal_whose_legs_do_not_prove_the_row` | service bypassed: a real posted entry borrowed as proof → `PROC-GRIR-WRITE-OFF-INVALID` |
| `test_the_trigger_refuses_an_update_and_a_delete_even_with_a_grant` | read as the database **owner**: `UPDATE`, `DELETE`, `TRUNCATE` all `PROC-GRIR-WRITE-OFF-IMMUTABLE`; the row survives |
| `test_app_rw_cannot_even_reach_an_update_or_a_delete` | `permission denied` — the grant is the first line of defence |
| `test_another_tenant_cannot_release_this_one_s_accrual` | another tenant's `PO-1` is not an order; its accrual is untouched |
| `test_the_delivery_is_not_denied_to_release_the_accrual` | **the comparison the epic exists for**: after release `received_quantity` is still 100 and the liability is 0 |

`backend/tests/unit/test_grir_api.py` — **7 more**: the routes exist, the release is human-only, an AI gets 403
without the service being called, `201` carries the journal, the default date is the tenant's business day, a short
reason is 422 before the service runs, over-releasing is 409 with its code, the list reads back.

Measured against `54f0401`: **18 of 18 fail** (`evidence/procurement/grir_write_off_before_e24.txt`).

**1084 tests** pass on PostgreSQL 16.2 (was 1059), **636** without a database (was 629), both gate scripts
PASS. The procurement gate stage runs the new file. The GR/IR RLS harness is now **24 invariants** (was 19) and 13
controls; five of the invariants are new: the table count, RLS-forced with one policy, the grant that is *absent*,
the four triggers by name, and the deferral of the proof.

## What was learned

**A guard can refuse the very entry that fixes the defect.** E09's `prc.assert_grir_leg` refuses any posting that
moves `2100` without a document behind it, and the write-off — a legitimate reversal — was refused by it. The
temptation is to exempt the source type. Instead `prc.gr_ir_expected` gained the write-off as a *third kind of
document*, so the account keeps exactly one rule and the new verb is inside it.

**A check that runs twice must know which time it is.** The write-off's row is inserted while its journal is still
a draft and posted a statement later, so the journal cannot be proved at insert. Deferring the whole check to commit
works and loses the precise failure; keeping it immediate works and refuses a correct write-off. The answer was to
run the same function in two modes — immediate for what the row alone can prove, deferred for the journal — and to
have the service ask for the deferred pass with `SET CONSTRAINTS ALL IMMEDIATE` so the refusal is still a code and a
sentence. The other half of that lesson: the same function measured the bound against the row itself at commit
("100 units exceed the 0.0000 still accrued"), which is why the bound excludes `NEW.id`.

**An absent verb is invisible to a test.** No test failed for seven epics because nothing called the missing thing,
and the control that should have caught it — the reconciliation — was passing, correctly, the whole time. D-60 is
the second defect of this shape in three epics (D-90 was the first). The register's habit of writing down what the
product *cannot* do, in the code's own header, is what made it findable.

## Open, and not touched here

**D-92** (a write-off that turns out to be wrong cannot be undone — the row is immutable and the entry may not be
reversed; the follow-up is a *restore*), **D-93** (who may release above an amount — a maker-checker threshold needs
an owner policy), **D-61** (receipts taken before a declaration are never accrued), **D-73** (`MEMBER` holds no
`platform.job.read`), D-66's `/health/scheduler` half, email transport unproven — and **E07-8 / `ORG-01`**
(multi-company, carrying D-62), which needs your decision rather than more code.
