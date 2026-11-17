# EPIC E20 — What a date means: the tenant's day, not the server's

**Status: delivered** — see `EPIC_E20.md` for what shipped, ADR-0029 for the decision and
`evidence/finance/integration_business_day.txt` for the raw proof. This document is kept as the gate as it was
approved, and §1 is the finding as the clock produced it, before the fix. A second defect found while proving
the reversal path (**D-89**: a closed month's entries cannot be marked reversed) is recorded in the epic and
**not** fixed here, because it changes what the period lock admits (ADR-0026's scope).

**What this epic is.** Nineteen epics proved what the ledger *contains*. This one proves what a **day** means
inside it. The product documents a per-company timezone — `docs/localization/BANGLADESH.md` promises
`Asia/Dhaka` "default per company" — and the money path has never read it: every default date is
`datetime.date.today()`, i.e. **the server's UTC date**.

For a tenant in Chattogram that is not a rounding difference. Dhaka is UTC+6, so between 18:00 and 24:00 UTC
the tenant is already in *tomorrow* while every default date in the product says *today*. The consequences are
accounting consequences:

| Act with no date given | What the product does today | What the tenant experiences |
|---|---|---|
| reverse an entry | dated the server's day | dated a day earlier than the day they are working in — and if that day is in a **closed period**, the reversal is **refused** |
| read the balance sheet | `as_of` = the server's day | yesterday's figures, presented without saying so |
| age the receivables | `as_of` = the server's day | an item due yesterday is not overdue; an item due today is |
| judge an approval policy | `on_date` = the server's day | the wrong effective-dated authority at every month and year boundary |

The last one is the sharpest: effective dating is *how* the approval kernel decides which rule applies
(ADR-0007, E07). Judging it on someone else's calendar means the DOA matrix flips a day late or a day early.

**Defect number: D-88.**

## 1. The shape of the finding

The proof is a clock, not an opinion. With the server at **2026-01-31T19:30Z** — 01:30 on 1 February in Dhaka:

```
tenant's day (Asia/Dhaka)   2026-02-01
server's day (UTC)          2026-01-31      ← what every default said

reverse_entry(no date)      → dated 2026-01-31 → FIN-PERIOD-CLOSED   (January is closed; the act is legitimate)
balance_sheet(no as_of)     → as_of 2026-01-31 → January's figures on 1 February
approval gate(no on_date)   → policy version effective 31 January, not 1 February
```

And the mirror image, one instant later in the day, for a tenant west of UTC: at **2026-02-01T02:00Z** New
York is still 31 January, so the same code dates a New York tenant's acts into February while its own day has
not reached it. **The error is symmetric and per tenant**, which is why the fix cannot be "use UTC+6".

## 2. What the fix is

One module — `app/platform/clock.py` — owns the answer to *"what day is it for this tenant?"*, and everything
that used to call `date.today()` calls it instead:

```python
def tenant_business_date(session, tenant_id) -> date:
    """The tenant's calendar day, from its region — not the server's."""
    return now().astimezone(ZoneInfo(tenant_zone_name(session, tenant_id))).date()
```

- **Region → zone** is one table, `REGION_ZONES`, and it is **closed**: a region we do not know is refused at
  provisioning (`TENANT-REGION-UNKNOWN`, 422), because a silently wrong business day is worse than a refusal.
  A tenant therefore cannot exist whose day the product cannot compute.
- **One clock**, `clock.now()`, so the proof can freeze it — and so the next question about time has one place
  to look.
- **What moves:** the default `as_of` of the trial balance, the balance sheet, both aging reports; the default
  date of a reversal; the default `on_date` of the approval gate and of policy evaluation; an R&D project's
  `closed_on`.
- **What does not move:** timestamps (`posted_at`, `checked_at`, `created_at`, `decided_at`) stay UTC. An
  instant is not a day, and a ledger that records instants in the tenant's local time cannot be ordered across
  a DST boundary or a region move. The scheduler stays UTC too: jobs run on a clock, accounting runs on a
  calendar.

`TenantRead` gains `timezone` (derived from the region, not stored), so the answer is visible to the client
that asks.

## 3. What the proof must show

| Property | How it is asserted |
|---|---|
| the tenant's day is its region's day | with the clock at 19:30Z, a Dhaka tenant's business date is **2026-02-01**; a London tenant's is **2026-01-31** |
| **the act the product refused is now allowed** | a January entry reversed at 19:30Z on 31 Jan is refused today (`FIN-PERIOD-CLOSED`) and accepted after — dated **2026-02-01**, inside February |
| statements default to the tenant's day | balance sheet and trial balance with no `as_of` report 1 February, and the balance sheet's own `as_of` says so |
| aging defaults to the tenant's day | an invoice due 31 January is **1 day** overdue for Dhaka at that instant, and **not yet** for London |
| effective dating uses the tenant's day | an approval policy effective 1 February applies to a Dhaka tenant at 31 Jan 19:30Z, and does not apply to a London tenant at the same instant |
| the error is symmetric | a New York tenant at 02:00Z on 1 Feb is still on 31 January |
| an unknown region cannot exist | provisioning with an unlisted region is refused with `TENANT-REGION-UNKNOWN`, and the refusal names the region |
| the zone is visible | `TenantRead.timezone` is `Asia/Dhaka` for a Dhaka tenant |

## 4. Where the proof lives

- `backend/tests/integration/test_business_day.py` — the table above, against PostgreSQL 16.2 with the clock
  frozen (no sleeps, no real time).
- `backend/tests/unit/test_clock.py` — the region table and the day boundary in both directions, with no
  database.
- `evidence/finance/integration_business_day.txt` — raw output from `tools/run_pg_integration_checks.sh`.
- `docs/reviews/EPIC_E20.md`, ADR-0029, `ACCOUNTING_ENGINE.md` §26.

## 5. Decisions

| # | Decision | As it will be built |
|---|---|---|
| **E20-1** | Whose day is "today" | The **tenant's**, from its region. The product already stores a region per tenant; the localization document already promised a per-company zone. |
| **E20-2** | Unknown regions | **Refused** at provisioning (`TENANT-REGION-UNKNOWN`), not defaulted to UTC. A default would make a wrong business day silent, which is the defect this epic is about. |
| **E20-3** | Which dates move | Defaults the product *invents*: report `as_of`, reversal date, approval `on_date`, project close date. Dates a caller supplies are never reinterpreted. |
| **E20-4** | Timestamps | Stay **UTC**. `posted_at` is an instant; the business day is a calendar concept. Mixing them is how a ledger loses its own ordering. |
| **E20-5** | The scheduler | Stays **UTC**. A job's `next_run_at` is a machine clock; converting it would make a daily job run twice or not at all across a DST change. |
| **E20-6** | Where the region is read | Inside the existing tenant session (`platform.tenant` is RLS-scoped, `app_rw` may read it), so no cache can go stale and no extra connection is opened. |
| **E20-7** | Scope | No schema change, no migration, one new error code, no new route. |

## 6. Non-goals, named

Per-tenant *fiscal* calendars that differ from the Gregorian year (a different epic — the periods table already
admits arbitrary boundaries), DST-correct **scheduling** of jobs, per-user time zones (the tenant is the unit
of accounting), and storing a zone per tenant as configuration instead of deriving it from the region (that is
a product decision with a UI, and the region already answers it).
