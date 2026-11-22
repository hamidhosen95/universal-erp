# EPIC E40 — Many vouchers, one act

**Status: delivered.** Decision: `ADR-0049-a-batch-is-one-act.md`. Evidence: `evidence/finance/batch_posting.txt`
(`./tools/run_batch_checks.sh`). Guards: `backend/tests/integration/test_batch_posting.py`,
`backend/tests/api/test_batch_authorisation.py`, `backend/tests/unit/test_posting_doors.py` (the door list).
**Files and closes D-123.** Branch `arena/7935a971-universal-erp`, cut from `1ceec4f`.

## 1. The debt E39 left on purpose

E39 closed D-107 by measuring the write path at production size: nine statements, ~7.5 ms per posting, 226 postings/s
with the deployed two-writer shape. It also wrote down what the number was made of and filed **D-123**: **~4 ms of a
7.5 ms posting is not SQL** — it is round trips and ORM bookkeeping around nine cheap statements, paid **per voucher**
because the door takes one voucher at a time.

The lever, then, is not a cheaper voucher; it is fewer payments. The clients that hurt are the ones holding thousands
of vouchers: a payroll run, a month's import, a closing adjustment, an integration catching up. Each one today is
thousands of HTTP requests, each with its own transaction, tenant context, chart read, period read, turn at the
gapless counter, and commit — to write vouchers that belong together.

## 2. What was decided before anything was written

Three questions, and none of them is a performance question:

| question | answer |
|---|---|
| one voucher in the batch is wrong — then what? | **Nothing is written.** A batch is one transaction; a refusal raised by the service names the voucher by index (`voucher_index`) and by its own code, and one raised by a database guard carries the entry number that guard reports (it fires after the numbers are allocated, and the range rolls back with the batch). A half-loaded day is not a state a client should have to reconcile |
| what does the gapless counter hand out? | **A contiguous range**, allocated by moving the counter once per batch, in the same transaction as the rows (ADR-0009 unchanged) |
| what does the audit trail say? | **One row per voucher**, carrying `batch_size`. An entry's history belongs to the entry — the trace and provenance routes resolve by entity |

## 3. The route and the receipt

`POST /api/v1/finance/entries/batch`, body `{ "entries": [ …JournalEntryCreate… ] }`, 1–200 vouchers
(`BATCH_LIMIT`), same authority split as the single door: drafts need `ENTRY_DRAFT`, a batch that posts anything needs
`ENTRY_POST`.

It returns a **receipt**, not the entries:

```json
{ "requested": 50, "created": 50, "first_entry_no": 306238, "last_entry_no": 306287,
  "entries": [ { "id": "…", "entry_no": 306238, "status": "POSTED", "created": true }, … ] }
```

A client that needs the entries reads them. Returning five hundred hydrated entries — with `base_debit`/`base_credit`,
which only the database knows — would put the per-voucher read-back straight back into the shape that removed it.

## 4. What it costs, and what it buys

Same box, same books, the real service and the real triggers (`evidence/finance/batch_posting.txt`, medians of
repeated runs):

| entries in the book | writers | vouchers per call | vouchers/s | ms per voucher |
|---:|---:|---:|---:|---:|
| 306,237 | 1 | 1 | 111 | 8.50 |
| 306,237 | 2 | 1 | 198 | 9.70 |
| 306,237 | 1 | 50 | **674** | 1.35 |
| 306,237 | 2 | 50 | **751** | 2.40 |
| 306,237 | 1 | 200 | 721 | 1.46 |
| 306,237 | 2 | 200 | 698 | 2.84 |

* **A batch of fifty is 4–6× the single door** at the same writer count, and 8.5 ms per voucher becomes 1.35 ms.
* **One worker carrying batches outruns two workers carrying single postings** (674 vs 198): E39's target is now
  reachable three times over inside a single process, which matters because E35's sizing rule buys throughput with
  processes.
* **The saving is structural, not tuned.** A batch of one and a batch of fifty issue **the same nine statements**:
  `set_config`, the gate's policy read, one chart read for every account in the batch, one period read per distinct
  entry date, one allocation, and three `executemany` flushes. The test asserts that identity, so a per-voucher read
  coming back fails CI rather than a benchmark.
* **Batch size trades round trips against lock hold time, and 200 is past the knee.** At 200, one writer is no faster
  than at 50 (721 vs 674) and a second writer *loses* — p50 292 → 569 ms, p95 300 → 614 ms — because each batch holds
  the counter row for its whole duration and the second writer queues behind it. Fifty is the shape to recommend.

## 5. What makes it safe

`tests/integration/test_batch_posting.py` (10 tests, live PostgreSQL):

* **it posts and it numbers**: five vouchers land POSTED with a contiguous range, the counter is one past the last
  (ADR-0009), and the ledger holds exactly those numbers;
* **the accounting is unchanged**: E29's projection witness is consistent after a batch of fifty, the trial balance is
  500.00 on both sides, and a batch of drafts reaches no statement;
* **the cost is flat**: batch of one and batch of fifty, same nine statements, in order;
* **all or nothing**: an unknown account on the last voucher writes nothing and consumes no number; a gated voucher
  refuses the batch with `voucher_index == 2`;
* **idempotency**: a retried batch returns receipts with `created=false` and writes nothing; one key twice in one
  batch is `CONFLICT`;
* **contention**: two concurrent batches of ten produce numbers 1..20, unique and gapless, projection consistent.

`tests/api/test_batch_authorisation.py` (6 tests, no database): the AI actor may batch drafts and may not batch a post;
the bound (201 vouchers) and an empty batch are 422 before any work; an unbalanced voucher is 422; the receipt reports
`requested`/`created`/range/order and marks replays.

`tests/unit/test_posting_doors.py` changed by **one line** — and it caught the new door first, exactly as designed:
`post_batch` is now in `DOORS` with `_assert_manual_batch_clears_the_gate`, so a third door into `POSTED` cannot ship
without somebody writing down which gate it clears.

## 6. What the gate says

```text
pytest tests/ with ERP_TEST_DATABASE_* (PostgreSQL 16.2) →  1286 passed (was 1270)
pytest tests/ without them (the gate's configuration)    →  717 passed, 569 skipped
bash tools/run_platform_checks.sh                        →  PASS — all platform checks green
tools/run_batch_checks.sh                                →  PASS — tables above, 20 pins green
ruff / ruff format / mypy --strict                        →  clean
routes                                                   →  142 (was 141: the batch door)
```

No migration: one service function, one schema, one route, and one line in the door list. No permission added — the
batch reuses `ENTRY_DRAFT`/`ENTRY_POST`. No accounting rule moved, which is why the pinned invariants above are the
ones that matter.

## 7. Defects

| ID | Defect | Status |
|---|---|---|
| **D-123** | **The write path's remaining cost was per-voucher round trips**, and there was no bulk door: a client loading 10,000 vouchers issued 10,000 transactions | **Closed.** `POST /finance/entries/batch`: one transaction, one contiguous number range, one policy read per currency, **nine statements whatever the batch carries**. Measured at 306,237 entries: **674 vouchers/s** (one writer, batches of 50) against 111/s through the single door — 1.35 ms per voucher against 8.50. All-or-nothing, audited per voucher, pinned by 16 tests plus the door list |
| **D-120** | *(filed in E37)* the request budget is a test rather than a memory | **Holds**: the batch route is inside the same budget shape — two transactions' worth of statements for a batch of any size, because the batch is one service call |
| **D-121** | Two API tests assert a `500` "because there is no database" and fail against a live `ERP_DATABASE_URL` | **Open, Low** — unchanged |

## 8. What is next

Filed and closed: **D-123**. Still open: the owner decisions (**D-93**, **ORG-01**/E07-8 with D-62, the numbering
trade-off), **D-110**, **D-113**–**D-118**, **D-121**, D-66's `/health/scheduler` half, **D-73**, **D-94**–**D-105**,
the approval kernel's remaining scope, a measurable balance sheet (`FIN-MAPPING-INCOMPLETE`), and the 100M-line run.

**The honest note for whoever comes next**: the ledger now writes at ~750 vouchers/s on 2 vCPU with batches, and the
write path is no longer where the money is. What remains in this family is not throughput but *operability* — D-110
(a just-loaded book has no statistics until autovacuum notices) is the cheapest real one, and it is a runbook and a
supervision check rather than an epic.
