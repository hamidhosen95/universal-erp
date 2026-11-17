# ADR-0024 — Provenance: a trace is a checklist for one entry, and it never reads around a permission

**Status:** accepted (epic E15). **Extends:** ADR-0023 (the checklist vocabulary), ADR-0016 (AI authority),
ADR-0003 (RLS). **Supersedes:** nothing.

## Context

E04c gave every statement line a drill-down: `reporting.account_ledger()` returns the posted lines behind an
account's movement. That answers *which lines*. It does not answer the question a reviewer outside the
company asks next — **"show me what made this line"** — because the `source_type`/`source_id` pair every
entry carries is printed as a string and never resolved:

- a reader sees `AR_DOCUMENT` beside a line and has to go and find the invoice;
- nothing checks that the source **exists**, so a `source_id` naming nothing is invisible;
- nothing checks that the entry's control-account line **equals** the document it claims to come from —
  the tie the writing module asserted at write time is never re-asserted at read time, which is the only
  time an auditor cares;
- nothing says whether the amount is in a statement at all, so a balance in an account mapped to no section
  is a number that is posted and presented nowhere.

Two proof epics (E10, E14) demonstrate that the figures are right. Neither demonstrates that the *path* to
them can be walked by somebody who was not there when they were written. For an ERP that is the difference
between an audit trail and a table of dates.

## Decision

### 1. Anchor the trace on an **entry**

Not a statement line, not a document. The entry is the only object every module produces and every statement
reads: an AR invoice, an AP bill, a goods receipt, a receipt, a write-off, an opening import, a closing
entry and a manual journal all become one row in `fin.journal_entry`. A trace anchored anywhere else would
need a second route per module.

### 2. Use the close's vocabulary

`GET /api/v1/finance/entries/{entry_id}/trace` returns four named checks — `ENTRY_BALANCED`,
`SOURCE_RESOLVES`, `AMOUNT_TIES`, `LINES_MAPPED` — each `PASSED`, `FAILED` or `SKIPPED` with the two
numbers it compared. That is ADR-0023's habit reused deliberately: the product already has one way of
saying *"these two computations must agree"*, and a second would be a second thing to learn.

`SKIPPED` is a first-class answer, not a soft pass: a manual entry has no source to resolve, and an opening
batch is a set of lines rather than one amount. Printing those as `PASSED` would repeat the mistake ADR-0019
was written to prevent.

### 3. Redaction withholds the document, never the ledger and never a check

The route requires **`finance.entry.read`**. The document detail inside `origin` additionally requires the
permission that owns that module — `finance.ar.read`, `finance.ap.read`, `procurement.order.read` — and
without it the hop is returned as `withheld: true`, naming the permission that would open it.

Two things are deliberately **not** redacted:

- **the ledger chain**, because a caller allowed to read the ledger is allowed to read the ledger;
- **the checks**, because withholding a check would withhold the answer to the question the route exists to
  answer, and a check is computed server-side from figures both sides of it already contain.

The alternative — refusing the whole entry — would make the ledger unreadable to the people whose job is to
read it. The other alternative — silently returning no document — would state something false: *"nothing
wrote this entry"* and *"a document wrote it that you may not see"* are different facts about the book.

### 4. A broken chain is reported, not raised

An entry whose source does not exist returns **200** with `SOURCE_RESOLVES: FAILED`. A trace exists to
*show* a break; a refusal would hide the finding behind an error the caller cannot act on. The same applies
to a `source_id` that is not an identifier at all: text is text, and the check says so in words.

The one thing that **is** a refusal is an entry that cannot be read: an unknown id, or another tenant's id,
both return `404` with the same problem document. A trace must never confirm that another tenant's entry
exists, and it must not distinguish "no such entry" from "not yours".

### 5. Resolve the link the writer actually made

The epic found the convention and recorded it rather than changing it, because changing it would rewrite
history:

| `source_type` | What `source_id` holds | How the trace joins |
|---|---|---|
| `AR_DOCUMENT`, `AP_DOCUMENT` | the document id | direct |
| `AR_ALLOCATION`, `AP_ALLOCATION` | the **document that was settled** | the allocation is found by `entry_id` |
| `PRC_RECEIPT` | the receipt id | direct |
| `OPENING` | *nothing* — the batch records the entry (`fin.import_batch.entry_id`) | join on `entry_id` |
| `MANUAL`, `REVERSAL`, `CLOSING` | nothing to resolve | `reversal_of_id` / `closes_period_id` are named |

A settlement naming its *document* rather than itself is the right convention — `source_id` means "the
document that caused this entry", everywhere — and an opening import naming nothing is the consequence of
two transactions (the entry must exist before the batch can point at it). Both are now written down, which
is what stops the next module from inventing a third meaning.

## Consequences

- **One route answers for every module.** Receivables, payables, procurement, imports, the close and manual
  journals are traced without a second contract, because the entry is the join point they all share.
- **The tie is re-asserted at read time.** `AMOUNT_TIES` recomputes the figure from the document and
  compares it to the entry's control-account line — the check the writing module performed, performed again
  by somebody who does not trust it.
- **A break is now visible before an auditor finds it**: an orphaned entry, an unmapped account and a
  drifting control line all fail a named check in a response any reader can produce.
- **No new permission and no new table.** The route reads what E04–E14 already wrote; ADR-0016's split is
  respected by requiring the document's own permission for the document's own contents.
- **Still open, named:** tracing *forward* (document → every entry) is a document index and a different
  epic; a UI; saved traces; and a versioned ledger, which the product does not have and does not want —
  reversals are its history.
