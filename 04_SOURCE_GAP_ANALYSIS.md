# GAP ANALYSIS --- What Your Original Master Prompt Missed

### Companion to `00_MASTER_PROMPT.md` · UNIVERSAL ERP

Your brief was already unusually thorough. What follows is the delta:
the things that are either **absent**, **under-specified**, or
**risk-bearing by omission**, grouped by domain.

**Severity key** - 🔴 **MUST** --- the ERP is materially wrong,
unusable, or non-compliant without it. Blocks release. - 🟠 **SHOULD**
--- expected by real customers; schedule it before going to market. - 🟡
**NICE** --- differentiator or long-tail; backlog it.

------------------------------------------------------------------------

## A. Finance & Accounting depth

  --------------------------------------------------------------------------------------------------------------------------------------------------------------
  \#                Gap                                    Why it matters                                                                      Sev
  ----------------- -------------------------------------- ----------------------------------------------------------------------------------- -----------------
  A1                **Posting / account determination      This is the single component that makes one platform serve all industries. Without  🔴
                    rules engine** --- you said            a versioned                                                                         
                    "configurable posting rules" but never `(company, book, module, transaction, party, product, tax, dimension) → accounts`   
                    specified the mechanism                mapping table with precedence, simulation and tests, you hardcode accounts and      
                                                           every new industry requires code changes.                                           

  A2                **Multiple parallel books** (statutory Bangladesh and most jurisdictions need statutory vs group reporting; banks/NBFI and 🔴
                    / IFRS / management / tax / cash) with groups need parallel valuation.                                                     
                    mapping                                                                                                                    

  A3                **Dimension / analytic accounting**    Cost center + profit center alone won't do segment, donor, style, route, or branch  🔴
                    (user-defined dimensions on every      reporting. This is Odoo's "analytic accounts" / SAP's CO dimensions.                
                    line, dimension-level TB and P&L)                                                                                          

  A4                **Number sequences with legal          VAT/GST law in most countries requires unbroken invoice numbering. A gap can        🔴
                    integrity + gap reporting**            trigger penalties. Tally/QuickBooks users ask about this constantly.                

  A5                **Subledger ↔ GL reconciliation        You listed reconciliation as a *test*, but it must also be a *product feature*      🔴
                    reports** (AP, AR, inventory, bank,    finance teams run monthly.                                                          
                    tax, payroll, assets, projects ---                                                                                         
                    each reconcilable at any instant)                                                                                          

  A6                **Commitment accounting / funds        Government, NGOs, and any budget-controlled company cannot operate without it;      🔴
                    availability check** (encumbrance at   budgets alone are retrospective.                                                    
                    PR/PO/SO)                                                                                                                  

  A7                **Revenue recognition engine (IFRS 15  Completely absent from your list. Required for subscriptions, construction,         🔴
                    / ASC 606)** with contract             software, long-term service contracts.                                              
                    assets/liabilities, SSP allocation,                                                                                        
                    PoC                                                                                                                        

  A8                **Cost allocation engine**             Overhead cannot be allocated → no true product/project/branch profitability. SAP CO 🔴
                    (assessment/distribution cycles,       has had this for 40 years for a reason.                                             
                    step-down, reciprocal, statistical                                                                                         
                    keys, driver-based)                                                                                                        

  A9                **Accrual & deferral engine** with     You listed "accruals and prepayments" as a feature but not the scheduling engine    🔴
                    schedules and auto-reversal            behind it.                                                                          

  A10               **FX revaluation & translation**       You listed "foreign currency accounting" generically. Multi-currency without        🔴
                    (unrealized gain/loss, CTA, rate       revaluation produces wrong financials.                                              
                    types:                                                                                                                     
                    spot/average/closing/budget/customs)                                                                                       

  A11               **Expected credit loss / IFRS 9        Aging alone is not compliant.                                                       🟠
                    provisioning** on receivables                                                                                              

  A12               **Related-party disclosure (IAS 24) +  Statutory disclosure requirement; also an audit red flag.                           🟠
                    related-party register**                                                                                                   

  A13               **Financial statement notes            Statements without notes fail audit.                                                🟠
                    generator** (IAS/IFRS disclosure                                                                                           
                    templates, source-linked)                                                                                                  

  A14               **Standard audit file export (SAF-T /  Auditability is a buying criterion for enterprise; auditors will ask.               🟠
                    OECD), auditor role, working-paper                                                                                         
                    export**                                                                                                                   

  A15               **13th / special posting periods** for Standard practice; without it, audit adjustments get posted into a live month.      🟠
                    audit adjustments                                                                                                          

  A16               **Intercompany matching & elimination  "Intercompany accounting" needs the reconciliation workflow, not just the flag.     🔴
                    engine** (pairing, variance tolerance,                                                                                     
                    elimination JEs)                                                                                                           

  A17               **Consolidation mechanics**: ownership Your list said "consolidation" as one word. It's one of the largest subsystems in   🔴
                    %, acquisition/disposal, NCI,          any real ERP.                                                                       
                    goodwill, equity method, step                                                                                              
                    acquisition, translation                                                                                                   

  A18               **Deferred tax worksheet (IAS 12)**    Listed but under-specified; needs a designed computation, not a journal field.      🟠
                    with temporary-difference register                                                                                         

  A19               **Rounding policies**                  Multi-currency + tax rounding is the #1 source of off-by-one reconciliation breaks. 🔴
                    (document/line/tax/currency rounding                                                                                       
                    and a rounding-difference account)                                                                                         

  A20               **Period control granularity** (per    You listed period closing; you need the control model and the checklist engine.     🔴
                    module, soft/hard lock, prior-period                                                                                       
                    posting permission, close checklist                                                                                        
                    with blocking validations)                                                                                                 

  A21               **Bank/cashier accountability**: cash  Small and medium businesses in South Asia run on cash and cheques.                  🟠
                    book, imprest, cash count,                                                                                                 
                    cashier-wise responsibility                                                                                                

  A22               **Opening-balance migration model**    Go-live quality depends on it; see also K1.                                         🔴
                    (open items, not just balances)                                                                                            

  A23               **Recurring journal templates with     Ops basic; rent, utilities, insurance, subscriptions.                               🟠
                    auto-reversal + accrual schedules**                                                                                        

  A24               **Activity-based costing (ABC)**       Requested by manufacturers and hospitals for accurate service/product cost.         🟡
  --------------------------------------------------------------------------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## B. Treasury, cash, banking & credit

  -------------------------------------------------------------------------------------
  \#                Gap                   Why it matters              Sev
  ----------------- --------------------- --------------------------- -----------------
  B1                **Post-dated cheque   **Absent, and critical for  🔴
                    (PDC) management**    Bangladesh, Middle East,    
                    --- issue, receipt,   India.** A huge share of BD 
                    clearing, bounce,     trading                     
                    re-presentation,      receivables/payables are    
                    dishonour accounting  PDCs. Without it the        
                                          product is unusable there.  

  B2                **Cheque book         Same market reality.        🟠
                    management +                                      
                    MICR/cheque                                       
                    printing**                                        

  B3                **Payment file        Manual bank portals defeat  🔴
                    generation** (BEFTN,  the purpose of AP           
                    NPSB, RTGS for BD;    automation.                 
                    SEPA pain.001, NACHA,                             
                    BACS globally)                                    

  B4                **Bank statement      You listed bank             🔴
                    import formats**      reconciliation but not the  
                    (MT940, CAMT.053,     ingestion/matching          
                    OFX, CSV) +           machinery.                  
                    auto-matching rule                                
                    engine                                            

  B5                **Mobile financial    Mandatory for BD retail,    🟠
                    services              e-commerce, and             
                    reconciliation**      collections.                
                    (bKash, Nagad,                                    
                    Rocket)                                           

  B6                **Bank guarantees /   Construction,               🟠
                    performance bonds /   import/export, and tender   
                    LC limits & margin**  businesses live on          
                    tracking with expiry  guarantees.                 

  B7                **Cash pooling,       Treasury without these is a 🟠
                    hedging (forward/fx   bank-balance screen.        
                    deal),                                            
                    investment/deposit                                
                    ladder, debt schedule                             
                    with interest                                     
                    accrual**                                         

  B8                **Credit exposure =   You listed "credit          🟠
                    AR + open orders +    control"; the exposure      
                    open deliveries**,    model is what makes it      
                    blocking at           real.                       
                    order/delivery,                                   
                    credit committee                                  
                    workflow                                          

  B9                **Dunning engine**    Collections without dunning 🟠
                    (multi-level,         is a spreadsheet.           
                    multi-channel,                                    
                    fees/interest) +                                  
                    **dispute/deduction                               
                    management**                                      

  B10               **Bill of exchange /  Trade finance reality for   🟡
                    acceptance, LC        import businesses.          
                    retirement, trust                                 
                    receipts**                                        

  B11               **Positive pay /      Fraud control for           🟡
                    cheque confirmation** cheque-heavy markets.       

  B12               **Supplier            The single most common      🔴
                    bank-detail change    business-email-compromise   
                    control** with dual   fraud.                      
                    approval +                                        
                    notification to                                   
                    vendor                                            
  -------------------------------------------------------------------------------------

------------------------------------------------------------------------

## C. Tax, statutory & compliance

  ----------------------------------------------------------------------------------------
  \#                Gap                         Why it matters           Sev
  ----------------- --------------------------- ------------------------ -----------------
  C1                **Tax determination engine  "VAT/GST" as a bullet    🔴
                    spec** (inputs: dates, both hides the hardest part   
                    parties' registrations,     of localization.         
                    ship-from/ship-to, product                           
                    tax category, transaction                            
                    type, exemption certs,                               
                    reverse charge → outputs:                            
                    code, rate, base,                                    
                    recoverability, reporting                            
                    code)                                                

  C2                **Never hardcode rates;     You said "no hardcoded   🔴
                    every rate carries source   tax rates" but gave no   
                    citation + review status +  governance mechanism.    
                    effective dates**                                    

  C3                **E-invoicing / e-reporting Legally mandatory in a   🔴
                    connectors** (PEPPOL,       growing list of          
                    ZATCA, India IRN+QR/e-way   countries; absence is a  
                    bill, Malaysia, Italy SdI,  deal-breaker.            
                    Mexico CFDI, NBR as                                  
                    mandated) with IRN/QR                                
                    storage and cancellation                             
                    flows                                                

  C4                **Withholding (TDS/TCS) at  You listed withholding   🔴
                    line/payment level, on      tax but not the          
                    advances, with certificates per-payment mechanics    
                    and challans**              that consume 80% of the  
                                                effort.                  

  C5                **Tax on advance payments / Standard in BD and       🟠
                    advance received**          India; commonly missed,  
                                                causes audit findings.   

  C6                **Regulatory calendar       Compliance is a          🟠
                    engine** (due dates         scheduling problem, not  
                    computed from jurisdiction  a report problem.        
                    rules → owner → escalation                           
                    → filing evidence)                                   

  C7                **Appeals / litigation /    Tax disputes run for     🟡
                    assessment tracker**        years and need document  
                                                tracking.                

  C8                **Transfer pricing          Multinational customers  🟡
                    documentation +             require it.              
                    related-party policy                                 
                    register**                                           

  C9                **Statutory advisor review  Without a gate, wrong    🔴
                    gate** (`UNVERIFIED` /      statutory output ships   
                    `VERIFIED-MM-YYYY`)         silently. This is a      
                    blocking filing exports     safety-of-the-business   
                                                control.                 

  C10               **Bangladesh specifics you  Each is a real go/no-go  🔴
                    omitted**: AIT and ATV at   item for BD customers.   
                    import; minimum                                      
                    tax/turnover tax; Income                             
                    Year vs Assessment Year;                             
                    IY-specific payroll slabs;                           
                    treasury/bank challan                                
                    formats; e-TIN/e-return;                             
                    VAT Online status; Mushak                            
                    form set as a versioned                              
                    list; duty drawback;                                 
                    bonded-warehouse UT                                  
                    reconciliation;                                      
                    ERQ/encashment; cash                                 
                    incentive claims;                                    
                    BEFTN/NPSB/RTGS; e-GP/CPTU                           
                    tendering; RJSC filing                               
                    calendar;                                            
                    BSTI/BIDA/BEPZA/BSCIC/DoE                            
                    ECC where applicable                                 
  ----------------------------------------------------------------------------------------

------------------------------------------------------------------------

## D. Revenue: sales, CRM, retail, subscriptions

  ----------------------------------------------------------------------------------------------------
  \#                Gap                                          Why it matters      Sev
  ----------------- -------------------------------------------- ------------------- -----------------
  D1                **Pricing engine** (price lists by           You listed          🔴
                    customer/segment/quantity/period/currency,   "quotation" but not 
                    cost-plus, margin floors, contract pricing,  the engine that     
                    stackable/non-stackable discounts)           prices it. Every    
                                                                 trading company     
                                                                 needs multiple      
                                                                 price lists.        

  D2                **Price/discount override approval with      Leakage control;    🟠
                    margin impact**                              CFO requirement.    

  D3                **Subscription/recurring billing             You listed          🔴
                    mechanics**: proration, mid-term             "recurring billing" 
                    upgrade/downgrade, co-termination, usage     and "subscription   
                    metering & rating, dunning,                  management" without 
                    MRR/ARR/churn/NRR                            mechanics.          

  D4                **POS with offline-first sync** + barcode    Retail industry     🟠
                    scanning, promotions, loyalty, gift cards,   pack is unusable    
                    end-of-day reconciliation                    without a real      
                                                                 till.               

  D5                **E-commerce/OMS**: order orchestration,     E-commerce pack     🟡
                    sourcing rules, split shipment, marketplace  needs order         
                    connectors                                   orchestration, not  
                                                                 just a cart.        

  D6                **Rebates, trade spend & chargebacks**       FMCG/distribution   🟡
                                                                 margin reality.     

  D7                **Commission plans** (tiers, quotas,         Listed as "sales    🟡
                    accelerators, clawback, accrual + payout     commission"; needs  
                    posting)                                     the plan engine.    

  D8                **Returns/RMA & reverse logistics** with     Listed as "sales    🟠
                    reason codes and disposition                 return"; reverse    
                                                                 logistics is the    
                                                                 missing half.       

  D9                **Delivery/challan & shipment tracking with  Trading companies   🟠
                    POD**                                        bill from challan;  
                                                                 you omitted the     
                                                                 delivery document   
                                                                 lifecycle detail.   

  D10               **Incoterms and freight/insurance            Import/export       🟠
                    responsibility on orders**                   correctness.        
  ----------------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## E. Supply chain, inventory & procurement

  -------------------------------------------------------------------------------------------
  \#                Gap                                   Why it matters    Sev
  ----------------- ------------------------------------- ----------------- -----------------
  E1                **Bin/rack/shelf location management, You listed        🔴
                    putaway & picking strategies          multi-warehouse   
                    (FIFO/FEFO/zone/nearest), wave        but not warehouse 
                    picking, cartonization**              *operations*.     

  E2                **ATP / CTP (available-to-promise /   Order promising   🟠
                    capable-to-promise) and reservation   is core to        
                    strategies**                          distribution.     

  E3                **Consignment stock (vendor-owned at  Real in garments, 🟠
                    our site, ours at customer), VMI,     pharma, and       
                    dropship, subcontract/outside         retail; absent    
                    processing**                          from your list.   

  E4                **Catch-weight / dual UoM and         Food, steel,      🟠
                    packaging hierarchy                   yarn, and         
                    (pallet→case→each); GS1 barcodes &    chemical          
                    SSCC logistics labels**               businesses cannot 
                                                          be implemented    
                                                          without these.    

  E5                **Kitting/assembly, repacking,        Light             🟠
                    co/by-products, BOM explosion in      manufacturing and 
                    inventory**                           trading both need 
                                                          it.               

  E6                **Negative-stock policy               Small traders     🟠
                    configuration** (block vs allow with  require "allow";  
                    revaluation at receipt)               auditors require  
                                                          control. Make it  
                                                          configurable per  
                                                          company.          

  E7                **Inventory reserve postings**        You listed        🟠
                    (obsolescence, NRV, shrink) as        slow/dead stock   
                    separate reversible entries with      analysis but not  
                    reason codes                          the accounting    
                                                          treatment.        

  E8                **Landed-cost allocation rules** (by  You listed landed 🔴
                    value/weight/volume/quantity/custom   cost; the         
                    driver, multi-stage)                  allocation rule   
                                                          engine is the     
                                                          work.             

  E9                **e-Tender / RFQ with sealed bids,    Needed for        🟠
                    multi-round, comparison sheet,        construction,     
                    negotiation, award**                  government supply 
                                                          (e-GP), and large 
                                                          procurement.      

  E10               **Blanket/scheduled agreements +      Standard in       🟠
                    release orders**                      manufacturing     
                                                          procurement.      

  E11               **Supplier onboarding compliance**:   Enterprise        🟠
                    documents, certifications,            requirement and   
                    **sanctions/AML screening, beneficial fraud control.    
                    ownership**                                             

  E12               **Vendor portal** (PO ack, ASN,       You listed        🟠
                    invoice submission, payment status)   customer portal   
                                                          but not vendor    
                                                          portal.           

  E13               **Hazardous material / MSDS-SDS       Pharma, chemical, 🟡
                    document handling, cold chain /       and food          
                    temperature logging**                 verticals.        

  E14               **Weighbridge integration with        Agro, steel,      🟠
                    tare/gross/deduction handling**       cement, and       
                                                          logistics in BD.  

  E15               **ABC/SKU classification and          Inventory control 🟡
                    replenishment (min-max, reorder       basics.           
                    point) suggestions**                                    
  -------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## F. Manufacturing & quality

  -------------------------------------------------------------------------------------
  \#                Gap                          Why it matters       Sev
  ----------------- ---------------------------- -------------------- -----------------
  F1                **BOM version + effectivity  Without effectivity, 🔴
                    dates, ECO/ECN engineering   re-costing history   
                    change control,              is impossible and    
                    alternative/substitute       production picks the 
                    items, phantom & planning    wrong revision.      
                    BOMs**                                            

  F2                **Standard cost rollup       You listed "standard 🔴
                    through multi-level BOM +    costing" but the     
                    routing** and cost versions  rollup is the hard   
                                                 part.                

  F3                **Variance decomposition**   "Production          🟠
                    (purchase price, exchange    variance" needs the  
                    rate, usage, yield, mix,     decomposition model. 
                    efficiency, rate, volume,                         
                    capacity)                                         

  F4                **Demand management:         You listed MRP; the  🟠
                    forecast + sales-order       demand/consumption   
                    consumption rules, MPS → MRP model is what makes  
                    → MRP-II, lot-sizing rules** MRP output sensible. 

  F5                **Capacity planning          Absent; makes        🟠
                    detail**: finite/infinite,   planning output      
                    RCCP/CRP,                    unusable in          
                    setup/teardown/queue/move,   practice.            
                    bottleneck, tooling                               

  F6                **Backflush / preflush issue Repetitive           🟠
                    and reversals**              manufacturing cannot 
                                                 work without it.     

  F7                **MES/SCADA/PLC and OPC-UA   Factories expect the 🟠
                    integration points, machine  ERP to talk to the   
                    counters, shop-floor data    floor.               
                    capture terminals**                               

  F8                **Tooling, dies &            Automotive, pharma,  🟡
                    gauge/calibration            and precision        
                    management**                 engineering.         

  F9                **Genealogy / lot trace      Food, pharma, and    🟠
                    (forward & backward) + mock  garments compliance. 
                    recall**                                          

  F10               **AQL sampling plans,        You listed "quality  🟠
                    control plans, inspection    management"; this is 
                    characteristics, NCR → CAPA  the actual content.  
                    workflow, CoA generation,                         
                    quarantine/hold/release                           
                    stock status**                                    

  F11               **OEE with downtime reason   You listed OEE;      🟠
                    codes** (availability ×      without reason-coded 
                    performance × quality)       downtime it's a      
                                                 vanity number.       
  -------------------------------------------------------------------------------------

------------------------------------------------------------------------

## G. Projects, services & contracts

  ------------------------------------------------------------------------------------
  \#                Gap                      Why it matters          Sev
  ----------------- ------------------------ ----------------------- -----------------
  G1                **Timesheets**           Completely absent ---   🔴
                    (project/task, approval, yet it's the bridge     
                    billable/non-billable,   between HR, projects,   
                    rate card)               and billing.            

  G2                **Commitment accruals**  Project cost is wrong   🟠
                    on projects (PO          without them.           
                    committed but not                                
                    received)                                        

  G3                **PSA**: resource pool,  Professional-services   🟠
                    skill-based assignment,  firms buy ERP for this. 
                    utilization & bench,                             
                    billability                                      

  G4                **Billing models         "Project billing" hides 🔴
                    matrix**: fixed-price,   a lot of rules ---      
                    T&M, unit-rate,          especially RA bills in  
                    cost-plus, milestone,    construction.           
                    retainer, advance,                               
                    retention release                                

  G5                **Measurement book / RA  Construction industry   🔴
                    bill with deduction &    pack without an RA bill 
                    recovery rules**         is not a construction   
                    (advance recovery,       product.                
                    retention, material                              
                    recovery, LD/penalty)                            

  G6                **Change-order /         Listed as "change       🟠
                    variation workflow with  orders"; needs          
                    value & schedule impact  re-baselining.          
                    and approval**                                   

  G7                **Critical path method,  "Scheduling" needs the  🟠
                    dependencies             algorithm, not a Gantt  
                    (FS/SS/FF/SF), resource  chart.                  
                    levelling, baseline                              
                    comparison**                                     

  G8                **Contract obligation    Enterprise contract     🟡
                    tracking, renewal/expiry management reality.     
                    alerts, claims &                                 
                    disputes**                                       
  ------------------------------------------------------------------------------------

------------------------------------------------------------------------

## H. HR & payroll

  ----------------------------------------------------------------------------------------
  \#                Gap                                Why it matters    Sev
  ----------------- ---------------------------------- ----------------- -----------------
  H1                **Bangladesh statutory items you   Each is a BD      🔴
                    omitted**: **WPPF**, Workers'      go-live blocker   
                    Welfare Foundation, **festival     in its sector.    
                    bonus** (count, basis, pro-rating,                   
                    eligibility), **leave                                
                    encashment**, **provident fund**                     
                    contribution/interest/settlement                     
                    rules, **gratuity** computation                      
                    basis, minimum wage by                               
                    industry/grade, **MPO payroll**                      
                    for educational institutions                         

  H2                **Payroll retro-calculation** with Inevitable in     🔴
                    effective-dated changes, arrears,  every payroll;    
                    and back-dated corrections         painful if not    
                                                       designed for.     

  H3                **Payroll → GL posting with cost   You listed        🔴
                    center / project / department      payroll but not   
                    allocation + payroll               its accounting    
                    reconciliation report**            integration.      

  H4                **Organization & position          Needed before     🟠
                    management, headcount vs budget**  approval          
                                                       hierarchies make  
                                                       sense.            

  H5                **Shift/roster management, holiday Manufacturing and 🔴
                    calendars, weekly-off rules,       hospitals cannot  
                    overtime caps and multipliers**    run payroll       
                                                       without them.     

  H6                **Biometric device integration     You listed        🟠
                    specifics** (push/pull,            "biometric        
                    multi-device, offline buffer,      integration";     
                    anti-passback, duplicate punch     this is where     
                    handling)                          implementations   
                                                       stall.            

  H7                **Competency matrix, succession    Talent depth for  🟡
                    planning, LMS, goals/appraisal     enterprise HR.    
                    calibration**                                        

  H8                **Multi-country payroll plugin     Global platform   🟠
                    architecture** (each country =     requirement.      
                    rule pack)                                           

  H9                **Loan/advance with EMI schedule   Listed; the       🟠
                    and interest; final settlement     schedules are the 
                    (full & final)**                   work.             

  H10               **Employee lifecycle states**      Needed for        🟠
                    (probation, confirmation,          correct accruals  
                    transfer, deputation, suspension,  and access        
                    notice period, exit)               revocation.       

  H11               **Labour-law parameters as         Regulations       🔴
                    effective-dated configuration**,   change;           
                    never code                         hardcoding        
                                                       creates           
                                                       compliance debt.  
  ----------------------------------------------------------------------------------------

------------------------------------------------------------------------

## I. Assets, maintenance & facilities

  --------------------------------------------------------------------------------
  \#                Gap                        Why it matters    Sev
  ----------------- -------------------------- ----------------- -----------------
  I1                **CWIP → capitalization    Construction and  🔴
                    workflow** and             manufacturing     
                    component/sub-asset        capitalization.   
                    accounting                                   

  I2                **Separate tax             BD and most tax   🔴
                    depreciation register**    regimes use       
                    (different rates/lives     prescribed        
                    from book)                 schedules; book ≠ 
                                               tax.              

  I3                **Asset verification       Statutory and     🟠
                    campaign** (barcode/RFID   audit             
                    scan,                      requirement.      
                    found/missing/unlocated,                     
                    write-on/off)                                

  I4                **Lease accounting         Listed as one     🔴
                    mechanics (IFRS 16)**: ROU word; it's a full 
                    computation, discount      actuarial-ish     
                    rate, modifications,       subsystem.        
                    remeasurement, exemptions,                   
                    disclosures                                  

  I5                **Meter-based /            Process industry  🟠
                    condition-based preventive and utilities.    
                    maintenance +                                
                    permits-to-work (hot work,                   
                    confined space, LOTO)**                      

  I6                **Calibration management** Pharma, labs, and 🟠
                    for gauges/instruments     hospitals.        
                    with certificate expiry                      

  I7                **MTBF / MTTR /            EAM KPIs.         🟡
                    availability / maintenance                   
                    cost ratio**, breakdown                      
                    reason codes                                 

  I8                **Energy, utility meters,  ESG reporting and 🟠
                    water/effluent (ETP), and  factory           
                    carbon (Scope 1--3)        compliance in BD  
                    tracking**                 (DoE ECC, buyer   
                                               mandates).        

  I9                **Asset insurance policy   You listed        🟡
                    linkage, claims, and asset insurance; tie it 
                    retirement obligations**   to the asset      
                                               register.         
  --------------------------------------------------------------------------------

------------------------------------------------------------------------

## J. Industry packs --- omitted specifics

  ------------------------------------------------------------------------------------
  \#                Gap                         Why it matters       Sev
  ----------------- --------------------------- -------------------- -----------------
  J1                **RMG**: T&A calendar,      These are the        🔴 (for RMG)
                    costing sheet &             reasons a garments   
                    marker-based consumption,   company buys         
                    lab-dip/approvals, cut plan software.            
                    & bundle, IE/SMV, DHU,                           
                    buyer compliance programmes                      
                    (RSC/Nirapon, BSCI, WRAP,                        
                    SLCP, Higg, ZDHC,                                
                    GOTS/GRS/OCS, OEKO-TEX,                          
                    CTPAT, SMETA), bonded                            
                    warehouse UT                                     
                    reconciliation, CM billing,                      
                    size-wise packing &                              
                    cartonization                                    

  J2                **Real estate**:            Without JV           🔴 (for RE)
                    landowner/JV share          modelling, the RE    
                    modelling, installment      pack is just a       
                    dues/overdue interest, unit project.             
                    status lifecycle, snag                           
                    list,                                            
                    registration/mutation,                           
                    Bangladesh land-record                           
                    concepts (CS/SA/RS khatian,                      
                    namjari, khajna), RAJUK/DAP                      

  J3                **Healthcare**: **HL7       Interoperability and 🔴 (for
                    v2/FHIR, DICOM/PACS, ICD-10 patient-safety       healthcare)
                    coding**, bed map & OT      controls are the     
                    scheduling, TPA/insurance   hard parts; you      
                    pre-authorization, package  listed departments,  
                    billing, biomedical         not the standards.   
                    equipment, **consent                             
                    management, break-glass                          
                    emergency access, clinical                       
                    audit,                                           
                    MERS/infection-control                           
                    registers**                                      

  J4                **Education**: timetable    Listed well but      🟠
                    constraint solver,          missing the          
                    grading/credit/GPA engine   scheduling algorithm 
                    with moderation,            and statutory        
                    transcripts, hostel &       reporting.           
                    transport, **MPO payroll**,                      
                    board/UGC reporting, parent                      
                    portal                                           

  J5                **NGO**: **indirect cost    Fund accounting is   🔴 (for NGO)
                    rate / cost allocation      the whole point;     
                    policy**, grant burn rate,  without restriction  
                    donor-specific report       rules the pack is a  
                    templates, logframe &       project ledger.      
                    indicator M&E, GIK/donated                       
                    asset valuation,                                 
                    **restricted-fund                                
                    accounting rules**, NGOAB &                      
                    foreign-contribution                             
                    workflows (FD-series)                            

  J6                **Microfinance (MFI)** ---  One of the largest   🔴 (if MFI in
                    entirely absent             software markets in  scope)
                                                Bangladesh. Needs    
                                                group/samity,        
                                                savings, loan        
                                                products             
                                                (flat/declining),    
                                                collection sheets,   
                                                **PAR 1/7/30/90+**,  
                                                rescheduling,        
                                                write-off,           
                                                provisioning, and    
                                                regulatory returns.  

  J7                **Hospitality/F&B**: recipe Absent; "hotels and  🟠
                    & menu engineering,         hospitality" was     
                    theoretical-vs-actual food  listed as a target   
                    cost, KOT, table            industry with no     
                    management, night audit,    functions.           
                    channel manager                                  

  J8                **Agriculture**: batches    Absent functions for 🟠
                    with                        a listed target      
                    FCR/mortality/vaccination & industry.            
                    withdrawal periods, milk                         
                    fat/SNF-based pricing, cold                      
                    storage, contract farming,                       
                    farm-to-dispatch                                 
                    traceability                                     

  J9                **Logistics/3PL**: tariff   Absent functions for 🟠
                    engine, client billing      a listed target      
                    (storage/handling/VAS),     industry.            
                    track & trace, claims,                           
                    driver settlement                                

  J10               **Pharma**: eBR/BMR,        Absent;              🟠 (🔴 if pharma
                    serialization &             regulated-industry   in scope)
                    aggregation, deviation &    requirement.         
                    change control, validation                       
                    lifecycle (IQ/OQ/PQ),                            
                    controlled-substance                             
                    register, stability testing                      

  J11               **Professional services**:  Absent; high-margin  🟠
                    WIP, realization &          segment.             
                    write-off analysis,                              
                    trust/client account,                            
                    engagement letters                               

  J12               **Telecom/utilities**:      Absent; huge billing 🟡
                    metering, rating, bill run, complexity.          
                    dunning & suspension,                            
                    interconnect settlement,                         
                    revenue assurance                                

  J13               **Public procurement (e-GP  Big in BD: notices,  🟠
                    / PPR)** supplier-side      EMD/security, rate   
                    workflows                   quotation, work      
                                                order, performance   
                                                security, bills.     

  J14               **Franchise/royalty         Listed "franchise    🟡
                    calculation,                management" without  
                    dealership/agent            the money mechanics. 
                    commission, broker                               
                    commission**                                     
  ------------------------------------------------------------------------------------

------------------------------------------------------------------------

## K. Platform, data & engineering

  ----------------------------------------------------------------------------------------
  \#                Gap                          Why it matters          Sev
  ----------------- ---------------------------- ----------------------- -----------------
  K1                **Data migration &           You listed migration    🔴
                    opening-balance strategy**   sources but not the     
                    (open items, open stock with *balance model*. Most   
                    batch/serial & value, asset  ERP failures happen     
                    register with WDV, TB        here.                   
                    reconciliation gate before                           
                    go-live)                                             

  K2                **OLTP/OLAP separation +     Dashboards against the  🔴
                    semantic metrics layer**     transactional DB will   
                                                 collapse under load and 
                                                 produce contradictory   
                                                 numbers.                

  K3                **Transactional outbox +     Without them,           🔴
                    idempotent consumers +       event-driven side       
                    correlation IDs + DLQ**      effects silently        
                                                 duplicate or vanish     
                                                 (e.g., double GL        
                                                 posting).               

  K4                **Multi-tenancy model        You listed tenant       🔴
                    selection + PostgreSQL RLS   isolation as a          
                    as the enforcement layer**   requirement, not a      
                                                 design. RLS vs schema   
                                                 vs DB must be decided   
                                                 per plan.               

  K5                **Per-tenant migration       Multi-tenant SaaS       🔴
                    orchestration & version skew breaks without it.      
                    handling** (expand/contract,                         
                    wave runner, canary)                                 

  K6                **Typed money/quantity, UTC  The classic source of   🔴
                    timestamps, currency rate    "our totals don't       
                    precision, rounding modes**  match" bugs.            

  K7                **Concurrency control**:     Money and stock require 🔴
                    optimistic locking, sequence it.                     
                    allocation locks,                                    
                    negative-stock race                                  
                    conditions, duplicate-submit                         
                    protection                                           

  K8                **Data archival & retention  Performance over        🟠
                    policy** (hot/cold, table    years + legal           
                    partitioning, archiving      compliance, and the two 
                    strategy, DSAR erasure vs    requirements genuinely  
                    financial immutability)      conflict --- resolve it 
                                                 explicitly.             

  K9                **Search architecture**      "Global search" was a   🟠
                    (federated,                  UI bullet; it needs an  
                    permission-filtered, OCR     engine.                 
                    text)                                                

  K10               **Report/print designer +    Every implementation    🟠
                    barcode/ZPL label            needs custom invoices,  
                    templates + PDF digital      challans, and labels.   
                    signature**                                          

  K11               **Notification engine**      You listed              🟠
                    (templated, localized,       notifications in        
                    multi-channel, escalation,   workflow but not as a   
                    digests, quiet hours,        platform service.       
                    delivery logs)                                       

  K12               **Configuration as code +    Customers will break    🔴
                    transport/promotion between  production otherwise.   
                    environments + sandbox**                             

  K13               **ADRs +                     Directly addresses your 🔴
                    `PROJECT_MEMORY.md`** so     AI-assisted,            
                    different AI sessions don't  multi-session           
                    contradict each other        development model.      

  K14               **API conventions**:         You listed "API-first"  🔴
                    idempotency keys, cursor     without the contract    
                    pagination, ETags/optimistic details that prevent    
                    concurrency, error envelope, integration pain.       
                    rate limits, webhooks with                           
                    signatures & replay,                                 
                    deprecation policy, SDKs                             

  K15               **Bulk operations** (bulk    Real ERPs process       🟠
                    approve/post/import/export   thousands of rows per   
                    as async jobs with           action.                 
                    partial-failure reporting)                           

  K16               **Performance budgets &      "Scalable" is           🟠
                    scalability targets stated   untestable without      
                    numerically**                numbers.                

  K17               **Feature flags / canary /   Safe rollout for a      🟠
                    blue-green**                 product others depend   
                                                 on financially.         

  K18               **Offline-first mobile sync  Field service, POS,     🟠
                    with conflict resolution**   warehouse, and          
                                                 low-connectivity sites. 

  K19               **Module boundary            Without automation, the 🔴
                    enforcement in CI** (no      modular monolith        
                    cross-module SQL, DAG check) degrades into a         
                                                 monolith.               

  K20               **Accessibility (WCAG 2.2    Enterprise and          🟠
                    AA), keyboard navigation,    public-sector           
                    RTL**                        procurement             
                                                 requirement.            

  K21               **Accessibility of Bengali   Localization is not     🟠
                    UI (`bn-BD`) + Bengali       just translation.       
                    numerals + local print                               
                    formats (A4/letter,                                  
                    Mushak-style layouts)**                              

  K22               **Fiscal calendar variants** You listed              🟠
                    (4-4-5, 13-period, Jul--Jun, multi-financial-year,   
                    Apr--Mar, alternative        not calendar variants.  
                    calendars)                                           
  ----------------------------------------------------------------------------------------

------------------------------------------------------------------------

## L. Security, privacy & governance

  ---------------------------------------------------------------------------------
  \#                Gap                       Why it matters      Sev
  ----------------- ------------------------- ------------------- -----------------
  L1                **SoD (segregation of     You listed SoD; the 🔴
                    duties) conflict matrix** mechanism is the    
                    --- role-level *and*      deliverable.        
                    transactional (requester                      
                    ≠ approver ≠ poster ≠                         
                    payee)                                        

  L2                **Continuous controls     Turns control from  🟠
                    monitoring dashboard**    a policy into a     
                    (negative stock,          practice.           
                    unbalanced subledger,                         
                    backdated postings,                           
                    manual JEs to                                 
                    revenue/cash, duplicate                       
                    payments, mass exports)                       

  L3                **Field-level encryption  Row-level RLS is    🟠
                    for PII/bank data +       not enough for bank 
                    tokenization**            accounts and        
                                              national IDs.       

  L4                **Data-subject request    Privacy law vs      🔴
                    (DSAR) workflows with the accounting law      
                    financial-immutability    conflict; must be   
                    exception**               designed, not       
                                              improvised.         

  L5                **Bangladesh Personal     You listed "data    🟠
                    Data Protection           privacy"            
                    alignment + data          generically; BD     
                    residency options**       customers will ask. 

  L6                **SBOM, signed artifacts, You listed          🟠
                    SAST/DAST/SCA in CI,      vulnerability       
                    secrets rotation, annual  management; these   
                    pen test**                are the concrete    
                                              controls            
                                              enterprises ask to  
                                              see.                

  L7                **Impersonation/support   Support teams need  🟠
                    access with mandatory     it; auditors will   
                    reason and full audit**   check it.           

  L8                **Tamper-evident audit    "Audit trails"      🔴
                    log chaining + immutable  needs integrity,    
                    storage + retention**     not just rows.      

  L9                **Incident response       You listed DR; the  🟠
                    runbook, breach workflow, *test evidence* is  
                    status page, RPO/RTO +    what matters.       
                    tested restore drills**                       

  L10               **AI-specific controls**: You listed          🔴
                    PII redaction before      "permission-aware   
                    egress, ACL-filtered RAG, AI"; these are its  
                    per-tenant AI budgets,    concrete            
                    prompt/response audit     enforcement points. 
                    log, disallowed-action                        
                    list, no training on                          
                    customer data without                         
                    consent                                       

  L11               **Sanctions/AML screening Banking, NGO, and   🟡
                    and duplicate-party       export compliance.  
                    detection**                                   
  ---------------------------------------------------------------------------------

------------------------------------------------------------------------

## M. Delivery, commercial & organizational

  ----------------------------------------------------------------------------------------------------------------
  \#                Gap                                              Why it matters              Sev
  ----------------- ------------------------------------------------ --------------------------- -----------------
  M1                **MVP / vertical-slice strategy and explicit     Full scope is a             🔴
                    scope cutting**                                  multi-hundred-person-year   
                                                                     programme. Without a        
                                                                     vertical slice you get      
                                                                     breadth with no depth and   
                                                                     nothing sellable.           

  M2                **Team, budget, timeline and cost model** ---    You defined roles, not      🔴
                    absent entirely                                  capacity or cost.           

  M3                **Competitive positioning & pricing research**   Determines whether the      🟠
                    (vs Odoo, ERPNext, Tally, SAP B1, NetSuite,      product is commercially     
                    Dynamics BC)                                     viable.                     

  M4                **Partner/reseller program, implementation       ERP is sold and implemented 🟠
                    partner certification, app marketplace**         through partners.           

  M5                **Customer data portability / exit export**      Enterprise buyers demand    🟠
                                                                     anti-lock-in; also good     
                                                                     faith.                      

  M6                **Implementation methodology** (fit-gap, CRP,    Software without a delivery 🔴
                    UAT, cutover, hypercare), training curriculum,   method fails at the last    
                    support model & SLAs                             mile.                       

  M7                **Feature status labelling in-product**          You required it in docs;    🟠
                    (`PLANNED/PROTOTYPE/PARTIAL/PRODUCTION-READY`)   customers need it in the UI 
                                                                     too.                        

  M8                **Release/versioning policy, LTS, upgrade paths, Enterprises plan around     🟠
                    API deprecation policy**                         upgrade commitments.        

  M9                **Intellectual-property hygiene**: no copying    Directly relevant given you 🔴
                    proprietary code/branding; open-source license   benchmark SAP/Oracle/Tally. 
                    compatibility audit (avoid copyleft                                          
                    contamination in distributed components)                                     

  M10               **Unit economics & SaaS metrics instrumentation  Needed to run the           🟡
                    for your own business**                          commercial side.            

  M11               **Success metrics / KPIs for the product         Tells you whether it works. 🟡
                    itself** (activation, time-to-first-invoice,                                 
                    retention, support tickets per tenant)                                       

  M12               **Insurance / professional liability** for a     Referred to only as the     🟡
                    product that produces statutory filings          "Insurance" module          
                                                                     (customer-side), not your   
                                                                     own exposure.               
  ----------------------------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## N. UX & adoption

  -------------------------------------------------------------------------------------------------------------
  \#                Gap                                                     Why it matters    Sev
  ----------------- ------------------------------------------------------- ----------------- -----------------
  N1                **Document flow visualization (predecessor/successor    SAP's document    🟠
                    graph)**                                                flow is the #1    
                                                                            thing users rely  
                                                                            on to trace a     
                                                                            transaction.      

  N2                **Per-document event timeline, comments/@mentions, and  Collaboration on  🟡
                    task assignment**                                       exceptions.       

  N3                **Reason codes as mandatory fields** on all             Auditability and  🟠
                    adjustments/reversals/rejections/write-offs/overrides   analytics ("why   
                                                                            do we write off   
                                                                            so much?").       

  N4                **Saved & shared views, favorites, recent items,        Power users       🟠
                    keyboard-first data entry, bulk grid editing**          (accountants      
                                                                            entering hundreds 
                                                                            of vouchers)      
                                                                            judge ERPs on     
                                                                            entry speed.      

  N5                **Embedded analytics inside transaction screens**       Reduces           🟡
                    (customer's aging inside the customer record)           report-hunting.   

  N6                **Mobile approvals & offline field apps**               Approval latency  🟠
                                                                            is the top ERP    
                                                                            complaint.        

  N7                **Guided onboarding / setup wizard per industry +       Time-to-value;    🟠
                    seeded sample data labelled `SAMPLE`**                  also prevents     
                                                                            "empty system"    
                                                                            demos.            
  -------------------------------------------------------------------------------------------------------------

------------------------------------------------------------------------

## O. Top 15 if you only do some of this

1.  Posting/account determination rules engine (A1)
2.  Dimensions + parallel books (A2, A3)
3.  Number sequences with legal integrity (A4)
4.  Subledger↔GL reconciliation as a product feature (A5)
5.  Revenue recognition IFRS 15 (A7)
6.  Consolidation + intercompany elimination mechanics (A16, A17)
7.  PDC / cheque management + BEFTN/NPSB/RTGS payment files (B1, B3)
8.  Bank statement ingestion + auto-matching engine (B4)
9.  Tax determination engine + statutory review gate + e-invoicing (C1,
    C3, C9)
10. Opening-balance / migration model with TB reconciliation gate (K1,
    A22)
11. Transactional outbox + idempotency (K3)
12. Multi-tenancy RLS + per-tenant migrations (K4, K5)
13. OLTP/OLAP split + semantic metrics layer (K2)
14. BD payroll statutory set: WPPF, festival bonus, gratuity, PF,
    minimum wage (H1)
15. Vertical-slice MVP strategy + team/budget/cost model (M1, M2)

------------------------------------------------------------------------

## How to use this document

1.  In **Phase 0**, add every 🔴 to the backlog as a blocker with an
    acceptance criterion.
2.  Triage 🟠 into the first two releases for your target industry; 🟡
    into the long-tail backlog.
3.  For each gap, record in `docs/PROJECT_MEMORY.md`: decision (build /
    configure / defer / reject), rationale, and the ADR link.
4.  Re-run this gap analysis at every phase gate --- the list will grow,
    and that's the point.
