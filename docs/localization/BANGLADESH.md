# UNIVERSAL ERP — Bangladesh Localisation Requirements & Professional Review Gates

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | **Draft — every statutory item below is UNVERIFIED until a named professional signs it off** |
| Pack ID | `bd` (country pack, ADR-0013) |
| Governed by | ADR-0013, ADR-0012, FRS §9 |
| Market | Bangladesh (first localisation) |

> ## Binding rule
> **No statutory rate, threshold, entitlement, form number, filing date or duty value appears in this document, in code, or in a default configuration.** These change through Finance Acts, SROs, circulars and Bangladesh Bank directives, often at short notice. Every value is a **versioned, effective-dated, source-cited configuration row** whose state is `UNVERIFIED` until reviewed and signed by a qualified Bangladeshi professional. Statutory output that depends on an unverified or expired rule is **blocked by the software**, not warned about.
>
> This document specifies **what must exist and how it is governed**, not what the values are. That is the only responsible way to build a statutory product in this market.

---

## 1. Locale and calendar baseline

| Item | Requirement | Value source |
|---|---|---|
| Functional currency | BDT, scale 2 (ADR-0005) | `ref.currency` |
| Currency formatting | `৳ 1,23,456.78` with lakh/crore grouping option | locale config |
| Fiscal year | July–June default; variants supported (calendar year, other start months) for entities that need them | `PA-05` calendar definitions |
| Income year vs assessment year | Separate fields on tax documents; both displayed on assessments | tax rule pack |
| Timezone | `Asia/Dhaka` default per company — **implemented in E20** (ADR-0029): derived from the tenant's region (`bd-dhaka-1` → `Asia/Dhaka`), and every date the product invents is the tenant's business day | tenant region, `app/platform/clock.py` |
| Languages | Bengali (`bn-BD`) and English, equal completeness | `PLT-10` |
| Numerals | Western (default) or Bengali numerals, per user | user preference |
| Dates | Gregorian with Bengali month names in Bengali UI; Bangla date display supported for information | `PLT-10` |
| Paper/print | A4 default; configurable; Bangla typography tested (line height, conjuncts) | print templates |
| Holidays | Government holiday calendar per year, configurable, used by SLA/working-day calculations | `PA-05` calendar data |

**Acceptance:** a Bengali-only user can complete the full purchase-to-pay and order-to-cash cycles, print statutory documents in Bangla, and read every error message in Bangla.

## 2. Chart of accounts and financial reporting

| Requirement | Detail |
|---|---|
| COA template | Bangladesh trading/distribution template with account groups aligned to statutory financial statements; assignable in one action to a new company |
| Statements | BFRS/IFRS-aligned balance sheet, P&L, cash flow, changes in equity, notes, with Bangladesh presentation conventions and a disclosure checklist |
| Statutory audit support | Read-only auditor role, period-scoped; working-paper export; document flow from any balance to source |
| Branch/entity | Multi-branch in one company or separate companies with intercompany; both supported |
| Schedule references | Disclosure/schedule numbering as configuration, not code |

**Review gate:** a practising chartered accountant approves the COA template and the statement mappings (`REV-BD-COA-01`).

## 3. VAT and supplementary duty (NBR)

### 3.1 Functional requirements

| ID | Requirement |
|---|---|
| BD-VAT-01 | Tax codes support standard, reduced, exempt, zero-rated and specific-duty mechanisms, each mapped to a `tax_rule` row with effective dates and source citation. |
| BD-VAT-02 | Tax determination uses the transaction date, not "today", and considers ship-from/ship-to, both parties' registration status, product tax category, value and any exemption certificate. |
| BD-VAT-03 | Input tax recoverability is configurable per tax code and per business scenario, including non-recoverable and partially recoverable cases, with the non-recoverable portion posted to a designated account. |
| BD-VAT-04 | VAT-inclusive pricing is supported with correct back-calculation and no rounding drift (ADR-0005 golden files). |
| BD-VAT-05 | The **Mushak document set** is generated from versioned templates: invoices and challans, returns, withholding certificates, and the other forms in the series — the **enumerated list of form numbers and their layouts is configuration data** in `loc/bd/forms/`, versioned by effective date, never hard-coded. |
| BD-VAT-06 | A VAT return is prepared from the ledger and reconciled to it; an unreconciled difference **blocks export**. The reconciliation report is retained as evidence. |
| BD-VAT-07 | Rebate/refund claims and their status are tracked as documents with approval workflow. |
| BD-VAT-08 | BIN/e-BIN and TIN registers are maintained per party and company, with validity dates and alerts. |
| BD-VAT-09 | e-return/VAT-online submission support is an **adapter** (`PA-14`) that requires an explicit human action per submission and records the response. It is never automated end-to-end. |
| BD-VAT-10 | Every tax rule row displays its citation (act/SRO/rule reference) and verification status in the UI wherever it affects a document, so a user can see *why* an amount is what it is. |

### 3.2 Configuration keys (values deliberately absent)

```
loc/bd/vat/rules.yaml           # per tax code: category, rate_ref, effective_from/to, source_ref
loc/bd/vat/recoverability.yaml  # input tax treatment by scenario
loc/bd/vat/forms/               # form definitions: id, version, effective_from, layout, fields
loc/bd/vat/return_mapping.yaml  # ledger accounts → return lines
loc/bd/vat/thresholds.yaml      # registration/turnover thresholds (UNVERIFIED placeholders, blocked)
```
Each file carries a header: `status: UNVERIFIED`, `reviewed_by: null`, `source: null`. The loader refuses to mark a pack `VERIFIED` if any required row lacks a source or a reviewer.

**Review gate:** `REV-BD-VAT-01` — a VAT practitioner/consultant reviews every rule, every form layout and the return mapping, and signs a review record committed to `docs/localization/reviews/`.

## 4. Income tax and withholding

| ID | Requirement |
|---|---|
| BD-TAX-01 | Corporate income tax is supported as a computation worksheet with entity-type rate cards, surcharge and minimum/turnover-tax handling — all as effective-dated configuration. |
| BD-TAX-02 | Advance tax installments are tracked as liabilities with due dates and challan references. |
| BD-TAX-03 | Withholding (TDS/VDS) is computed on designated payment types (supplier, rent, professional fees, interest, dividend, contractor, import and others as configured), with rate tables by payee status and effective date. |
| BD-TAX-04 | Withholding certificates are generated from templates; challan data is produced in the configured format. |
| BD-TAX-05 | The system provides a certificate register, reconciliation to the withheld liability account, and a report of certificates issued vs deposited. |
| BD-TAX-06 | Assessment and appeal tracking: notices, responses, hearings, outcomes, with document attachments and deadlines. |
| BD-TAX-07 | e-TIN and e-return integration is an adapter with human-triggered submission. |
| BD-TAX-08 | No assumption that a payment is subject to a particular rate; if no rule matches the payee status, the payment is **held** with a typed error rather than defaulted. |

**Review gate:** `REV-BD-TAX-01` — a tax consultant reviews rate tables, payee-status logic, certificate formats and the assessment workflow.

## 5. Import and export

| ID | Requirement |
|---|---|
| BD-IMP-01 | Registrations (IRC/ERC, LCAF) are tracked with expiry alerts. |
| BD-IMP-02 | HS code master with 8/10-digit support; duty/tax computation driven entirely by country-pack rules keyed by HS code and effective date. No tariff value is ever embedded in code. |
| BD-IMP-03 | Bill of Entry capture including assessment values, and reconciliation of assessed vs landed cost. |
| BD-IMP-04 | AIT (advance income tax) and ATV (advance trade VAT) at import are captured as prepaid tax with a release/utilisation schedule, and reconciled to the tax accounts. |
| BD-IMP-05 | Bonded warehouse (in-bond/UT bond) utilisation and reconciliation: entries, ex-bondings, balance by bond, and a period reconciliation report. |
| BD-IMP-06 | Duty drawback claims are tracked with eligibility basis and status. |
| BD-IMP-07 | C&F/CHA charges, freight and insurance allocate to landed cost by a configured driver (`INV-09`). |
| BD-EXP-01 | Export documentation: commercial invoice, packing list, bill of lading/AWB, certificate of origin, inspection certificate, insurance — generated from templates and linked in the document flow. |
| BD-EXP-02 | EXP form and ERQ/encashment certificate tracking, back-to-back and UPAS LC management. |
| BD-EXP-03 | Export realisation and overdue (bill realisation) tracking with aging and Bangladesh Bank reporting support where applicable. |
| BD-EXP-04 | Export incentive/cash-assistance claims tracked as documents with approval and status. |

**Review gate:** `REV-BD-CUS-01` — a licensed customs broker/import-export professional reviews HS handling, BoE workflow, bond reconciliation and export documentation.

## 6. Banking and payments

| ID | Requirement |
|---|---|
| BD-BNK-01 | BEFTN, NPSB and RTGS payment files are generated from bank-specific templates with a validation step (account format, amount limits, batch totals) before release. |
| BD-BNK-02 | Statement import and reconciliation: CSV mappings plus structured formats (MT940/CAMT.053) where the bank provides them. |
| BD-BNK-03 | Mobile financial services (bKash, Nagad, Rocket and others as configured) reconciliation via statement import: merchant settlement, charges, timing differences. |
| BD-BNK-04 | Cheque and PDC management with MICR/cheque printing, the full PDC lifecycle, bounce handling and re-presentation (FRS FR-FIN-012). |
| BD-BNK-05 | Bank guarantee, LC margin and facility tracking, with expiry and margin-utilisation alerts. |
| BD-BNK-06 | Payment release requires dual control and is never available to an AI actor (ADR-0008). |

**Review gate:** `REV-BD-BNK-01` — a treasury/banking professional verifies file formats against at least two banks' current specifications before enabling file generation for a customer.

## 7. Payroll and labour (delivered in P6, but specified now)

Everything is configuration, effective-dated, and verified before enablement. Categories that must exist: working hours and spread-over; weekly holiday; overtime multiplier and caps; festival bonus (count, basis, pro-rating, eligibility); leave categories and encashment; maternity entitlement; provident fund (contribution, interest, withdrawal, settlement); gratuity (eligibility and computation basis); WPPF computation with thresholds; minimum wage by grade/industry; payroll income-tax slabs by fiscal year with investment/zakat-related rebate handling; final settlement; statutory registers and returns; DIFE/inspection readiness documents.

**Review gate:** `REV-BD-LAB-01` — a labour-law practitioner reviews every rule, and a payroll practitioner validates recomputation against independently prepared payroll for three sample employees (one monthly, one piece-rate, one leaver).

**Explicit non-goal:** the product does not advise on labour law. It computes what the configured, verified rules say and shows the citation.

## 8. Company, regulatory and sector

| ID | Requirement |
|---|---|
| BD-REG-01 | Regulatory register per company: trade licence, RJSC filings and annual returns, TIN/BIN, fire licence, environment clearance (DoE), BIDA/BEPZA/BSCIC registrations, BSTI where applicable, sector licences — with issue/expiry dates, renewal tasks and alerts. |
| BD-REG-02 | Public procurement (e-GP/CPTU) support for suppliers and contractors: tender documents, bid security, performance security tracking, and procurement-entity reporting. |
| BD-REG-03 | Compliance calendar with owners and escalation (`EPM-12`). |

**Review gate:** `REV-BD-REG-01` — a corporate-compliance professional validates the register contents and renewal logic.

## 9. Professional review gates (the governance mechanism)

A statutory feature is enabled only when its gate is **CLOSED with evidence**. Each gate produces a committed review record containing: reviewer name and qualification, date, scope reviewed, artefacts reviewed (file versions + hashes), findings, corrections required, and a signed statement.

| Gate | Scope | Required reviewer | Blocks |
|---|---|---|---|
| `REV-BD-COA-01` | COA template, statement mapping, disclosure checklist | Practising CA | Financial statement output for BD companies |
| `REV-BD-VAT-01` | Tax rules, form layouts, return mapping | VAT practitioner | Mushak documents, VAT return export |
| `REV-BD-TAX-01` | Income tax, withholding tables, certificates | Tax consultant | Withholding certificates, tax worksheets |
| `REV-BD-CUS-01` | HS/duty handling, BoE, bonds, export docs | Customs broker | Import/export document generation |
| `REV-BD-BNK-01` | Payment file formats, reconciliation | Treasury/banking professional | Payment file release |
| `REV-BD-LAB-01` | Payroll/labour rules | Labour lawyer + payroll practitioner | Payroll run for BD employees |
| `REV-BD-REG-01` | Regulatory register | Compliance professional | Compliance calendar for BD entities |

**Software enforcement, not process enforcement:**
- Every rule row has `verified_by`, `verified_on`, `source_ref`, `status`.
- The statutory report/export service computes the rule set it needs and refuses to run if any is not `VERIFIED` and currently effective, listing exactly what is missing — this is demonstrated by an automated test (`FR-BD-009`).
- Annual re-verification is mandatory: a rule with `verified_on` older than the configured re-verification window becomes `EXPIRED` and blocks output until re-reviewed. This is how a Finance Act change is caught rather than discovered by a customer's auditor.
- Every gate record is stored in `docs/localization/reviews/` and linked from the pack version manifest.

## 10. Official source register (to be verified, not assumed)

Rules must cite a primary source. The pack's `source_ref` values refer to documents obtained from, among others: the National Board of Revenue (acts, rules, SROs, circulars, VAT and income-tax guidance), Bangladesh Bank (payment-system and foreign-exchange circulars), the Registrar of Joint Stock Companies and Firms, the Department of Inspection for Factories and Establishments, the Department of Environment, BIDA/BEPZA/BSCIC, BSTI, and the Central Procurement Technical Unit.

**Process:** a source document is downloaded, hashed, stored in `docs/localization/sources/bd/<year>/`, and referenced by its hash in the rule row. A rule without a retrievable, hashed source cannot be marked `VERIFIED`. This is what makes an audit defence possible years later.

## 11. What the pack must never do

1. Embed a rate, threshold, form number or entitlement in code (CI check greps for numeric literals in `localization/` code paths).
2. Apply "today's" rules to a backdated document.
3. Default an unknown tax treatment to zero or to a standard rate.
4. Submit anything to a government system without a named human approving that specific submission.
5. Claim compliance in marketing until the corresponding gates are closed — the product's own UI shows the pack's verification state per rule.

## 12. Delivery plan and effort

| Deliverable | Phase | Estimate (person-weeks) | Depends on |
|---|---|---:|---|
| Locale baseline (BDT, fiscal year, Bangla UI, numerals, print) | P1–P2 | 3 | `PLT-10` i18n, `PA-05` |
| COA template + statement mapping | P2 | 3 | `FIN-01`, `FIN-32` |
| VAT rule engine integration + form templates + return reconciliation | P2/P3 | 6 | `FIN-17`, `PA-07`, `PA-13` |
| Withholding tax + certificates + challan data | P3 | 3 | `FIN-18` |
| PDC/cheque lifecycle + MICR printing | P3 | 3 | `FIN-13` |
| Bank statement/reconciliation + payment file adapters | P3 | 4 | `FIN-11`, `PRC-11` |
| Import/export, customs, bonds, AIT/ATV | P9 | 8 | `INV-19/20`, `FIN-12` |
| Payroll/labour pack | P8 (with P6) | 8 | `HCM-09` |
| Regulatory register + compliance calendar | P8 | 2 | `EPM-12` |
| **Professional review cycles** (7 gates, 2 rounds each) | P2–P9 | 6 (professional time, paid) | pack content |
| **Total build** | | **~40 person-weeks** + paid review | |

**Cost note:** professional review is budgeted at 6 working days per gate per round, 7 gates, 2 rounds ≈ 84 professional days. This is a real operating cost, not an overhead to be absorbed — see `docs/plan/BUDGET.md`.

## 13. Open questions for the reviewer

| # | Question | Default if unanswered |
|---|---|---|
| BQ-1 | Which Mushak forms are currently in force, and which are being retired? | Ship the enumerated set as `UNVERIFIED` config; enable nothing until reviewed |
| BQ-2 | Does the pilot customer's business require input-VAT apportionment (partly exempt)? | Not enabled |
| BQ-3 | Is e-invoicing/e-return mandatory or optional for the pilot segment? | Adapter built, disabled |
| BQ-4 | Which bank(s) will the pilot use for payment files, and what are their current specs? | Generic CSV; no bank file enabled |
| BQ-5 | Does the pilot operate a bonded warehouse or UT bond? | Bonds not enabled |
| BQ-6 | Which payroll components apply to the pilot's staff categories? | Payroll not enabled until reviewed |
