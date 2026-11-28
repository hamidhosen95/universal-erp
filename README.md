# UNIVERSAL ERP

**Multi-industry, multi-country, accounting-first ERP platform.**
Cloud SaaS · on-premise · hybrid · Bangladesh first localisation · 187 functional modules + 20 industry packs.

> **Status: Phase 0 complete · Phase 1 platform implemented (tenant isolation, identity, AI authority,
> audit, the approval kernel that makes one human unable to authorise their own payment, and
> procurement slice 1 — a purchase order, a goods receipt and an exact three-way match, so a bill
> cannot pay for goods that were never ordered or never arrived — the GR/IR accrual that puts
> goods received and not yet invoiced on the balance sheet, in the period they arrived, and a
> procure-to-pay month proved end to end, from the purchase order to a closed period and a cleared
> accrual, against figures computed by hand) · E48 (ORG-01) in progress — the organisation model is
> in service, and company scope has reached finance (accounts, controls, periods, reporting rollup,
> 9-step close, AR/AP, journals) and procurement (explicit company matching settings confirmed by a
> human against the exact policy version, company-owned purchase orders and exact-company PO
> approval policies/requests, company GR/IR declarations, ADR-0058 maker-checker GR/IR
> write-off/restore/catch-up proposals and execution, and company receipt accrual) · E46/E47
> inventory ledger and valuation implemented (stock items, warehouses, append-only quantity
> movements, FIFO / moving-average / specific-identification valuation, atomic GL journals, and GL
> drift verification) · E49.1 per-document-type company numbering core in schema (`0043_numbering`),
> while E49 physical returns remain design-gated.**
> **No ERP business function is complete end-to-end and no module is production-ready** (0 of 187). The
> repository holds the complete Phase 0 design package, the machine-readable module catalogue
> with its validator, the source specification, and working platform software that provisions
> tenants, isolates their data, authenticates people and *refuses machine authority over human
> decisions*. Read [`PROJECT_MEMORY.md`](PROJECT_MEMORY.md) first — it is the authoritative
> statement of where the project is.

---

## Start here

| If you are… | Read, in this order |
|---|---|
| **The product owner** | [`PROJECT_MEMORY.md`](PROJECT_MEMORY.md) → [`docs/reviews/PHASE0_GATE.md`](docs/reviews/PHASE0_GATE.md) (the decisions you must make) → [`docs/product/PRD.md`](docs/product/PRD.md) → [`docs/plan/BUDGET.md`](docs/plan/BUDGET.md) |
| **An engineer or AI agent** | [`PROJECT_MEMORY.md`](PROJECT_MEMORY.md) → [`docs/adr/README.md`](docs/adr/README.md) → [`backend/README.md`](backend/README.md) → [`docs/architecture/ARCHITECTURE.md`](docs/architecture/ARCHITECTURE.md) → [`docs/qa/TEST_STRATEGY.md`](docs/qa/TEST_STRATEGY.md) |
| **An accountant / statutory reviewer** | [`docs/finance/ACCOUNTING_ENGINE.md`](docs/finance/ACCOUNTING_ENGINE.md) → [`docs/localization/BANGLADESH.md`](docs/localization/BANGLADESH.md) → [`docs/qa/TEST_STRATEGY.md`](docs/qa/TEST_STRATEGY.md) §4 |
| **A lawyer / investor** | [`docs/adr/ADR-0001-platform-foundation.md`](docs/adr/ADR-0001-platform-foundation.md) → [`docs/legal/LICENSES_AND_IP.md`](docs/legal/LICENSES_AND_IP.md) → [`docs/plan/BUDGET.md`](docs/plan/BUDGET.md) |

## The seven decisions awaiting approval

Recorded in [`docs/reviews/PHASE0_GATE.md`](docs/reviews/PHASE0_GATE.md) §4 and [`PROJECT_MEMORY.md`](PROJECT_MEMORY.md) §5: platform foundation (ADR-0001), the fourteen missing prerequisite modules, the accounting core and R&D dimension (ADR-0004/0006), the licence policy (ADR-0007), the AI authority model (ADR-0008), the v1.0 scope and budget, and the paid statutory review cycle.

**No implementation begins before these are approved**, with one deliberate exception: the
Phase 1 platform work (tenancy, identity, audit) has proceeded because it is infrastructure
that no accounting, legal or licensing decision can invalidate — and because ADR-0008 already
governs the one policy it implements. Owner approval remains required before any accounting,
statutory or commercial behaviour is built.

## Repository map

```
Source specification (read-only baseline)
  UNIVERSAL_ERP_MASTER_SPECIFICATION.md / .docx    master specification v1.1
  00–09_*.md                                       prompt pack, product docs, roadmap, gap analysis, recommendation

Phase 0 design
  PROJECT_MEMORY.md                current truth: phase, decisions, findings, next task
  docs/adr/                        59 Architecture Decision Records (binding)
  docs/product/                    PRD · FRS · SRS
  docs/architecture/               system · database · security & threat model · deployment · catalogue validation
  docs/finance/                    accounting engine & posting rules · dimensions & R&D
  docs/localization/               Bangladesh requirements & review gates · global framework
  docs/plan/                       backlog · roadmap · budget · team & AI-agent workflow · risk register
  docs/qa/                         test strategy, 20 invariants, 14-step acceptance journey, evidence protocol
  docs/legal/                      verified licence inventory · IP risk register
  docs/reviews/                    specification review · Phase 0 gate · epic records E01–E48 · the next epic's scope gate
  docs/governance/                 module status rules

Phase 1 platform (E01 + E02 + E07), the accounting core (E04–E06), procurement slice 1 (E08),
the GR/IR accrual (E09), the end-to-end flows (E10, E14), platform services (E11–E13, E15),
provenance (E15), a year of closes (E16–E18), the client package (E18), concurrency (E19),
localization of the business day (E20–E23), the GR/IR write-off and restore (E24–E26),
the mailbox (E27), performance (E28–E32, E35, E39–E42, E43), authority (E34, E44),
the measured balance sheet (E45), the unified suite & capacity evidence (E46–E47 platform),
company scope (E48 — organisation model, company finance/close scope, and company-scoped
procurement PO approvals, ADR-0058 GR/IR proposals/execution & receipt accrual),
inventory ledger & valuation (backlog E46–E47), and numbering core (E49.1)
  backend/README.md                how to run it, how authorisation works, what is proven
  backend/app/platform/            config · ids · errors · db · tenancy · identity · audit · approval · organisation
  backend/app/finance/             chart of accounts · posting engine · statements · equity/cash flow · notes · close · imports · parties, receivables & payables · numbering sequence model
  backend/app/procurement/         purchase orders · goods receipts · the exact three-way match · the GR/IR accrual · company matching, approvals, GR/IR proposals & receipt accruals
  backend/app/inventory/           stock items · warehouses · quantity ledger · FIFO / moving-average / specific valuation · GL journals & reconciliation
  backend/sql/                     canonical schema (platform + fin + prc + inv), roles, RLS policies, triggers, seeds
  backend/migrations/              Alembic revisions applying that SQL (now through 0050)
  backend/tests/                   unit · API · live-PostgreSQL integration · security/ledger/reporting/analytics/notes/receivables/payables/approval/procurement/GR-IR/company-scope harnesses
  evidence/platform/               actual Phase 1 test output
  evidence/finance/                actual accounting test output and negative controls
  evidence/procurement/            actual procurement test output: the month end to end, order/receipt/match/GR-IR invariants and their controls

Executable verification of the plan
  catalogue/build_catalogue.py     compiles the 187-module catalogue to modules.json
  catalogue/modules.json           187 modules · 414 baseline edges (+68 to proposed) · 14 proposed prerequisites · 20 packs
  tools/validate_catalogue.py      validates counts, DAG, tiers, side-layer leakage, scheduling
  tools/generate_status_register.py
  tools/tests/                     27 tests (16 invariants + 11 negative tests proving detection)
  evidence/phase0/                 actual test and validation output
  docs/generated/                  dependency matrix · dependency graph · status register (generated)
```

## Verify the plan yourself

```bash
python3 catalogue/build_catalogue.py
python3 tools/validate_catalogue.py --write-matrix --write-report \
        --evidence evidence/phase0/catalogue_validation.txt
python3 -m unittest discover -s tools/tests -v
python3 tools/generate_status_register.py
```

Expected: 187 modules, 0 cycles, **0 errors**, 27/27 tests passing. Current output is committed in [`evidence/phase0/`](evidence/phase0/) — including the 69 warnings, which are the documented prerequisite gaps, not tidy-ups.

## Verify the platform yourself

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
./tools/run_platform_checks.sh     # ruff · mypy --strict · pytest · isolation evidence · live HTTP smoke test
```

Expected: **RESULT: PASS** — the database-free suite (unit + API), 45 tenant-isolation assertions, 43 ledger,
38 reporting, 18 analytics, 23 notes, 41 receivables, 35 payables and 21 subledger-parity assertions
against a real PostgreSQL engine, plus 94 negative controls proving each harness can detect a leak
or an accidental fix. Output is
committed in [`evidence/platform/`](evidence/platform/) and [`evidence/finance/`](evidence/finance/). See
[`PROJECT_MEMORY.md`](PROJECT_MEMORY.md) §8 for the current measured test counts.

The integration suite needs a live PostgreSQL. Without Docker, the repository ships one:

```bash
.venv/bin/pip install -r backend/requirements-local-pg.txt
./tools/run_pg_integration_checks.sh     # real PostgreSQL 16, runtime role, RLS enforced
```

To see it running:

```bash
cd backend && ERP_PLATFORM_ADMIN_KEY=local-dev-key ERP_JWT_SECRET=local-dev-secret \
  ../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
# interactive API docs at http://localhost:8000/docs
```

## Principles this product is built on

1. **Accounting first.** The ledger is the system of record; every operational number reconciles to it or it is wrong.
2. **Nothing consequential without a human.** AI drafts; humans post, approve and file.
3. **No invented statutory values.** Every rate, threshold and form is dated, sourced, reviewed — and the software blocks output until it is.
4. **Fail closed.** A missing rule refuses the transaction rather than guessing.
5. **Immutability.** Posted history is corrected by reversal, never by edit.
6. **One codebase, three deployment profiles.**
7. **Evidence, not claims.** A milestone passes on artefacts.

## Licence

Product source is proprietary and not yet licensed for distribution. Third-party components and their verified licences are listed in [`docs/legal/LICENSES_AND_IP.md`](docs/legal/LICENSES_AND_IP.md). The source specification pack in the repository root is the owner's product baseline and is not an open-source grant.
