# EPIC E45 — The balance sheet, measured

**Status:** delivered. **ADR:** `docs/adr/ADR-0054-the-balance-sheet-is-measured.md`.
**Evidence:** `evidence/finance/statement_measurements.txt` (the statements on a company, at production size) and
`evidence/finance/integration_statements_measured.txt` (the figures worked out by hand, the agreement, the
captions, the refusal, the close). **Reproduce:** `./tools/run_statement_checks.sh`.

---

## 1. Why this epic existed

The accounting engine's performance table (§13) carried one row that was not a measurement but a confession:

> **Statements** — read from the projection, never from `journal_line` scans — **not measured end to end**: the
> balance sheet still cannot render on the load instrument's chart (`FIN-MAPPING-INCOMPLETE`), so the movement query
> is measured through the trial balance, not the statement.

Three claims about the statements had never been checked, because the only book in the building was not a company:

1. **Do the four statements agree with each other?** — never asked on one book.
2. **Is `assets = liabilities + equity` computed from the account types, or from the captions?** — the engine says the
   former; nobody had tried to break it.
3. **Does the refusal still stand?** — a chart that maps everything proves nothing.

And §14.8 of the accounting engine had been waiting since Phase 0 for something that had never been written:
*"Golden files — trial balance, P&L, balance sheet, cash flow for a scripted month of trading, expected values
prepared independently by an accountant."*

E45 wrote the book those questions need, and then asked them.

## 2. The state, built rather than described

### The chart is a company

`backend/tools/statement_company.py` holds the company's chart — eleven control accounts, used by the instrument and
by the tests alike:

| code | account | type | cash | section |
|---|---|---|---|---|
| 1010 | Cash at bank | ASSET | ✔ | BS-ASSET-CURRENT |
| 1110 | Trade receivables | ASSET | | BS-ASSET-CURRENT |
| 1210 | Inventory | ASSET | | BS-ASSET-CURRENT |
| 1510 | Property, plant and equipment | ASSET | | BS-ASSET-NONCURRENT |
| 2010 | Trade payables | LIABILITY | | BS-LIABILITY-CURRENT |
| 2510 | Long-term loan | LIABILITY | | BS-LIABILITY-NONCURRENT |
| 3010 | Share capital | EQUITY | | BS-EQUITY |
| 3110 | Retained earnings | EQUITY | | BS-EQUITY-RETAINED |
| 4010 | Sales | INCOME | | PL-INCOME |
| 5010 | Cost of sales | EXPENSE | | PL-COGS |
| 5110 | Operating expenses | EXPENSE | | PL-EXPENSE |

The load instrument widens it with eighty customers, eighty stock locations and eighty suppliers, so the drill-down
still reads a fraction of the book (E28's reason for a wide chart) while the book is a company.

### The mappings go through the door

`reporting.set_mapping` — not an `INSERT` into `fin.account_mapping`. The sections are installed by
`reporting.bootstrap_sections`, and every mapping is audited (`finance.account.map`); the integration test asserts
that the audit trail holds a row for every account in the chart.

### The opening position goes through the import

`reporting.stage_import` → `reporting.post_import`: three rows (cash 1,000,000 · capital 600,000 · loan 400,000),
validated before they post, posted by the ordinary engine, recorded as a batch with `status = 'POSTED'` and linked
to an entry whose `source_type` is `OPENING`.

### The volume is what a company writes

The bulk load's five legs (ADR-0054 §2), each balanced by construction:

| leg | the event | debit | credit | amount |
|---:|---|---|---|---:|
| 0 | a sale on credit | a customer's receivable | sales | 100k |
| 1 | the customer pays | cash | the same receivable | 80k |
| 2 | stock bought on credit | a location's inventory | a supplier's payable | 60k |
| 3 | the supplier is paid | the same payable | cash | 40k |
| 4 | the month's costs | operating expenses | cash | 20k |

Per five entries: cash +20k, receivables +20k, inventory +60k, payables +20k, result +80k — and
`assets = liabilities + equity + result` holds at every entry, because every entry is balanced.

## 3. What the statements say

Measured by `backend/tools/load_ledger.py` on a book of 510,001 entries (1,020,003 lines — the 510,000 generated
plus the opening position — 251 accounts, 1,262 projected rows), on PostgreSQL 16.2 — the full output is
`evidence/finance/statement_measurements.txt`:

| statement | what it reads | a company's year | at production size | grew with the book? |
|---|---|---:|---:|---|
| the balance sheet | the projection, to the year end | 5.9 ms | 4.7 ms | no |
| the profit-and-loss statement | the projection, over the year | 5.0 ms | 3.5 ms | no |
| the equity statement | the projection, opening and range | 12.7 ms | 8.4 ms | no |
| the cash-flow statement | the projection, classified and reconciled | 4.9 ms | 3.7 ms | no |
| **one account's ledger (the drill-down)** | **its lines** | **2.7 ms** | **21.6 ms** | **yes** |

The last row is the point. The statements read the projection and do not grow with the book; the drill-down reads the
lines and does. That difference is E29's projection and E32's bounded page, stated in one table — and it was
unmeasurable while the balance sheet could not render at all.

## 4. The four statements agree

From `evidence/finance/integration_statements_measured.txt`, on a scripted year whose figures were worked out by
hand (cash 1,090,000 · receivables 240,000 · inventory 785,000 · plant 90,000 · **assets 2,205,000** =
payables 120,000 + loan 400,000 + capital 600,000 + **result 1,085,000**):

| what was checked | figures | answer |
|---|---|---|
| the balance sheet, by account type | assets 2,205,000 = liabilities 520,000 + equity 600,000 + result 1,085,000 | yes |
| the income statement's result is the balance sheet's result | 1,085,000 = 1,085,000 | yes |
| the equity statement's result is the income statement's result | 1,085,000 = 1,085,000 | yes |
| the equity statement reconciles to the ledger | opening 0, closing 600,000 | yes |
| the cash-flow statement reconciles to the movement on cash | net 1,090,000, movement 1,090,000 | yes |
| the cash account | 1010 | — |
| an account with a balance and no mapping | `FIN-MAPPING-INCOMPLETE`, naming the account | refused |
| mapped again, the balance sheet renders | — | yes |

And after the twelve closes: the result is nil on the sheet, retained earnings carries the year (1,085,000), the
income statement still reports the year's trading (a closing entry must not turn a trading year into a nil one), and
`assets = liabilities + equity` still holds with no result line at all.

## 5. The equation is not made of captions

The engine computes the identity from `fin.account.account_type`. E45 proves it by breaking it: the long-term loan is
mapped into a section the tenant calls **"Share capital and reserves"**, so the balance sheet presents a debt under
a caption about equity — and the equation still balances, because the equation was never read from the caption.

The test reads the account types from the chart itself and does the arithmetic independently, so it would disagree
with the engine if the engine ever started deciding the equation from a name.

## 6. What changed

| file | change |
|---|---|
| `backend/tools/statement_company.py` | **new** — the company's chart, its mappings, its opening position, its year of trading, and its twelve closes |
| `backend/tools/load_ledger.py` | the chart is a company (five account types, every account mapped through the audited door); the opening position goes through the staged import; the volume is five ordinary events; the four statements are measured before and after the volume, and the agreement and the refusal are answered |
| `backend/tools/reset_ledger_db.sh` | **new** — rebuild the measurement database, because the instrument measures one book |
| `backend/tests/integration/test_statements_measured.py` | **new** — eight tests: the golden figures, the agreement, the captions, the refusal, the close, the audited mappings, the import, and the load instrument's own chart |
| `backend/tests/unit/test_statement_company_chart.py` | **new** — six tests: the chart's shape, with no database |
| `backend/tests/integration/test_ledger_scale.py` | follows the instrument's new chart and asserts the volume's shape (two lines per volume entry; the opening position is one entry of three) |
| `docs/finance/ACCOUNTING_ENGINE.md` | §13's Statements row is now a measurement; §13.1 and §14.8 say so; §16 records the state |
| `tools/run_statement_checks.sh` | **new** — the reproducible run that writes both evidence files |
| `docs/architecture/DEPLOYMENT.md` | the load instrument now fills a company and measures the statements on it |

**No migration, no SQL file, no new permission, no change to the API.** E45 changes an instrument and a body of
evidence, not the product's shape. (The OpenAPI contract is unchanged: 117 paths / 145 operations.)

## 7. The decisions

1. **One chart, two widths.** The instrument's book and the tests' book are the same company. A second chart would
   have been a second thing to keep in step.
2. **The mappings go through `set_mapping`.** A mapping written behind the product's back is a mapping nobody can
   explain, and the refusal is only meaningful if every mapping that exists was put there on purpose.
3. **The opening position goes through `stage_import` → `post_import`.** The book opens the way a tenant's book
   opens, and the guards it walks past are the ones it says it walks past.
4. **The volume is company-shaped.** A load test that writes the product's own business measures the product; one
   that writes a random debit and an equal credit measures the table's size.
5. **The instrument proves the refusal itself.** It unmaps an account that *has a balance*, watches the statement
   refuse, and maps it again. An account with no balance is not an unmapped account with a balance.
6. **The golden files' figures are worked out by hand.** No expectation in the new integration file is derived from
   the service under test.

## 8. What it costs

* The instrument creates 251 accounts and 251 mappings through the product's doors on each run — a few seconds, once
  per run, and the reason the mappings are real.
* The integration suite gained eight tests (~3 s); the unit suite six (no database).
* The chart changed, so every number in §13 that was measured on the old chart is re-measured on the new one. The
  evidence file says which chart it was measured on.
* The drill-down still grows with the book. E32 bounded its page; it did not make it constant, and nothing here
  claims otherwise.

## 9. The tests

| file | what it proves |
|---|---|
| `tests/unit/test_statement_company_chart.py` | the chart has all five account types, one cash account, every account's section agrees with its own type (statement and side), the breadth does not collide with the control accounts, and the opening position balances |
| `tests/integration/test_statements_measured.py` | the chart is mapped and every mapping was audited; the opening position went through the staged import; the four statements render the figures worked out by hand; the statements agree; the equation survives a misleading caption; an unmapped account stops the statements and names itself; the balance sheet renders on the load instrument's own chart; the close moves the result into retained earnings and the statements still agree |
| `tests/integration/test_ledger_scale.py` | the instrument's volume is still balanced, still two lines per entry, still coherent at volume — now as a company |

## 10. What is next

* **The 100M-line run** (D-103) — still an assumption, still never performed.
* **D-116** and the rest of the long tail, unchanged.
* The §13 rows that remain open: the ledger is still unpartitioned, the drill-down still grows with the book, and the
  reporting replica is still not built.
