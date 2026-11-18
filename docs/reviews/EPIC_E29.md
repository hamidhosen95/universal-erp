# EPIC E29 — The projection the statements read, and the four things that make a cache safe

**Status: delivered.** Decision: `ADR-0038-the-projection-the-statements-read.md`. Schema: SQL `107`,
migration `0021`. **Closes D-102 and, for the reports, D-105. Files D-106.** Branch `arena/59d3033f-universal-erp`,
cut from `fa8c65c` (the E28 merge).

## 1. Why this epic existed

E28 measured the month-end and produced one number worth building against:

| path | median at 1,020,002 lines |
|---|---:|
| a posting, guards on | 9 ms |
| a page of the journal, offset 5000 | 16 ms |
| **the trial balance** | **1,759 ms** (and 617 ms when the planner chose differently) |

A balance *as of a date* is a sum over every line ever posted. `ARCHITECTURE.md` §13 had named the cure in E01 —
*projection tables* — and no projection table existed. E29 built it, and spent most of its effort on the part that
makes a projection safe to ship.

## 2. What was built

**`fin.account_rollup`** — one row per account, per day, per ledger flavour (`closing`), holding debits, credits and
a line count. On the instrument's book, **1,020,002 journal lines project into 1,202 rows**.

**Maintained by the database, read by six readers.** Triggers on `fin.journal_line` (`INSERT`/`DELETE`) and
`fin.journal_entry` (`INSERT`/`DELETE`, and `UPDATE` of status, date or source type) call `SECURITY DEFINER` helpers.
`app_rw` holds `SELECT` on the table and no `EXECUTE` on the rebuild — proven by tests that expect `permission denied`.

**Read by**: the trial balance, `_MOVEMENT_SQL` (every statement, the equity and cash-flow paths, the close
checklist's mapping step), the close checklist's balance test, `account_ledger`'s opening balance, the notes'
cumulative and range figures, and the GR/IR control's own balance.

**The three things a cache needs:**

| what | why |
|---|---|
| `fin.verify_account_rollup(tenant, as_of)` | recomputes from the lines, returns only disagreements, with both figures |
| `fin.rebuild_account_rollup(tenant)` | for the one case the triggers were off (restore, bulk load under `replica`); **not granted to the runtime role** |
| `GET /finance/controls/account-rollup` + `finance.ledger.verify` | the operator's door, separate from reading the reports it witnesses |

## 3. The measurement — before and after, same book, same process

| path | before (E28, from the lines) | after (E29, from the projection) |
|---|---:|---:|
| the trial balance, as of today | 1,726 ms | **3 ms** |
| the trial balance, as of 30 June | 1,670 ms | **3 ms** |
| a posting, guards on, triggers now maintaining the projection | 9 ms | **10 ms** |
| one account's ledger (its lines, plus a projected opening balance) | 49 ms | **52 ms** |
| the projection's verifier | — | 880 ms |
| rows the reports read | 1,020,002 lines | **1,202** |

The instrument now measures both shapes in one run (`the trial balance from the lines (pre-E29)` and
`the projection's verifier` are rows in `evidence/platform/load_ledger.txt`), so the before/after is reproducible
rather than a paragraph of prose. The posting number is the honest price: the projection is maintained inside the
posting transaction, and at a million lines that costs about a millisecond — inside the noise of a posting.

## 4. The cardinalities that had to be right, and the tests that hold them

| case | what the projection must say | test |
|---|---|---|
| a posted entry | one row on the day, both sides separate | `test_a_posting_lands_in_the_projection_with_the_figures_of_its_lines` |
| a draft, then posted | nothing while a draft; then **all** its lines once | `test_a_draft_is_not_projected_and_the_posting_brings_every_line_at_once` |
| a back-dated entry | on its own day | `test_a_backdated_entry_lands_on_its_own_day` |
| a reversal | both legs kept, netting to zero | `test_a_reversal_nets_the_projection_without_erasing_what_happened` |
| a closing entry | projected with `closing = true`; P&L unaffected | `test_a_closing_entry_is_projected_as_closing` |
| the report vs the lines | equal, per account | `test_the_trial_balance_reads_the_projection_and_agrees_with_the_lines` |
| the ledger's opening balance | projected, not scanned | `test_a_ledgers_opening_balance_is_read_from_the_projection` |
| the runtime role | cannot write, cannot rebuild | `test_the_runtime_role_cannot_write_the_projection_or_rebuild_it` |
| another tenant | sees none of it | `test_the_projection_of_one_tenant_is_invisible_to_another` |
| a projection that drifted | the verifier names it; the report drops the account **and stops balancing**; the rebuild repairs | `test_the_verifier_names_an_account_that_drifted_and_the_rebuild_repairs_it` |
| a negative figure | refused by a constraint | `test_the_table_refuses_a_negative_figure` |

Plus four API tests for the control door: the verdict and its contract, drift reported with both figures, a reader of
the trial balance refused (**403**), and an AI actor allowed — a read-only check is a read, and the AI boundary in this
product has always been about writing.

## 5. Three design traps, and how they were stepped around

1. **`POSTED → REVERSED` is not a change.** Both statuses are counted and the reversal is its own posted entry with
   the opposite lines. A trigger that subtracted the original and added the reversal would be right once and wrong
   twice. The trigger compares *counted-ness*, not status, and the reversal case is tested.
2. **A line's `UPDATE` cannot reach a counted entry** (`fin.guard_line_immutable`), so the line trigger is
   `INSERT`/`DELETE` only. A branch "for safety" is a second path that can double count — the kind of defence that
   creates the bug it was written to prevent.
3. **The runtime role must not be able to repair what it broke.** Rebuild is an operator's act, held by nobody the
   application can authenticate as; otherwise the verifier degenerates into a check that the application ran its own
   repair.

## 6. What a reader sees when the projection is wrong

The drift test does it the cheapest possible way — a superuser deletes a projected row, which is the state a bad
restore or a bug in a future trigger would leave — and asserts two layers:

* the account **drops out of the trial balance** (it joins through the projection) and the report's `balanced` flag
  turns **false**, because the other side of its entry is still there;
* the verifier names it with `projected_debit = 0`, `ledger_debit = 800`, `projected_lines = 0`,
  `ledger_lines = 1` — and the rebuild puts it back to consistent and the report back to balanced.

The first is a symptom. The second is the control.

## 7. The upgrade, and the defect found while writing it

Migration `0021` creates the projection, back-fills **every tenant that has ever posted an entry** inside the
migration's transaction (a projection that starts empty makes the first report after an upgrade read zero, and be
believed), and refuses a downgrade unless `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1` — because from E29 the application
reads a table that would otherwise be gone.

Writing it surfaced **D-106**, the second half of D-98: `seed_system_roles` runs once, at provisioning, so re-reading
the catalogue tells an upgraded installation that a permission exists while granting it to nobody. E24's, E26's and
E27's permissions are in the same state today. This migration grants `finance.ledger.verify` to `OWNER`, `ADMIN` and
`AI_AGENT` on **514 existing tenants' roles**; the general reconciler is filed rather than implied.

## 8. What the gate says

```text
bash tools/run_platform_checks.sh                     →  RESULT: PASS — all platform checks green
pytest tests/integration (PostgreSQL 16)              →  499 passed
tools/run_load_checks.sh                              →  RESULT: PASS — measured 1,020,002 lines
pytest tests/ tests/ (PostgreSQL 16.2)                →  1200 passed (was 1185)
pytest tests/ (no database)                           →  688 passed, 512 skipped
alembic upgrade head / downgrade -1 (both directions)  →  clean, and the downgrade refuses by design
```

## 9. What this epic did not do

- It did not partition anything, and the measurement still says not to (D-103): the projection removed the pressure.
- It did not make the balance sheet measurable on the instrument's chart (`FIN-MAPPING-INCOMPLETE`, unchanged): a
  statement needs a mapped chart, and the instrument's two hundred accounts are deliberately unmapped.
- It did not build the general permission reconciler (D-106), or a scheduled verifier run (D-104's neighbour): the
  door exists, nothing walks through it on a timer yet.
- It did not touch the ledger's own figure anywhere: every sum it now answers from was, and still is, the sum of the
  lines — `fin.verify_account_rollup` is the statement of that, and the 11 integration tests are the proof.
