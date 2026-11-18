# Procurement evidence (epics E08, E09 and E10)

Raw output of the procurement checks, captured by

```bash
./tools/run_platform_checks.sh          # the four harnesses and the pytest set
./tools/run_pg_integration_checks.sh    # the six integration files on real PostgreSQL
```

## E08 — procurement slice 1

| File | Produced by | What it proves |
|---|---|---|
| `procurement_invariants.txt` | `backend/tests/rls/rls_procurement.test.mjs` (PGlite, PostgreSQL 18.6) | 54 checks on the canonical DDL: RLS enabled **and forced** on all six `prc` tables with one policy each (it was five; E09's `control_account` is picked up by the same loop), no `DELETE` except a draft order's lines and a clean declaration, and every order/receipt/match rule refused by the database with the service bypassed |
| `procurement_control.txt` | `backend/tests/rls/rls_procurement_control.test.mjs` | 24 checks that the controls are the tenant's declaration and not code: the same bill posts, then is refused once `procurement.matching_required` is written; the fifth action kind is inert without a policy; **and each guard dropped to show it is load-bearing** |
| `pytest_procurement.txt` | the ten procurement, GR/IR and flow test files | 167 tests — contracts, the 16 routes, orders, receipts, the match, both reports, the accrual, the tolerance boundary and the month |
| `integration_procurement.txt` | the six integration files on real PostgreSQL 16 | 93 tests through the runtime role, so RLS applies |

## E09 — the GR/IR accrual

| File | Produced by | What it proves |
|---|---|---|
| `grir_invariants.txt` | `backend/tests/rls/rls_grir.test.mjs` | 27 checks: the declaration is the sixth `prc` table and the write-off the seventh, both RLS-forced with one policy and no rows without tenant context; the write-off is `SELECT, INSERT` for the runtime role and carries four triggers, the journal proof among them deferred to commit; its five refusals (not a liability, the supplier control account, a re-point that still holds value, a withdrawal that still holds value, a declaration made after un-accrued deliveries); the pairing invariant in **both** directions; the leg recomputed from a receipt, from a bill's match rows, and refused for a hand-written journal; the four guards present by name |
| `grir_control.txt` | `backend/tests/rls/rls_grir_control.test.mjs` | 13 checks: two tenants, the same delivery, **an undeclared tenant posts no accrual and a declared one posts exactly one** — then each of the four guards dropped inside a transaction, the same statement accepted, rolled back, so the refusal is attributed to that object and to nothing else |

The negative controls are the point: a guard that is never shown failing is a guard nobody has
tested. Every refusal in `grir_invariants.txt` has a counterpart in `grir_control.txt` where the
object that raises it is removed and the violation then succeeds (or is caught by the layer behind
it, which is stated where it happens).

## E10 — the procure-to-pay month

| File | Produced by | What it proves |
|---|---|---|
| `integration_p2p_flow.txt` | `backend/tests/integration/test_p2p_flow.py` on real PostgreSQL 16 | 11 tests, 99 assertions: one November from a purchase order to a closed period — the accrual at every beat (7,200 → 0 → 3,600 → 2,400 → 1,200), expense 9,600, bank 91,768, tax withheld 168, subledger zero **reconciled**, the schedule 1,200 against the ledger with a difference of 0, a cash flow of −8,232 that reconciles, a balance sheet that balances, all five close steps `PASSED` with the accrual **open**, the period locked against a late bill and a late delivery, eleven refusals that each leave the ledger untouched, and December clearing the account to zero |

The figures in that file are arithmetic done by hand from the documents and written into the test as
literals; nothing is read back from the service under test. `docs/reviews/EPIC_E10.md` §2 is the same
month on one page, so a reader can check the test against the plan.

## E24 — releasing an accrual that will never reverse (D-60)

| File | Produced by | What it proves |
|---|---|---|
| `grir_write_off.txt` | `tests/integration/test_grir_write_off.py` on real PostgreSQL 16.2 | 18 tests on a book that delivered 100 × 120.00 and accrued 12,000: the release reads in the ledger as `2100` DR 12,000 / `5000` CR 12,000 and leaves both at 0 with the bank untouched; the schedule drops to 0 and still **agrees** with the ledger (`difference 0`, `0 open line(s)`); `GRIR_RECONCILED` PASSES and the month closes; a partial release of 20 leaves 9,600 accrued and prints `written_off 20 / outstanding 80`; a schedule as at the 10th is unmoved by a release dated the 20th; over-release (including a *backdated* one after a full release), a short reason, an undeclared tenant, a closed month, a borrowed journal, another tenant's order, and `UPDATE`/`DELETE`/`TRUNCATE` — each refused with its code, the accrual untouched — and, last, that `received_quantity` is still 100 when it is over: the delivery is not denied |
| `grir_write_off_before_e24.txt` | the same file against `54f0401` | **18 of 18 fail**: there is no `prc.gr_ir_write_off`, no `grir.write_off`, and no route. The defect is an absent verb, so the before-state has nothing to call |
| `grir_invariants.txt` | `backend/tests/rls/rls_grir.test.mjs` | five new checks: the write-off is the seventh `prc` table, RLS enabled **and forced** with exactly one policy, no rows without tenant context, the runtime role holds `INSERT,SELECT` and nothing else, four triggers by name, and the journal proof is `DEFERRABLE INITIALLY DEFERRED` |

## E25 — undoing a write-off (D-92)

| File | Produced by | What it proves |
|---|---|---|
| `grir_write_off_restore.txt` | `tests/integration/test_grir_write_off.py` + `tests/unit/test_grir_api.py` on real PostgreSQL 16.2 | 28 + 29 tests, of which ten and six are the restore's: 60 of 100 units put back brings 7,200 back (`5000` DR / `2100` CR, read from the ledger), leaves the schedule at 7,200 with `written_off 40` and `outstanding 60`, and **agrees**; over-restore names the 40 that is left; two restores exhaust a write-off exactly while the write-off row still reads 100; a restore of a restore, a short reason, another tenant's write-off and a hand-written restore pointed at another line are each refused with their code; and a 60-unit bill that `PROC-MATCH-OVER` used to refuse is matched and posted — the accrual clears and the schedule empties |
| `grir_write_off_restore_before_e25.txt` | the same two files against `3467b77` | **17 fail**: the sixteen new tests plus the route-inventory contract test corrected to nineteen routes. There is no `kind`, no `restores_id`, no `grir.restore` and no route |
| `grir_invariants.txt` | `backend/tests/rls/rls_grir.test.mjs` | three new checks (27 in all): the release carries `kind` and `restores_id`, the constraint that ties them together is present by name, and `prc.gr_ir_written_off` is signed — a restore subtracts from what stands released |
