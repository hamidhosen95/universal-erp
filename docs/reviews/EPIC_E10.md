# EPIC E10 — The procure-to-pay flow test: one month, proved whole

**Status: delivered.** No schema, no route, no permission, no error code changed. One file of tests,
one piece of evidence, one defect found and fixed.

---

## 1. What this epic existed to close

Not a defect: a gap in the proof. Every piece of procure-to-pay was tested, and each test compared a
layer to *its own* epic's idea of the numbers:

| Piece | Epic | Where it was proved |
|---|---|---|
| order → delivery → exact three-way match | E08 | 4 integration files, 2 harnesses |
| the GR/IR accrual, the schedule and the reconciliation | E09 | 2 integration files, 2 harnesses |
| maker-checker on four consequential actions | E07 | 1 integration file, 2 harnesses |
| bills, payments, withholding, aging, subledger parity | E06 | 2 integration files, 2 harnesses |
| statements, the recorded close, the period lock | E04b–E04d | 3 integration files |

**Nothing walked the chain.** No test in the repository started with a purchase order and ended with a
closed period and a cleared accrual, and no test asserted *the month's* figures as a whole. In a product
where every layer recomputes the truth rather than storing it twice, that is the gap that matters: two
layers can disagree and every file stays green.

## 2. The month

Acme Trading, November 2026, BDT. One supplier, one order, one line: **100 units of steel rod at 120 =
12,000**; expense `5000`, GR/IR `2100`, supplier control `2000`, tax withheld `2200`, bank `1010`,
capital `3000`.

| # | Date | Document | What happened | GR/IR | Payable | Expense | Bank |
|---|---|---|---|---|---|---|---|
| 1 | 31 Oct | Opening | `DR 1010 100,000 / CR 3000 100,000`; **October closed** | 0 | 0 | 0 | 100,000 |
| 2 | 2 Nov | `PO-1` | 12,000 — refused, asked for, approved by a second human, released | — | — | — | — |
| 3 | 5 Nov | `GRN-1` | 60 arrive | **7,200** | 0 | 7,200 | — |
| 4 | 10 Nov | `BILL-1` | 60 matched and posted | 0 | 7,200 | — | — |
| 5 | 12 Nov | `GRN-2` | 30 arrive | 3,600 | — | 10,800 | — |
| 6 | 15 Nov | `GRN-3` | 10 returned (corrects `GRN-2`) | 2,400 | — | 9,600 | — |
| 7 | 20 Nov | `BILL-2` | 10 matched and posted | **1,200** | 8,400 | — | — |
| 8 | 25 Nov | `PAY-1` | `BILL-1` settled, 2% withheld (144) | — | 1,200 | — | 92,944→ |
| 9 | 26 Nov | `PAY-2` | `BILL-2` settled, 2% withheld (24) | — | **0** | — | **91,768** |
| | **30 Nov** | | **closes — all five steps `PASSED`, period locked** ¹ | **1,200** | **0** | **9,600** | **91,768** |

**The 30 November position, by hand:** assets 91,768 (bank); liabilities 1,368 (GR/IR 1,200 + tax
withheld 168); equity 90,400 (capital 100,000 less the result). `91,768 = 1,368 + 90,400`. The trial
balance turns over 128,800 on each side (opening 100,000 + receipts 9,600 + bills 8,400 + payments
10,800) and its net balances are the figures above. The result is **−9,600** — the expense of eighty
units *received*, ten of which are still on the dock and not yet invoiced.

**December:** `BILL-3` (5 Dec) bills the last ten units and takes GR/IR to **0**; `PAY-3` settles it
(withholding 24); December's close reconciles at 0 and its result is nil. Then `PO-1` closes short with
a reason, because 20 units never arrived.

¹ E14 added a sixth step, `AR_RECONCILED`, to the same checklist. This record is kept as it was written; the P2P month now reports five `PASSED` and one `SKIPPED` (the tenant sells nothing), and the change is argued in ADR-0023 and `EPIC_E14.md`.

## 3. Where it is proved

`backend/tests/integration/test_p2p_flow.py` — 11 tests, 99 assertions, 11 expected refusals.

| Test | What it owns |
|---|---|
| `test_every_delivery_moves_the_accrual_by_the_amount_the_documents_say` | the four beat balances: −7,200 → 0 → −3,600 → −2,400 → −1,200, and that each document carries its own entry |
| `test_the_ledger_carries_the_month_at_thirty_november` | expense 9,600, payable 0, bank 91,768, withheld 168, GR/IR 1,200; trial balance turns over 128,800 each side and balances |
| `test_the_statements_carry_the_month_and_balance` | P&L −9,600; balance sheet 91,768 / 1,368 / 100,000 / −9,600 balanced; cash flow −8,232 reconciled; the account's five-line drill-down |
| `test_the_schedule_values_the_ten_units_still_on_the_dock` | schedule 1,200 = 10 × 120, difference 0, agrees; the three-way report says 100 / 80 / 70 |
| `test_the_supplier_is_settled_and_the_subledger_says_so` | subledger 0 **reconciled** against the ledger, aging empty, control account empty — after the payment |
| `test_the_month_closes_with_the_accrual_open_and_the_period_locks` | all five steps `PASSED` with a **non-zero** balance and difference 0; a late bill cannot post (`FIN-PERIOD-CLOSED`); a late delivery is refused (`PROC-PERIOD-CLOSED`); December still accepts |
| `test_december_clears_the_accrual_and_closes_at_zero` | GR/IR 0, bank 90,592, tax 192, December close at 0, December result nil, year result still −9,600 |
| `test_the_order_closes_short_with_a_reason_and_refuses_more_goods` | closing with quantity outstanding needs a reason; a closed order refuses goods |
| `test_the_month_refuses_a_short_cut_through_the_documents` | over-receipt, over-bill, an unmatched bill under a matching policy, a credit note offered for matching — and **no journal written** |
| `test_the_month_refuses_a_short_cut_through_the_approvals` | a payment above the threshold with no request, a second decision, a self-approval — and exactly one entry when the payment finally runs |
| `test_the_audit_trail_reads_like_the_story` | 15 audit events, in the order the month happened |

**The oracle is arithmetic by hand.** Every figure in those tests is a literal computed from the
documents; none is read back from the code under test. The reads used to fetch actuals are raw SQL
(`_signed_balance`) or the service a given test is about — never the one that produced the number.

## 4. What it found — one defect, fixed

**A receipt into a closed period answered in the wrong module's vocabulary.** With a GR/IR account
declared, `record_receipt()` builds the accrual before it inserts the receipt, so E09's period check
runs first and the caller receives:

```
FIN-PERIOD-CLOSED: period 2026-11 is closed
```

for an action that is a *delivery*. A tenant with no declaration gets `PROC-PERIOD-CLOSED` from the
receipt trigger. Same condition, two codes, decided by an unrelated setting — precisely the kind of
inconsistency a flow test exists to find, because each epic's own tests were right by their own
vocabulary.

**Fixed** in `app/procurement/service.py`: the accrual's `FIN-PERIOD-CLOSED` is translated at the
receipt boundary into `PROC-PERIOD-CLOSED` with a sentence naming the receipt. The flow test asserts
the procurement code for both declared and undeclared tenants (the undeclared case is
`test_procurement_receipts.py`, unchanged and still green). No route, code or schema changed —
`PROC-PERIOD-CLOSED` already existed for exactly this.

## 5. What it did not find, and why that is still a result

The crossings held on the first run — every figure above matched, and the only failures while building
the test were mistakes in *the test* (a trial balance read as net when it reports turnover; an aging
report refusing because no buckets were declared; a zero withholding named with an account). That is
the outcome a reviewer should expect from E08/E09's design, and it is worth naming what it means:

- the schedule and the ledger agree because both derive from `received_quantity` / `billed_quantity`,
  which `prc.recount_order_line()` owns — not because two implementations happened to match;
- the subledger reconciles at zero because the payment posts through the same allocation table the
  reconciliation reads;
- December's result is nil because the bill debits **GR/IR, not expense** — the E09 property, now
  checked in a month instead of in a fixture;
- the close passes with a non-zero accrual because the step *reconciles* rather than demanding zero
  (E09-5), now checked against statements that also had to balance.

## 6. Departures from the plan

| Planned | Built | Why |
|---|---|---|
| ~12 tests | **11** | the over-receipt/over-bill/credit-note refusals merged into one test; splitting them would have re-run the same setup four times for no additional proof |
| trial balance "debits 101,368 = credits 101,368" | **turnover 128,800 each side** | the plan conflated turnover with net balances; the figure was corrected in the plan, and the test asserts turnover *and* every net balance |
| an HTTP-level assertion | **none** | every integration test in this repository is service-level; adding a third level here would test the transport, not the month (E10-3) |
| `evidence/procurement/p2p_flow.txt` | **`integration_p2p_flow.txt`** | the platform-checks script runs without a database, so a file produced there would be eleven skips. The flow's evidence is produced where it can actually run |

## 7. Defects: none closed, none opened

| Defect | Status after E10 |
|---|---|
| **D-55** (goods received, not invoiced disappear) | unchanged — closed for a declaring tenant by E09; the flow now shows the month *with* the accrual and without |
| **D-60** (an accrual that will never reverse) | unchanged. `PO-1` closes short with **20 units never delivered and never received**, so nothing is stranded here; a stranded accrual is still only reported, never written off |
| **D-61** (pre-declaration receipts stay un-accrued) | closed by E26 (ADR-0035, `prc.gr_ir_catch_up`); this flow still declares before the first delivery, so the catch-up is not on its path |
| **D-62** (the account is tenant-wide) | unchanged — the same missing organisation model as D-51/D-59 |

No new defect is filed. The closed-period code inconsistency in §4 was a small, contained bug with an
existing code to answer with, so it was fixed rather than recorded.

## 8. Evidence and numbers

| | Before | After |
|---|---|---|
| Tests on PostgreSQL 16.2 | 732 | **743** (11 new) |
| Tests without a database | 479 passed / 253 skipped | **479 passed / 264 skipped** |
| Integration tests on PostgreSQL | 255 | **266** |
| Procurement + GR/IR bundle | 156 tests | **167 tests** (also in `pytest_procurement.txt`) |
| RLS harnesses | 21 | 21 (no DDL, so no harness change) |
| `ruff`, `ruff format --check`, `mypy --strict` | clean | clean (52 source files) |
| OpenAPI surface | 116 ops / 92 paths | unchanged |

Artefacts: `evidence/procurement/integration_p2p_flow.txt` (11 passed, with the month's test names),
the flow included in `evidence/procurement/integration_procurement.txt` and
`evidence/procurement/pytest_procurement.txt`, and every other evidence file regenerated unchanged.

## 9. The plan's decisions, answered

| # | Decision | Built |
|---|---|---|
| **E10-1** | What E10 is | A proof epic: tests, evidence, review. **No product change except the defect in §4** |
| **E10-2** | The oracle | Arithmetic by hand, literals in the tests; actuals read by raw SQL or by the service under test |
| **E10-3** | Level | Services, consistent with every other integration file |
| **E10-4** | Scope | One supplier, one order, two deliveries, one return, three bills, three payments, two closes |
| **E10-5** | The approval kernel inside the flow | Yes — the release and the larger payments go through it, and the refusals are part of the month |
| **E10-6** | Refusals inside the flow | Yes — eleven of them, each leaving the ledger untouched |
| **E10-7** | Where a defect goes | Fixed with a test (§4); nothing deferred |
| **E10-8** | The figures in the docs | §2 of this record, and the test's docstring, both carry the month |

## 10. What is left

The composition gap is closed for procure-to-pay. The open items are unchanged, and two of them are
waiting on a decision rather than on work:

1. **`E07-8` / `ORG-01` — multi-company.** It carries **D-62** (the GR/IR account is tenant-wide), and
   the same gap under D-51/D-59. This needs the owner's answer, not more code.
2. **A write-off for an accrual that will never reverse (D-60).** Needs a decision about who may write
   off and to which account; the schedule already reports the balance, so nothing is hidden meanwhile.
3. **The next phase of work**, in order of what a tenant would notice next: stock and valuation (which
   needs an item master — `PA-04`/`PA-03`, ~9 pw), or `PLT-13` scheduling so that the close, the aging
   and the accrual report can run on a timetable instead of on request.

What E10 does not claim: that a *user* can run this month through the API end to end. The HTTP surface
is covered contract by contract in `tests/api/` and `tests/unit/test_grir_api.py`; the flow proves the
accounting, and a browser-level walkthrough remains a later phase with the UI.
