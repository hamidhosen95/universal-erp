# EPIC E25 — Undoing a mistake

**Delivered 18 November 2026.** Gate: `EPIC_E25_RESTORE_A_WRITE_OFF_PLAN.md` (status: delivered). Decision record:
**ADR-0034** (extending ADR-0033, ADR-0012, ADR-0029, ADR-0031). Engine chapter: `docs/finance/ACCOUNTING_ENGINE.md`
§31. Evidence: `evidence/procurement/grir_write_off_restore.txt`,
`evidence/procurement/grir_write_off_restore_before_e25.txt`, `evidence/procurement/grir_invariants.txt`.

## What the epic is

E24 added the write-off and filed the trap it created, in as many words: **D-92 — a write-off that turns out to be
wrong cannot be undone.** Every refusal behind that trap is right on its own — the row is immutable, the entry may not
be reversed, a manual journal into `2100` is refused by the leg proof — and together they left a clerk with no door.

```text
recorded        write-off 100 × 120.00          DR 2100 12,000 / CR 5000 12,000
true            40 will never be invoiced, 60 will
product said    received 100, billed 0, released 100 → outstanding 0, nothing billable
the 60-unit bill PROC-MATCH-OVER, against a delivery the ledger was told never happened
the clerk       UPDATE refused, DELETE refused, reversal refused, manual journal refused
```

**The product was stuck, and being stuck is worse than being wrong**: it teaches a person to work around the ledger,
which is the failure mode every guard in this schema exists to prevent. This epic gives the clerk a door.

## The fix

A restore is a row in the same table — `kind = 'RESTORE'`, `restores_id` naming the write-off it undoes — and a posted
journal that mirrors it: **DR the order line's own account, CR the GR/IR account**, for `quantity × the write-off's
price`.

| Where | Change |
|---|---|
| `sql/104_gr_ir_write_off_restore.sql` | `kind` (`WRITE_OFF` \| `RESTORE`) and `restores_id` on `prc.gr_ir_write_off`, with the check that binds them; `prc.gr_ir_written_off` becomes **signed** (what stands released, not what was ever released); `prc.gr_ir_expected` returns a **signed** amount so the leg proof accepts the mirror entry; `prc.assert_gr_ir_write_off_valid` gains the `RESTORE` arm — the named write-off must be on this line and this tenant, the price must be its price, and the quantity must fit inside what it released |
| `migrations/versions/0018_gr_ir_restore.py` | `0017 → 0018`; downgrade refused without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` (it deletes the restores and returns D-92), then re-applies `103` so the three function bodies go back to exactly what E24 shipped |
| `app/procurement/grir.py` | `restore(...)`; `_record_release_in_session` — **one** implementation for both directions, so the legs, the proof at commit and the audit cannot drift; `WriteOff.kind` / `.restores_id`; the list reports both kinds |
| `app/procurement/schemas.py`, `api.py` | `GrirRestoreCreate`; `POST /procurement/gr-ir/write-offs/{id}/restores` — **19 procurement routes**, from 18 |
| `app/platform/errors.py` | `PROC-GRIR-RESTORE-INVALID` (422), `PROC-GRIR-RESTORE-OVER` (409); the vocabulary 19 → 21 |

**No new permission.** The restore needs `procurement.gr_ir.write_off`, human-only (ADR-0008): releasing a liability
and putting one back are one authority in two directions, and a separate permission would imply a tenant could hold
one without the other (ADR-0034 §5, with the alternative named).

## The proof

`backend/tests/integration/test_grir_write_off.py` — **10 new tests** (28 in the file), PostgreSQL 16.2:

| Test | Asserts |
|---|---|
| `test_a_restore_puts_the_accrual_back` | restoring 60 of 100 brings 7,200 back — the ledger legs read `5000` DR 7,200 / `2100` CR 7,200 — the schedule is 7,200 with `written_off 40`, `outstanding 60`, and the reconciliation **agrees** |
| `test_a_restore_is_bounded_by_the_write_off_it_undoes` | 60 then 50 against 100 → `PROC-GRIR-RESTORE-OVER` naming the 40 left; nothing moved |
| `test_a_write_off_can_be_restored_in_parts` | 60 + 40 exhaust it, the line is fully accrued again, and the write-off row still reads 100 |
| `test_a_restore_of_a_restore_is_refused` | `PROC-GRIR-RESTORE-INVALID`: "undoing a restore is writing off again" |
| `test_a_restore_needs_a_reason` | four characters → `PROC-GRIR-RESTORE-INVALID` |
| `test_another_tenant_cannot_restore_this_one_s_write_off` | RLS first: "does not exist in this tenant"; the accrual untouched |
| `test_a_restore_must_name_a_write_off_on_the_same_line` | the guard, service bypassed: "is on another order line" |
| `test_a_restored_line_can_be_billed_again` | **the point of the epic** — a 60-unit bill is matched and posted, the accrual clears, the schedule empties, and the reconciliation agrees; before E25 that bill was `PROC-MATCH-OVER` |
| `test_a_restore_is_dated_like_any_posting` | a schedule as at the 10th is unmoved by a restore dated the 20th; a closed month refuses it |
| `test_the_release_list_carries_both_directions` | the list carries `kind` and `restores_id` for both |

`backend/tests/unit/test_grir_api.py` — **6 more**: the route exists and needs the write-off's permission, an AI gets
403 with the service never called, `201` carries the journal and the `kind`, the default date is the tenant's business
day, a short reason is 422 before the service runs, and over-restoring is `409` with `PROC-GRIR-RESTORE-OVER`.

Measured against `3467b77`: **17 fail** — the sixteen new tests and the route-inventory contract test, which is
corrected to nineteen routes rather than weakened (`evidence/procurement/grir_write_off_restore_before_e25.txt`).

**Three new RLS-harness invariants** (27 in the GR/IR file): the release carries `kind` and `restores_id`, the
constraint binding them is present by name, and `prc.gr_ir_written_off` is signed.

## What was learned

**A fixed defect can create the next one, and the register is where that is written down.** E24 filed D-92 in the same
paragraph that delivered the write-off, with the shape of the follow-up already named. That is the second time in
three epics that an honest "what this does not do" sentence became the next epic's specification (D-90 → E23 was the
first).

**Immutability and provability are not the same rule, and a product needs the space between them.** Every guard that
made E24 safe — the immutable row, the leg proof, the refusal of a reversal — was individually correct. Together they
produced a state with no exit. The fix was not to relax one of them but to add a verb with its own proof, in the same
record and bounded by the act it corrects.

**One implementation, two directions.** The restore posts the same journal shape with the sign flipped, through the
same function and the same guard. Writing it as a second copy would have been faster, and would have been the third
time in this programme that two copies drifted (E19's writers, E23's subledger steps, now this). The cost was one
`kind` arm and a `sign` variable; the benefit is that a change to the proof reaches both.

## Open, and not touched here

**D-93** (who may release or restore above an amount — a maker-checker threshold needs your policy), **D-61** (receipts
taken before a declaration are never accrued), **D-73** (`MEMBER` holds no `platform.job.read`), D-66's
`/health/scheduler` half, email transport unproven — and **E07-8 / `ORG-01`** (multi-company, carrying D-62), which
needs your decision rather than more code.
