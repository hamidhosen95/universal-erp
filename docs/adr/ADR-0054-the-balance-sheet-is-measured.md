# ADR-0054 — The balance sheet is measured: a book that is a company, and an equation that is not made of captions

**Status:** accepted (epic E45). **Builds on:** ADR-0004 (the accounting core), ADR-0025 (a closing entry belongs to
the balance sheet, and the income statement reports trading), ADR-0026 (the period lock and the transfer),
ADR-0027 (the package is a set: its statements must agree with each other), ADR-0037 (measure before you
partition — the load instrument), ADR-0038 (the projection the statements read), ADR-0041 (the drill-down's page),
ADR-0050 (the planner reads a book it has been told about), and §14.8 of the accounting engine (the golden files).

## Context

`docs/finance/ACCOUNTING_ENGINE.md` §13 has carried one row for weeks, and the row is a confession:

> **Statements** — read from the projection, never from `journal_line` scans — **not measured end to end**: the
> balance sheet still cannot render on the load instrument's chart (`FIN-MAPPING-INCOMPLETE`), so the movement query
> is measured through the trial balance, not the statement.

The claim the row could not make was never a claim about performance. It was a claim about **whether the statements
work at all**, and the reason they could not be checked is worth stating plainly, because it is not a bug:

**The only book in the building was not a company.**

E28's load instrument (`backend/tools/load_ledger.py`) built a chart of a hundred assets and a hundred liabilities.
It was a good chart for what it was for — a hundred accounts on each side, so every generated entry was balanced by
construction and a drill-down per account read a fraction of the book rather than all of it. But a chart of assets
and liabilities has no equity in it, no revenue and no expense, so:

* **the accounting equation could not be computed from it.** `assets = liabilities + equity + result` needs an equity
  account and a result. There was neither;
* **no account was mapped to a statement section**, because there was nothing to report on. A mapping is tenant data
  and a chart nobody has mapped is a chart whose statements must refuse;
* and so the balance sheet **refused**, by name and correctly: `FIN-MAPPING-INCOMPLETE`.

That refusal is the product working. What was missing was a book on which the product could be *seen* to work.

Meanwhile the accounting engine's §14.8 still asked for something that had never been delivered: *"Golden files —
trial balance, P&L, balance sheet, cash flow for a scripted month of trading, expected values prepared independently
by an accountant."* E10 wrote the oracle for procure-to-pay, E14 for order-to-cash, and nothing wrote the oracle for
the four statements — because there was no chart on which the four statements could be read.

Three questions had never been asked of the product, and could not be asked:

1. **Do the four statements agree with each other?** E18 proved they agree on a *package* (the notes tie after the
   closes), and the individual statements had unit tests, but no run had put all four on one book and asked.
2. **Is the equation computed from the account types, or from the captions?** The engine says the former
   (`reporting._build_single`: *"The identity is computed from account types, not from captions: a section can be
   renamed by a tenant, the accounting equation cannot"*), and nobody had tried to break it.
3. **Does the refusal still stand?** A chart that maps everything proves nothing about a chart that maps one thing
   less — unless the one thing less is taken away and the refusal is watched.

## The decision

### 1. The instrument's book is a company (E45)

The load instrument's chart is now a company: cash, trade receivables, inventory and plant; trade payables and a
long-term loan; share capital and retained earnings; sales, cost of sales and operating expenses — eleven control
accounts, widened with eighty customers, eighty stock locations and eighty suppliers so that the drill-down still
reads a fraction of the book.

The chart lives in one place, `backend/tools/statement_company.py`, and the instrument and the tests use the same
one: the load instrument's book and the book the tests check are the same company at two widths.

**Every account is mapped through the audited door.** `reporting.set_mapping` — not an `INSERT` into
`fin.account_mapping`. A mapping is tenant data; a mapping written behind the product's back is a mapping nobody
can explain; and the statements' refusal is only meaningful if every mapping that *does* exist was put there on
purpose. The instrument writes its chart through `fin.create_account` and `reporting.set_mapping`, and the tests
assert that the audit trail holds a row for every mapping.

**The opening position goes through the staged import.** `reporting.stage_import` → `reporting.post_import`: the
batch is validated (the accounts exist, the batch balances, the accounts are postable, the date is in an open
period) and posted by the ordinary engine. The instrument's book therefore opens the way a tenant's book opens.

### 2. The volume is what a company writes (E45)

The bulk load used to write an anonymous pair — a debit on an asset and an equal credit on a liability. That makes a
ledger; it does not make a company, and a company is what the statements are for. The volume is now five ordinary
events, each balanced by construction:

| leg | the event | debit | credit | amount |
|---:|---|---|---|---:|
| 0 | a sale on credit | a customer's receivable | sales | 100k |
| 1 | the customer pays | cash | the same receivable | 80k |
| 2 | stock bought on credit | a location's inventory | a supplier's payable | 60k |
| 3 | the supplier is paid | the same payable | cash | 40k |
| 4 | the month's costs | operating expenses | cash | 20k |

Per five entries the company collects 80, keeps 20 of the stock it bought, owes 20 to its suppliers and has earned
80 — so cash grows by 20k, the receivables by 20k, the inventory by 60k, the payables by 20k and the result by 80k.
**Assets = liabilities + equity + result holds at every entry, because every entry is balanced.** That is not a
property the statements are asked to check afterwards; it is what a balanced ledger *is*.

### 3. The equation is computed from the account types, and this is proved by trying to break it (E45)

The engine computes the identity from `fin.account.account_type` — not from the section a tenant mapped an account
into, and not from the caption on the line. E45 proves it by breaking it: the long-term loan is mapped into a
section the tenant calls **"Share capital and reserves"**, and the balance sheet presents a debt under a caption
about equity — and the equation still balances, because the equation was never read from the caption.

The test reads the account types from the chart itself and does the arithmetic independently, so it would disagree
with the engine if the engine ever started deciding the equation from a name.

### 4. The refusal stands, and the instrument proves it (E45)

The instrument unmaps an account **that has a balance**, reads the balance sheet, and shows the refusal — with the
account's own code in the message — before mapping it again and watching the statement render. An account with no
balance is not an unmapped account with a balance, and the statements are entitled to ignore it.

### 5. The golden files exist (E45, §14.8)

`backend/tests/integration/test_statements_measured.py` holds a scripted year of a company whose figures were worked
out **by hand before any code ran**: cash 1,090,000 · receivables 240,000 · inventory 785,000 · plant 90,000 ·
assets 2,205,000 = payables 120,000 + loan 400,000 + capital 600,000 + result 1,085,000. No expectation is derived
from the service under test. The same file proves the four statements agree, that the equation survives a misleading
caption, that the refusal names the account, and that twelve closes still move the result into retained earnings.

## Consequences

* **The §13 row is now a measurement.** On a book of 510,001 entries (1,020,003 lines) the four statements cost **4–10 ms**
  and **do not grow with the book** (the balance sheet 5.9 ms → 4.7 ms, the profit-and-loss 5.0 → 3.5, the equity
  statement 12.7 → 8.4, the cash-flow 4.9 → 3.7), while the drill-down — which reads the lines — **does** (2.7 ms →
  21.6 ms). The contrast is the architecture of E29 and E32 stated in one table: the statements read the projection,
  and the drill-down reads the book.
* **The chart changed, and that is visible.** The load instrument's book is now 251 accounts and a company, so the
  numbers in the §13 table that were measured on the old chart are re-measured on the new one: the trial balance
  **4 ms** against **743 ms** from the lines (1,262 projected rows), a posting **9 ms**, one account's ledger
  **19 ms**. The evidence file says which chart it was measured on.
* **The volume now has a meaning.** A load test that writes the product's own business is a load test; one that
  writes a random debit and an equal credit measures the table's size and not the product's work. The scale test
  (`tests/integration/test_ledger_scale.py`) was updated to the new chart and now asserts the volume's shape.
* **The cost.** The instrument creates 251 accounts and 251 mappings through the product's doors on every run — a
  few seconds, paid once per run, and the reason the mappings are real. The integration suite gained eight tests
  (three seconds) and the unit suite six.
* **What this does not settle.** The statements are measured at a million lines, not a hundred million; the drill-down
  is still the path that grows with the book (E31's D-109 was closed by E32's bounded page, not by this); and the
  100M-line assumption remains an assumption (D-103).

## Alternatives

* **A second instrument, `load_statements.py`, beside the load instrument.** Rejected: two instruments measuring one
  book is how two instruments start disagreeing about what a book is. The statements are measured *on the load
  instrument's book*, which is the whole point of the row.
* **Leave the chart alone and measure the statements on a second tenant.** Rejected: the row is about the load
  instrument's chart, and a book nobody can report on is a book nobody can report on.
* **Write the mappings with raw SQL, for speed.** Rejected: the refusal (`FIN-MAPPING-INCOMPLETE`) is only meaningful
  if every mapping that exists was put there on purpose, and a mapping nobody chose cannot be explained.
* **Compute the equation in the instrument from the statement's sections.** Rejected: that would measure the captions.
  The instrument reads the account types from the chart, independently of the engine, so the two can disagree.
* **Rename a section to prove the point.** Rejected: there is no door for renaming a section, and inventing one is a
  bigger change than the claim needs. Mapping an account into a misleadingly-named section is the same experiment
  through doors that exist.

## Approval

Owner sign-off is required for anything that changes a load instrument's chart or the meaning of a number already
quoted in `docs/finance/ACCOUNTING_ENGINE.md` §13. This ADR records the change; the numbers it quotes are
re-measured in `evidence/finance/statement_measurements.txt` and `evidence/finance/integration_statements_measured.txt`.
