# PROJECT MEMORY — UNIVERSAL ERP

> **This is the first file any human or AI agent reads, and the last file updated before a session ends.**
> If this file and a conversation disagree, this file wins. If this file and the code disagree, investigate before trusting either.

| Field | Value |
|---|---|
| Last updated | **16 November 2026** |
| Current phase | **P1 Platform foundation + accounting core + approval kernel + procurement slice 1 — E01, E02, E04 (ledger), E04b (statements, close, opening balances), E04c (equity, cash flow, comparatives, drill-down), E04d (notes, schedules, statement package), E05 (parties, invoices, receipts, aging, reconciliation), E06 (payables: supplier bills, payments, withholding, duplicate detection, aging, reconciliation — one trigger implementation shared by both sides), E07 (the approval kernel: maker-checker enforced in the database on four consequential actions) E08 (procurement slice 1: purchase order → goods receipt → exact three-way match) and E09 (the perpetual GR/IR accrual, with the leg proven from the documents) and E10 (the procure-to-pay month proved end to end against figures computed by hand) implemented** |
| Next phase | **E10 is delivered and awaiting your review** (`docs/reviews/EPIC_E10.md`). Procure-to-pay is now proved **composed**, not only piece by piece: one November runs from a purchase order refused until a second human releases it, through two deliveries, a return, two matched bills and two payments with tax withheld, to a closed period that reconciles the GR/IR accrual at 1,200 *and passes*, and a December that bills the last ten units and closes at zero. The figures — expense 9,600, bank 91,768, tax withheld 168, subledger zero, cash flow −8,232, balance sheet 91,768 = 1,368 + 90,400 — were computed **by hand from the documents** and written into the test as literals, because an oracle read back from the code under test proves only that one implementation agrees with itself. Eleven refusals are attempted inside the month and none of them writes a journal. It found one defect and fixed it: a receipt dated in a closed period answered `FIN-PERIOD-CLOSED` (E09's accrual check runs first) while an undeclared tenant got `PROC-PERIOD-CLOSED` — one condition, two codes, decided by an unrelated setting. Nothing else changed: no schema, no route, no permission, no error code. Still open: **D-60** (an accrual that will never reverse is reported, never written off), **D-61**, **D-62**, and — needing your decision, not more code — **E07-8** (multi-company, which `ORG-01` carries and which D-62 is the same gap for) |
| Branch | `arena/410841b2-universal-erp` (from `main` @ `227a5d6`) |
| Product version delivered | **no ERP business function yet** — the platform is real, the product is not |
| Modules `PRODUCTION_READY` | **0 of 187** |
| Master specification | v1.1, 14 Nov 2026 — **unmodified** |

---

## 1. Where the project actually is

Phase 0 (design, ADRs, catalogue validation) is merged to `main`. Phase 1 now has **working
platform software**:

* **E01 — tenancy:** tenant registry and settings, two database roles (`app_rw` NOBYPASSRLS,
  `app_ddl` BYPASSRLS), fail-closed Row Level Security on every tenant table, provisioning
  and lifecycle endpoints.
* **E02 — identity and authority:** scrypt passwords, short-lived signed tokens with rotating
  refresh tokens, nine permissions of which five are human-only, four system roles per tenant,
  one authorisation guard, and an append-only audit trail.
* **E04 — accounting core:** the `fin` schema (twelve tables), one posting engine that is the
  only door into the ledger, posted entries that cannot be edited or deleted, fiscal periods with
  a period lock, R&D Project as a governed dimension, and entry numbering that gaps only on
  rollback. Corrections are reversals, never edits.
* **E04b — statements and close:** accounts reach a statement only through a tenant-owned
  section map; a statement **refuses to render** while any balance is unmapped; the balance
  sheet is checked against the accounting equation; a period closes through a recorded
  four-step checklist; opening balances arrive as a staged, validated batch that posts through
  the same engine.
* **E04c — equity, cash flow, comparatives, drill-down:** cash is a declared flag on an asset
  account, never a guess from a name; the cash-flow statement is indirect and reconciles to the
  movement on those accounts or refuses (`FIN-CASHFLOW-UNRECONCILED`); the statement of changes
  in equity rolls each equity account forward and ties it to the result; comparatives are the
  same engine over a second range; every amount drills down to its posted lines. Closing is now
  **period-scoped** — the entry names its period, a period closes once (defect D-19 fixed).
* **E04d — notes, schedules and the package:** a note is tenant data (the product ships no
  disclosure text at all); a schedule is computed from the mapped accounts by an aggregation
  independent of the statement engine and checked against the statement it explains; coverage
  names every caption with a balance and no note; a printed note is retired, never deleted; and
  `GET /finance/statements/package` returns the five parts with a note reference on every caption.
* **E05 — parties and receivables:** the first thing in the product that *creates* a journal. A
  customer master (bounded `PA-10` slice), an invoice/credit-note/debit-note that posts **one
  ordinary journal through the existing engine**, receipts and write-offs that settle it by
  allocation, open amounts **derived** from those allocations by a trigger rather than typed, an
  aging report whose bucket edges are tenant data, and a control account that is **declared by a
  human** (`fin.ar_control`) — never inferred from a code prefix. The reconciliation compares the
  subledger with the ledger two ways and **refuses** the aging report on any difference
  (`FIN-AR-UNRECONCILED`). A posted invoice is history: corrections are credit notes.
* **E06 — payables:** the same mechanism on the other side, built so that there is **one
  implementation per invariant rather than two copies**. Six `fin.*_subledger_*` trigger functions
  take the side as `TG_ARGV[0]` and are attached to both sets of tables; the six E05 per-side
  bodies are dropped in the same migration, and a parity harness proves both sides resolve to the
  same `pg_proc` oid. Supplier bills post one ordinary journal, payments settle them by allocation
  (optionally withholding tax), supplier credits set off without posting at all, duplicate supplier
  references are refused on posted bills, and open amounts stay derived. **No table was renamed**:
  payables reuse the `SUPPLIER` row of `fin.ar_control` and the tenant's one set of aging edges.
  What it does **not** do is control disbursement — no three-way matching (D-44), no payment
  approval (D-49), no statutory withholding rate (D-48).
* **E07 — approval kernel (`PLT-16` slice 1):** two tables (`platform.approval_policy`,
  `platform.approval_request`), four trigger functions and the acting user in the transaction
  scope (`app.actor_id`, the only change to ADR-0003's contract). A tenant declares "above this
  amount, in this currency, this action needs a second human"; the gate then refuses the payment,
  the bill post, the journal post or the period close until a **different human** holding the
  policy's permission has said yes. **A maker is never the checker, refused by the database with
  the service bypassed**; an AI identity cannot decide; a decision is final; the amount and subject
  are frozen at ask time and a bill that grows needs a new approval; and a rejection has to say
  why. The product ships **zero policies** — a control limit is the tenant's decision, not ours
  (ADR-0013) — so with no policy row every action behaves exactly as it did before this epic
  (ADR-0017). It is **not** the workflow engine: no org routing (D-51), no delegation, no
  escalation, no multi-step chain.
* **E08 — procurement slice 1:** a new `prc` schema (`backend/sql/96_procurement.sql`, migration
  `0010`), five tables and **no column added to any existing table** — the only statements outside
  `prc` widen the approval kernel's two closed vocabularies. A **purchase order** is a commitment:
  drafted by anyone with `procurement.order.draft`, released by a human with `.approve` (the fifth
  `action_kind`, gated by E07 exactly like the other four and off by default), then frozen — the
  trigger refuses the edit, the new line, the return to draft and the re-signing. `amount` is
  generated by the database and **both derived quantities are never typed**: `app_rw` holds no
  `UPDATE` on the line table, so `received_quantity`/`billed_quantity` are written by
  `prc.recount_order_line()` only. A **goods receipt** is a fact in the receiver's own name, append-
  only, corrected by an opposite receipt with negative quantities that must name what it corrects.
  A **match** claims received-and-not-billed quantity on a draft bill line and settles when the bill
  posts; `prc.assert_bill_matched()` refuses at posting across *all* posted bills, which is what
  closes **D-44**. Exact price, no tolerance (E08-6); no GL impact on receipt (**D-55**, E08-8); an
  order closes only by a human with a written reason while quantity is outstanding (E08-9).
  What it is **not**: no item master, no unit of measure, no stock ledger, no valuation, no
  inspection, no 2/3/4-way tolerance, no auto-close.
* **E09 — the GR/IR accrual:** one table (`prc.control_account`, migration `0011`) and one column
  (`prc.goods_receipt.entry_id`), plus **four guards** in `backend/sql/97_gr_ir.sql`. A receipt posts
  `DR <order line account> / CR GR/IR` at the order price; the bill posts the mirror for the quantity
  it bills and credits the supplier control for the whole amount. The **account is declared, never
  assumed** (`kind = 'GR_IR'`, guarded like `fin.ar_control`), and the declaration is guarded too: a
  non-liability, the supplier control account, a re-point while the old account holds value, a
  withdrawal while it holds value, and a declaration made *after* deliveries that were never accrued
  are each refused with a sentence. **Accrual is off by default** (E09-4). What turns the accrual from
  a hope into a control is `prc.assert_grir_leg()`: when an entry is posted it recomputes the expected
  movement from the receipt lines or the match rows — in the document's own direction, credit for a
  receipt and debit for a bill — and refuses any difference above 0.00005, so the service's arithmetic
  is *proven* by the database rather than trusted. `prc.assert_receipt_accrued()` holds the pairing
  invariant in both directions. The close gained `GRIR_RECONCILED`, its fifth step, which
  **reconciles**: an open balance is correct, so the step compares the ledger with the valued open
  schedule (`Σ (received − billed) × order price`, checked in the test against a raw SQL sum) and only
  a difference fails it; steps now carry `PASSED`/`FAILED`/`SKIPPED`, because "not checked" and
  "checked, fine" are different facts. Corrections accrue negatively in their own period (E09-6);
  nothing is written off (**D-60**); receipts taken before a declaration stay un-accrued by design
  (**D-61**). Found and fixed on the way: **a credit note could be matched** (E08's hole), which moved
  `billed_quantity` the wrong way.
* **E10 — the procure-to-pay month, proved whole:** no new schema, no new route — a proof. One
  November (`backend/tests/integration/test_p2p_flow.py`, 11 tests, 99 assertions) walks order →
  release → two deliveries → a return → two bills → two payments with 2% withheld → the close → and a
  December that clears the account. Every figure is a **literal computed by hand from the documents**
  (expense 9,600; bank 91,768; GR/IR 1,200; tax withheld 168; trial balance turning over 128,800 on
  each side; cash flow −8,232 reconciled; balance sheet 91,768 = 1,368 + 90,400), and the reads that
  fetch actuals are raw SQL or the service under test — never the one that produced the number. The
  close passes **with the accrual open** (E09-5, now checked against statements that also balance), the
  period then refuses a late bill and a late delivery, nine document and approval short cuts are
  attempted and refused without writing a journal, and the audit log read in order is the month's
  story. It found one defect, fixed: a receipt into a closed period answered `FIN-PERIOD-CLOSED`
  because E09's accrual is built first, where an undeclared tenant gets `PROC-PERIOD-CLOSED` — same
  condition, two codes, decided by an unrelated setting.
* **The AI boundary is enforced in the database**, not just in code: a trigger refuses to grant
  a human-only permission to an AI identity (finance included — an AI may draft a journal,
  never post it), and audit rows cannot be altered or deleted.

**Evidence:** **479 tests passing without a database** (264 skipped), **743 tests passing on real
PostgreSQL 16.2** with the runtime role (so RLS applies), and **304 invariant assertions** executed
against PostgreSQL 16.2 and 18.6 (PGlite runs the same DDL): **43 ledger**, **38 reporting**, **18
analytics**, **23 notes**, **41 receivables**, **35 payables**, **33 approval-kernel**, **54
procurement**, **19 GR/IR**, alongside **45 tenant-isolation**, **4 audit-tamper** and **21
subledger-parity** assertions. **151 negative-control assertions** across the nine guard-control
harnesses prove each guard is load-bearing (`ledger` 10, `reporting` 11, `analytics` 19, `notes` 16,
`receivables` 22, `payables` 16, `approval` 20, `procurement` 24, `GR/IR` 13). Eleven more walk the procure-to-pay month from the purchase order to a closed period and a
cleared accrual (`evidence/procurement/integration_p2p_flow.txt`). Raw output in
`evidence/platform/`, `evidence/finance/` and `evidence/procurement/`.

**What that means commercially:** there is now a double-entry engine that produces a profit and
loss, a balance sheet, a statement of changes in equity, a reconciled cash-flow statement and a
notes layer that proves each schedule against its statement, from tenant-defined mappings and
classifications, closes one period at a time through a recorded checklist, and takes opening
balances through a validated import — behind an authorisation
boundary that refuses machine authority over money. It still cannot be sold as an ERP: **0 of
187 modules are `PRODUCTION_READY`**, no operational module (sales orders, purchase, inventory)
exists — receivables and payables are finance subledgers, not sales or purchase modules —
there is **no note *content*** (the mechanism exists; the statutory note list and its wording
must come from an accountant), **no VAT return and no history import**, and **no chart of
accounts, statement mapping, cash-flow classification, note list, VAT treatment or fiscal
calendar has been validated by a named Bangladesh accountant** — that review blocks real data.

## 2. How to resume (read this first, in this order)

1. This file, in full.
2. `docs/reviews/PHASE0_GATE.md` — what was delivered and what the owner must decide.
3. `docs/adr/README.md` and then each ADR — binding decisions. Do not violate one; supersede it instead.
4. `docs/architecture/ARCHITECTURE.md` → `DATABASE_DESIGN.md` → `../finance/ACCOUNTING_ENGINE.md` — the design spine, in dependency order.
5. `catalogue/modules.json` + `docs/generated/MODULE_DEPENDENCY_MATRIX.md` — what exists, what depends on what.
6. `docs/plan/BACKLOG.md` — what to build next, in what order, with what evidence.
7. `docs/qa/TEST_STRATEGY.md` — how "done" is defined.

Then state: current phase · module · dependency check · what you will do · how it will be proven · what is out of scope.

## 3. Decisions in force

| ADR | Decision | Status | Blocks |
|---|---|---|---|
| 0001 | Specified stack (Next.js/React/TS + FastAPI + PostgreSQL) + metadata document layer; **Frappe not adopted**; ERPNext excluded entirely | **PROPOSED** | all implementation |
| 0002 | Modular monolith, enforced bounded contexts, outbox eventing | PROPOSED | module structure |
| 0003 | RLS-first tenancy with schema/DB isolation tiers; fail-closed context | PROPOSED | all data access |
| 0004 | Single posting API, deferred balance trigger, immutable ledger, rules-as-data | **PROPOSED** | finance core |
| 0005 | NUMERIC money, string-on-wire, currency scale as data | PROPOSED | schema |
| 0006 | R&D Project ID as a governed dimension from P2 | **PROPOSED** | finance + R&D |
| 0007 | Permissive-licence policy; Valkey/SeaweedFS/OpenBao/OpenTofu substitutions | **PROPOSED** | anything shipped on-premise |
| 0008 | AI cannot post/reverse/close/file; tool permissions enumerated | **PROPOSED** | AI layer & authz |
| 0009 | UUIDv7 identity, legal numbering, gap policies | PROPOSED | all documents |
| 0010 | 20 invariants on every commit; evidence-based gates | PROPOSED | release process |
| 0011 | Contract-first API; breaking-change gate | PROPOSED | all clients |
| 0012 | Metadata-driven document layer (bounded: no ledger logic) | PROPOSED | long-tail modules |
| 0013 | Country packs effective-dated, source-cited, review-gated, output-blocking | PROPOSED | statutory features |

"PROPOSED" everywhere is deliberate: nothing has been approved by the owner yet.

## 4. Findings that changed the plan (carry these forward)

| # | Finding | Consequence |
|---|---|---|
| F-01 | The 187 catalogue has **no product, party, currency, UoM, dimension, calendar, DOA, output-engine, allocation, validation, billing, tenant-ops, pack-framework or filing-gateway module** — 68 dependency edges point at 14 missing prerequisites | `PA-01…PA-14` proposed; **owner decision 2** |
| F-02 | Four spec-named components are not permissively licensed (Redis → RSALv2/SSPL; MinIO → AGPL-3.0; Vault, Terraform → BUSL-1.1), verified 14 Nov 2026 | ADR-0007 substitutions, applied before any code exists |
| F-03 | The dependency graph is **14 modules deep** and the critical path runs through the accounting core | v1.0 is 14 months; staffing cannot shorten it much |
| F-04 | "187 modules" = 186 numbered + #187 R&D **+ 20 industry packs** (not counted) | Never equate 187 with "everything" |
| F-05 | #82 and #154 are the same module ("Marketing Automation") | `DGT-07` becomes a deprecated alias of `CRM-17` |
| F-06 | The master specification never mentions Frappe; the evaluation mandate lives only in `08_...RECOMMENDATION` and the owner's instruction | ADR-0001 is the only home for the decision |
| F-07 | `.md` and `.docx` specifications are content-equivalent (240/240 headings) | The Word file can be the editable copy of record |
| F-08 | Bangladesh statutory work is **7 independently reviewed gates**, not one pack | Budget $25k review for v1.0; blocking behaviour in the product |
| F-09 | The validator found a real cycle (marketing automation ↔ email marketing) and 4 scheduling contradictions in the specification's implied order | Fixed and re-validated; the tool stays in CI |

## 5. Owner decisions outstanding (nothing proceeds past this list)

| # | Decision | Recommendation | Consequence of no decision |
|---|---|---|---|
| D-1 | Approve ADR-0001 | Approve | No code can be written |
| D-2 | Approve `PA-01…PA-14` prerequisites | Approve all | P1/P2 unbuildable as specified |
| D-3 | Approve ADR-0004 and ADR-0006 (accounting core, R&D dimension) | Approve + accountant review | Finance core blocked |
| D-4 | Approve ADR-0007 (licences/substitutions) | Approve + legal review | IP risk carried into distribution |
| D-5 | Approve ADR-0008 (AI authority) | Approve | AI scope undefined |
| D-6 | Approve v1.0 scope (70 modules / 14 months) and budget Scenario B (~$580k) | Approve | Schedule and staffing uncommitted |
| D-7 | Authorise paid statutory review (~$25k) | Authorise before P2 ends | Statutory output stays blocked |
| D-8 | Confirm pilot customer profile (trading/distribution + services, 20–200 staff, VAT-registered) | Confirm | Slice may target the wrong reality |
| D-9 | Choose v1.0 deployment priority (cloud + single-node on-prem) | Both | Deployment scope ambiguity at P4 |

Full text: `docs/reviews/PHASE0_GATE.md` §4, `docs/plan/RISKS.md` §4.

## 6. Next safe task

**E10 is delivered and awaiting your review** (`docs/reviews/EPIC_E10.md`). The gap it closed was not a
defect but a hole in the proof: every piece of procure-to-pay was tested against *its own* epic's idea
of the numbers, so two layers could disagree while every file stayed green. One November now walks the
whole chain against **arithmetic done by hand from the documents**, and it found the kind of thing that
only a crossing test finds. Four things follow:

1. **The composition is proved, and it is cheap to keep proved.** Eleven tests, three seconds of
   database time, and the figures are literals — so a change to rounding, to a posting rule or to the
   close can no longer pass by agreeing with itself.
2. **The next phase should be chosen for what a pilot notices next, and there are two candidates.**
   **Stock and valuation** is the honest next accounting layer, but it needs an item master first
   (`PA-04`/`PA-03`, ~9 pw) and it will rewrite what a purchase order line means; **`PLT-13`
   scheduling** is smaller and makes the aging, the accrual report and the close run on a timetable
   instead of on request. A third option, **the same flow test for order-to-cash**, is cheap (a few
   days) and would prove receivables the way this proves payables.
3. **E07-8 still has no answer, and it is still yours.** Both approval policies, the
   `procurement.matching_required` declaration **and the GR/IR account** (D-62) are tenant-wide
   because there is no organisation model: no company, branch, department or cost centre anywhere in
   the ledger. If a group needs "Dhaka approves Chittagong's payments" or one accrual account per
   company, that is `ORG-01` (5–8 pw) — and the cheapest moment to add a company dimension is before
   more documents accumulate.
4. **D-60 is now the most visible open defect in this area.** The month ends with an accrual that
   *does* reverse; an accrual that never would is still only reported, never written off. That needs a
   decision (who may write off, to which account), not code.

**What E09 and E10 deliberately did not build**: stock, valuation, landed cost, an item master, an FX
revaluation of an accrual, any tolerance or price variance (there is none to have — matching is
exact), an amendment path, a write-off (**D-60**: an accrual that will never reverse is reported
forever), and any automatic sweep — `PLT-13` (scheduling) still does not exist, so nothing in the
product runs on a timer.

Three things run alongside it and none is optional:

1. **Localisation validation** — a named Bangladesh accountant or firm must review the chart of
   accounts, the **12-section statement skeleton and every account mapping**, VAT treatment and
   the fiscal calendar before any real data is entered (`docs/reviews/EPIC_E04B.md`, owner
   decisions 1–2). The code assumes **nothing** about the fiscal year, deliberately.
2. **Fiscal-year definition** — closing is now period-scoped (defect D-19 fixed in E04c), so the
   calendar decides *which* periods exist rather than whether a closing is safe. Still a business
   decision, and still needed before "prior year" can be derived automatically.
2b. **The required note list** (owner decision 1 in `docs/reviews/EPIC_E04D.md` §6) — the product
   ships no disclosure wording, deliberately; the statutory list and its text are the localisation
   pack's job.
2. **Owner decision on email provider** — still blocks MFA, verification, invitations and
   password reset (defects D-3/D-5 in `docs/reviews/EPIC_E02.md`).
4. **Cash-flow classification and equity components** — owner decisions 1–3 in
   `docs/reviews/EPIC_E04C.md` §6. The statement reconciles whatever the categories are, but a
   firm has to say which category each section belongs in, and whether equity needs a component
   model.

CI is green on `main` after the E09 merge (`227a5d6`) and green on the E10 branch, and both the
integration suite and the PostgreSQL 16 harness run locally without Docker (`tools/run_pg_integration_checks.sh`,
`tools/run_platform_checks.sh`).

## 7. Do not do these (violations are treated as defects)

1. Do not read, copy or paraphrase ERPNext/Frappe/HRMS/Odoo/MinIO source. (ADR-0001, ADR-0007)
2. Do not write a tax rate, account number, threshold or form number into code. (ADR-0004, ADR-0013)
3. Do not let an AI actor post, reverse, close or file. (ADR-0008)
4. Do not edit the master specification files. (Document control)
5. Do not mark anything `PRODUCTION_READY` without the evidence in `TEST_STRATEGY.md` §6. (`docs/qa/TEST_STRATEGY.md`)
6. Do not leave a placeholder for the owner to complete; choose a documented default or request a genuine business decision.
7. Do not run a destructive migration without a verified backup.
8. Do not add scope without naming what is removed.

## 8. Key numbers (snapshot)

| Item | Value |
|---|---|
| Modules in baseline | 187 (+14 proposed prerequisites, +20 industry packs) |
| Modules in v1.0 scope (P1–P4) | 70 |
| v1.0 effort | 454 person-weeks (incl. QA/UAT/PM) |
| v1.0 calendar | 14 months |
| v1.0 cost | ≈ $580,000 (±30%) |
| Full programme effort | ≈ 1,560 person-weeks |
| Full programme cost | ≈ $2.73M (±50%) |
| Deployment ledger lines tested | 100M (target) |
| Statutory rules verified | **0** (by design — none invented) |
| Permissions defined | 41 (24 human-only, 17 AI-permitted) |
| System roles per tenant | 4 (OWNER, ADMIN, MEMBER, AI_AGENT) |
| Backend tests | 743 passing on PostgreSQL 16.2; 479 passing / 264 skipped without a database |
| Finance API routes | 66 under `/api/v1/finance` (chart, ledger, statements, notes, package, close, imports, classification, drill-down, parties, receivables, payables) |
| Platform routes | 116 operations in total: 11 approval kernel (`/api/v1/platform/approval-*`), 66 finance, 16 procurement, the rest tenancy/identity/audit/health |
| CI | 3 jobs green on `main` (`db8ba42`): lint/types/tests, isolation evidence, PostgreSQL 16 integration |
| Real-engine security assertions | 49 (45 isolation + 4 negative control) on PostgreSQL 18.6 |
| ADRs | 18 (0001–0019) |

## 9. File map (what is where)

```
PROJECT_MEMORY.md                     ← you are here
backend/                              ← FastAPI app: tenancy, identity, audit, canonical SQL, tests
backend/sql/                          ← source of truth: schema, roles, RLS policies, triggers, seeds
backend/tests/rls/                    ← security evidence harness (node + PGlite = real PostgreSQL)
.github/workflows/ci.yml              ← CI: lint, types, tests, isolation evidence, PostgreSQL 16
evidence/platform/                    ← actual Phase 1 test output
docs/reviews/EPIC_E01.md, EPIC_E02.md ← what was built, proven, and what remains
docs/adr/                             ← 16 binding decisions
docs/product/{PRD,FRS,SRS}.md         ← requirements
docs/architecture/                    ← system, DB, security, deployment, catalogue validation
docs/finance/                         ← accounting engine, posting rules, dimensions/R&D
docs/localization/                    ← Bangladesh pack + global framework
docs/plan/                            ← backlog, roadmap, budget, team & agent workflow, risks
docs/qa/TEST_STRATEGY.md              ← invariants, acceptance, evidence protocol
docs/legal/LICENSES_AND_IP.md         ← verified licence inventory + IP risks
docs/reviews/                         ← specification review, Phase 0 gate, epic E01/E02 records
docs/governance/MODULE_STATUS.md      ← status rules (register is generated)
docs/generated/                       ← dependency matrix, graph, status register (do not edit)
catalogue/                            ← modules.json (source of truth) + builder
tools/                                ← validator, register generator, tests
evidence/phase0/                      ← actual test output
```

## 10. Change log

| Date | Change | By |
|---|---|---|
| 14 Nov 2026 | Phase 0 delivered: 13 ADRs, PRD/FRS/SRS, architecture, DB design, security, deployment, accounting engine, BD localisation, backlog, roadmap, budget, QA strategy, licence register, 187-module machine-readable catalogue + validator (27 tests passing) | CTO / architect agent |
| 14 Nov 2026 | Catalogue defects found by the validator and fixed: 1 dependency cycle, 4 scheduling contradictions, 6 edition mismatches | CTO / architect agent |
| 14 Nov 2026 | Phase 0 merged to `main` (PR #1, `53022ec`) after correcting weighted scores and the requirement count | CTO / architect agent |
| 14 Nov 2026 | E01 rebuilt (the first attempt was lost with a merged branch before it could be pushed) and E02 implemented: identity, permissions, AI authority enforced in the database, append-only audit, tenant lifecycle. 98 tests pass; 49 security assertions pass on PostgreSQL 18.6. ADR-0014/0015/0016 recorded. Evidence: `evidence/platform/` | CTO / architect agent |
EOF
echo written