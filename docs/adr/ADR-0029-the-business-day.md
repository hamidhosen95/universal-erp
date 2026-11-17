# ADR-0029 — A tenant's day, not the server's

**Status:** accepted (epic E20). **Extends:** ADR-0007 (effective dating in the approval kernel), ADR-0024
(the close checklist's verdict), ADR-0026 (the period lock's edges). **Supersedes:** nothing.

## Context

The product documents a per-company timezone — `docs/localization/BANGLADESH.md` promises `Asia/Dhaka`
"default per company" — and nothing read it. Every default date the product *invents* was
`datetime.date.today()`, the **server's** date in UTC:

```python
service.reverse_entry(...)            date = reversal_date or datetime.date.today()
api.trial_balance(...)                as_of or datetime.date.today()
reporting.balance_sheet(...)          as_of=as_of or datetime.date.today()
ar.aging_report(...) / ap.aging_report(...)   as_of or datetime.date.today()
approval.requires_approval(...)       on_date or now().date()
procurement.gr_ir.cutoff              as_of or datetime.date.today()
```

Dhaka is UTC+6. Between 18:00 and 24:00 UTC a tenant there is already in tomorrow while every default in the
product says today, and between 00:00 and 06:00 local a tenant west of UTC is in the mirror-image position.
The consequences are accounting consequences, not cosmetic ones:

| Act with no date given | What the product did | What the tenant experienced |
|---|---|---|
| reverse an entry | dated the server's day | dated a day before the day they were working in — into the month they had already reported on |
| read the balance sheet | `as_of` = the server's day | yesterday's figures, presented as today's |
| age receivables | `as_of` = the server's day | an item due yesterday was not yet overdue |
| judge an approval policy | `on_date` = the server's day | the wrong effective-dated authority at every boundary |
| value the GR/IR accrual | cut-off = the server's day | the wrong receipts in the accrual at a period end |

That is defect **D-88**. It is invisible in every test that runs in one timezone, and it is silent: the answer
looks like an answer.

## Decision

### 1. The tenant's business day is the day in its region's zone

One module, `app/platform/clock.py`, answers *"what day is it for this tenant?"*:

```python
def tenant_business_date(session, tenant_id) -> date:
    return now().astimezone(ZoneInfo(tenant_zone_name(session, tenant_id))).date()
```

The region is read inside the caller's tenant session (`platform.tenant` is RLS-scoped and `app_rw` may read
it), so no cache can go stale and no second connection is opened.

### 2. Regions are a closed set, and an unknown one is refused

`REGION_ZONES` maps region → IANA zone, and `provision_tenant` refuses a region that is not in it
(`TENANT-REGION-UNKNOWN`, 422, naming the known regions). The alternative — defaulting to UTC — would make the
wrong business day **silent**, which is the defect this ADR exists to remove. A tenant therefore cannot exist
whose day the product cannot compute.

`TenantRead.timezone` exposes the derived zone, so a client can see which calendar the dates mean.

### 3. Defaults move; supplied dates never do

The defaults the product *invents* become the tenant's day: report `as_of` (trial balance, balance sheet, both
aging reports), the reversal date, the approval gate's `on_date`, the R&D project's close date, and the GR/IR
cut-off. A date the caller supplies is never reinterpreted — a client that says 31 January means 31 January,
in its own calendar.

The default is also **visible**: every report returns the `as_of` it used, and the GR/IR route echoes the
cut-off it computed with. A default a reader cannot see is a default a reader cannot check.

### 4. Instants stay UTC

`posted_at`, `created_at`, `checked_at`, `decided_at` remain UTC (they are instants, and a ledger that records
instants in local time cannot order them across a DST change or a region move). The scheduler's `next_run_at`
stays UTC too: jobs run on a clock, accounting runs on a calendar. The distinction is the whole of the rule —
**a day is a calendar fact, an instant is not.**

## Consequences

- **Dates mean what the tenant's region says they mean**, and the product now agrees with its own localization
  documentation. The proof freezes `clock.now()` at 19:30Z on 31 January: Dhaka's business day is 1 February,
  London's is 31 January, and the same instant is two different reporting days for two tenants.
- **One seam for time.** `clock.now()` is the only place "the current instant" is read in this path, so the
  next question about time — a fiscal calendar that is not Gregorian, a scheduled job that must run at local
  midnight — has one place to look.
- **An unknown region is a provisioning error**, not a runtime surprise.
- **Existing rows are unaffected**: every tenant on the book is `bd-dhaka-1`, so no migration is needed and no
  stored date changes meaning. A tenant whose region is later removed from the table fails **closed** with
  `TENANT-REGION-UNKNOWN` rather than being dated wrongly.
- **Found, numbered, and not fixed here — D-89.** Because `fin.assert_period_open` refuses *every* update into
  a locked period (ADR-0026 admitted exactly one door, the closing transfer), the manual reversal path is
  unavailable for an entry in a closed month: marking the original `REVERSED` is an update to a locked row,
  even when the reversing entry is dated in an open period. A correction there must be an adjusting entry
  instead. E20 is about dates; changing what the lock admits is an ADR-0026-shaped decision with its own
  negative controls, so it is recorded as a defect and pinned by a test rather than patched here.
- **Not claimed:** per-tenant fiscal calendars that differ from the Gregorian year, DST-correct *scheduling*
  of jobs, and per-user time zones (the tenant is the unit of accounting).
