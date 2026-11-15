# Next epic — E07 Approval kernel (`PLT-16`, slice 1), and the decision it forces about the organisation model

> **Status: PLANNED — not started.** This document is the scope gate. It is written *before* any
> E07 code exists, so it claims nothing that has been built. Approved decisions are numbered
> `E07-1`…`E07-8`; the delivery record will answer each one and record where the build departed
> from this plan, exactly as `docs/reviews/EPIC_E06.md` does for E06.

| Field | Value |
|---|---|
| Epic | E07 — approval slice 1: **maker-checker on consequential actions** (the kernel of `PLT-16`) |
| Phase | P1 — platform |
| Status | **PLANNED — not started.** Scope gate |
| Predecessors on `main` | E01, E02 (identity, RBAC, AI boundary, audit), E04…E04d (accounting core), **E05** (receivables), **E06** (payables) — merged at `405e41f` |
| Catalogue truth | `PLT-16 Workflow & Approval Engine` (tier 2, P1) requires `PLT-01` ✓, `PLT-04` ✓ (RBAC; **ABAC scopes are not built**) and **`ORG-01` ✗** — the organisation model does not exist |
| Estimate | **3 person-weeks ≈ $18k** for the slice (Option B, §3) · 8 pw for the full engine + 5–8 pw for `ORG-01` |
| Closes | **D-49** (any one human can pay any bill) and the same gap on journal posting, control-account declaration and period close |
| Does not close | **D-44** (three-way matching — procurement), **D-50** (closed-period settlement), **D-48** (withholding rates) |
| Blocks nothing | It is additive: no table is renamed, no existing route changes behaviour unless a policy row exists |

---

## 1. Why this epic, and what the survey found

Your last report recommended `PLT-16` and then procurement. Looking at what `PLT-16` actually needs
changed the shape of the recommendation, so this gate starts with the finding rather than the plan.

**`PLT-16` in the catalogue is an 8 person-week engine** — designer, routing, delegation, escalation,
simulation (`docs/plan/BACKLOG.md` E15) — and it requires `ORG-01` **Organisation Administration**
(5 pw, `BACKLOG.md` E16), which has not been built. Two things I checked in the code rather than
assumed:

1. **There is no organisation model at all.** `backend/sql/` creates nine tables in `platform` —
   `tenant`, `tenant_setting`, `permission`, `role`, `role_permission`, `app_user`, `user_role`,
   `refresh_token`, `audit_event` — and nothing else outside `fin`. There is no company, branch,
   department, cost centre or entity tree. Every finance table is keyed on `tenant_id` alone.
2. **The ABAC half of `PLT-04` was not built either.** `docs/architecture/DATABASE_DESIGN.md` §5
   lists `platform.user_scope` and `platform.sod_conflict` as if they existed; neither table is in
   the schema. Authorisation today is RBAC plus the AI boundary — which is real and enforced in the
   database, but it has no notion of *where* a user may act.

So "build the workflow engine next" is not a 3-week epic. It is a 13–16 week programme
(`ORG-01` + engine + the authority matrix `PA-06`), and most of it is not what your largest recorded
control gap needs.

**What the gap needs is smaller and sharper.** `FRS.md` states the requirement in one line:

> **FR-XC-005** — *Consequential documents shall require approval per the effective authority
> matrix; a maker may not be the checker for the same document.*

The *checker* half of that sentence is the control. It does not need a designer, parallel branches,
delegation, escalation or an org tree. It needs: a policy that says *this action above this amount
needs a second human*, a record of who asked and who decided, and a database that refuses the second
human being the first.

That is Option B below, and it is what I recommend for E07.

## 2. What exists to build on — and it is the right foundation

| Existing capability | Why it makes this cheap |
|---|---|
| `platform.app_user`, `role`, `permission`, RBAC + the **human-only** permission flag | A checker is "a human holding permission X". Both halves already exist and are seeded from `40_seed_permissions.sql` |
| **ADR-0008 enforced in the database** — a trigger refuses granting a human-only permission to an AI identity | The approval decision must be human. The mechanism that makes that true already exists and is tested (`evidence/platform/ai_authority.txt`) |
| `platform.audit_event`, append-only by grant **and** by trigger | Every request and decision is written to the same trail as everything else — no second log to trust |
| The **declared, never inferred** pattern from E05/E06 | A policy is a row a human writes. No threshold in code, no document type in code, exactly like the control account and the aging edges |
| The **negative-control** harness pattern | "Drop the guard and show the forbidden state" is how every invariant in this repository is proven. Approvals get the same treatment |
| `tenant_session()` + RLS on every table | The approval tables get the same isolation, forced, with no exemption |

One thing does **not** exist and has to be added: the database does not know **who** is acting. Only
`app.tenant_id` is set on the transaction. Maker≠checker cannot be enforced by a trigger until the
acting user is in scope — see §7, which is the only genuinely new mechanism in this epic.

## 3. The options

| | Option A — full `PLT-16` + `ORG-01` | **Option B — approval kernel (recommended)** | Option C — `ORG-01` first | Option D — E02b instead |
|---|---|---|---|---|
| Scope | Org tree, effective dating, ABAC scopes, DOA matrix, designer, steps, delegation, escalation, simulation | Policy + request + decision tables, maker≠checker in the database, wired to the consequential actions that exist | Entity tree, effective-dated units, as-of queries, intercompany flags, ABAC scopes | MFA, email verification, password reset, invitations |
| Effort | 13–16 pw ≈ $80–95k | **3 pw ≈ $18k** | 5–8 pw ≈ $30–48k | 2 pw ≈ $12k |
| Closes | D-49 **and** the scope half of D-41/D-47 | **D-49**, on every action it is wired to | nothing user-visible; unblocks E17/E18/E19 and full `PLT-16` | D-3/D-5 (MFA, reset) |
| Risk | Large surface, no product value until a document uses it, and it will be designed before the second consumer exists | Small, testable, and the policy rows are data — the full engine can replace the *evaluation*, not the *records* | Enormous: a `company_id` on every finance table and in every statement query, plus every RLS policy, plus 15 harnesses | Blocked on your email-provider decision |
| Honest downside | 4 months before anything is safer | No org routing (all policies are tenant-wide), no delegation, no escalation, single-step | Delivers no control | Not the next epic; still blocked |

**Recommendation: Option B.** It is the largest control improvement per week in the whole backlog,
it is the piece that does not have to be thrown away when the full engine lands, and it is the only
option that can be finished in this epic's rhythm.

### 3.1 What Option B deliberately does **not** do

No workflow designer. No parallel or conditional steps. No delegation ("approve on my behalf until
Friday"). No escalation on timeout. No simulation. No routing by company, branch, department or cost
centre — **policies are tenant-wide until `ORG-01` exists**, and that is recorded as a defect rather
than hidden. No multi-step chains: one request, one decision.

If any of those turns out to be the actual requirement, this plan is the wrong shape and `ORG-01`
must come first. That is `E07-1` below.

## 4. What E07 delivers

1. **`platform.approval_policy`** — tenant data: which *action kind* needs approval, above which
   amount, which permission the checker must hold, from which date, and whether a second human is
   required at all. Nothing about any document type exists in Python.
2. **`platform.approval_request`** — one row per ask: kind, subject, amount, currency, requester,
   status (`REQUESTED` / `APPROVED` / `REJECTED` / `CANCELLED` / `EXPIRED`), decider, decided-at,
   reason. Insert-only for the runtime role except the single decision transition.
3. **The acting user in transaction scope** (`app.actor_id` GUC) so that maker≠checker, "the decider
   holds the approving permission", and "this approved request belongs to this subject" are enforced
   **by the database**, not only by the service.
4. **A gate on the consequential actions that exist today**, evaluated in one place:
   `POST /finance/ap/allocations` (pay / write off / apply a supplier credit), `POST
   /finance/ap/documents/{id}/post` (post a bill), `POST /finance/entries/{id}/post` (post a manual
   journal), `PUT /finance/ap/control` and `PUT /finance/ar/control` (declare a control account),
   `POST /finance/periods/{id}/close`. Which of these are **on by default is a decision (`E07-3`)**;
   the mechanism is the same for all of them.
5. **Fourteen-ish routes**: policies (list, declare, retire), requests (create, list, read, approve,
   reject, cancel), and a "what is waiting for me" queue. Exact surface in §8.
6. **An ADR — ADR-0017, "Approval semantics: one record, one decision, enforced in the database"** —
   because "who may approve what" is a policy a future module will need to cite, and because the
   `app.actor_id` GUC is a change to the transaction contract that ADR-0003 owns.

## 5. Migration `0009_approvals`, precisely

1. Create `platform.approval_policy`:
   `id`, `tenant_id`, `action_kind` (`CHECK` against a value list seeded from code **once**, then
   data), `threshold_amount numeric(20,4)`, `currency` (`NULL` = tenant currency), `approver_permission`
   (`FK platform.permission`), `requires_second_human boolean NOT NULL DEFAULT true`,
   `effective_from date NOT NULL`, `is_active boolean`, `created_at/created_by/version`.
   Unique live policy per `(tenant_id, action_kind, currency, effective_from)`.
2. Create `platform.approval_request`:
   `id`, `tenant_id`, `action_kind`, `subject_table text`, `subject_id uuid`, `amount`,
   `currency`, `requested_by uuid FK app_user`, `requested_at`, `status`, `decided_by uuid`,
   `decided_at`, `decision_reason`, `version`. Partial unique index: **one open request per
   subject** (`WHERE status = 'REQUESTED'`).
3. Triggers: maker≠checker, decider holds the permission, decision is one-way and immutable, amount
   and subject are immutable after insert, `app.actor_id` must be present and human, and the subject
   row must exist in the same tenant (§7).
4. `app.actor_id` set by `tenant_session()` alongside `app.tenant_id` — **one place**, with a test
   that asserts no session exists with a tenant and no actor.
5. RLS enabled **and forced**, one policy each, grants `SELECT, INSERT` for `approval_request` plus
   `UPDATE (status, decided_by, decided_at, decision_reason, version)`; **no `DELETE` anywhere**, on
   either table.
6. Downgrade refuses without `ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1`, as `0007` and `0008` do.

## 6. Semantics — the invariants this epic must make unrepresentable

1. **A maker is never the checker.** Enforced by trigger on `approval_request.decided_by` against
   the row's own `requested_by`, and again against the transaction's actor.
2. **A decision is one-way and final.** `REQUESTED → APPROVED | REJECTED | CANCELLED | EXPIRED`, and
   nothing leaves a terminal state. There is no "un-approve".
3. **An approval is about an amount and a subject, frozen at request time.** Changing the bill's
   amount after approval does not extend the approval; the gate reads the amount on the subject row
   and refuses if it differs from the request.
4. **One open request per subject.** Asking twice is a mistake, not a queue.
5. **Approval is not authority.** Being approved does not let a user without the posting permission
   post; both checks apply, and they are separate codes so a client can tell them apart.
6. **Everything is audited, twice**: an `audit_event` for the request and one for the decision, and
   the request row itself. The request row is the control; the audit rows are the history.
7. **Fail closed.** If a policy requires approval and no approved request exists, the action is
   refused. If the actor is not in scope, the request cannot be created or decided. If the policy
   table cannot be read, the action is refused rather than allowed.

## 7. The new mechanism: the acting user in the database

`tenant_session()` currently sets `app.tenant_id` only, so a trigger cannot tell who is acting. E07
adds `app.actor_id` (a `platform.app_user.id`, set with `set_config(..., is_local => true)` in the
same place, from the same `Principal`). Consequences, all of them deliberate:

* A trigger on `approval_request` refuses `decided_by = current_setting('app.actor_id')` — so a
  service bug cannot produce a self-approval, and neither can a client that guesses a request id.
* A trigger refuses a request or a decision when `app.actor_id` is absent or empty — approvals fail
  closed instead of defaulting to "system".
* The **AI boundary gets a second lock**: `app.actor_type` (if set) must be `HUMAN` for a decision,
  which is the same rule ADR-0008 already enforces at the permission layer.
* The gate on a consequential action reads the *approved* request and refuses if its `requested_by`
  equals the transaction's actor — i.e. the payer cannot pay their own request even if they somehow
  hold both permissions.

This is the piece to build and test first, and it is where the negative controls matter most: drop
the trigger, show a self-approval, roll back, show the refusal.

## 8. API, error codes, permissions

| Route | Permission | Purpose |
|---|---|---|
| `GET/PUT /api/v1/platform/approval-policies` | `platform.approval.read` / `.manage` (human-only) | read and declare thresholds |
| `POST /api/v1/platform/approval-requests` | the permission of the action being requested | ask for approval (the gate creates these automatically when a policy applies) |
| `GET /api/v1/platform/approval-requests` | `platform.approval.read` | filter by status, kind, subject, requester |
| `GET /api/v1/platform/approval-requests/{id}` | `platform.approval.read` | one request, with its policy snapshot |
| `POST …/{id}/approve`, `…/{id}/reject`, `…/{id}/cancel` | `platform.approval.decide` (human-only) for the first two; the requester for cancel | the one decision |
| `GET /api/v1/platform/approval-requests/pending` | `platform.approval.read` | "what is waiting for me" |

| New code | Meaning |
|---|---|
| `APPROVAL-REQUIRED` (409) | the action needs a decision and none exists |
| `APPROVAL-NOT-APPROVED` (409) | a decision exists and it is not an approval |
| `APPROVAL-SELF-DENIED` (403) | the decider is the requester |
| `APPROVAL-PERMISSION-MISSING` (403) | the decider does not hold the policy's permission |
| `APPROVAL-UNKNOWN` (404) | no such request |
| `APPROVAL-DECIDED` (409) | the request already left `REQUESTED` |
| `APPROVAL-AMOUNT-CHANGED` (409) | the subject's amount no longer matches the request |
| `APPROVAL-POLICY-INVALID` (422) | threshold negative, unknown permission, unknown kind |

Three permissions: `platform.approval.read`, `platform.approval.request`, `platform.approval.decide`
(the last human-only, per ADR-0008). A checker is not a manager: declaring a **policy** stays with
`platform.approval.manage`, human-only, and is the only way a threshold changes.

## 9. Tests and evidence plan

| Artefact | Proves |
|---|---|
| `tests/unit/test_approval_maths.py` (~20) | threshold boundaries, policy selection by kind/amount/date, amount-mismatch detection, status transitions |
| `tests/api/test_approval_authorisation.py` (~16) | permission gating, AI refusal on decide, self-approval refused over HTTP, problem+json |
| `tests/integration/test_approval_flow.py` (~28) | request → approve → pay on real PostgreSQL through the runtime role; reject leaves the bill untouched; two humans; `app.actor_id` present on every session |
| `tests/rls/rls_approval.test.mjs` (~30) | RLS forced on both tables, no cross-tenant request, no `DELETE`, the gate refusing each of the seven invariants |
| `tests/rls/rls_approval_control.test.mjs` (~18) | negative controls: drop each guard, show the forbidden state, roll back, show the refusal |
| `tests/api/test_*.py` (existing) | **unchanged behaviour when no policy exists** — the regression gate for the whole repository |
| `evidence/finance/approval_*.txt`, `migration_0009.txt` | raw captures, wired into both evidence scripts |

The one thing that must not happen: **an existing test changing.** With no policy rows, every current
action must behave exactly as it does today. If a test needs a new expectation, the design is wrong.

## 10. Estimate

| Slice | Effort |
|---|---|
| `app.actor_id` in the transaction contract + the six triggers + negative controls | 0.75 week |
| Policy + request tables, service, gate, 6 routes, 8 codes, 3 permissions, ADR-0017 | 1 week |
| Wiring the five consequential actions behind the gate (AP pay, AP post, journal post, control declare, period close) | 0.5 week |
| Tests (5 files, ~112 assertions), evidence, docs, review record | 0.75 week |
| **Total** | **3 weeks ≈ $18k** |

## 11. Acceptance criteria

1. With no policy row, every existing test passes **unmodified** and no action asks for approval.
2. With a policy for `AP_PAYMENT` above 50,000, a payment of 60,000 by a human is refused
   `409 APPROVAL-REQUIRED`; the same payment after an approval by a *different* human succeeds.
3. The requester cannot approve their own request — refused by the **database** with the service
   bypassed (`rls_approval_control`).
4. A rejected request leaves the bill unposted, unpaid and its open amount untouched.
5. Two humans, one decider, one decision: a second approve is `409 APPROVAL-DECIDED`.
6. Changing the bill's total after approval refuses the payment with `409 APPROVAL-AMOUNT-CHANGED`.
7. An AI actor cannot decide a request (`403 AUTH-AI-DENIED` at the permission layer,
   `APPROVAL-SELF-DENIED`/`HUMAN` check at the database).
8. Deciding without `app.actor_id` in scope is impossible — the harness proves the session fails
   closed rather than logging a decision by nobody.
9. Migration `0001 → 0009` applies to an empty database, both tables RLS-forced, no `DELETE` grant,
   downgrade refuses without the escape flag.
10. `README.md`, `backend/README.md`, `PROJECT_MEMORY.md`, `DATABASE_DESIGN.md` §5,
    `ARCHITECTURE.md` (L2 engines), the new `docs/adr/ADR-0017` and `docs/reviews/EPIC_E07.md` are
    updated in the same PR.

## 12. Decisions needed from you

1. **E07-1 (blocking) — the shape.** Option B (approval kernel, 3 pw, recommended), Option A (full
   engine + organisation model, 13–16 pw) or Option C (`ORG-01` first, 5–8 pw, no control gained).
   This is the only decision that changes the deliverable.
2. **E07-2 — who sets a threshold.** Recommended: a human with `platform.approval.manage`, tenant-wide,
   effective-dated, audited. Alternative: only the tenant owner.
3. **E07-3 — which actions ship with a default policy.** Recommended: **none**. The mechanism ships
   with zero policies — a tenant that wants payment approval declares a threshold; a tenant that does
   not is not silently changed. The alternative (AP payments on by default above some number) invents
   a control limit, which is not ours to choose (ADR-0013).
4. **E07-4 — does a bill need approval to be *posted*, or only to be *paid*?** Recommended: paid only.
   Posting a bill creates a liability that is visible and reconcilable; paying moves cash.
5. **E07-5 — expiry.** Recommended: no automatic expiry in slice 1; a stale request can be cancelled
   by its requester. The alternative is a scheduled job (`PLT-13` does not exist).
6. **E07-6 — one decision or a chain?** Recommended: one. A policy may require a second human; it may
   not require three.
7. **E07-7 — may a tenant disable the second human entirely** (`requires_second_human = false`)?
   Recommended: yes, and the row is still recorded — an approval that names one person is better
   evidence than no record at all.
8. **E07-8 — multi-company.** Adding a company/branch dimension to the ledger later is a large
   migration (every finance table, every statement query, every RLS policy, 15 harnesses). If
   multi-company is on the roadmap for v1.0, it should be decided **before** more documents
   accumulate. Recommended: decide now, build `ORG-01` as E08, and keep this epic's policies
   tenant-wide until it lands.

## 13. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| The gate is wired to a document that changes shape later | Medium | Policies are data keyed by `action_kind`; the gate is one function, not five copies |
| `app.actor_id` breaks a code path that opens a session without a principal | Medium | The setting is optional for reads and mandatory only where a decision or a gated action occurs — and the fail-closed test proves it |
| Approval theatre: a tenant sets a threshold and one person holds both permissions | High (that is the tenant's choice) | The permission split (`request` vs `decide`) and the maker≠checker trigger make self-approval impossible even then |
| It gets mistaken for the full engine | High | This document, the ADR, the review record and the defect list all say "slice 1" |
| Approval latency on a busy month-end | Low | Approving is one call; the pending queue is an index scan |

## 14. Closing note on honesty

E05 and E06 made the subledger tell the truth. E07 makes it possible to say **who let the money
leave**. It does not make it impossible for one person to run the whole finance function in a small
tenant — nothing in software can, and pretending otherwise would be the marketing document this
repository keeps refusing to write. What it does is make the *decision* explicit, attributable and
unenforceable by one pair of hands.

That is worth three weeks. The full engine is worth thirteen, and it should come after the
organisation model, not before it.
