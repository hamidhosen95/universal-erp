# EPIC E24 — The accrual that will never reverse, released on the record (D-60)

**Status: delivered.** The owner's standing instruction for this phase is *proceed through the upcoming phases
without confirmation*, so this document is the gate and the build proceeded on it. Every decision in §5 is the
decision the build made; §7 records what had to be corrected while building.

**What this epic is.** E09 built the GR/IR accrual and wrote its edge down in the schema's own header, in the same
paragraph as the rules it did enforce:

> Nothing is written off: an accrual that will never reverse stays in the open schedule for as long as it stands
> (defect **D-60**) rather than disappearing into an adjustment nobody decided.

That default was right and it was not a complete product. A receipt that will never be invoiced — the supplier
waived it, the goods were scrapped after acceptance, the order was over-delivered once and never billed — leaves a
credit standing on `2100` for ever. The schedule keeps valuing it, the reconciliation keeps **tying** (which is why
no test failed in seven epics), and the balance sheet carries a liability the business does not owe.

## 1. The finding

```text
100 units ordered at 120.00 (12,000.00), all delivered 5 November, accrued
→  schedule 12,000   ledger 2100 −12,000   difference 0   GRIR_RECONCILED: PASSED
→  the bill never comes
→  December: schedule 12,000   ledger −12,000   difference 0   PASSED
→  and it passes for ever, because the accrual and the control agree with each other
```

The remedies that existed were all **denials of the receipt**:

| Remedy | What it does to the delivery |
|---|---|
| a correction receipt of −100 | `received_quantity` falls to 0 — the ledger says the goods never came |
| a matched bill for 0 | `invoice_match` carries a quantity, so a zero-quantity match bills nothing |
| a manual journal against `2100` | refused by `prc.assert_grir_leg` — the guard E09 wrote for exactly this |

So the product could describe a state it had no honest way out of. D-60 was filed as "a decision about who may
write off" and left open; this epic makes the decision, in `ADR-0033`.

## 2. The fix, in one sentence

**A write-off is a row (`prc.gr_ir_write_off`) and a posted journal that reverses the accrual where it was made —
DR the declared GR/IR account, CR the order line's own account — with a person, a date and a reason on it.**

## 3. What is built

| Where | Change |
|---|---|
| `backend/sql/103_gr_ir_write_off.sql` | the table; `prc.gr_ir_written_off(line, as_of)`; `prc.assert_gr_ir_write_off_valid()` run twice (immediate `BEFORE INSERT` for what the row alone can prove, a **deferrable constraint trigger** at commit for the journal); an immutability trigger for `UPDATE`/`DELETE`/`TRUNCATE`; `FORCE ROW LEVEL SECURITY` + one policy; `GRANT SELECT, INSERT`; and `prc.gr_ir_expected` re-declared with the write-off as a third kind of document so E09's leg guard stops refusing the entry that clears its own account |
| `backend/migrations/versions/0017_gr_ir_write_off.py` | `0016 → 0017`; downgrade refused without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` because it would restore D-60 and drop the who/when/why of every release (the posted journals stay) |
| `backend/app/procurement/grir.py` | `WriteOff`, `write_off(...)`, `write_off_list(...)`; `open_schedule` subtracts `prc.gr_ir_written_off(l.id, :as_of)` from the outstanding quantity and value, prints it as its own column, and the `HAVING` clause excludes a fully released line |
| `backend/app/procurement/schemas.py` | `OpenLineRead.written_off`; `GrirWriteOffCreate` (reason 8–500, quantity > 0, optional date); `GrirWriteOffRead` |
| `backend/app/procurement/api.py` | `POST /procurement/gr-ir/write-offs`, `GET /procurement/gr-ir/write-offs` — **18 procurement routes**, from 16 |
| `backend/app/platform/identity/permissions.py` + `sql/40_seed_permissions.sql` | `procurement.gr_ir.write_off`, **human-only** (ADR-0008); the catalogue grows 45 → 46 |
| `backend/app/platform/errors.py` | `PROC-GRIR-WRITE-OFF-INVALID` (422), `-OVER` (409), `-IMMUTABLE` (409); the procurement vocabulary 16 → 19 codes |

No existing step, route, code or table changed meaning.

## 4. The proof

`backend/tests/integration/test_grir_write_off.py` — **18 tests** against PostgreSQL 16.2, on a book that has
delivered 100 × 120.00 and accrued 12,000:

| Test | Asserts |
|---|---|
| `test_a_write_off_reverses_the_accrual_on_the_same_accounts` | after: `2100` = 0, `5000` = 0, bank = 0; the entry's legs read from the ledger are `(2100, DR 12,000)` and `(5000, CR 12,000)` |
| `test_the_schedule_and_the_ledger_still_agree_afterwards` | before: schedule 12,000 / ledger −12,000 / agrees; after: 0 / 0 / difference 0 / agrees, `0 open line(s)` |
| `test_a_partial_write_off_leaves_the_rest_accrued` | 20 released → 2,400 off the liability, 9,600 still accrued; the line prints `written_off 20`, `outstanding 80` |
| `test_the_write_off_is_dated_so_a_later_schedule_still_sees_it` | a schedule as at the 10th is 12,000 although the release is dated the 20th (ADR-0031) |
| `test_the_close_still_reconciles_after_a_write_off` | `GRIR_RECONCILED` PASSED: "ledger 0 against a schedule of 0 (0 open line(s), difference 0)"; the month closes |
| `test_more_than_is_outstanding_is_refused` | 120 against 100 → `PROC-GRIR-WRITE-OFF-OVER`, and nothing moved |
| `test_the_same_units_cannot_be_released_twice` | 60 + 40 pass, the third unit does not |
| `test_a_backdated_write_off_cannot_release_units_a_later_one_already_released` | the bound counts *everything ever released*, not only what is dated before the row |
| `test_a_write_off_needs_a_reason` | 4 characters → `PROC-GRIR-WRITE-OFF-INVALID` |
| `test_nothing_can_be_released_when_nothing_is_accrued` | undeclared tenant → `PROC-GRIR-NOT-DECLARED` |
| `test_a_write_off_into_a_closed_month_is_refused` | `FIN-PERIOD-CLOSED`, the accrual untouched |
| `test_the_database_refuses_a_journal_whose_legs_do_not_prove_the_row` | service bypassed, a real posted entry borrowed as proof → `PROC-GRIR-WRITE-OFF-INVALID` (the source binding, then the legs) |
| `test_app_rw_cannot_even_reach_an_update_or_a_delete` | `permission denied` — the first line of defence is the grant |
| `test_the_trigger_refuses_an_update_and_a_delete_even_with_a_grant` | read as the database owner: `UPDATE`, `DELETE`, `TRUNCATE` all `PROC-GRIR-WRITE-OFF-IMMUTABLE`, and the row survives |
| `test_the_write_off_is_listed_with_its_reason_and_journal` | the list carries the amount, the reason and the entry id |
| `test_the_write_off_is_audited` | `procurement.gr_ir.write_off` on the entity |
| `test_another_tenant_cannot_release_this_one_s_accrual` | another tenant's `PO-1` is not an order (`PROC-ORDER-UNKNOWN`); the accrual is untouched |
| `test_the_delivery_is_not_denied_to_release_the_accrual` | **the comparison the epic exists for**: after the release `received_quantity` is still 100 and the liability is 0 — where the old correction receipt would have said the goods never came |

`backend/tests/unit/test_grir_api.py` — **7 more**: the two routes exist, the release is human-only, an AI gets
403 without the service being called, `201` with the journal, the default date is the tenant's business day, a
short reason is 422 before the service runs, over-releasing is 409 with its code, and the list reads back.

Measured against `54f0401`: **18 of 18 fail** (`evidence/procurement/grir_write_off_before_e24.txt`).

## 5. Decisions

1. **A row, not a column** on `prc.purchase_order_line`: a quantity on a line cannot carry who, when, why and the
   journal (ADR-0012, and the reason `prc.control_account` is a row).
2. **The reversal, not income.** DR GR/IR / CR the order line's account. Nothing is earned by cancelling a debt
   that was never real.
3. **The order's price, exactly.** A different price restates the accrual instead of reversing it.
4. **Bounded by `received − billed − released`**, counting releases dated later as well as earlier.
5. **Two guards.** Immediate for the row's own arithmetic; deferred constraint trigger for the journal at commit,
   because the service writes the row while the entry is a draft and posts it in the same transaction. The service
   asks for the deferred proof with `SET CONSTRAINTS ALL IMMEDIATE` before it returns, so a refusal is a code and a
   sentence rather than a 500 escaping the transaction.
6. **Immutable**, by privilege and by trigger.
7. **Period lock and business day** apply as to any posting (ADR-0029).
8. **The schedule subtracts at its own date** and prints the released quantity (ADR-0031).
9. **Human-only** (ADR-0008).

## 6. Not in this epic, and named rather than half-built

* **D-92 — a write-off that turns out to be wrong cannot be undone.** The row is immutable and its entry may not be
  reversed (`prc.assert_grir_leg` refuses a `REVERSAL` that moves `2100`, by the same rule that refuses the
  reversal of any accrual entry). The follow-up is a *restore*: a signed write-off that puts the accrual back,
  bounded by what was released. Filed, not faked.
* **D-93 — who may release above an amount.** A maker-checker threshold on the release needs a policy decision
  (the amount, and who counts as a checker in a three-user tenant). Human-only and audited today.
* **No automatic aging write-off.** A job that frees money without a person is what ADR-0008 exists to prevent.

## 7. Corrections made while building

* **The guard first read a column that does not exist** (`l.order_line_account`; the line's account is
  `account_id`). Caught by applying the SQL to a real database before any test ran.
* **The bound was measured against the row itself.** The same function runs at commit, when the row is in the
  table: `written_off` for a first release of 100 read 100, so "100 units exceed the 0.0000 still accrued". The
  bound now excludes `w.id = NEW.id`, which is why the immediate and deferred passes can share one function.
* **E09's leg guard refused every write-off** — correctly, and this was the epic's biggest discovery: an entry that
  moves `2100` needs a document, and a write-off *is* one. `prc.gr_ir_expected` gained the third kind rather than
  the guard gaining an exception, so the account keeps one rule.
* **Posting order.** Posting the journal before inserting the row was tried first; it fails because the row is
  the document the leg guard reads. Row first, then post, then ask for the deferred proof — which is also the order
  a reader would expect.
* **The three new codes had no HTTP status**, so the route answered 500 and a test reached for the database where
  it should have had a 409. Found by the unit test, fixed in `_STATUS_BY_CODE`.
* **Four drift tests had to move, deliberately**: the procurement surface 16 → 18, the code vocabulary 16 → 19, the
  RLS harnesses' table count 6 → 7 and permission count 7 → 8, and the seed catalogue 45 → 46. Each one is the
  test doing its job; each edit is a sentence in the diff.
