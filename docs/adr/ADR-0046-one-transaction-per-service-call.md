# ADR-0046 — One transaction per service call, not one per request

**Status:** accepted (epic E37). **Closes D-119** (decided, not deferred) and **D-120** (the budget is a test now).
**Builds on:** E03/ADR-0003 (RLS-first tenancy), E07 (the acting user in transaction scope), E36/ADR-0045 (one statement
for who you are), E35/ADR-0044 (what a process can afford).

## Context

An authenticated read in this product opens **two sessions**: one resolves the token's subject, one belongs to the route's
service. Each sets the tenant context with its own `SELECT set_config`, so a four-statement request carries two statements
that say the same thing, and two commits for a request that wrote nothing. E36 removed three of the four reads that used
to sit inside the first of those sessions; what it could not remove, by design, is the second session.

ADR-0045 refused to merge them on principle: services open their own commit boundary, and the approval kernel and the
ledger depend on where a transaction ends. It also said the refusal was a decision waiting for evidence, and filed D-119.
This epic is that evidence.

## The measurement

`backend/tools/request_session_probe.py`, wrapped by `tools/run_session_probe.sh` →
`evidence/platform/request_sessions.txt`. It drives **the real application** in-process over the real book (300,000
entries) in two configurations: `per-service` (what ships) and `shared` (one session per request, opened by middleware,
joined by every `tenant_session` — authentication included — committed when the response is ready).

Two runs, p50 of twelve calls per route:

| route | per-service: statements / set_config / commits / ms | shared: statements / set_config / commits / ms |
|---|---|---|
| `GET /tenancy/settings` | 4 / 2 / 2 / 5.46 – 5.79 | 3 / 1 / 1 / 5.21 – 5.36 |
| a route calling two services | 6 / 3 / 3 / 6.20 – 6.68 | 4 / 1 / 1 / 5.16 – 5.70 |
| `GET /finance/trial-balance` | 4 / 2 / 2 / 7.25 – 7.70 | 3 / 1 / 1 / 6.87 – 7.64 |
| `GET /finance/accounts/1001/ledger` | 6 / 2 / 2 / 48.1 – 52.9 | 5 / 1 / 1 / 45.8 – 49.5 |

The counting is exact and repeatable: **one statement, one `set_config` and one commit per service call removed** —
`set_config` appears exactly once per transaction, so a request's statements are `2 × its transactions`. The time is
smaller than the counting suggests: **0.25–0.43 ms on a single-service request**, about **1 ms** when a route calls two
services, and nothing measurable on the drill-down. The transaction is not what a request costs; the database work is.

## The decision

**Keep one transaction per service call.** The saving is 5 % of a short read and inside the noise of the longer ones,
and the price is a change of meaning, which the same harness demonstrates with three probes:

| probe | per-service (today) | shared |
|---|---|---|
| two writes in one request | 200, both present | 200, both present, **one** commit instead of two |
| a write, then the request fails (4xx) | 422, the write survives | 422, the write survives |
| a write, then a failure the route catches, 200 | 200, the write survives | **200, the write is gone** |

The third row is why this is not a performance tweak. Under a shared session, a service that fails and rolls back — every
service does, when the database refuses a write — rolls back **everything the request has done so far**, including work
that already succeeded and that the route then reports as fine. The route's response says 200; the database says nothing
happened to the earlier write. That is silent data loss, introduced to save a third of a millisecond.

The second row is the mirror image and kills the main argument *for* sharing: "requests become atomic" is not true
without a second decision (what a 4xx means for a write that preceded it), and today's behaviour — a write survives a
later failure in the same request — is the behaviour every route in this product is written against.

## Consequences

- **A request's cost is its service calls, not its transactions.** The rule that follows is a design rule, not a runtime
  one: a route that needs three reads pays three transactions, and the cheapest fix is to ask once. `test_request_budget.py`
  (below) is where a route that quietly grows a fourth session is noticed.
- **D-120 is closed by making the budget executable**: `tests/integration/test_request_budget.py` drives the real app
  over a real database and asserts, per request, `statements == 2 × commits` and `set_config == commits` — four
  statements and two transactions for an authenticated read. Adding a session to a hot route now fails a test rather
  than waiting for the next epic's stopwatch. The instrument stays for the questions a test cannot answer (a plan, a
  distribution, a budget at load).
- **The experiment is kept, not deleted.** `tools/request_session_probe.py` is documented as an experiment and is the
  thing to run if the premise changes; a decision that cannot be re-measured is a decision that gets re-litigated.
- **This does not close the general question** of whether the product wants request-level atomicity. If it does — a
  saga, a unit of work, an explicit `POST` that must be all-or-nothing — that is a *product* decision with an error
  contract, not a session-sharing optimisation, and it should be designed as one.
- Nothing in production code changed for this epic: no route, service, setting or schema. What changed is the record,
  and one test that makes the platform budget a property instead of a memory.

## Alternatives rejected

- **Sharing the session but committing per service call** — i.e. keeping the meaning and taking the saving. Rejected
  because a session cannot commit and stay open for the next service under the same tenant context without re-setting
  it: `set_config(..., is_local => true)` dies at commit, which is exactly the statement we were trying to avoid. What
  survives is a session bound to no transaction, which is today's arrangement with more moving parts.
- **Sharing the session for reads only** (GET routes) — the semantics look safer because "a GET does not write", but
  nothing enforces that: several GET routes in this product record an audit row or advance a job, and a rule that holds
  only because nobody has broken it yet is worse than a cost that is understood.
- **Caching the principal per request in middleware and skipping the second `set_config`** — that is the shared session
  again, minus the part that made it work.
- **Making the second session cheaper rather than removing it** (a connection-level GUC set at checkout) — a pooled
  connection outlives the request that used it, so a tenant setting that survives a commit is a cross-tenant leak
  waiting for a bug. ADR-0003 puts the setting in transaction scope precisely so it cannot survive.
