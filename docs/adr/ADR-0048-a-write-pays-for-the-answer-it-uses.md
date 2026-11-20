# ADR-0048 — A write pays for the answer it uses

**Status:** accepted (epic E39). **Files and closes D-107.** **Builds on:** ADR-0009 (gapless numbering), ADR-0039 (the
ledger serialises postings per tenant), ADR-0044 (add processes, not connections), ADR-0046 (one transaction per service
call), ADR-0047 (the gate is on every door).

## Context

Since E01 the architecture has carried one capacity promise: **≥ 200 vouchers/s at p95 < 120 ms**. E30 was the first
epic to measure the write path at all, and it measured it on a two-thousand-entry book with one writer: 117 postings/s,
and with eight writers on four tenants ~160/s. It wrote the result down as *unverified at production size* and filed
**D-107** — the honest version of a number nobody had run at the size the promise is about.

E39 ran it. Two instruments, because the claim has two halves that are usually confused:

* `tools/posting_profile.py` — one posting, statement by statement, on a 2,000-entry book and on a 300,000-entry one;
* `tools/posting_throughput.py` — *N* writer processes released together, reporting the postings/s over a shared window
  and each worker's own p50/p95. A per-process latency number is not a capacity claim; a Python process cannot exceed
  what one core's worth of driver overhead allows, and the deployment E35 shipped runs `workers = vCPU`.

The first half came back clean, and that finding is worth recording because it was the *feared* one. **Nothing in a
posting grows with the book.** All nine statements are index lookups on keys a posting already knows (tenant, code,
period, the counter row); the projection triggers are `FOR EACH ROW`, which looks superlinear and is not —
`fin.sync_line_rollup` returns immediately while the entry is still `DRAFT`, so each line is counted exactly once by the
entry's own transition, and a probe with `session_replication_role = replica` moved the entry's write from 0.39–0.47 ms
to the same 0.39–0.47 ms. Measured p50 of a whole posting: **9.48 ms at 2,808 entries against 8.61 ms at 300,808** — the
larger book is faster, within noise. D-107's fear was not where the cost was.

The second half found the actual ceiling, and it was not the ledger either. Profiling the 7.5 ms a posting spends: ~3.4 ms
is SQL, ~40 % of the Python time is `psycopg.connection.wait` (round trips), and the two largest single phases were
reads that produced nothing the caller used:

* **`_entry_with_lines` — 1.40 ms**, the largest single phase: `session.refresh(entry)`, a second SELECT of the entry row
  just written, hydrated through the ORM, to fetch `created_at` (which `JournalEntryRead` does not carry) and `version`
  (which is set in Python);
* **the gate — 1.10 ms**: E38's control read the tenant's business day (one query, `platform.tenant`) and *then* the
  policy. A policy is effective-dated, so the day is needed to judge it — but only if there is a policy at all. The
  ordinary tenant has none, and paid for the calendar on every posting to throw it away.

## Decision

**A write pays for the answer it uses, and its cost is asserted as a shape rather than remembered as a number.**

1. **A gate asks whether before it asks when.** `approval.policy_candidates` reads the active policies for the action and
   currency *without* the date; `policy_on` applies the effective-date rule in Python over the rows already in hand. When
   there are no candidates the tenant's calendar is never read. `requires_approval(…, on_date=None)` resolves the
   business day lazily, and the resolve happens exactly when a policy exists to compare it against. This is a
   one-statement saving for every posting in every ungated tenant — E38's "two statements" becomes one — and **no**
   change in behaviour for a gated one (two statements, same refusals, same effective dating).
2. **The write path hands back the row it wrote.** `fin.journal_entry` is mapped with `eager_defaults=True`, so the row's
   server defaults arrive on the `INSERT … RETURNING`; `_detached()` expunges the entry instead of re-reading it. The
   claim this depends on — *the object the caller receives is the row the database holds* — is not an assumption: a test
   compares every column of the returned entry against a fresh SELECT, for a direct post, a posted draft, and a reversal.
3. **The cost of a posting is pinned as a statement list, not as a stopwatch.** `test_posting_at_scale.py` asserts that a
   posting is nine statements, that none of them reads `fin.journal_entry` back, and that the tenant's region is read
   only when a policy exists. A tenth statement or a returning read-back fails the suite in CI, where timing cannot.
4. **Throughput is measured at the deployed shape, on a production book.** `tools/posting_throughput.py` (released
   workers, shared window, median of repeated runs) and `./tools/run_write_checks.sh` produce
   `evidence/finance/posting_at_scale.txt`. The ≥ 200/s target is a property of **the process shape**, not of one
   process, and the evidence carries both rows so neither can be quoted alone.

## Consequences

**The target is met at production size, by the shape the deployment already imposes.** On 2 vCPU, `write-large`
(300,849 entries), medians of three runs per cell:

| writers | postings/s | p50 | p95 |
|---:|---:|---:|---:|
| 1 | 133 | 7.20 ms | 11.83 ms |
| 2 | **226** | 8.50 ms | 11.19 ms |

Against the promise: **226 ≥ 200 postings/s**, **p95 11.19 ms ≪ 120 ms**. Against the same instrument and the same book
before the change, back to back: 149 → **201** postings/s at two writers, p95 20.34 → 12.35 ms, at ~302,000 entries.

**The book size remains irrelevant**, which is the property to keep: 2,849 entries versus 300,849 gives 186 versus 226
postings/s at two writers, and the profile's statement medians differ by less than a tenth of a millisecond.

**A posting is now nine statements and ~7.5 ms, and ~4 ms of that is not SQL.** That is the ceiling this epic leaves:
the remaining lever is *fewer round trips per voucher*, which means batching — a bulk-posting endpoint with one
transaction and one commit for many vouchers. That is a product decision (what a partial failure means to a client, how
the gapless counter hands out a range), not a tuning exercise, so it is filed as **D-123** rather than smuggled into this
epic.

**A single process still cannot reach the target** (133/s). That is not a regression and not a defect: it is why E35's
deployment rule is one worker per vCPU, and why `DEPLOYMENT.md` now carries the measured pair rather than a promise.

**The cost of the gate is now conditional, and the E38 documents say otherwise.** ADR-0047 and EPIC_E38 record "two
statements, ~5 %". That was true of that commit; a note on each points here rather than rewriting them.

## Alternatives

* **Drop the refresh without `eager_defaults`.** Cheaper by one mapping option, and wrong: the returned object would
  carry an unloaded `created_at`, so any later caller touching it would take a lazy load on a detached instance —
  `DetachedInstanceError`, in production, at the one moment the row is in hand.
* **Fold the gate's two reads into one statement.** It would mean duplicating the region → time-zone map in SQL, and with
  decision 1 there is nothing left to fold: the common case is one read, and the gated case needs both by construction.
* **Merge the period and account reads into one `UNION`.** Saves one round trip (~0.05 ms of a 7.5 ms posting) for SQL
  that no reviewer can check. The gain is below the run-to-run noise of the instrument that would justify it.
* **Insert the entry already `POSTED` and skip the `UPDATE` (~1.2 ms).** It moves the balance check from the flush to the
  commit (the deferred line constraint), changes which invariant fires first and what a client is told when it fails, and
  detaches the `POSTED` transition from the audit row that documents it. An accounting change to buy 16 % of a posting
  is the wrong trade, and no measurement asked for it.
* **Disable the projection triggers during load.** They are not the cost (probe above), and turning off the projection to
  make the write path look faster would be measuring a different product.
* **Report a single-process number and call the target met.** It would be a number taken in a shape nobody deploys, and
  it would have hidden the only real finding: the ledger is not the ceiling at this size, the per-request transaction is.

## Approval

No owner decision required: no money, no permission, no accounting rule changed. The threshold semantics of the approval
gate are unchanged and are re-asserted by `tests/unit/test_approval_maths.py`, including the effective-dating rule that
decision 1 moved from SQL into Python.
