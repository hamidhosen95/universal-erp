# EPIC E20 — What a date means: the tenant's day, not the server's

**Delivered 18 November 2026.** Gate: `EPIC_E20_BUSINESS_DAY_PLAN.md` (status: delivered). Decision record:
**ADR-0029**. Engine chapter: `docs/finance/ACCOUNTING_ENGINE.md` §26. Evidence:
`evidence/finance/integration_business_day.txt`.

## What the epic is

Nineteen epics proved what the ledger *contains*. This one proves what a **day** means inside it.

`docs/localization/BANGLADESH.md` has promised a per-company timezone since Phase 0 — `Asia/Dhaka` as the
default — and nothing read it. Every default date the product *invents* was `datetime.date.today()`, the
**server's** date in UTC. Dhaka is UTC+6, so between 18:00 and 24:00 UTC the tenant is already in tomorrow
while every default says today.

## D-88 — "today" was somebody else's today

With the server at **2026-01-31T19:30Z** (01:30 on 1 February in Dhaka):

| Act with no date given | Before | The tenant's day |
|---|---|---|
| reverse an entry | dated **31 Jan** — the month already reported on | **1 Feb**, in February's open period |
| balance sheet / trial balance `as_of` | **31 Jan** | **1 Feb** |
| AR / AP aging `as_of` | **31 Jan** — nothing due yesterday is overdue | **1 Feb** |
| approval policy `on_date` | **31 Jan** — the wrong effective-dated authority | **1 Feb** |
| GR/IR accrual cut-off | **31 Jan** | **1 Feb** |

It is symmetric too: at 02:00Z on 1 February, New York is still on 31 January, and the product dated a New
York tenant's acts into a month its own calendar had not reached. **Invisible in every test that runs in one
timezone, and silent in production** — the answer looked like an answer.

## The fix

One module, `app/platform/clock.py`, answers *"what day is it for this tenant?"*:

```python
def tenant_business_date(session, tenant_id) -> date:
    """The tenant's calendar day, from its region — not the server's."""
    return now().astimezone(ZoneInfo(tenant_zone_name(session, tenant_id))).date()
```

- **Regions are a closed set.** `REGION_ZONES` maps region → IANA zone, and `provision_tenant` refuses a region
  that is not in it (`TENANT-REGION-UNKNOWN`, 422, naming the known regions). Defaulting to UTC would make the
  wrong business day *silent* — the defect this epic is about — so the product fails closed instead.
- **Defaults move, supplied dates never do:** report `as_of` (trial balance, balance sheet, both aging
  reports), reversal date, approval `on_date`, R&D project `closed_on`, GR/IR cut-off.
- **Defaults are visible:** every report returns the `as_of` it used; the GR/IR route echoes the cut-off it
  computed with.
- **Instants stay UTC** (`posted_at`, `created_at`, `checked_at`) and so does the scheduler. A day is a
  calendar fact; an instant is not.
- `TenantRead.timezone` exposes `Asia/Dhaka`, derived from the region rather than stored.

No schema change, no migration, one new error code, no new route.

## D-89 — found here, numbered here, **fixed in E21**

Proving the reversal path surfaced a second defect. The reversal *entry* would be dated in February, and
February is open — but marking the original `REVERSED` is an **UPDATE to a row inside the locked month**, and
`fin.assert_period_open` refuses every update into a locked period (ADR-0026 admitted exactly one door, and it
is the closing transfer). So **after a close, no entry in that month can be reversed at all**; a correction
must be posted as an adjusting entry.

E20 is about dates. Changing what the period lock admits is an ADR-0026-shaped decision with its own negative
controls, so D-89 is recorded, and pinned by a test that asserts today's behaviour with the reason written
beside it — the epic that fixes it will have a test to change with it. It is also exactly the kind of defect
this epic could not have found in a timezone-aware-only reading: it appeared because the date default moved
into February and the *lock* then answered.

## The proof

`backend/tests/integration/test_business_day.py` — **10 tests** against PostgreSQL 16.2, with the clock frozen
(no sleeps, no real time):

| Test | Asserts |
|---|---|
| `test_the_tenant_s_day_is_its_region_s_day_not_the_server_s` | one instant, two tenants, two days — and the mirror image west of UTC |
| `test_the_zone_the_dates_mean_is_visible_on_the_tenant` | `TenantRead.timezone` is `Asia/Dhaka` / `America/New_York` |
| `test_a_region_with_no_known_zone_cannot_become_a_tenant` | `TENANT-REGION-UNKNOWN`, 422, naming the region and the known set |
| `test_a_reversal_with_no_date_is_dated_to_the_tenant_s_day` | the reversal lands on **1 Feb**, in February; an explicit date is never reinterpreted |
| `test_a_closed_month_s_entry_cannot_be_marked_reversed` | D-89, pinned with its reason |
| `test_a_report_asked_for_today_is_about_the_tenant_s_today` | balance sheet and trial balance default to 1 Feb and **say so** |
| `test_the_same_instant_is_a_different_reporting_day_for_each_tenant` | two tenants, same instant, different reporting days |
| `test_an_approval_policy_in_force_today_is_judged_on_the_tenant_s_today` | effective dating on the tenant's day; an explicit `on_date` still wins |
| `test_the_grir_cutoff_is_the_tenant_s_day` | the accrual boundary moves with the tenant |
| `test_the_timestamps_stay_utc` | `posted_at` is an instant in UTC; the business day is derived from it |

`backend/tests/unit/test_clock.py` — **7 tests** with no database: every region maps to a zone the interpreter
can load, the day turns over at midnight in the tenant's zone (17:59Z vs 18:00Z), the mirror image west of UTC,
and London's DST change on 29 March 2026 neither skips nor repeats a day.

## Gates

| Gate | Result |
|---|---|
| `tools/run_pg_integration_checks.sh` | **PASS** — 405 integration tests on PostgreSQL 16.2 as `app_rw`, new `integration_business_day.txt` stage |
| `tools/run_platform_checks.sh` | **PASS** — accounting stage now includes `tests/unit/test_clock.py` (**333** passed, was 326) |
| `pytest` (everything) | **1015 passed** (was 998); 612 without a database |

Two existing tests were **corrected, not weakened**, and the reason is recorded in each: the trial-balance
authorisation test asserted that the *route* invented a date (it no longer does — the service does, to the
tenant's day, so an unqualified request means "today where the tenant is"), and the GR/IR route test now stubs
the cut-off resolver it genuinely calls.

## Open, unchanged

**D-83** (AR reconciliation all-time — **fixed by E22**), **D-60**, **D-61**, **D-73**, **D-89** (a closed month's entries cannot
be marked reversed), D-66's `/health/scheduler` half, email transport unproven — and **E07-8 / `ORG-01`**
(multi-company, carrying D-62), which needs an owner decision rather than more code.
