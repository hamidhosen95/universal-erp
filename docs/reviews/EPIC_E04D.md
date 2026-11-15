# Epic E04d — Notes, schedules and the statement package

| Field | Value |
|---|---|
| Epic | E04d — the notes layer that makes the statements explainable (`FIN-01`/`FIN-02` reporting side) |
| Phase | P1 — platform foundation |
| Date | 14 November 2026 |
| Status | **IMPLEMENTED — awaiting review** (not `PRODUCTION_READY`; the product ships **no** disclosure text, so a set of statements is only as complete as the tenant's own notes) |
| Evidence | `evidence/finance/` — `notes_invariants.txt`, `notes_negative_controls.txt`, `integration_notes_and_package.txt`, `migration_0006.txt`, `pytest_accounting.txt` |
| Decisions | ADR-0004 (accounting core), ADR-0013 (localisation packs), ADR-0008 (AI drafts only) |
| Migrations | `0006_notes` (applies `backend/sql/80_finance_notes.sql`) |

---

## 1. What was completed

| Area | Artefact | What it makes true |
|---|---|---|
| Note | `fin.note` + `note_code_chk`, `note_kind_chk`, `note_applies_chk`, `note_body_chk`, `note_order_chk` | A note is tenant data: code, title, kind (`POLICY` or `SCHEDULE`), body, which statement it belongs to, order. **No note text is shipped** — not a caption, not a placeholder, not a statutory sentence |
| Cross-reference | `fin.note_section` + `fin.assert_note_section_valid()` | A statement caption points at the note that explains it; the database refuses a link that crosses tenants, crosses statements, targets the computed result line, duplicates a schedule, or attaches to a retired note |
| Schedule | `reporting`-independent aggregation in `notes._LEDGER_SQL` → `build_notes` | A schedule is the mapped accounts of a caption, summed straight from the posted lines, and **compared** with the amount the statement prints. Disagreement refuses (`FIN-NOTE-SCHEDULE-MISMATCH`) |
| Coverage | `NotesCoverageOut` | Which captions carry a balance and still have no note is part of the answer, and `complete` states whether the set is whole. A computed line (the period result) needs no note: the profit-and-loss statement *is* its explanation |
| Retirement | `PUT /finance/notes/{code}` with `is_active: false`, no `DELETE` grant | A note that has been printed is history; it is withdrawn, not erased, and its audit record survives |
| Package | `GET /finance/statements/package` | Profit and loss, balance sheet, changes in equity, cash flow and notes in one document, each statement line carrying its `note_code`, or the refusal of the component that cannot be trusted |
| Notes report | `GET /finance/statements/notes` | The notes for a period with every schedule, its tie-out result and the coverage answer |
| API | 5 new routes (37 finance routes) | list/create/update a note, the notes report, the package |
| Guard rails | 6 new `FIN-*` codes | `FIN-NOTE-UNKNOWN`, `-CODE-TAKEN`, `-INVALID`, `-NO-SECTIONS`, `-SECTION-MISMATCH`, `-SCHEDULE-MISMATCH` |

## 2. What is working

* `POST /finance/notes` creates a policy note from the tenant's own text, or a schedule note from
  one or more statement sections. A policy note without text is refused
  (`422 FIN-NOTE-INVALID`) — an empty disclosure is worse than none, because it looks like one.
* A schedule shows each account, its amount as that statement presents it (assets and expenses
  debit-positive, income and liabilities credit-positive), the statement's own figure for the
  same account, and whether the two agree.
* Coverage is answered per period: `sections_with_balance`, `sections_with_notes`, `uncovered`,
  `complete`. A tenant that has written no notes gets `complete: false` and a precise list — not
  a package that looks finished.
* `GET /finance/statements/package?start&end` returns all five parts. Every caption in the
  balance sheet, the profit and loss and the cash-flow statement carries `note_code`; a caption
  with only a policy note points at that, a caption with a schedule points at the schedule,
  because the more specific reference is the useful one.
* A note can be retired (`PUT … {"is_active": false}`) and disappears from the set while remaining
  in `GET /finance/notes?include_retired=true` and in the audit trail. A retired note cannot take
  new captions.
* A profit-and-loss note stops where the statement stops: `as_of` may be later than `end`, and the
  schedule's range is closed at both ends (a regression caught by a test during the epic).
* An AI actor cannot create or change a note (`403 AUTH-AI-DENIED`): disclosure is a human
  statement about the business.

## 3. Tests passed and failed

| Suite | Result |
|---|---|
| Full suite on PostgreSQL 16.2 | **313 passed, 0 failed** |
| Unit + API without a database | **238 passed, 75 skipped** |
| Notes integration on PostgreSQL 16.2 as `app_rw` | **17 passed** |
| All integration suites | **77 passed** (23 core + 19 statements + 11 analytics + 17 notes + 7 platform) |
| Note arithmetic, database-free (`tests/unit/test_notes_maths.py`) | **10 passed** |
| Notes invariants on a real engine (PostgreSQL 18.6, PGlite) | **23 assertions, all passed** |
| Notes negative controls | **16 assertions, all passed** |
| Migration chain on an empty database (`alembic upgrade head`) | **0001 → 0006**, RLS forced, grants correct |
| `ruff check`, `ruff format --check` | clean (67 files) |
| `mypy --strict` | clean (38 source files) |

Four negative controls prove the new guards are load-bearing
(`evidence/finance/notes_negative_controls.txt`):

| Control | Guard removed | What becomes possible |
|---|---|---|
| A | `trg_note_section_valid` | A balance-sheet note explains a profit-and-loss caption, and two schedules fight over one caption |
| B | `trg_note_sections_guard` | A schedule note is emptied and explains nothing |
| C | `note_body_chk` | A policy note carries no text — an empty disclosure |
| D | `note_code_uniq` | Two notes share a code, so a cross-reference cannot say which it means |

Two things were found by these tests during the epic:

* the schedule's date range was open at the top, so a profit-and-loss note drawn with a later
  `as_of` picked up the following period's trading; the range is now closed at both ends and a
  December regression test asserts it;
* coverage initially demanded a note for the computed result line, which can never have one —
  the result line is now excluded, because the profit-and-loss statement is its explanation.

## 4. Known defects and risks

| # | Item | Severity | Position |
|---:|---|---|---|
| D-17 | The statement skeleton, mappings and cash-flow categories remain unverified | **High (statutory)** | Unchanged. E04d adds a fourth artefact to that review: the **list of notes** itself |
| D-30 | ~~Notes and schedules absent~~ | **Partly closed** | The mechanism exists. What is still missing is the *content* and the statutory **note list**: the product deliberately ships none |
| D-31 | Deactivating an account with history removes it from the statements | **High** | `is_active`/`is_postable` filter the statement engine. In a balanced set this unbalances the balance sheet (`FIN-STATEMENT-UNBALANCED`), and a schedule catches the rest — but a *standalone statement* reader can see history vanish if the account nets to zero. The fix is a statement-level refusal, and it changes E04b behaviour, so it is a contract decision |
| D-32 | A note is plain text, not a structured disclosure | Medium | No tables, no cross-period note history, no note versioning beyond `version` and the audit trail. Narrative notes are prose; a statutory note that must be a table has to be a SCHEDULE over sections, which constrains its shape |
| D-33 | Coverage is advisory: the package reports `complete: false` and renders anyway | Medium | Deliberate: forcing disclosure before a month-end close would block the close. Whether a *final* set must refuse is a policy decision (owner decision 2) |
| D-34 | The schedule tie-out is defence in depth, not the first line | Low (clarity) | In a healthy ledger the statement and the schedule agree by construction, because both read the same posted lines through different queries. Its value is regression: it fires if a future change makes the statement engine skip an account. Proven at unit level; the integration case is refused earlier by `FIN-STATEMENT-UNBALANCED`, and both behaviours are asserted |
| D-35 | Notes annotate sections and cash-flow lines, not equity rows | Low | The equity statement presents accounts, not sections; a note on a reserve component needs the component model of D-27 |
| D-36 | Note numbering is the tenant's | Low | Codes are unique per tenant but not sequential per statement; automatic numbering belongs with the statement designer (E04c, R-3) |
| D-22 | Statements remain single-currency (functional BDT) | Medium | Unchanged |

## 5. What remains

1. **The statutory note list and its wording (external, blocking).** No note text ships. A named
   Bangladesh firm has to supply the list of notes a set of statements must carry — accounting
   policies, break-ups, related-party, contingencies, subsequent events — and the wording.
2. **Statement-level refusal for retired accounts (D-31)** — a small change with a real contract
   consequence; needs a decision, not a sprint.
3. **Equity component model (D-27)** — still the gap behind an equity note that distinguishes
   capital, reserves, dividends and prior-period adjustments.
4. **Frontend** — the package is a JSON document; no screen renders it, no PDF is produced.
5. **E02b** (MFA, reset, invitations) remains blocked on the email-provider decision.

## 6. Decisions requiring owner approval

1. **The required note list (blocking for real output).** Which notes must a set of statements
   carry under Bangladesh practice, and in which order? The product ships the mechanism and no
   content; this list is the localisation pack's job (ADR-0013).
2. **Should an incomplete set refuse?** Today `complete: false` is reported and the package still
   renders. Alternatives: refuse at period close, refuse only for a "final" set, or keep it
   advisory. A control decision, not a technical one.
3. **Retired notes in prior periods.** A withdrawn note disappears from every period's package.
   Should the package be able to reproduce the set *as issued* (which needs note snapshots)?
4. **Language of disclosure.** Notes are free text; the field system has no language tag. English
   only, Bangla only, or both as separate notes?

## 7. Estimated remaining cost and effort

| Item | Effort | Cost at plan rate |
|---|---|---|
| E04d — notes, schedules, package **as built** | 1.25 person-weeks | ≈ $9k against the ≈ $6k estimated (coverage, tie-out and the tenancy work were not in that estimate) |
| Note content and the statutory note list (external) | 1 week of their time + 3 days of ours | ≈ $5k (to be quoted) |
| Statement-level refusal for retired accounts (D-31) | 2 days | ≈ $1.5k |
| Equity component model (D-27) | 1 week | ≈ $6k |
| Frontend shell (login, users, journal entry, statements, package) | 2–3 weeks | ≈ $14k |

The v1.0 plan (≈ $580k / 14 months) is unchanged, and **0 of 187 modules are
`PRODUCTION_READY`**.
