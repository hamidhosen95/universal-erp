# PROMPT LIBRARY --- Reusable, self-contained snippets

### Paste any one of these into a fresh AI session **together with `docs/PROJECT_MEMORY.md`** and the phase's FRS.

**Standing preamble --- prepend to every snippet below:**

> You are working on UNIVERSAL ERP. Before writing code, read
> `docs/PROJECT_MEMORY.md`, `docs/ADR/`, and the FRS for the relevant
> module. Follow the Definition of Done in the master prompt. Respect
> module boundaries: no cross-module SQL, no hardcoded accounts/tax
> rates, no float money. Label the result `PROTOTYPE`, `PARTIAL`, or
> `PRODUCTION-READY`. End your turn with: completed / next / blocked /
> needed-from-human.

------------------------------------------------------------------------

## P1 · Build a module (generic template)

    Build the {MODULE} module of UNIVERSAL ERP for {INDUSTRY} in {COUNTRY}.

    Deliver, in this order:
    1. Domain model: entities, value objects, state machine, invariants.
    2. Database schema + Alembic migration (expand/contract, reversible).
    3. Account determination mapping: every business transaction in this module
       and the GL entries it produces (as configuration rows, not code).
    4. Service layer (FastAPI routers → application use cases → domain → repository).
    5. Pydantic schemas for every request/response; OpenAPI updated.
    6. UI: list, filter, create/edit, detail, print, and the document-flow panel.
    7. Workflow: default approval chain + DOA hooks + rejection + reversal.
    8. Tests: unit (domain), integration (DB), API contract, E2E (primary path),
       and the accounting invariants for this module.
    9. Docs: module guide, data dictionary entries, release note entry.
    Constraints: tenant isolation via RLS; every mutation audited; money as NUMERIC;
    idempotency keys on mutations; no cross-module SQL.
    Exit: the E2E scenario "{SCENARIO}" passes with GL impact verified.

------------------------------------------------------------------------

## P2 · Design the accounting engine (do this before anything else)

    Design and implement the UNIVERSAL ERP accounting engine.

    Required artefacts:
    1. Posting/account-determination rule model:
       key = (company, book, module, document_type, business_transaction,
              party_category, product_category, tax_category, plant/warehouse,
              cost_element, dimension_set)
       value = ordered list of (account_selector, line_type, sign_rule, amount_basis,
                description_template, counterparty_rule, conditional_filter)
       Include: precedence resolution, wildcard/fallback rules, override layers
       (global → country → industry → company), effective dating, versioning,
       and a simulation endpoint "preview entries for this document".
    2. Books: statutory / IFRS / management / tax / cash, with cross-book mapping
       and parallel posting or adjustment-only variants.
    3. Voucher engine: draft → submit → approve → post → clear → reverse;
       reversal semantics (mirror entry, link, reason code, no deletion).
    4. Period control: per company + per module open/soft-close/hard-close,
       13th period, prior-period permission with audit.
    5. FX: three currency layers, rate types, revaluation, translation, rounding policy.
    6. Reconciliation framework: subledger vs control account, runnable at any instant,
       with a difference report for each subledger.
    7. Invariant test suite (runs on every commit):
       debits = credits per voucher and per period; no posting to closed periods;
       no duplicate document numbers; subledger = GL; every posted document has
       ≥2 lines; no orphan lines; no cross-tenant rows.
    8. Golden-file tests: TB, P&L, BS, Cash Flow generated from a seeded scenario and
       compared to an accountant-prepared expected output.
    Non-negotiable: no account number may appear in application code.

------------------------------------------------------------------------

## P3 · Build a country localization pack

    Build the {COUNTRY} localization pack for UNIVERSAL ERP.

    Deliver:
    1. `docs/localization/{CC}.md`: scope, applicability, and explicit list of what
       does NOT apply to every organization type.
    2. Config data (effective-dated, source-cited, review-gated):
       - fiscal calendar variant(s) and holiday calendar
       - chart of accounts template + mapping to the global template
       - tax pack: tax types, rate bands, thresholds, exemptions, zero-rating,
         reverse charge, withholding by nature-of-payment and payee status,
         recoverability, reporting codes
       - statutory document templates (invoices, challans, returns, certificates)
       - payroll pack: contributions, slabs, leave/OT/bonus/termination rules,
         minimum wages, statutory registers and returns
       - banking/payment formats and e-invoicing/e-filing connectors
       - regulatory calendar rules (due-date computation, not hard-coded dates)
    3. Every parameter record carries: effective_from, effective_to, source,
       source_url, last_reviewed, review_status, reviewed_by.
       Default review_status = UNVERIFIED. Statutory exports are BLOCKED while any
       contributing rule is UNVERIFIED.
    4. Tests: tax determination across {N} realistic transaction scenarios;
       payroll recomputation vs a manually prepared spreadsheet; return output
       compared to an official sample form.
    5. A "verify with a qualified {COUNTRY} professional" gate before any release.
    Never invent a rate, threshold, form number, or slab — if uncertain, create the
    config key with UNVERIFIED status and list it in the open-questions register.

------------------------------------------------------------------------

## P4 · Build an industry pack

    Build the {INDUSTRY} industry pack as a THIN LAYER over the shared core.

    Rules: extend, never fork. Reuse inventory, procurement, sales, accounting,
    workflow, and reporting engines. If you find yourself copying core logic, stop
    and raise it as an ADR instead.

    Deliver:
    1. Pack manifest: new document types, master-data extensions, dimensions,
       cost objects, statuses, and the config defaults it sets.
    2. Data model extensions (as extension tables / JSONB with schema validation,
       never as edits to core tables).
    3. Process variants: only the steps that genuinely differ from core, expressed
       as workflow variants and posting-rule overrides.
    4. Industry dashboards, KPIs, and reports (use the semantic layer; define each
       metric once).
    5. Statutory/compliance checklists specific to the industry
       (certifications, buyer programmes, sector licences) as configurable
       checklist templates with evidence capture and expiry alerts.
    6. Seed/demo data labelled SAMPLE, covering one realistic customer scenario.
    7. Conformance test suite: the pack must not break any core invariant test,
       and the reference scenario must run end-to-end.
    8. Docs: pack guide, configuration guide, and an implementation checklist.

------------------------------------------------------------------------

## P5 · Testing & invariants

    Build/strengthen the test suite for {MODULE or whole system}.

    Must include:
    1. Invariant tests (every commit): debits = credits; subledger = GL control
       account; inventory value = GL balance; no backward status transitions;
       no posting to closed periods; unique document numbers per sequence;
       tenant_id present on all tenant-scoped rows; no orphan child rows.
    2. Property/fuzz tests: valuation (FIFO / weighted average / standard) under
       10k randomized movement streams; FX and tax rounding; sequence integrity
       under concurrency.
    3. Golden-file tests: financial statements, tax returns, payroll registers,
       depreciation schedules — expected outputs prepared independently and
       reviewed by an accountant.
    4. Concurrency tests: simultaneous stock issue, simultaneous invoice posting,
       duplicate payment submission, duplicate webhook delivery.
    5. Security tests: cross-tenant read/write attempts, privilege escalation,
       SoD violation attempts, mass-export detection, backdated posting attempts.
    6. Migration tests: run every migration against a production-shaped dataset,
       verify reversibility and timing.
    7. E2E (Playwright): procure-to-pay, order-to-cash, import-to-cost,
       plan-to-produce, hire-to-payroll, acquire-to-retire, project-to-billing,
       period close, consolidation.
    8. Performance tests against the stated budgets (posting throughput, grid p95,
       report render, bulk import rows/min, concurrent users).
    Report: coverage, failures, and a clear list of what is NOT covered.

------------------------------------------------------------------------

## P6 · Migration from a legacy system

    Migrate {SOURCE_SYSTEM} data for {CLIENT} into UNIVERSAL ERP.

    Procedure — no step may be skipped:
    1. Profile the source: list of entities, volumes, data-quality issues,
       and a written mapping document reviewed by the client's finance head.
    2. Mapping UI configuration: masters (parties, products, COA, UoM, tax),
       then open items, then historical (if required by policy — usually
       summarized by period, not transactional detail).
    3. Dry run with full validation report: referential integrity, duplicates,
       required fields, date/period alignment, currency, and COA coverage.
    4. Opening balances: open AR/AP items (not just balances), open stock with
       batch/serial AND value, fixed-asset register with cost + accumulated
       depreciation + tax WDV, in-transit, unearned/unbilled items, bank balances,
       and the CONTROL ACCOUNT that ties each to equity/opening.
    5. Reconciliation gate: the migrated trial balance must equal the source trial
       balance, line by line, and both must be signed off in writing.
    6. Cutover: dress rehearsal → freeze → delta load → reconciliation → go-live.
    7. Hypercare: 2–4 weeks of daily reconciliation, issue log, and a rollback plan.
    Deliver: mapping doc, validation report, reconciliation certificate,
    per-row error logs, rollback procedure, and a signed acceptance.

------------------------------------------------------------------------

## P7 · Hardening, DR & go-live drill

    Run the production readiness drill for {DEPLOYMENT_PROFILE}.

    1. Restore drill: restore the latest backup to an isolated environment, verify
       PITR to a chosen timestamp, verify data integrity (run the invariant suite
       against the restored DB), and time the restore against the RTO target.
       Record evidence.
    2. Failover drill: kill the primary, promote the replica, measure RPO/RTO.
    3. Security: run SAST/DAST/SCA, produce the SBOM, verify secrets are vaulted
       and rotated, confirm RLS on every tenant-scoped table, run the cross-tenant
       leakage suite, and confirm MFA/SSO/SCIM work end-to-end.
    4. Load test to 2× the stated peak; record p50/p95/p99 for posting, grids,
       reports, dashboards, and bulk import.
    5. Chaos-lite: kill a worker mid-job, drop the broker connection, expire the
       cache, throttle the database — verify the system degrades gracefully and
       recovers without data loss or duplication.
    6. Observability: verify every critical path emits logs, metrics, and traces
       with correlation IDs; verify alerts fire and route to on-call.
    7. Runbooks: incident response, backup/restore, tenant provisioning, scaling,
       key rotation, license expiry, and rollback — each tested once.
    Output: a go/no-go report with named owners for every open item.

------------------------------------------------------------------------

## P8 · One-business quick-start (for a single company implementation)

    Configure UNIVERSAL ERP for: {BUSINESS_TYPE} in {COUNTRY}, {SIZE} users,
    fiscal year {FY}, base currency {CCY}, modules: {MODULE_LIST}.

    Produce a working, tested configuration — not a demo:
    1. Entity structure, COA (from the {COUNTRY} template), fiscal calendar,
       dimensions (list the ones this business actually needs — do not enable all).
    2. Document types and number sequences with legal integrity.
    3. Posting rules for every transaction this business will perform (list them,
       then configure each one, then simulate).
    4. Tax configuration with source citations and review status.
    5. Approval matrix (DOA) mapped to the org chart, with SoD conflicts resolved.
    6. Opening balance template + reconciliation checklist.
    7. Role/permission set for each job function, least privilege.
    8. Dashboards: 3 role-based (owner/CFO, operations, sales or production).
    9. A 20-transaction smoke test script covering the full cycle, including one
       rejection, one reversal, and one period close.
    Then list what is deliberately OUT of scope for this configuration and why.

------------------------------------------------------------------------

## P9 · AI feature build (with governance)

    Build the AI feature: {FEATURE}.

    Hard constraints (all must be evidenced in code and tests):
    1. The agent reads business data ONLY through authorized application services
       and ACL-filtered RAG indexes. No direct production DB credentials, ever.
    2. Every answer is permission-filtered by the requesting user and renders its
       sources. If retrieval is incomplete, say so; never fabricate figures.
    3. The agent may PROPOSE, never POST. Consequential actions create a proposal
       artifact that enters the standard approval workflow with human sign-off.
    4. PII is redacted before any data leaves the deployment boundary; the chosen
       model provider and data-residency posture must be recorded per tenant.
    5. Prompts are versioned; an eval suite with ≥ {N} cases and pass thresholds
       runs in CI; regressions block release.
    6. Every call is logged: actor, tenant, prompt hash, context IDs, model,
       output, tokens, cost, latency. Per-tenant budgets and rate limits enforced.
    7. Usage telemetry feeds the tenant's billing/entitlement counters.
    8. UI shows an "AI output is advisory — verify before acting" banner and a
       one-click feedback/report path.
    Deliver: feature, guardrails, eval suite, audit log schema, cost dashboard,
    documentation, and a red-team test report (prompt injection, data exfiltration
    attempts, permission bypass attempts).

------------------------------------------------------------------------

## P10 · Maintenance / sustainment prompt (use after go-live)

    Perform sustainment work on UNIVERSAL ERP, release {VERSION}.

    1. Triage: production issues by severity, with root cause and regression test
       added for each fixed defect.
    2. Regulatory watch: list every statutory rule whose effective date expires or
       changes in the next {N} months, update the config, cite the source, reset
       review_status to UNVERIFIED until reviewed, and notify affected tenants.
    3. Technical debt: list top 10 items by risk with an ADR for each fix/defer.
    4. Security: dependency updates with CVE review, secret rotation, access
       review, and restore-drill evidence.
    5. Performance: compare p95 against budgets; investigate regressions.
    6. Docs: changelog, release notes, updated manuals, updated training material.
    7. Backlog: re-prioritize against customer evidence (support tickets, usage
       telemetry, churn signals) rather than opinion.
    Report: release contents, known issues with workarounds, rollback plan,
    and the top 3 risks for the next release.

------------------------------------------------------------------------

## P11 · "What else am I missing?" meta-prompt (re-run at every phase gate)

    Act as a critical reviewer of UNIVERSAL ERP as built so far.

    1. Read the master prompt, the gap register, PROJECT_MEMORY.md, and the current
       backlog.
    2. For each of the following, list what is missing, under-specified, or wrong:
       accounting integrity; statutory compliance; security & privacy; data model;
       operational completeness of each enabled module; industry fit; performance;
       test coverage; documentation; operability; commercial viability;
       organizational readiness (team, process, support).
    3. For each finding: severity (blocker / major / minor), the failure mode it
       causes in production, who it hurts, and the cheapest correct fix.
    4. Explicitly challenge my assumptions — list the assumptions you think are
       most likely to be wrong and how I would find out cheaply.
    5. Do not flatter the work. Rank the findings by expected damage.
