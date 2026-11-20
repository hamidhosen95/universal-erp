# EPIC E38 — The gate is on every door

**Status: delivered.** Decision: `ADR-0047-the-gate-is-on-every-door.md`. Cost: `evidence/finance/approval_gate_cost.txt`
(`./tools/run_gate_checks.sh`). Guard: `backend/tests/unit/test_posting_doors.py`.
**Files and closes D-122.** Branch `arena/2c9de851-universal-erp`, cut from `4777df6`.

## 1. What was found, while looking for something else

The epic that was planned was D-107 (the write path at production size). Reading the posting path to instrument it
turned up something that outranks a throughput number: **the approval kernel had two doors and only one of them was
gated.**

A manual journal reaches the ledger two ways:

| door | call | gate |
|---|---|---|
| draft, then post the draft | `POST /finance/entries` (`post=false`) → `POST /finance/entries/{id}/post` | `approval.require_approval(…, JOURNAL_POST, …)` — refuses above the threshold |
| create it already posted | `POST /finance/entries` (`post=true`) | **nothing** |

`post` defaults to **true** in the request schema, so the ungated door was the default one. E07's review listed "four
call sites" and counted the wiring finished; this path was not among them.

Reproduced on the E07 fixtures before it was fixed: a tenant with a 1,000 BDT `JOURNAL_POST` policy accepted a 1,500 BDT
manual journal created with `post=true`, and the entry reached `POSTED`. That test is now in the suite, passing.

## 2. The fix

`post_entry` asks the gate before it writes anything, and refuses with `APPROVAL-REQUIRED` plus the way through:

> save the journal as a draft (post=false), request approval for it (POST /api/v1/platform/approval-requests with
> action_kind JOURNAL_POST and the entry's id), then post the draft (POST /api/v1/finance/entries/{id}/post)

Four properties, each asserted:

* **nothing is written and no number is burned** — the check runs before the entry row *and* before the gapless counter,
  and the next posting after a refusal still keeps the run gapless (ADR-0009);
* **scoped to `MANUAL`** — a bill's, invoice's, closing run's or reversal's journal keeps its own gate (`AP_BILL_POST`,
  `AR_*`, `PERIOD_CLOSE`); gating those here would ask a tenant to approve an invoice twice;
* **a policy in another currency does not gate this journal**, and a policy below the amount does not either — the
  controls that decide the gate is real rather than "everything now fails";
* **the refusal names the policy, the threshold, the amount and the workflow** in `extra`, so a client can act on it
  without a support call. The API test asserts the 409 *and* the body.

## 3. What it costs

On E30's harness — the real service, the real projection triggers, the audit rows, one writer, 200 postings per cell,
2 vCPU (`evidence/finance/approval_gate_cost.txt`):

| cell | postings | refused | statements/posting | p50 ms | p95 ms | postings/s |
|---|---:|---:|---:|---:|---:|---:|
| no policy: the gate looks and finds nothing | 200 | 0 | 11 | 9.27 | 11.75 | 102 |
| a policy above the amount: found, does not apply | 200 | 0 | 11 | 7.97 | 9.55 | 118 |
| a policy at the amount: the posting is refused | 200 | 200 | 3 | 2.02 | 2.17 | 495 |

Against the pre-E38 code on the same box and the same script, 150 postings per cell, twice each: **9 statements and
p50 7.32 / 7.58 ms** without the gate. So the control costs **two statements** — the tenant's business day and the
policy — and, within run-to-run noise, **~0.3–1 ms of a ~7.5 ms posting (~5 %)**. A refusal costs 3 statements and 2 ms
and writes nothing.

Two reads, not one, because a policy is effective-dated: the gate must judge the policy on the tenant's **business day**,
not on the entry's date, or a backdated journal could dodge a policy declared today. Folding the two into one statement
would mean duplicating the region→time-zone map in SQL; that is a worse trade than 0.3 ms.

## 4. What makes it not happen again

The defect was not a mistake in the gate — it was **a list that nothing checked**. So the list is a test:
`tests/unit/test_posting_doors.py` (4 tests, no database, reads the package with `ast`):

* **exactly one function flips a journal to `POSTED`** (`_post_in_session`);
* **its callers are exactly the reviewed doors**, each with the gate it clears — `post_draft` → `require_approval`,
  `post_entry` → `_assert_manual_post_clears_the_gate`, `reverse_entry` → none *with the reason written beside it*
  (a reversal answers an entry already on the ledger; gating it would mean a mistake needs approval to be corrected);
* **no raw SQL anywhere sets a journal's status to `POSTED`**.

A fourth door now fails a test until somebody adds it deliberately.

## 5. What the gate says

```text
pytest tests/ with ERP_TEST_DATABASE_* (PostgreSQL 16.2) →  1261 passed (was 1248)
pytest tests/ without them (the gate's configuration)    →  708 passed, 553 skipped
bash tools/run_platform_checks.sh                        →  PASS — all platform checks green
tools/run_gate_checks.sh                                 →  PASS — table above
ruff / ruff format / mypy --strict                       →  clean
routes                                                   →  141 (unchanged)
```

No migration: the fix is in one service function and the guard is a test. No route added, no setting, no schema.

## 6. Defects

| ID | Defect | Status |
|---|---|---|
| **D-122** | **The approval kernel had a second door.** A manual journal created with `post=true` — the schema's default — reached the ledger without the `JOURNAL_POST` gate that the same journal drafted and posted had to clear. Found while instrumenting the write path for D-107; reproduced before it was fixed. | **Closed**: both doors gate (ADR-0047), the refusal is a 409 with a way through, the cost is measured (2 statements, ~5 % of a posting), and a structural test keeps the door list honest |
| **D-107** | The write path's ≥ 200 postings/s target is unverified at production size. | **Closed in E39** (ADR-0048) — measured at 300,849 entries: 226 postings/s, p50 8.50 ms, p95 11.19 ms with the deployed two-writer shape; a posting does not grow with the book, and the write path lost the read-back and one of the gate's two reads |
| **D-121** | Two API tests assert a `500` "because there is no database" and fail against a live `ERP_DATABASE_URL`. | **Open, Low** — unchanged |

## 7. What is next

Filed and closed: **D-122**. Still open: the owner decisions (**D-93**, **ORG-01**/E07-8 with D-62, the numbering
trade-off), **D-107** (the next epic unless the owner says otherwise), **D-110**, **D-113**–**D-118**, **D-121**, D-66's
`/health/scheduler` half, **D-73**, **D-94**–**D-105**, a measurable balance sheet (`FIN-MAPPING-INCOMPLETE`), and the
100M-line run.
