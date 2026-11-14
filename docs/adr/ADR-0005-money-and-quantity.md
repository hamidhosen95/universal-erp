# ADR-0005 — Money, quantity, FX and rounding representation

| Field | Value |
|---|---|
| Status | PROPOSED |
| Date | 14 November 2026 |
| Related | ADR-0004 |

## Context

Floating-point money is the most expensive defect class in accounting software: it does not appear in tests, it appears in the trial balance months later. The specification forbids `float` for money. The product must also handle quantities with per-UoM precision, catch-weight, and exchange rates needing ≥8 decimal places.

## Decision

1. **Storage:** all monetary and quantity columns are PostgreSQL `NUMERIC`. Money is stored as `NUMERIC(20,6)` (an over-precision column with a currency-defined *display and rounding* scale of 0–4); quantities are `NUMERIC(24,8)`. Exchange rates are `NUMERIC(20,10)` with a `rate_type`.
2. **Currency scale is data**, from the currency registry (`BDT 2`, `JPY 0`, `KWD 3`, `CLF 4`), never hardcoded, with:
   - `HALF_UP` as the default rounding mode (jurisdiction-configurable),
   - a per-transaction setting for *rounding level* (line / tax / document total),
   - an explicit **rounding-difference account** for residual amounts.
3. **Python:** `decimal.Decimal` exclusively in the domain layer, constructed from `str` never from `float`; a `Money` value object carries amount + currency and refuses arithmetic across currencies without an explicit rate. `float` is banned by a lint rule (`ruff` custom rule + `mypy` plugin) and by a CI grep on `money|amount|price|cost` identifiers.
4. **TypeScript:** `bigint` minor units or a decimal library (`decimal.js`); money never enters the client as a JS `number` that will be summed. API serialises money as **strings** with a currency code (`{"amount": "1234.5600", "currency": "BDT"}`) — never as a JSON number.
5. **Rounding policy is applied once, at a defined place** in the pipeline (document level for totals, line level for tax where statute requires), and the *policy that was applied* is stored on the document for reproducibility.
6. **FX treatment:** transaction → functional → group amounts are all stored at posting time; unrealised revaluation and realised settlement compute differences from stored values only. Rate overrides require approval and are audited.
7. **Golden-file tests** for rounding: a table of at least 60 cases (BDT 2dp, JPY 0dp, KWD 3dp, 0.005 boundaries, negative amounts, VAT-inclusive extraction, three-currency triangles) generated independently and reviewed by an accountant.

## Consequences

- The database cannot store a value the ledger cannot represent; reports never re-round.
- Serialisation as strings removes the classic "0.30000000000000004" class of defect between Python and JS.
- Slightly more verbose client code; accepted.
- Performance: `NUMERIC` arithmetic is slower than `float8`; measured and accepted (the workload is I/O- and constraint-bound, not arithmetic-bound).
