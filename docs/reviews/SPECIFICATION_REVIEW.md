# Review of the UNIVERSAL ERP Master Specification v1.1

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Deliverable | Phase 0 item 1 — "Review the complete master specification and all supporting files" |
| Files reviewed | `UNIVERSAL_ERP_MASTER_SPECIFICATION.md` (5,564 lines), `.docx` (verified equivalent), `00_FINAL_MASTER_PROMPT.md`, `01_PRODUCT_DOCUMENTATION.md`, `02_EXPANDED_MODULE_CATALOGUE.md`, `03_ROADMAP_GOVERNANCE_ACCEPTANCE.md`, `04_SOURCE_GAP_ANALYSIS.md`, `05_SOURCE_MODULE_CATALOGUE_AND_PHASES.md`, `06_SOURCE_PROMPT_LIBRARY.md`, `07_SOURCE_README.md`, `08_FINAL_ERP_RECOMMENDATION_AND_IMPLEMENTATION_STRATEGY.md`, `09_PHASE_0_AI_AGENT_EXECUTION_PROMPT.md` |
| Verdict | **Sound as a product baseline; not yet sufficient as a build instruction set.** The gaps are closable and are closed by this documentation set. |

---

## 1. Assessment in one page

This is an unusually strong specification for a non-technical owner. It is accounting-first rather than screen-first, it refuses to invent statutory values, it separates planning scope from delivered reality, it mandates evidence, and it names its own weaknesses (the gap register). Those are the habits that separate a real ERP programme from a slide deck.

Its weaknesses are the weaknesses of all specification documents: it describes *what* must be true far better than *how* it will be made true, and several of its own clauses cannot be satisfied by the module catalogue as written.

**Four things had to be added before any code could be written responsibly** — and they are the substance of this Phase 0:

1. A **verified dependency graph** (not an assertion of one) — 187 modules compiled, checked by a program, defects found and fixed.
2. An **executable accounting design** — the specification says the ledger must always balance; this Phase 0 specifies the database constraint, the pipeline and the posting-rule algorithm that make it true.
3. A **licence-clean component set** — four components named in §23.1 are not permissively licensed, verified from primary sources, and replaced.
4. A **current module inventory with named prerequisites** — fourteen capabilities the catalogue assumes but does not contain, recorded as proposals rather than silently added.

## 2. What the specification does well

| Strength | Why it matters commercially |
|---|---|
| Accounting-first ordering (§6 before any operational module) | Prevents the classic ERP failure where subledgers never reconcile |
| Explicitly forbids invented statutory values (§16.3) and mandates review gates | Protects the owner from the largest liability in this market |
| Distinguishes planned / prototype / partial / production-ready (§14, §16) | Makes honest reporting structurally possible |
| Vertical-slice mandate (§31) and effort reality check | Prevents an 187-module march with no revenue |
| Names its own gaps (Part V gap register, 30 sections) | Rare and valuable: the specification is adversarial toward itself |
| Separation of Parts I–IV (governing) from V–VIII (reference) and a conflict-resolution rule | Gives document control a legal basis (used throughout this Phase 0) |
| R&D Project ID as a governed dimension (Addendum 2) | Unusual rigour; makes the owner's own R&D spend auditable and reportable |
| AI constraints (§19, §20.3) | Matches the owner's rule: no autonomous financial posting |

## 3. Verified document-control findings

| ID | Finding | Evidence | Action |
|---|---|---|---|
| DC-01 | The Markdown and Word versions are **content-equivalent**. All 240 headings in the `.md` appear in the `.docx`; the character difference is markdown table formatting, not missing content. | Automated extraction and heading-by-heading comparison | None. The `.docx` can be used as the editable copy of record. |
| DC-02 | **The master specification never mentions Frappe or ERPNext as a foundation.** The Frappe evaluation mandate comes from `08_FINAL_ERP_RECOMMENDATION` and the owner's instruction, not from the governing Parts I–IV. | Full-text search of both formats: `frappe` absent, `erpnext` present only as a *benchmark* | ADR-0001 is therefore the **only** place where the Frappe decision is recorded. Its approval is a document-control requirement, not only a technical one. |
| DC-03 | `00_FINAL_MASTER_PROMPT.md` (v2.0) and the master specification overlap but are not identical in emphasis; the specification's own §"Document authority" resolves this: Parts I–IV govern. The prompt is an operational rendering, not a second baseline. | §Document authority 1–3 | Adopted as the precedence rule for all Phase 0 work; conflicts recorded as ADRs as required. |
| DC-04 | `02_EXPANDED_MODULE_CATALOGUE.md` numbers 186 modules and adds #187 in a later section, while §12 lists 20 industry packs without numbers. The "187" count is correct only if packs are excluded. | Compiled catalogue: 187 functional + 20 packs | Described explicitly in `MODULE_CATALOGUE_VALIDATION.md` §2 so no contract or marketing statement overstates scope. |

## 4. Internal tensions, and how each is resolved

| ID | Tension in the specification | Where | Resolution |
|---|---|---|---|
| SP-01 | §23.1 names Redis, MinIO, Vault and Terraform. Their current licences (RSALv2/SSPL, AGPL-3.0, BUSL-1.1, BUSL-1.1) are incompatible with a commercially distributed on-premise product. | §23.1 | **ADR-0007** substitutes Valkey, SeaweedFS, OpenBao, OpenTofu — verified licences, no application change |
| SP-02 | §5.1 requires RLS and says isolation must not be app-level, but does not say how tenant context is set, how schema/DB modes route, or what happens when context is missing. | §5.1 | **ADR-0003** defines `SET LOCAL app.tenant_id`, forced policies, a fail-closed test, and the routing model; §"MULTI_TENANCY_AND_SECURITY" adds the threat model |
| SP-03 | §6 requires three-currency lines, immutability and instant reconciliation, but leaves the mechanism (trigger? service? both?) unspecified — so "must always balance" would be an aspiration, not a property. | §6.1 | **ADR-0004** + `DATABASE_DESIGN.md` §4.2: deferred constraint trigger, insert-only grants, single posting API |
| SP-04 | §6.2 requires a posting-rule engine with precedence and simulation, but not the resolution algorithm; without it, two engineers implement different precedence. | §6.2 | `ACCOUNTING_ENGINE.md` §4: specificity scoring, deterministic tie-break, fail-closed on unresolved accounts |
| SP-05 | §27.3 mandates ten accounting invariants but no enforcement mechanism or test ownership. | §27.3 | **ADR-0010** + `TEST_STRATEGY.md` §3: 20 named invariants, each with a proving test, running on every commit |
| SP-06 | Part VI's "effort reality check" says "several hundred person-months", while the phase table (§26) reads as a single-year delivery. | Part VI §11 | `BUDGET.md`/`ROADMAP.md`: v1.0 = 454 pw / 14 months; full vision ≈ 1,560 pw / 44–48 months. Stated plainly rather than smoothed. |
| SP-07 | §25 requires SaaS plans, metering, proration, dunning and gateway integration, but the catalogue contains only "Licensing & Entitlements" (#8). | §25 vs Part III | **CAT-GAP-011** proposes `PA-11` (metering/billing); entitlements alone cannot run a business |
| SP-08 | §6.2 mentions special periods (13th–16th) and §26 requires period close, but no module owns the fiscal calendar or period objects. | §6.2, §26 | **CAT-GAP-005** proposes `PA-05` |
| SP-09 | The specification requires multi-company, intercompany and consolidation (§5.2, §6.3) but the first release scope does not state when they arrive. | §5.2 | Roadmap places intercompany in P6 and consolidation in P7, with editions gating them to Business/Enterprise |
| SP-10 | §17 Bangladesh lists an enormous statutory surface (VAT, income tax, import, export, banking, labour, company, sector) as one "pack". | §17 | `BANGLADESH.md` splits it into 7 review gates with sequencing, because it cannot be delivered or verified as one unit |
| SP-11 | §11–15 operational modules are specified at capability level ("full source-to-pay cycle"), not at requirement level. | §11–15 | `FRS.md` converts the v1.0 surface into 120+ testable requirements; later modules get FRS treatment at epic kickoff |
| SP-12 | §19 AI requirements and §20.3 privacy requirements do not specify the enforcement boundary (what technically stops an AI from posting). | §19 | **ADR-0008**: the authorisation layer requires `actor_type = HUMAN`; it is not a prompt instruction |
| SP-13 | §24 requires offline licence validation and signed update bundles but does not define the mechanism. | §24 | `DEPLOYMENT.md` §3.2: Ed25519-signed licence, hardware fingerprint, 30-day grace, read-only degradation, signed bundles with rollback |
| SP-14 | §4.2 forbids cross-module SQL, but nothing in the document set defines how that is enforced. | §4.2 | **ADR-0002** + CI contracts; already demonstrated by the catalogue validator in this repository |

## 5. Gaps that required new work (not just clarification)

| Gap | Why the specification could not close it | Closed by |
|---|---|---|
| No machine-readable catalogue or dependency check | A prose matrix cannot be validated, and an unvalidated DAG in a 187-module build is a schedule risk | `catalogue/modules.json`, `tools/validate_catalogue.py`, 27 tests, generated matrix |
| No posted-rule algorithm or rule catalogue | "Configurable posting rules" is a requirement, not a design | `ACCOUNTING_ENGINE.md` §4, §10 (62 seed rules) |
| No tenancy threat model | Isolation requirements without an attack list are unverifiable | `MULTI_TENANCY_AND_SECURITY.md` §4 (22 threats) |
| No licence inventory | §23.1 named components without checking licences | `LICENSES_AND_IP.md` (verified SPDX IDs, 14 components, 10 IP risks) |
| No backlog with estimates traceable to modules | §26 gives phases, not effort per epic | `BACKLOG.md` (70 epics for v1.0, phased post-release epics) |
| No cost model | §"budget ranges" is requested but absent | `BUDGET.md` (three scenarios, build-up, unit economics) |
| No agent working protocol specific to this repo | §AI-agent rules are principles | `TEAM_AND_AI_WORKFLOW.md` (12 hard rules, session protocol, evidence protocol) |
| No acceptance script | "E2E tests" is stated, not specified | `TEST_STRATEGY.md` §5 (14-step journey with per-step assertions) |

## 6. Risks the specification embeds (and inherits)

1. **Breadth is seductive.** 187 modules is a decade of product for a small team, and the document is long enough that reading it feels like progress. The vertical-slice rule in §31 is the counterweight and must be enforced by the owner at every gate.
2. **Depth is under-specified relative to breadth.** Sections 11–15 describe hundreds of capabilities in a page each. Effort lives in the detail that is not there. This is why `BUDGET.md` carries ±30% on v1.0 and ±50% beyond it.
3. **"AI agent builds it" is an assumption, not a plan.** The specification assumes an agent-led build will compress effort. That assumption is financial (it is what makes a 14-month v1.0 plausible) and is therefore scheduled for explicit validation at M1, with a re-baseline trigger.
4. **Statutory reality is a moving target** and the specification's own answer (dated, cited, review-gated config) is correct but creates a permanent operating cost that must be funded, not absorbed.
5. **The Frappe question is not in the governing document.** It is answered in ADR-0001 and must be approved there, or the decision has no home in the document of record.

## 7. Compliance with the specification's own instructions

The specification requires (Part I §0.2, §29, §32) that the agent: read everything; not leave placeholders; make decisions via ADRs; not modify the spec; not claim unbuilt features; produce a PRD/FRS/SRS, architecture, ERD, dependency matrix, security design, deployment design, localisation plan, backlog, budget and ADR before implementation; and keep a project memory.

| Requirement | Status |
|---|---|
| Read every supplied file | Done (§1 lists them; content cross-checked automatically) |
| No technical placeholders left for the owner | Done — every open item has a documented default and an owner decision where genuinely required |
| Decisions recorded as ADRs | Done — 13 ADRs |
| Master specification unmodified | Confirmed — no source specification file was edited (`git status` on those paths is clean) |
| PRD, FRS, SRS | Done |
| Architecture, ERD, database design | Done |
| Module dependency matrix | Done, machine-generated and validated |
| Security and multi-tenancy architecture | Done, with threat model |
| Cloud/on-premise/hybrid deployment | Done |
| Bangladesh localisation and review gates | Done |
| Accounting engine and posting rules | Done |
| Prioritised backlog | Done |
| Testing and acceptance criteria | Done |
| Team and AI-agent workflow | Done |
| Budget and timeline | Done |
| Licence and IP risk register | Done |
| Project memory and repository governance | Done |
| **No implementation before Phase 0 approval** | Honoured — no application code was written; only tooling that validates the plan |

## 8. Recommendation to the owner

Accept the specification as the product baseline. Approve the seven decisions in `PHASE0_GATE.md` §4. Then authorise P1 to begin, with the understanding written on the first page of the roadmap: **v1.0 is a Bangladesh trading business running its whole month in the product, reconciled to the paisa — not a demonstration of 187 menus.**
