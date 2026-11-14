# UNIVERSAL ERP — Final Specification & Implementation Pack

**Version:** 1.1  
**Date:** 14 November 2026  
**Product:** UNIVERSAL ERP  
**Owner operating model:** Non-technical product owner; AI agent/engineering team performs technical work.

## Core specification

1. `UNIVERSAL_ERP_MASTER_SPECIFICATION.md` — consolidated master specification.
2. `UNIVERSAL_ERP_MASTER_SPECIFICATION.docx` — editable Word version.
3. `00_FINAL_MASTER_PROMPT.md` — copy-paste-ready master development prompt.
4. `01_PRODUCT_DOCUMENTATION.md` — product vision, scope, architecture, accounting principles, localization, security, AI governance and product editions.
5. `02_EXPANDED_MODULE_CATALOGUE.md` — 187 planned functional modules and industry/benchmark mapping.
6. `03_ROADMAP_GOVERNANCE_ACCEPTANCE.md` — staged roadmap, deliverables, definition of done, tests and approval gates.

## Supporting source and implementation documents

7. `04_SOURCE_GAP_ANALYSIS.md` — source gap analysis.
8. `05_SOURCE_MODULE_CATALOGUE_AND_PHASES.md` — source module catalogue, dependencies and phase guidance.
9. `06_SOURCE_PROMPT_LIBRARY.md` — reusable prompt snippets.
10. `07_SOURCE_README.md` — original source-pack readme.
11. `08_FINAL_ERP_RECOMMENDATION_AND_IMPLEMENTATION_STRATEGY.md` — final recommendation for an independently owned product, platform shortlist, architecture options, delivery sequence and deployment strategy.
12. `09_PHASE_0_AI_AGENT_EXECUTION_PROMPT.md` — Phase 0 instruction for the AI development agent.

## How to use

1. Extract the ZIP into a project folder accessible to your AI coding agent.
2. Provide the complete master specification and all companion files as project context.
3. Start with `09_PHASE_0_AI_AGENT_EXECUTION_PROMPT.md`.
4. Require the agent to read all documentation and produce ADR-0001, licensing inventory, PRD, FRS, SRS, architecture, backlog, budget and first vertical-slice acceptance plan.
5. Do not begin full application implementation until Phase 0 is reviewed and approved.
6. Maintain `PROJECT_MEMORY.md`, ADRs, module status, test evidence and release notes in version control.

## Important

This package is a product specification and development instruction pack, not a completed ERP application. The 187 modules describe planned scope, not implemented functionality. The recommendation to evaluate Frappe Framework is subject to ADR-0001 and legal/licensing review; it does not silently replace the original architecture baseline. Production financial, tax, security and legal functions require qualified human review and acceptance testing.
