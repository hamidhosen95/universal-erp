# ADR-0047 — The gate is on every door

**Status:** accepted (epic E38). **Files and closes D-122.**
**Builds on:** E07/ADR-0017 (approval semantics), ADR-0008 (a machine may draft, only a human may post), E09/ADR-0004
(the posting engine is the single door into the ledger).

## Context

E07 built a maker-checker kernel and wired it to four call sites; its review tabulated them and counted the wiring as
finished. It was not. A manual journal has two ways into the ledger:

* **draft it, then post the draft** — `POST /finance/entries` with `post=false`, then `POST /finance/entries/{id}/post`,
  which calls `approval.require_approval(…, JOURNAL_POST, …)` and refuses above the tenant's threshold;
* **create it already posted** — `POST /finance/entries` with `post=true`, which called nothing.

`post` defaults to `true` in the request schema, so the ungated path was the *default* one. A tenant that declared
"every manual journal of 1,000 BDT or more needs a second human" had that control on the deliberate route and not on the
casual one. Nothing failed, because nothing looked at the set of doors as a set: the code was right on each path and
wrong between them.

Reproduced before it was fixed (`test_a_manual_journal_posted_directly_also_needs_approval`, on the E07 fixtures): a
tenant with a 1,000 BDT `JOURNAL_POST` policy accepted a 1,500 BDT manual journal created with `post=true`, and the entry
reached POSTED.

## Decision

**A manual journal may not reach the ledger without clearing the gate, whichever call carries it.** `post_entry` asks the
gate before it writes anything — `_assert_manual_post_clears_the_gate` — and refuses with `APPROVAL-REQUIRED`, the policy
that applies, and the way through:

> save the journal as a draft (post=false), request approval for it (POST /api/v1/platform/approval-requests with
> action_kind JOURNAL_POST and the entry's id), then post the draft (POST /api/v1/finance/entries/{id}/post)

Four properties of that refusal are deliberate:

1. **It is a refusal, not an auto-request.** The gate does not create an approval request (ADR-0017: "the gate refuses;
   the client creates the request"), and it cannot: an approval names an entry, and the entry does not exist yet. The
   answer for a direct post is always *draft it first*, which is the workflow the product already documents.
2. **Nothing is written and no number is burned.** The check runs before the entry row and before the gapless counter
   (ADR-0009), so a refused direct post leaves the book exactly as it found it — asserted, including that the next
   posting keeps the run gapless.
3. **It is scoped to `MANUAL` journals.** A bill's journal, an invoice's, a closing run's and a reversal are governed by
   their own action kinds — a tenant that required approval for an AP bill would otherwise be asked twice, once for the
   bill and once for the journal it produced.
4. **It costs two statements.** *(E39, ADR-0048: **one** in the ordinary case — the policy is read first, without the
   date, and the tenant's business day is read only when a policy exists to judge against it. The numbers below are
   that commit's.)* The policy is effective-dated, so the gate needs the tenant's business day (one read)
   and then the policy itself (one read). Measured on E30's harness, single writer, 200 postings per cell
   (`evidence/finance/approval_gate_cost.txt`): **11 statements and ~8–9 ms p50 per posting against 9 and ~7.3–7.6 ms
   before**, i.e. about 5 % of a posting for a control that a customer asked for. A refusal costs 3 statements and 2 ms
   and touches nothing.

## What makes this not happen again

The defect was not a mistake in the gate; it was a **list that nothing checked**. So the list is now a test —
`tests/unit/test_posting_doors.py`, which reads the package with `ast` (no database, no imports) and pins:

* **exactly one function flips a journal to POSTED** (`_post_in_session`) — the earlier epics kept that true by
  discipline, and this is where discipline becomes a check;
* **the functions that call it are exactly the reviewed doors**, each with the gate it clears: `post_draft` →
  `require_approval`, `post_entry` → `_assert_manual_post_clears_the_gate`, `reverse_entry` → none, with the reason
  recorded next to it;
* **no raw SQL anywhere sets a journal's status to `POSTED`** — a migration or a harness doing `UPDATE fin.journal_entry
  SET status = 'POSTED'` fails the suite.

Adding a fourth door is now a decision with a reviewer, which is the only thing that ever prevented the third.

## Consequences

- **Two doors, one rule**, and an explicit exemption list. `reverse_entry` does not gate: a reversal answers an entry
  that is already on the ledger, moves no new obligation, and gating it would mean a mistake needs approval before it
  can be corrected. `reporting`'s closing and opening journals and every document posting keep their own gates
  (`PERIOD_CLOSE`, `AP_BILL_POST`, `AP_PAYMENT`), which is how ADR-0017 scoped the kernel.
- **The tenant's client sees a 409 with a way through**, not a bare code: `approval_gated` fields name the policy, the
  threshold, the amount and the workflow. The API test asserts the body, not only the status.
- **Turnover cost is on the record**: 2 statements, ~5 % of a posting, measured the same way E30 measured the ledger —
  and **one** statement since E39/ADR-0048, which moved the effective-date filter from the SQL predicate to the rows
  already read, so a tenant with no policy no longer pays for a calendar read to throw away.
- **D-122 is closed** by the fix and by the door list. The class of defect — "a control that exists on one of two paths"
  — is now testable in this product, and the test is cheap enough to extend to other controls (period close, payments)
  when they get a second door.

## Alternatives rejected

- **Gate `post_entry` for every source type.** Simpler, and wrong: an invoice's journal would need its own approval on
  top of the bill's, so a tenant with a `JOURNAL_POST` policy could no longer post an AP bill at all from the AI
  reading path. The action kind names the *obligation*; the journal is a consequence of it.
- **Auto-create the approval request when the gate refuses.** It would make `POST /entries` a route that writes on
  failure, and the request would reference an entry that does not exist yet. It is also the shape ADR-0017 rejected for
  the gate: a request is a record of intent, and a refusal is not an intent.
- **Enforce the gate in PostgreSQL** (a deferred constraint trigger comparing the entry's total against the policy).
  The record of a decision is enforced in the database and stays there; the *gate* is a policy resolution with effective
  dates, currencies and a tenant business day, and duplicating that logic in SQL creates two implementations of one rule —
  a false refusal in production is worse than a missing guard, and the door list catches the case that matters (a new
  path). If the product ever needs the database to enforce it, that is its own decision with its own proof.
- **Ask the gate only when the caller is not "system".** There is no such caller: `post=true` is a human's shortcut on
  the same route a human uses, and the permission that reaches it (`finance.entry.post`) is human-only. The distinction
  the product needed was document versus manual, which is the scope chosen above.
