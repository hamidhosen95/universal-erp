#!/usr/bin/env python3
"""Build the machine-readable UNIVERSAL ERP module catalogue.

Source of truth for the 187 functional modules of the master specification
(UNIVERSAL_ERP_MASTER_SPECIFICATION.md, Part III sections 1-11 and section 15).
This script is a *compiler*: it validates nothing, it only normalises the
compact authoring table below into catalogue/modules.json and
catalogue/industry_packs.json.  All semantic checks live in
tools/validate_catalogue.py so that the checks are testable and auditable.

Edit the table, run this script, then run tools/validate_catalogue.py.

Field meaning
-------------
n      : module number in the master specification (1..187) - traceability key
id     : stable module identifier used in code, ADRs, backlog and CI rules
name   : functional name as used in the master specification
tier   : dependency tier
         0 = platform services
         1 = organisation & master data
         2 = core engines (accounting, tax, costing, pricing, workflow)
         3 = operational modules
         4 = derived (analytics, AI, EPM, industry packs)
         S = side / commercial layer (never a dependency of the posting path)
phase  : planned release phase (P1..P13) per master spec section 26
pri    : 1 = required for first commercial release (v1.0 vertical slice),
         2 = required for second release, 3 = long tail / demand-led
ed     : minimum product edition (starter | pro | biz | ent)
deps   : direct functional dependencies (module ids). Forward references are
         permitted where a module consumes a later-numbered module's service;
         the validator proves the graph is still a DAG.
"""
from __future__ import annotations

import json
import pathlib

# (n, id, name, tier, phase, pri, edition, deps)
MODULES = [
    # ------------------------------------------------------------------ 1. Platform & administration
    (1, "PLT-01", "Tenant Provisioning & Lifecycle", 0, "P1", 1, "starter", []),
    (2, "PLT-02", "Identity & Access Management", 0, "P1", 1, "starter", ["PLT-01"]),
    (3, "PLT-03", "SSO / MFA / SCIM", 0, "P3", 1, "starter", ["PLT-02"]),
    (4, "PLT-04", "Authorization (RBAC/ABAC)", 0, "P1", 1, "starter", ["PLT-02"]),
    (5, "PLT-05", "Audit & Event Log", 0, "P1", 1, "starter", ["PLT-01", "PLT-02"]),
    (6, "PLT-06", "Configuration & Feature Flags", 0, "P1", 1, "starter", ["PLT-01"]),
    (7, "PLT-07", "Module Registry & Dependency Manager", 0, "P1", 1, "starter", ["PLT-06"]),
    (8, "PLT-08", "Licensing & Entitlements", "S", "P12", 3, "all", ["PLT-01", "PLT-06"]),
    (9, "ORG-01", "Organization Administration", 1, "P1", 1, "starter", ["PLT-01", "PLT-04", "PLT-05"]),
    (10, "PLT-09", "Numbering & Document Identity", 0, "P1", 1, "starter", ["PLT-01"]),
    (11, "PLT-10", "Localization & Translation", 0, "P1", 1, "starter", ["PLT-01"]),
    (12, "PLT-11", "Document Management", 0, "P1", 1, "starter", ["PLT-01", "PLT-05"]),
    (13, "PLT-12", "Notification Management", 0, "P1", 1, "starter", ["PLT-01", "PLT-10"]),
    (14, "PLT-13", "Job Scheduling", 0, "P1", 1, "starter", ["PLT-01"]),
    (15, "PLT-14", "Search", 0, "P2", 1, "starter", ["PLT-01", "PLT-11"]),
    (16, "PLT-15", "Observability & Operations Console", 0, "P1", 1, "starter", []),
    (17, "PLT-16", "Workflow & Approval Engine", 2, "P1", 1, "starter", ["PLT-01", "PLT-04", "ORG-01"]),
    (18, "ORG-02", "Master Data Governance", 2, "P2", 2, "starter", ["ORG-01", "PLT-16"]),

    # ------------------------------------------------------------------ 2. Financial management & accounting
    (19, "FIN-01", "Chart of Accounts", 1, "P2", 1, "starter", ["ORG-01", "PA-02"]),
    (20, "FIN-02", "General Ledger & Posting Engine", 2, "P2", 1, "starter", ["FIN-01", "PA-02", "PA-04", "PA-05", "PLT-05"]),
    (21, "FIN-03", "Journal & Voucher Management", 3, "P2", 1, "starter", ["FIN-02", "PLT-16"]),
    (22, "FIN-04", "Accounts Payable", 3, "P2", 1, "starter", ["FIN-02", "FIN-03", "PA-10"]),
    (23, "FIN-05", "Accounts Receivable", 3, "P2", 1, "starter", ["FIN-02", "FIN-03", "PA-10"]),
    (24, "FIN-06", "Sales Invoicing", 3, "P3", 1, "starter", ["FIN-05", "FIN-17", "CRM-07", "PA-07"]),
    (25, "FIN-07", "Purchase Bills", 3, "P3", 1, "starter", ["FIN-04", "PRC-07", "PRC-10"]),
    (26, "FIN-08", "Expense Management", 3, "P3", 1, "pro", ["FIN-04", "PA-10", "PLT-16"]),
    (27, "FIN-09", "Cash Management", 3, "P2", 1, "starter", ["FIN-02", "PA-02"]),
    (28, "FIN-10", "Bank Management", 3, "P2", 1, "starter", ["FIN-09", "PA-10"]),
    (29, "FIN-11", "Bank Reconciliation", 3, "P3", 1, "starter", ["FIN-10", "PA-07"]),
    (30, "FIN-12", "Treasury", 3, "P8", 3, "biz", ["FIN-10", "FIN-11", "PA-02"]),
    (31, "FIN-13", "Cheque & PDC Management", 3, "P3", 1, "starter", ["FIN-10", "PA-07"]),
    (32, "FIN-14", "Credit Management", 3, "P3", 1, "starter", ["FIN-05", "PA-10"]),
    (33, "FIN-15", "Collections Management", 3, "P3", 2, "pro", ["FIN-05", "FIN-14", "PLT-12"]),
    (34, "FIN-16", "Dispute Management", 3, "P3", 2, "pro", ["FIN-05", "PLT-16"]),
    (35, "FIN-17", "Tax Management & Determination", 2, "P2", 1, "starter", ["FIN-02", "PA-02", "PA-01", "PA-13"]),
    (36, "FIN-18", "Withholding Tax", 3, "P3", 1, "starter", ["FIN-17", "FIN-04"]),
    (37, "FIN-19", "Fixed Asset Accounting", 3, "P6", 2, "starter", ["FIN-02", "PRC-06", "FIN-17"]),
    (38, "FIN-20", "Depreciation Management", 3, "P6", 2, "starter", ["FIN-19", "PA-05"]),
    (39, "FIN-21", "Lease Accounting", 3, "P6", 3, "biz", ["FIN-19", "FIN-02"]),
    (40, "FIN-22", "Cost Accounting", 2, "P2", 1, "pro", ["FIN-02", "PA-04"]),
    (41, "FIN-23", "Product Costing", 2, "P5", 2, "biz", ["FIN-22", "PA-01", "PA-08"]),
    (42, "FIN-24", "Profitability Analysis", 2, "P7", 2, "pro", ["FIN-22", "PA-04"]),
    (43, "FIN-25", "Budgeting & Commitment Control", 2, "P3", 1, "pro", ["FIN-02", "PA-04", "PA-06"]),
    (44, "FIN-26", "Forecasting & FP&A", 3, "P11", 3, "biz", ["FIN-25", "FIN-32"]),
    (45, "FIN-27", "Revenue Recognition", 2, "P5", 2, "biz", ["FIN-02", "PA-04", "PA-05"]),
    (46, "FIN-28", "Financial Close", 3, "P2", 1, "starter", ["FIN-02", "PA-05", "FIN-03"]),
    (47, "FIN-29", "Intercompany Accounting", 2, "P6", 2, "biz", ["FIN-02", "ORG-01"]),
    (48, "FIN-30", "Financial Consolidation", 2, "P7", 3, "ent", ["FIN-29", "FIN-02", "PA-02"]),
    (49, "FIN-31", "Accounting Hub", 2, "P9", 3, "ent", ["FIN-02", "INT-01"]),
    (50, "FIN-32", "Financial Reporting", 3, "P2", 1, "starter", ["FIN-02", "PA-07", "FIN-01"]),
    (51, "FIN-33", "Accountant Collaboration", 3, "P3", 2, "pro", ["FIN-02", "PLT-11", "PLT-16"]),
    (52, "FIN-34", "Audit Schedules & Confirmations", 3, "P6", 3, "biz", ["FIN-32", "FIN-05", "FIN-04"]),

    # ------------------------------------------------------------------ 3. Procurement & supplier management
    (53, "PRC-01", "Purchase Requisition", 3, "P3", 1, "starter", ["ORG-02", "PA-01", "PLT-16", "PA-06"]),
    (54, "PRC-02", "RFQ & Tendering", 3, "P4", 2, "pro", ["PRC-01", "PLT-12"]),
    (55, "PRC-03", "Strategic Sourcing", 3, "P11", 3, "biz", ["PRC-02", "PRC-12"]),
    (56, "PRC-04", "Supplier Onboarding", 3, "P3", 1, "starter", ["PA-10", "ORG-02", "PA-09"]),
    (57, "PRC-05", "Supplier Portal", 3, "P6", 3, "biz", ["PRC-04", "PLT-03", "PLT-11"]),
    (58, "PRC-06", "Purchase Order", 3, "P3", 1, "starter", ["PRC-01", "PA-01", "CRM-05"]),
    (59, "PRC-07", "Goods Receipt", 3, "P3", 1, "starter", ["PRC-06", "INV-01"]),
    (60, "PRC-08", "Supplier Quality", 3, "P5", 3, "biz", ["PRC-07", "MFG-10"]),
    (61, "PRC-09", "Supplier Contract Management", 3, "P7", 2, "biz", ["PRC-04", "PRJ-11"]),
    (62, "PRC-10", "Invoice Matching", 3, "P3", 1, "starter", ["PRC-07", "FIN-04", "FIN-17"]),
    (63, "PRC-11", "Payment Scheduling", 3, "P3", 1, "starter", ["FIN-04", "FIN-09", "PA-06"]),
    (64, "PRC-12", "Spend Analytics", 3, "P11", 3, "biz", ["PRC-06", "FIN-04"]),
    (65, "PRC-13", "Services Procurement", 3, "P7", 2, "biz", ["PRC-01", "PRJ-01", "PRC-09"]),

    # ------------------------------------------------------------------ 4. Sales, CRM & customer operations
    (66, "CRM-01", "CRM (Customer Relationship Management)", 3, "P3", 1, "starter", ["PA-10", "PLT-04"]),
    (67, "CRM-02", "Lead Management", 3, "P3", 1, "starter", ["CRM-01"]),
    (68, "CRM-03", "Opportunity Management", 3, "P3", 1, "starter", ["CRM-02", "PA-01", "CRM-05"]),
    (69, "CRM-04", "Quotation & Estimation", 3, "P3", 1, "starter", ["CRM-03", "CRM-05", "FIN-17"]),
    (70, "CRM-05", "Pricing & Discount Engine", 2, "P3", 1, "starter", ["PA-01", "PA-02", "PA-10", "PLT-16"]),
    (71, "CRM-06", "Configure-Price-Quote", 3, "P5", 3, "biz", ["CRM-04", "PA-01", "MFG-01"]),
    (72, "CRM-07", "Sales Order Management", 3, "P3", 1, "starter", ["CRM-04", "CRM-05", "FIN-14", "INV-01"]),
    (73, "CRM-08", "Delivery & Fulfilment", 3, "P3", 1, "starter", ["CRM-07", "INV-01", "INV-02"]),
    (74, "CRM-09", "Subscription Billing", 3, "P6", 3, "biz", ["CRM-07", "FIN-27", "FIN-06"]),
    (75, "CRM-10", "Customer Portal", 3, "P6", 2, "pro", ["CRM-01", "PLT-03", "PLT-11", "FIN-05"]),
    (76, "CRM-11", "Customer Statements & Dunning", 3, "P3", 2, "pro", ["FIN-15", "FIN-05"]),
    (77, "CRM-12", "Customer Service", 3, "P3", 2, "pro", ["CRM-01", "PLT-12"]),
    (78, "CRM-13", "Helpdesk", 3, "P6", 3, "pro", ["CRM-12", "PLT-12", "HCM-01"]),
    (79, "CRM-14", "Field Service", 3, "P7", 3, "biz", ["CRM-13", "HCM-01", "INV-01", "PRJ-06"]),
    (80, "CRM-15", "Warranty & Returns", 3, "P4", 2, "pro", ["CRM-12", "INV-17", "FIN-05"]),
    (81, "CRM-16", "Loyalty & Customer Success", 3, "P10", 3, "biz", ["CRM-01", "CRM-12", "FIN-05"]),
    (82, "CRM-17", "Marketing Automation", 3, "P11", 3, "biz", ["CRM-02", "PLT-12"]),

    # ------------------------------------------------------------------ 5. Inventory, warehouse & supply chain
    (83, "INV-01", "Inventory Ledger", 3, "P3", 1, "starter", ["PA-01", "PA-03", "ORG-01", "FIN-02"]),
    (84, "INV-02", "Multi-Warehouse Management", 3, "P3", 1, "starter", ["INV-01", "ORG-01"]),
    (85, "INV-03", "Advanced Warehouse Management", 3, "P4", 3, "biz", ["INV-02", "INV-04", "PLT-13"]),
    (86, "INV-04", "Barcode & RFID", 3, "P4", 2, "pro", ["PA-01", "INV-01"]),
    (87, "INV-05", "Batch & Serial Tracking", 3, "P4", 2, "pro", ["INV-01", "PA-09"]),
    (88, "INV-06", "Expiry & Shelf-Life Control", 3, "P4", 2, "pro", ["INV-05", "INV-02"]),
    (89, "INV-07", "Stock Count & Adjustment", 3, "P4", 1, "starter", ["INV-02", "INV-08", "PLT-16"]),
    (90, "INV-08", "Inventory Valuation", 3, "P4", 1, "starter", ["INV-01", "FIN-02", "PA-01"]),
    (91, "INV-09", "Landed Cost", 3, "P4", 2, "pro", ["PRC-07", "INV-08", "FIN-04"]),
    (92, "INV-10", "Demand Planning", 3, "P5", 3, "biz", ["CRM-07", "INV-01"]),
    (93, "INV-11", "Supply Planning", 3, "P5", 3, "biz", ["INV-01", "INV-10", "MFG-01"]),
    (94, "INV-12", "Sales & Operations Planning", 3, "P5", 3, "ent", ["INV-10", "INV-11", "FIN-25"]),
    (95, "INV-13", "Material Requirements Planning", 3, "P5", 2, "biz", ["INV-11", "MFG-01", "MFG-02", "INV-01"]),
    (96, "INV-14", "Transportation Management", 3, "P7", 3, "biz", ["CRM-08", "PRC-07", "INV-02"]),
    (97, "INV-15", "Logistics & Freight", 3, "P7", 3, "biz", ["INV-14", "FIN-04"]),
    (98, "INV-16", "Distribution Management", 3, "P7", 3, "biz", ["INV-02", "CRM-08", "INV-14"]),
    (99, "INV-17", "Returns Management", 3, "P4", 2, "pro", ["INV-01", "FIN-05", "PRC-07"]),
    (100, "INV-18", "3PL Operations", 3, "P9", 3, "ent", ["INV-03", "INV-16"]),
    (101, "INV-19", "Import/Export Operations", 3, "P9", 3, "biz", ["PRC-06", "INV-09", "FIN-12", "PA-14"]),
    (102, "INV-20", "Customs & HS Classification", 3, "P9", 3, "biz", ["PA-01", "INV-19", "FIN-17"]),

    # ------------------------------------------------------------------ 6. Manufacturing & quality
    (103, "MFG-01", "Bill of Materials", 3, "P5", 2, "biz", ["PA-01", "PA-03"]),
    (104, "MFG-02", "Routing & Work Centres", 3, "P5", 2, "biz", ["MFG-01", "ORG-01", "PA-01"]),
    (105, "MFG-03", "Production Planning", 3, "P5", 2, "biz", ["MFG-01", "MFG-02", "INV-01"]),
    (106, "MFG-04", "Production Scheduling", 3, "P5", 3, "biz", ["MFG-03", "MFG-02"]),
    (107, "MFG-05", "Production Orders", 3, "P5", 2, "biz", ["MFG-03", "MFG-02", "INV-01", "FIN-02"]),
    (108, "MFG-06", "Manufacturing Execution", 3, "P5", 3, "biz", ["MFG-05", "PLT-13"]),
    (109, "MFG-07", "Subcontracting", 3, "P5", 3, "biz", ["MFG-05", "PRC-06", "INV-01"]),
    (110, "MFG-08", "WIP Management", 3, "P5", 2, "biz", ["MFG-05", "FIN-22"]),
    (111, "MFG-09", "Production Costing & Variance", 3, "P5", 2, "biz", ["MFG-08", "FIN-23"]),
    (112, "MFG-10", "Quality Management", 3, "P4", 2, "pro", ["PA-01", "PA-09", "INV-05"]),
    (113, "MFG-11", "Inspection Management", 3, "P4", 2, "pro", ["MFG-10", "PRC-07"]),
    (114, "MFG-12", "Non-Conformance & CAPA", 3, "P5", 3, "biz", ["MFG-11", "PLT-16"]),
    (115, "MFG-13", "OEE & Shop-Floor Analytics", 3, "P5", 3, "biz", ["MFG-06", "MFG-02"]),
    (116, "AST-01", "Maintenance Management", 3, "P6", 2, "pro", ["AST-02", "INV-01", "PLT-13"]),
    (117, "AST-02", "Plant & Equipment Management", 3, "P6", 2, "pro", ["FIN-19", "ORG-01", "INV-01"]),
    (118, "MFG-14", "Engineering Change Management", 3, "P5", 3, "biz", ["MFG-15", "MFG-01"]),
    (119, "MFG-15", "Product Lifecycle Management", 3, "P5", 3, "biz", ["PA-01", "PLT-11"]),
    (120, "MFG-16", "Environment, Health & Safety", 3, "P6", 3, "ent", ["MFG-05", "HCM-01", "PLT-16"]),

    # ------------------------------------------------------------------ 7. Projects & professional services
    (121, "PRJ-01", "Project Management", 3, "P7", 2, "pro", ["ORG-01", "PA-04", "PLT-16"]),
    (122, "PRJ-02", "Project Portfolio Management", 3, "P7", 3, "biz", ["PRJ-01", "FIN-25"]),
    (123, "PRJ-03", "WBS & Milestone Management", 3, "P7", 2, "pro", ["PRJ-01", "PA-05"]),
    (124, "PRJ-04", "Project Budgeting", 3, "P7", 2, "pro", ["PRJ-03", "FIN-25"]),
    (125, "PRJ-05", "Resource Planning", 3, "P7", 2, "pro", ["PRJ-03", "HCM-01", "HCM-02"]),
    (126, "PRJ-06", "Timesheets", 3, "P7", 2, "pro", ["HCM-01", "PRJ-03", "PA-04"]),
    (127, "PRJ-07", "Project Expense Management", 3, "P7", 2, "biz", ["PRJ-03", "FIN-08", "PRC-13"]),
    (128, "PRJ-08", "Project Costing", 3, "P7", 2, "pro", ["PRJ-03", "FIN-22", "PRJ-06", "PA-08"]),
    (129, "PRJ-09", "Project Billing", 3, "P7", 2, "biz", ["PRJ-03", "FIN-05", "FIN-27", "PRJ-08"]),
    (130, "PRJ-10", "Project Profitability", 3, "P7", 2, "biz", ["PRJ-08", "PRJ-09", "FIN-24"]),
    (131, "PRJ-11", "Contract Management", 3, "P7", 2, "biz", ["ORG-02", "PLT-16", "FIN-27"]),
    (132, "PRJ-12", "Professional Services Automation", 3, "P7", 3, "biz", ["PRJ-01", "PRJ-06", "PRJ-09", "CRM-03"]),

    # ------------------------------------------------------------------ 8. Human capital management
    (133, "HCM-01", "Employee Management", 3, "P6", 2, "starter", ["ORG-01", "PA-10", "PLT-11"]),
    (134, "HCM-02", "Organization & Position Management", 3, "P6", 2, "starter", ["ORG-01", "HCM-01"]),
    (135, "HCM-03", "Recruitment", 3, "P6", 3, "pro", ["HCM-01", "HCM-02"]),
    (136, "HCM-04", "Onboarding", 3, "P6", 3, "pro", ["HCM-03", "PLT-16"]),
    (137, "HCM-05", "Employee Self-Service", 3, "P6", 2, "starter", ["HCM-01", "PLT-03", "PLT-12"]),
    (138, "HCM-06", "Attendance", 3, "P6", 2, "starter", ["HCM-01", "HCM-08"]),
    (139, "HCM-07", "Leave", 3, "P6", 2, "starter", ["HCM-06", "PLT-16"]),
    (140, "HCM-08", "Shift & Roster", 3, "P6", 2, "starter", ["HCM-01", "HCM-02"]),
    (141, "HCM-09", "Payroll", 3, "P6", 2, "starter", ["HCM-06", "HCM-07", "FIN-02", "PA-05", "PA-13"]),
    (142, "HCM-10", "Compensation & Benefits", 3, "P6", 3, "pro", ["HCM-09", "HCM-02"]),
    (143, "HCM-11", "Performance Appraisal", 3, "P7", 3, "pro", ["HCM-01", "HCM-02"]),
    (144, "HCM-12", "Learning Management", 3, "P9", 3, "pro", ["HCM-01"]),
    (145, "HCM-13", "Talent Management", 3, "P9", 3, "biz", ["HCM-11", "HCM-02"]),
    (146, "HCM-14", "Workforce Planning", 3, "P11", 3, "biz", ["HCM-02", "FIN-25", "HCM-15"]),
    (147, "HCM-15", "HR Analytics", 3, "P7", 3, "pro", ["HCM-01", "HCM-09"]),

    # ------------------------------------------------------------------ 9. Digital business & customer engagement
    (148, "DGT-01", "Website Builder", 3, "P8", 3, "biz", ["PA-01", "PLT-10", "PLT-11"]),
    (149, "DGT-02", "E-commerce", 3, "P8", 3, "biz", ["DGT-01", "INV-01", "CRM-07", "FIN-06", "FIN-05"]),
    (150, "DGT-03", "Point of Sale", 3, "P8", 3, "pro", ["INV-01", "FIN-09", "PA-07", "CRM-01"]),
    (151, "DGT-04", "Marketplace Integration", 3, "P9", 3, "biz", ["DGT-02", "INT-01", "INV-01"]),
    (152, "DGT-05", "Email Marketing", 3, "P11", 3, "biz", ["CRM-17", "PLT-12"]),
    (153, "DGT-06", "SMS & Messaging", 3, "P6", 3, "pro", ["PLT-12", "CRM-01"]),
    (154, "DGT-07", "Marketing Automation (duplicate of #82)", 3, "P11", 3, "biz", ["CRM-17"]),
    (155, "DGT-08", "Events", 3, "P9", 3, "biz", ["CRM-01", "PLT-12"]),
    (156, "DGT-09", "Appointments", 3, "P9", 3, "pro", ["CRM-01", "HCM-01"]),
    (157, "DGT-10", "Surveys", 3, "P9", 3, "pro", ["CRM-01"]),
    (158, "DGT-11", "eLearning", 3, "P9", 3, "biz", ["HCM-12", "DGT-01"]),
    (159, "DGT-12", "Knowledge Base", 3, "P6", 3, "pro", ["PLT-11", "CRM-13"]),
    (160, "DGT-13", "Social Channel Integration", 3, "P11", 3, "biz", ["CRM-17", "INT-01"]),

    # ------------------------------------------------------------------ 10. Enterprise performance, governance & risk
    (161, "EPM-01", "Enterprise Performance Management", 4, "P11", 3, "ent", ["FIN-32", "FIN-25", "ANA-03"]),
    (162, "EPM-02", "Strategic Planning", 4, "P11", 3, "ent", ["EPM-01", "FIN-26"]),
    (163, "EPM-03", "Scenario Planning", 4, "P11", 3, "ent", ["EPM-02", "EPM-01"]),
    (164, "EPM-04", "Enterprise Risk Management", 3, "P12", 3, "ent", ["ORG-02", "PLT-16"]),
    (165, "EPM-05", "Governance & Compliance", 3, "P12", 3, "ent", ["EPM-04", "EPM-12", "PLT-11"]),
    (166, "EPM-06", "Internal Audit", 3, "P12", 3, "ent", ["EPM-05", "FIN-32", "PA-07"]),
    (167, "EPM-07", "Internal Controls & SoD", 3, "P12", 3, "ent", ["PLT-04", "EPM-05", "HCM-01"]),
    (168, "EPM-08", "Policy Management", 3, "P12", 3, "ent", ["PLT-11", "EPM-05", "PLT-16"]),
    (169, "EPM-09", "Legal & Case Management", 3, "P12", 3, "ent", ["PLT-11", "PLT-16", "PA-10"]),
    (170, "EPM-10", "Data Privacy Management", 3, "P12", 3, "ent", ["ORG-02", "PLT-05", "PLT-04"]),
    (171, "EPM-11", "ESG & Carbon Accounting", 3, "P12", 3, "ent", ["INV-01", "FIN-02", "PLT-13"]),
    (172, "EPM-12", "Regulatory Calendar & Compliance Tracker", 3, "P8", 2, "pro", ["ORG-01", "PLT-13", "PLT-12"]),

    # ------------------------------------------------------------------ 11. Analytics, AI & integration
    (173, "ANA-01", "Business Intelligence", 4, "P11", 3, "pro", ["FIN-32", "ANA-02", "ANA-03"]),
    (174, "ANA-02", "Enterprise Data Warehouse", 4, "P11", 3, "pro", ["INT-01", "PLT-01"]),
    (175, "ANA-03", "Semantic Metrics Layer", 4, "P11", 3, "pro", ["ANA-02"]),
    (176, "ANA-04", "Dashboard & Report Builder", 4, "P11", 3, "pro", ["ANA-01", "ANA-03", "PA-07"]),
    (177, "ANA-05", "Advanced Analytics", 4, "P11", 3, "biz", ["ANA-01", "ANA-03"]),
    (178, "ANA-06", "AI Business Assistant", 4, "P11", 3, "pro", ["ANA-03", "PLT-04", "PLT-05"]),
    (179, "ANA-07", "AI Finance Assistant", 4, "P11", 3, "biz", ["ANA-06", "FIN-32"]),
    (180, "ANA-08", "AI Procurement Assistant", 4, "P11", 3, "biz", ["ANA-06", "PRC-06"]),
    (181, "ANA-09", "AI Demand Forecasting", 4, "P11", 3, "biz", ["ANA-05", "INV-10"]),
    (182, "ANA-10", "OCR & Intelligent Document Processing", 4, "P11", 3, "pro", ["PLT-11", "ANA-06"]),
    (183, "ANA-11", "Anomaly Detection", 4, "P11", 3, "biz", ["ANA-05", "PLT-05"]),
    (184, "ANA-12", "Governed Process Automation", 4, "P11", 3, "biz", ["PLT-16", "ANA-06", "PLT-05"]),
    (185, "INT-01", "API & Integration Management", 1, "P1", 1, "starter", ["PLT-01", "PLT-04", "PLT-05"]),
    (186, "INT-02", "Data Migration Workbench", 1, "P3", 1, "starter", ["PLT-01", "PLT-06", "ORG-01"]),

    # ------------------------------------------------------------------ 12. Additional first-class engineering module (#187)
    (187, "ENG-01", "R&D Project Management & Product Development Costing", 3, "P7", 2, "biz",
     ["PRJ-01", "PRJ-03", "PRJ-04", "PRJ-06", "PRJ-08", "PA-04", "PA-08", "MFG-01", "MFG-15",
      "CRM-03", "PRC-01", "INV-01", "FIN-22", "PLT-16"]),
]

# ---------------------------------------------------------------------------
# Proposed prerequisite modules.
#
# These are NOT part of the 187-module baseline.  The Phase 0 review found that
# the catalogue contains functional modules but does not enumerate several
# shared engines and master-data domains that the master specification requires
# (see docs/reviews/MODULE_CATALOGUE_VALIDATION.md, findings CAT-GAP-001..014).
# They are recorded here - with explicit status - so that every module can
# declare its real prerequisite and so that the owner can approve or reject
# each addition.  Adding them silently would change the product baseline, which
# the working rules forbid.
# ---------------------------------------------------------------------------
PROPOSED = [
    ("PA-01", "Product & Catalogue Master Data", 1, "P1",
     "Item/variant/attribute master, SKU, GS1/barcode, UoM conversions, packaging hierarchy, "
     "catch-weight, shelf-life, HS/tax category, valuation class. Required by 40+ modules. "
     "Currently only implied by 'Master Data Governance' (#18), which is governance, not the master itself."),
    ("PA-02", "Currency & Exchange Rate Management", 1, "P1",
     "Currency registry, rate types (spot/average/closing/budget/customs/BOE), rate tables, feeds, "
     "override approval, revaluation inputs. Master spec section 10 engine #3; not in the 187 list."),
    ("PA-03", "Unit-of-Measure & Conversion Engine", 1, "P1",
     "Multi-UoM per product, catch-weight/dual UoM, packaging hierarchy, per-UoM precision and rounding. "
     "Master spec section 10 engine #4; not in the 187 list."),
    ("PA-04", "Analytic Dimensions & Cost Object Framework", 1, "P1",
     "User-defined dimensions, hierarchies, defaults, validation, dimension-level reporting, and the "
     "governed R&D Project ID dimension required from the finance foundation stage."),
    ("PA-05", "Fiscal Calendar & Posting Period Management", 1, "P1",
     "Fiscal year variants, posting periods incl. special periods, module-level open/close, "
     "prior-period permissions, close calendar. Financial Close (#46) is the process, not the calendar."),
    ("PA-06", "Approval Authority Matrix (Delegation of Authority)", 2, "P2",
     "Effective-dated authority limits by role/amount/dimension/department, used by workflow routing "
     "and commitment control. Listed in the source Tier-1 catalogue but absent from the 187."),
    ("PA-07", "Reporting & Document Output Engine", 1, "P2",
     "Report layouts, print/form designer, PDF/XLSX/CSV/JSON export, barcode/ZPL labels, digital "
     "signature, scheduled distribution. Dashboard & Report Builder (#176) is BI, not statutory output."),
    ("PA-08", "Allocation & Distribution Engine", 2, "P4",
     "Assessment/distribution cycles, step-down and reciprocal allocation, statistical keys, "
     "driver-based allocation, allocation audit. Master spec section 10 engine #13."),
    ("PA-09", "Data Quality & Validation Rule Engine", 2, "P2",
     "Declarative field/record/document validation, blocking vs warning, shared by UI and API. "
     "Master spec section 10 engine #14."),
    ("PA-10", "Party Master (Customers, Suppliers, Contacts, Banks)", 1, "P2",
     "Single party model with roles, addresses, tax IDs, payment terms, hierarchies, bank accounts, "
     "duplicate detection. AR/AP/CRM/procurement currently each depend on an unstated party master."),
    ("PA-11", "SaaS Metering, Billing & Subscription Management", "S", "P12",
     "Plans, seats, usage metering, proration, dunning, gateway integration, revenue schedules for "
     "UNIVERSAL ERP's own subscriptions. Licensing & Entitlements (#8) is enforcement only."),
    ("PA-12", "Tenant Operations Console & Migration Wave Runner", "S", "P12",
     "Internal console: provisioning, per-tenant migration version, canary migration waves, "
     "impersonation with reason, limits, usage. Observability (#16) does not cover tenant lifecycle ops."),
    ("PA-13", "Country Pack Framework & Localization Registry", 1, "P2",
     "Versioned, effective-dated, source-cited country packs; UNVERIFIED/VERIFIED review state; "
     "blocking of statutory output when a rule is unverified or expired. i18n (#11) is translation only."),
    ("PA-14", "Statutory Filing & E-Invoicing Gateway", 1, "P8",
     "Governed outbound submission surface for VAT/e-return, Mushak/e-invoice, customs and bank "
     "returns, with status tracking, retries and mandatory human approval before submission."),
]

INDUSTRY_PACKS = [
    ("IPK-01", "Garments & Textiles (RMG)", "P10", "biz"),
    ("IPK-02", "Trading & Distribution", "P4", "starter"),
    ("IPK-03", "Import/Export & Trading", "P9", "biz"),
    ("IPK-04", "Retail & Chain Stores", "P8", "pro"),
    ("IPK-05", "E-commerce & Marketplaces", "P8", "biz"),
    ("IPK-06", "Discrete, Process, Repetitive, Batch & Job-Shop Manufacturing", "P5", "biz"),
    ("IPK-07", "Construction & Infrastructure", "P9", "biz"),
    ("IPK-08", "Real Estate Development & Property Management", "P9", "biz"),
    ("IPK-09", "Healthcare (Hospital / Clinic / Diagnostic)", "P10", "ent"),
    ("IPK-10", "Education (School / College / University / Madrasah / Technical)", "P10", "ent"),
    ("IPK-11", "NGO / INGO / Non-profit", "P10", "ent"),
    ("IPK-12", "Microfinance Institutions", "P10", "ent"),
    ("IPK-13", "Hospitality (Hotels & Resorts)", "P10", "biz"),
    ("IPK-14", "Restaurants & Food Service", "P10", "biz"),
    ("IPK-15", "Agriculture, Poultry, Dairy & Agro-processing", "P10", "biz"),
    ("IPK-16", "Logistics, Freight & 3PL", "P9", "biz"),
    ("IPK-17", "Pharmaceuticals & Chemicals", "P10", "ent"),
    ("IPK-18", "Telecom & Utilities", "P10", "ent"),
    ("IPK-19", "Professional Services", "P7", "pro"),
    ("IPK-20", "Public-Sector Suppliers & Project Contractors", "P10", "ent"),
]

DOMAIN_NAMES = {
    "PLT": "Platform & Administration",
    "ORG": "Organization & Master Data",
    "FIN": "Financial Management & Accounting",
    "PRC": "Procurement & Supplier Management",
    "CRM": "Sales, CRM & Customer Operations",
    "INV": "Inventory, Warehouse & Supply Chain",
    "MFG": "Manufacturing & Quality",
    "AST": "Assets, Maintenance & Facilities",
    "PRJ": "Projects & Professional Services",
    "HCM": "Human Capital Management",
    "DGT": "Digital Business & Customer Engagement",
    "EPM": "Enterprise Performance, Governance & Risk",
    "ANA": "Analytics, AI & Integration",
    "INT": "Integration & Data Platform",
    "ENG": "Engineering, R&D & Product Development",
    "PA": "Proposed Prerequisite (not in 187 baseline)",
}


def build() -> None:
    root = pathlib.Path(__file__).resolve().parent
    modules = []
    seen = set()
    for n, mid, name, tier, phase, pri, ed, deps in MODULES:
        if mid in seen:
            raise SystemExit(f"duplicate id in authoring table: {mid}")
        seen.add(mid)
        modules.append({
            "n": n,
            "id": mid,
            "name": name,
            "domain": mid.split("-")[0],
            "domain_name": DOMAIN_NAMES[mid.split("-")[0]],
            "tier": tier,
            "phase": phase,
            "pri": pri,
            "edition": ed,
            "status": "PLANNED",
            "in_baseline": True,
            "deps": deps,
        })

    proposed = []
    for pid, name, tier, phase, rationale in PROPOSED:
        proposed.append({
            "id": pid,
            "name": name,
            "domain": "PA",
            "domain_name": DOMAIN_NAMES["PA"],
            "tier": tier,
            "phase": phase,
            "pri": 1,
            "edition": "all",
            "status": "PROPOSED_AWAITING_OWNER_APPROVAL",
            "in_baseline": False,
            "rationale": rationale,
            "deps": [],
        })

    packs = [{"id": i, "name": n, "phase": p, "edition": e, "status": "PLANNED", "in_baseline": True}
             for i, n, p, e in INDUSTRY_PACKS]

    doc = {
        "schema_version": "1.0.0",
        "generated_by": "catalogue/build_catalogue.py",
        "source_document": "UNIVERSAL_ERP_MASTER_SPECIFICATION.md v1.1 (Part III sections 1-11, 15)",
        "counts": {
            "baseline_functional_modules": len(modules),
            "proposed_prerequisites": len(proposed),
            "industry_packs": len(packs),
        },
        "modules": modules,
        "proposed_prerequisites": proposed,
        "industry_packs": packs,
    }

    out = root / "modules.json"
    out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out} ({len(modules)} modules, {len(proposed)} proposed, {len(packs)} packs)")


if __name__ == "__main__":
    build()
