# EPIC E26 — The deliveries that came before the declaration (D-61)

**Status: delivered.** The owner's standing instruction for this phase is *proceed through the upcoming phases without
confirmation*, so this document is the gate and the build proceeds on it. Every decision in §4 is the decision the
build makes; §7 records what had to be corrected while building.

**What this epic is.** E09 built the accrual and closed with a defect it filed rather than solved:

> **D-61 — receipts taken before a declaration are never accrued.** The trigger refuses a declaration made after them,
> so a tenant cannot half-migrate. Severity: Low (greenfield). *A migration-time backfill that posts the accrual into an
> **open** period; doing it into a closed one is what the period lock exists to prevent.*

Two epics on, the register entry was still open and the severity label was doing the work of an argument: greenfield
tenants were assumed not to have this problem. They do. Any tenant that pilots the dock before the finance team agrees
on the account has a pallet on the floor and no way to accrue it — and the three doors available are all bad:
un-receive the goods (a lie about stock), edit `declared_at` by hand (no product path), or leave the accrual off for
ever (and the bill then debits `2100` into a debit balance, a prepayment the business does not have).

## 1. The finding, reproduced before it was fixed

```text
5 November   100 × 120.00 received on PO-1 line 1, nothing declared
             → no entry, no accrual; ledger 2100 = 0; schedule 0
             → purchase_order_line says received 100

11 November  the finance team declares 2100
             → PROC-GRIR-ACCOUNT-INVALID: 1 order line(s) hold received quantity that was never accrued;
               a GR/IR account is declared before the first delivery, not after it

11 November  the supplier's bill arrives for 12,000
             → it can be matched (the line says received 100) and posted
             → DR 2100 12,000: the account it debits was never credited. Reconciliation: −12,000 against a
               schedule of 0, a difference the product created by refusing.
```

The refusal is right and the dead end is not. E09's own sentence — *"a migration-time backfill"* — is the specification.

## 2. The fix, in one sentence

**A catch-up is a row per order line, grouped by a batch, that posts the accrual the missing receipt would have made —
DR the order line's own account, CR the declared GR/IR account — bounded by the quantity the documents say was never
accrued, dated into an open period, and only possible in the same transaction as the declaration whose caveat it
clears.**

## 3. Scope

| In | Out |
|---|---|
| `prc.gr_ir_catch_up`, the guard, the immutability rule, the RLS policy and grants | Any automatic backfill at declaration — the migration makes the cure possible, a person takes it |
| `prc.gr_ir_stranded()` / `prc.gr_ir_caught_up()` — the bound recomputed from the documents | Any catch-up of quantity the documents do not say was stranded (no "trust me" quantities) |
| The declaration's stale-delivery refusal moved from `BEFORE INSERT` to a deferred constraint trigger, now value-aware and net of catch-ups | Reopening a closed period, with or without approval (D-93 territory) |
| `prc.gr_ir_expected`'s fifth arm, so E09's leg proof accepts the late accrual | A reversal of the catch-up's journal (`fin.reverse` keeps E09's rule about `2100`) |
| `grir.catch_up`, `grir.stranded_lines`, `grir.catch_up_list`; three routes; one new human-only permission; three codes | An approval threshold on a catch-up (D-93) |
| Integration ×19, unit ×9, harness invariants ×5 + a fifth load-bearing guard | A per-company GR/IR account (D-62, waiting on `ORG-01`) |

## 4. Decisions

1. **A new table, not a `kind` on the write-off.** The bounds differ (a write-off is bounded by what stands
   *outstanding*, a catch-up by what was *never accrued*), the journals differ (a write-off debits the account, a
   catch-up credits it), the permissions differ, and the audit question differs — *what did we let go* versus *what did
   we forget to accrue*. ADR-0032's *one implementation, parameterised* applies to a direction, not to two different
   arithmetics.
2. **One row per order line, one journal per line, one batch per act.** The leg proof works per document; a batch-level
   total would leave the journals unprovable and a single wrong total invisible.
3. **The bound is recomputed by the database, never supplied by the caller.** `prc.gr_ir_stranded` reads the receipt
   lines with no entry; the guard subtracts what earlier catch-ups claimed and refuses the excess. Re-running is a
   refusal (`nothing is stranded`), which is what makes the verb safe in a runbook.
4. **The declaration and the catch-up are one transaction.** The refusal becomes `trg_control_account_stale`, a
   `DEFERRABLE INITIALLY DEFERRED` constraint trigger that asks at commit whether any line still holds received
   quantity never accrued. `POST /gr-ir/catch-ups` therefore takes `declare_account_code`: two requests cannot satisfy
   a commit-time constraint whose escape is the second request.
5. **A lone declaration still fails at the door, with E09's code.** The service forces the check
   (`SET CONSTRAINTS prc.trg_control_account_stale IMMEDIATE`) inside the same try/except as the flush, so the caller
   gets `PROC-GRIR-ACCOUNT-INVALID` and a sentence rather than a 500 escaping the transaction. A direct SQL client is
   refused at commit, where the constraint is.
6. **An open period only.** The date is the caller's or the tenant's business day, and the posting goes through
   `_find_period`: a closed month answers `FIN-PERIOD-CLOSED` and the whole act rolls back. This is D-61's remedy
   honoured literally.
7. **Human only.** `procurement.gr_ir.catch_up` (ADR-0008): it declares an account and writes the missing accrual into a
   period — the E09 decision, taken for history. Reading what is stranded is `procurement.orders.read`, so an AI may
   see it and may not accrue it.
8. **Append-only.** `SELECT, INSERT` for `app_rw`; `UPDATE`/`DELETE`/`TRUNCATE` refused by trigger even for a session
   that holds the grant.
9. **A wrong catch-up is a write-off.** The release verb already carries a reason, a bound and a journal; no new
   correction verb is invented for a mistake the product can already express.
10. **No new trigger exempted anywhere.** `assert_grir_leg` learns the fifth kind through `gr_ir_expected`'s new arm and
    no exemption: a journal that moves `2100` still has to be a document's journal.

## 5. The proof the epic has to produce

| Claim | How it is proved |
|---|---|
| The accrual posts where it was missing | the ledger read from `fin.journal_line`: `5000` DR 12,000 / `2100` CR 12,000, dated the caller's date |
| The accounting is E09's, late | `reconcile()` agrees (−12,000 against 12,000) and the close's `GRIR_RECONCILED` step **PASSES** |
| The leg proof covers it | `prc.gr_ir_expected(…,'PRC_GRIR_CATCH_UP',…)` = −12,000 read from the database, and the arm is in the body |
| A lone declaration is still refused | `PROC-GRIR-ACCOUNT-INVALID`, "never accrued", nothing declared |
| The migration is one act | one transaction: declared **and** accrued, or neither (a partial catch-up leaves no declaration) |
| Re-running cannot double the liability | second catch-up `PROC-GRIR-CATCH-UP-INVALID`; row count, journal count and ledger unchanged |
| The bound is the documents' | 120 against 100 → `PROC-GRIR-CATCH-UP-OVER`, through the service **and** with the service bypassed |
| A reported month is not rewritten | `FIN-PERIOD-CLOSED`, and the attempt leaves nothing behind |
| The row is provable and is history | a DRAFT journal is refused at commit; a foreign journal is refused by name; `UPDATE`/`DELETE`/`TRUNCATE` refused by trigger and by grant |
| It is the tenant's and the person's | RLS forced with one policy, no rows without tenant context, an audit entry per row with the batch and the reason |

## 6. Rollout and blast radius

Additive: one table, one column-free function re-declaration, one deferred trigger on `prc.control_account`, three
routes, one permission, three codes. `prc.assert_control_account_valid` keeps every rule it had except the stale one,
which moves one statement later. Nothing is back-filled automatically, so an existing tenant's ledger is untouched until
somebody runs the act — and the act is refused, by design, if there is nothing stranded.

## 7. Corrections made while building

* **`SET CONSTRAINTS` did not resolve the trigger by bare name.** The first implementation of the "ask at the door"
  helper used `SET CONSTRAINTS trg_control_account_stale IMMEDIATE` and got `constraint "trg_control_account_stale" does
  not exist` — the constraint lives in `prc`, and `prc` is not on the application's `search_path`. Qualified
  (`prc.trg_control_account_stale`) it resolves. Found by the first integration run of
  `test_the_declaration_alone_is_still_refused_with_e09s_sentence`, which reported `INTERNAL` instead of E09's code.
* **The guard's check order had to change.** The first draft checked the bound before the journal's identity, so a row
  pointed at another document's journal was refused as `-OVER` whenever the line had no room left. Identity is now
  checked before value: a forged row is refused by name (`not the journal of catch-up …`) whatever its quantity, which
  is also the more useful sentence for a caller.
* **The seed file had to learn the permission.** `provision_tenant` grants every non-human-only permission to
  `AI_AGENT`, and `role_permission.permission_code` is a foreign key: without the `40_seed_permissions.sql` row every
  integration test failed at the tenant fixture with `TENANT-SLUG-TAKEN` (the service reports the wrong cause, and that
  is worth its own line in the register one day).
* **A test asserted a trigger that a grant had already refused.** The immutability test proved `PROC-GRIR-CATCH-UP-IMMUTABLE`
  through the runtime role and got `permission denied` — the correct answer, from the other layer. It now proves the
  trigger as the owner (`live_admin_url`) and the *absence of the grant* as `app_rw`, separately, which is the shape E24
  established.
* **One test was written as a `skip`, and removed.** A "selective catch-up on an already-declared tenant" test cannot
  exist — a declared tenant cannot hold stranded quantity, because the receipt guard accrues every receipt. Rather than
  ship a skipped test claiming coverage, the limitation is filed as **D-94** and the slot became a real test of the
  `PROC-GRIR-NOT-DECLARED` refusal that teaches the `declare_account_code` argument.
