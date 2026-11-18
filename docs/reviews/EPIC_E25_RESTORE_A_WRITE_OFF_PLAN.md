# EPIC E25 — Undoing a mistake: the restore (D-92)

**Status: delivered.** The owner's standing instruction for this phase is *proceed through the upcoming
phases without confirmation*, so this document is the gate and the build proceeds on it. Every decision in §5 is the
decision the build makes; §7 records what had to be corrected while building.

**What this epic is.** E24 built the write-off and filed the trap it created, in as many words:

> **D-92 — a write-off that turns out to be wrong cannot be undone.** The row is immutable and its entry may not be
> reversed (`prc.assert_grir_leg` refuses a `REVERSAL` that moves `2100`, by the same rule that refuses the reversal
> of any accrual entry). The follow-up is a *restore*: a signed row that puts the accrual back, bounded by what was
> released, and it is named rather than half-built.

That is a defect this programme created four hours ago, and it is the worst shape a defect can take: **an act that
changes the balance sheet, with no way to correct it.** A clerk writes off 100 units, discovers on the same afternoon
that 60 of them were invoiced after all, and the product offers three doors, all closed — `UPDATE` is refused by grant
and trigger, `DELETE` is refused by grant and trigger, and reversing the journal is refused by the leg proof that keeps
the account honest. The only remaining move is a manual journal into `2100` — the adjustment nobody decided that
ADR-0033 exists to prevent — which `assert_grir_leg` also refuses. The product is *stuck*, and being stuck is worse
than being wrong: it teaches a person to work around the ledger.

## 1. The finding

```text
20 November   write-off 100 × 120.00 on PO-1 line 1        DR 2100 12,000 / CR 5000 12,000
              (reason: "supplier waived the balance")
20 November   the supplier invoices 60 of them after all
              → the 60 units are still on the dock, still received, and no longer accrued
              → the bill cannot be matched: 60 units would be matched to an accrual that is not there
                (prc.assert_grir_leg refuses it: the entry would debit 2100 against documents that
                 account for nothing)
```

`prc.purchase_order_line` still says `received 100 / billed 0`; the schedule is silent because
`prc.gr_ir_written_off` subtracts 100; the ledger holds no accrual. A bill for the 60 then has nowhere to go, and the
close reports nothing, because everything agrees with everything.

The bound that E24 wrote is exactly the diagnostic: `received − billed − released` is now **0**, and the 60 units that
arrived will never be billable again.

## 2. The fix, in one sentence

**A restore is a row in the same table (`kind = 'RESTORE'`) that names the write-off it undoes, bounded by what that
write-off released and what has already been restored against it, and a posted journal that mirrors it — DR the order
line's own account, CR the GR/IR account.**

## 3. What is built

| Where | Change |
|---|---|
| `backend/sql/104_gr_ir_write_off_restore.sql` | `kind` (`WRITE_OFF` \| `RESTORE`) and `restores_id` on `prc.gr_ir_write_off`, with the check that ties them together; `prc.gr_ir_written_off` becomes **signed** (a restore subtracts from what was released); `prc.gr_ir_expected` returns the signed amount for both kinds, so the leg proof accepts a restore's mirror entry; `prc.assert_gr_ir_write_off_valid` gains the `RESTORE` arm — the referenced write-off must be on this line and this tenant, the price must be the write-off's, and the quantity must fit inside what that write-off released | 
| `backend/migrations/versions/0018_gr_ir_restore.py` | `0017 → 0018`; downgrade refused without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` (it would delete the restores and re-strand the accruals they put back), and then restores E24's three function bodies so the semantics go back exactly |
| `backend/app/procurement/grir.py` | `restore(...)`, `WriteOff.kind` / `.restores_id`, `write_off_list` reports both kinds; the schedule prints the **net** released | 
| `backend/app/procurement/schemas.py`, `api.py` | `GrirRestoreCreate`, `POST /procurement/gr-ir/write-offs/{id}/restores` — **19 procurement routes**, from 18 |
| `backend/app/platform/errors.py` | `PROC-GRIR-RESTORE-INVALID` (422), `PROC-GRIR-RESTORE-OVER` (409); the vocabulary 19 → 21 |

**No new permission.** The restore needs `procurement.gr_ir.write_off`, the human-only permission E24 added, and the
reason is a decision rather than an oversight — see §5.3.

## 4. The proof

`backend/tests/integration/test_grir_write_off.py` grows the restore's own block; **9 new tests** on the same book
(100 × 120.00 delivered, 12,000 accrued):

| Test | Asserts |
|---|---|
| `test_a_restore_puts_the_accrual_back` | write off 100, restore 60 → `2100` back to −4,800, `5000` to 4,800, the schedule 4,800 and `agrees`; the ledger legs read `5000` DR 7,200 / `2100` CR 7,200 |
| `test_a_restore_is_bounded_by_the_write_off_it_undoes` | 60 + 50 against a write-off of 100 → `PROC-GRIR-RESTORE-OVER`, nothing moved |
| `test_a_restore_cannot_exceed_what_is_still_released` | two restores of 60 and 40 pass; a third unit is refused |
| `test_a_write_off_cannot_be_restored_by_another_tenants_restore` | another tenant's write-off id is not a write-off (RLS), refused |
| `test_a_restore_must_name_a_write_off_on_the_same_line` | a `RESTORE` row pointed at a write-off on another line is refused |
| `test_a_restore_needs_a_reason` | 4 characters → `PROC-GRIR-RESTORE-INVALID` |
| `test_a_restored_line_comes_back_into_the_schedule` | after a full restore the line is open again at 12,000 and can be matched — the 60-unit bill the epic exists for |
| `test_the_close_reconciles_with_a_write_off_and_its_restore` | `GRIR_RECONCILED` PASSED with the netted schedule, the month closes |
| `test_a_restore_is_dated_like_any_posting` | a schedule as at the 10th is not moved by a restore dated the 20th; a closed month refuses it |

`backend/tests/unit/test_grir_api.py` — **5 more**: the route exists, human-only, an AI gets 403 without the service
being called, `201` carries the journal and the kind, a short reason is 422 before the service runs.

Measured against `3467b77`: **14 of 14 fail** (the 9 integration and the 5 unit/API).

## 5. Decisions

1. **One table, two kinds, one guard.** A restore is a row in `prc.gr_ir_write_off` with `kind = 'RESTORE'` and
   `restores_id` naming the act it undoes. A second table would duplicate the guard, the policies, the immutability
   trigger and the grants, and would make `prc.gr_ir_written_off` a union — the E23 precedent ("one implementation,
   parameterised by side") applied to a direction instead of a side.
2. **The restore names one write-off**, not "the line". A quantity against a line cannot answer "which decision was
   wrong, and how much of it"; naming the row makes the correction as explicit as the mistake.
3. **The same permission.** Releasing a liability and putting one back are the same authority used in two directions;
   a separate `procurement.gr_ir.restore` would imply a tenant could have one and not the other, which is a distinction
   without a difference. It stays human-only (ADR-0008).
4. **The mirror journal.** DR the order line's account, CR the GR/IR account — the write-off reversed, which is the
   accrual restored. `prc.gr_ir_expected` returns a *signed* amount, so E09's leg proof accepts it without an
   exemption, exactly as it accepted the write-off.
5. **Bounded twice**: by what the named write-off released, and by what has not already been restored against it. The
   date bounds neither — a restore is an accounting act, not a time machine (ADR-0029/ADR-0031 apply to the schedule).
6. **Append-only, like the write-off.** `SELECT, INSERT`; `UPDATE`, `DELETE`, `TRUNCATE` refused by trigger. A restore
   is not an edit of the mistake, it is the next entry in the record.
7. **The schedule prints the net.** `written_off` becomes signed, so a line that was written off and restored reads
   `written_off 40` with `outstanding 60` — and comes back into the schedule when the net reaches zero.

## 6. Not in this epic, and named rather than half-built

* **D-93 — who may release above an amount.** Unchanged: a maker-checker threshold needs an owner policy.
* **A restore of a restore** is not a thing, and the guard says so: `restores_id` must name a `WRITE_OFF` row. Undoing a
  restore is writing off again, which is the verb E24 already built.
* **Reversing a write-off's journal directly** stays refused. A restore is the correction path, and the ledger keeps one
  rule about what may move `2100`.

## 7. Corrections made while building

* **The model columns first landed on two other tables.** A blind text replacement matched the same
  `order_line_id` + `quantity` pair in `GoodsReceiptLine` and `InvoiceMatch`, so the ORM started inserting `kind` into
  `prc.goods_receipt_line`. Found by the first integration run (`column "kind" of relation "goods_receipt_line" does not
  exist`), fixed by moving the block to `GrIrWriteOff` alone. The lesson is the one this programme already had written
  down: scripted edits on models need a class-scoped boundary, not a text pattern.
* **The restore's arithmetic was wrong in the first draft of its own test.** 60 of 100 units restored is 7,200 back onto
  the accrual, not 4,800 — the expectation had mixed "60 units outstanding" with "40 units still released". The
  requirement is exact: `written_off 40`, `outstanding 60`, `value 7,200`.
* **`apply_sql_files` is not idempotent on an existing database** (`96_procurement.sql` creates triggers without a
  preceding `DROP`), so the new file was applied on its own while iterating; the migration is the supported path.
* **The route-inventory test** asked for `paths[...]["POST"]`; FastAPI's OpenAPI document keys methods in lower case.
* **Two imports** were needed by the new tests (`bill`, `proc`) — the write-off file had never matched a bill before.

The build also confirmed a design decision by measurement rather than by argument: `prc.gr_ir_expected` returning a
*signed* amount was enough for E09's leg proof to accept the mirror entry, and no exemption was needed anywhere in
`assert_grir_leg`.
