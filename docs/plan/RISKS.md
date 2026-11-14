# UNIVERSAL ERP — Risk, Assumption and Open-Question Register

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Live register — reviewed at every gate |
| Scoring | Likelihood (L) and Impact (I) 1–5; Score = L × I. ≥15 critical, 9–14 high, 5–8 medium, ≤4 low |

---

## 1. Register

| ID | Category | Risk | L | I | Score | Mitigation | Owner | Early warning |
|---|---|---|---:|---:|---:|---|---|---|
| R-01 | Legal / IP | Copyleft contamination from Frappe/ERPNext/Odoo code (including agent recall of memorised code) | 3 | 5 | **15** | ADR-0001/0007; clean-room rule; no copyleft source in working context; licence scan in CI; provenance check in review | CTO | Any GPL/AGPL file or suspicious similarity in review |
| R-02 | Statutory | A statutory rule is wrong or stale when a customer files, causing penalty | 3 | 5 | **15** | All rules config + source-cited + `UNVERIFIED` until reviewed; output blocked when unverified/expired; annual re-verification; named professional sign-off (ADR-0013) | Financial architect + statutory reviewer | Any rule past its review window; customer query on a filing |
| R-03 | Delivery | AI-agent productivity uplift is lower than assumed, so 454 pw becomes ~610 pw | 3 | 4 | **12** | Validate at M1 with a timeboxed spike; re-baseline effort at M2; keep contingency 18%; Scenario A as fallback | CTO + owner | M1 spike overruns by >30%; rising rework rate |
| R-04 | Financial | Reconcile defects (subledger vs GL, stock value vs GL) discovered after release | 2 | 5 | **10** | Structural reconciliation, invariant suite on every commit, golden files reviewed by accountant, close blocked on differences | Financial architect | Reconciliation dashboard amber; any manual journal used to "fix" a difference |
| R-05 | Technical | Accounting engine designed before enough understanding → rework of the ledger | 2 | 5 | **10** | ADR-0004 reviewed by an accountant before P2 build; rules-as-data so behaviour changes without schema change | CTO | Posting-rule churn > 20% after approval |
| R-06 | Scope | 187-module ambition pulls the team into breadth before the slice is complete | 3 | 4 | **12** | Phase gates; v1.0 scope frozen in PRD; new scope requires a named trade-off; owner-visible milestone at M4 | Owner + BA | Any work started on P5+ modules before M5 |
| R-07 | Security | Cross-tenant data leak | 1 | 5 | **5** | RLS fail-closed, tenant-first keys, ≥40-case suite per release, pen test | Security architect | Any test in the isolation suite skipped or quarantined |
| R-08 | Data | Destructive migration loses data | 1 | 5 | **5** | Backup verification gate; expand/contract; per-tenant waves with halt; tested rollback | DevOps | Migration PR without a rollback note |
| R-09 | Commercial | Pricing is set before the cost structure is proven | 3 | 3 | 9 | Defer pricing to P12 with a competitive study; unit economics in BUDGET §8 are assumptions | Owner | Price committed publicly before P12 |
| R-10 | Delivery | Statutory reviewer unavailable or slow, blocking gates | 3 | 3 | 9 | Contract reviewers early; book review windows in the plan; prepare review packs in advance | BA | Review request waiting > 2 weeks |
| R-11 | Technical | Performance targets missed on reporting at scale | 2 | 4 | 8 | Projections, partitioning, reporting replica; load test at 100M lines in P4 | CTO | p95 statement time > 1.5 s in staging |
| R-12 | Delivery | Bangladeshi hiring pool for Python/React/PostgreSQL is thin | 3 | 3 | 9 | Agent-led model reduces headcount sensitivity; remote hiring; documentation reduces ramp time | Engineering lead | Vacancy open > 6 weeks |
| R-13 | Product | Pilot customer's real processes differ from the assumed slice | 3 | 4 | **12** | Engage the pilot at M3; prototype the slice against their documents; treat differences as configuration where possible | BA | More than 3 out-of-slice requirements from the pilot |
| R-14 | Legal | Third-party licence change mid-programme (as Redis did in 2024) | 2 | 4 | 8 | Inventory re-verified quarterly and at every release; permissive-only policy; substitution plan practiced | CTO | Upstream licence announcement |
| R-15 | Technical | Module boundary erosion under delivery pressure | 3 | 4 | **12** | Boundary checks in CI before the third module exists (P1-ARCH-01); architecture tests; review | Engineering lead | Boundary check warnings tolerated |
| R-16 | Financial | Cash runway insufficient for 14 months to v1.0 | 3 | 5 | **15** | Stage funding by milestone; Scenario A as fallback; milestone-based decision points; no spend before approval | Owner | Two consecutive months > 10% over budget |
| R-17 | Operational | On-premise customer runs an old version with a known defect | 2 | 4 | 8 | N-2 support policy; security patches backported; telemetry opt-in; upgrade tooling tested | DevOps | Customer on a version older than N-2 |
| R-18 | Data | Migration from customer legacy systems misstates opening balances | 3 | 4 | **12** | Reconciled opening balance to source trial balance as a hard gate; dry runs; finance-owner sign-off | Financial architect | Opening balance difference ≠ 0 at cutover |
| R-19 | AI | AI assistant produces a plausible but wrong financial statement narrative | 3 | 3 | 9 | AI cannot post; every figure must cite a source document; evaluation suite; UI labels AI output | AI lead | Hallucination found in evaluation |
| R-20 | Delivery | Documentation drifts from implementation | 4 | 2 | 8 | Generated docs in CI; status register requires evidence; PR template checks | Engineering lead | Review finds a doc contradicting code |
| R-21 | Product | Statutory depth (imports, bonds, payroll) is underestimated for the target segment | 3 | 4 | **12** | Import/export and payroll deliberately deferred to P8/P6; v1.0 slice excludes them; pilot profile confirmed before build | BA | Pilot requires import documentation at v1.0 |
| R-22 | Team | Key-person dependency on the architect | 3 | 3 | 9 | ADRs are the decision record, not the person; two engineers review every architectural change | Owner | Decisions made verbally and not recorded |
| R-23 | Compliance | Data-protection obligations in a target market not met | 2 | 4 | 8 | Data classification, retention, export/erasure, region selection built in; legal advice per market | Security architect | First enterprise deal requiring a DPA we cannot meet |
| R-24 | Technical | Multi-currency rounding causes persistent small ledger imbalances | 2 | 4 | 8 | Store all three amounts; per-currency balance trigger; rounding-difference account; property tests (ADR-0005) | Financial architect | Any `POST-BAL-UNBALANCED` in production |

## 2. Top five risks and what is being done now

| Rank | Risk | Current action |
|---|---|---|
| 1 | R-01 licence contamination | ADR-0001/0007 written; licence inventory verified from primary sources; CI gate specified; clean-room rule stated in every agent instruction |
| 1 | R-02 statutory error | ADR-0013 + BD pack design with blocking behaviour; review gates defined; no rates anywhere in the design |
| 1 | R-16 runway | Three funding scenarios with explicit trade-offs; milestone-based go/no-go |
| 4 | R-03 agent productivity | Spike at M1 with written acceptance criteria and a re-baseline trigger |
| 4 | R-06 / R-13 scope and pilot fit | v1.0 scope frozen; pilot engaged at M3; slice defined against a named customer profile |

## 3. Assumption log

| ID | Assumption | Validated? | How it will be validated |
|---|---|---|---|
| A-1 | First customer is a BD trading/distribution business with service ops, 20–200 staff, VAT-registered | No | Pilot engagement at M3 |
| A-2 | Qualified statutory reviewers available at reasonable cost | No | Contracts before P2 ends |
| A-3 | Cloud or single-node on-premise acceptable for v1.0 | No | Pilot requirements |
| A-4 | AI-agent uplift ~35% on engineering effort | No | M1 spike, measured |
| A-5 | Statutory changes at least annually, not monthly | No | Historical pattern review with the statutory reviewer |
| A-6 | PostgreSQL RLS performance acceptable at 100M ledger lines | No | P4 load test |
| A-7 | Customers accept a 7-year financial retention default | No | Pilot/contract review |

## 4. Open questions for the owner

| ID | Question | Recommended default | Needed by |
|---|---|---|---|
| OQ-1 | Approve ADR-0001 (platform foundation) | Approve | Before code |
| OQ-2 | Approve the 14 proposed prerequisite modules | Approve | Before P1 |
| OQ-3 | Approve funding scenario | B (recommended) | Before P1 |
| OQ-4 | Confirm the pilot customer profile | A-1 | Before P3 |
| OQ-5 | Authorise paid statutory review | Authorise | Before P2 ends |
| OQ-6 | Which deployment profile must v1.0 support first? | Both cloud and single-node on-prem | Before P4 |
| OQ-7 | Pricing and edition packaging | Defer to P12 | Before P12 |
| OQ-8 | Support hours and SLA commitment | Business hours for v1.0 | Before v1.0 |
| OQ-9 | Data residency default region for SaaS | Decide with pilot | Before provisioning |
| OQ-10 | Naming/trademark clearance for "UNIVERSAL ERP" | Commission a search | Before any public material |
