# Module Catalogue Validation — Findings and Resolutions

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Findings submitted for owner decision |
| Deliverable | Phase 0 item 2 — "Validate the 187-module catalogue and module dependencies" |
| Machine-checked inputs | `catalogue/modules.json`, `tools/validate_catalogue.py`, `docs/generated/MODULE_DEPENDENCY_MATRIX.md` |
| Evidence | `evidence/phase0/catalogue_validation.txt`, `evidence/phase0/catalogue_tests.txt` |
| Rule followed | **No module was deleted, renamed or redefined.** Gaps are recorded as *proposals* requiring owner approval. |

---

## 1. What was actually verified (not asserted)

The catalogue was compiled into a machine-readable form (187 modules, 414 baseline dependency edges (+68 to proposed prerequisites)) and checked by a program, with 27 unit tests — 16 asserting the real catalogue's properties and 11 *negative* tests proving the validator detects cycles, duplicates, unknown references, upward dependencies and side-layer leakage.

```
baseline modules      : 187
proposed prerequisites: 14
industry packs        : 20
dependency edges      : 417 (+68 to proposed prerequisites)
DAG depth             : 14
cycles                : 0
ERRORS   : 0
WARNINGS : 69   (68 = dependency on a proposed prerequisite; 1 = genuine duplicate name)
RESULT: PASS (0 errors)
```

Two defects were found **by the tool** during construction and fixed before approval, which is the point of building it:

| Found | Detail | Resolution |
|---|---|---|
| Cycle 1 | `CRM-17 Marketing Automation → DGT-05 Email Marketing → CRM-17` | Direction corrected: email marketing is a channel *of* marketing automation (`DGT-05 → CRM-17`) |
| 4 scheduling contradictions (W102) | e.g. `INV-08` (P4) depended on `FIN-23` (P5) | Dependencies corrected and re-validated; results documented in §5 |

## 2. Counting the "187 modules" — reconciliation

The specification describes a 187-module product. The count reconciles exactly, but only if three distinct things are separated:

| Bucket | Count | Evidence |
|---|---:|---|
| Numbered functional modules (Part III §§1–11) | 186 | #1–#186 |
| Additional first-class module (#187 R&D Project Management) | 1 | Part III §15 |
| **Functional modules total** | **187** | `modules.json.counts.baseline_functional_modules` |
| Industry packs (Part III §12, unnumbered) | 20 | `modules.json.industry_packs` |
| *Not counted* | — | Industry packs are configuration overlays, not modules |

**Consequence:** "the 187-module vision" = 187 functional modules **+ 20 industry packs**. Any roadmap, contract or marketing statement that equates 187 with "everything" understates the work by the pack effort (~340 pw). This is finding **CAT-COUNT-01** and requires no change to the specification — only to how we describe it.

## 3. Duplicates and overlaps

| ID | Finding | Recommendation |
|---|---|---|
| **CAT-DUP-01** | **#82 "Marketing Automation" and #154 "Marketing Automation" are the same module name.** | Keep one module (`CRM-17`); treat #154 (`DGT-07`) as a **deprecated alias** pointing to `CRM-17`. Do not delete the number (traceability) — mark it `DEPRECATED` in the status register once the owner approves. |
| CAT-OVL-01 | #77 Customer Service vs #78 Helpdesk | Genuine split: CRM case (customer relationship) vs ticket queue (ITSM-lite). Keep both; Helpdesk depends on Customer Service. |
| CAT-OVL-02 | #70 Pricing & Discount Engine vs the specification's "pricing engine" (§10.5) | Same thing; the catalogue item *is* the engine. No action. |
| CAT-OVL-03 | #12 Document Management vs #159 Knowledge Base | Different: DMS stores files; KB stores published articles. Keep. |
| CAT-OVL-04 | #9 Organization Administration vs #134 Organization & Position Management | Different: legal-entity hierarchy vs HR reporting lines. Keep; HR depends on org. |
| CAT-OVL-05 | #31 Cheque & PDC vs #27 Cash / #28 Bank | PDC is a distinct lifecycle, not a bank-account feature. Keep. |
| CAT-OVL-06 | #64 Spend Analytics, #147 HR Analytics, #115 OEE | Module-local analytics that will use the shared semantic layer. Keep, but they must not each build their own metrics store (architecture rule). |
| CAT-OVL-07 | #8 Licensing & Entitlements vs the needed **SaaS billing/metering** | Not a duplicate — a **gap** (see CAT-GAP-011). |

## 4. Missing prerequisites (the substantive finding)

**68 dependency edges from 44 baseline modules point at capabilities that the 187 catalogue does not enumerate as modules.** They are assumed by the specification (Part VI Tier 1–2) but absent from Part III. Fourteen are material enough to be named and given IDs. **They are recorded as proposals (`PA-01..PA-14`), excluded from the 187, and marked `PROPOSED_AWAITING_OWNER_APPROVAL`.**

| ID | Missing prerequisite | Blocks | Why the catalogue does not cover it |
|---|---|---|---|
| CAT-GAP-001 | Product & Catalogue Master Data | 40+ modules | "Master Data Governance" (#18) governs; it does not hold the item master |
| CAT-GAP-002 | Currency & Exchange Rate Management | every finance module | Named as an engine in §10, never as a module |
| CAT-GAP-003 | Unit-of-Measure & Conversion Engine | inventory, sales, purchase | Same |
| CAT-GAP-004 | Analytic Dimensions & Cost Object Framework | accounting, projects, R&D | The specification demands dimensions; no module owns them |
| CAT-GAP-005 | Fiscal Calendar & Posting Periods | all posting | Financial Close (#46) is the process, not the calendar |
| CAT-GAP-006 | Approval Authority Matrix (DOA) | all approvals | Listed in the source Tier-1 catalogue, lost in the 187 |
| CAT-GAP-007 | Reporting & Document Output Engine | every print/export | #176 is BI; nothing owns statutory document rendering |
| CAT-GAP-008 | Allocation & Distribution Engine | cost accounting, projects | Named in §10, never as a module |
| CAT-GAP-009 | Data Quality & Validation Rule Engine | all data entry | Named in §10, never as a module |
| CAT-GAP-010 | Party Master (customers/suppliers/contacts/banks) | AR, AP, CRM, procurement | Each module assumes a party master that no module owns |
| CAT-GAP-011 | SaaS Metering, Billing & Subscription Management | our own commercial model | #8 enforces entitlements; nothing bills or meters |
| CAT-GAP-012 | Tenant Operations Console & Migration Wave Runner | cloud operations | #16 observes; #1 provisions; nothing manages waves/version skew |
| CAT-GAP-013 | Country Pack Framework & Localization Registry | all statutory work | #11 is translation only |
| CAT-GAP-014 | Statutory Filing & E-Invoicing Gateway | BD VAT/tax filing | Implied by localisation, not specified as a governed surface |

**Why this is presented as a proposal and not applied unilaterally:** adding fourteen modules changes the product baseline and the price of v1.0. The owner must approve. The engineering consequence of *not* approving them is that the first phase cannot be built as specified — they are prerequisites, not enhancements.

## 5. Sequencing findings (contradictions the validator found)

| Finding | Problem | Correction applied |
|---|---|---|
| SEQ-01 | Marketing automation ↔ email marketing cycle | Dependency direction fixed |
| SEQ-02 | Inventory valuation (P4) required product costing (P5) | Valuation ships FIFO/weighted-average/specific in P4; **standard cost** is enabled when product costing lands in P5. Documented as a phased capability rather than a hidden dependency |
| SEQ-03 | MES (P5) depended on HR attendance (P6) | Shop-floor clocking is internal to MES; HR integration arrives later |
| SEQ-04 | Strategic sourcing (P9) depended on spend analytics (P11) | Strategic sourcing moved to P11 |
| SEQ-05 | Social channel (P9) depended on marketing automation (P11) | Moved to P11 |
| SEQ-06 | Project billing/profitability editions were lower than their dependencies | Editions raised to `biz` where revenue recognition is required |

## 6. Structural findings

| ID | Finding | Consequence | Action |
|---|---|---|---|
| CAT-STR-01 | The 187 catalogue is **functional**, but the specification's 14 cross-cutting engines are architectural. They are realised inside modules rather than as catalogue entries. | A developer could look for a "posting engine module" and not find one | Binding table published in `ARCHITECTURE.md` §5 mapping all 14 engines to owning modules |
| CAT-STR-02 | Dependency depth is 14, and the critical path runs through the accounting core: `PLT-01 → PLT-02 → PLT-04 → ORG-01 → FIN-01 → FIN-02 → FIN-03 → FIN-05 → FIN-14 → CRM-07 → CRM-08 → INV-14 → INV-16 → INV-18` | No amount of staffing shortens this chain materially; the plan is dependency-bound, not headcount-bound | Reflected in the roadmap (14 months, not 9) |
| CAT-STR-03 | `INV-01` (22 dependents), `FIN-02` (21), `PLT-16` (19), `HCM-01` (15), `ORG-01` (13) are the highest-fan-in modules | Their APIs must be frozen early and versioned carefully; a change there ripples everywhere | These modules require architecture review for any contract change |
| CAT-STR-04 | 54 modules are priority 1 (first release), 52 priority 2, 81 priority 3 | A 54-module first release is large but justified because the platform and finance core are indivisible | v1.0 = 70 modules scheduled in P1–P4 |
| CAT-STR-05 | 140 of 187 modules are tier 3 (operational), 13 tier 2 (engines), 4 tier 1 (master data) | The architecture is dominated by operational breadth, which is why the document layer (ADR-0012) matters economically | Long-tail modules are generated, not hand-built |
| CAT-STR-06 | The specification's own Tier-1 list (Part VI §2) contains 8 modules; the 187 catalogue contains 2 of them | The catalogue lost master-data modules in consolidation | Covered by CAT-GAP-001/002/003/004/006/010 |

## 7. First vertical slice — definition and walkthrough

Reference customer: a Bangladesh trading/distribution business with service operations (assumption A-1, to be confirmed by the pilot).

**In scope for v1.0:** organisation and users; master data; procurement (PR→PO→GRN→bill→payment); sales (lead→quotation→order→delivery→invoice→receipt); inventory (perpetual ledger, valuation, counts); cash/bank/PDC/reconciliation; tax from the verified pack; GL and statements; period close; R&D dimension; audit and workflow; cloud and single-node on-premise deployment.

**Out of scope, stated plainly:** manufacturing, MRP, payroll, fixed-asset registers, project billing, consolidation, industry packs, e-commerce, POS, mobile, AI assistants, import/export documentation, bonds.

**The 14-step acceptance journey** — from tenant creation to a demonstrated rejection and duplicate-prevention case — is specified with per-step assertions in `docs/qa/TEST_STRATEGY.md` §5. It is the gate for milestones M4 and M5.

## 8. Actions arising

| # | Action | Owner | Needed by |
|---|---|---|---|
| 1 | Approve the 14 proposed prerequisite modules (or reject with an alternative) | Product Owner | Before P1 |
| 2 | Approve `DGT-07` as a deprecated alias of `CRM-17` | Product Owner | Before P3 |
| 3 | Accept the phased valuation capability (standard cost in P5) | Product Owner + accountant | Before P4 |
| 4 | Freeze APIs of `INV-01`, `FIN-02`, `PLT-16`, `HCM-01`, `ORG-01` once implemented | CTO | During P2 |
| 5 | Confirm pilot customer profile | Product Owner | Before P3 |
| 6 | Re-run the validator on every catalogue change in CI | Engineering | P1 |

## 9. What validation does *not* prove

The catalogue being internally consistent does not mean the modules are well specified at feature level, nor that the effort estimates are right. Feature-level specification happens per-module at epic kickoff (FRS + module card). Effort is re-baselined at each gate. The validator proves structure, not truth about the market.
