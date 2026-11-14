# Epic E04 — Accounting core: chart of accounts, one posting engine, an immutable ledger

| Field | Value |
|---|---|
| Epic | E04 — accounting core groundwork (modules `FIN-01`, `FIN-02`, `FIN-05` partially) |
| Phase | P1 — platform foundation |
| Date | 14 November 2026 |
| Status | **IMPLEMENTED — awaiting review** (not `PRODUCTION_READY`; no statutory value validated) |
| Evidence | `evidence/finance/` — `ledger_invariants.txt`, `ledger_negative_controls.txt`, `pytest_accounting.txt`, `integration_accounting_core.txt` |
| Decisions | ADR-0004 (accounting core), ADR-0005 (money and quantity), ADR-0006 (R&D dimension), ADR-0009 (numbering), ADR-0014 (schema source of truth) |
| Migrations | `0003_accounting_core` (upgrade applies `backend/sql/50_finance_core.sql`; downgrade refuses without an explicit destructive opt-in) |

---

## 1. What was completed

| Area | Artefact | What it makes true |
|---|---|---|
| Chart of accounts | `sql/50_finance_core.sql` → `fin.account` | Codes are data, not code: a tenant-shaped chart per localisation pack, five account types with a fixed normal side, parent/child hierarchy, postable flag |
| Hierarchy guards | `fin.guard_account_hierarchy` | A postable account may not gain children; a summary account with children may not become postable; no cycles; depth cap 32 |
| Posting engine | `app/finance/service.py` | The **only** door into the ledger: resolves accounts, period and dimensions, allocates an entry number, writes lines, posts, audits — one transaction |
| Immutable ledger | `fin.guard_entry_immutable`, `fin.guard_line_immutable`, grants | A posted entry and its lines cannot be updated; no `DELETE` grant exists at all; the only permitted change is `status → REVERSED` with its link set |
| Balance control | `fin.assert_entry_balanced`, `assert_entry_balanced_on_line` | Deferred constraint trigger: at commit the entry must have ≥ 2 lines and balance in every currency it contains |
| Fiscal periods | `fin.fiscal_period` + `fin.assert_period_open` | Effective-dated periods per tenant, non-overlapping (trigger + per-tenant advisory lock), and a period lock that refuses any posting into a closed period |
| R&D dimension | `fin.rd_project` + `journal_line.rd_project_id` | A governed dimension, not a free-text field: allocations to a closed project are refused, and a reversal may still carry them |
| Money | `numeric(20,4)` amounts, `numeric(20,10)` rates, `GENERATED` base amounts | Base (functional-currency) amounts are computed by the database, so application arithmetic cannot drift from the ledger |
| Numbering | `fin.entry_sequence` | Entry numbers are sequential per tenant and allocated inside the posting transaction — a rolled-back attempt leaves no gap |
| API | `app/finance/api.py` (14 routes) | Accounts, periods, R&D projects, entries (draft/post/reverse/list/read), trial balance |
| Contract | `app/finance/schemas.py`, `platform/errors.py` | Balance and one-side rules raise documented codes; 6 new `FIN-*` codes beyond the platform's 37, all mapped to 4xx problem+json |
| Authority | `permissions.py`, `40_seed_permissions.sql`, `trg_user_role_ai_authority` | 18 permissions, 11 human-only. AI actors may `finance.entry.draft` and read; **never** post, reverse, close, or manage the chart — enforced in the service, the request guard, and the database |

## 2. What is working

* `POST /finance/entries` posts a balanced entry and returns it with its lines; `post: false`
  saves a draft that does not reach the ledger (`count_posted` stays at zero).
* `POST /finance/entries/{id}/reverse?reason=…` writes a mirrored, linked entry and marks the
  original `REVERSED`; the books net to zero and the original is untouched. A reversal cannot
  itself be reversed.
* Replaying a request with the same `idempotency_key` returns the existing entry — one posting,
  not two.
* A foreign-currency entry stores the rate on the entry and the rounded base amounts on each
  line; the trial balance then balances in functional currency.
* The period lock, the account eligibility rules and the R&D dimension all refuse at the moment
  of posting, with codes an operator can act on (`FIN-PERIOD-CLOSED`,
  `FIN-ACCOUNT-NOT-POSTABLE`, `FIN-RD-PROJECT-CLOSED`).
* `GET /finance/trial-balance?as_of=` computes debits, credits and a signed balance per account
  from **posted lines only**; drafts never appear.
* An AI actor can create a draft journal and cannot post it: the HTTP layer answers
  `403 AUTH-AI-DENIED` and the database refuses to grant the permission in the first place.

## 3. Tests passed and failed

| Suite | Result |
|---|---|
| Full suite on PostgreSQL 16.2 (unit + API + integration) | **187 passed, 0 failed** |
| Unit + API without a database | **157 passed, 30 skipped** (the skips are the integration tests) |
| Accounting integration on PostgreSQL 16.2 as `app_rw` | **23 passed** — `evidence/finance/integration_accounting_core.txt` |
| Ledger invariants on a real engine (PostgreSQL 18.6, PGlite) | **44 assertions, all passed** — `ledger_invariants.txt` |
| Ledger negative controls (guard disabled, then restored) | **11 assertions, all passed** — `ledger_negative_controls.txt` |
| Accounting unit + API + schema-drift | **71 passed** — `pytest_accounting.txt` |
| `ruff check`, `ruff format --check` | clean (55 files) |
| `mypy --strict` | clean (36 source files) |

The negative controls are the part that makes the rest meaningful: with
`trg_entry_immutable` dropped, the same edit that is refused in production **succeeds**; with
the balance triggers dropped, an entry with debits 100 and credits 90 posts; with
`trg_user_role_ai_authority` dropped, an AI identity is granted `finance.entry.post`. Each is
rolled back, and each guard is shown to refuse again afterwards.

Two defects were found by these tests while building the epic, not after shipping it:

* the hierarchy guard only inspected the row being written, so a postable account could
  silently gain children (it now rejects the child and the cycle);
* `FIN-PERIOD-UNKNOWN` was raised by the database but missing from the API's error contract —
  a drift test that parses every `FIN-*` code out of the DDL caught it.

## 4. Known defects and risks

| # | Item | Severity | Position |
|---:|---|---|---|
| D-8 | **The chart of accounts is a skeleton, not an authority** | **High (statutory)** | Nothing here has been validated by a named Bangladesh accountant or firm. Account codes, VAT treatment and the fiscal calendar must be reviewed before any real data is entered (owner decision 1) |
| D-9 | No financial statements — trial balance only | High | No P&L, balance sheet, cash-flow or VAT return. They belong to E04b and depend on the validated chart |
| D-10 | No opening balances or journal import | High | A real company arrives with history. Import needs a controlled, audited staging path, not direct inserts |
| D-11 | Period close is a date lock, not a checklist | Medium | No accrual review, no FX revaluation, no closing entries, no retained-earnings roll-forward |
| D-12 | No multi-currency revaluation or rate table | Medium | Rates are supplied per entry; `FIN-RATE-MISSING` exists in the contract but nothing produces it yet |
| D-13 | Drafts cannot be edited, only created | Medium (UX) | Deliberate: there is no `DELETE` on the ledger. Editing drafts needs a versioned draft row or a `VOID` status — an owner-visible decision, not an oversight |
| D-14 | Concurrency is protected, not load-tested | Medium | Entry numbering and period overlap use row/advisory locks; the suite is sequential. No contention or throughput test has been run |
| D-15 | Overlap control is a trigger, not an exclusion constraint | Low | `btree_gist` is unavailable in the engine used for the isolation harness; the trigger plus per-tenant advisory lock gives the same guarantee on PostgreSQL itself, verified under the harness |
| D-16 | Trial balance is unpaginated and unformatted | Low | It is a query returning every account with postings; reporting layout and drill-down belong to E04b |
| R-2 | No cost centres beyond the R&D dimension | Accepted (scope) | ADR-0006 deliberately scoped one governed dimension first; further dimensions follow the same pattern |

## 5. What remains

1. **E04b — reporting and close (2–3 weeks):** P&L, balance sheet, trial-balance variants,
   period-close checklist, closing entries, opening-balance import.
2. **Localisation validation (external, blocking):** a named Bangladesh firm reviews the chart,
   VAT treatment and fiscal calendar; only then can any statutory figure be claimed.
3. **Then the first operational module:** `FIN-03` receivables / `INV-14` sales flow — the first
   place a real invoice becomes a journal through the engine that now exists.
4. **E02b** (MFA, reset, invitations) remains blocked on the email-provider decision and is
   independent of this epic.

## 6. Decisions requiring owner approval

1. **Validation partner (statutory, blocking):** name the Bangladesh accountant or firm who
   will review the chart of accounts, VAT treatment and fiscal calendar. Until then the chart
   is a technical skeleton and no statutory claim may be made.
2. **Chart shape (product):** approve that accounts are tenant data seeded from a localisation
   pack, with the five types and fixed normal sides — i.e. a tenant may add accounts but not
   invent account types.
3. **Fiscal calendar (statutory):** confirm the fiscal year and period structure to be
   validated. The code accepts any dates and **assumes nothing**; the July–June year commonly
   used in Bangladesh has *not* been hard-coded.
4. **Draft lifecycle (product):** choose between "drafts are immutable too, create a new one"
   (current behaviour) and "drafts are editable with a version history". Current behaviour is
   the safer default but costs users keystrokes.
5. **AI rule confirmation:** the AI may draft journals and read the books; it may not post,
   reverse, close a period or touch the chart. This is now enforced in three places — confirm
   the rule stands as the product's stated position.

## 7. Estimated remaining cost and effort

| Item | Effort | Cost at plan rate |
|---|---|---|
| E04b — statements, close checklist, opening balances, FX revaluation | 2–3 weeks | ≈ $15k |
| Localisation validation with a Bangladesh firm (external) | 1 week of their time + 3 days of ours | ≈ $5k (to be quoted) |
| E02b — MFA, verification, reset, invitations | 1.5–2 weeks | ≈ $11k |
| Frontend shell (login, users, audit viewer, journal entry) | 2 weeks | ≈ $11k |

E04 consumed roughly **1.5 person-weeks** of the 3–4 week envelope (≈ $11k of the ≈ $22k
budgeted); the remainder is E04b in the table above. The v1.0 plan (≈ $580k / 14 months) is
unchanged, and **0 of 187 modules are `PRODUCTION_READY`**.
