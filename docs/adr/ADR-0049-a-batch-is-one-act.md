# ADR-0049 — A batch is one act

**Status:** accepted (epic E40). **Files and closes D-123.** **Builds on:** ADR-0004 (single door into the ledger),
ADR-0009 (gapless numbering), ADR-0039 (the ledger serialises postings per tenant), ADR-0047 (the gate is on every
door), ADR-0048 (a write pays for the answer it uses).

## Context

E39 measured the write path at production size and closed D-107: nine statements, ~7.5 ms per posting, 226 postings/s
with the deployed two-writer shape. It also wrote down what the number was made of, and filed **D-123**: **~4 ms of a
7.5 ms posting is not SQL.** It is round trips and ORM bookkeeping around nine statements that each cost 0.2–0.9 ms,
and it is paid **per voucher** because the door takes one voucher.

So the remaining lever is not a cheaper voucher; it is **fewer payments**. A client that loads a day's journal — a
payroll run, an import, a closing adjustment, an integration's catch-up — has thousands of vouchers in hand and posts
them one HTTP request at a time, each with its own transaction, its own tenant context, its own chart read, its own
period read, its own turn at the gapless counter, and its own commit.

Three questions had to be answered before any code, and none of them is a performance question:

1. **What happens when one voucher in a batch is wrong?** A partial batch leaves the client with a book it did not
   ask for and cannot name — and an ERP's imports are exactly where a half-loaded day comes from.
2. **What does the gapless counter hand out?** ADR-0009 promises numbers with no gaps; a batch needs a *range*.
3. **What does the audit trail say?** One event for the batch, or one per voucher?

## Decision

**Many vouchers, one act: one transaction, one number range, one audit row per voucher.**

1. **All or nothing.** A batch is committed in one transaction or not at all. A voucher that fails — an unknown
   account, an unbalanced entry the database refuses, a period that is locked, a threshold the gate refuses — refuses
   the **whole batch**, and the refusal names the voucher by its index in the payload (`voucher_index`) and by its own
   error code. Nothing is written, no entry number is consumed, and the caller does not have to reconcile a half-load.
   A refusal raised by a *database* guard (an imbalance the deferred constraint catches at the transition, an
   immutability rule) cannot name a payload index — it fires after the numbers are allocated — so it carries the entry
   number the guard reports, and the transaction rolls back with the range it had taken.
2. **One contiguous range from the counter.** `fin.entry_sequence` moves **once** per batch, by exactly the number of
   vouchers about to be written, in the same transaction as the rows (ADR-0009 is unchanged: a rollback leaves no gap).
   The allocator is one function — `_next_entry_nos(count)` — with the single voucher as the `count = 1` case, so the
   two doors cannot allocate differently. Under concurrent batches the numbers are still unique, gapless and
   contiguous per batch: one batch waits at the row, then takes 1..n.
3. **Audit is per voucher.** The batch writes one `audit_event` per entry, not one for the batch. An entry's history
   belongs to the entry: the trace route, the provenance checklist and the audit reader all resolve an event by its
   entity, and a batch-level event would put a voucher's history somewhere its own record is not. The event carries
   `batch_size`, so the batch is still visible as an act.
4. **The gate is the gate, read once.** `post_batch` registers as a door in E38's door list with its own gate
   (`_assert_manual_batch_clears_the_gate`), which reads the policies **once per currency in the batch** and the
   tenant's business day **at most once**, then judges every voucher with the same two lines the single door uses
   (`_over_threshold`). Eligibility is per voucher; the reads are per batch.
5. **The bound is 200 vouchers** (`BATCH_LIMIT`), enforced by the request schema before any work. It is a bound on
   the transaction's size and on the time the counter row is held, and therefore on what a client can retry.
6. **Idempotency stays per voucher.** A key that already exists returns that entry with `created=False` and writes
   nothing, so a retried batch is safe; a key repeated *inside* one batch is refused (`CONFLICT`), because that is the
   client telling us two different things about one voucher.

The route is `POST /api/v1/finance/entries/batch` and it keeps the single door's authority split: a batch of drafts
needs `ENTRY_DRAFT`, a batch that posts anything needs `ENTRY_POST`. The response is a **receipt**, not the entries:
`requested`, `created`, `first_entry_no`, `last_entry_no`, and one `{id, entry_no, status, created}` per voucher in
the caller's order. A client that needs the entries themselves reads them — the ledger is the read model, and shipping
five hundred hydrated entries back to prove they were written is the same per-voucher cost this epic removed.

## Consequences

**What the batch buys, measured on the same box and books** (`evidence/finance/batch_posting.txt`, medians of repeated
runs; `vouchers per call` 1 is the single door):

| entries in the book | writers | per call | vouchers/s | ms per voucher |
|---:|---:|---:|---:|---:|
| 306,237 | 1 | 1 | 111 | 8.50 |
| 306,237 | 2 | 1 | 198 | 9.70 |
| 306,237 | 1 | 50 | **674** | 1.35 |
| 306,237 | 2 | 50 | **751** | 2.40 |
| 306,237 | 1 | 200 | 721 | 1.46 |
| 306,237 | 2 | 200 | 698 | 2.84 |

**A batch of fifty is ~4–6× the single door at the same writer count** — 674/s against 111/s with one writer, 751
against 198 with two — and E39's promise is now comfortably inside a single process: one worker carrying batches
outruns two workers carrying single postings (674 vs 198).

**The cost is flat in the batch, which is the structural part.** A batch of one and a batch of fifty issue **the same
nine statements**: `set_config`, the gate's policy read, one chart read for every account the batch names, one period
read per distinct entry date, one allocation, and three `executemany` flushes (entries and lines, the `POSTED`
transitions, the audit rows). `tests/integration/test_batch_posting.py` pins that identity, so a future change that
reintroduces a per-voucher read fails a test rather than a benchmark.

**Batch size trades round trips against lock hold time, and 200 is past the knee on this box.** At 200 vouchers the
single writer is no faster than at 50 (721 vs 674) and a second writer *loses*: p50 292 → 569 ms, p95 300 → 614 ms,
because each batch holds the counter row for its whole duration and the second writer queues behind it. Batches of
**50** are the shape to recommend; the schema still allows 200 for a client that wants one big transaction.

**The ledger is unchanged by the shape**, and this is checked rather than asserted: `test_batch_posting.py` runs E29's
projection witness and the trial balance after a batch of fifty, and `run_batch_checks.sh` ends by checking both books
— numbers `1..N` with no gaps, no duplicates, the counter one past the last, and the projection agreeing with the
lines, after ~12,000 vouchers had gone through the batch door.

**A refusal is a whole-batch event with a per-voucher name.** `APPROVAL-REQUIRED` carries `voucher_index`; an unknown
account names the code; a locked period names the period. The client can fix the one voucher and resend, and E38's
guidance is unchanged.

**What is not done, and why.** The single door is untouched, and it stays the right call for one voucher: a batch of
one costs the same nine statements but takes the counter row and a longer transaction for no benefit. There is no
streaming or chunked variant (a batch is a request body, bounded at 200), no partial-success mode (that is question 1,
answered no), and no bulk *draft-then-post* two-phase API (a client can batch drafts and batch posts separately with
what exists).

## Alternatives

* **Return the posted entries with their lines.** Friendly, and it re-introduces the per-voucher cost: `JournalLineRead`
  carries `base_debit`/`base_credit`, which the database computes, so each entry would need a read-back. The receipt
  plus the existing read routes answer the same question without paying twice.
* **A partial-success batch (`207`, per-voucher results).** It makes one request produce a book that is half loaded and
  a client that must implement reconciliation to use the endpoint at all. All-or-nothing is what an import wants.
* **Allocate numbers with a Postgres sequence.** Faster (no row, no wait), and it breaks ADR-0009: a sequence is not
  transactional, so a rolled-back batch burns numbers and a gap appears in an audit document. The counter row is the
  price of gaplessness, and batching reduces how often it is paid.
* **One audit event for the whole batch.** Cheaper, and it detaches a voucher's history from the voucher: the trace and
  provenance routes resolve by entity, and an operator asking "who posted this entry" must find an answer attached to
  the entry, not to a request they never saw.
* **Let the batch skip the gate because it is an import.** No: the gate is about the amount reaching the ledger, and a
  batch is the easiest way to reach it with two hundred small amounts. The gate judges each voucher and reads its
  policy once.
* **Raise `BATCH_LIMIT` to 1,000.** Measured, not chosen: at 200 the counter is already held long enough that a second
  writer queues (above). A larger bound would be a latency trap for the caller and for the tenant's other writers.

## Approval

No owner decision required: no money was created differently, no permission changed meaning, no accounting rule moved.
The one accounting-visible consequence — that a batch is a single transaction, so a failure is atomic and the numbers
are contiguous — is documented in `ACCOUNTING_ENGINE.md` §5 beside the entry rules, and pinned by tests.
