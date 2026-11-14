# Module Dependency Matrix (generated)

> **GENERATED FILE — do not edit by hand.**
> Source: `catalogue/modules.json` (built by `catalogue/build_catalogue.py`).
> Regenerate: `python3 tools/validate_catalogue.py --write-matrix`.
> Interpretation, findings and sequencing commentary live in
> `docs/architecture/MODULE_CATALOGUE_VALIDATION.md`.

## 1. Verification summary

| Metric | Value |
|---|---|
| Baseline functional modules | 187 |
| Proposed prerequisite modules (awaiting owner approval) | 14 |
| Industry packs (not counted in the 187) | 20 |
| Dependency edges (baseline only) | 414 |
| Edges to proposed prerequisites | 68 |
| Dependency graph depth | 14 |
| Cycles detected | 0 |

Tier distribution: T0=14, T1=4, T2=13, T3=140, T4=15, TS=1

Phase distribution: P1=15, P2=13, P3=30, P4=12, P5=21, P6=24, P7=23, P8=5, P9=11, P10=1, P11=23, P12=9, P13=0

## 2. Critical path

The longest chain of modules that must be delivered in order. This path sets the
minimum possible programme duration regardless of how many people are added.

```
PLT-01 Tenant Provisioning & Lifecycle
  PLT-02 Identity & Access Management
    PLT-04 Authorization (RBAC/ABAC)
      ORG-01 Organization Administration
        FIN-01 Chart of Accounts
          FIN-02 General Ledger & Posting Engine
            FIN-03 Journal & Voucher Management
              FIN-05 Accounts Receivable
                FIN-14 Credit Management
                  CRM-07 Sales Order Management
                    CRM-08 Delivery & Fulfilment
                      INV-14 Transportation Management
                        INV-16 Distribution Management
                          INV-18 3PL Operations
```

## 3. Full matrix

Tier: 0 platform, 1 master data, 2 core engines, 3 operational, 4 derived, S side layer.
Priority: 1 = first commercial release, 2 = second release, 3 = demand-led.

| # | ID | Module | Tier | Phase | Pri | Edition | Depends on | Dependents |
|---:|---|---|---:|---|---:|---|---|---:|
| 1 | `PLT-01` | Tenant Provisioning & Lifecycle | 0 | P1 | 1 | starter | — | 15 |
| 2 | `PLT-02` | Identity & Access Management | 0 | P1 | 1 | starter | `PLT-01` | 3 |
| 3 | `PLT-03` | SSO / MFA / SCIM | 0 | P3 | 1 | starter | `PLT-02` | 3 |
| 4 | `PLT-04` | Authorization (RBAC/ABAC) | 0 | P1 | 1 | starter | `PLT-02` | 7 |
| 5 | `PLT-05` | Audit & Event Log | 0 | P1 | 1 | starter | `PLT-01`, `PLT-02` | 8 |
| 6 | `PLT-06` | Configuration & Feature Flags | 0 | P1 | 1 | starter | `PLT-01` | 3 |
| 7 | `PLT-07` | Module Registry & Dependency Manager | 0 | P1 | 1 | starter | `PLT-06` | 0 |
| 8 | `PLT-08` | Licensing & Entitlements | S | P12 | 3 | all | `PLT-01`, `PLT-06` | 0 |
| 9 | `ORG-01` | Organization Administration | 1 | P1 | 1 | starter | `PLT-01`, `PLT-04`, `PLT-05` | 13 |
| 10 | `PLT-09` | Numbering & Document Identity | 0 | P1 | 1 | starter | `PLT-01` | 0 |
| 11 | `PLT-10` | Localization & Translation | 0 | P1 | 1 | starter | `PLT-01` | 2 |
| 12 | `PLT-11` | Document Management | 0 | P1 | 1 | starter | `PLT-01`, `PLT-05` | 12 |
| 13 | `PLT-12` | Notification Management | 0 | P1 | 1 | starter | `PLT-01`, `PLT-10` | 10 |
| 14 | `PLT-13` | Job Scheduling | 0 | P1 | 1 | starter | `PLT-01` | 5 |
| 15 | `PLT-14` | Search | 0 | P2 | 1 | starter | `PLT-01`, `PLT-11` | 0 |
| 16 | `PLT-15` | Observability & Operations Console | 0 | P1 | 1 | starter | — | 0 |
| 17 | `PLT-16` | Workflow & Approval Engine | 2 | P1 | 1 | starter | `PLT-01`, `PLT-04`, `ORG-01` | 19 |
| 18 | `ORG-02` | Master Data Governance | 2 | P2 | 2 | starter | `ORG-01`, `PLT-16` | 5 |
| 19 | `FIN-01` | Chart of Accounts | 1 | P2 | 1 | starter | `ORG-01`, `PA-02`* | 2 |
| 20 | `FIN-02` | General Ledger & Posting Engine | 2 | P2 | 1 | starter | `FIN-01`, `PA-02`*, `PA-04`*, `PA-05`*, `PLT-05` | 21 |
| 21 | `FIN-03` | Journal & Voucher Management | 3 | P2 | 1 | starter | `FIN-02`, `PLT-16` | 3 |
| 22 | `FIN-04` | Accounts Payable | 3 | P2 | 1 | starter | `FIN-02`, `FIN-03`, `PA-10`* | 9 |
| 23 | `FIN-05` | Accounts Receivable | 3 | P2 | 1 | starter | `FIN-02`, `FIN-03`, `PA-10`* | 12 |
| 24 | `FIN-06` | Sales Invoicing | 3 | P3 | 1 | starter | `FIN-05`, `FIN-17`, `CRM-07`, `PA-07`* | 2 |
| 25 | `FIN-07` | Purchase Bills | 3 | P3 | 1 | starter | `FIN-04`, `PRC-07`, `PRC-10` | 0 |
| 26 | `FIN-08` | Expense Management | 3 | P3 | 1 | pro | `FIN-04`, `PA-10`*, `PLT-16` | 1 |
| 27 | `FIN-09` | Cash Management | 3 | P2 | 1 | starter | `FIN-02`, `PA-02`* | 3 |
| 28 | `FIN-10` | Bank Management | 3 | P2 | 1 | starter | `FIN-09`, `PA-10`* | 3 |
| 29 | `FIN-11` | Bank Reconciliation | 3 | P3 | 1 | starter | `FIN-10`, `PA-07`* | 1 |
| 30 | `FIN-12` | Treasury | 3 | P8 | 3 | biz | `FIN-10`, `FIN-11`, `PA-02`* | 1 |
| 31 | `FIN-13` | Cheque & PDC Management | 3 | P3 | 1 | starter | `FIN-10`, `PA-07`* | 0 |
| 32 | `FIN-14` | Credit Management | 3 | P3 | 1 | starter | `FIN-05`, `PA-10`* | 2 |
| 33 | `FIN-15` | Collections Management | 3 | P3 | 2 | pro | `FIN-05`, `FIN-14`, `PLT-12` | 1 |
| 34 | `FIN-16` | Dispute Management | 3 | P3 | 2 | pro | `FIN-05`, `PLT-16` | 0 |
| 35 | `FIN-17` | Tax Management & Determination | 2 | P2 | 1 | starter | `FIN-02`, `PA-02`*, `PA-01`*, `PA-13`* | 6 |
| 36 | `FIN-18` | Withholding Tax | 3 | P3 | 1 | starter | `FIN-17`, `FIN-04` | 0 |
| 37 | `FIN-19` | Fixed Asset Accounting | 3 | P6 | 2 | starter | `FIN-02`, `PRC-06`, `FIN-17` | 3 |
| 38 | `FIN-20` | Depreciation Management | 3 | P6 | 2 | starter | `FIN-19`, `PA-05`* | 0 |
| 39 | `FIN-21` | Lease Accounting | 3 | P6 | 3 | biz | `FIN-19`, `FIN-02` | 0 |
| 40 | `FIN-22` | Cost Accounting | 2 | P2 | 1 | pro | `FIN-02`, `PA-04`* | 5 |
| 41 | `FIN-23` | Product Costing | 2 | P5 | 2 | biz | `FIN-22`, `PA-01`*, `PA-08`* | 1 |
| 42 | `FIN-24` | Profitability Analysis | 2 | P7 | 2 | pro | `FIN-22`, `PA-04`* | 1 |
| 43 | `FIN-25` | Budgeting & Commitment Control | 2 | P3 | 1 | pro | `FIN-02`, `PA-04`*, `PA-06`* | 6 |
| 44 | `FIN-26` | Forecasting & FP&A | 3 | P11 | 3 | biz | `FIN-25`, `FIN-32` | 1 |
| 45 | `FIN-27` | Revenue Recognition | 2 | P5 | 2 | biz | `FIN-02`, `PA-04`*, `PA-05`* | 3 |
| 46 | `FIN-28` | Financial Close | 3 | P2 | 1 | starter | `FIN-02`, `PA-05`*, `FIN-03` | 0 |
| 47 | `FIN-29` | Intercompany Accounting | 2 | P6 | 2 | biz | `FIN-02`, `ORG-01` | 1 |
| 48 | `FIN-30` | Financial Consolidation | 2 | P7 | 3 | ent | `FIN-29`, `FIN-02`, `PA-02`* | 0 |
| 49 | `FIN-31` | Accounting Hub | 2 | P9 | 3 | ent | `FIN-02`, `INT-01` | 0 |
| 50 | `FIN-32` | Financial Reporting | 3 | P2 | 1 | starter | `FIN-02`, `PA-07`*, `FIN-01` | 6 |
| 51 | `FIN-33` | Accountant Collaboration | 3 | P3 | 2 | pro | `FIN-02`, `PLT-11`, `PLT-16` | 0 |
| 52 | `FIN-34` | Audit Schedules & Confirmations | 3 | P6 | 3 | biz | `FIN-32`, `FIN-05`, `FIN-04` | 0 |
| 53 | `PRC-01` | Purchase Requisition | 3 | P3 | 1 | starter | `ORG-02`, `PA-01`*, `PLT-16`, `PA-06`* | 4 |
| 54 | `PRC-02` | RFQ & Tendering | 3 | P4 | 2 | pro | `PRC-01`, `PLT-12` | 1 |
| 55 | `PRC-03` | Strategic Sourcing | 3 | P11 | 3 | biz | `PRC-02`, `PRC-12` | 0 |
| 56 | `PRC-04` | Supplier Onboarding | 3 | P3 | 1 | starter | `PA-10`*, `ORG-02`, `PA-09`* | 2 |
| 57 | `PRC-05` | Supplier Portal | 3 | P6 | 3 | biz | `PRC-04`, `PLT-03`, `PLT-11` | 0 |
| 58 | `PRC-06` | Purchase Order | 3 | P3 | 1 | starter | `PRC-01`, `PA-01`*, `CRM-05` | 6 |
| 59 | `PRC-07` | Goods Receipt | 3 | P3 | 1 | starter | `PRC-06`, `INV-01` | 7 |
| 60 | `PRC-08` | Supplier Quality | 3 | P5 | 3 | biz | `PRC-07`, `MFG-10` | 0 |
| 61 | `PRC-09` | Supplier Contract Management | 3 | P7 | 2 | biz | `PRC-04`, `PRJ-11` | 1 |
| 62 | `PRC-10` | Invoice Matching | 3 | P3 | 1 | starter | `PRC-07`, `FIN-04`, `FIN-17` | 1 |
| 63 | `PRC-11` | Payment Scheduling | 3 | P3 | 1 | starter | `FIN-04`, `FIN-09`, `PA-06`* | 0 |
| 64 | `PRC-12` | Spend Analytics | 3 | P11 | 3 | biz | `PRC-06`, `FIN-04` | 1 |
| 65 | `PRC-13` | Services Procurement | 3 | P7 | 2 | biz | `PRC-01`, `PRJ-01`, `PRC-09` | 1 |
| 66 | `CRM-01` | CRM (Customer Relationship Management) | 3 | P3 | 1 | starter | `PA-10`*, `PLT-04` | 9 |
| 67 | `CRM-02` | Lead Management | 3 | P3 | 1 | starter | `CRM-01` | 2 |
| 68 | `CRM-03` | Opportunity Management | 3 | P3 | 1 | starter | `CRM-02`, `PA-01`*, `CRM-05` | 3 |
| 69 | `CRM-04` | Quotation & Estimation | 3 | P3 | 1 | starter | `CRM-03`, `CRM-05`, `FIN-17` | 2 |
| 70 | `CRM-05` | Pricing & Discount Engine | 2 | P3 | 1 | starter | `PA-01`*, `PA-02`*, `PA-10`*, `PLT-16` | 4 |
| 71 | `CRM-06` | Configure-Price-Quote | 3 | P5 | 3 | biz | `CRM-04`, `PA-01`*, `MFG-01` | 0 |
| 72 | `CRM-07` | Sales Order Management | 3 | P3 | 1 | starter | `CRM-04`, `CRM-05`, `FIN-14`, `INV-01` | 5 |
| 73 | `CRM-08` | Delivery & Fulfilment | 3 | P3 | 1 | starter | `CRM-07`, `INV-01`, `INV-02` | 2 |
| 74 | `CRM-09` | Subscription Billing | 3 | P6 | 3 | biz | `CRM-07`, `FIN-27`, `FIN-06` | 0 |
| 75 | `CRM-10` | Customer Portal | 3 | P6 | 2 | pro | `CRM-01`, `PLT-03`, `PLT-11`, `FIN-05` | 0 |
| 76 | `CRM-11` | Customer Statements & Dunning | 3 | P3 | 2 | pro | `FIN-15`, `FIN-05` | 0 |
| 77 | `CRM-12` | Customer Service | 3 | P3 | 2 | pro | `CRM-01`, `PLT-12` | 3 |
| 78 | `CRM-13` | Helpdesk | 3 | P6 | 3 | pro | `CRM-12`, `PLT-12`, `HCM-01` | 2 |
| 79 | `CRM-14` | Field Service | 3 | P7 | 3 | biz | `CRM-13`, `HCM-01`, `INV-01`, `PRJ-06` | 0 |
| 80 | `CRM-15` | Warranty & Returns | 3 | P4 | 2 | pro | `CRM-12`, `INV-17`, `FIN-05` | 0 |
| 81 | `CRM-16` | Loyalty & Customer Success | 3 | P10 | 3 | biz | `CRM-01`, `CRM-12`, `FIN-05` | 0 |
| 82 | `CRM-17` | Marketing Automation | 3 | P11 | 3 | biz | `CRM-02`, `PLT-12` | 3 |
| 83 | `INV-01` | Inventory Ledger | 3 | P3 | 1 | starter | `PA-01`*, `PA-03`*, `ORG-01`, `FIN-02` | 22 |
| 84 | `INV-02` | Multi-Warehouse Management | 3 | P3 | 1 | starter | `INV-01`, `ORG-01` | 6 |
| 85 | `INV-03` | Advanced Warehouse Management | 3 | P4 | 3 | biz | `INV-02`, `INV-04`, `PLT-13` | 1 |
| 86 | `INV-04` | Barcode & RFID | 3 | P4 | 2 | pro | `PA-01`*, `INV-01` | 1 |
| 87 | `INV-05` | Batch & Serial Tracking | 3 | P4 | 2 | pro | `INV-01`, `PA-09`* | 2 |
| 88 | `INV-06` | Expiry & Shelf-Life Control | 3 | P4 | 2 | pro | `INV-05`, `INV-02` | 0 |
| 89 | `INV-07` | Stock Count & Adjustment | 3 | P4 | 1 | starter | `INV-02`, `INV-08`, `PLT-16` | 0 |
| 90 | `INV-08` | Inventory Valuation | 3 | P4 | 1 | starter | `INV-01`, `FIN-02`, `PA-01`* | 2 |
| 91 | `INV-09` | Landed Cost | 3 | P4 | 2 | pro | `PRC-07`, `INV-08`, `FIN-04` | 1 |
| 92 | `INV-10` | Demand Planning | 3 | P5 | 3 | biz | `CRM-07`, `INV-01` | 3 |
| 93 | `INV-11` | Supply Planning | 3 | P5 | 3 | biz | `INV-01`, `INV-10`, `MFG-01` | 2 |
| 94 | `INV-12` | Sales & Operations Planning | 3 | P5 | 3 | ent | `INV-10`, `INV-11`, `FIN-25` | 0 |
| 95 | `INV-13` | Material Requirements Planning | 3 | P5 | 2 | biz | `INV-11`, `MFG-01`, `MFG-02`, `INV-01` | 0 |
| 96 | `INV-14` | Transportation Management | 3 | P7 | 3 | biz | `CRM-08`, `PRC-07`, `INV-02` | 2 |
| 97 | `INV-15` | Logistics & Freight | 3 | P7 | 3 | biz | `INV-14`, `FIN-04` | 0 |
| 98 | `INV-16` | Distribution Management | 3 | P7 | 3 | biz | `INV-02`, `CRM-08`, `INV-14` | 1 |
| 99 | `INV-17` | Returns Management | 3 | P4 | 2 | pro | `INV-01`, `FIN-05`, `PRC-07` | 1 |
| 100 | `INV-18` | 3PL Operations | 3 | P9 | 3 | ent | `INV-03`, `INV-16` | 0 |
| 101 | `INV-19` | Import/Export Operations | 3 | P9 | 3 | biz | `PRC-06`, `INV-09`, `FIN-12`, `PA-14`* | 1 |
| 102 | `INV-20` | Customs & HS Classification | 3 | P9 | 3 | biz | `PA-01`*, `INV-19`, `FIN-17` | 0 |
| 103 | `MFG-01` | Bill of Materials | 3 | P5 | 2 | biz | `PA-01`*, `PA-03`* | 7 |
| 104 | `MFG-02` | Routing & Work Centres | 3 | P5 | 2 | biz | `MFG-01`, `ORG-01`, `PA-01`* | 5 |
| 105 | `MFG-03` | Production Planning | 3 | P5 | 2 | biz | `MFG-01`, `MFG-02`, `INV-01` | 2 |
| 106 | `MFG-04` | Production Scheduling | 3 | P5 | 3 | biz | `MFG-03`, `MFG-02` | 0 |
| 107 | `MFG-05` | Production Orders | 3 | P5 | 2 | biz | `MFG-03`, `MFG-02`, `INV-01`, `FIN-02` | 4 |
| 108 | `MFG-06` | Manufacturing Execution | 3 | P5 | 3 | biz | `MFG-05`, `PLT-13` | 1 |
| 109 | `MFG-07` | Subcontracting | 3 | P5 | 3 | biz | `MFG-05`, `PRC-06`, `INV-01` | 0 |
| 110 | `MFG-08` | WIP Management | 3 | P5 | 2 | biz | `MFG-05`, `FIN-22` | 1 |
| 111 | `MFG-09` | Production Costing & Variance | 3 | P5 | 2 | biz | `MFG-08`, `FIN-23` | 0 |
| 112 | `MFG-10` | Quality Management | 3 | P4 | 2 | pro | `PA-01`*, `PA-09`*, `INV-05` | 2 |
| 113 | `MFG-11` | Inspection Management | 3 | P4 | 2 | pro | `MFG-10`, `PRC-07` | 1 |
| 114 | `MFG-12` | Non-Conformance & CAPA | 3 | P5 | 3 | biz | `MFG-11`, `PLT-16` | 0 |
| 115 | `MFG-13` | OEE & Shop-Floor Analytics | 3 | P5 | 3 | biz | `MFG-06`, `MFG-02` | 0 |
| 116 | `AST-01` | Maintenance Management | 3 | P6 | 2 | pro | `AST-02`, `INV-01`, `PLT-13` | 0 |
| 117 | `AST-02` | Plant & Equipment Management | 3 | P6 | 2 | pro | `FIN-19`, `ORG-01`, `INV-01` | 1 |
| 118 | `MFG-14` | Engineering Change Management | 3 | P5 | 3 | biz | `MFG-15`, `MFG-01` | 0 |
| 119 | `MFG-15` | Product Lifecycle Management | 3 | P5 | 3 | biz | `PA-01`*, `PLT-11` | 2 |
| 120 | `MFG-16` | Environment, Health & Safety | 3 | P6 | 3 | ent | `MFG-05`, `HCM-01`, `PLT-16` | 0 |
| 121 | `PRJ-01` | Project Management | 3 | P7 | 2 | pro | `ORG-01`, `PA-04`*, `PLT-16` | 5 |
| 122 | `PRJ-02` | Project Portfolio Management | 3 | P7 | 3 | biz | `PRJ-01`, `FIN-25` | 0 |
| 123 | `PRJ-03` | WBS & Milestone Management | 3 | P7 | 2 | pro | `PRJ-01`, `PA-05`* | 7 |
| 124 | `PRJ-04` | Project Budgeting | 3 | P7 | 2 | pro | `PRJ-03`, `FIN-25` | 1 |
| 125 | `PRJ-05` | Resource Planning | 3 | P7 | 2 | pro | `PRJ-03`, `HCM-01`, `HCM-02` | 0 |
| 126 | `PRJ-06` | Timesheets | 3 | P7 | 2 | pro | `HCM-01`, `PRJ-03`, `PA-04`* | 4 |
| 127 | `PRJ-07` | Project Expense Management | 3 | P7 | 2 | biz | `PRJ-03`, `FIN-08`, `PRC-13` | 0 |
| 128 | `PRJ-08` | Project Costing | 3 | P7 | 2 | pro | `PRJ-03`, `FIN-22`, `PRJ-06`, `PA-08`* | 3 |
| 129 | `PRJ-09` | Project Billing | 3 | P7 | 2 | biz | `PRJ-03`, `FIN-05`, `FIN-27`, `PRJ-08` | 2 |
| 130 | `PRJ-10` | Project Profitability | 3 | P7 | 2 | biz | `PRJ-08`, `PRJ-09`, `FIN-24` | 0 |
| 131 | `PRJ-11` | Contract Management | 3 | P7 | 2 | biz | `ORG-02`, `PLT-16`, `FIN-27` | 1 |
| 132 | `PRJ-12` | Professional Services Automation | 3 | P7 | 3 | biz | `PRJ-01`, `PRJ-06`, `PRJ-09`, `CRM-03` | 0 |
| 133 | `HCM-01` | Employee Management | 3 | P6 | 2 | starter | `ORG-01`, `PA-10`*, `PLT-11` | 15 |
| 134 | `HCM-02` | Organization & Position Management | 3 | P6 | 2 | starter | `ORG-01`, `HCM-01` | 7 |
| 135 | `HCM-03` | Recruitment | 3 | P6 | 3 | pro | `HCM-01`, `HCM-02` | 1 |
| 136 | `HCM-04` | Onboarding | 3 | P6 | 3 | pro | `HCM-03`, `PLT-16` | 0 |
| 137 | `HCM-05` | Employee Self-Service | 3 | P6 | 2 | starter | `HCM-01`, `PLT-03`, `PLT-12` | 0 |
| 138 | `HCM-06` | Attendance | 3 | P6 | 2 | starter | `HCM-01`, `HCM-08` | 2 |
| 139 | `HCM-07` | Leave | 3 | P6 | 2 | starter | `HCM-06`, `PLT-16` | 1 |
| 140 | `HCM-08` | Shift & Roster | 3 | P6 | 2 | starter | `HCM-01`, `HCM-02` | 1 |
| 141 | `HCM-09` | Payroll | 3 | P6 | 2 | starter | `HCM-06`, `HCM-07`, `FIN-02`, `PA-05`*, `PA-13`* | 2 |
| 142 | `HCM-10` | Compensation & Benefits | 3 | P6 | 3 | pro | `HCM-09`, `HCM-02` | 0 |
| 143 | `HCM-11` | Performance Appraisal | 3 | P7 | 3 | pro | `HCM-01`, `HCM-02` | 1 |
| 144 | `HCM-12` | Learning Management | 3 | P9 | 3 | pro | `HCM-01` | 1 |
| 145 | `HCM-13` | Talent Management | 3 | P9 | 3 | biz | `HCM-11`, `HCM-02` | 0 |
| 146 | `HCM-14` | Workforce Planning | 3 | P11 | 3 | biz | `HCM-02`, `FIN-25`, `HCM-15` | 0 |
| 147 | `HCM-15` | HR Analytics | 3 | P7 | 3 | pro | `HCM-01`, `HCM-09` | 1 |
| 148 | `DGT-01` | Website Builder | 3 | P8 | 3 | biz | `PA-01`*, `PLT-10`, `PLT-11` | 2 |
| 149 | `DGT-02` | E-commerce | 3 | P8 | 3 | biz | `DGT-01`, `INV-01`, `CRM-07`, `FIN-06`, `FIN-05` | 1 |
| 150 | `DGT-03` | Point of Sale | 3 | P8 | 3 | pro | `INV-01`, `FIN-09`, `PA-07`*, `CRM-01` | 0 |
| 151 | `DGT-04` | Marketplace Integration | 3 | P9 | 3 | biz | `DGT-02`, `INT-01`, `INV-01` | 0 |
| 152 | `DGT-05` | Email Marketing | 3 | P11 | 3 | biz | `CRM-17`, `PLT-12` | 0 |
| 153 | `DGT-06` | SMS & Messaging | 3 | P6 | 3 | pro | `PLT-12`, `CRM-01` | 0 |
| 154 | `DGT-07` | Marketing Automation (duplicate of #82) | 3 | P11 | 3 | biz | `CRM-17` | 0 |
| 155 | `DGT-08` | Events | 3 | P9 | 3 | biz | `CRM-01`, `PLT-12` | 0 |
| 156 | `DGT-09` | Appointments | 3 | P9 | 3 | pro | `CRM-01`, `HCM-01` | 0 |
| 157 | `DGT-10` | Surveys | 3 | P9 | 3 | pro | `CRM-01` | 0 |
| 158 | `DGT-11` | eLearning | 3 | P9 | 3 | biz | `HCM-12`, `DGT-01` | 0 |
| 159 | `DGT-12` | Knowledge Base | 3 | P6 | 3 | pro | `PLT-11`, `CRM-13` | 0 |
| 160 | `DGT-13` | Social Channel Integration | 3 | P11 | 3 | biz | `CRM-17`, `INT-01` | 0 |
| 161 | `EPM-01` | Enterprise Performance Management | 4 | P11 | 3 | ent | `FIN-32`, `FIN-25`, `ANA-03` | 2 |
| 162 | `EPM-02` | Strategic Planning | 4 | P11 | 3 | ent | `EPM-01`, `FIN-26` | 1 |
| 163 | `EPM-03` | Scenario Planning | 4 | P11 | 3 | ent | `EPM-02`, `EPM-01` | 0 |
| 164 | `EPM-04` | Enterprise Risk Management | 3 | P12 | 3 | ent | `ORG-02`, `PLT-16` | 1 |
| 165 | `EPM-05` | Governance & Compliance | 3 | P12 | 3 | ent | `EPM-04`, `EPM-12`, `PLT-11` | 3 |
| 166 | `EPM-06` | Internal Audit | 3 | P12 | 3 | ent | `EPM-05`, `FIN-32`, `PA-07`* | 0 |
| 167 | `EPM-07` | Internal Controls & SoD | 3 | P12 | 3 | ent | `PLT-04`, `EPM-05`, `HCM-01` | 0 |
| 168 | `EPM-08` | Policy Management | 3 | P12 | 3 | ent | `PLT-11`, `EPM-05`, `PLT-16` | 0 |
| 169 | `EPM-09` | Legal & Case Management | 3 | P12 | 3 | ent | `PLT-11`, `PLT-16`, `PA-10`* | 0 |
| 170 | `EPM-10` | Data Privacy Management | 3 | P12 | 3 | ent | `ORG-02`, `PLT-05`, `PLT-04` | 0 |
| 171 | `EPM-11` | ESG & Carbon Accounting | 3 | P12 | 3 | ent | `INV-01`, `FIN-02`, `PLT-13` | 0 |
| 172 | `EPM-12` | Regulatory Calendar & Compliance Tracker | 3 | P8 | 2 | pro | `ORG-01`, `PLT-13`, `PLT-12` | 1 |
| 173 | `ANA-01` | Business Intelligence | 4 | P11 | 3 | pro | `FIN-32`, `ANA-02`, `ANA-03` | 2 |
| 174 | `ANA-02` | Enterprise Data Warehouse | 4 | P11 | 3 | pro | `INT-01`, `PLT-01` | 2 |
| 175 | `ANA-03` | Semantic Metrics Layer | 4 | P11 | 3 | pro | `ANA-02` | 5 |
| 176 | `ANA-04` | Dashboard & Report Builder | 4 | P11 | 3 | pro | `ANA-01`, `ANA-03`, `PA-07`* | 0 |
| 177 | `ANA-05` | Advanced Analytics | 4 | P11 | 3 | biz | `ANA-01`, `ANA-03` | 2 |
| 178 | `ANA-06` | AI Business Assistant | 4 | P11 | 3 | pro | `ANA-03`, `PLT-04`, `PLT-05` | 4 |
| 179 | `ANA-07` | AI Finance Assistant | 4 | P11 | 3 | biz | `ANA-06`, `FIN-32` | 0 |
| 180 | `ANA-08` | AI Procurement Assistant | 4 | P11 | 3 | biz | `ANA-06`, `PRC-06` | 0 |
| 181 | `ANA-09` | AI Demand Forecasting | 4 | P11 | 3 | biz | `ANA-05`, `INV-10` | 0 |
| 182 | `ANA-10` | OCR & Intelligent Document Processing | 4 | P11 | 3 | pro | `PLT-11`, `ANA-06` | 0 |
| 183 | `ANA-11` | Anomaly Detection | 4 | P11 | 3 | biz | `ANA-05`, `PLT-05` | 0 |
| 184 | `ANA-12` | Governed Process Automation | 4 | P11 | 3 | biz | `PLT-16`, `ANA-06`, `PLT-05` | 0 |
| 185 | `INT-01` | API & Integration Management | 1 | P1 | 1 | starter | `PLT-01`, `PLT-04`, `PLT-05` | 4 |
| 186 | `INT-02` | Data Migration Workbench | 1 | P3 | 1 | starter | `PLT-01`, `PLT-06`, `ORG-01` | 0 |
| 187 | `ENG-01` | R&D Project Management & Product Development Costing | 3 | P7 | 2 | biz | `PRJ-01`, `PRJ-03`, `PRJ-04`, `PRJ-06`, `PRJ-08`, `PA-04`*, `PA-08`*, `MFG-01`, `MFG-15`, `CRM-03`, `PRC-01`, `INV-01`, `FIN-22`, `PLT-16` | 0 |

`*` = dependency on a **proposed prerequisite** that is not part of the approved 187-module
baseline (`docs/architecture/MODULE_CATALOGUE_VALIDATION.md`, section 4).

## 4. Most-depended-upon modules (build these first and freeze their APIs)

| Rank | Module | Name | Dependents |
|---:|---|---|---:|
| 1 | `INV-01` | Inventory Ledger | 22 |
| 2 | `FIN-02` | General Ledger & Posting Engine | 21 |
| 3 | `PLT-16` | Workflow & Approval Engine | 19 |
| 4 | `PLT-01` | Tenant Provisioning & Lifecycle | 15 |
| 5 | `HCM-01` | Employee Management | 15 |
| 6 | `ORG-01` | Organization Administration | 13 |
| 7 | `PLT-11` | Document Management | 12 |
| 8 | `FIN-05` | Accounts Receivable | 12 |
| 9 | `PLT-12` | Notification Management | 10 |
| 10 | `FIN-04` | Accounts Payable | 9 |
| 11 | `CRM-01` | CRM (Customer Relationship Management) | 9 |
| 12 | `PLT-05` | Audit & Event Log | 8 |
| 13 | `PLT-04` | Authorization (RBAC/ABAC) | 7 |
| 14 | `PRC-07` | Goods Receipt | 7 |
| 15 | `MFG-01` | Bill of Materials | 7 |
| 16 | `PRJ-03` | WBS & Milestone Management | 7 |
| 17 | `HCM-02` | Organization & Position Management | 7 |
| 18 | `FIN-17` | Tax Management & Determination | 6 |
| 19 | `PRC-06` | Purchase Order | 6 |
| 20 | `FIN-25` | Budgeting & Commitment Control | 6 |

## 5. Proposed prerequisites (NOT in the baseline)

| ID | Name | Tier | Phase | Why it is needed |
|---|---|---:|---|---|
| `PA-01` | Product & Catalogue Master Data | 1 | P1 | Item/variant/attribute master, SKU, GS1/barcode, UoM conversions, packaging hierarchy, catch-weight, shelf-life, HS/tax category, valuation class. Required by 40+ modules. Currently only implied by 'Master Data Governance' (#18), which is governance, not the master itself. |
| `PA-02` | Currency & Exchange Rate Management | 1 | P1 | Currency registry, rate types (spot/average/closing/budget/customs/BOE), rate tables, feeds, override approval, revaluation inputs. Master spec section 10 engine #3; not in the 187 list. |
| `PA-03` | Unit-of-Measure & Conversion Engine | 1 | P1 | Multi-UoM per product, catch-weight/dual UoM, packaging hierarchy, per-UoM precision and rounding. Master spec section 10 engine #4; not in the 187 list. |
| `PA-04` | Analytic Dimensions & Cost Object Framework | 1 | P1 | User-defined dimensions, hierarchies, defaults, validation, dimension-level reporting, and the governed R&D Project ID dimension required from the finance foundation stage. |
| `PA-05` | Fiscal Calendar & Posting Period Management | 1 | P1 | Fiscal year variants, posting periods incl. special periods, module-level open/close, prior-period permissions, close calendar. Financial Close (#46) is the process, not the calendar. |
| `PA-06` | Approval Authority Matrix (Delegation of Authority) | 2 | P2 | Effective-dated authority limits by role/amount/dimension/department, used by workflow routing and commitment control. Listed in the source Tier-1 catalogue but absent from the 187. |
| `PA-07` | Reporting & Document Output Engine | 1 | P2 | Report layouts, print/form designer, PDF/XLSX/CSV/JSON export, barcode/ZPL labels, digital signature, scheduled distribution. Dashboard & Report Builder (#176) is BI, not statutory output. |
| `PA-08` | Allocation & Distribution Engine | 2 | P4 | Assessment/distribution cycles, step-down and reciprocal allocation, statistical keys, driver-based allocation, allocation audit. Master spec section 10 engine #13. |
| `PA-09` | Data Quality & Validation Rule Engine | 2 | P2 | Declarative field/record/document validation, blocking vs warning, shared by UI and API. Master spec section 10 engine #14. |
| `PA-10` | Party Master (Customers, Suppliers, Contacts, Banks) | 1 | P2 | Single party model with roles, addresses, tax IDs, payment terms, hierarchies, bank accounts, duplicate detection. AR/AP/CRM/procurement currently each depend on an unstated party master. |
| `PA-11` | SaaS Metering, Billing & Subscription Management | S | P12 | Plans, seats, usage metering, proration, dunning, gateway integration, revenue schedules for UNIVERSAL ERP's own subscriptions. Licensing & Entitlements (#8) is enforcement only. |
| `PA-12` | Tenant Operations Console & Migration Wave Runner | S | P12 | Internal console: provisioning, per-tenant migration version, canary migration waves, impersonation with reason, limits, usage. Observability (#16) does not cover tenant lifecycle ops. |
| `PA-13` | Country Pack Framework & Localization Registry | 1 | P2 | Versioned, effective-dated, source-cited country packs; UNVERIFIED/VERIFIED review state; blocking of statutory output when a rule is unverified or expired. i18n (#11) is translation only. |
| `PA-14` | Statutory Filing & E-Invoicing Gateway | 1 | P8 | Governed outbound submission surface for VAT/e-return, Mushak/e-invoice, customs and bank returns, with status tracking, retries and mandatory human approval before submission. |

## 6. Build order for the first commercial release

Modules scheduled in phases P1–P4, in dependency order (70 modules):

```
P1  PLT-01   Tenant Provisioning & Lifecycle
P1  PLT-02   Identity & Access Management
P3  PLT-03   SSO / MFA / SCIM
P1  PLT-04   Authorization (RBAC/ABAC)
P3  CRM-01   CRM (Customer Relationship Management)
P3  CRM-02   Lead Management
P1  PLT-05   Audit & Event Log
P1  INT-01   API & Integration Management
P1  ORG-01   Organization Administration
P2  FIN-01   Chart of Accounts
P2  FIN-02   General Ledger & Posting Engine
P2  FIN-09   Cash Management
P2  FIN-10   Bank Management
P3  FIN-11   Bank Reconciliation
P3  FIN-13   Cheque & PDC Management
P2  FIN-17   Tax Management & Determination
P2  FIN-22   Cost Accounting
P3  FIN-25   Budgeting & Commitment Control
P2  FIN-32   Financial Reporting
P3  INV-01   Inventory Ledger
P3  INV-02   Multi-Warehouse Management
P4  INV-04   Barcode & RFID
P4  INV-05   Batch & Serial Tracking
P4  INV-06   Expiry & Shelf-Life Control
P4  INV-08   Inventory Valuation
P4  MFG-10   Quality Management
P1  PLT-06   Configuration & Feature Flags
P3  INT-02   Data Migration Workbench
P1  PLT-07   Module Registry & Dependency Manager
P1  PLT-09   Numbering & Document Identity
P1  PLT-10   Localization & Translation
P1  PLT-11   Document Management
P1  PLT-12   Notification Management
P3  CRM-12   Customer Service
P1  PLT-13   Job Scheduling
P4  INV-03   Advanced Warehouse Management
P2  PLT-14   Search
P1  PLT-15   Observability & Operations Console
P1  PLT-16   Workflow & Approval Engine
P3  CRM-05   Pricing & Discount Engine
P3  CRM-03   Opportunity Management
P3  CRM-04   Quotation & Estimation
P2  FIN-03   Journal & Voucher Management
P2  FIN-04   Accounts Payable
P2  FIN-05   Accounts Receivable
P3  FIN-08   Expense Management
P3  FIN-14   Credit Management
P3  CRM-07   Sales Order Management
P3  CRM-08   Delivery & Fulfilment
P3  FIN-06   Sales Invoicing
P3  FIN-15   Collections Management
P3  CRM-11   Customer Statements & Dunning
P3  FIN-16   Dispute Management
P3  FIN-18   Withholding Tax
P2  FIN-28   Financial Close
P3  FIN-33   Accountant Collaboration
P4  INV-07   Stock Count & Adjustment
P2  ORG-02   Master Data Governance
P3  PRC-01   Purchase Requisition
P4  PRC-02   RFQ & Tendering
P3  PRC-04   Supplier Onboarding
P3  PRC-06   Purchase Order
P3  PRC-07   Goods Receipt
P4  INV-09   Landed Cost
P4  INV-17   Returns Management
P4  CRM-15   Warranty & Returns
P4  MFG-11   Inspection Management
P3  PRC-10   Invoice Matching
P3  FIN-07   Purchase Bills
P3  PRC-11   Payment Scheduling
```

## 7. Industry packs

| ID | Pack | Phase | Min edition |
|---|---|---|---|
| `IPK-01` | Garments & Textiles (RMG) | P10 | biz |
| `IPK-02` | Trading & Distribution | P4 | starter |
| `IPK-03` | Import/Export & Trading | P9 | biz |
| `IPK-04` | Retail & Chain Stores | P8 | pro |
| `IPK-05` | E-commerce & Marketplaces | P8 | biz |
| `IPK-06` | Discrete, Process, Repetitive, Batch & Job-Shop Manufacturing | P5 | biz |
| `IPK-07` | Construction & Infrastructure | P9 | biz |
| `IPK-08` | Real Estate Development & Property Management | P9 | biz |
| `IPK-09` | Healthcare (Hospital / Clinic / Diagnostic) | P10 | ent |
| `IPK-10` | Education (School / College / University / Madrasah / Technical) | P10 | ent |
| `IPK-11` | NGO / INGO / Non-profit | P10 | ent |
| `IPK-12` | Microfinance Institutions | P10 | ent |
| `IPK-13` | Hospitality (Hotels & Resorts) | P10 | biz |
| `IPK-14` | Restaurants & Food Service | P10 | biz |
| `IPK-15` | Agriculture, Poultry, Dairy & Agro-processing | P10 | biz |
| `IPK-16` | Logistics, Freight & 3PL | P9 | biz |
| `IPK-17` | Pharmaceuticals & Chemicals | P10 | ent |
| `IPK-18` | Telecom & Utilities | P10 | ent |
| `IPK-19` | Professional Services | P7 | pro |
| `IPK-20` | Public-Sector Suppliers & Project Contractors | P10 | ent |

