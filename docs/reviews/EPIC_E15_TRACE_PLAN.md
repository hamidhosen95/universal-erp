# EPIC E15 — Provenance: where did this number come from?

**Status: delivered.** This document was the gate; the build proceeded on it under the owner's standing
instruction. The delivery record is [`EPIC_E15.md`](EPIC_E15.md) and the decision is ADR-0024; §7 records
where the build departed from the plan.

**What this epic exists to close.** Not a defect in a number — a gap in the **argument**.

Two proof epics now exist, one per side of the ledger. E10 walked a purchase order to a closed period;
E14 walked a customer to a locked month. Both compare every layer to figures computed by hand. What
neither of them, nor E04c's drill-down, lets a reader do is start from **one number in a statement** and
follow it, hop by hop, to the documents that produced it — with the arithmetic checked at each hop.

`reporting.account_ledger()` gets as far as the **lines** behind an account: entry number, date,
description, debit and credit. It stops there. The `source_type`/`source_id` pair that every entry carries
is printed as a string and never resolved, so:

- a reader sees `AR_DOCUMENT` beside a line and has to go and find the invoice themselves;
- nothing checks that the source **exists** — a `source_id` that names nothing is invisible;
- nothing checks that the entry's control-account line **equals** the document it claims to come from;
- and the two permissions that matter (`finance.entry.read` to see the ledger, `finance.ar.read` /
  `finance.ap.read` to see a party's document) are not related to each other at this seam by anything
  except habit.

For an ERP, that is the difference between an audit trail and a table of dates. A reviewer outside the
company asks *"show me"*, and the product currently answers with a UUID.

## 1. What a trace is

`GET /api/v1/finance/entries/{entry_id}/trace` returns **one entry, its lines, what produced it, and the
checks that tie them together**:

```jsonc
{
  "entry":  { "id": "…", "entry_no": 12, "entry_date": "2026-11-20", "status": "POSTED",
              "source_type": "AR_ALLOCATION", "description": "Receipt RCT-1 — CUST-1" },
  "lines":  [ { "account_code": "1010", "debit": "6000.0000", "section": "BS-ASSET-CURRENT" },
              { "account_code": "1200", "credit": "6000.0000", "section": "BS-ASSET-CURRENT" } ],
  "origin": { "kind": "AR_ALLOCATION", "reference": "RCT-1", "amount": "6000.0000",
              "document": { "no": "INV-1", "party": "CUST-1", "total": "10000.0000",
                            "open_amount": "2500.0000" } },
  "checks": [ { "code": "ENTRY_BALANCED", "ok": true, "detail": "debits 6000.0000 = credits 6000.0000" },
              { "code": "SOURCE_RESOLVES", "ok": true, … },
              { "code": "AMOUNT_TIES", "ok": true, "detail": "allocation 6000.0000 = entry line 6000.0000" },
              { "code": "LINES_MAPPED", "ok": true, "detail": "2 line(s) mapped to a statement section" } ]
}
```

**A trace is a checklist for one entry**, in the same vocabulary as the close (ADR-0023): four named checks,
each `PASSED` or `FAILED` with the two numbers it compares. That is deliberate — the product already has one
way of saying *"these two computations must agree"*, and a second would be a second thing to learn.

## 2. The four checks, and what each one catches

| Check | The claim | What it catches |
|---|---|---|
| `ENTRY_BALANCED` | the entry's base debits equal its base credits | a corrupted row — the ledger's own invariant, re-asserted at the point of reading |
| `SOURCE_RESOLVES` | the `source_type` names a document that exists **in this tenant** | an orphaned entry: a `source_id` pointing at nothing, or at another tenant's document |
| `AMOUNT_TIES` | the entry's line on the document's account equals the document's own figure | a document and its journal drifting apart (a partial post, a hand-edited line, a doubled allocation) |
| `LINES_MAPPED` | every line's account is classified into a statement section | a number that is in the ledger and in no statement — the difference between "we posted it" and "it appears" |

`AMOUNT_TIES` is the one with teeth, and it is deliberately **per source kind**: for an `AR_DOCUMENT` the
control-account line must equal the document total; for an `AR_ALLOCATION`/`AP_ALLOCATION` the settlement
line must equal the allocation's amount; for a `PRC_RECEIPT` the accrual line must equal the receipt's
value at the order's price. Each is the tie the module that wrote the entry was already asserting at write
time — a trace re-asserts it **at read time**, which is the only time an auditor cares.

## 3. The permission rule: a trace never reads around a permission

This is the decision the epic exists to make, and it must be made before any code, because the alternative
is a route that quietly becomes a way to read the payables module with a ledger permission.

- The route requires **`finance.entry.read`** — it is a view of an entry, and an entry is what that
  permission names.
- The **document detail** inside `origin` requires the permission that owns the document:
  `finance.ar.read` for a receivable, `finance.ap.read` for a payable, `procurement.order.read` for a
  goods receipt.
- Without it the hop is **not hidden and not silently empty**: it is returned as
  `"withheld": true` with the permission that would have opened it and the fact that it exists. A trace that
  reported "no document" would be lying about the shape of the book; a trace that refused the whole entry
  would make the ledger unreadable to the people allowed to read the ledger.

The ledger chain — entry, lines, and the three checks that do not need the document's contents — is always
visible to a caller holding `finance.entry.read`. `SOURCE_RESOLVES` and `AMOUNT_TIES` are computed
**server-side regardless of redaction**, because withholding a *check* would withhold the answer to the
question the route exists to answer.

## 4. Acceptance criteria

- **AC1** — the route exists, requires `finance.entry.read`, and returns the entry, its lines, the origin
  and four checks for every source kind the product writes: `AR_DOCUMENT`, `AR_ALLOCATION`, `AP_DOCUMENT`,
  `AP_ALLOCATION`, `PRC_RECEIPT`, `MANUAL`, `REVERSAL`, `OPENING`/`CLOSING`.
- **AC2** — `ENTRY_BALANCED` is computed from `base_debit`/`base_credit`, and a doctored unbalanced entry
  (impossible through the service; attempted through raw SQL) is reported `FAILED`.
- **AC3** — an entry whose `source_id` names nothing, or names another tenant's document, reports
  `SOURCE_RESOLVES` `FAILED` with the reason — and the trace itself still returns `200` — because the
  point of the check is to *show* the break, not to refuse to talk about it.
- **AC4** — a receivable traced with only `finance.entry.read` shows `withheld: true` and the permission
  name; the same trace with `finance.ar.read` shows the document; the checks are identical in both.
- **AC5** — a payable and a goods receipt are traced the same way, from a month that has one of each.
- **AC6** — a manual entry (`source_type = MANUAL`) traces cleanly with `SOURCE_RESOLVES` `SKIPPED` — there
  is no source to resolve, and "not applicable" must not print as "fine" (the E09-5 / ADR-0023 vocabulary).
- **AC7** — an unknown entry id, and an entry belonging to another tenant, both return **404** with the same
  problem document: a trace never confirms that another tenant's entry exists.
- **AC8** — the route adds no write path, no table and no migration: a trace is a read.

## 5. Where the proof lives

- `backend/app/finance/trace.py` — the service, with the checks as pure functions where they can be.
- `backend/tests/unit/test_trace_checks.py` — the tie arithmetic, in both directions.
- `backend/tests/api/test_trace_api.py` — the permission and redaction rules, and the 404s.
- `backend/tests/integration/test_trace_flow.py` — one month, four source kinds, traced from the entry a
  reader would actually hold.
- `evidence/finance/integration_trace_flow.txt`, produced by `tools/run_pg_integration_checks.sh`.
- `docs/reviews/EPIC_E15.md` and ADR-0024.

## 6. Non-goals, named

A UI, saved traces, a graph database, cross-tenant tracing (impossible by construction), tracing **forward**
from a document to every entry it ever produced (a document index, not a trace), and time-travel to a past
ledger state (there is no versioned ledger — reversals are the history). Each is a different epic.

## 7. Decisions

| # | Decision | As it will be built |
|---|---|---|
| **E15-1** | What a trace is anchored on | **An entry**, not a statement line or a document. The entry is the only object every module produces and every statement reads. |
| **E15-2** | Vocabulary | The close's: named checks, `PASSED`/`FAILED`/`SKIPPED`, each with the two numbers it compares (ADR-0023's habit, reused). |
| **E15-3** | Redaction | Withhold the *document detail*, never the ledger and never a check (§3). |
| **E15-4** | A broken chain | Reported, not raised: `200` with a failing check. A refusal would hide the finding. |
| **E15-5** | New permission | **None.** `finance.entry.read` for the route; the document permissions are the ones that already own the documents. |
| **E15-6** | Schema | **None.** A trace reads what E04–E14 already wrote; if a tie cannot be computed without a new column, that is a defect for the record, not a migration in this epic. |
| **E15-7** | Forward tracing | Out of scope, named in §6: it is a document index, and it would tempt the route into being a search engine. |
