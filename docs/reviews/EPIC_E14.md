# EPIC E14 — The order-to-cash month: the other half of the proof

**Status: delivered.** One month of selling, walked end to end against figures computed by hand — and the
defect the walk found, fixed. 13 new tests, one new close step, ADR-0023, no schema change.

E10 proved procure-to-pay. This is the same proof on the receivable side, and it found the asymmetry the
last four epics had been walking past: **the close reconciled the accrual and never the receivables.**

---

## 1. What this epic existed to close

E10's own §1 explains why a *walk* is worth a week:

> Every layer here recomputes the truth rather than storing it twice — the receipt accrual, the bill's
> reversal, the schedule, the subledger, the statements. Each recomputation is tested against *its own*
> epic's idea of the numbers. If two of them disagree, every file stays green and the tenant's month is
> wrong.

Receivables had exactly the same layers — invoices, applications, aging, subledger parity, statements, the
close — and no test that started with a customer and an empty month. So one was written, with the figures
worked out from the documents **before** any code ran.

## 2. The month

Acme Trading, November 2026, BDT. One customer on 30-day terms, opening capital 100,000 in the bank,
October closed.

| # | Date | Document | What the documents say | Revenue | Receivable | Bank |
|---|---|---|---|---|---|---|
| 1 | 31 Oct | Opening | `DR 1010 100,000 / CR 3000 100,000` | 0 | 0 | 100,000 |
| 2 | 3 Nov | `INV-1` | 10 × 1,000 = 10,000, due 3 Dec | 10,000 | 10,000 | 100,000 |
| 3 | 10 Nov | `INV-2` | 5 × 2,000 = 10,000, due 10 Dec | 20,000 | 20,000 | 100,000 |
| 4 | 20 Nov | `RCT-1` | 6,000 received against `INV-1` | 20,000 | 14,000 | 106,000 |
| 5 | 25 Nov | `CN-1` | 1,000 credited against `INV-1` | 19,000 | 13,000 | 106,000 |
| 6 | 28 Nov | `RCT-2` | 2,500 received against `INV-2` | 19,000 | 10,500 | 108,500 |
| 7 | 30 Nov | `WO-1` | 500 of `INV-1` written off | 19,000 | 10,000 | 108,500 |
| 8 | 30 Nov | close | November closes, period locks | — | — | — |

**The 30 November position, by hand:** revenue 19,000 less bad debt 500 = **result 18,500**; assets
108,500 bank + 10,000 receivable = **118,500**; equity 100,000 capital + 18,500 result = **118,500**. The
trial balance turns over **130,000** on each side (opening 100,000 + invoices 20,000 + credit note 1,000 +
receipts 8,500 + write-off 500).

**The aging at 30 November is all current** — both invoices fall due in December, and a report that
bucketed by *invoice* date would call the book 27 days old. That is asserted, because it is the mistake the
report exists to avoid. The buckets themselves are proved on a second book (§3, AC6) rather than by tilting
this month: the month's figures must remain the ones its documents produce.

## 3. What it found — one defect, fixed here

### The close reconciled the accrual and never the receivables (D-74 → ADR-0023)

The month could be made **wrong** — a manual line against the `1200` control account, subledger and ledger
disagreeing by 7 — and still **close cleanly**: `LEDGER_BALANCED` passes because the ledger agrees with
itself, which is the one thing a control account exists to check beyond. Meanwhile `GRIR_RECONCILED` was
checking the *other* subledger, on the same argument, with the same function shape available.

`CLOSE_STEPS` gains a sixth step, **`AR_RECONCILED`**, which:

- **passes** when the subledger and the control account agree, and says the balance and the open-document
  count (a step that passes at 10,000 says so — "reconciled" and "empty" are different facts);
- **fails** on a difference, leaving the period `OPEN` with `FIN_CLOSE_BLOCKED` and the step as
  `failure_detail` — exactly as `GRIR_RECONCILED` behaves;
- **skips** with a reason when no customer control account is declared, because a tenant that sells nothing
  has no receivables and a false failure teaches it to ignore the step.

It is **not** a demand that receivables be zero: a tenant with open invoices is a tenant doing business.
That is E09-5 applied to the other side, and it is ADR-0023.

Two tests changed as a consequence — `test_statements_and_close.py` and `test_p2p_flow.py` — and both
changes made the assertion **sharper**: they used to say "every step passed", and now they say which step
was skipped and why. E10's delivery record, which says "all five steps `PASSED`", carries a footnote rather
than an edit: history is not rewritten, for the same reason the ledger is not.

No schema change: `fin.close_step.code` is text with a status check, and the checklist order is guarded in
the reporting module where behaviour is asserted.

## 4. The acceptance criteria

| AC | Where |
|---|---|
| **AC1** the month posts with no manual journal | `test_the_month_posts_without_a_single_manual_journal` — source types are exactly `AR_DOCUMENT`, `AR_ALLOCATION` and the October opening; seven posted entries |
| **AC2** revenue 19,000, receivables 10,000 | `test_the_statements_carry_the_month_and_reach_the_same_number_twice`, `test_the_ledger_carries_the_month_at_thirty_november` |
| **AC3** bank 108,500; operating inflow 8,500; the write-off moves no cash | `test_the_cash_flow_counts_the_receipts_and_ignores_the_write_off`, checked against the bank's own opening balance |
| **AC4** subledger = ledger to the paisa, and a raw SQL sum agrees | `test_the_subledger_agrees_with_the_ledger_to_the_paisa` (`difference 0`, `_raw_open_receivable`) |
| **AC5** `INV-1`'s history is 6,000 + 1,000 + 500, open 2,500; 2,501 is refused and moves nothing | `test_the_receivable_is_the_documents_and_their_applied_history`, `test_an_over_payment_is_refused_and_moves_nothing` |
| **AC6** aging all-current at the close, every bucket printed; 31–60 proved on a second book | `test_the_aging_at_the_close_is_all_current_and_says_so`, `test_the_buckets_age_a_real_overdue_invoice` |
| **AC7** the close locks; December posts; a late November document is refused and names the period | `test_the_month_closes_with_receivables_reconciled`, `test_the_lock_refuses_a_november_document_and_accepts_december` |
| **AC8** every figure is a literal; no expectation is derived from the service under test | the module docstring is the oracle table, and the reads are raw SQL (`_signed_balance`) |
| **plus** a close refused when the receivable does not reconcile | `test_a_close_is_refused_when_the_receivable_does_not_reconcile` |

## 5. Where it is proved

| Suite | Tests | What it owns |
|---|---:|---|
| `tests/integration/test_o2c_flow.py` | **13** | the month: documents, applications, over-payment refusal, ledger, statements, cash flow, subledger parity, aging (both books), the close and its new step, a refused close, the lock, the audit trail |
| `tests/integration/test_statements_and_close.py` | 19 | the checklist itself — now asserting that both reconciliation steps `SKIPPED` with their reasons on a tenant that declares neither |
| `tests/integration/test_p2p_flow.py` | 16 | the P2P month now reports five `PASSED` and one `SKIPPED`, and the close still closes |

## 6. Numbers

| Measure | E13 | E14 |
|---|---|---|
| Full `pytest` on PostgreSQL 16 | 902 / 143.39 s | **915 / 100.79 s** |
| — integration | 324 | **337** |
| — everything else | 578 | **578** (the epic added no unit test: its subject is the integration of layers) |
| `ruff check`, `ruff format --check`, `mypy app` | clean | clean (72 source files, 140 formatted) |
| `tools/run_platform_checks.sh` | PASS | **PASS** |
| `tools/run_pg_integration_checks.sh` | PASS | **PASS** (+1 evidence file) |
| Harness assertions | 491 / 228 | 491 / 228 (no guard changed) |
| OpenAPI surface | 129 ops / 103 paths | 129 / 103 (no route added) |
| Migrations / ADRs | `0001…0014` / 22 | **`0001…0014` / 23** |

`evidence/finance/integration_o2c_flow.txt` is the raw output of
`tools/run_pg_integration_checks.sh`, captured in the same run as every other finance file.

## 7. Departures from the plan

1. **AC6 is split across two books.** The plan wrote "aging at 30 November: current 10,000, and a
   September-dated invoice of 1,200 lands in the 31–60 bucket" as though one book could do both. It cannot
   without either changing the month's figures or moving its invoices into the past, and both would have
   been the test bending the story. The month proves the *all-current* case; a second, smaller book proves
   the bucket. Both are asserted as literals.
2. **The epic fixed a defect, so it is not purely a proof slice.** E14-1 allowed exactly this: a defect the
   walk exposes is fixed in the product, not worked around in the test. It needed no schema, which is why
   there is an ADR and no migration.
3. **The result figure (18,500) is stated in the docstring but not in the plan's §2 table.** The table's
   rows produce it; it was added because a balance sheet that balances at one number reached from two
   directions is the only balance-sheet evidence worth having.

## 8. What is left

- **Open, unchanged:** `E07-8` multi-company / `ORG-01` (also carries D-62), D-60, D-61, D-73, and D-66's
  deployment half (a monitor must call `/health/scheduler`; `E24`).
- **Named, not built:** sales orders (there is no such document — E14-3), tax on invoices (the localisation
  packs own it — E14-4), discounts and FX settlement (E14-5), dunning, credit limits, customer statements,
  deferred revenue, bank-feed matching, a customer portal.
- **The next epic.** Two proof walks now exist, one per side of the ledger, and both close against hand
  figures. What the product still cannot answer is the question a *reviewer outside the company* asks:
  **where did this number come from?** The drill-down exists per account (E04c) but not as a single traced
  path from a statement line to the documents that produced it, across modules. That is the cheapest
  remaining proof, and it is the one that makes the audit trail an argument instead of a table.
