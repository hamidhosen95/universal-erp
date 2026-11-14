# Dependency Graph (generated)

> **GENERATED FILE — do not edit by hand.** Rendered by GitHub, VS Code or any Mermaid viewer.
> Node shape: rectangle = delivered module, dashed = proposed prerequisite.

## Tier 0 — Platform

```mermaid
graph LR
  PLT_01["PLT-01<br/>Tenant Provisioning & Lifecycle"]
  PLT_02["PLT-02<br/>Identity & Access Management"]
  PLT_03["PLT-03<br/>SSO / MFA / SCIM"]
  PLT_04["PLT-04<br/>Authorization (RBAC/ABAC)"]
  PLT_05["PLT-05<br/>Audit & Event Log"]
  PLT_06["PLT-06<br/>Configuration & Feature Flags"]
  PLT_07["PLT-07<br/>Module Registry & Dependency Manag"]
  PLT_09["PLT-09<br/>Numbering & Document Identity"]
  PLT_10["PLT-10<br/>Localization & Translation"]
  PLT_11["PLT-11<br/>Document Management"]
  PLT_12["PLT-12<br/>Notification Management"]
  PLT_13["PLT-13<br/>Job Scheduling"]
  PLT_14["PLT-14<br/>Search"]
  PLT_15["PLT-15<br/>Observability & Operations Console"]
  PLT_01 --> PLT_02
  PLT_02 --> PLT_03
  PLT_02 --> PLT_04
  PLT_01 --> PLT_05
  PLT_02 --> PLT_05
  PLT_01 --> PLT_06
  PLT_06 --> PLT_07
  PLT_01 --> PLT_09
  PLT_01 --> PLT_10
  PLT_01 --> PLT_11
  PLT_05 --> PLT_11
  PLT_01 --> PLT_12
  PLT_10 --> PLT_12
  PLT_01 --> PLT_13
  PLT_01 --> PLT_14
  PLT_11 --> PLT_14
```

## Tier 1 — Master data

```mermaid
graph LR
  ORG_01["ORG-01<br/>Organization Administration"]
  FIN_01["FIN-01<br/>Chart of Accounts"]
  INT_01["INT-01<br/>API & Integration Management"]
  INT_02["INT-02<br/>Data Migration Workbench"]
  PLT_01(["PLT-01"]) --> ORG_01
  PLT_04(["PLT-04"]) --> ORG_01
  PLT_05(["PLT-05"]) --> ORG_01
  ORG_01 --> FIN_01
  PA_02 -.-> FIN_01
  PLT_01(["PLT-01"]) --> INT_01
  PLT_04(["PLT-04"]) --> INT_01
  PLT_05(["PLT-05"]) --> INT_01
  PLT_01(["PLT-01"]) --> INT_02
  PLT_06(["PLT-06"]) --> INT_02
  ORG_01 --> INT_02
```

## Tier 2 — Core engines

```mermaid
graph LR
  PLT_16["PLT-16<br/>Workflow & Approval Engine"]
  ORG_02["ORG-02<br/>Master Data Governance"]
  FIN_02["FIN-02<br/>General Ledger & Posting Engine"]
  FIN_17["FIN-17<br/>Tax Management & Determination"]
  FIN_22["FIN-22<br/>Cost Accounting"]
  FIN_23["FIN-23<br/>Product Costing"]
  FIN_24["FIN-24<br/>Profitability Analysis"]
  FIN_25["FIN-25<br/>Budgeting & Commitment Control"]
  FIN_27["FIN-27<br/>Revenue Recognition"]
  FIN_29["FIN-29<br/>Intercompany Accounting"]
  FIN_30["FIN-30<br/>Financial Consolidation"]
  FIN_31["FIN-31<br/>Accounting Hub"]
  CRM_05["CRM-05<br/>Pricing & Discount Engine"]
  PLT_01(["PLT-01"]) --> PLT_16
  PLT_04(["PLT-04"]) --> PLT_16
  ORG_01(["ORG-01"]) --> PLT_16
  ORG_01(["ORG-01"]) --> ORG_02
  PLT_16 --> ORG_02
  FIN_01(["FIN-01"]) --> FIN_02
  PA_02 -.-> FIN_02
  PA_04 -.-> FIN_02
  PA_05 -.-> FIN_02
  PLT_05(["PLT-05"]) --> FIN_02
  FIN_02 --> FIN_17
  PA_02 -.-> FIN_17
  PA_01 -.-> FIN_17
  PA_13 -.-> FIN_17
  FIN_02 --> FIN_22
  PA_04 -.-> FIN_22
  FIN_22 --> FIN_23
  PA_01 -.-> FIN_23
  PA_08 -.-> FIN_23
  FIN_22 --> FIN_24
  PA_04 -.-> FIN_24
  FIN_02 --> FIN_25
  PA_04 -.-> FIN_25
  PA_06 -.-> FIN_25
  FIN_02 --> FIN_27
  PA_04 -.-> FIN_27
  PA_05 -.-> FIN_27
  FIN_02 --> FIN_29
  ORG_01(["ORG-01"]) --> FIN_29
  FIN_29 --> FIN_30
  FIN_02 --> FIN_30
  PA_02 -.-> FIN_30
  FIN_02 --> FIN_31
  INT_01(["INT-01"]) --> FIN_31
  PA_01 -.-> CRM_05
  PA_02 -.-> CRM_05
  PA_10 -.-> CRM_05
  PLT_16 --> CRM_05
```

## Tier 3 — Operational

```mermaid
graph LR
  FIN_03["FIN-03<br/>Journal & Voucher Management"]
  FIN_04["FIN-04<br/>Accounts Payable"]
  FIN_05["FIN-05<br/>Accounts Receivable"]
  FIN_06["FIN-06<br/>Sales Invoicing"]
  FIN_07["FIN-07<br/>Purchase Bills"]
  FIN_08["FIN-08<br/>Expense Management"]
  FIN_09["FIN-09<br/>Cash Management"]
  FIN_10["FIN-10<br/>Bank Management"]
  FIN_11["FIN-11<br/>Bank Reconciliation"]
  FIN_12["FIN-12<br/>Treasury"]
  FIN_13["FIN-13<br/>Cheque & PDC Management"]
  FIN_14["FIN-14<br/>Credit Management"]
  FIN_15["FIN-15<br/>Collections Management"]
  FIN_16["FIN-16<br/>Dispute Management"]
  FIN_18["FIN-18<br/>Withholding Tax"]
  FIN_19["FIN-19<br/>Fixed Asset Accounting"]
  FIN_20["FIN-20<br/>Depreciation Management"]
  FIN_21["FIN-21<br/>Lease Accounting"]
  FIN_26["FIN-26<br/>Forecasting & FP&A"]
  FIN_28["FIN-28<br/>Financial Close"]
  FIN_32["FIN-32<br/>Financial Reporting"]
  FIN_33["FIN-33<br/>Accountant Collaboration"]
  FIN_34["FIN-34<br/>Audit Schedules & Confirmations"]
  PRC_01["PRC-01<br/>Purchase Requisition"]
  PRC_02["PRC-02<br/>RFQ & Tendering"]
  PRC_03["PRC-03<br/>Strategic Sourcing"]
  PRC_04["PRC-04<br/>Supplier Onboarding"]
  PRC_05["PRC-05<br/>Supplier Portal"]
  PRC_06["PRC-06<br/>Purchase Order"]
  PRC_07["PRC-07<br/>Goods Receipt"]
  PRC_08["PRC-08<br/>Supplier Quality"]
  PRC_09["PRC-09<br/>Supplier Contract Management"]
  PRC_10["PRC-10<br/>Invoice Matching"]
  PRC_11["PRC-11<br/>Payment Scheduling"]
  PRC_12["PRC-12<br/>Spend Analytics"]
  PRC_13["PRC-13<br/>Services Procurement"]
  CRM_01["CRM-01<br/>CRM (Customer Relationship Managem"]
  CRM_02["CRM-02<br/>Lead Management"]
  CRM_03["CRM-03<br/>Opportunity Management"]
  CRM_04["CRM-04<br/>Quotation & Estimation"]
  CRM_06["CRM-06<br/>Configure-Price-Quote"]
  CRM_07["CRM-07<br/>Sales Order Management"]
  CRM_08["CRM-08<br/>Delivery & Fulfilment"]
  CRM_09["CRM-09<br/>Subscription Billing"]
  CRM_10["CRM-10<br/>Customer Portal"]
  CRM_11["CRM-11<br/>Customer Statements & Dunning"]
  CRM_12["CRM-12<br/>Customer Service"]
  CRM_13["CRM-13<br/>Helpdesk"]
  CRM_14["CRM-14<br/>Field Service"]
  CRM_15["CRM-15<br/>Warranty & Returns"]
  CRM_16["CRM-16<br/>Loyalty & Customer Success"]
  CRM_17["CRM-17<br/>Marketing Automation"]
  INV_01["INV-01<br/>Inventory Ledger"]
  INV_02["INV-02<br/>Multi-Warehouse Management"]
  INV_03["INV-03<br/>Advanced Warehouse Management"]
  INV_04["INV-04<br/>Barcode & RFID"]
  INV_05["INV-05<br/>Batch & Serial Tracking"]
  INV_06["INV-06<br/>Expiry & Shelf-Life Control"]
  INV_07["INV-07<br/>Stock Count & Adjustment"]
  INV_08["INV-08<br/>Inventory Valuation"]
  INV_09["INV-09<br/>Landed Cost"]
  INV_10["INV-10<br/>Demand Planning"]
  INV_11["INV-11<br/>Supply Planning"]
  INV_12["INV-12<br/>Sales & Operations Planning"]
  INV_13["INV-13<br/>Material Requirements Planning"]
  INV_14["INV-14<br/>Transportation Management"]
  INV_15["INV-15<br/>Logistics & Freight"]
  INV_16["INV-16<br/>Distribution Management"]
  INV_17["INV-17<br/>Returns Management"]
  INV_18["INV-18<br/>3PL Operations"]
  INV_19["INV-19<br/>Import/Export Operations"]
  INV_20["INV-20<br/>Customs & HS Classification"]
  MFG_01["MFG-01<br/>Bill of Materials"]
  MFG_02["MFG-02<br/>Routing & Work Centres"]
  MFG_03["MFG-03<br/>Production Planning"]
  MFG_04["MFG-04<br/>Production Scheduling"]
  MFG_05["MFG-05<br/>Production Orders"]
  MFG_06["MFG-06<br/>Manufacturing Execution"]
  MFG_07["MFG-07<br/>Subcontracting"]
  MFG_08["MFG-08<br/>WIP Management"]
  MFG_09["MFG-09<br/>Production Costing & Variance"]
  MFG_10["MFG-10<br/>Quality Management"]
  MFG_11["MFG-11<br/>Inspection Management"]
  MFG_12["MFG-12<br/>Non-Conformance & CAPA"]
  MFG_13["MFG-13<br/>OEE & Shop-Floor Analytics"]
  AST_01["AST-01<br/>Maintenance Management"]
  AST_02["AST-02<br/>Plant & Equipment Management"]
  MFG_14["MFG-14<br/>Engineering Change Management"]
  MFG_15["MFG-15<br/>Product Lifecycle Management"]
  MFG_16["MFG-16<br/>Environment, Health & Safety"]
  PRJ_01["PRJ-01<br/>Project Management"]
  PRJ_02["PRJ-02<br/>Project Portfolio Management"]
  PRJ_03["PRJ-03<br/>WBS & Milestone Management"]
  PRJ_04["PRJ-04<br/>Project Budgeting"]
  PRJ_05["PRJ-05<br/>Resource Planning"]
  PRJ_06["PRJ-06<br/>Timesheets"]
  PRJ_07["PRJ-07<br/>Project Expense Management"]
  PRJ_08["PRJ-08<br/>Project Costing"]
  PRJ_09["PRJ-09<br/>Project Billing"]
  PRJ_10["PRJ-10<br/>Project Profitability"]
  PRJ_11["PRJ-11<br/>Contract Management"]
  PRJ_12["PRJ-12<br/>Professional Services Automation"]
  HCM_01["HCM-01<br/>Employee Management"]
  HCM_02["HCM-02<br/>Organization & Position Management"]
  HCM_03["HCM-03<br/>Recruitment"]
  HCM_04["HCM-04<br/>Onboarding"]
  HCM_05["HCM-05<br/>Employee Self-Service"]
  HCM_06["HCM-06<br/>Attendance"]
  HCM_07["HCM-07<br/>Leave"]
  HCM_08["HCM-08<br/>Shift & Roster"]
  HCM_09["HCM-09<br/>Payroll"]
  HCM_10["HCM-10<br/>Compensation & Benefits"]
  HCM_11["HCM-11<br/>Performance Appraisal"]
  HCM_12["HCM-12<br/>Learning Management"]
  HCM_13["HCM-13<br/>Talent Management"]
  HCM_14["HCM-14<br/>Workforce Planning"]
  HCM_15["HCM-15<br/>HR Analytics"]
  DGT_01["DGT-01<br/>Website Builder"]
  DGT_02["DGT-02<br/>E-commerce"]
  DGT_03["DGT-03<br/>Point of Sale"]
  DGT_04["DGT-04<br/>Marketplace Integration"]
  DGT_05["DGT-05<br/>Email Marketing"]
  DGT_06["DGT-06<br/>SMS & Messaging"]
  DGT_07["DGT-07<br/>Marketing Automation (duplicate of"]
  DGT_08["DGT-08<br/>Events"]
  DGT_09["DGT-09<br/>Appointments"]
  DGT_10["DGT-10<br/>Surveys"]
  DGT_11["DGT-11<br/>eLearning"]
  DGT_12["DGT-12<br/>Knowledge Base"]
  DGT_13["DGT-13<br/>Social Channel Integration"]
  EPM_04["EPM-04<br/>Enterprise Risk Management"]
  EPM_05["EPM-05<br/>Governance & Compliance"]
  EPM_06["EPM-06<br/>Internal Audit"]
  EPM_07["EPM-07<br/>Internal Controls & SoD"]
  EPM_08["EPM-08<br/>Policy Management"]
  EPM_09["EPM-09<br/>Legal & Case Management"]
  EPM_10["EPM-10<br/>Data Privacy Management"]
  EPM_11["EPM-11<br/>ESG & Carbon Accounting"]
  EPM_12["EPM-12<br/>Regulatory Calendar & Compliance T"]
  ENG_01["ENG-01<br/>R&D Project Management & Product D"]
  FIN_02(["FIN-02"]) --> FIN_03
  PLT_16(["PLT-16"]) --> FIN_03
  FIN_02(["FIN-02"]) --> FIN_04
  FIN_03 --> FIN_04
  PA_10 -.-> FIN_04
  FIN_02(["FIN-02"]) --> FIN_05
  FIN_03 --> FIN_05
  PA_10 -.-> FIN_05
  FIN_05 --> FIN_06
  FIN_17(["FIN-17"]) --> FIN_06
  CRM_07 --> FIN_06
  PA_07 -.-> FIN_06
  FIN_04 --> FIN_07
  PRC_07 --> FIN_07
  PRC_10 --> FIN_07
  FIN_04 --> FIN_08
  PA_10 -.-> FIN_08
  PLT_16(["PLT-16"]) --> FIN_08
  FIN_02(["FIN-02"]) --> FIN_09
  PA_02 -.-> FIN_09
  FIN_09 --> FIN_10
  PA_10 -.-> FIN_10
  FIN_10 --> FIN_11
  PA_07 -.-> FIN_11
  FIN_10 --> FIN_12
  FIN_11 --> FIN_12
  PA_02 -.-> FIN_12
  FIN_10 --> FIN_13
  PA_07 -.-> FIN_13
  FIN_05 --> FIN_14
  PA_10 -.-> FIN_14
  FIN_05 --> FIN_15
  FIN_14 --> FIN_15
  PLT_12(["PLT-12"]) --> FIN_15
  FIN_05 --> FIN_16
  PLT_16(["PLT-16"]) --> FIN_16
  FIN_17(["FIN-17"]) --> FIN_18
  FIN_04 --> FIN_18
  FIN_02(["FIN-02"]) --> FIN_19
  PRC_06 --> FIN_19
  FIN_17(["FIN-17"]) --> FIN_19
  FIN_19 --> FIN_20
  PA_05 -.-> FIN_20
  FIN_19 --> FIN_21
  FIN_02(["FIN-02"]) --> FIN_21
  FIN_25(["FIN-25"]) --> FIN_26
  FIN_32 --> FIN_26
  FIN_02(["FIN-02"]) --> FIN_28
  PA_05 -.-> FIN_28
  FIN_03 --> FIN_28
  FIN_02(["FIN-02"]) --> FIN_32
  PA_07 -.-> FIN_32
  FIN_01(["FIN-01"]) --> FIN_32
  FIN_02(["FIN-02"]) --> FIN_33
  PLT_11(["PLT-11"]) --> FIN_33
  PLT_16(["PLT-16"]) --> FIN_33
  FIN_32 --> FIN_34
  FIN_05 --> FIN_34
  FIN_04 --> FIN_34
  ORG_02(["ORG-02"]) --> PRC_01
  PA_01 -.-> PRC_01
  PLT_16(["PLT-16"]) --> PRC_01
  PA_06 -.-> PRC_01
  PRC_01 --> PRC_02
  PLT_12(["PLT-12"]) --> PRC_02
  PRC_02 --> PRC_03
  PRC_12 --> PRC_03
  PA_10 -.-> PRC_04
  ORG_02(["ORG-02"]) --> PRC_04
  PA_09 -.-> PRC_04
  PRC_04 --> PRC_05
  PLT_03(["PLT-03"]) --> PRC_05
  PLT_11(["PLT-11"]) --> PRC_05
  PRC_01 --> PRC_06
  PA_01 -.-> PRC_06
  CRM_05(["CRM-05"]) --> PRC_06
  PRC_06 --> PRC_07
  INV_01 --> PRC_07
  PRC_07 --> PRC_08
  MFG_10 --> PRC_08
  PRC_04 --> PRC_09
  PRJ_11 --> PRC_09
  PRC_07 --> PRC_10
  FIN_04 --> PRC_10
  FIN_17(["FIN-17"]) --> PRC_10
  FIN_04 --> PRC_11
  FIN_09 --> PRC_11
  PA_06 -.-> PRC_11
  PRC_06 --> PRC_12
  FIN_04 --> PRC_12
  PRC_01 --> PRC_13
  PRJ_01 --> PRC_13
  PRC_09 --> PRC_13
  PA_10 -.-> CRM_01
  PLT_04(["PLT-04"]) --> CRM_01
  CRM_01 --> CRM_02
  CRM_02 --> CRM_03
  PA_01 -.-> CRM_03
  CRM_05(["CRM-05"]) --> CRM_03
  CRM_03 --> CRM_04
  CRM_05(["CRM-05"]) --> CRM_04
  FIN_17(["FIN-17"]) --> CRM_04
  CRM_04 --> CRM_06
  PA_01 -.-> CRM_06
  MFG_01 --> CRM_06
  CRM_04 --> CRM_07
  CRM_05(["CRM-05"]) --> CRM_07
  FIN_14 --> CRM_07
  INV_01 --> CRM_07
  CRM_07 --> CRM_08
  INV_01 --> CRM_08
  INV_02 --> CRM_08
  CRM_07 --> CRM_09
  FIN_27(["FIN-27"]) --> CRM_09
  FIN_06 --> CRM_09
  CRM_01 --> CRM_10
  PLT_03(["PLT-03"]) --> CRM_10
  PLT_11(["PLT-11"]) --> CRM_10
  FIN_05 --> CRM_10
  FIN_15 --> CRM_11
  FIN_05 --> CRM_11
  CRM_01 --> CRM_12
  PLT_12(["PLT-12"]) --> CRM_12
  CRM_12 --> CRM_13
  PLT_12(["PLT-12"]) --> CRM_13
  HCM_01 --> CRM_13
  CRM_13 --> CRM_14
  HCM_01 --> CRM_14
  INV_01 --> CRM_14
  PRJ_06 --> CRM_14
  CRM_12 --> CRM_15
  INV_17 --> CRM_15
  FIN_05 --> CRM_15
  CRM_01 --> CRM_16
  CRM_12 --> CRM_16
  FIN_05 --> CRM_16
  CRM_02 --> CRM_17
  PLT_12(["PLT-12"]) --> CRM_17
  PA_01 -.-> INV_01
  PA_03 -.-> INV_01
  ORG_01(["ORG-01"]) --> INV_01
  FIN_02(["FIN-02"]) --> INV_01
  INV_01 --> INV_02
  ORG_01(["ORG-01"]) --> INV_02
  INV_02 --> INV_03
  INV_04 --> INV_03
  PLT_13(["PLT-13"]) --> INV_03
  PA_01 -.-> INV_04
  INV_01 --> INV_04
  INV_01 --> INV_05
  PA_09 -.-> INV_05
  INV_05 --> INV_06
  INV_02 --> INV_06
  INV_02 --> INV_07
  INV_08 --> INV_07
  PLT_16(["PLT-16"]) --> INV_07
  INV_01 --> INV_08
  FIN_02(["FIN-02"]) --> INV_08
  PA_01 -.-> INV_08
  PRC_07 --> INV_09
  INV_08 --> INV_09
  FIN_04 --> INV_09
  CRM_07 --> INV_10
  INV_01 --> INV_10
  INV_01 --> INV_11
  INV_10 --> INV_11
  MFG_01 --> INV_11
  INV_10 --> INV_12
  INV_11 --> INV_12
  FIN_25(["FIN-25"]) --> INV_12
  INV_11 --> INV_13
  MFG_01 --> INV_13
  MFG_02 --> INV_13
  INV_01 --> INV_13
  CRM_08 --> INV_14
  PRC_07 --> INV_14
  INV_02 --> INV_14
  INV_14 --> INV_15
  FIN_04 --> INV_15
  INV_02 --> INV_16
  CRM_08 --> INV_16
  INV_14 --> INV_16
  INV_01 --> INV_17
  FIN_05 --> INV_17
  PRC_07 --> INV_17
  INV_03 --> INV_18
  INV_16 --> INV_18
  PRC_06 --> INV_19
  INV_09 --> INV_19
  FIN_12 --> INV_19
  PA_14 -.-> INV_19
  PA_01 -.-> INV_20
  INV_19 --> INV_20
  FIN_17(["FIN-17"]) --> INV_20
  PA_01 -.-> MFG_01
  PA_03 -.-> MFG_01
  MFG_01 --> MFG_02
  ORG_01(["ORG-01"]) --> MFG_02
  PA_01 -.-> MFG_02
  MFG_01 --> MFG_03
  MFG_02 --> MFG_03
  INV_01 --> MFG_03
  MFG_03 --> MFG_04
  MFG_02 --> MFG_04
  MFG_03 --> MFG_05
  MFG_02 --> MFG_05
  INV_01 --> MFG_05
  FIN_02(["FIN-02"]) --> MFG_05
  MFG_05 --> MFG_06
  PLT_13(["PLT-13"]) --> MFG_06
  MFG_05 --> MFG_07
  PRC_06 --> MFG_07
  INV_01 --> MFG_07
  MFG_05 --> MFG_08
  FIN_22(["FIN-22"]) --> MFG_08
  MFG_08 --> MFG_09
  FIN_23(["FIN-23"]) --> MFG_09
  PA_01 -.-> MFG_10
  PA_09 -.-> MFG_10
  INV_05 --> MFG_10
  MFG_10 --> MFG_11
  PRC_07 --> MFG_11
  MFG_11 --> MFG_12
  PLT_16(["PLT-16"]) --> MFG_12
  MFG_06 --> MFG_13
  MFG_02 --> MFG_13
  AST_02 --> AST_01
  INV_01 --> AST_01
  PLT_13(["PLT-13"]) --> AST_01
  FIN_19 --> AST_02
  ORG_01(["ORG-01"]) --> AST_02
  INV_01 --> AST_02
  MFG_15 --> MFG_14
  MFG_01 --> MFG_14
  PA_01 -.-> MFG_15
  PLT_11(["PLT-11"]) --> MFG_15
  MFG_05 --> MFG_16
  HCM_01 --> MFG_16
  PLT_16(["PLT-16"]) --> MFG_16
  ORG_01(["ORG-01"]) --> PRJ_01
  PA_04 -.-> PRJ_01
  PLT_16(["PLT-16"]) --> PRJ_01
  PRJ_01 --> PRJ_02
  FIN_25(["FIN-25"]) --> PRJ_02
  PRJ_01 --> PRJ_03
  PA_05 -.-> PRJ_03
  PRJ_03 --> PRJ_04
  FIN_25(["FIN-25"]) --> PRJ_04
  PRJ_03 --> PRJ_05
  HCM_01 --> PRJ_05
  HCM_02 --> PRJ_05
  HCM_01 --> PRJ_06
  PRJ_03 --> PRJ_06
  PA_04 -.-> PRJ_06
  PRJ_03 --> PRJ_07
  FIN_08 --> PRJ_07
  PRC_13 --> PRJ_07
  PRJ_03 --> PRJ_08
  FIN_22(["FIN-22"]) --> PRJ_08
  PRJ_06 --> PRJ_08
  PA_08 -.-> PRJ_08
  PRJ_03 --> PRJ_09
  FIN_05 --> PRJ_09
  FIN_27(["FIN-27"]) --> PRJ_09
  PRJ_08 --> PRJ_09
  PRJ_08 --> PRJ_10
  PRJ_09 --> PRJ_10
  FIN_24(["FIN-24"]) --> PRJ_10
  ORG_02(["ORG-02"]) --> PRJ_11
  PLT_16(["PLT-16"]) --> PRJ_11
  FIN_27(["FIN-27"]) --> PRJ_11
  PRJ_01 --> PRJ_12
  PRJ_06 --> PRJ_12
  PRJ_09 --> PRJ_12
  CRM_03 --> PRJ_12
  ORG_01(["ORG-01"]) --> HCM_01
  PA_10 -.-> HCM_01
  PLT_11(["PLT-11"]) --> HCM_01
  ORG_01(["ORG-01"]) --> HCM_02
  HCM_01 --> HCM_02
  HCM_01 --> HCM_03
  HCM_02 --> HCM_03
  HCM_03 --> HCM_04
  PLT_16(["PLT-16"]) --> HCM_04
  HCM_01 --> HCM_05
  PLT_03(["PLT-03"]) --> HCM_05
  PLT_12(["PLT-12"]) --> HCM_05
  HCM_01 --> HCM_06
  HCM_08 --> HCM_06
  HCM_06 --> HCM_07
  PLT_16(["PLT-16"]) --> HCM_07
  HCM_01 --> HCM_08
  HCM_02 --> HCM_08
  HCM_06 --> HCM_09
  HCM_07 --> HCM_09
  FIN_02(["FIN-02"]) --> HCM_09
  PA_05 -.-> HCM_09
  PA_13 -.-> HCM_09
  HCM_09 --> HCM_10
  HCM_02 --> HCM_10
  HCM_01 --> HCM_11
  HCM_02 --> HCM_11
  HCM_01 --> HCM_12
  HCM_11 --> HCM_13
  HCM_02 --> HCM_13
  HCM_02 --> HCM_14
  FIN_25(["FIN-25"]) --> HCM_14
  HCM_15 --> HCM_14
  HCM_01 --> HCM_15
  HCM_09 --> HCM_15
  PA_01 -.-> DGT_01
  PLT_10(["PLT-10"]) --> DGT_01
  PLT_11(["PLT-11"]) --> DGT_01
  DGT_01 --> DGT_02
  INV_01 --> DGT_02
  CRM_07 --> DGT_02
  FIN_06 --> DGT_02
  FIN_05 --> DGT_02
  INV_01 --> DGT_03
  FIN_09 --> DGT_03
  PA_07 -.-> DGT_03
  CRM_01 --> DGT_03
  DGT_02 --> DGT_04
  INT_01(["INT-01"]) --> DGT_04
  INV_01 --> DGT_04
  CRM_17 --> DGT_05
  PLT_12(["PLT-12"]) --> DGT_05
  PLT_12(["PLT-12"]) --> DGT_06
  CRM_01 --> DGT_06
  CRM_17 --> DGT_07
  CRM_01 --> DGT_08
  PLT_12(["PLT-12"]) --> DGT_08
  CRM_01 --> DGT_09
  HCM_01 --> DGT_09
  CRM_01 --> DGT_10
  HCM_12 --> DGT_11
  DGT_01 --> DGT_11
  PLT_11(["PLT-11"]) --> DGT_12
  CRM_13 --> DGT_12
  CRM_17 --> DGT_13
  INT_01(["INT-01"]) --> DGT_13
  ORG_02(["ORG-02"]) --> EPM_04
  PLT_16(["PLT-16"]) --> EPM_04
  EPM_04 --> EPM_05
  EPM_12 --> EPM_05
  PLT_11(["PLT-11"]) --> EPM_05
  EPM_05 --> EPM_06
  FIN_32 --> EPM_06
  PA_07 -.-> EPM_06
  PLT_04(["PLT-04"]) --> EPM_07
  EPM_05 --> EPM_07
  HCM_01 --> EPM_07
  PLT_11(["PLT-11"]) --> EPM_08
  EPM_05 --> EPM_08
  PLT_16(["PLT-16"]) --> EPM_08
  PLT_11(["PLT-11"]) --> EPM_09
  PLT_16(["PLT-16"]) --> EPM_09
  PA_10 -.-> EPM_09
  ORG_02(["ORG-02"]) --> EPM_10
  PLT_05(["PLT-05"]) --> EPM_10
  PLT_04(["PLT-04"]) --> EPM_10
  INV_01 --> EPM_11
  FIN_02(["FIN-02"]) --> EPM_11
  PLT_13(["PLT-13"]) --> EPM_11
  ORG_01(["ORG-01"]) --> EPM_12
  PLT_13(["PLT-13"]) --> EPM_12
  PLT_12(["PLT-12"]) --> EPM_12
  PRJ_01 --> ENG_01
  PRJ_03 --> ENG_01
  PRJ_04 --> ENG_01
  PRJ_06 --> ENG_01
  PRJ_08 --> ENG_01
  PA_04 -.-> ENG_01
  PA_08 -.-> ENG_01
  MFG_01 --> ENG_01
  MFG_15 --> ENG_01
  CRM_03 --> ENG_01
  PRC_01 --> ENG_01
  INV_01 --> ENG_01
  FIN_22(["FIN-22"]) --> ENG_01
  PLT_16(["PLT-16"]) --> ENG_01
```

## Tier 4 — Derived

```mermaid
graph LR
  EPM_01["EPM-01<br/>Enterprise Performance Management"]
  EPM_02["EPM-02<br/>Strategic Planning"]
  EPM_03["EPM-03<br/>Scenario Planning"]
  ANA_01["ANA-01<br/>Business Intelligence"]
  ANA_02["ANA-02<br/>Enterprise Data Warehouse"]
  ANA_03["ANA-03<br/>Semantic Metrics Layer"]
  ANA_04["ANA-04<br/>Dashboard & Report Builder"]
  ANA_05["ANA-05<br/>Advanced Analytics"]
  ANA_06["ANA-06<br/>AI Business Assistant"]
  ANA_07["ANA-07<br/>AI Finance Assistant"]
  ANA_08["ANA-08<br/>AI Procurement Assistant"]
  ANA_09["ANA-09<br/>AI Demand Forecasting"]
  ANA_10["ANA-10<br/>OCR & Intelligent Document Process"]
  ANA_11["ANA-11<br/>Anomaly Detection"]
  ANA_12["ANA-12<br/>Governed Process Automation"]
  FIN_32(["FIN-32"]) --> EPM_01
  FIN_25(["FIN-25"]) --> EPM_01
  ANA_03 --> EPM_01
  EPM_01 --> EPM_02
  FIN_26(["FIN-26"]) --> EPM_02
  EPM_02 --> EPM_03
  EPM_01 --> EPM_03
  FIN_32(["FIN-32"]) --> ANA_01
  ANA_02 --> ANA_01
  ANA_03 --> ANA_01
  INT_01(["INT-01"]) --> ANA_02
  PLT_01(["PLT-01"]) --> ANA_02
  ANA_02 --> ANA_03
  ANA_01 --> ANA_04
  ANA_03 --> ANA_04
  PA_07 -.-> ANA_04
  ANA_01 --> ANA_05
  ANA_03 --> ANA_05
  ANA_03 --> ANA_06
  PLT_04(["PLT-04"]) --> ANA_06
  PLT_05(["PLT-05"]) --> ANA_06
  ANA_06 --> ANA_07
  FIN_32(["FIN-32"]) --> ANA_07
  ANA_06 --> ANA_08
  PRC_06(["PRC-06"]) --> ANA_08
  ANA_05 --> ANA_09
  INV_10(["INV-10"]) --> ANA_09
  PLT_11(["PLT-11"]) --> ANA_10
  ANA_06 --> ANA_10
  ANA_05 --> ANA_11
  PLT_05(["PLT-05"]) --> ANA_11
  PLT_16(["PLT-16"]) --> ANA_12
  ANA_06 --> ANA_12
  PLT_05(["PLT-05"]) --> ANA_12
```

## Side — commercial

```mermaid
graph LR
  PLT_08["PLT-08<br/>Licensing & Entitlements"]
  PLT_01(["PLT-01"]) --> PLT_08
  PLT_06(["PLT-06"]) --> PLT_08
```

