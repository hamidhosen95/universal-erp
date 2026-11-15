# Procurement evidence (epic E08)

Raw output of the procurement checks, captured by

```bash
./tools/run_platform_checks.sh          # the two harnesses and the pytest set
./tools/run_pg_integration_checks.sh    # the three integration files on real PostgreSQL
```

| File | Produced by | What it proves |
|---|---|---|
| `procurement_invariants.txt` | `backend/tests/rls/rls_procurement.test.mjs` (PGlite, PostgreSQL 18.6) | 52 checks on the canonical DDL: RLS enabled **and forced** on all five `prc` tables with one policy each, no `DELETE` except a draft order's lines, and every order/receipt/match rule refused by the database with the service bypassed |
| `procurement_control.txt` | `backend/tests/rls/rls_procurement_control.test.mjs` | 24 checks that the controls are the tenant's declaration and not code: the same bill posts, then is refused once `procurement.matching_required` is written; the fifth action kind is inert without a policy; **and each guard dropped to show it is load-bearing** |
| `pytest_procurement.txt` | the five procurement test files | 102 tests / 266 assertions — contracts, the 12 routes, orders, receipts, the match and both reports |
| `integration_procurement.txt` | the three procurement integration files on real PostgreSQL 16 | 58 tests through the runtime role, so RLS applies |

The negative controls are the point: a guard that is never shown failing is a guard nobody has
tested. Every refusal in `procurement_invariants.txt` has a counterpart in
`procurement_control.txt` where the object that raises it is removed and the violation then
succeeds (or is caught by the layer behind it, which is stated where it happens).
