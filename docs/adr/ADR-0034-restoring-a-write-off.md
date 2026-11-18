# ADR-0034 — A wrong write-off is corrected by a restore, in the same record

**Status:** accepted (epic E25). **Extends:** ADR-0033 (the write-off), ADR-0012 (a decision is a row with a person
on it), ADR-0029 (the tenant's business day), ADR-0031 (a report is about the day it names).
**Amends:** nothing. **Supersedes:** nothing. **Closes:** D-92.

## Context

E24 built the write-off and filed the trap it created, in the same breath:

> **D-92 — a write-off that turns out to be wrong cannot be undone.** The row is immutable and its entry may not be
> reversed (`prc.assert_grir_leg` refuses a `REVERSAL` that moves `2100`, by the same rule that refuses the reversal of
> any accrual entry). The follow-up is a *restore*.

Each of those refusals is right on its own: a write-off is history and an update would release a liability without an
act; a journal that moves the GR/IR account needs a document behind it. Together they leave a clerk with no door. A
write-off of 100 units that should have been 40 strands 60 units of received goods: they are on the line
(`received_quantity` 100), they are not accrued (the schedule subtracted 100), so the 60-unit bill that arrives on
Monday cannot be matched at all — `PROC-MATCH-OVER`, against a delivery the ledger has been told never happened. The
only remaining move is a manual journal into `2100`, which the same guard refuses. **The product is stuck, and being
stuck is worse than being wrong**: it teaches a person to work around the ledger, which is the failure mode every
guard in this schema exists to prevent.

## Decision

**1. One table, two kinds.** A restore is a row in `prc.gr_ir_write_off` with `kind = 'RESTORE'` and `restores_id`
naming the write-off it undoes. A second table would duplicate the guard, the policy, the immutability trigger and the
grants, and would turn `prc.gr_ir_written_off` into a union. This is ADR-0032's rule — *one implementation,
parameterised* — applied to a direction instead of a side. The table keeps the name of the act it was built for; `kind`
is what a reader consults.

**2. A restore names one write-off**, not "the line". A quantity against a line cannot answer *which decision was
wrong, and how much of it*; naming the row makes the correction as explicit as the mistake, and it is what allows the
bound to be exact.

**3. It mirrors the journal.** **DR the order line's own account, CR the GR/IR account** — the write-off reversed,
which is the accrual put back. `prc.gr_ir_expected` now returns a *signed* amount (`−amount` for a restore), so E09's
leg proof accepts the mirror entry through the same comparison it applies to everything else. The account keeps one
rule.

**4. Bounded twice, and by rows rather than by dates.** A restore may not exceed what the named write-off released,
nor what remains of it after earlier restores against the same row. It carries its own date, which orders the
schedule (ADR-0031) and is subject to the period lock (ADR-0029), but the bound is arithmetic and does not travel in
time: a backdated restore cannot exceed what stands released today.

**5. The same permission.** A restore needs `procurement.gr_ir.write_off`, human-only (ADR-0008). Releasing a
liability and putting one back are one authority used in two directions; a separate `procurement.gr_ir.restore` would
imply a tenant could hold one and not the other, which is a distinction without a difference. Both are audited, with
different action names (`procurement.gr_ir.write_off` / `procurement.gr_ir.restore`).

**6. Append-only, like the write-off.** `SELECT, INSERT` for `app_rw`; `UPDATE`, `DELETE` and `TRUNCATE` refused by
trigger even for a session that holds the grant. The mistake stays exactly as it was recorded; the correction is the
next entry in the record, not an edit of the last one.

**7. `written_off` becomes a net figure** in the open schedule: write-offs less restores, at the date the schedule
names. A line released by 100 and restored by 40 reads `written_off 40`, `outstanding 60` — and a line restored in
full comes back into the schedule, billable again.

**8. A restore of a restore is not a thing.** `restores_id` must name a `WRITE_OFF` row. Undoing a restore is writing
off again, which is the verb E24 already built, with the bound that goes with it.

## Consequences

* D-92 is closed. A wrong write-off is corrected by an appended, dated, named mirror entry, and the 60-unit bill it
  stranded can be matched on the same afternoon (proved: `test_a_restored_line_can_be_billed_again`).
* The write-off stays immutable, the GR/IR account keeps one rule, and the two directions cannot drift: they are one
  service function and one guard.
* `prc.gr_ir_written_off` and `prc.gr_ir_expected` change meaning from *a quantity released* to *a quantity standing
  released*. Both are internal helpers; the schedule and the reconciliation were the only readers, and both wanted the
  net figure. Nothing else in the product read them.
* A restore is a second opportunity to get it wrong, and the record shows both: an auditor reading the table sees
  `WRITE_OFF 100 (reason)`, then `RESTORE 60 (reason, restores_id)`. That is the whole point of the direction living in
  the same table.

## Alternatives

**Let the write-off row be edited.** The reason a write-off exists is that a liability moved; an edit would let the
number move with no act behind it, no journal, and no way to tell a correction from a mistake in the record. Refused
by grant and by trigger since E24, and not reopened.

**Reversal of the write-off's journal (`fin.reverse`).** Cheapest to build and wrong in one specific way: the reversal
would move the ledger back while the row still says 100 units were released, so the schedule and the ledger would
disagree by exactly the amount the correction was meant to fix, and the close would report it as a difference the
product created itself. Refused deliberately — the same reason E24 refused it.

**A negative-quantity write-off** (a write-off of −60). One column saved, and the sign would carry meaning a reader has
to know: `quantity > 0` is an invariant elsewhere, the bound would have to accept negatives, and the journal direction
would be inferred rather than stated. `kind` says it.

**A separate `prc.gr_ir_write_off_restore` table.** See decision 1. Also: the second table needs its own policy, its own
immutability trigger, its own grants, and a guard that repeats eighty lines — and the two would drift, which is the
failure ADR-0032 was written about.

**A `procurement.gr_ir.restore` permission.** A tenant with a clerk who may correct but not release is not a
configuration anybody asked for, and splitting the permission would not stop the correction being the same act. Named
here so a future reader knows it was considered.
