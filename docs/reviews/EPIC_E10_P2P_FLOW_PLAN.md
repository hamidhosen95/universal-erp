# EPIC E10 — The procure-to-pay flow test: one month, proved whole

**Status: approved to build.** The owner instruction for this phase is *proceed through the upcoming
phases without confirmation*, so this document is the gate and the build proceeds on it. The
decisions in §8 are answered with a recommendation each.

**What this epic exists to close.** Not a defect in the product — a gap in the *proof*. Every piece of
procure-to-pay now exists and each piece is tested:

| | Epic | Tests |
|---|---|---|
| order → receipt → exact three-way match | E08 | 4 integration files, 2 harnesses |
| the GR/IR accrual and its reconciliation | E09 | 2 integration files, 2 harnesses |
| the approval kernel on four consequential actions | E07 | 1 integration file, 2 harnesses |
| payables, payments, withholding, aging, subledger parity | E06 | 2 integration files, 2 harnesses |
| statements, the recorded close, the period lock | E04b–E04d | 3 integration files |

**Nothing walks the chain.** No test in the repository starts with a purchase order and ends with a
closed period and a cleared accrual, and no test asserts the *month's* numbers as a whole. That
matters for a reason that is specific to this product: every layer here recomputes the truth rather
than storing it twice — the receipt accrual, the bill's reversal, the schedule, the subledger, the
statements. Each recomputation is tested against *its own* epic's idea of the numbers. If two of them
disagree, every file stays green and the tenant's month is wrong.

So E10 is a **proof epic**: no schema, no routes, no codes, no permissions. Its deliverable is a
month, walked end to end, with **one hand-computed oracle** that every layer is checked against.

---

## 1. The oracle, and why it is arithmetic by hand

The single most important design decision in this epic: **the expected figures are literals in the
test, computed by a human from the documents, not re-derived from the services under test.**

A test that asks `grir.open_schedule()` what the open value is and then asserts that the ledger agrees
proves only that one implementation agrees with itself. E09 already made this point for the schedule
(AC7 checks it against a raw SQL sum written by a different author). E10 extends it: the month's
figures below were computed from the purchase order and the documents alone, before any code ran, and
each layer is compared to them.

## 2. The month

Acme Trading, November 2026, BDT. Opening: capital 100,000 in the bank, October closed. One supplier,
one order, one line: **100 units of steel rod at 120 = 12,000**, account `5000` (expense), GR/IR at
`2100`, supplier control at `2000`, tax withheld at `2200`, bank at `1010`, capital at `3000`.

| # | Date | Document | What the documents say | GR/IR | Payable | Expense | Bank |
|---|---|---|---|---|---|---|---|
| 1 | 31 Oct | Opening | `DR 1010 100,000 / CR 3000 100,000`, October closed | 0 | 0 | 0 | 100,000 |
| 2 | 2 Nov | `PO-1` | 100 × 120 = **12,000**; a second human releases it | — | — | — | — |
| 3 | 5 Nov | `GRN-1` | 60 arrive | **+7,200** | 0 | 7,200 | — |
| 4 | 10 Nov | `BILL-1` | 60 billed, matched, posted | −7,200 | +7,200 | — | — |
| 5 | 12 Nov | `GRN-2` | 30 arrive | +3,600 | — | 3,600 | — |
| 6 | 15 Nov | `GRN-3` | 10 returned (correction of `GRN-2`) | −1,200 | — | −1,200 | — |
| 7 | 20 Nov | `BILL-2` | 10 billed, matched, posted | −1,200 | +1,200 | — | — |
| 8 | 25 Nov | `PAY-1` | `BILL-1` settled, 2% withheld (144) | — | −7,200 | — | −7,056 |
| 9 | 26 Nov | `PAY-2` | `BILL-2` settled, 2% withheld (24) | — | −1,200 | — | −1,176 |
| | **30 Nov** | | **the month closes** | **1,200 credit** | **0** | **9,600** | **91,768** |

**The 30 November balance sheet, by hand:** assets 91,768 (bank); liabilities 1,368 (GR/IR 1,200 +
tax withheld 168); equity 90,400 (capital 100,000 less the result). `91,768 = 1,368 + 90,400`. Trial
balance: debits 101,368 = credits 101,368. The result is **−9,600**, and — the point of E09 — it is
the expense of *eighty units received*, seven of which are not yet invoiced.

**December:** `BILL-3` on 5 Dec bills the last 10 units (1,200) and clears the accrual; `PAY-3`
settles it (withholding 24). The December close is `GRIR_RECONCILED` at **0**. Then `PO-1` closes
short, with a reason, because 20 units never arrived.

## 3. What the flow proves that the epics cannot

1. **The numbers cross layers.** The receipt's accrual, the ledger's balance, the valued schedule,
   the close's verdict, the trial balance, the balance sheet and the cash-flow reconciliation are one
   set of figures seen seven ways.
2. **The state machine cannot be short-circuited** — release without approval, post an unmatched
   bill, over-receive, over-bill, pay above the threshold, post into a closed month, receive against a
   closed order: each is refused *inside a working month*, and a refused step changes nothing.
3. **The month is auditable as a narrative.** The audit log, read in order, is the story: order
   raised, release asked for, release decided, order released, goods received, bill matched, bill
   posted, payment allocated, period closed.
4. **The accrual is transitional, not permanent.** November ends with an open balance *and* a clean
   close; December clears it and closes at zero. If a future change makes the accrual never reverse,
   this test fails, which is the closest thing to a regression test for D-60 that exists.

## 4. Where the tests live

| File | Tests | What each one owns |
|---|---|---|
| `backend/tests/integration/test_p2p_flow.py` | 11 | the month, the crossings, the refusals, the audit narrative |

One file, because the value is in the composition. The build helpers (`_walk_the_month`) return facts
and assert nothing; every literal lives in a test.

**Level: services, not HTTP.** Every integration test in this repository is service-level — the HTTP
surface is covered by the unit/API suites with fixtures (`tests/api/*`), and the SQL by the node
harnesses. Introducing a third level here would test the transport, not the month.

## 5. Evidence

`evidence/procurement/integration_p2p_flow.txt` — the flow file, `-v`, produced by
`tools/run_pg_integration_checks.sh` where a database exists, and included in the
`pytest_procurement.txt` and `integration_procurement.txt` bundles. (A `p2p_flow.txt` from the
platform-checks script would be eleven skips: that script runs without a database.) The other evidence files
are unchanged by this epic: no DDL, so no harness changes.

## 6. Estimate

**1 person-week.** ~760 lines of test, 11 tests, one review document, one evidence artefact. No
migration, no route, no permission, no code change — unless the month finds a defect, and then the
defect is the deliverable.

## 7. Acceptance criteria

1. **AC1** The month's every figure is a **literal** in the test, computed from the documents; no
   expectation is derived from the code under test.
2. **AC2** Each beat's GR/IR balance equals the hand figure: 7,200 → 0 → 3,600 → 2,400 → 1,200 at
   30 November; 0 at 31 December.
3. **AC3** At 30 November the ledger says: expense 9,600; payable 0; tax withheld 168 credit; bank
   91,768; GR/IR 1,200 credit — and the trial balance balances at 101,368 both sides.
4. **AC4** The valued open schedule is 1,200 = `(80 received − 70 billed) × 120`, agrees with the
   ledger to 0.00005, and names the 10 units still owed.
5. **AC5** The payables subledger is zero and **reconciled**, the aging report is empty, and both
   agree with the control account — after the payment, not because it was assumed.
6. **AC6** The November close records all five steps `PASSED` — `GRIR_RECONCILED` with a difference
   of 0 and a *non-zero* balance — and the period is then locked.
7. **AC7** A receipt dated 25 November and a bill dated 25 November are both refused after the lock
   (`PROC-PERIOD-CLOSED`, `FIN-PERIOD-CLOSED`), and a December bill posts normally.
8. **AC8** December's bill takes GR/IR to **zero**, and the December close reconciles at 0.
9. **AC9** Inside the month, seven refusals are asserted and each one leaves the ledger untouched:
   release without approval, posting an unmatched bill, over-receipt, correction without a reason
   (quantity over), over-bill, payment above the threshold without approval, a second approval
   decision.
10. **AC10** The audit trail, read in order, contains the month's actions in the month's order.
11. **AC11** No existing test is weakened; 732 still pass, and the flow adds to them.

## 8. Decisions, with what will be built unless the owner says otherwise

| # | Decision | Recommendation (**the build**) | Cost of changing it later |
|---|---|---|---|
| **E10-1** | What E10 is | A **proof epic**: tests, evidence and a review, no product change | None — but skipping it leaves the composition unproven, which is the risk this phase exists to price |
| **E10-2** | The oracle | **Arithmetic by hand**, literals in the test | Large: an oracle derived from the service is a tautology, and would let a rounding change pass silently |
| **E10-3** | Level | Services (integration), consistent with every other integration file | Medium: an HTTP-level flow test would add a transport dependency to a database story |
| **E10-4** | Scope of the month | One supplier, one order, two deliveries, one correction, two bills, two payments, two closes | Small: a second supplier would prove nothing new and double the arithmetic |
| **E10-5** | Whether the month uses the approval kernel | **Yes** — the release and the larger payment go through it | None: an E2E that skips the kernel proves a flow that does not exist |
| **E10-6** | Whether refusals belong in the flow | **Yes**, asserted in a month that is otherwise clean — a refusal costs nothing | None |
| **E10-7** | Where a defect goes if the month finds one | Fixed in this epic with a test, or recorded as `D-nn` in the review with the reason | — |
| **E10-8** | What happens to the numbers in the docs | The month's figures appear in the review and the README, so a reader can check them against the test | — |

## 9. Risks, and what this epic will not do

| Risk | Severity | Mitigation |
|---|---|---|
| The flow test duplicates the epic tests and becomes maintenance debt | Medium | It asserts *crossings* and *figures*, not service behaviour; if all it did was re-run existing assertions, it would be deleted. §3 is the justification, and the review will be honest about how much is new |
| Runtime: a month is ~25 database operations per test | Low | One `_walk_the_month()` helper shared by every test that needs a whole month; slices get their own tenant |
| A literal is transposed and the test passes against a wrong month | Medium | Every literal is derived in the plan's table and stated in the review; the trial balance and the balance sheet both have to balance, so a single wrong literal cannot pass unnoticed |
| It proves today's behaviour and ossifies it | Low | Deliberate: this *is* the month's accounting, and a change to it should have to say so |
| **D-60** — the accrual that never reverses | — | Not closed here. `PO-1` closes short with 20 units never delivered *and never received*, so nothing is stranded; a stranded accrual is still only reported |

**What E10 will not do:** it will not add stock, valuation, FX, tolerances, price variance, a
write-off, a multi-company dimension or a UI. It proves what exists, and if what exists cannot be
proved, that is the finding.
