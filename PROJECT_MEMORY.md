# PROJECT MEMORY — UNIVERSAL ERP

> **This is the first file any human or AI agent reads, and the last file updated before a session ends.**
> If this file and a conversation disagree, this file wins. If this file and the code disagree, investigate before trusting either.

| Field | Value |
|---|---|
| Last updated | **14 November 2026** |
| Current phase | **Phase 0 complete — awaiting owner sign-off on the M0 gate** |
| Next phase | P1 Platform foundation (not started; must not start before M0 sign-off) |
| Branch | `arena/91e62711-universal-erp` (from `main` @ `1e9c68e`) |
| Product version delivered | **none — nothing has been built** |
| Modules `PRODUCTION_READY` | **0 of 187** |
| Master specification | v1.1, 14 Nov 2026 — **unmodified** |

---

## 1. Where the project actually is

Phase 0 produced a complete design package and a machine-verified dependency model. **No application code exists.** Every module status is `PLANNED`. The only executable artefacts are two tools that validate the plan itself (the catalogue validator and the status-register generator), and they are tested (27/27 passing) because the plan's structure had to be proven rather than asserted.

**What that means commercially:** the product cannot be demonstrated, sold or deployed. It can be *approved*, *funded* and *started*.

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

## 6. Next safe task (when M0 is signed)

**P1 / epic E01 — tenant provisioning & lifecycle** (`PLT-01`), followed by E02 and E04. Rationale: nothing else can be built without tenant and authorisation context, and the isolation tests at the end of E01 are the first real proof the platform works.

First three commits expected:
1. Repository skeleton (`backend/`, `frontend/`, `deploy/`, CI) + local stack that boots.
2. Tenant model, RLS policy, migration, and the provisioning endpoint.
3. Two-tenant isolation test suite (fail-closed proof) + evidence file.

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

## 9. File map (what is where)

```
PROJECT_MEMORY.md                     ← you are here
docs/adr/                             ← 13 binding decisions
docs/product/{PRD,FRS,SRS}.md         ← requirements
docs/architecture/                    ← system, DB, security, deployment, catalogue validation
docs/finance/                         ← accounting engine, posting rules, dimensions/R&D
docs/localization/                    ← Bangladesh pack + global framework
docs/plan/                            ← backlog, roadmap, budget, team & agent workflow, risks
docs/qa/TEST_STRATEGY.md              ← invariants, acceptance, evidence protocol
docs/legal/LICENSES_AND_IP.md         ← verified licence inventory + IP risks
docs/reviews/                         ← specification review, phase 0 gate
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
EOF
echo written