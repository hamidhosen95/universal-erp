# ADR-0017 — Approval semantics: one record, one decision, enforced by the database

| Status | ACCEPTED | Date | 14 Nov 2026 | Related | ADR-0003, ADR-0008, ADR-0013, ADR-0014, ADR-0016 |
|---|---|---|---|---|---|

## Context

The largest control gap recorded against this repository is **D-49**: any one human holding
`finance.ap.pay` and `finance.ap.post` can enter a bill and pay it without a second pair of eyes.
`FRS.md` states the requirement in one line:

> **FR-XC-005** — Consequential documents shall require approval per the effective authority
> matrix; a maker may not be the checker for the same document.

Three things had to be decided before any code was written:

1. **Where the refusal lives** — the service, the database, or both.
2. **What an approval *is*** — a status flag on the document, an audit event, or a row of its own.
3. **Where the threshold comes from** — the product, or the tenant.

The organisation model (`ORG-01`) does not exist, and the ABAC half of `PLT-04` was never built
(`platform.user_scope` is a row in a design document, not a table). So the authority matrix cannot
be consulted: whatever is built now must work with *tenant-wide* terms, and must not pretend
otherwise.

## Decision

1. **The refusal lives in the database, and the service repeats it.** Three trigger functions on
   `platform.approval_request` (`assert_approval_request_valid`, `assert_approval_decision_valid`)
   and one on `platform.approval_policy` (`assert_approval_policy_valid`) refuse the forbidden
   states. The service performs the same checks first so a client gets a clean `409`/`403` rather
   than a `500`, and so the message names the person. **Only the database survives a service bug**,
   which is why every invariant has a negative control in `rls_approval.test.mjs`.
2. **An approval is a row, not a flag.** `platform.approval_request` carries the action kind, the
   subject (`subject_table` + `subject_id`), the amount and currency **as asked**, the requester,
   the status, the decider, the decision time and the reason. A status column on `fin.ap_document`
   would have made "who approved this" a `decided_by` column on each document — five tables, five
   answers, and no history when a decision is superseded. The request row is the control; the
   `platform.audit_event` rows are the history.
3. **One decision, one way.** `REQUESTED → APPROVED | REJECTED | CANCELLED`. There is no
   `EXPIRED` state, because no scheduler exists to expire anything (`PLT-13` is not built), and a
   status nothing can produce is a lie in a `CHECK` constraint. There is no "un-approve": a
   terminal state is terminal, refused by `assert_approval_decision_valid`. A stale request is
   cancelled by its requester.
4. **The amount and the subject are frozen at request time.** An approval is about an amount. If
   the bill's total changes after the approval, the approval no longer covers it: the frozen-field
   trigger refuses an edit to `amount`/`subject_id`/`currency`/`requested_by`, and the gate
   compares the subject's current total with the request's amount and refuses with
   `APPROVAL-AMOUNT-CHANGED`. Approval does not follow a document that grows.
5. **A maker is never the checker — mechanically.** `assert_approval_decision_valid` refuses
   `decided_by = requested_by`, refuses an actor that is not `HUMAN`, refuses a decider that does
   not hold the policy's `approver_permission`, and refuses a decision recorded in somebody else's
   name. The single exception is a tenant that declares `requires_second_human = false`, which is
   the tenant's own choice and is recorded on the policy row.
6. **The threshold is a row a human writes, and nothing else.** The product ships **zero**
   policies: `0009` creates the tables and inserts no threshold. A tenant that wants payment
   approval declares one with `platform.approval.manage` (human-only). This is ADR-0013 applied
   literally — a control limit is a localisation decision, not an engineering one, and inventing
   "payments over 50,000 need approval" would put a number in code that no accountant in Dhaka
   agreed to.
7. **One open request per subject per action** (partial unique index `WHERE status = 'REQUESTED'`).
   Asking twice is a mistake, not a queue. A second ask after a rejection is a new row — the
   refusal is history, not a blocker.
8. **The acting user enters the transaction contract.** `tenant_session(tenant_id, actor)` sets
   `app.actor_id` and `app.actor_type` alongside `app.tenant_id` with `set_config(..., is_local =>
   true)`. A trigger cannot know who is acting from `app.tenant_id` alone, so this is the enabling
   mechanism for decision 5, and it is the only change this epic makes to ADR-0003's contract. It
   is **optional for reads** and **mandatory where a request or a decision is written**: an empty
   or absent actor is a refusal (`APPROVAL-ACTOR-MISSING`), never a default of "system".
9. **Approval is not authority.** Being approved does not let a user without the posting
   permission post. Both checks apply and they are different codes, so a client can tell "you may
   not do this at all" (`AUTH-FORBIDDEN`) from "nobody has said yes yet"
   (`APPROVAL-REQUIRED`).

## Alternatives considered

| Option | Why not |
|---|---|
| Service-only enforcement (a Python guard around each consequential route) | It is the bug it is meant to catch: one forgotten call site, one refactor, one `if settings.TESTING`. Every other invariant in this repository is enforced in the schema, and the negative controls exist because that is what makes the claim true |
| A `decided_by` column on each gated table | Five tables, five definitions of "approved", no record of a rejection, no amount freeze, nothing to show a reviewer asking "who said yes and when" |
| An audit-event-only approval | `platform.audit_event` is append-only history, deliberately not readable as state. Deciding "is this approved" by querying the audit trail makes the trail load-bearing, and the trail is meant to be evidence, not state |
| A default threshold shipped in code | ADR-0013. A control limit is the tenant's statutory/cultural decision; a number in code is a number nobody approved |
| Full `PLT-16` (designer, routing, delegation, escalation) | It needs `ORG-01` and `PA-06`; 13–16 weeks for a capability whose *records* are the durable part. This slice ships the records, so the engine can replace the evaluation later without a migration of history |
| Reusing `fin.ar_control`-style "declared by a human" checks only | Those guard a mapping, not a decision about an amount, and they cannot express "this person may not decide this request" |

## Consequences

**What becomes true**

* A tenant can declare "a payment over X needs a second human", and after that declaration is in
  force, one person cannot both enter and pay a bill — refused by the database, not by a route.
* Every decision is attributable: who asked, who decided, when, and why (a rejection must say why,
  by `CHECK` constraint and by API validation).
* With no policy row, nothing changes. That is the acceptance criterion the epic is judged on and
  the reason the migration is additive: no table is renamed, no route changes behaviour, and the
  501 tests that existed before E07 pass **unmodified**.

**What this ADR does not decide, and does not pretend to**

* **No organisation model.** Policies are tenant-wide. A group with three companies cannot say
  "the Dhaka finance manager approves Chittagong's payments", because there is no branch dimension
  in the ledger. Recorded as defect D-51 and the subject of decision E07-8.
* **No delegation, escalation, timeout, parallel branches or simulation.** Slice 1 is one request,
  one decision.
* **No amount *ranges*.** A policy says "above this amount", not "above this and below that".
* **No separation of duties across actions.** Nothing stops the same person who approves payments
  from approving journals; that is `platform.sod_conflict`, which does not exist.
* **The gate is only as good as its call sites.** Five consequential actions exist and four are
  wired (AP payment, AP bill post, journal post, period close). The control-account declaration is
  not gated — see `docs/reviews/EPIC_E07.md` §3 for why. A future route that posts money must call
  `require_approval`, and no test can prove a route that does not exist yet.

## Compliance

* ADR-0008: a decision must be human; the policy may only name a `human_only` permission, and the
  decision trigger refuses a non-`HUMAN` actor even if the permission were granted.
* ADR-0013: zero default policies, no threshold in code, error messages carry no statutory values.
* ADR-0014: the schema is the source of truth — the invariants live in `backend/sql/95_platform_approval.sql`
  and are proven by executing that file, not by executing a service layer that uses it.
* ADR-0015: the isolation evidence is `evidence/finance/approval_invariants.txt` (RLS forced, no
  cross-tenant request) and `approval_control.txt` (the threshold is the tenant's).
* ADR-0016: `app.actor_id` extends the transaction contract introduced there; the actor is a
  `platform.app_user.id` resolved from the token, never from a header or a body field.
