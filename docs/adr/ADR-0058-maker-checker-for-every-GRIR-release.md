# ADR-0058 — Require a second human for every GR/IR release action

| Field | Value |
|---|---|
| Status | ACCEPTED — owner decision |
| Date | 14 November 2026 |
| Related | ADR-0008 (human-only financial authority), ADR-0017 (approval kernel), ADR-0033 (GR/IR write-off), ADR-0034 (restore), ADR-0035 (catch-up), D-93 |

## Context

GR/IR write-offs, restores and catch-ups are human-only and audited, but no approval threshold or checker policy is
defined. D-93 records the owner question: who may release an amount, and who counts as a checker in a small tenant?
The owner selected **maker-checker for every amount**.

These are distinct consequential acts. A write-off releases an accrued liability; a restore reinstates it; a catch-up
creates accruals for earlier deliveries. A catch-up may contain multiple lines, but E26 deliberately models the
request as one batch and the journals as its evidence.

## Decision

1. **Each GR/IR write-off, restore and catch-up requires approval, independent of amount.** There is no configurable
   amount below which one person may act alone. The policy is not disabled by omitting a tenant threshold.
2. **Maker and checker must be different human users.** AI/service actors may not request, decide, or execute a
   GR/IR release action. The existing database-enforced maker/checker rule in the approval kernel is the governing
   invariant.
3. **The approval covers an immutable proposal, not a completed posting.** The proposal records the complete
   operation (subject lines, quantities, effective date, reason and derived amount); it cannot be edited after
   approval. Only the approval completion path may create the immutable release/catch-up rows and their balanced
   journal evidence. A changed proposal requires a new approval.
4. **A catch-up batch is one approval unit.** Its proposal contains all selected lines and their aggregate value in
   the company's functional currency. Each line still produces its own journal, preserving the E26 proof and
   document trace. A batch is approved or rejected as a whole; partial approval is not introduced.
5. **Use the existing approval decision authority.** The checker must hold the human-only `platform.approval.decide`
   permission in the owning tenant; the existing database guard verifies the permission and that the checker differs
   from the maker. The operation's existing human-only procurement permission remains required of the maker.
6. **The approval is part of the product boundary, not an optional setting.** A missing approval record, an
   unapproved/rejected/cancelled request, a different actor, or a proposal whose snapshot no longer matches is a
   refusal; it must not post a journal or consume a ledger number.
7. **Implementation follows company scope.** Proposals and approval records for these actions carry the company
   identifier from ADR-0057. Until the company migration is complete, this ADR changes no runtime behavior; the
   existing one-person actions remain as-is and D-93 is not described as implemented.

## Consequences

- D-93's policy choice is resolved; implementation remains queued behind company scope (ADR-0057) because each
  proposal must name the company whose GR/IR configuration it uses.
- The current synchronous release endpoints will need a staged proposal/approval/completion lifecycle. They may not
  post first and request approval afterwards.
- Batch catch-up stays atomic from the approver's perspective and auditable per line in the ledger.
- A three-user tenant can operate with one maker and another user holding `platform.approval.decide`; a single-user
  tenant cannot complete these actions until a second human is provisioned. This is the accepted control cost.
- Tests must prove no entry number is consumed and no release row is created on every refusal, and prove the
  database rejects direct posting that bypasses approval.

## Alternatives

- **Set a monetary threshold and allow single-person releases below it.** Rejected by the owner: the selected control
  applies regardless of amount.
- **Let the initiating user approve their own request.** Rejected: it is not maker-checker and violates ADR-0017's
  invariant.
- **Add an approval permission specific to each release action.** Rejected for the first slice: the existing
  human-only `platform.approval.decide` is the approval authority. A future role matrix may narrow who holds it,
  without changing this action-level rule.
- **Post first, then create an approval request.** Rejected: a refused or pending decision cannot undo an immutable
  journal or safely return a spent sequence number.

## Approval

The owner selected `Require two-person approval for every amount` on 14 November 2026. The approval lifecycle,
company scope and bypass controls remain implementation acceptance criteria, not completed behavior.
