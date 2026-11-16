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
| `grir_invariants.txt` | `backend/tests/rls/rls_grir.test.mjs` | 19 checks: the declaration is the sixth `prc` table, RLS-forced with one policy and no rows without tenant context; its five refusals (not a liability, the supplier control account, a re-point that still holds value, a withdrawal that still holds value, a declaration made after un-accrued deliveries); the pairing invariant in **both** directions; the leg recomputed from a receipt, from a bill's match rows, and refused for a hand-written journal; the four guards present by name |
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
