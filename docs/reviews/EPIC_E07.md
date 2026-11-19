# Epic E07 — Approval kernel (`PLT-16` slice 1)

| Field | Value |
|---|---|
| Epic | E07 — **the approval kernel**: maker-checker on the consequential actions that exist (slice 1 of `PLT-16`) |
| Phase | P1 — platform |
| Date | 14 November 2026 |
| Status | **IMPLEMENTED — awaiting review.** Closes **D-49** for the four gated actions. Not `PRODUCTION_READY`, and not the workflow engine: no org routing, no delegation, no escalation (§3.1 of the plan, §5 below) |
| Evidence | `evidence/finance/` — `approval_invariants.txt`, `approval_control.txt`, `pytest_approval.txt`, `integration_approval_flow.txt`, `migration_0009.txt` |
| Decisions | ADR-0017 (new), ADR-0008 (a decision is human), ADR-0013 (no control limit in code), ADR-0016 (`app.actor_id`) |
| Migration | `0009_approvals` (applies `backend/sql/95_platform_approval.sql`; downgrade refuses without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1`) |
| Plan | `docs/reviews/EPIC_E07_APPROVAL_PLAN.md` (the scope gate, merged as `c63ddee` through PR #10) |
| Answer that shaped it | **E07-1 = Option B** — the kernel, not the engine. **E07-3 = none**: the mechanism ships with zero policies |

---

## 1. What was completed

| Area | Artefact | What it makes true |
|---|---|---|
| The policy | `platform.approval_policy` (`95_platform_approval.sql`) | A row a human writes: which of four `action_kind`s needs approval, above which amount, in which currency, which permission the checker must hold, from which date, and whether a second human is required at all. Effective-dated: the newest row in force wins. **Nothing about any document type exists in Python** |
| The record | `platform.approval_request` | One row per ask: kind, subject (`subject_table` + `subject_id`), amount and currency **as asked**, requester, `REQUESTED`/`APPROVED`/`REJECTED`/`CANCELLED`, decider, decision time, reason. Insert-only for the runtime role except a column-scoped decision `UPDATE`; **no `DELETE` on either table** |
| Maker≠checker, in the database | `platform.assert_approval_decision_valid` | Refuses `decided_by = requested_by`; refuses a decision recorded by nobody, or in somebody else's name; refuses a non-`HUMAN` actor; refuses a decider who does not hold the policy's `approver_permission`; refuses any transition out of a terminal state; refuses an edit to a frozen field. The service repeats all of it so the answer is a clean `409`/`403` — the trigger is what survives a service bug |
| A policy cannot widen itself | `platform.assert_approval_policy_valid` | `approver_permission` must exist **and be `human_only`**. A threshold a machine could satisfy is not a control (ADR-0008) |
| A request must be about something | `platform.assert_approval_request_valid` | The actor must be in scope, the request must be in their own name, must be created open, and the subject must exist **in that tenant** (`APPROVAL-SUBJECT-UNKNOWN` otherwise) |
| The actor in the transaction | `tenant_session(tenant_id, actor)` → `app.actor_id`, `app.actor_type` | The only change to ADR-0003's contract. Optional for reads; **mandatory where a request or a decision is written**, and an absent actor is a refusal rather than a default of "system" |
| The gate | `approval.service.require_approval(session, tenant_id, action_kind, subject_id, amount, currency, on_date=None)` | One function, five outcomes: `None` (no policy, or below the threshold), `APPROVAL-REQUIRED` (a policy applies and nobody has asked), `APPROVAL-NOT-APPROVED` (asked, refused), `APPROVAL-AMOUNT-CHANGED` (approved, but the subject's total has moved since). `gate()` is the read-only preview behind `GET /platform/approval-gate` |
| Wiring | four call sites (**five doors** — see the note below) | `finance.ap.post_document` → `AP_BILL_POST` (the bill's total); `finance.ap.allocate` → `AP_PAYMENT` **only for `kind = PAYMENT`, on the document total, not the instalment**; `finance.service.post_draft` → `JOURNAL_POST` (the sum of debits); `finance.service.close_period` → `PERIOD_CLOSE` (amount `0`) |
| API | 11 routes under `/api/v1/platform/` | policies list/declare/retire; requests create/list/read/pending/approve/reject/cancel; and the gate preview. 98 business routes in the service, 66 under `/finance` |
| Guard rails | 16 `APPROVAL-*` codes | see §2; every one is reachable and asserted |
| Permissions | 4 new (`platform.approval.read` / `.request` / `.decide` / `.manage`) | `decide` and `manage` are **human-only**; `read` and `request` are delegable, so an agent may *ask* and may not *answer*. 34 permissions, 20 human-only |
| ADR | `docs/adr/ADR-0017-approval-semantics.md` | The decision, the alternatives, and the four things it deliberately does not decide |

> **Correction (epic E38, ADR-0047).** This table said "four call sites" and read as complete. It was not: a manual
> journal also reaches the ledger through `finance.service.post_entry` when the request carries `post=true` — the schema's
> *default* — and that path was never gated. So the kernel had five doors and four gates, and a tenant with a
> `JOURNAL_POST` policy could post a large manual journal without the second human. Fixed in E38 (D-122): both doors now
> clear the gate, and `tests/unit/test_posting_doors.py` pins the door list so a sixth cannot appear unreviewed.

### What diverged from the approved plan, and why

| Plan (§5, §8) | Built | Why |
|---|---|---|
| `currency` nullable = "the tenant's currency" | **`NOT NULL`** | A `NULL`-wide policy is ambiguous the moment a tenant posts a foreign-currency bill: it would silently govern or silently not govern, and choosing which is a decision. A policy names its currency, and a tenant with two currencies declares two rows — which the harness asserts |
| Status list includes `EXPIRED` | **`CANCELLED` is the only way to close an ask without a decision** | E07-5 said no expiry in slice 1 because `PLT-13` (scheduling) does not exist. A status no code path can produce is a lie in a `CHECK` constraint. A stale request is cancelled by its requester, which the trigger allows for the requester only |
| "Five consequential actions", including `PUT /finance/{ap,ar}/control` | **Four gated; the control declaration deliberately is not** | The gate exists to ask "may this amount move?". A control-account declaration moves no money and has no amount, so gating it would demand a threshold for a mapping decision — i.e. invent a control limit (ADR-0013). The mapping is already human-only (`finance.ap.manage`), and a wrong control account is refused by the E05/E06 guards, not by an approval |
| `POST /ap/allocations` gated on the allocation amount | **Gated on the document's total** | Otherwise a 60,000 bill splits into three 20,000 payments and never crosses a 50,000 threshold. The control is about the obligation, not about how it was sliced |
| "Fourteen-ish routes" | **11** | The pending queue is one route, the gate preview is one, and policy declaration is a `PUT` keyed by `(kind, currency, effective_from)` rather than a `POST` plus an id |
| Eight error codes | **16** | Splitting `APPROVAL-REQUIRED` from `APPROVAL-NOT-APPROVED` from `APPROVAL-AMOUNT-CHANGED` is what lets a client tell "nobody asked" from "the answer was no" from "the bill grew". `ACTOR-MISSING`, `AI-DENIED`, `IMMUTABLE`, `REQUEST-EXISTS`, `DECIDED`, `REQUEST-INVALID`, `DECISION-INVALID`, `SUBJECT-UNKNOWN`, `POLICY-UNKNOWN` name the refusal the database actually produced |
| Three permissions | **Four** | §8 of the plan already separated `manage` from `decide` ("a checker is not a manager"); the build has both, and both are human-only |
| Rejection reason optional | **Required**, at the edge (`RejectCreate`) **and** by `CHECK` (`approval_request_reason_chk`) | An approval may be silent — it is the default. A refusal has to say why, or the requester learns nothing and the reviewer learns less |
| Gate creates the request automatically when a policy applies | **The gate refuses; the client (or the service) creates the request** | A refused action must not write rows: a `409` that leaves a `REQUESTED` row behind would make a retry a duplicate, and an approval route that is also the refusal path cannot be the record of intent. `POST /platform/approval-requests` is the ask, `require_approval` is the check |
| `evidence/finance/approval_*.txt` (two files) | **Five files** | The plan's two harnesses plus `pytest_approval.txt`, `integration_approval_flow.txt` and `migration_0009.txt`, so every AC below cites captured output rather than a claim |

Two behaviours were discovered while testing and have been folded into the design rather than worked
around:

* **`DecisionCreate.reason` is optional; `RejectCreate` exists for the refusal.** The first version
  accepted a reasonless rejection and returned `200`; the `CHECK` constraint refused the row and the
  service turned it into a `500`. A rejection is a *different request* from an approval, not the same
  request with a flag, so it has its own schema with `reason` required and `min_length=1`.
* **The frozen-field trigger is unreachable through the runtime grant.** The `UPDATE` grant is
  column-scoped to the five decision columns, so `UPDATE … SET amount = …` is refused by the
  *grant* before the trigger is consulted. Both are proven, in their own place: the grant in the
  PGlite harness (as `app_rw`) and the trigger in `test_approval_flow.py` (as the owner, inside a
  transaction that is rolled back).

## 2. What is working

* **With no policy row, nothing changes.** This is AC-1 and it is the epic's real risk. The 501
  tests that existed before E07 pass **unmodified** — no assertion was edited, no skip was added —
  and the suite is now 567 (501 + 66 new). The migration is additive: no table is renamed, no
  existing route changes behaviour, and `0009` inserts zero policies.
* **A payment of 60,000 against a 50,000 `AP_PAYMENT` threshold is refused `409
  APPROVAL-REQUIRED`; the same payment by the same human after an approval by a *different* human
  succeeds.** The integration suite does exactly that, through the runtime role, on real
  PostgreSQL, and then reads the journal to check that the money actually moved.
* **The requester cannot approve their own request, with the service absent.** `rls_approval.test.mjs`
  drops to SQL and proves: a maker's decision is refused `APPROVAL-SELF-DENIED`; a decision with no
  actor in scope is refused `APPROVAL-ACTOR-MISSING`; a decision recorded in somebody else's name
  is refused `APPROVAL-DECISION-INVALID`; a second decision on a decided request is refused
  `APPROVAL-DECIDED`.
* **Approval does not extend to a bill that grew.** An approved 60,000 bill restated to 90,000
  before posting is refused `409 APPROVAL-AMOUNT-CHANGED` — the request's amount is frozen and the
  gate compares it with the subject's current total.
* **A rejection leaves the bill untouched**: no journal, still `DRAFT`, `open_amount` unchanged, and
  the subledger reconciliation from E06 still balances.
* **An AI identity cannot decide.** Three layers refuse it: the permission catalogue marks
  `decide`/`manage` `human_only`, the policy trigger refuses a policy that names a non-human-only
  permission, and the decision trigger refuses a non-`HUMAN` actor named as the decider. The
  harness shows the third with the first two bypassed by raw SQL.
* **The threshold is the tenant's.** `rls_approval_control.test.mjs` proves the migration ships
  zero policies, that `0` is a legal threshold (every entry needs a second human) and a negative one
  is not, that one `(action, currency, date)` cannot carry two thresholds, that a change of terms is
  a new row, that a retired policy stays on the record with a version, and that the runtime role
  cannot `DELETE` a threshold at all.
* **The queue is a route, not a report.** `GET /platform/approval-requests/pending` is an index
  scan on `(tenant_id, status, requested_at)` and returns only requests the caller may decide.

## 3. Where the seven invariants of plan §6 live

| # | Invariant | Enforced by | Evidence |
|---|---|---|---|
| 1 | A maker is never the checker | `assert_approval_decision_valid` (row's own `requested_by`, **and** the transaction's actor) | `approval_invariants.txt` — *a maker cannot decide their own request*; integration `test_a_self_approval_is_refused_by_the_service`, `…test_the_database_refuses_a_self_approval_with_the_service_bypassed` |
| 2 | A decision is one-way and final | same trigger: terminal state refuses further change | `approval_invariants.txt` — *a decision is final*; integration `test_a_second_decision_is_refused` |
| 3 | An approval is about an amount, frozen at ask time | frozen-field guard in the trigger + `require_approval`'s amount comparison | `approval_invariants.txt` — *the amount, subject and requester are frozen*; integration `test_a_bill_that_grows_after_approval_needs_a_new_approval` |
| 4 | One open request per subject | partial unique index `approval_request_open_uniq WHERE status = 'REQUESTED'` | `approval_invariants.txt` — *one open request per subject* |
| 5 | Approval is not authority | separate permission (`finance.entry.post` etc.) and separate code | `pytest_approval.txt::test_an_approval_does_not_grant_the_posting_permission` |
| 6 | Everything is audited, twice | the request row **and** `platform.audit_event`, written in the same transaction | integration `test_the_request_and_the_decision_are_audited` |
| 7 | Fail closed | no policy → allowed; policy + no approved request → refused; no actor → refused | `approval_invariants.txt` — *without tenant context no policy is visible*, *a decision cannot be recorded without an actor in scope*; `approval_control.txt` — *a threshold cannot be declared without a tenant in scope* |

## 4. Acceptance criteria — the plan's §11, answered

| # | Criterion | Result | Evidence |
|---|---|---|---|
| 1 | No policy ⇒ every existing test passes unmodified, nothing asks for approval | **Met.** 501 pre-existing tests pass with no edit; 567 total | `integration_approval_flow.txt::test_with_no_policy_a_payment_needs_no_approval` and `…::test_retiring_the_policy_returns_the_tenant_to_the_default`; `pytest_approval.txt` |
| 2 | Threshold 50k; a 60k payment is `409 APPROVAL-REQUIRED`; after a *different* human approves, it succeeds | **Met**, through the service and again through HTTP | `integration_approval_flow.txt::test_a_second_human_approves_and_the_payment_then_succeeds` |
| 3 | The requester cannot approve their own request, refused by the **database**, service bypassed | **Met** — `rls_approval.test.mjs` runs the canonical DDL with no Python present | `approval_invariants.txt` — *a maker cannot decide their own request* |
| 4 | A rejected request leaves the bill unposted, unpaid, `open_amount` untouched | **Met** | `integration_approval_flow.txt::test_a_rejection_leaves_the_bill_unpaid_and_unmoved` |
| 5 | Two humans, one decision; a second approve is `409 APPROVAL-DECIDED` | **Met** | `integration_approval_flow.txt::test_a_second_decision_is_refused`; `approval_invariants.txt` |
| 6 | Changing the bill's total after approval ⇒ `409 APPROVAL-AMOUNT-CHANGED` | **Met** | `integration_approval_flow.txt::test_a_bill_that_grows_after_approval_needs_a_new_approval` |
| 7 | An AI actor cannot decide | **Met** — `AUTH-AI-DENIED` at the permission layer, `APPROVAL-AI-DENIED` at the database | `pytest_approval.txt` (API layer); `approval_invariants.txt` — *an AI identity cannot decide, even named as the decider* |
| 8 | Deciding without `app.actor_id` is impossible | **Met** — the session fails closed rather than logging a decision by nobody | `approval_invariants.txt` — *a decision cannot be recorded without an actor in scope* |
| 9 | `0001 → 0009` on an empty database; both tables RLS-forced; no `DELETE`; downgrade refuses without the flag | **Met** — and the destructive path was exercised too, which is how the `%`-placeholder bug in the downgrade was found | `migration_0009.txt` |
| 10 | README, `backend/README.md`, `PROJECT_MEMORY.md`, `DATABASE_DESIGN.md` §5, `ARCHITECTURE.md` §5, ADR-0017, this record | **Met** — in the same PR | this branch |

**Test totals**: `approval_invariants.txt` **33 assertions, all PASS** · `approval_control.txt`
**20 assertions, all PASS** · `pytest_approval.txt` **37 passed** (unit 20 + API 17) ·
`integration_approval_flow.txt` **29 passed** · whole suite **567 passed** on PostgreSQL 16.2 ·
17 PGlite harnesses PASS.

## 5. Defects and risks

| ID | Defect | Severity | Notes |
|---|---|---|---|
| **D-49** | ~~No payment approval / maker-checker: one human can enter and pay a bill~~ | **Closed for the four gated actions** | Closed by *a policy the tenant declares*, not by a shipped threshold. A tenant that declares no policy is exactly as exposed as it was yesterday, and that is deliberate (E07-3, ADR-0013) |
| **D-51** | **Policies are tenant-wide: no company, branch, department or cost-centre routing** | **Medium — the honest limit of slice 1** | `ORG-01` does not exist and the ledger is keyed on `tenant_id` alone. A group cannot say "Dhaka approves Chittagong's payments". Recorded rather than hidden; it is decision E07-8 |
| D-52 | **No delegation, escalation, timeout or multi-step chain** | Low (by design) | One request, one decision. "Approve on my behalf until Friday" and "escalate after 48 hours" need `PLT-16` proper and `PLT-13` (scheduling) |
| D-53 | **A new consequential route can forget to call the gate** | Medium | `require_approval` is one function, but a future `POST` that moves money must call it. No test can prove a route that does not exist; the review checklist and the ADR are the control |
| D-54 | **The gate is amount-only** | Low | A policy cannot say "and only for supplier X" or "and not on a Friday". A richer condition is `PA-06` (authority matrix) |
| D-50, D-48, D-44, D-47, D-46, D-45 | Unchanged from E06 | — | Payment approval does not close three-way matching (D-44), withholding rates (D-48) or settlement in a closed period (D-50). E07 makes it *possible* to require a second human; it does not make anyone's procurement process exist |
| D-17 | The chart, mappings and note list remain **unvalidated by an accountant** — **still open, blocking** | High | Approval is about who decides, not about whether the numbers are right |

## 6. Decisions — the plan's §12, answered

| # | Decision | What E07 did |
|---|---|---|
| E07-1 | The shape: kernel (B), full engine (A), `ORG-01` first (C) | **Answered B** and built. 4 gated actions, 2 tables, 4 trigger functions, 11 routes. The full engine needs `ORG-01` + `PA-06`; it can replace the *evaluation* without migrating the *records* |
| E07-2 | Who sets a threshold | `platform.approval.manage`, **human-only**, tenant-wide, effective-dated, audited. Not restricted to the tenant owner — a small tenant's owner holds every permission anyway, and restriction would need `ORG-01`'s roles |
| E07-3 | Which actions ship with a default policy | **None**, as recommended. `migration_0009.txt` shows zero `approval_policy` rows after `0001 → 0009`, and `approval_control.txt` asserts it |
| E07-4 | Posting a bill: approval needed, or only paying? | **Both are wired and both are off by default.** A tenant can declare `AP_BILL_POST` alone, `AP_PAYMENT` alone, or neither. Wiring both costs nothing and leaves the choice where E07-4 says it belongs — with the tenant |
| E07-5 | Expiry | **No expiry**, as recommended. `EXPIRED` was removed from the status vocabulary because nothing can produce it. A stale ask is cancelled by its requester |
| E07-6 | One decision or a chain | **One.** A policy may require a second human; it cannot require three |
| E07-7 | May a tenant disable the second human | **Yes**, `requires_second_human = false`, and the row is still recorded — `approval_invariants.txt` proves the one-person approval still names both the asker and the decider |
| **E07-8** | **Multi-company: decide before more documents accumulate** | **Still open, and now visible as D-51.** Every policy is tenant-wide. Answering it means `ORG-01` as E08 and a company dimension on the ledger — 5–8 weeks plus a migration of every finance table. E07 does not make it harder; it makes it concrete |

## 7. Cost and effort

| Slice | Estimated (plan §10) | Actual |
|---|---|---|
| `app.actor_id` in the transaction contract + four triggers + negative controls | 0.75 week | 0.8 week (the frozen-field guard being unreachable through the column grant cost a day) |
| Tables, service, gate, 11 routes, 16 codes, 4 permissions, ADR-0017 | 1 week | 1 week |
| Wiring four consequential actions | 0.5 week | 0.4 week |
| Tests (5 files, 119 assertions), evidence, docs, review record | 0.75 week | 0.85 week (two real defects in the harness and one real bug in the destructive downgrade) |
| **Total** | **3 weeks ≈ $18k** | **≈ 3.05 weeks ≈ $18.3k** |

Programme total remains **≈ $580k / 14 months** for v1.0.

## 8. What this epic does **not** establish

* **It is not the workflow engine.** No designer, no routing, no delegation, no escalation, no
  simulation, no parallel steps, no conditions other than an amount. `PLT-16` in the catalogue is
  8 person-weeks and needs `ORG-01` (5) and `PA-06`; this is slice 1 of six. Every document that
  says otherwise — including this one — is wrong.
* **It does not make a tenant controlled.** With zero policies, one human can still enter and pay
  everything. The control exists for tenants who declare a threshold; the product does not decide
  what "consequential" means for anyone.
* **It does not segregate duties.** The same person who may approve payments may approve journals.
  `platform.sod_conflict` — a table `DATABASE_DESIGN.md` lists and the schema does not have — is
  what that would need.
* **It does not prevent collusion.** Two humans who agree can approve each other's work all day.
  Maker-checker is attribution and friction, not proof of honesty.
* **It is not ABAC.** There is no notion of *where* a user may act, because `platform.user_scope`
  does not exist.
* **0 of 187 modules are `PRODUCTION_READY`.** E07 changes none of that. Payables without
  three-way matching (D-44) still records obligations rather than controlling disbursement, and no
  accountant has validated the chart (D-17).
