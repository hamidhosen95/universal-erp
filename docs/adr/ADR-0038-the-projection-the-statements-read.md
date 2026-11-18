# ADR-0038 — The projection the statements read, and the four things that make a cache safe

**Status:** accepted (epic E29). **Closes:** D-102, D-105 (for the reports). **Files:** D-106. **Builds on:** E28's
measurement (ADR-0037) and E16's closing-entry rule (ADR-0025). **Amends:** `ARCHITECTURE.md` §13 — *projection
tables*, promised in E01, built here.

## Context

E28 measured the month-end and left the programme with one number and one embarrassment:

| path | median |
|---|---:|
| a posting, guards on | 9 ms |
| a page of the journal, offset 5000 | 16 ms |
| a posting's own ledger | 68 ms |
| **the trial balance** | **1,759 ms** — and **617 ms** for the same rows when PostgreSQL picked a different join |

The report took two seconds because a balance *as of a date* is a sum over every line ever posted, and because the
plan for that sum flipped between a nested loop that probes the entry table once per line and a hash join that scans
both tables once (D-105). `ARCHITECTURE.md` §13 has answered this since E01 in two words — **projection tables** —
and no projection table existed.

## Decision

### 1. One row per account, per day, per ledger flavour

```sql
fin.account_rollup (tenant_id, account_id, entry_date, closing, debit, credit, lines)
                   ^ primary key, together
```

A year of a busy book is at most 200 accounts × 365 days. Measured on the E28 instrument's book: **1,020,002 journal
lines project into 1,202 rows**, and the trial balance reads them in **3 ms** — the same rows it took 1,726 ms to
compute from the lines, on the same data, in the same process.

`closing` is the one dimension that is not `(account, date)`. It exists for one reader and earns its byte: a closing
entry belongs in the balance sheet and not in the income statement (E16, ADR-0025), so a range query has to exclude
it without going back to the lines.

The row holds **debit and credit separately**, never a net. A netted projection could not answer for the debit and
credit totals the trial balance prints, and it would make a reversal indistinguishable from a deletion.

### 2. The database maintains it; the application may only read it

Two triggers, on the two tables the ledger is made of:

* `fin.journal_line`, `AFTER INSERT OR DELETE` — one line joining or leaving a book that already counts it;
* `fin.journal_entry`, `AFTER INSERT OR DELETE`, and `AFTER UPDATE` where status, date or source type changed — an
  entry entering or leaving the book, which brings or takes all of its lines at once, and an entry moving between days.

Both call `SECURITY DEFINER` helpers. `app_rw` holds **`SELECT` and nothing else** on the projection and **no
`EXECUTE`** on the rebuild, and integration tests hold that line: a hand-written `INSERT` as the runtime role is
refused with `permission denied`, and so is `fin.rebuild_account_rollup`.

Three traps this design deliberately steps around:

* **`POSTED → REVERSED` changes nothing.** Both are counted, and the reversal is itself a posted entry with the
  opposite lines. A trigger that treated a reversal as "remove the original, add the reversal" would be correct only
  if it never ran twice — and "never ran twice" is not a property anybody should rely on. The transition is tested.
* **`UPDATE` on a line is not handled, on purpose.** `fin.guard_line_immutable` refuses every update of a line whose
  entry is not a draft, and a draft is not in the book. An `UPDATE` branch written "for safety" would be a second
  path that can double count.
* **A draft's lines are written before its entry joins the book.** So the line trigger ignores an uncounted entry and
  the entry trigger brings every line at the moment it posts — and the test posts a two-line draft and asserts the
  projection holds **one** line for the debited account, not two.

### 3. Six readers, one projection — not six caches

The trial balance, the movement SQL behind every statement, the close checklist's balance step, the ledger's opening
balance, the notes' cumulative figures and the GR/IR control all read the same rows. A cache per endpoint would have
had to be invalidated per endpoint, and one of them would have been forgotten.

With it, three linear-in-history reads became constant-sized: the trial balance (1,726 ms → 3 ms), the ledger's
opening balance (a full scan of everything before the window, on every drill-down), and the period-close balance test
(which now reads what the statement in front of the reader reads, so the two cannot disagree about one ledger).

### 4. A cache needs a witness, a rebuild, and a door — three, not one

**The witness.** `fin.verify_account_rollup(tenant, as_of)` recomputes the same figures from the lines and returns
only the accounts where they differ, with both figures on the row so nobody has to guess which one is right (the
lines are). It is `SECURITY INVOKER`, so reading it cannot become a way to see another tenant's ledger. It costs
**880 ms** on the instrument's million-line book: expensive enough that it is not a per-request check, cheap enough
that a night can afford it.

**The rebuild.** `fin.rebuild_account_rollup(tenant)` recomputes a tenant wholesale. It exists for exactly one
situation: the triggers were off. That happens under `session_replication_role = replica`, which is how a restore or
a bulk load is performed — including E28's instrument, which now calls it at the end and prints how many rows the
book projected into. It is **not granted to the runtime role**, because an application that can rebuild its own
projection can hide its own drift, and then the verifier is only checking that the application ran its repair.

**The door.** `GET /finance/controls/account-rollup`, behind a new permission `finance.ledger.verify` — separate from
`finance.entry.read` on purpose: reading a trial balance should not entitle anybody to launch a full aggregate over
the tenant's book.

### 5. What a reader sees when the projection is wrong

Two layers, and the tests assert both:

* an account whose projected rows are missing **drops out of the trial balance** (it joins through the projection),
  and the report's own `balanced` flag goes false, because the other side of its entry is still there;
* `verify_account_rollup` names it with `projected_debit = 0, ledger_debit = 800`, and `rebuild` puts it back.

The first is a symptom, not a control. The second is the control. The epic record says so in those words, because a
projection that fails loudly is a performance bug and one that fails quietly is a wrong set of accounts.

### 6. Upgrade, and the second half of D-98

Migration `0021` applies the table, the triggers, the two functions, the policy and the grants, then **back-fills
every tenant that has ever posted an entry** inside the migration's transaction — a projection that starts empty
would make the first report after an upgrade read zero and be believed.

It also grants the new permission to the system roles of every existing tenant. That is **D-106**: `seed_system_roles`
runs once, at provisioning, so re-reading the catalogue (D-98's fix) tells an upgraded installation that a permission
*exists* while granting it to nobody — which was already true of E24's, E26's and E27's permissions. The general
reconciler (compare `SYSTEM_ROLES` with `platform.role_permission`, add what is missing) is filed, not implied; this
migration does the three roles that are defined to hold this one.

## Consequences

- **The trial balance is 3 ms at a million lines**, and it no longer matters which the plan chooses: there is no
  join over the book left to plan. D-102 is closed; D-105 is closed *for the reports* and kept open for any future
  line-level as-of query.
- **Posting pays for it**: the projection is maintained inside the posting transaction, so a posting both writes and
  cannot be committed without its projected rows. Measured: **10 ms** with two line triggers and an entry trigger, at
  1,020,002 lines — the E28 baseline on the same box was 9 ms, so the cost is inside the noise of the transaction.
- **The reports are now only as good as the triggers**, which is why the witness, the rebuild and the door are part of
  the same epic rather than a follow-up.
- **`session_replication_role = replica` is now an operational hazard with a written procedure**: any load or restore
  that uses it must call the rebuild, and `DEPLOYMENT.md` says so where an operator will read it.
- **Nothing is partitioned**, still, and the measurement still says not to: the projection removed the pressure that
  would have justified it.

## The measurement this ADR rests on

| Claim | Where |
|---|---|
| the trial balance at 1M lines: 3 ms projected vs 1,726 ms from the lines | `evidence/platform/load_ledger.txt` |
| 1,020,002 lines project into 1,202 rows | the same file, and `test_the_instrument_writes_a_balanced_book` |
| posting unchanged (10 ms) with the triggers on | the same file |
| the verifier costs 880 ms and finds nothing on a healthy book | the same file, `tests/integration/test_account_rollup.py` |
| every cardinality: post, draft→post, reversal, back-date, closing entry | `tests/integration/test_account_rollup.py` (11 tests) |
| the runtime role cannot write it or rebuild it | the same file |
| the route's permission and refusal | `tests/api/test_account_rollup_control.py` (4 tests) |
