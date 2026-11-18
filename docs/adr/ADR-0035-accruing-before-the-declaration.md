# ADR-0035 — The deliveries that came before the declaration are accrued by a catch-up, in an open period

**Status:** accepted (epic E26). **Extends:** ADR-0019 (the GR/IR accrual), ADR-0012 (a decision is a row with a
person on it), ADR-0029 (the tenant's business day), ADR-0033 (the write-off), ADR-0034 (the restore).
**Amends:** ADR-0019's *"a declaration is made before the first delivery"* — the rule stays, its enforcement moves to
commit and gains an escape. **Supersedes:** nothing. **Closes:** D-61.

## Context

E09 built the accrual and refused the case it could not handle, in the guard itself:

> **D-61 — receipts taken before a declaration are never accrued.** The trigger refuses a declaration made after them,
> so a tenant cannot half-migrate. Severity: Low (greenfield). *A migration-time backfill that posts the accrual into an
> **open** period; doing it into a closed one is what the period lock exists to prevent.*

The refusal was correct — `prc.assert_control_account_valid` counted the receipt lines with no entry and said *"a GR/IR
account is declared before the first delivery, not after it"*. What E09 did not notice is that the sentence has no
second half. The states available to a tenant that received one pallet before deciding to accrue were:

1. **Un-receive the goods.** A correction receipt of −100 says the delivery never happened. It did happen; the pallet
   is on the dock. This is not a migration, it is a lie about stock, and E08's correction receipts are meant for
   mis-keys, not for enabling a feature.
2. **Declare the account in the past** by editing `prc.control_account.declared_at` — no product path exists, and the
   row is the audit record.
3. **Never turn the accrual on.** The tenant keeps a feature it cannot use, and the bill against that delivery debits
   `2100` into a *debit* balance: a prepayment the business does not have.

So the product was **stuck** — the same shape as D-92, with the same cure: a verb. Note what E09's own words imply: *"a
migration-time backfill"*. The act exists; nothing implemented it.

## Decision

**1. A catch-up is a row per order line, grouped by a batch.** `prc.gr_ir_catch_up` carries the line, the quantity, the
price, the amount, the accounting date, the reason, the journal and the person; `batch_id` names the migration so one
decision is one act, re-readable years later. One row per line because one journal per line is what the leg proof
needs — the same reasoning as E24's row-per-decision.

**2. It posts the accrual that was never made.** **DR the order line's own account, CR the declared GR/IR account**,
for `quantity × the order price`, rounded per line — exactly the legs a receipt's accrual posts (`build_receipt_accrual`),
only dated after the fact. This is the opposite direction to a restore (which is DR line / CR GR/IR too, but against a
write-off's release) and the opposite of a write-off (DR GR/IR / CR line). Four verbs now move this account and each
one names its document: a receipt accrues, a bill clears, a write-off releases, a restore puts back, a catch-up
accrues late. `prc.gr_ir_expected` gained a fifth arm, `PRC_GRIR_CATCH_UP`, returning `−amount` (signed like a
restore), so `prc.assert_grir_leg` accepts the entry through the comparison it already applies and a hand-written
journal against `2100` stays refused.

**3. It is bounded by the documents, not by the caller.** The bound is `prc.gr_ir_stranded(line)` — the receipt lines
that carry no entry — less what earlier catch-ups already claimed (`prc.gr_ir_caught_up`). A quantity larger than that
is `PROC-GRIR-CATCH-UP-OVER`; a line with nothing left is a refusal, not a silent no-op, so re-running a catch-up is
**idempotent by refusal**. The price is the order's, checked against the line, for the reason E24 checked it: a
receipt's accrual is `quantity × the agreed price`, and a catch-up is that accrual.

**4. The first-declaration refusal moves from INSERT to commit, and becomes a value question.** E09 counted receipts
with no entry; a catch-up needs the declaration that this check refuses, so the two could never happen. The check is now
`trg_control_account_stale`, a `DEFERRABLE INITIALLY DEFERRED` constraint trigger that asks *"does any line still hold
received quantity that was never accrued?"* at commit, net of catch-ups. Consequences:

* a declaration **alone** is still refused, with E09's code and sentence — the service asks the question at the door
  (`SET CONSTRAINTS prc.trg_control_account_stale IMMEDIATE`), so a caller sees `PROC-GRIR-ACCOUNT-INVALID` and not a
  500 from commit, and a direct SQL client is still refused at commit;
* a declaration **and** its catch-up commit together or not at all — one act, one transaction. The API therefore has
  one route, not two, and it takes the account to declare: `declare_account_code`. Two requests could not express this
  and asking a migrating tenant to fit it into one statement would be a support incident.
* a **partial** catch-up that would leave a line stranded cannot declare the account. The check asks about the tenant,
  not about the lines the caller remembered.

**5. An open period, and only an open period.** The date is the caller's or the tenant's business day (ADR-0029), and
the posting goes through `fin.service._find_period`, so a closed month answers `FIN-PERIOD-CLOSED` and nothing is
declared, accrued or written. This is D-61's own remedy, honoured literally: the lock is what stops a migration from
rewriting a reported month, and a catch-up is dated, not timeless.

**6. Human only, and audited.** `procurement.gr_ir.catch_up` (ADR-0008), because a catch-up declares an account and
writes the missing accrual into a period: the E09 decision taken for history. Reading what is stranded is
`procurement.orders.read` — an AI may see what is un-accrued and may never accrue it. Every row is an audit entry
(`procurement.gr_ir.catch_up`) carrying the batch, the line, the quantity, the amount, the date and the reason.

**7. Append-only.** `SELECT, INSERT` for `app_rw`; `UPDATE`, `DELETE` and `TRUNCATE` refused by trigger even for a
session that holds the grant. A catch-up is what was received and who said so; an edit would rewrite the proof of a
posted journal.

**8. A wrong catch-up is a write-off, not an edit.** If the goods were not really received, the release verb already
exists with its own bound, reason and journal (`ADR-0033`), and the pair leaves a complete record. No new correction
verb was invented for a mistake the product can already express.

**9. Nothing is back-filled automatically.** The migration makes the cure possible; a person decides whether to take
it, with a reason. A tenant with no stranded receipts sees no change but a new table and a deferred check that passes.

## Consequences

* D-61 is closed. A tenant that received goods before it declared an account can now accrue them — one row per line, one
  journal each, into an open period — and the reconciliation agrees afterwards (proved: a catch-up makes
  `reconcile()` agree at −12,000 against a 12,000 schedule, and the close's `GRIR_RECONCILED` step PASSES).
* The declaration's enforcement is one statement later than it was, and that is a real, if narrow, weakening: between
  the `INSERT` and the commit the declaration exists. It is invisible outside the transaction (nobody else can see it),
  so the only reader who could be misled is the code inside it — which is exactly the party that needs the escape.
* `prc.gr_ir_expected` has five arms and the GR/IR account has five kinds of document. The set is closed by
  `prc.assert_grir_leg`: anything else that moves `2100` is refused.
* One more permission, one more table, one more audit action, two more codes (`PROC-GRIR-CATCH-UP-INVALID`,
  `-OVER`) plus `-IMMUTABLE`. The procurement surface is 22 routes.

## Alternatives

**A backfill inside the migration itself** (`0019` posts the accruals for every tenant with stranded receipts). Refused:
it would write a liability into a period with no reason and no person, for every tenant at once, and the date it chose
would be the migration's, not the tenant's. D-61's remedy said *"a backfill that posts the accrual into an open
period"* — that is an act, and acts have reasons (ADR-0012).

**Relax the trigger and accrue nothing.** Then the bill against the pre-declaration delivery debits `2100` with no
credit behind it, the account sits in debit, and `GRIR_RECONCILED` reports a difference the product created itself.
Worse than the refusal.

**Declare first, catch up second, two routes.** Two transactions cannot satisfy a constraint that must hold at commit;
the second transaction's declaration would be refused by its own escape. The alternative is to leave the deferred check
off — i.e. to remove the guard — which trades a migration problem for a permanent hole.

**Re-use the write-off table with `kind = 'CATCH_UP'`.** Tempting by symmetry with E25 and wrong on the bound: a
write-off is bounded by what stands *outstanding* (received less billed less released) and a catch-up by what was
*never accrued* (received with no entry). Two different bounds, two different journals, two different permissions; one
table would have to explain in a `WHERE` clause which arithmetic applies. The audit question is different too — *what
did we let go* versus *what did we forget to accrue* — and a reader should not have to know a `kind` to ask it.

**Let the catch-up carry the whole tenant in one row** (a batch with no lines). Then the journals have no line to prove,
and a single wrong total is invisible; the per-line row is what makes the leg proof possible.

**Allow a catch-up into a closed period with an approval.** Considered and left to the owner policy that does not exist
yet (D-93): reopening a reported month is a bigger decision than a catch-up, and the period lock is the only thing the
product has that says so.
