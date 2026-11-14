# UNIVERSAL ERP — Team Structure, AI-Agent Workflow and Delivery Governance

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Draft for approval |
| Principle | **The owner decides. Humans are accountable. Agents execute. The repository is the memory.** |

---

## 1. Operating model

The product is built by a small human team directing a larger body of AI coding agents. This works only if three conditions hold, and every rule below exists to protect one of them:

1. **Context is always current** — agents read the repository, not a chat history.
2. **Verification is mechanical** — tests and contracts decide whether work is done, not prose.
3. **Accountability never transfers to a machine** — a named human signs every gate, and no machine posts money.

## 2. Roles, responsibilities and authority

| Role | Who | Decides | Cannot decide |
|---|---|---|---|
| **Product Owner** | You | Scope, priorities, editions, pricing, risk acceptance, production release, spend | Technical design, code review |
| **CTO / Chief Architect** | Named human (fractional or full) | Architecture, ADRs, technology selection, technical risk | Commercial scope, statutory interpretation |
| **ERP Functional Consultant / BA** | Named human | Business process design, requirement detail, UAT scripts | Ledger policy |
| **Financial Systems Architect** | Named human + **external accountant reviewer** | Accounting engine design; approves posting rules and golden files | Statutory rates |
| **Statutory Reviewer (Bangladesh)** | External CA / VAT consultant / labour lawyer / customs broker | Whether a rule is `VERIFIED` | Product scope |
| **Engineering Lead** | Named human | Implementation strategy, code quality, staffing of workstreams | Architecture |
| **Engineers** | Humans + agents under review | Implementation detail inside an approved design | Architecture, contracts, accounting rules |
| **QA Lead** | Named human | Release gate pass/fail on quality | Scope changes |
| **Security Reviewer** | Named human (or contracted) | Security gate pass/fail | Commercial decisions |
| **AI Agents** | Tooling | *Nothing.* They propose, implement and test | Any approval, any posting, any production action |

**Non-negotiable separations.** The person who writes a posting rule does not approve it. The person who builds a payment flow does not release a payment. An agent never approves its own work.

## 3. Agent workflow

### 3.1 Session protocol (every agent, every session)

```
1  Read, in this order:
     PROJECT_MEMORY.md                (current phase, decisions, blockers, next task)
     docs/adr/*                        (binding decisions — never violate one)
     the module card for the target module (docs/generated or module README)
     docs/product/FRS.md §<domain>     (what must be true)
     docs/qa/TEST_STRATEGY.md          (how it will be proven)
     catalogue/modules.json            (dependencies — never import upward)
2  Inspect actual repository state: git status, failing tests, CI output.
3  State in one short block: current phase · module · dependency check · what will be
   done · how it will be proven · what is explicitly out of scope this session.
4  Work in small, coherent increments. One module, one vertical behaviour at a time.
5  Run the tests. Paste the actual result. Never claim a pass without output.
6  Update: code, tests, docs, PROJECT_MEMORY.md, module status, ADR if a decision changed.
7  Stop at a clean, committed, green state — never mid-migration, never with a broken build.
```

### 3.2 Hard rules for agents in this repository

| # | Rule | Why |
|---|---|---|
| 1 | **Never read, copy or paraphrase Frappe, ERPNext, HRMS, Odoo or any copyleft source code.** Benchmarks are studied for *behaviour*, never transcribed for *implementation*. | Licence contamination is unrecoverable (ADR-0001, ADR-0007) |
| 2 | **Never write an account number, tax rate, threshold or form number into code.** Use posting rules and country-pack references. | ADR-0004, ADR-0013 |
| 3 | **Never allow an AI actor to post, reverse, close, approve or file.** Those endpoints require a human actor assertion. | ADR-0008, owner's rule |
| 4 | **Never modify the master specification.** Deviations go into an ADR and are reported. | Document control |
| 5 | **Never leave a placeholder, `TODO`-as-design, or "configure later" for the owner.** If something cannot be decided, write the ADR, state the default, and proceed. | Owner is non-technical |
| 6 | **Never describe unverified work as complete or production-ready.** Use the status vocabulary. | Truthfulness rule |
| 7 | **Never run a destructive migration without a verified backup** and a documented rollback. | Master rule |
| 8 | **Never commit a secret**, never print one in a log, never place one in a prompt. | Security |
| 9 | **Always add tests with code.** A module without tests is not delivered. | ADR-0010 |
| 10 | **Always respect module boundaries.** If a needed dependency is upward, stop and write an ADR. | ADR-0002 |
| 11 | **Never widen scope silently.** New scope needs an epic and a trade-off. | Budget control |
| 12 | **Never merge on red.** Fix forward or revert. | Release integrity |

### 3.3 Task sizing and parallelism

- **One epic per workstream**, one module per branch, one behaviour per commit series.
- Parallel agents are safe only across **different modules at the same tier**, because their contracts are already fixed. Two agents in the same module require a human coordinator.
- Tasks that touch the ledger, tenancy, auth or contracts are **never** parallelised with other such tasks.
- A task expected to exceed ~2 days is decomposed first, in writing, in the branch description.

### 3.4 Definition of Done for an agent task

Real persistence (no in-memory fake); server-side validation; tenant isolation test; permission test; audit record test; workflow paths (approve/reject/reverse) where applicable; accounting impact defined and verified; unit + integration + contract + E2E where relevant; migration reviewed and reversible; error codes documented; i18n keys added; documentation and `PROJECT_MEMORY.md` updated; CI green with evidence attached.

## 4. Repository governance

| Aspect | Rule |
|---|---|
| Branching | `main` protected; feature branches `feat/<module>-<slug>`; one approved review required; no direct pushes to `main` |
| Commits | Conventional Commits; one logical change per commit; message states *why* |
| PRs | Template enforces: FRS IDs, test evidence, migration note, ADR link, risk, rollback |
| Reviews | Human review required for: ledger, tenancy, auth, money, migrations, contracts, statutory |
| Generated files | Committed and marked `GENERATED`; regenerated by a script, never hand-edited |
| Docs | Every decision in an ADR; every module has a card; `PROJECT_MEMORY.md` updated every session |
| Tags | `vX.Y.Z` with a release note and an evidence bundle |
| Secrets | Never in git; scanning enforced |

## 5. CI gates (agent-visible feedback loop)

`lint → type-check → unit → integration (real PostgreSQL) → contract diff → architecture boundaries → migration lint → licence scan → secret scan → SAST → dependency audit → invariant suite → tenant isolation suite → E2E (nightly) → load (release)`

A red gate is an instruction, not an opinion. Agents fix forward; humans decide when a gate itself must change (which is an ADR).

## 6. Documentation governance

| Document | Authority | Updated by |
|---|---|---|
| Master specification (root `.md`/`.docx`) | Product scope baseline — **read-only** | Nobody; changes only by owner decision recorded in an ADR |
| `PROJECT_MEMORY.md` | Current truth: phase, decisions, blockers, next task | Every session |
| `docs/adr/*` | Binding technical decisions | Architect; immutable once accepted |
| `docs/product/*` | Requirements | BA/architect with change record |
| `docs/architecture/*` | Design | Architect/engineers |
| `docs/generated/*` | Derived truth (matrix, graph, data dictionary) | Regenerated by tools |
| `docs/governance/MODULE_STATUS.md` | Implementation status — **never** inferred from prose | Updated with evidence only |
| `evidence/<phase>/*` | Proof for gates | Appended, never edited |

## 7. Cadence

| Rhythm | Activity | Output |
|---|---|---|
| Daily | Agent session per workstream; failing-test triage | Commits, green CI |
| Twice weekly | Human engineering review of agent output | Merges or rework |
| Weekly | Owner-visible progress note (plain language), risk changes, spend | One page |
| Every 2 weeks | Increment demo to a real or proxy user; retro | Demo record, adjustments |
| Every phase | Gate review with evidence bundle | Signed gate record |
| Quarterly | Architecture review; licence inventory re-verification; access review | ADRs, updated inventory |

## 8. Communication with the owner

- One page per week, in plain language: what works (demonstrable), what does not, what it cost, what needs a decision.
- Decisions are presented as options with a recommendation and a consequence, never as a technical question.
- No question to the owner that a documented default could answer.
- Bad news is delivered first, with the mitigation and the cost.

## 9. Risks inherent to the agent-led model, and their mitigations

| Risk | Mitigation |
|---|---|
| Agents produce plausible but wrong financial logic | Invariant tests, golden files reviewed by an accountant, mandatory human review of anything touching money |
| Agents confidently report success without evidence | Evidence requirement; CI gates; gate reviews read the artefacts, not the summary |
| Silent scope drift | Backlog discipline; per-session scope statement; phase gate diff of delivered modules against `modules.json` |
| Inconsistent architecture across parallel workstreams | ADRs + contract-first + boundary tests; parallel work restricted to different modules |
| Over-reliance on a single vendor's model | Provider-independent `LLMClient`; prompts versioned in-repo; no vendor-specific code in domain |
| Licence contamination via memorised code | Clean-room rule, provenance check in review, licence scan, no copyleft source in the working context |
| Loss of institutional knowledge when a session ends | `PROJECT_MEMORY.md` is mandatory reading and mandatory writing; no state in chat |

## 10. Onboarding a new human (or a new agent) in one day

Read `PROJECT_MEMORY.md` → `docs/adr/README.md` → `docs/architecture/ARCHITECTURE.md` → the module card for the assigned area → `docs/qa/TEST_STRATEGY.md`. Run the local stack from the README. Run the test suite. Pick a `P1` epic in your tier. If any step fails, fixing the onboarding path is the first task — it is a product defect, not an inconvenience.
