# EPIC E15 — Provenance: where did this number come from?

**Status: delivered.** One route, four checks, every module. 34 new tests, no schema, no permission —
and the convention the ledger had been keeping to itself, written down.

E10 proved purchasing and E14 proved selling. E15 makes the **path** walkable by somebody who was not there
when the figures were written: `GET /api/v1/finance/entries/{id}/trace` returns the entry, its lines, what
produced it, and the checks that tie them together.

---

## 1. The gap it closed

`reporting.account_ledger()` answers *which lines moved an account*. Beside each line it prints
`source_type` and `source_id` — and stops. So:

- a reader saw `AR_DOCUMENT` and had to go and find the invoice;
- nothing checked the source **existed**, so an orphaned `source_id` was invisible;
- nothing re-checked that the entry's control-account line **equalled** the document, although every writing
  module checks exactly that once, at write time — which is the one moment an auditor does not care about;
- nothing said whether a balance was in a statement at all.

For an ERP that is the difference between an audit trail and a table of dates. A reviewer asks *"show me"*,
and the answer was a UUID.

## 2. What a trace is

```jsonc
GET /api/v1/finance/entries/{entry_id}/trace
{
  "entry":  { "entry_no": 12, "entry_date": "2026-11-20", "source_type": "AR_ALLOCATION", … },
  "lines":  [ { "account_code": "1010", "base_debit": "6000.0000", "section_code": "BS-ASSET-CURRENT" },
              { "account_code": "1200", "base_credit": "6000.0000", "section_code": "BS-ASSET-CURRENT" } ],
  "origin": { "kind": "AR_ALLOCATION", "reference": { "reference": "INV-1" },
              "allocation": { "kind": "RECEIPT", "amount": "6000.0000" },
              "document": { "no": "INV-1", "party_code": "CUST-1", "open_amount": "4000.0000" },
              "withheld": false, "permission": "finance.ar.read" },
  "checks": [ { "code": "ENTRY_BALANCED", "status": "PASSED", "detail": "debits 6000.0000 = credits 6000.0000" },
              { "code": "SOURCE_RESOLVES", "status": "PASSED", "detail": "RECEIPT 6000.0000 on INV-1" },
              { "code": "AMOUNT_TIES",    "status": "PASSED", "detail": "the allocation 6000.0000 = entry -6000.0000" },
              { "code": "LINES_MAPPED",   "status": "PASSED", "detail": "2 line(s) mapped to a statement section" } ]
}
```

**A trace is a checklist for one entry** — ADR-0023's vocabulary (named checks, `PASSED`/`FAILED`/`SKIPPED`,
the two numbers compared) reused rather than a second way invented to say "these must agree".

| Check | What it catches |
|---|---|
| `ENTRY_BALANCED` | a corrupted row: the ledger's own invariant, re-asserted where it is read |
| `SOURCE_RESOLVES` | an orphaned entry — a `source_id` naming nothing, another tenant's document, or a string that is not an identifier |
| `AMOUNT_TIES` | a document and its journal drifting apart: the entry's line on the control account against the document's own figure |
| `LINES_MAPPED` | a balance posted and presented nowhere — an account in no statement section |

## 3. What it found

### The ledger's `source_id` means different things per kind — and now says so (D-75)

The trace had to resolve four conventions that had been implicit since E04:

| `source_type` | What `source_id` holds |
|---|---|
| `AR_DOCUMENT`, `AP_DOCUMENT` | the document id |
| `AR_ALLOCATION`, `AP_ALLOCATION` | **the document that was settled**, not the allocation — the allocation is found by `entry_id` |
| `PRC_RECEIPT` | the receipt id |
| `OPENING` | **nothing**: the batch points at the entry (`fin.import_batch.entry_id`), because the entry must exist before the batch can |

None of these is wrong; all of them were undocumented, and a fifth module would have invented a fifth
meaning. ADR-0024 §5 writes the table down, and the resolver follows *the link the writer made* rather than
the one that would have been convenient.

### `source_id` is text, and the check must survive that (D-76)

The first version of the resolver treated "no `source_id`" and "a `source_id` that is not a UUID" as the
same failure. The integration test caught it: `'INV-1'` reported as *"no source"*, which is a false
statement about the book. The two are now separate findings, in words.

## 4. The decision the epic exists to make (ADR-0024 §3)

**Redaction withholds the document, never the ledger and never a check.**

- the route requires `finance.entry.read`;
- the document detail requires the module's own permission (`finance.ar.read`, `finance.ap.read`,
  `procurement.order.read`), and without it the hop is `withheld: true` **naming the permission**;
- the ledger chain and all four checks are never withheld — a check is computed server-side from figures
  both sides of it already contain, and withholding it would withhold the answer.

A test asserts the two traces (with and without `finance.ar.read`) differ in the document and **not** in the
checks, so the rule cannot rot.

## 5. Where it is proved

| Suite | Tests | What it owns |
|---|---:|---|
| `tests/unit/test_trace_checks.py` | **13** | the comparison itself: balance, tie (including the sign convention), mapping, and `SKIPPED` never printing as `PASSED`; the source-kind/permission table |
| `tests/api/test_trace_api.py` | **6** | the guard, the redaction pair, the 404 problem document, the published contract |
| `tests/integration/test_trace_flow.py` | **15** | every source kind on a real book — invoice, receipt, bill, payment, goods receipt, manual, reversal, opening import, closing entry — plus an orphan, a malformed id, an unmapped account, a doctored unbalanced row, and another tenant's entry |

**Breakages are traced too, and reported rather than raised**: an orphan returns `200` with
`SOURCE_RESOLVES: FAILED`, because a trace exists to show the break. The only refusals are entry-level: an
unknown id and another tenant's id return the **same** 404 with the same sentence, so the route cannot be
used to probe for ids.

## 6. Numbers

| Measure | E14 | E15 |
|---|---|---|
| Full `pytest` on PostgreSQL 16 | 915 / 100.79 s | **949 / 109.02 s** |
| — integration | 337 | **352** |
| — everything else | 578 | **597** |
| OpenAPI surface | 129 ops / 103 paths | **130 / 104** |
| Permissions / migrations | 45 / `0001…0014` | **45 / `0001…0014`** (none added) |
| ADRs | 23 | **24** |
| `ruff check`, `ruff format --check`, `mypy app` | clean | clean (73 source files, 144 formatted) |
| Gate scripts | PASS | **PASS** (both) |

`evidence/finance/integration_trace_flow.txt` is the raw output of
`tools/run_pg_integration_checks.sh`, captured in the same run as every other finance file.

## 7. Departures from the plan

1. **`AMOUNT_TIES` for a goods receipt compares the entry's turnover, not a named line.** The accrual entry
   debits the receiving account and credits GR/IR by the same value; comparing "the" line would mean the
   trace guessing which side the module chose. Comparing the entry's debit total to quantity × unit price is
   both stricter and honest.
2. **The allocation join is `entry_id`, not `source_id`** (§3): the plan assumed a direct join and the book
   said otherwise.
3. **A `6100` account in no statement section is created by the test, not the fixture**, so every other test
   in the file traces a *normal* book — an unmapped account is an exception, and a fixture that carried one
   would hide what the check is for.

## 8. What is left

- **Open, unchanged:** `E07-8` multi-company / `ORG-01` (carries D-62), **D-60**, **D-61**, **D-73**, D-66's
  deployment half, and the two conventions recorded here (**D-75**, **D-76**).
- **Named, not built:** forward tracing (document → every entry it produced), a UI over the trace, saved
  traces, and a versioned ledger — the product has none and does not want one; reversals are its history.
- **The next epic.** Three walks now exist — a month of buying, a month of selling, and the path from any
  entry back to its document. What the product still cannot do is **run for a year**: twelve closes, opening
  balances carried forward, retained earnings accumulating period by period, comparatives derived rather
  than entered, and a trial balance that still ties on 31 December. That is the natural next proof, and it
  is the one that will find whatever the monthly walks could not — because a year is where a close's
  arithmetic compounds instead of resetting.
