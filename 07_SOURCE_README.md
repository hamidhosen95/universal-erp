# UNIVERSAL ERP --- Prompt Pack

  ---------------------------------------------------------------------------------------------
  File                                   What it is                 Use it for
  -------------------------------------- -------------------------- ---------------------------
  `00_MASTER_PROMPT.md`                  **The deliverable.**       Paste into your AI coding
                                         Copy-paste-ready master    agent or use as the
                                         prompt (v2.0,              engineering team brief.
                                         gap-corrected,             
                                         parameterized for any      
                                         industry/country/scale).   

  `01_GAP_ANALYSIS_what-you-missed.md`   Gap register: what the     Phase 0 backlog input;
                                         original brief missed, by  re-run at every phase gate.
                                         domain, with severity.     

  `02_MODULE_CATALOGUE_and_PHASES.md`    Full module catalogue,     Architecture + roadmap +
                                         dependency tiers &         backlog.
                                         CI-enforced boundary       
                                         rules, build order, effort 
                                         reality check.             

  `03_PROMPT_LIBRARY.md`                 11 self-contained prompt   Paste one at a time into a
                                         snippets (module build,    fresh AI session alongside
                                         accounting engine, country `docs/PROJECT_MEMORY.md`.
                                         pack, industry pack,       
                                         testing, migration,        
                                         hardening, quick-start, AI 
                                         feature, sustainment,      
                                         "what else am I            
                                         missing?").                
  ---------------------------------------------------------------------------------------------

## What changed vs your original prompt (headline)

1.  **Parameter block** so the same prompt drives a garments exporter, a
    hospital, an NGO, or an MFI.
2.  **The accounting engine was specified properly** ---
    posting/account-determination rules, parallel books, dimensions,
    consolidation mechanics, rev-rec, allocation, period control.
3.  **Bangladesh-specific gaps filled**: PDC/cheques, BEFTN/NPSB/RTGS,
    bKash, AIT & ATV at import, WPPF, festival bonus, gratuity, PF,
    minimum wage, IY vs AY, e-GP, Mushak as a versioned list,
    bonded-warehouse UT, ERQ, MPO payroll, NGOAB.
4.  **Statutory safety rule**: every rate/threshold/form is
    effective-dated config with a source citation and an
    `UNVERIFIED / VERIFIED` review gate that blocks statutory exports.
5.  **Missing modules added**: treasury/PDC, pricing engine, PSA &
    timesheets, subscription billing mechanics, POS, e-commerce/OMS,
    logistics & 3PL, MFI, pharma, ESG/carbon, helpdesk, legal & case
    management.
6.  **Platform gaps added**: RLS multi-tenancy design, per-tenant
    migrations, transactional outbox + idempotency, OLTP/OLAP split +
    semantic metrics layer, search, notification & job engines,
    config-as-code + transport, ADRs & project memory, API conventions,
    accessibility, archival vs DSAR conflict.
7.  **Delivery realism**: vertical-slice MVP mandate, effort
    order-of-magnitude table, team/budget/commercial model requirement,
    implementation methodology & hypercare.

Read the **Top 15** list at the end of
`01_GAP_ANALYSIS_what-you-missed.md` if you only act on part of it.
