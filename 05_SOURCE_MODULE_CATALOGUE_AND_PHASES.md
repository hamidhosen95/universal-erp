# MODULE CATALOGUE · DEPENDENCY MATRIX · PHASING

### Companion to `00_MASTER_PROMPT.md` · UNIVERSAL ERP

**Legend** --- Tier: dependency depth (0 = foundation, 4 = derived).
Priority: P0 blocker, P1 first release, P2 second release, P3 long tail.

------------------------------------------------------------------------

## 1. PLATFORM (Tier 0)

  ---------------------------------------------------------------------------------------
  Module            Core capabilities                 Deps              Pri
  ----------------- --------------------------------- ----------------- -----------------
  Tenancy &         Tenant CRUD, plans, isolation     ---               P0
  Provisioning      model (RLS/schema/DB),                              
                    provisioning, per-tenant                            
                    migrations, limits, ops console                     

  Identity & Access Users, SSO (SAML/OIDC), SCIM, MFA Tenancy           P0
                    (TOTP/WebAuthn), sessions,                          
                    devices, step-up auth,                              
                    impersonation w/ audit                              

  Authorization     RBAC + ABAC, roles, permission    Identity          P0
                    sets, field-level perms, RLS                        
                    policies, SoD conflict matrix                       

  Audit & Event Log Append-only, before/after         Tenancy, Identity P0
                    snapshots, correlation IDs,                         
                    tamper-evident chaining,                            
                    retention                                           

  Configuration &   Effective-dated config,           Tenancy           P0
  Feature Flags     per-tenant overrides,                               
                    config-as-code export/import,                       
                    transport/promotion, flags                          

  Numbering Engine  Sequences per                     Tenancy, Org      P0
                    company/branch/year/type, legal                     
                    integrity, gap report, locking                      

  Master Data       Duplicate detection, merge/split  Tenancy           P1
  Governance        w/ audit, stewardship, approval                     
                    on master changes, data-quality                     
                    dashboards                                          

  i18n &            Locales, translations (UI +       Tenancy           P0
  Localization      data), RTL, formats, fiscal                         
  Framework         calendars, currency & UoM                           
                    registries, country-pack loader                     

  Files & DMS       Versioned objects, virus scan,    Tenancy           P0
                    checksum, ACL, retention & legal                    
                    hold, S3/MinIO                                      

  Notification      Templates, localization,          Tenancy           P0
  Engine            in-app/email/SMS/push/WhatsApp,                     
                    escalation, digests, quiet hours,                   
                    delivery log                                        

  Job Scheduling    Cron/interval/event jobs,         Tenancy           P0
                    idempotency, retry/backoff, DLQ,                    
                    distributed locks, monitoring                       
                    console                                             

  Search            Federated index,                  Tenancy, Files    P1
                    permission-filtered, OCR text,                      
                    synonyms, recent/saved searches                     

  Observability     Structured logs, OpenTelemetry    ---               P0
                    traces/metrics,                                     
                    Prometheus/Grafana/Loki,                            
                    alerting, SLO dashboards                            
  ---------------------------------------------------------------------------------------

------------------------------------------------------------------------

## 2. ORGANIZATION & MASTER DATA (Tier 1)

  -----------------------------------------------------------------------------------------
  Module            Core capabilities                   Deps              Pri
  ----------------- ----------------------------------- ----------------- -----------------
  Organization      Group/Holding → Legal Entity →      Platform          P0
  Structure         Company → BU/Division → Branch →                      
                    Department → Cost Center → Profit                     
                    Center → Project → Warehouse →                        
                    Location → Bin, all effective-dated                   

  Party Master      Customers, suppliers, employees,    Org               P0
                    banks, contacts, addresses, tax                       
                    IDs, payment terms, hierarchies,                      
                    categories, credit profile                            

  Product Master    Items, variants, categories,        Org, UoM          P0
                    attributes, SKU/barcode/GS1, UoM &                    
                    conversions, packaging hierarchy,                     
                    catch-weight, shelf-life, tax/hs                      
                    category, valuation class                             

  Dimensions        Unlimited user-defined analytic     Org               P0
                    dimensions, defaults, hierarchies,                    
                    dimension-level reporting                             

  Calendars         Fiscal year variants, posting       Org               P0
                    periods (incl. 13th period),                          
                    holidays, business calendars                          

  Currency & FX     Currencies, rate types, rate        Org               P0
                    tables, feeds, manual override w/                     
                    approval, revaluation                                 

  Price Lists       Base/sales/purchase lists, breaks,  Product, Currency P1
                    currency, validity, cost-plus,                        
                    margin floors                                         

  Approval          Authority matrix by                 Org, Workflow     P0
  Authority (DOA)   amount/role/dimension/department,                     
                    effective-dated                                       
  -----------------------------------------------------------------------------------------

------------------------------------------------------------------------

## 3. CORE ENGINES (Tier 2)

  ----------------------------------------------------------------------------------------
  Module            Core capabilities                  Deps              Pri
  ----------------- ---------------------------------- ----------------- -----------------
  **Accounting      COA, books, account determination  Org, Dimensions,  P0
  Engine**          rules w/ precedence + simulation,  Currency          
                    JE/voucher engine, reversal,                         
                    clearing/settlement, period                          
                    control, close checklist, parallel                   
                    posting                                              

  Posting Rules     Config UI + versioning + dry-run   Accounting Engine P0
  Designer          test harness for account                             
                    determination                                        

  Tax Determination Rule packs per jurisdiction,       Currency, Org,    P0
  Engine            effective-dated, source-cited,     Product           
                    review-gated; reverse charge,                        
                    exemptions, withholding, reporting                   
                    codes                                                

  Valuation &       FIFO / Weighted Avg / Standard /   Product, Currency P0
  Costing Engine    Specific / (LIFO where legal),                       
                    stock value ledger, cost                             
                    components, landed cost                              
                    allocation, variance decomposition                   

  Allocation Engine Assessment/distribution cycles,    Accounting        P1
                    step-down & reciprocal,            Engine,           
                    statistical keys, driver-based,    Dimensions        
                    traceable                                            

  Workflow Engine   Designer,                          Identity, Auth,   P0
                    sequential/parallel/conditional,   Org               
                    amount/role/dimension routing,                       
                    delegation, escalation + SLA,                        
                    maker-checker, SoD, versioning,                      
                    simulation                                           

  Consolidation     Ownership structure, elimination   Accounting Engine P2
  Engine            rules, FX translation (CTA), NCI,                    
                    goodwill, equity method, scope                       
                    management                                           

  Commitment /      Budgets, versions, encumbrance,    Accounting        P1
  Budgetary Control funds availability check,          Engine,           
                    tolerance, hard/soft block         Dimensions        

  Revenue           Performance obligations, SSP       Accounting Engine P1
  Recognition (IFRS allocation, PoC, contract                            
  15)               assets/liabilities, modifications,                   
                    disclosures                                          

  Reporting &       Report builder/designer, layouts,  Platform          P1
  Output Engine     scheduling, export                                   
                    (Excel/PDF/CSV/JSON/XBRL-ready),                     
                    digital signature, label/ZPL                         
                    templates                                            
  ----------------------------------------------------------------------------------------

------------------------------------------------------------------------

## 4. OPERATIONAL MODULES (Tier 3)

  -----------------------------------------------------------------------------------------------
  Module            Core capabilities                         Deps              Pri
  ----------------- ----------------------------------------- ----------------- -----------------
  General Ledger &  JV/PV/RV/Contra/Adjustment, recurring +   Accounting Engine P0
  Vouchers          auto-reversal, accruals, drafts, mass                       
                    posting, drill-down                                         

  Accounts Payable  Supplier invoices                         GL, Procurement   P0
                    (PO/non-PO/self-billed/recurring), 3-way                    
                    & 4-way match w/ tolerances, debit notes,                   
                    advances, retention, payment proposals,                     
                    clearing, aging                                             

  Accounts          Invoices, credit notes, receipts,         GL, Sales         P0
  Receivable        advances, deposits, open-item clearing,                     
                    refunds, dunning, disputes, ECL                             
                    provisioning, aging                                         

  Cash & Bank       Cash/bank books, cheque books, **PDC**,   GL                P0
                    deposits, transfers, petty cash/imprest,                    
                    statement import, auto-matching,                            
                    reconciliation                                              

  Treasury          Cash position & forecast,                 GL, Bank          P2
                    facilities/limits (OD/LC/BG/loan),                          
                    drawdown & repayment, interest accrual,                     
                    debt schedule, guarantees, FX deals &                       
                    hedging, investments                                        

  Procurement       PR, RFQ/e-Tender, quotations &            Inventory,        P0
                    comparison, PO/contracts/blanket +        Workflow, Tax     
                    releases, GRN, inspection, returns,                         
                    supplier scorecard, vendor portal,                          
                    subcontract                                                 

  Sales & CRM       Leads, opportunities, pipeline,           Inventory,        P0
                    quotations, sales orders, credit check,   Workflow, Tax     
                    delivery/challan, invoices, returns,                        
                    commissions, customer portal, campaigns                     

  Credit Control    Limits, dynamic exposure (AR + open       AR, Sales         P1
                    orders/deliveries), scoring, blocking,                      
                    reviews, committee workflow                                 

  Inventory &       Stock ledger,                             Valuation,        P0
  Warehouse         receipts/issues/transfers/adjustments,    Workflow          
                    batches/serials/expiry, bins,                               
                    putaway/picking/waves, counts,                              
                    reservations/ATP, kitting, scrap,                           
                    consignment, RMA                                            

  Subscription      Plans, proration, mid-term changes,       AR, RevRec        P2
  Billing           co-termination, usage metering & rating,                    
                    dunning, MRR/ARR metrics, rev-rec                           
                    integration                                                 

  POS / Retail      Terminals, offline-first sync, scanning,  Inventory, Sales  P2
                    promotions/loyalty/gift cards, tender                       
                    mgmt, end-of-day, returns, replenishment                    

  Service & Field   Tickets/helpdesk, SLA, warranty/AMC       Sales, Inventory, P2
  Service           contracts, dispatch & scheduling, mobile  HR                
                    app, parts, sign-off, service                               
                    profitability                                               

  HR Core           Employee lifecycle, positions, documents, Org, Workflow     P1
                    ESS/MSS, org chart, headcount vs budget                     

  Time & Attendance Shifts/rosters, calendars, biometric      HR Core           P1
                    integration, regularization, leave                          
                    (accrual/carry-forward/encashment),                         
                    overtime, geo-fence/field attendance                        

  Payroll           Structures, components, retro & arrears,  HR, Time, GL      P1
                    loans/advances, bonus, statutory                            
                    (PF/gratuity/WPPF/tax), multi-country                       
                    plugins, final settlement, GL posting +                     
                    allocation                                                  

  Talent            ATS, onboarding, goals/appraisal,         HR Core           P3
                    competency matrix, LMS, succession,                         
                    surveys, offboarding                                        

  Fixed Assets      Register, CWIP/capitalization, transfers, GL, Inventory     P1
                    depreciation (multi-book incl. tax),                        
                    revaluation, impairment, disposal,                          
                    verification campaigns, insurance                           

  Lease Accounting  Lease data, discount rate, ROU &          Fixed Assets, GL  P2
  (IFRS 16)         liability schedule,                                         
                    modifications/remeasurements, exemptions,                   
                    disclosures                                                 

  EAM / Maintenance Asset hierarchy, PM                       Fixed Assets,     P2
                    (time/meter/condition), predictive,       Inventory,        
                    breakdown, work orders, permits-to-work,  Procurement       
                    spare parts, calibration,                                   
                    downtime/MTBF/MTTR                                          

  Projects & PSA    WBS, budget/baseline/forecast, Gantt +    GL, HR,           P2
                    CPM + dependencies, resource              Procurement,      
                    loading/levelling, timesheets, expenses,  Inventory         
                    billing models, EVM, change orders,                         
                    subcontractor billing, retention                            

  Contract          Repository, obligations, milestones,      Projects, Files,  P2
  Management        amendments, renewals/alerts, claims,      Workflow          
                    guarantees, handover                                        

  Document          Versioning, ACL, retention, legal hold,   Files             P1
  Management        full-text, workflows                                        

  Travel & Expense  Requests/advances, claims, policy engine  HR, Workflow, GL  P2
                    (rule-based violations), corporate card                     
                    feed, receipt OCR, approval,                                
                    reimbursement, GL                                           

  Logistics & Fleet Vehicles/drivers/trips, consignment       Inventory,        P2
                    notes, freight contracts & billing,       Procurement       
                    fuel/toll/GPS, POD, weighbridge, 3PL                        
                    client billing, tyre/battery lifecycle                      

  Quality           Control/inspection plans, AQL sampling,   Inventory,        P1
  Management        inspection lots & characteristics, NCR →  Manufacturing,    
                    CAPA, supplier quality, CoA,              Procurement       
                    hold/release/quarantine, genealogy &                        
                    recall                                                      

  Manufacturing     BOM (multi-level, versioned, phantom,     Inventory,        P1
                    ECO/ECN), routings, work centers,         Procurement,      
                    demand/MPS/MRP, capacity (RCCP/CRP),      Costing, Quality  
                    production/work orders, material issue +                    
                    backflush, WIP, confirmations,                              
                    co/by-products, variance settlement, OEE,                   
                    MES/IoT hooks, tooling                                      

  Risk & Internal   Risk register & heat map, controls        Platform,         P3
  Audit             library, audit plan/program/workpapers,   Workflow          
                    findings & CAPA, follow-up, committee                       
                    reporting                                                   

  Legal &           Case/litigation tracker, licences &       Workflow, Files   P2
  Compliance        permits with expiry, regulatory calendar,                   
                    compliance checklists, statutory                            
                    registers, filings history                                  

  ESG &             Energy/utility meters, emissions Scope    EAM, Inventory    P3
  Sustainability    1--3, water/effluent, waste registers,                      
                    targets & reporting (GRI/ISSB-aligned                       
                    structure)                                                  

  Governance &      Entity registers                          Org, Files,       P3
  Board             (directors/shareholders/charges/related   Workflow          
                    parties), board & meeting management,                       
                    minutes, resolutions, delegations                           

  Knowledge Base    Articles, versioning, search, feedback,   Files, Search     P3
                    self-service portal                                         

  Helpdesk /        Intake channels, categories, SLA,         Workflow          P3
  ITSM-lite         assignment, knowledge deflection, CSAT                      

  Franchise &       Franchise master, royalty & commission    AR, Sales         P3
  Royalty           calculation, reporting, settlements                         
  -----------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## 5. INDUSTRY PACKS (Tier 4 --- thin layers on shared modules)

  --------------------------------------------------------------------------------------------
  Pack              Key added artefacts                 Depends on        Pri
                                                                          (market-dependent)
  ----------------- ----------------------------------- ----------------- --------------------
  Garments &        Buyer/style/SCS matrix, costing     Manufacturing,    P1 if RMG
  Textiles (RMG)    sheet & consumption, T&A,           Inventory,        
                    fabric/trim BOM,                    Quality,          
                    cutting/sewing/finishing/packing,   Import/Export     
                    SMV/IE, DHU, buyer-compliance                         
                    checklists, bonded warehouse & UT,                    
                    export docs                                           

  Import / Export & LC lifecycle                        Procurement,      P1
  Trading           (import/export/B2B/UPAS),           Sales, Inventory, 
                    LCAF/EXP/ERQ, HS codes, customs &   Treasury          
                    BOE, AIT/ATV, landed cost, shipment                   
                    tracking, incentives/drawback                         

  Construction &    BOQ, RA bill + measurement book,    Projects,         P1
  Infrastructure    deductions/recoveries,              Procurement,      
                    subcontractor billing, plant &      Inventory         
                    machinery, progress & S-curve, WIP                    
                    valuation                                             

  Real Estate       Land & JV/landowner share, unit     Projects, AR, CRM P1
                    inventory & status,                                   
                    booking/installments/dues interest,                   
                    customer ledger,                                      
                    registration/mutation, snag list,                     
                    handover, facility AMC                                

  Healthcare        Patient/MRN, appointments, OPD/IPD, Inventory, AR,    P1
                    EMR, ICD-10, lab/LIS,               HR, EAM           
                    radiology/DICOM, pharmacy, bed/OT,                    
                    packages, TPA/claims, consent &                       
                    break-glass, HL7/FHIR                                 

  Education         Admissions, SIS, curriculum,        AR, HR/Payroll,   P1
                    timetable solver, attendance,       EAM               
                    exams/grading/GPA, fees &                             
                    scholarships, library, hostel,                        
                    transport, portals, MPO payroll                       

  NGO / INGO        Donors, grants, fund accounting &   Projects,         P1
                    restriction rules,                  Finance,          
                    allocation/indirect cost rate,      Procurement       
                    budgets & burn, beneficiaries,                        
                    field ops, M&E logframe, donor                        
                    reports                                               

  Microfinance      Groups/centers, savings, loan       AR/loans ledger,  P1 if MFI
  (MFI)             products & schedules, disbursement, Finance, HR       
                    collection sheets, PAR,                               
                    rescheduling, write-off,                              
                    provisioning, regulatory returns                      

  Retail /          Store hierarchy, POS,               Inventory, Sales, P2
  Supermarket       replenishment, planogram,           POS               
                    markdowns, shrinkage, loyalty                         

  Hospitality       Rooms, rate plans, reservations &   AR, Inventory, HR P2
  (Hotel)           channel manager, front desk & night                   
                    audit, housekeeping, F&B, banquet,                    
                    guest ledger                                          

  Restaurants / F&B Recipes & menu engineering, food    Inventory, POS    P2
                    cost variance, KOT, table mgmt,                       
                    aggregator integration                                

  Agriculture &     Plots/crop cycles, livestock        Inventory,        P2
  Agro              batches (FCR/mortality/withdrawal), Manufacturing,    
                    milk quality pricing, cold storage, Quality           
                    contract farming, traceability,                       
                    weighbridge                                           

  Logistics & 3PL   Jobs/consignments, tariff engine,   Fleet, AR         P2
                    track & trace, 3PL billing, claims                    

  Pharma & Chemical eBR/BMR, formula w/ potency,        Manufacturing,    P2
                    serialization & aggregation,        Quality,          
                    deviation/change control,           Inventory         
                    validation lifecycle, controlled                      
                    substances, stability                                 

  Professional      Engagements, resource pool &        Projects, HR, AR  P2
  Services          utilization, timesheets, WIP,                         
                    realization/write-off, retainer,                      
                    trust accounts                                        

  Telecom &         Subscribers, plans, provisioning,   Subscription      P3
  Utilities         usage/metering/rating, bill run,    Billing, EAM      
                    dunning/suspension, interconnect                      
                    settlement, revenue assurance,                        
                    network assets                                        

  Public            Tender notices, EMD/security, rate  Procurement,      P2
  Procurement       quoting, work orders, performance   Projects, Legal   
  (e-GP)            security, bill submission, PPR                        
                    compliance                                            
  --------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## 6. INTELLIGENCE LAYER (Tier 4, read-only)

  ---------------------------------------------------------------------------------
  Module            Capabilities                Deps              Pri
  ----------------- --------------------------- ----------------- -----------------
  Analytics         CDC from OLTP → warehouse → All               P1
  Warehouse         dbt models, freshness SLAs                    

  Semantic /        One definition per KPI      Warehouse         P1
  Metrics Layer     (Appendix B), reuse across                    
                    dashboards/AI                                 

  Dashboards &      Role/industry dashboards,   Semantic layer    P1
  Report Builder    drill-down/drill-through,                     
                    scheduled delivery, RLS                       

  AI Assistants     NL query, JE suggestions,   Semantic layer,   P2
                    OCR, recon assistance,      all services via  
                    anomaly/duplicate           API               
                    detection, forecasting,                       
                    risk scoring, variance                        
                    narration, predictive                         
                    maintenance                                   

  AI Governance     Prompt versioning + evals,  AI                P2
                    ACL-filtered RAG, PII                         
                    redaction, budgets, usage                     
                    telemetry, audit log,                         
                    human-approval gate                           
  ---------------------------------------------------------------------------------

------------------------------------------------------------------------

## 7. COMMERCIAL & OPS LAYER (separate from the transaction engine)

  -----------------------------------------------------------------------------------
  Module            Capabilities                  Deps              Pri
  ----------------- ----------------------------- ----------------- -----------------
  Entitlement       Plans, seats, modules, usage  Tenancy           P2
  Service           counters                                        
                    (documents/API/AI/storage),                     
                    enforcement API                                 

  Billing &         Invoicing, tax on sale,       Entitlement       P2
  Subscription      gateway integration, dunning,                   
  (own)             proration on                                    
                    upgrade/downgrade                               

  Licensing         Signed license file, offline  Entitlement       P2
  (on-prem)         validation, hardware                            
                    fingerprint, grace period,                      
                    expiry warnings                                 

  Tenant Ops        Provisioning, health,         Platform,         P2
  Console           migrations & version skew,    Entitlement       
                    flags, impersonation w/                         
                    audit, incidents                                

  Partner /         Partner portal,               Entitlement       P3
  Marketplace       certification, listings,                        
                    revenue share                                   
  -----------------------------------------------------------------------------------

------------------------------------------------------------------------

## 8. DEPENDENCY TIERS (enforced in CI)

    Tier 0  Platform          (tenancy, identity, authz, audit, config, numbering, i18n, files, notify, jobs, search, observability)
       ↓
    Tier 1  Org & Master Data (org, party, product, dimensions, calendars, currency, price lists, DOA)
       ↓
    Tier 2  Core Engines      (accounting/posting, tax, valuation/costing, allocation, workflow, consolidation, budgetary control, rev-rec, reporting)
       ↓
    Tier 3  Operational       (GL, AP, AR, bank, treasury, procurement, sales/CRM, inventory, HR, payroll, assets, projects, manufacturing, quality, EAM, logistics, service)
       ↓
    Tier 4  Derived           (industry packs, BI/AI — read-only consumers of lower tiers)
       ↕
    Side    Commercial/Ops    (entitlement, billing, licensing, ops console) — must never be a dependency of the transaction path

**CI checks:** (1) no import from a higher tier; (2) no cross-module
table access; (3) no cycles; (4) every tenant-scoped table has
`tenant_id` + RLS policy; (5) no `float` money columns; (6) no module
imports the entitlement service in a posting path.

------------------------------------------------------------------------

## 9. SUGGESTED BUILD ORDER INSIDE PHASE 1--2 (critical path)

1.  Platform: tenancy + identity + RBAC/ABAC + audit + config +
    numbering + i18n
2.  Org & master data: entity tree, party, product, UoM, currency,
    dimensions, calendars
3.  COA + posting-rule engine + voucher engine + period control **+ a
    simulation endpoint**
4.  Invariant test harness (debits=credits, period lock, sequence
    integrity) --- **before** AP/AR
5.  Workflow engine + approval inbox + DOA
6.  GL + vouchers + trial balance + basic statements
7.  AP + AR + bank + reconciliation
8.  Close process (soft close → hard close → year-end) with checklist

Only after step 8 is proven do Procurement/Sales/Inventory/Payroll get
built --- they are pure producers of accounting events.

------------------------------------------------------------------------

## 10. SAMPLE EPIC BACKLOG (Phase 0--2, illustrative granularity)

  -----------------------------------------------------------------------
  Epic                    Stories (abbrev.)       Acceptance
  ----------------------- ----------------------- -----------------------
  E01 Tenant provisioning Create tenant, choose   2 tenants live,
                          plan, assign isolation  isolation tests green
                          model, run migrations,  
                          seed config             

  E02 Auth &              Login, MFA, SSO, roles, Permission matrix test
  authorization           permission sets, ABAC   suite green
                          rules, RLS policies,    
                          SoD matrix              

  E03 Audit & event log   Append-only log,        Tamper check +
                          before/after,           immutability test
                          correlation ID, UI      
                          viewer, retention       
                          policy                  

  E04 Numbering           Sequence definition,    10k concurrent
                          allocation under        allocations, no
                          concurrency, gap        duplicates/gaps
                          report, legal integrity 

  E05 Org model           Entity tree CRUD,       As-of report
                          effective dating, as-of reproducible
                          queries, intercompany   
                          flags                   

  E06 Posting engine      Rule table +            200 rule scenarios, 0
                          precedence +            unbalanced
                          simulation + posting +  
                          reversal + clearing     

  E07 Vouchers & GL       All voucher types,      Golden-file statements
                          recurring, accrual,     match reviewer-prepared
                          drill-down, TB, P&L, BS expected output

  E08 Period control      Periods, module-wise    Backdated posting
                          locks, prior-period     blocked test
                          permission, close       
                          checklist               

  E09 AP                  Invoices, 3-way match   E2E procure-to-pay to
                          w/ tolerance, advances, bank recon
                          payment proposal, aging 

  E10 AR                  Invoices, receipts,     E2E order-to-cash to
                          clearing, credit notes, deposit recon
                          dunning, ECL, aging     

  E11 Bank & PDC          Cheque books, PDC       10k-statement-line
                          cycle, statement        matching accuracy ≥
                          import, auto-match      agreed threshold
                          rules, recon            

  E12 Workflow            Designer, routing       15 routing scenarios
                          types, delegation,      incl. rejection &
                          escalation,             escalation
                          maker-checker,          
                          versioning              
  -----------------------------------------------------------------------

(Full backlog is generated in Phase 0 with estimates, owners, and
dependencies per module.)

------------------------------------------------------------------------

## 11. EFFORT REALITY CHECK (order-of-magnitude, indicative only)

  -----------------------------------------------------------------------
  Area                                Person-months (indicative, senior
                                      team)
  ----------------------------------- -----------------------------------
  Platform foundation (Tier 0)        12--18

  Org, master data, dimensions        6--9

  Accounting engine + GL + periods +  20--30
  close                               

  Tax engine + one country pack       10--16 (each additional country
                                      3--6)

  AP/AR/Bank/PDC/Treasury             14--20

  Procurement + Sales/CRM             16--24

  Inventory + warehouse + valuation   16--24

  Manufacturing + quality             20--32

  HR + payroll (one country)          16--24 (each additional payroll
                                      country 4--8)

  Assets + EAM                        10--16

  Projects + contracts + PSA          14--20

  BI + semantic layer + dashboards    10--16

  AI layer + governance               10--16

  SaaS/licensing/ops console          8--12

  One industry pack                   8--24 (RMG and healthcare are the
                                      largest)

  Hardening, DR, security, docs,      12--20
  training                            
  -----------------------------------------------------------------------

**Total full scope: several hundred person-months.** This is why Section
31 of the master prompt mandates a vertical slice: pick one industry +
one country + complete finance, prove it with two pilot customers, then
expand. Treat these numbers as hypotheses to be replaced by your own
estimates in Phase 0.
