# Architecture Decision Records

Decisions are immutable once accepted. To change a decision, write a new ADR that supersedes the old one; never edit history.

| ADR | Title | Status | Owner approval |
|---|---|---|---|
| [0001](ADR-0001-platform-foundation.md) | Platform foundation: Frappe vs specified stack | PROPOSED | **Yes** |
| [0002](ADR-0002-modular-monolith.md) | Modular monolith with enforced bounded contexts | PROPOSED | No |
| [0003](ADR-0003-multi-tenancy.md) | Multi-tenancy: RLS-first with isolation tiers | PROPOSED | No |
| [0004](ADR-0004-accounting-core.md) | Accounting core: posting pipeline, immutable ledger | PROPOSED | **Yes** (with accounting review) |
| [0005](ADR-0005-money-and-quantity.md) | Money, quantity, FX and rounding representation | PROPOSED | No |
| [0006](ADR-0006-rnd-project-dimension.md) | R&D Project ID as a governed dimension from P2 | PROPOSED | **Yes** |
| [0007](ADR-0007-licence-and-dependency-policy.md) | Licence-clean dependency policy and substitutions | PROPOSED | **Yes** (legal review) |
| [0008](ADR-0008-ai-governance.md) | AI governance: no autonomous financial posting | PROPOSED | **Yes** |
| [0009](ADR-0009-identifiers-and-numbering.md) | Identifiers, document numbers, sequence integrity | PROPOSED | No |
| [0010](ADR-0010-testing-and-release-gates.md) | Test strategy, invariants, release gates | PROPOSED | **Yes** |
| [0011](ADR-0011-api-contract-first.md) | Contract-first API with generated TS client | PROPOSED | No |
| [0012](ADR-0012-metadata-driven-document-layer.md) | Metadata-driven document layer | PROPOSED | No |
| [0013](ADR-0013-localization-packs.md) | Localization packs: effective-dated and review-gated | PROPOSED | **Yes** (with professional review) |
| [0014](ADR-0014-schema-source-of-truth.md) | Canonical SQL migrations executed through Alembic | PROPOSED | No |
| [0015](ADR-0015-isolation-evidence.md) | Security controls proven on a real engine, with a negative control | PROPOSED | No |
| [0016](ADR-0016-identity-and-ai-authority.md) | First-party identity with database-enforced AI authority | PROPOSED | **Yes** (ADR-0008 policy) |
| [0017](ADR-0017-approval-semantics.md) | Approval semantics: one record, one decision, enforced by the database | ACCEPTED | **Yes** (the `app.actor_id` transaction contract, and the four gated actions) |
| [0018](ADR-0018-procurement-slice-1.md) | Procurement slice 1: an order is a commitment, matching is exact | ACCEPTED | No |
| [0019](ADR-0019-gr-ir-accrual.md) | Goods received, not invoiced: a perpetual GR/IR accrual proven from the documents | ACCEPTED | **Yes** (the account a liability is parked in) |
| [0020](ADR-0020-job-semantics.md) | Job semantics: at-least-once, a lock that is an index, a dead letter that stays | ACCEPTED | **Yes** (`platform.job.manage` is human-only) |
| [0021](ADR-0021-notification-semantics.md) | Notification semantics: a message is a fact, a channel is a job, a recipient is a permission | ACCEPTED | **Yes** (`platform.notification.monitor` is human-only) |
| [0022](ADR-0022-supervision.md) | Supervision: silence needs two instruments, and the fleet is not tenant data | ACCEPTED | No |
| [0023](ADR-0023-receivables-close.md) | The close reconciles both sides of the ledger | ACCEPTED | No |
| [0024](ADR-0024-provenance.md) | Provenance: a trace is a checklist for one entry, and never reads around a permission | ACCEPTED | No |
| [0025](ADR-0025-closing-entry-boundary.md) | A closing entry belongs to the balance sheet, and the income statement reports trading | ACCEPTED | No |
| [0026](ADR-0026-period-lock-and-transfer.md) | The period lock stops trading; the transfer of a result is not trading | ACCEPTED | No |
| [0027](ADR-0027-package-integrity.md) | The package is a set: its statements must agree with each other, and a closing entry is not a schedule line | ACCEPTED | No |
| [0028](ADR-0028-concurrency-and-the-close.md) | The close holds the period row (`FOR UPDATE`) and a posting shares it (`FOR SHARE`): a posting is either seen by the checklist or refused, never lands around it. Also: a close run's step order is read from the declaration, not from `checked_at` | ACCEPTED | No |
| [0029](ADR-0029-the-business-day.md) | A tenant's day, not the server's: every date the product invents is the day in the tenant's region (`clock.tenant_business_date`), unknown regions are refused at provisioning, and instants stay UTC | ACCEPTED | No |
| [0030](ADR-0030-lock-second-door.md) | The period lock's second door: a reversal may be *recorded* inside a locked period (metadata only, every meaningful column identical), and a mark must name the posted reversal of that entry — in every period | ACCEPTED | No |
| [0031](ADR-0031-report-at-a-date.md) | A report at a date: an open amount at `as_of` is `total − allocations on or before` it, signed as `open_amount_at_posting` signs it; the ledger uses the same date, the aging report always passes its own date, `as_of=None` keeps the whole book, and the close reconciles `period.ends_on` | ACCEPTED | No |
| [0032](ADR-0032-the-close-sees-both-sides-and-the-drafts.md) | The close sees both sides and the drafts: `AP_RECONCILED` becomes the eighth step at `period.ends_on`, the two subledger steps are produced by one helper parameterised by side, `ap.reconcile_in_session` exists, and `NO_DRAFT_ENTRIES` counts draft documents as well as draft entries and names them | ACCEPTED | No |
| [0033](ADR-0033-gr-ir-write-off.md) | An accrual that will never reverse is released on the record: a write-off is a row and a posted reversal (DR GR/IR, CR the order line's account) at the order's price, bounded by `received − billed − released`, proved by two guards (immediate for the row, deferred for the journal), immutable by grant and by trigger, dated by the tenant's business day, subtracted from the schedule at the schedule's own date, and human-only | ACCEPTED | **Yes** (the permission to release a liability) |
| [0034](ADR-0034-restoring-a-write-off.md) | A wrong write-off is corrected by a restore, in the same record: `kind` and `restores_id` on `prc.gr_ir_write_off`, a mirror entry (DR the line's account, CR GR/IR) whose amount is signed so the leg proof accepts it, a bound on the named write-off and on what remains of it, the same human-only permission, append-only, and a schedule that prints the net | ACCEPTED | No |
| [0035](ADR-0035-accruing-before-the-declaration.md) | The deliveries that came before the declaration are accrued by a catch-up: a row per order line in `prc.gr_ir_catch_up` grouped by a batch, the accrual that was never made (DR the line's account, CR GR/IR), bounded by the stranded quantity the documents recompute, the stale-delivery refusal deferred to commit so a declaration and its catch-up are one act, an open period only, human-only, append-only, and a fifth arm in `prc.gr_ir_expected` | ACCEPTED | No |
| [0036](ADR-0036-the-mailbox-that-can-be-tried-again.md) | The mailbox that can be tried again: a proven transport and a door out of the dead letter | ACCEPTED | No |
| [0037](ADR-0037-measure-before-you-partition.md) | Measure before you partition: what the hundred-million-line claim does at a million | ACCEPTED | **Yes** (the partitioning decision waits on a measurement, not on a preference) |
| [0038](ADR-0038-the-projection-the-statements-read.md) | The projection the statements read, and the four things that make a cache safe | ACCEPTED | No |
| [0039](ADR-0039-the-ledger-serialises-postings.md) | The ledger serialises postings per tenant, and that is a feature with a price tag | ACCEPTED | **Yes** (the numbering trade-off) |
| [0040](ADR-0040-readers-and-the-night-watch.md) | Readers under load, and giving the projection's witness a clock | ACCEPTED | No |
| [0041](ADR-0041-the-drilldown-asks-for-a-page.md) | The drill-down asks the database for a page, and the projection for a total | ACCEPTED | No |
| [0042](ADR-0042-the-api-under-http-load.md) | A saturated API says so: measuring HTTP, and turning a 500 into a 503 | ACCEPTED | No |
| [0043](ADR-0043-the-permission-reconciler.md) | A permission the roles never heard of: the reconciler, and the cost of the request that asks | ACCEPTED | No |
| [0044](ADR-0044-add-processes-not-connections.md) | Add processes, not connections: what actually moves the tail | ACCEPTED | No |
| [0045](ADR-0045-one-statement-for-who-you-are.md) | One statement for who you are | ACCEPTED | No |
| [0046](ADR-0046-one-transaction-per-service-call.md) | One transaction per service call, not one per request | ACCEPTED | No |
| [0047](ADR-0047-the-gate-is-on-every-door.md) | The gate is on every door | ACCEPTED | No |
| [0048](ADR-0048-a-write-pays-for-the-answer-it-uses.md) | A write pays for the answer it uses: the gate asks whether before when, the write path stops re-reading what it just wrote, and throughput is measured at the deployed process shape on a production book | ACCEPTED | No |
| [0049](ADR-0049-a-batch-is-one-act.md) | A batch is one act: one transaction, one contiguous range of entry numbers from the counter, one gate read per currency, one audit row per voucher, a bounded receipt instead of five hundred hydrated entries — measured at 4–6× the single door, and all-or-nothing so an import cannot half-load a day | ACCEPTED | No |
| [0050](ADR-0050-the-planner-reads-a-book-it-has-been-told-about.md) | The planner reads a book it has been told about: absent statistics (a load, a restore) cost the drill-down 30–36× — one row estimated, 550,000 probes — while merely old statistics cost nothing; so a scheduled control reports the absence, `ANALYZE` stays an operator's act, and the fact is read from the public counters because RLS hides `pg_stats` from the runtime role | ACCEPTED | No |
| [0051](ADR-0051-a-plan-for-the-values-it-was-given.md) | A plan for the values it was given: psycopg3 prepares a statement after five executions and `plan_cache_mode = auto` then prefers a **generic** plan when its estimate is cheaper — estimated at 3 rows where the answer has 2,000, the drill-down walks 250,002 entries and probes the line table once per entry (624–697 ms against 97–108 ms, on every connection, from the eleventh report). So every connection is set to `force_custom_plan` as a startup parameter (no statement spent), the parse is kept and only the plan reuse refused, and the write path's throughput does not move | ACCEPTED | No |
| [0052](ADR-0052-a-process-that-says-what-it-is-carrying.md) | A process that says what it is carrying: the capacity response gains a `load` block (requests in flight, handler threads busy and waiting, this process's own pool checked out), and a configuration whose pools cannot fit the server's `max_connections` refuses to start with the arithmetic in the message — closing D-117 (no in-process saturation gauge) and D-118 (`--workers N` multiplied the pool unchecked) | ACCEPTED | No |
| [0053](ADR-0053-authority-leaves-by-name.md) | Authority leaves by name: a permission is retired rather than deleted (`platform.permission.retired_at`), a retired permission cannot be granted again (trigger), and only a person may remove a grant of one — by naming it, audited, with `platform.revoke_retired_grant` the only place a grant is ever deleted; the installation is asked once over an operator door (`GET /platform/role-drift`) and repaired in chunks (`POST /platform/role-drift/reconcile`); and a backfill is chunked, idempotent and no longer one transaction (`transaction_per_migration`) — closing D-113, D-114 and D-115 | ACCEPTED | No |
| [0054](ADR-0054-the-balance-sheet-is-measured.md) | The balance sheet is measured: the load instrument's chart is a **company** (five account types, every account mapped through the audited door, the opening position through the staged import, the volume written as the five ordinary events a company writes), so the four statements are measured end to end at production size — they do not grow with the book, while the drill-down does — the equation is computed from the **account types** and survives a misleading caption, the refusal (`FIN-MAPPING-INCOMPLETE`) still names the account that has no mapping, and the golden files of §14.8 exist | ACCEPTED | No |
| [0055](ADR-0055-the-suite-does-not-need-a-missing-database.md) | The suite does not need a missing database: the unit and API suites are database-free by contract and assert the **route's** answer, not the absence of a server; CI runs them **twice** — with no database and against a live PostgreSQL 16 in a **disposable** database — so a test that passes only because nothing is behind it fails the build instead of surviving it | ACCEPTED | No |
| [0056](ADR-0056-capacity-ranges-are-not-an-sla.md) | Capacity comparisons report medians with observed ranges, call p95 cells separated only when ranges do not overlap, and are not an SLA or a confidence interval; historical E35 latency conclusions are not findings when the repeated ranges overlap | ACCEPTED | No |
| [0057](ADR-0057-organisation-scope-before-more-business-data.md) | Build the effective-dated organisation hierarchy and company configuration before adding more business data; tenant remains the RLS boundary, and company scope must reach finance consumers before D-51, D-59 or D-62 can close | ACCEPTED — owner decision | Yes |
| [0058](ADR-0058-maker-checker-for-every-GRIR-release.md) | Require a different human to approve every GR/IR write-off, restore and catch-up, at every amount; stage immutable proposals and post only after approval | ACCEPTED — owner decision | Yes |
| [0059](ADR-0059-number-documents-by-type.md) | Use separate company/document-type sequences under ADR-0009; do not authorize pooled numbering gaps or claim a performance benefit without repeated evidence | ACCEPTED — owner decision | Yes |

## Status vocabulary

`PROPOSED` — written, awaiting the stated approval. `ACCEPTED` — approved and binding.
`SUPERSEDED` — replaced by a later ADR (the later ADR is named in the header).
`DEPRECATED` — no longer applies. `REJECTED` — considered and refused (kept for the record).

## Template for new ADRs

```
# ADR-00NN — Title
| Status | PROPOSED | Date | | Related | |
## Context        Why a decision is needed; constraints; what fails without one.
## Decision       Numbered, testable statements. "The system shall…"
## Consequences   Positive, negative/accepted costs, risks, and what becomes harder.
## Alternatives   What was rejected and the specific reason.
## Approval       Owner / specialist sign-off where required.
```

## Rule for agents

Before implementing anything consequential, check whether an ADR governs it. If a decision is not covered, write the ADR first, state the alternatives, then implement. Never leave a decision implicit in code.
