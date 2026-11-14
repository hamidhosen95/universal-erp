# Phase 0 Gate Review

| Field | Value |
|---|---|
| Gate | M0 — Phase 0 (Discovery & Architecture) |
| Date | 14 November 2026 |
| Status | **AWAITING OWNER SIGN-OFF** |
| Recommendation | **PASS with conditions** — conditions are the seven owner decisions in §4 |

---

## 1. Deliverables — as required, and where each lives

| # | Required Phase 0 deliverable | Delivered | Location |
|---:|---|---|---|
| 1 | Review the complete master specification and supporting files | ✅ | `docs/reviews/SPECIFICATION_REVIEW.md` |
| 2 | Validate the 187-module catalogue and dependencies | ✅ | `docs/architecture/MODULE_CATALOGUE_VALIDATION.md`, `catalogue/modules.json`, `tools/validate_catalogue.py` |
| 3 | PRD, FRS, SRS | ✅ | `docs/product/PRD.md`, `FRS.md`, `SRS.md` |
| 4 | Architecture and database design | ✅ | `docs/architecture/ARCHITECTURE.md`, `DATABASE_DESIGN.md` |
| 5 | Complete module dependency matrix | ✅ (generated) | `docs/generated/MODULE_DEPENDENCY_MATRIX.md`, `DEPENDENCY_GRAPH.md` |
| 6 | Security and multi-tenancy architecture | ✅ | `docs/architecture/MULTI_TENANCY_AND_SECURITY.md` |
| 7 | Cloud and on-premise deployment architecture | ✅ | `docs/architecture/DEPLOYMENT.md` |
| 8 | Bangladesh localisation requirements and professional review gates | ✅ | `docs/localization/BANGLADESH.md`, `GLOBAL_LOCALIZATION.md` |
| 9 | Accounting engine and posting-rule design | ✅ | `docs/finance/ACCOUNTING_ENGINE.md`, `DIMENSIONS_AND_RND.md` |
| 10 | Complete prioritised implementation backlog | ✅ | `docs/plan/BACKLOG.md` |
| 11 | Testing and acceptance criteria | ✅ | `docs/qa/TEST_STRATEGY.md` |
| 12 | Development team and AI-agent workflow | ✅ | `docs/plan/TEAM_AND_AI_WORKFLOW.md` |
| 13 | Realistic budget and implementation timeline | ✅ | `docs/plan/BUDGET.md`, `ROADMAP.md` |
| 14 | Licensing and IP risk register | ✅ | `docs/legal/LICENSES_AND_IP.md` |
| 15 | PROJECT_MEMORY.md, ADRs and documentation in the repository | ✅ | `PROJECT_MEMORY.md`, `docs/adr/` (13 ADRs) |
| — | ADR-0001 Frappe vs specified stack | ✅ | `docs/adr/ADR-0001-platform-foundation.md` |

## 2. Evidence (not claims)

| Evidence | Path | Result |
|---|---|---|
| Catalogue validation run | `evidence/phase0/catalogue_validation.txt` | 187 modules, 414 edges (+68 to proposed), depth 14, **0 errors**, 0 cycles, 69 warnings (68 documented prerequisite gaps + 1 duplicate name) |
| Catalogue test suite | `evidence/phase0/catalogue_tests.txt` | **27 tests, 27 passed, 0 failed** (16 invariant + 11 negative tests proving the validator detects defects) |
| Repository state | this commit | No master-specification file modified; no application code written |

Reproduce:

```bash
python3 catalogue/build_catalogue.py
python3 tools/validate_catalogue.py --write-matrix --write-report --evidence evidence/phase0/catalogue_validation.txt
python3 -m unittest discover -s tools/tests -v
python3 tools/generate_status_register.py
```

## 3. What Phase 0 changed in my understanding of the project

1. **The catalogue has no product, party, currency or dimension master.** Fourteen prerequisites are missing; 68 dependency edges point at them. This is the single largest finding.
2. **Four components named in the specification cannot ship** in a commercial on-premise product because of their current licences (Redis, MinIO, Vault, Terraform). Replaced now, at zero cost.
3. **The schedule is dependency-bound, not headcount-bound.** The critical path is 14 modules deep through the accounting core; 14 months is realistic for v1.0, 9 months is not.
4. **The Frappe decision is not in the governing specification at all.** It exists only in a companion recommendation document; ADR-0001 is now its only home.
5. **The Bangladesh statutory surface is not one deliverable**; it is seven separately reviewed gates, and the review is a recurring operating cost.

## 4. Decisions requiring owner approval

| # | Decision | Recommendation | If not approved |
|---|---|---|---|
| 1 | **ADR-0001** — platform foundation (specified stack + document layer; Frappe not adopted) | Approve | No implementation can start; the architecture baseline remains formally unconfirmed |
| 2 | **14 proposed prerequisite modules** (`PA-01`…`PA-14`) | Approve all | P1/P2 cannot be built as specified; the modules they depend on have no home |
| 3 | **ADR-0004 + ADR-0006** — accounting core and R&D dimension from P2 | Approve (with accountant review) | Finance core cannot be designed; R&D reporting would require re-posting history later |
| 4 | **ADR-0007** — licence policy and four substitutions | Approve (legal review advised) | On-premise distribution carries copyleft/source-available risk |
| 5 | **ADR-0008** — AI authority model (no autonomous posting) | Approve | AI scope undefined; the owner's own rule has no enforcement mechanism |
| 6 | **v1.0 scope** (70 modules, 14 months) and **budget Scenario B** (~$580k) | Approve | Schedule and staffing cannot be committed |
| 7 | **Paid statutory review cycle** for the Bangladesh pack (~$25k) | Authorise before P2 ends | No statutory output can be marked verified; VAT/filing features stay blocked |

Full detail and consequences: `PROJECT_MEMORY.md` §5.

## 5. Known limitations of this Phase 0 (stated plainly)

- **No application code exists.** Every module is `PLANNED`. Nothing here is production-ready, and no statement in these documents should be read as a claim that it is.
- **Effort estimates are unvalidated.** They are the architect's estimates with agent assistance assumed; they are re-baselined at M1 and M2.
- **The 62 seed posting rules are designed, not written.** Each needs a fixture and an accountant's approval before it is real.
- **No statutory value has been verified**, by design. The Bangladesh pack contains process and governance, not numbers.
- **No performance number has been measured.** SRS targets are targets.
- **No legal opinion has been obtained.** The licence analysis is engineering-grade and is flagged for review.
- **Feature-level specifications for the 117 post-v1.0 modules do not exist yet** — by design; they are produced at epic kickoff.

## 6. Recommended conditions of approval

1. Approve decisions 1–7 in §4, or record a rejection with a preferred alternative.
2. Confirm the pilot customer profile (PRD assumption A-1) before P3 begins.
3. Accept that v1.0 will not include manufacturing, payroll, projects or import documentation, and that adding any of them moves the date.
4. Accept the evidence rule: a milestone is passed on artefacts, not on a demonstration alone.

## 7. Sign-off

| Role | Name | Decision | Date |
|---|---|---|---|
| Product Owner | ____________________ | ☐ Approve ☐ Approve with conditions ☐ Reject | |
| Accounting reviewer | ____________________ | ☐ Reviewed §"Accounting engine" | |
| Legal reviewer | ____________________ | ☐ Reviewed §"Licences and IP" | |

Conditions / comments: __________________________________________________________
