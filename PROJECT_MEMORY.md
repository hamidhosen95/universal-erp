# PROJECT MEMORY — UNIVERSAL ERP

> **This is the first file any human or AI agent reads, and the last file updated before a session ends.**
> If this file and a conversation disagree, this file wins. If this file and the code disagree, investigate before trusting either.

| Field | Value |
|---|---|
| Last updated | **14 November 2026** |
| Current phase | P1 remains in progress. E01–E47 are delivered; **D-116 is closed** by merged PR #54. Owner decisions authorize ORG-01 first, mandatory maker-checker for every GR/IR release, and document-type numbering. E48 has organisation-unit schema/API, exact-version human confirmation, company-owned accounts and a fail-closed scoped-journal gate. Migrations 0029/0030 add optional company scope; 0031 adds company AR/AP controls and effective company-currency enforcement. Scoped AR/AP documents resolve company settings by document date, propagate scope to generated journals, and retain tenant-level settings only for legacy unscoped documents. Python checks and SQL parsing pass; PostgreSQL migration/RLS/concurrency evidence remains absent. Provisional-company backfill and company scope for aging-bucket configuration, periods, procurement, GR/IR, approvals, other close consumers and broader ownership reconciliation remain pending; AR/AP reports and subledger close checks now reconcile company scopes separately, and close fails rather than skipping posted scoped documents without a matching control or effective currency; AP duplicate-reference uniqueness is company-specific for scoped bills while unscoped legacy uniqueness remains tenant-wide. |
| Next phase | Continue E48 (ORG-01) under ADR-0057 and `docs/reviews/EPIC_E48_ORG01_PLAN.md`: run the read-only `backend/tools/company_scope_preflight.py` against a production-equivalent database after `0031` (it now reports company confirmation/posting-readiness alongside scoped-document control/currency gaps); validate company configuration/confirmation, scoped manual journal, company controls and currency rejection behavior on PostgreSQL; then design provisional-company backfill from observed counts/source values with controlled ledger-history handling and reconciliation. Extend company scope across aging, periods, GR/IR, procurement and approval consumers with preservation evidence. New company-scoped manual postings remain blocked until exact-version human confirmation; AR/AP documents additionally require the company's control declarations and effective currency. E49 (per-document-type company sequences, ADR-0059) and E50 (mandatory GR/IR approvals, ADR-0058) follow company scope. D-112 remains unresolved; D-108's capacity settings remain provisional policy. Other open work includes D-66's deployment probe, D-73, D-94–D-105, remaining approval-kernel scope and the 100M-line run. |
| Branch | `arena/05cb834c-universal-erp` (active; branched from `main` @ `46c9369ef0fd50b1cebf6d797661c606ab8e8a0e`) |
| Product version delivered | **no ERP business function yet** — the platform is real, the product is not |
| Modules `PRODUCTION_READY` | **0 of 187** |
| Master specification | v1.1, 14 Nov 2026 — **unmodified** |

---

## 1. Where the project actually is

Phase 0 (design, ADRs, catalogue validation) is merged to `main`. Phase 1 now has **working
platform software**:

* **E01 — tenancy:** tenant registry and settings, two database roles (`app_rw` NOBYPASSRLS,
  `app_ddl` BYPASSRLS), fail-closed Row Level Security on every tenant table, provisioning
  and lifecycle endpoints.
* **E02 — identity and authority:** scrypt passwords, short-lived signed tokens with rotating
  refresh tokens, nine permissions of which five are human-only, four system roles per tenant,
  one authorisation guard, and an append-only audit trail.
* **E04 — accounting core:** the `fin` schema (twelve tables), one posting engine that is the
  only door into the ledger, posted entries that cannot be edited or deleted, fiscal periods with
  a period lock, R&D Project as a governed dimension, and entry numbering that gaps only on
  rollback. Corrections are reversals, never edits.
* **E04b — statements and close:** accounts reach a statement only through a tenant-owned
  section map; a statement **refuses to render** while any balance is unmapped; the balance
  sheet is checked against the accounting equation; a period closes through a recorded
  four-step checklist; opening balances arrive as a staged, validated batch that posts through
  the same engine.
* **E04c — equity, cash flow, comparatives, drill-down:** cash is a declared flag on an asset
  account, never a guess from a name; the cash-flow statement is indirect and reconciles to the
  movement on those accounts or refuses (`FIN-CASHFLOW-UNRECONCILED`); the statement of changes
  in equity rolls each equity account forward and ties it to the result; comparatives are the
  same engine over a second range; every amount drills down to its posted lines. Closing is now
  **period-scoped** — the entry names its period, a period closes once (defect D-19 fixed).
* **E04d — notes, schedules and the package:** a note is tenant data (the product ships no
  disclosure text at all); a schedule is computed from the mapped accounts by an aggregation
  independent of the statement engine and checked against the statement it explains; coverage
  names every caption with a balance and no note; a printed note is retired, never deleted; and
  `GET /finance/statements/package` returns the five parts with a note reference on every caption.
* **E05 — parties and receivables:** the first thing in the product that *creates* a journal. A
  customer master (bounded `PA-10` slice), an invoice/credit-note/debit-note that posts **one
  ordinary journal through the existing engine**, receipts and write-offs that settle it by
  allocation, open amounts **derived** from those allocations by a trigger rather than typed, an
  aging report whose bucket edges are tenant data, and a control account that is **declared by a
  human** (`fin.ar_control`) — never inferred from a code prefix. The reconciliation compares the
  subledger with the ledger two ways and **refuses** the aging report on any difference
  (`FIN-AR-UNRECONCILED`). A posted invoice is history: corrections are credit notes.
* **E06 — payables:** the same mechanism on the other side, built so that there is **one
  implementation per invariant rather than two copies**. Six `fin.*_subledger_*` trigger functions
  take the side as `TG_ARGV[0]` and are attached to both sets of tables; the six E05 per-side
  bodies are dropped in the same migration, and a parity harness proves both sides resolve to the
  same `pg_proc` oid. Supplier bills post one ordinary journal, payments settle them by allocation
  (optionally withholding tax), supplier credits set off without posting at all, duplicate supplier
  references are refused on posted bills, and open amounts stay derived. **No table was renamed**:
  payables reuse the `SUPPLIER` row of `fin.ar_control` and the tenant's one set of aging edges.
  What it does **not** do is control disbursement — no three-way matching (D-44), no payment
  approval (D-49), no statutory withholding rate (D-48).
* **E07 — approval kernel (`PLT-16` slice 1):** two tables (`platform.approval_policy`,
  `platform.approval_request`), four trigger functions and the acting user in the transaction
  scope (`app.actor_id`, the only change to ADR-0003's contract). A tenant declares "above this
  amount, in this currency, this action needs a second human"; the gate then refuses the payment,
  the bill post, the journal post or the period close until a **different human** holding the
  policy's permission has said yes. **A maker is never the checker, refused by the database with
  the service bypassed**; an AI identity cannot decide; a decision is final; the amount and subject
  are frozen at ask time and a bill that grows needs a new approval; and a rejection has to say
  why. The product ships **zero policies** — a control limit is the tenant's decision, not ours
  (ADR-0013) — so with no policy row every action behaves exactly as it did before this epic
  (ADR-0017). It is **not** the workflow engine: no org routing (D-51), no delegation, no
  escalation, no multi-step chain.
* **E08 — procurement slice 1:** a new `prc` schema (`backend/sql/96_procurement.sql`, migration
  `0010`), five tables and **no column added to any existing table** — the only statements outside
  `prc` widen the approval kernel's two closed vocabularies. A **purchase order** is a commitment:
  drafted by anyone with `procurement.order.draft`, released by a human with `.approve` (the fifth
  `action_kind`, gated by E07 exactly like the other four and off by default), then frozen — the
  trigger refuses the edit, the new line, the return to draft and the re-signing. `amount` is
  generated by the database and **both derived quantities are never typed**: `app_rw` holds no
  `UPDATE` on the line table, so `received_quantity`/`billed_quantity` are written by
  `prc.recount_order_line()` only. A **goods receipt** is a fact in the receiver's own name, append-
  only, corrected by an opposite receipt with negative quantities that must name what it corrects.
  A **match** claims received-and-not-billed quantity on a draft bill line and settles when the bill
  posts; `prc.assert_bill_matched()` refuses at posting across *all* posted bills, which is what
  closes **D-44**. Exact price, no tolerance (E08-6); no GL impact on receipt (**D-55**, E08-8); an
  order closes only by a human with a written reason while quantity is outstanding (E08-9).
  What it is **not**: no item master, no unit of measure, no stock ledger, no valuation, no
  inspection, no 2/3/4-way tolerance, no auto-close.
* **E09 — the GR/IR accrual:** one table (`prc.control_account`, migration `0011`) and one column
  (`prc.goods_receipt.entry_id`), plus **four guards** in `backend/sql/97_gr_ir.sql`. A receipt posts
  `DR <order line account> / CR GR/IR` at the order price; the bill posts the mirror for the quantity
  it bills and credits the supplier control for the whole amount. The **account is declared, never
  assumed** (`kind = 'GR_IR'`, guarded like `fin.ar_control`), and the declaration is guarded too: a
  non-liability, the supplier control account, a re-point while the old account holds value, a
  withdrawal while it holds value, and a declaration made *after* deliveries that were never accrued
  are each refused with a sentence. **Accrual is off by default** (E09-4). What turns the accrual from
  a hope into a control is `prc.assert_grir_leg()`: when an entry is posted it recomputes the expected
  movement from the receipt lines or the match rows — in the document's own direction, credit for a
  receipt and debit for a bill — and refuses any difference above 0.00005, so the service's arithmetic
  is *proven* by the database rather than trusted. `prc.assert_receipt_accrued()` holds the pairing
  invariant in both directions. The close gained `GRIR_RECONCILED`, its fifth step, which
  **reconciles**: an open balance is correct, so the step compares the ledger with the valued open
  schedule (`Σ (received − billed) × order price`, checked in the test against a raw SQL sum) and only
  a difference fails it; steps now carry `PASSED`/`FAILED`/`SKIPPED`, because "not checked" and
  "checked, fine" are different facts. Corrections accrue negatively in their own period (E09-6);
  nothing is written off (**D-60**, closed by E24); receipts taken before a declaration stay un-accrued by
  design (**D-61**, closed by E26 — the catch-up is the act that accrues them). Found and fixed on the way: **a credit note could be matched** (E08's hole), which moved
  `billed_quantity` the wrong way.
* **E10 — the procure-to-pay month, proved whole:** no new schema, no new route — a proof. One
  November (`backend/tests/integration/test_p2p_flow.py`, 11 tests, 99 assertions) walks order →
  release → two deliveries → a return → two bills → two payments with 2% withheld → the close → and a
  December that clears the account. Every figure is a **literal computed by hand from the documents**
  (expense 9,600; bank 91,768; GR/IR 1,200; tax withheld 168; trial balance turning over 128,800 on
  each side; cash flow −8,232 reconciled; balance sheet 91,768 = 1,368 + 90,400), and the reads that
  fetch actuals are raw SQL or the service under test — never the one that produced the number. The
  close passes **with the accrual open** (E09-5, now checked against statements that also balance), the
  period then refuses a late bill and a late delivery, nine document and approval short cuts are
  attempted and refused without writing a journal, and the audit log read in order is the month's
  story. It found one defect, fixed: a receipt into a closed period answered `FIN-PERIOD-CLOSED`
  because E09's accrual is built first, where an undeclared tenant gets `PROC-PERIOD-CLOSED` — same
  condition, two codes, decided by an unrelated setting.
* **E11 — the job scheduler:** something finally runs when nobody is looking. `platform.job` holds a
  tenant's declaration — an action from a closed list (`CONTROL_RECONCILE`), a five-field cron or an
  interval ≥ 60 s (exactly one shape), `max_attempts` 1–10, `backoff_seconds` 0–86,400 and
  `next_run_at`; `platform.job_run` holds one attempt at one scheduled instant and moves only forward
  (`PENDING` → `RUNNING` → `SUCCEEDED`/`FAILED`/`DEAD`). Three rules are the database's rather than the
  runner's care: `job_run_active_uniq` (partial unique on live statuses) **is the lock**, so a second
  runner cannot create a second live run whatever it believes; `job_run_instant_uniq` makes one
  instant one dispatch, so a crash after the work still leaves a distinguishable attempt 2; and the
  triggers refuse an action this build cannot execute, a run that skips `PENDING`, a run attached to
  another tenant's job, the resurrection of a terminal run and its deletion. Deliveries are
  **at-least-once** and it says so everywhere; the shipped handler is read-only, which is what makes
  that honest. Backoff doubles and is capped at a day; after the last attempt the run is `DEAD` with
  its code, detail and attempt on the row, and **replay** is a new chain that points back — proved by
  dropping each guard and watching the violation get in (`rls_jobs_control.test.mjs`). Declaring,
  changing, running and replaying are `platform.job.manage`, **human-only**; reading is not. The
  runner is a CLI (`python -m app.platform.jobs.runner --once|--loop`), so the tenant's own process
  manager supervises it — and, until E13, nothing in the product noticed when it stopped (**D-66**).
* **E12 — notifications:** the alarm reaches a person. `platform.notification` is one **fact** — the
  template code, the rendered wording, the severity, the data it was rendered from and a
  `dedupe_key` — written once and never edited (`app_rw` holds `SELECT, INSERT` and no `UPDATE` at
  all), so the same failure announced twice is one message and a nightly loop cannot mail eleven
  people the same paragraph. `platform.notification_delivery` is one **attempt** to reach one person
  on one channel, and it is the delivery log, the inbox, the retry queue and the read mark. The
  wording is data: `platform.notification_template` is global reference data (like
  `platform.permission`), seeded with `JOB_FAILED` (WARNING) and `JOB_DEAD` (CRITICAL) and mirrored in
  Python by a drift test, and rendering is strict — a missing placeholder is `NOTIFY-RENDER-FAILED`,
  not a blank in a sentence somebody reads at 08:00. **Recipients are a permission**: `JOB_DEAD` goes
  to active `HUMAN` users holding `platform.job.read`, and the trigger refuses a delivery to a machine
  or to another tenant's user. **The retry engine is E11's**: `NOTIFY_DELIVER` is a second job action,
  so a failed email is retried with the job's `max_attempts` and `backoff_seconds` and ends `DEAD`
  beside the error that produced it — no second dead-letter table. `IN_APP` is born `SENT` (the
  delivery *is* the message); `EMAIL` is born `PENDING` and swept, and with no transport configured
  the channel **raises** rather than pretending, which is the difference between an alarm and a lie.
  The body carries codes and identifiers and never an amount. Reading the inbox is
  `platform.notification.read`; enumerating who was told what is `platform.notification.monitor`,
  **human-only**.
* **E13 — supervision:** the alarm notices silence. Two instruments, because one cannot answer the
  question. The runner writes a **beat** (`platform.runner`) on every pass — including one that finds
  no work, since "alive with nothing to do" and "gone" are the two states the table exists to
  separate — and `GET /health/scheduler` reads the newest beat **from outside the fleet** and answers
  `ok`, `stale` or `never` in the status code (200/503, no credentials: a monitor with a credential is
  a monitor that will one day be stopped by a rotated secret). The `WATCH_SCHEDULE` job answers the
  tenant's question instead — active, past the grace window, no run in flight — and announces it
  through E12 once per **missed instant**, so a watchdog that runs all day does not nag all day. The
  table is global and that is a *different* exception from reference data (a runner serves every
  tenant and the row says nothing about one); a beat moves **forward only** — a backwards timestamp,
  a falling counter or a rewritten `started_at` is refused by a trigger, because a clock that steps
  back must not be able to make a dead fleet look alive — and the runtime role holds no `DELETE`.
  The watchdog **reports**; it never fails on what it observes, or it would page somebody about the
  pager.
* **E14 — the order-to-cash month:** the other half of the E10 proof. Where E10 walked a purchase
  order to a closed period, this walks a customer to a locked month — two invoices, two receipts, a
  credit note, a write-off, aging, statements, close — against figures computed by hand, because
  every layer here **recomputes** rather than stores twice. It found that the close reconciled the
  accrual and never the receivables: a book whose `1200` control account disagreed with its subledger
  could still be locked, while `LEDGER_BALANCED` passed because the ledger agreed with itself. The
  sixth step, `AR_RECONCILED`, closes that: it passes on agreement, fails on a difference (the period
  stays open), and skips with a reason when a tenant declares no control account — it never demands
  that receivables be nil (ADR-0023).
* **E15 — provenance:** the path, not just the figures. One route answers *where did this number come
  from* for every module, because every module's output is an **entry**: it resolves the source, names the
  document, and re-asserts the tie the writing module asserted once at write time — the entry balances, the
  source exists, the control-account line equals the document's own figure, and every line is classified
  into a statement. The rule that makes it safe is the redaction one: the ledger and the checks are always
  visible to a ledger reader, the **document detail** requires the module's own permission, and a withheld
  hop names the permission rather than pretending no document exists (ADR-0024).
* **E16 — a year of closes:** the unit that compounds. Every proof before it was one period; a year is where
  a close's arithmetic stops resetting, and where a mistake that cancels inside a month stops cancelling.
  Twelve closes later the income statement read **nil**, and it had read nil since the first close, because
  the statement summed closing entries — each of which is the inversion of every profit-and-loss account.
  The line E16 draws: a closing entry is a **balance-sheet fact**, so the income statement and the cash flow
  exclude it and everything else keeps it, with the safe default on the include side (ADR-0025). The year
  also proves the thing a single month cannot — retained earnings **falling** in a loss month while the year
  still shows a profit, and a balance sheet that balances at all fourteen month ends rather than at the last.
* **E17 — the period lock's edges:** the refusal that was one rule too wide. A locked period refuses every
  entry dated inside it, and one of those entries is not trading: the closing entry that moves a result into
  retained earnings. So a tenant who locked January before transferring its profit stranded that profit
  **forever**, and the practice it forbade — lock the months, transfer at year end — is the common one
  (D-84). The door is now exactly one entry wide and it lives in the trigger that closed it: a `CLOSING`
  entry naming its own period, dated at that period's end. The checklist also says what it used to leave
  unsaid: whether the period's result reached equity (ADR-0026).
* **E18 — the package a client receives:** the deliverable, proved as a whole for the first time. Two findings,
  both the shape of E16's D-77: the notes' independent ledger query counted closing entries, so **every
  schedule stopped tying the moment a period was closed** and the whole set was withheld (D-85); and the four
  statements each validated themselves while nothing compared them with each other, so a set whose income
  statement read nil beside a balance sheet holding the year's profit would have shipped. The fix is one
  `FILTER` clause and two named checks (`RESULT_TIES`, `SHEET_TIES`) whose failure withholds the package
  (ADR-0027). The package also learned to carry comparatives.
* **E19 — two writers, one ledger:** every proof before this epic ran *sequentially*, and the evidence pack had
  said so in writing since E04. Racing the three mechanisms nobody had raced showed two of them sound — four
  writers handed out entry numbers 1…40 with no gap and no duplicate, and four writers declaring one month
  produced one period and three refusals — and the third **missing**: `run_close` read the period, decided,
  and then locked it, with no lock in between, so a posting that committed inside that window was neither
  seen by the checklist nor refused by the lock and landed inside a closed period (D-86). The close now takes
  the period row `FOR UPDATE` **before its first step** and every posting takes it `FOR SHARE`, so a posting
  is either inside the period and seen by the checklist or refused with `FIN-PERIOD-CLOSED` — two outcomes,
  not three (ADR-0028). The same epic found a second, quieter defect: every step of a run carries the same
  `checked_at` (it is the transaction's start time), so the run's step order was sorted on a constant and a
  test had been passing on heap order (D-87).
* **E20 — what a date means:** the localization document has promised a per-company timezone since Phase 0 and
  nothing read it. Every date the product *invented* was `date.today()` — the server's date in UTC — so a
  Dhaka tenant working at 01:00 local had its reversals, statements, aging, approval policies and GR/IR
  cut-off dated to *yesterday*, silently, and a New York tenant had the mirror image (D-88). One module now
  answers "what day is it for this tenant" from its region: the region table is closed and provisioning
  refuses a region it cannot place, defaults move while supplied dates never do, every report says which day
  it used, and instants stay UTC because a day is a calendar fact and an instant is not (ADR-0029). Proving
  the reversal path found **D-89**: a closed month's entries can never be marked reversed, because that
  marking is an update to a locked row — recorded and pinned, not fixed, since it changes what the period
  lock admits.
* **E21 — the lock's second door:** E17 gave the period lock one door (the transfer of a result) and E20 found
  the second one missing: recording a reversal is an update of a row *inside* the closed month, so after a
  close no entry there could ever be marked reversed and the correction path was dead where it is most needed
  (D-89). The fix was indicated by the ledger itself — `fin.guard_entry_immutable`, whose whole job is "a posted
  entry cannot be modified", already admitted exactly that transition, so the lock was contradicting the guard
  and E17's own rule: it stops the trading changing, not the bookkeeping being recorded. The lock now admits a
  metadata-only `POSTED → REVERSED` update (every meaningful column identical) and the guard demands the mark
  name the posted reversal of that entry, in every period (ADR-0030). Control E proves the door is the lock's
  and exactly one transition wide, by removing the guard and watching the lock still refuse the tampered mark.
* **E22 — the report at a date:** the aging report has taken a date since E05 and used it for one thing: measuring
  `due_date` against it. The amounts it aged were today's, and the reconciliation it refused on was today's — so a
  month-end aging issued in March was a report of March wearing January's date, and it was withheld whenever anything
  had moved since, which is the one condition in which a month-end aging is wanted (**D-83**). An open amount at a
  date is now the document's total minus the allocations recorded *on or before* that date, in the sign
  `open_amount_at_posting` already gives each document type, and counting both relationships
  `fin.apply_subledger_allocation` recomputes from: allocations against a document, and the allocations that spend a
  credit note. The ledger is read at the same date and the two halves can no longer describe different days. The
  close's `AR_RECONCILED` step now reconciles `period.ends_on`, as the GR/IR step has since E09-6 — and measuring the
  old behaviour corrected the story: the step did not fail, it **passed** while naming the whole book for the month.
  `as_of=None` keeps its old meaning, so nothing that asks about "now" changed (ADR-0031). Filed **D-90**: the close
  has no payables step at all.
* **E23 — what the close does not see:** the checklist has grown one step at a time, so E23 asked the question about
  the list itself. Two answers. **D-90**: payables were never reconciled at all — and the reason was structural, not
  editorial: `ap.reconciliation` opened its own session, so no checklist step could reconcile payables, while
  receivables had `reconcile_in_session` since E05. An asymmetry in the shape of the code had become an asymmetry in
  the control, and nothing failed because nothing called the missing thing. Payables is now the eighth step,
  reconciled at the period end through the *same* helper as receivables. **D-91**: `NO_DRAFT_ENTRIES` counted draft
  journals and not draft documents, so a bill keyed and left in draft was invisible — and after the lock it could
  never post on its own date. The step keeps its code, counts both, and names the documents (ADR-0032).
* **E24 — an accrual that will never reverse, released on the record:** E09 wrote its own edge into the schema
  header (*nothing is written off … rather than disappearing into an adjustment nobody decided*) and that default
  left a receipt that is never invoiced standing on the GR/IR account for ever — with the reconciliation **passing**
  the whole time, because the accrual and its control agreed with each other. The defect was not a wrong number but
  an **absent verb**, and the remedies that existed were all denials of the receipt: a correction receipt of −100
  sets `received_quantity` to 0 and says the goods never arrived, a zero-quantity match bills nothing, and a manual
  journal into the account is refused by `assert_grir_leg`. A write-off is now a row (`prc.gr_ir_write_off`) and a
  posted journal that **reverses the accrual where it was made** — DR the declared account, CR the line's own
  account, at the order's price — bounded by `received − billed − released` (counting releases dated later, so a
  backdated one cannot free the same units twice), with a reason of 8–500 characters, a date that is the tenant's
  business day, and a person. Two guards: immediate for the row's arithmetic, a **deferrable constraint trigger**
  for the journal at commit, because the row is written while its entry is still a draft — the service asks for that
  pass with `SET CONSTRAINTS ALL IMMEDIATE` so the refusal is a code and a sentence rather than a 500. The most
  interesting discovery: **E09's leg guard refused every write-off, correctly** — an entry that moves the account
  needs a document — so `prc.gr_ir_expected` gained the write-off as a *third kind of document* instead of the guard
  gaining an exemption, and `GRIR_RECONCILED` needed no change at all. Append-only (`SELECT, INSERT`; update, delete
  and truncate refused by trigger even with a grant), RLS-forced, human-only (`procurement.gr_ir.write_off`), and the
  schedule subtracts it **at its own date** and prints the released quantity, because a schedule that silently lost
  20 units would look exactly like one where 20 units never came (ADR-0033).
* **E25 — undoing a mistake:** E24 filed D-92 in the same paragraph that delivered the write-off, and this epic is
  that sentence made into code. The guards were each right — an immutable row, a leg proof, no manual journal into the
  account — and together they left a clerk who wrote off 100 units instead of 40 with no way to put 60 back: the bill for
  those 60 units was `PROC-MATCH-OVER`, against a delivery the ledger had been told never happened. A restore is a row in
  the same table (`kind = 'RESTORE'`, `restores_id` naming the act it undoes) plus a **mirror journal** — DR the line's
  account, CR GR/IR — bounded by what the named write-off released and by what remains of it, with `prc.gr_ir_expected`
  returning a signed amount so the leg proof accepts it through the same comparison as everything else, and
  `prc.gr_ir_written_off` reporting what *stands* released rather than what once was. The mistake keeps its reason and the
  correction gets its own; a restore of a restore is refused, because undoing a restore is writing off again. One service
  function and one guard serve both directions, so the legs cannot drift (ADR-0034).
* **E26 — the deliveries that came before the declaration:** E09's refusal was right and incomplete. *A GR/IR account is declared before the first delivery* leaves a tenant that received one pallet first with no honest move — un-receiving the goods says the pallet never came, `declared_at` has no product path, and leaving the accrual off puts the bill's debit into `2100` as a prepayment nobody has. D-61 had said what the answer looked like since E09 (*a migration-time backfill that posts the accrual into an open period*), so this epic built the act: `prc.gr_ir_catch_up`, one row per order line grouped by a batch, posting **the accrual that receipt would have made** — DR the line's own account, CR the declared account — bounded by `prc.gr_ir_stranded` less `prc.gr_ir_caught_up`, so a repeat is a refusal rather than a doubled liability rather than a silent no-op. The interesting half was not the journal: it was that the stale-delivery guard had to move **to commit** (`trg_control_account_stale`, `DEFERRABLE INITIALLY DEFERRED`, asking whether any line still holds received quantity never accrued) so that a declaration and the catch-up that clears its caveat are one transaction — one route, not two — while a declaration on its own still fails at the door with E09's code and sentence. `SET CONSTRAINTS` had to be schema-qualified; the guard's identity check had to run before its bound; and a test that could not exist (a selective catch-up on a declared tenant) became D-94 rather than a skip (ADR-0035).
* **E27 — the mailbox that can be tried again:** E12 filed two defects in one paragraph and they were one defect. The email transport had no witness — every test replaced `SmtpEmailSender` with a `Recorder`, so the only code in the product that speaks to a mail server had never opened a socket — and the dead letter had no door: `trg_notification_delivery_valid` refused *every* update of a `DEAD` row ("it is the record of the failure"), so an alarm buried during an hour-long SMTP outage was buried for ever. The one path nobody had exercised was the one whose failures nobody could repair. Both are now settled by giving the failure the meaning the protocol already gives it — **5xx is never, 4xx is not now** — and by proving it against a real server (`tests/smtp_server.py`: a `socketserver` that answers EHLO, AUTH PLAIN, MAIL/RCPT/DATA and records the bytes), so a refused credential is buried on the first attempt with `permanent = true` while a refused connection spends an attempt as it always should. Two findings came out of the building: `smtplib` raises **the same** `SMTPRecipientsRefused` for a 550 unknown user and a 451 greylist, so the first implementation buried a greylisted alarm on its first attempt (the codes inside the exception carry the decision, not the class); and adding the permission uncovered **D-98**, that a permission added to the seed file after migration `0002` never reached an upgraded installation — E24's and E26's were missing there, and `0020` now re-reads the catalogue. The door is one transition, `DEAD → PENDING`, and it is the guard's: `replays + 1`, `permanent` cleared, and the attempts and the error kept, because a replay is another attempt at the same message rather than a new one — and a replay buys exactly **one** attempt, which is D-100 rather than a silent reset (ADR-0036).
* **E28 — the ledger under load:** three claims had been in the architecture since E01 and none had been measured — partition by month, project, load-test at a hundred million lines. One of them was not even true: `pg_partitioned_table` was empty and `fin.journal_line` a plain heap, and nobody had noticed because no table in the product had ever held more than a few thousand lines. The instrument fills one tenant to a million lines and times the month-end's paths as the runtime role, and the reading changes what the project knows: a posting is 11 ms and pagination 17 ms at offset 5000 (so E19's index was right and the suspected missing index was a wrong guess), **RLS is free** (−6% here, +6% in an earlier run, i.e. noise — the risk the mitigation column was written for is not the risk), and the one genuinely slow thing is the as-of report, which reads all history by construction: a hash join over a million lines, 0.6 s per million, so a minute at a hundred million. The cure is the projection the architecture already named and the code never had, and the curve now says when it is due (~8M lines per tenant); building it needs a prover that does not run per request, which is E29's design decision rather than a corner of this ADR. Partitioning was deferred on the measurement rather than on taste: a range partition prunes only a bounded query, and a cumulative balance has no lower bound (ADR-0037).
* **E29 — the projection, and the four things that make a cache safe:** E28's number demanded a projection and the architecture's own words had named one since E01; the epic is mostly about the part that is not performance. One row per account per day per ledger flavour, maintained by `SECURITY DEFINER` triggers on `journal_entry` and `journal_line` — so a new service, a script or a direct SQL correction cannot post a line and forget it, and `app_rw` cannot write it at all. `POSTED → REVERSED` changes nothing (both are counted and the reversal is its own posted entry), a line `UPDATE` is not handled because `fin.guard_line_immutable` makes it unreachable from a counted entry, and a draft's lines are brought in by the entry at the moment it posts. The witness matters as much as the projection: `fin.verify_account_rollup` recomputes from the lines and names the drifting account with both figures on the row; the rebuild that repairs it is an operator's act the runtime role cannot execute, because an application that can rebuild its own projection can hide its own drift. The drift test deletes a projected row as a superuser, watches the account vanish from a trial balance that stops balancing, and repairs it — which is the difference between a cache and a cache you can trust.
* **E30 — writers:** the last three epics all measured a ledger taking turns with itself. With 1–8 concurrent postings the shape is a **queue**: throughput flat at ~160/s on 2 vCPU, latency rising linearly (p50 8 → 42 ms), no failures at all — and the cause is the thing ADR-0009 demands: a **gapless** entry number is one row per tenant that every posting updates, held to commit. Proven by holding that row for 1.5 s: the same tenant's posting waits 1,516 ms, another tenant's returns in 26 ms. The controls matter as much as the numbers — four tenants bought 1.2× (the box, not the design), `synchronous_commit = off` bought nothing (not the disk), and eight writers on one projection row cost the same as eight on different rows (E29 did not add contention). Nothing was optimised: 160/s is 576,000 entries an hour, the pilot posts tens, and trading a legal gaplessness for throughput nobody needs is an owner's decision, not a tuning exercise. Afterwards: no gaps, no drift, balanced.
* **E31 — readers, and the night watch:** every read number this programme had was **one connection taking turns with itself**, and E29's projection witness had no clock — exactly the hole E11 exists to close. Sixteen readers on 1.2M lines: the trial balance costs **11 ms** (p95 28) where it was 1,726 ms before E29, the journal page 29 ms, a page at offset 5,000 43 ms — and **the drill-down collapses**: 123 ms alone, **1,183 ms median and 6.2 s p95** at sixteen, worse than linear, because each reader sorts six thousand lines and the buffer cache thrashes (D-109). Sixteen concurrent trial balances came back **byte-identical** to the single-reader answer and no interleaved two-tenant read crossed the boundary. The witness now runs as a job: `LEDGER_PROJECTION_CHECK`, fourth closed action in both vocabularies, reporting `as_of`/accounts/rows on success and `PROJECTION-DRIFT` with **both figures per account** on failure, repairing nothing — and the alarm is the run's own status, so a tenant with one attempt gets a buried run and a tenant with three gets three tries first.
* **E32 — the drill-down asks for a page:** E31's D-109 was the one read path that did not hold, and it had three causes, each measured before anything was changed: the query fetched a whole year of an account's lines so that Python could keep two thousand (95 ms), the window totals were summed from those fetched rows (so a year had to be fetched to report a year), and the line-to-entry probe had no covering index (the planner hashed every entry the tenant owns). The fix is one `LIMIT` in the SQL, one projection query answering the opening balance **and** the totals, and one covering index — no column, no trigger, no grant, no route. **119 → 34 ms alone, 1,116 → 301 ms at sixteen readers (3.5–4.3× at every level), p95 6.0 s → 2.3 s**, with the control paths unmoved in the same runs and no write cost detected. The tail that remains is the connection pool (D-108), and the variance that remains was filed as D-110: statistics. **E41 corrected that filing** (ADR-0050): the state that hurts is *absent* statistics, not stale ones, the cost is 1,132 ms against 33.7 ms rather than 95–105 against 17–26, the plan is a nested loop from the entries with one row estimated rather than a hash join, and `pg_dump` produces the same state in every restored copy.
* **E35 — add processes, not connections:** E33 filed D-112 as "the 40-thread handler pool is four times the connection pool, which is where the p95 comes from" — a hypothesis with a mechanism and an obvious one-line remedy, which is the most dangerous kind. E35 tested it before shipping it, on five configurations in two runs. **It does not survive.** Cutting the handlers to the connections lengthened the p95 in both runs (293 → 325, 392 → 400 ms at 32 clients) and cost throughput, and the pool still plateaued at the same ten connections: the handler count was never the binding constraint, because every route in this product is a sync function and **one interpreter runs one bytecode stream at a time** while the second core of a 2 vCPU box idles. Widening the pool to twenty connections performed like ten, and the worst cell in the table was twenty connections with forty handlers. What does work is a second process: **146 / 241 ms p50 / p95 and 6 rps** against 208 / 293 and 5, and the drill-down 459 → 308 ms, in both runs. So D-112 closes as refuted and D-108 is decided — workers = vCPU, ten connections each — and the ADR keeps the sentence that the obvious fix would have replaced a bounded, answered wait (a 503 with `Retry-After`) with an unbounded silent one. Two things were added so the next argument can be settled by asking rather than by reasoning: `ERP_HANDLER_THREADS` (0–512, default 0 = anyio's own 40, the measured configuration) applied in the lifespan, and `GET /health/capacity`, which reports the **effective** limits a running process has — because a variable a worker never read looks exactly like one that was applied.
* **The AI boundary is enforced in the database**, not just in code: a trigger refuses to grant
  a human-only permission to an AI identity (finance included — an AI may draft a journal,
  never post it), and audit rows cannot be altered or deleted.

**Evidence:** **651 tests passing without a database** (477 skipped), **1128 tests passing on real
PostgreSQL 16.2** with the runtime role (so RLS applies), and **432 DDL invariant assertions** in the twelve module harnesses executed
against PostgreSQL 16.2 and 18.6 (PGlite runs the same DDL): **49 ledger**, **38 reporting**, **18
analytics**, **23 notes**, **41 receivables**, **35 payables**, **33 approval-kernel**, **58
procurement**, **34 GR/IR**, **28 scheduler**, **51 notification**, **24 supervision**, alongside **59
tenant-isolation and audit-tamper** and **21 subledger-parity** assertions. **242 negative-control
assertions** across the twelve guard-control harnesses prove each guard is load-bearing (`ledger` 22,
`reporting` 11, `analytics` 19, `notes` 16, `receivables` 22, `payables` 16, `approval` 20,
`procurement` 24, `GR/IR` 15, `scheduler` 26, `notification` 31, `supervision` 20). Eleven more walk the procure-to-pay month from the purchase
order to a closed period and a cleared accrual (`evidence/procurement/integration_p2p_flow.txt`), twelve
walk a year of closes (`evidence/finance/integration_year_close.txt`), and fifteen walk the lock's edges
(`evidence/finance/integration_period_boundaries.txt`), and eight assemble the package a client receives
(`evidence/finance/integration_package.txt`). Raw
output in `evidence/platform/`, `evidence/finance/` and `evidence/procurement/`.

**What that means commercially:** there is now a double-entry engine that produces a profit and
loss, a balance sheet, a statement of changes in equity, a reconciled cash-flow statement and a
notes layer that proves each schedule against its statement, from tenant-defined mappings and
classifications, closes one period at a time through a recorded checklist, and takes opening
balances through a validated import — behind an authorisation
boundary that refuses machine authority over money. It still cannot be sold as an ERP: **0 of
187 modules are `PRODUCTION_READY`**, no operational module (sales orders, purchase, inventory)
exists — receivables and payables are finance subledgers, not sales or purchase modules —
there is **no note *content*** (the mechanism exists; the statutory note list and its wording
must come from an accountant), **no VAT return and no history import**, and **no chart of
accounts, statement mapping, cash-flow classification, note list, VAT treatment or fiscal
calendar has been validated by a named Bangladesh accountant** — that review blocks real data.

## 2. How to resume (read this first, in this order)

1. This file, in full.
2. `docs/reviews/PHASE0_GATE.md` — what was delivered and what the owner must decide.
3. `docs/adr/README.md` and then each ADR — binding decisions. Do not violate one; supersede it instead.
4. `docs/architecture/ARCHITECTURE.md` → `DATABASE_DESIGN.md` → `../finance/ACCOUNTING_ENGINE.md` — the design spine, in dependency order.
5. `catalogue/modules.json` + `docs/generated/MODULE_DEPENDENCY_MATRIX.md` — what exists, what depends on what.
6. `docs/plan/BACKLOG.md` — what to build next, in what order, with what evidence.
7. `docs/qa/TEST_STRATEGY.md` — how "done" is defined.

Then state: current phase · module · dependency check · what you will do · how it will be proven · what is out of scope.

## 3. Decisions in force

| ADR | Decision | Status | Blocks |
|---|---|---|---|
| 0001 | Specified stack (Next.js/React/TS + FastAPI + PostgreSQL) + metadata document layer; **Frappe not adopted**; ERPNext excluded entirely | **PROPOSED** | all implementation |
| 0002 | Modular monolith, enforced bounded contexts, outbox eventing | PROPOSED | module structure |
| 0003 | RLS-first tenancy with schema/DB isolation tiers; fail-closed context | PROPOSED | all data access |
| 0004 | Single posting API, deferred balance trigger, immutable ledger, rules-as-data | **PROPOSED** | finance core |
| 0005 | NUMERIC money, string-on-wire, currency scale as data | PROPOSED | schema |
| 0006 | R&D Project ID as a governed dimension from P2 | **PROPOSED** | finance + R&D |
| 0007 | Permissive-licence policy; Valkey/SeaweedFS/OpenBao/OpenTofu substitutions | **PROPOSED** | anything shipped on-premise |
| 0008 | AI cannot post/reverse/close/file; tool permissions enumerated | **PROPOSED** | AI layer & authz |
| 0009 | UUIDv7 identity, legal numbering, gap policies | PROPOSED | all documents |
| 0010 | 20 invariants on every commit; evidence-based gates | PROPOSED | release process |
| 0011 | Contract-first API; breaking-change gate | PROPOSED | all clients |
| 0012 | Metadata-driven document layer (bounded: no ledger logic) | PROPOSED | long-tail modules |
| 0013 | Country packs effective-dated, source-cited, review-gated, output-blocking | PROPOSED | statutory features |

"PROPOSED" everywhere is deliberate: nothing has been approved by the owner yet.

## 4. Findings that changed the plan (carry these forward)

| # | Finding | Consequence |
|---|---|---|
| F-01 | The 187 catalogue has **no product, party, currency, UoM, dimension, calendar, DOA, output-engine, allocation, validation, billing, tenant-ops, pack-framework or filing-gateway module** — 68 dependency edges point at 14 missing prerequisites | `PA-01…PA-14` proposed; **owner decision 2** |
| F-02 | Four spec-named components are not permissively licensed (Redis → RSALv2/SSPL; MinIO → AGPL-3.0; Vault, Terraform → BUSL-1.1), verified 14 Nov 2026 | ADR-0007 substitutions, applied before any code exists |
| F-03 | The dependency graph is **14 modules deep** and the critical path runs through the accounting core | v1.0 is 14 months; staffing cannot shorten it much |
| F-04 | "187 modules" = 186 numbered + #187 R&D **+ 20 industry packs** (not counted) | Never equate 187 with "everything" |
| F-05 | #82 and #154 are the same module ("Marketing Automation") | `DGT-07` becomes a deprecated alias of `CRM-17` |
| F-06 | The master specification never mentions Frappe; the evaluation mandate lives only in `08_...RECOMMENDATION` and the owner's instruction | ADR-0001 is the only home for the decision |
| F-07 | `.md` and `.docx` specifications are content-equivalent (240/240 headings) | The Word file can be the editable copy of record |
| F-08 | Bangladesh statutory work is **7 independently reviewed gates**, not one pack | Budget $25k review for v1.0; blocking behaviour in the product |
| F-09 | The validator found a real cycle (marketing automation ↔ email marketing) and 4 scheduling contradictions in the specification's implied order | Fixed and re-validated; the tool stays in CI |

## 5. Owner decisions outstanding (nothing proceeds past this list)

| # | Decision | Recommendation | Consequence of no decision |
|---|---|---|---|
| D-1 | Approve ADR-0001 | Approve | No code can be written |
| D-2 | Approve `PA-01…PA-14` prerequisites | Approve all | P1/P2 unbuildable as specified |
| D-3 | Approve ADR-0004 and ADR-0006 (accounting core, R&D dimension) | Approve + accountant review | Finance core blocked |
| D-4 | Approve ADR-0007 (licences/substitutions) | Approve + legal review | IP risk carried into distribution |
| D-5 | Approve ADR-0008 (AI authority) | Approve | AI scope undefined |
| D-6 | Approve v1.0 scope (70 modules / 14 months) and budget Scenario B (~$580k) | Approve | Schedule and staffing uncommitted |
| D-7 | Authorise paid statutory review (~$25k) | Authorise before P2 ends | Statutory output stays blocked |
| D-8 | Confirm pilot customer profile (trading/distribution + services, 20–200 staff, VAT-registered) | Confirm | Slice may target the wrong reality |
| D-9 | Choose v1.0 deployment priority (cloud + single-node on-prem) | Both | Deployment scope ambiguity at P4 |

Full text: `docs/reviews/PHASE0_GATE.md` §4, `docs/plan/RISKS.md` §4.

## 6. Next safe task

**Next safe task: E48 — ORG-01 first** (`docs/reviews/EPIC_E48_ORG01_PLAN.md`, ADR-0057). The owner selected
multi-company scope before more business data, mandatory maker-checker for every GR/IR write-off, restore and catch-up
(ADR-0058), and separate document-type sequences (ADR-0059). These are recorded decisions, not implemented product
behavior. The owner selected one explicitly provisional legacy company per tenant; copy only known tenant settings,
preserve provenance, and block new scoped postings until a human confirms legal identity and required company
configuration. E48 now has a pure confirmation-completeness predicate in `backend/app/platform/organisation/confirmation.py`
with unit tests and a detailed repository schema/FK/RLS/trigger/consumer inventory in
`docs/reviews/E48_ORG01_SCHEMA_INVENTORY.md`. The owner selected half-open intervals, human-authorized audited
backdated corrections with prior values preserved, configuration-version-bound confirmation, and direct account
ownership by company. Initial unit schema/API is in migration `0028` and `backend/app/platform/organisation/`; its
bitemporal correction history is queryable by effective date and recorded time. Next: add persisted company configuration,
confirmation/audit lifecycle and fail-closed posting gate; then bootstrap one provisional company per tenant and migrate
finance consumers. No migration has been executed against PostgreSQL, no legacy backfill or finance company scope is
implemented, and D-51/D-59/D-62 remain open. E49 numbering and E50 approvals follow E48.

**E47 is delivered and D-116 is closed** (merged PR #54; `docs/reviews/EPIC_E47.md`, ADR-0056). The five-configuration capacity
matrix now runs seven independent repeats per cell; each p50, p95, p99 and throughput median is accompanied by its
observed min–max range, with all repeats preserved in `evidence/platform/capacity.txt`. The verdict report is
`evidence/platform/capacity_interval.txt`; 0 of 30 p95 comparisons separated by non-overlapping ranges. This does
not prove equality and is not a confidence interval or SLA. The E35 latency ranking is withdrawn as a finding:
D-112 remains unresolved and D-108's settings are provisional operating policy, while ADR-0052's connection-budget
check remains in force. Reproduce with `ERP_CAP_ENTRIES=300000 ERP_CAP_REPEATS=7 ./tools/run_capacity_checks.sh`.
Local validation and all four GitHub CI jobs pass; PR #54 merged as `8cb63176ecaf230f442e90080ff6288f58d9d4d7`.

**E45 is delivered** (`docs/reviews/EPIC_E45.md`, ADR-0054, `evidence/finance/statement_measurements.txt` and
`evidence/finance/integration_statements_measured.txt`, reproduce with `./tools/run_statement_checks.sh`): **the
balance sheet is measured, and the statements agree.** The row that said otherwise was a confession, and the cause
was an absence rather than a defect — the only book in the building was a shape, not a company. The chart is now a
company (eleven control accounts, widened to 251 so the drill-down still reads a fraction of the book), every
account is mapped through the audited door, the opening position goes through the staged import, and the volume is
written as the five ordinary events a company writes. The four statements are measured on that book at production
size: **4–10 ms, and none of them grows with the book**, while the drill-down — which reads the lines — goes 2.7 →
21.6 ms. They agree: assets 2,205,000 = liabilities 520,000 + equity 600,000 + result 1,085,000, computed from the
**account types** and not the captions; the result is the same number in three statements; the cash flow reconciles
to the movement on cash. The refusal stands — an account with a balance and no mapping still stops the statements,
naming itself — and §14.8's golden files exist.

**E44 is delivered** (`docs/reviews/EPIC_E44.md`, ADR-0053, `evidence/platform/role_sweep.txt`, reproduce with
`./tools/run_role_sweep_checks.sh`): **D-113, D-114 and D-115 are closed.** E34 filed three small defects about its own
reconciler, and all three were the same problem in three coats: the platform's own authority was a thing it could
describe but not manage. It could say what a tenant should hold and add what was missing; it could not say what had
become meaningless, could not take it away, could not ask about the whole installation at once, and could not grow its
backfill past the size of one statement. Now: a permission is **retired** rather than deleted (the catalogue's word is
recorded in the database, the row stays so the evidence stays, and a trigger refuses to grant it again), a stale grant is
reported as **retired** (a person may remove it, by name, audited, all-or-nothing) or **unknown** (a newer release's
code — refused, because an old build that deletes a permission it has never seen is a rolling-deploy outage), and the
database does the deleting through the one function that may (`platform.revoke_retired_grant`, `SECURITY DEFINER`; the
runtime role holds no `DELETE` on `role_permission`). The installation is asked once, over the operator door
(`GET /platform/role-drift`), and repaired in chunks (`POST /platform/role-drift/reconcile`) — one tenant per
transaction, audited per tenant, never revoking. The backfill is chunked, idempotent and resumable, and an upgrade is no
longer one transaction for the whole lot.

**E44's follow-up is delivered** (PR #51): **the chunked backfill reached the upgrade path, and the two halves of the
authority split were made to agree.** E44 built the chunked primitive and made Alembic run one transaction per
migration, but the upgrade itself still held `0024`'s single unchunked batch — because `0024` is merged and a merged
migration is never amended, and because `0026` added no permission and so had nothing to backfill. D-115 was filed
against the upgrade path, so that is where the answer had to land, and it landed **appended**: revision `0027` adds no
schema and runs the chunked backfill as a step in the upgrade — granting what is missing, in batches, idempotently,
never revoking, and never granting a permission the installation has **withdrawn** (the database refuses such a
grant, and a backfill that tried would fail an upgrade over a code retired on purpose). The withdrawal rule is now
one rule everywhere: a withdrawn permission is expected of nobody (not reported as missing, not tried by a repair,
skipped by the backfill), and a grant **held** of a withdrawn permission is stale even if the running build still
lists the code — reported as retired, and removable by a person who names it. ADR-0053's route count was also wrong
(`143`/`140`; the measured inventory is **145**/**142**) and is corrected.

**E43 is delivered** (`docs/reviews/EPIC_E43.md`, ADR-0052, `evidence/platform/capacity_gauge.txt`, reproduce with
`./tools/run_gauge_checks.sh`): **D-117 and D-118 are closed.** The API now reports what it is carrying — requests in
flight, handler threads busy and waiting, and its own pool's checked-out count — measured against `pg_stat_activity`
in the same cells (ten checked out inside, eleven counted outside, the difference being the gauge's own request), and a
configuration whose pools cannot fit the server's `max_connections` **refuses to start** with the arithmetic in the
message. The old budget — `workers × (pool + overflow)` — was wrong by half: a worker opens **two** pools.

**E35 is delivered** (`docs/reviews/EPIC_E35.md`, ADR-0044, `evidence/platform/capacity.txt`, reproduce with
`./tools/run_capacity_checks.sh`): **D-112 is closed as refuted** — cutting the handlers to the connections made the
tail worse, because a sync route in a single process runs one bytecode stream at a time — and **D-108 is decided**:
workers = vCPU, ten connections each, since a second process took the 32-client p95 from 293 to 241 ms while twenty
connections per process did nothing. A process can now be asked what it was given (`GET /health/capacity`).

**E34 closed D-106** (`docs/reviews/EPIC_E34.md`, ADR-0043, `evidence/platform/role_reconcile.txt`,
`./tools/run_role_checks.sh`): a permission added after a tenant exists now reaches that tenant's roles through four
doors — a read, an audited human repair, a nightly run that fails `ROLE-DRIFT` without repairing, and a migration that
backfills every installation — and nothing is ever revoked.

What follows, in the order the evidence argues for it:

1. **D-111's own epic — done in E36, and it says where the rest went.** The four statements are two: one query now
   resolves the tenant, the user, the roles and the permissions, aggregating in SQL, and it still runs *through* RLS
   because the tenant context is still set first. 2.8 ms became 1.7 on the same book and box, three runs each side, and
   the count is a test that fails at three. **E37 answered the rest by building it**: sharing the session across a
   request removes one statement, one `set_config` and one commit per service call and buys 0.25–0.43 ms on a read —
   and a route that catches a failed write then answers 200 with the write gone. One transaction per **service call**
   stays (ADR-0046, D-119 closed as decided), and the budget is a test rather than a memory (D-120 closed).
2. **Owner decisions recorded 14 Nov 2026; implementations still gated in order:** ORG-01 is authorized first
   (ADR-0057; the legacy-company mapping path is the immediate migration decision), D-93 is resolved as mandatory
   distinct-human approval for every GR/IR release/catch-up amount (ADR-0058), and document-type numbering is selected
   (ADR-0059). D-51/D-59/D-62 remain open until E48 company scope reaches their consumers. E49 numbering and E50
   approvals must follow that company boundary.
3. **The long tail on the record**: **D-113–D-115 are closed in E44** (unexpected grants, one tenant per `plan`, one
   transaction per backfill), **D-117 and D-118 in E43** (the in-process saturation gauge and the unchecked
   `--workers N` pool), **D-121 is closed in E46** (two API tests asserted the absence of a database; they now assert the route's answer,
   and CI runs the database-free suite against a live database so the class of test cannot return), **D-116 is closed by E47** (merged PR #54: seven repeats per cell, median-plus-observed-range
   reporting, no separated p95 comparisons), while D-112 remains unresolved under the new rule and D-108's sizing stays provisional. Still open: D-66's
   `/health/scheduler` half (one line in a runbook), D-73, D-94–D-105,
   the approval kernel, and the 100M-line run. **A measurable balance sheet is no longer on that list: E45 measured
   it** — the four statements on a company, at production size, agreeing with each other, with the equation computed
   from the account types and the refusal still naming the account it refuses.

**The text below is E13's own account, kept because its reasoning about alarms is still the reasoning in force.** (`docs/reviews/EPIC_E13.md`, ADR-0022). Two epics ended on
the same qualification — *the alarm rings by itself, while something is running* — and E13 is the epic
that retires it. Four things follow:

1. **A watchdog that runs inside the thing it watches cannot report that the thing has stopped.** That is
   arithmetic, and it is why the product now has two instruments: a fleet beat read from outside
   (`/health/scheduler`) for total silence, and a job that names the tenant's overdue job for partial. The
   plan says it before the code does (§2 of `EPIC_E13_SUPERVISION_PLAN.md`), which is why the surfaces look
   asymmetric.
2. **"Alive with nothing to do" and "gone" are different states**, so the beat is written on every pass, not
   only on work. A beat only when there was work would report a quiet night as an outage — the worst kind of
   false alarm, because it trains people to ignore the true one.
3. **A clock is not evidence.** The trigger turns `last_seen_at` into a fact that can only move forward. That
   is the difference between a fleet and a set of processes that each believe they are fine.
4. **D-66 is closed in code, not in a deployment.** The remaining half is one line in a runbook — call
   `/health/scheduler` and alert on 503 — and that belongs with `E24` (CI/CD, environments, security
   baseline). A route nobody configured is the same as no route: it is the honest sentence to carry forward.
5. **E07-8 still has no answer, and it is still yours.** Both approval policies, the
   `procurement.matching_required` declaration, the GR/IR account (D-62), the job schedule, the notification
   policy and now the fleet are tenant-wide or global because there is no organisation model. If a group
   needs "Dhaka approves Chittagong's payments" or one accrual account per company, that is `ORG-01`
   (5–8 pw), and the cheapest moment to add a company dimension is before more documents accumulate.

**What E09–E13 deliberately did not build**: stock, valuation, landed cost, an item master, an FX
revaluation of an accrual, any tolerance or price variance (there is none to have — matching is exact), an
amendment path and a write-off (**D-60**: an accrual that will never reverse is reported forever), and — in
the last two slices — digests, per-user preferences and quiet hours, tenant-editable templates,
SMS/chat/webhooks, locales beyond `en`, a compose route, paging and an on-call rota, OpenTelemetry metrics
and dashboards, a per-job "last success" SLA, automatic restart of a dead runner, and retention for a fleet
table that outlives its runners. Each is named in §4 of `EPIC_E12_NOTIFICATIONS_PLAN.md` and
`EPIC_E13_SUPERVISION_PLAN.md` with what would close it.

Three things run alongside it and none is optional:

1. **Localisation validation** — a named Bangladesh accountant or firm must review the chart of
   accounts, the **12-section statement skeleton and every account mapping**, VAT treatment and
   the fiscal calendar before any real data is entered (`docs/reviews/EPIC_E04B.md`, owner
   decisions 1–2). The code assumes **nothing** about the fiscal year, deliberately.
2. **Fiscal-year definition** — closing is now period-scoped (defect D-19 fixed in E04c), so the
   calendar decides *which* periods exist rather than whether a closing is safe. Still a business
   decision, and still needed before "prior year" can be derived automatically.
2b. **The required note list** (owner decision 1 in `docs/reviews/EPIC_E04D.md` §6) — the product
   ships no disclosure wording, deliberately; the statutory list and its text are the localisation
   pack's job.
2. **Owner decision on email provider** — still blocks MFA, verification, invitations and
   password reset (defects D-3/D-5 in `docs/reviews/EPIC_E02.md`).
4. **Cash-flow classification and equity components** — owner decisions 1–3 in
   `docs/reviews/EPIC_E04C.md` §6. The statement reconciles whatever the categories are, but a
   firm has to say which category each section belongs in, and whether equity needs a component
   model.

CI is green on `main` after the E09 merge (`227a5d6`) and green on the E10 branch, and both the
integration suite and the PostgreSQL 16 harness run locally without Docker (`tools/run_pg_integration_checks.sh`,
`tools/run_platform_checks.sh`).

## 7. Do not do these (violations are treated as defects)

1. Do not read, copy or paraphrase ERPNext/Frappe/HRMS/Odoo/MinIO source. (ADR-0001, ADR-0007)
2. Do not write a tax rate, account number, threshold or form number into code. (ADR-0004, ADR-0013)
3. Do not let an AI actor post, reverse, close or file. (ADR-0008)
4. Do not edit the master specification files. (Document control)
5. Do not mark anything `PRODUCTION_READY` without the evidence in `TEST_STRATEGY.md` §6. (`docs/qa/TEST_STRATEGY.md`)
6. Do not leave a placeholder for the owner to complete; choose a documented default or request a genuine business decision.
7. Do not run a destructive migration without a verified backup.
8. Do not add scope without naming what is removed.

## 8. Key numbers (snapshot)

| Item | Value |
|---|---|
| Modules in baseline | 187 (+14 proposed prerequisites, +20 industry packs) |
| Modules in v1.0 scope (P1–P4) | 70 |
| v1.0 effort | 454 person-weeks (incl. QA/UAT/PM) |
| v1.0 calendar | 14 months |
| v1.0 cost | ≈ $580,000 (±30%) |
| Full programme effort | ≈ 1,560 person-weeks |
| Full programme cost | ≈ $2.73M (±50%) |
| Ledger lines measured | **1,020,003** (one tenant, PG 16.2, E45's company chart; **1,020,002** on E28's shape); 1,200,002 under sixteen readers (E31); 100M is still a target and has never been run |
| Statements measured | **E45, ADR-0054**: the load instrument's book is a **company** (five account types, every account mapped through the audited door, the opening position through the staged import, the volume written as five ordinary events), so all four statements render and **agree** — assets = liabilities + equity + result, computed from the **account types** and not the captions. On 510,001 entries (1,020,003 lines): balance sheet **5 ms**, P&L **4 ms**, equity **10 ms**, cash flow **4 ms**, and **none of them grows with the book** (5.9 → 4.7 ms for the balance sheet) while the drill-down, which reads the lines, does (**2.7 → 21.6 ms**). The refusal stands: `FIN-MAPPING-INCOMPLETE` names the account. Golden files (§14.8) written: assets 2,205,000 = liabilities 520,000 + equity 600,000 + result 1,085,000 |
| Drill-down measured | **119 → 34 ms** (1 reader) and **1,116 → 301 ms** (16 readers), p95 6.0 s → 2.3 s — E31's D-109 closed in the median by E32 (ADR-0041); the tail is D-108's pool. The variance is **D-110, closed by E41** (ADR-0050): with **no** statistics the drill-down is **1,132 ms** where the analysed book gives **33.7 ms** (30–36×), a restored copy is **1,245 → 41.6 ms**, and statistics describing a tenth of the book cost nothing (107.3 → 103.8 ms) — absent, not stale. A **prepared statement's generic plan** was the largest item on this path and is **closed by E42** (ADR-0051): after five executions on one connection the drill-down was planned generically and cost **624–697 ms against 97–108 ms** on every connection, and every connection now sets `plan_cache_mode = force_custom_plan` — 250,002 entries walked and the line table probed once per entry, for an estimate of 3 rows where the answer has 2,000 |
| Concurrent readers measured | trial balance **3 ms → 11 ms** (p95 28) at 16 readers; journal page 14 → 29 ms; a page at offset 5,000 9 → 43 ms; **one account's ledger 123 ms → 1,183 ms (p95 6.2 s, D-109)**; 16/16 answers identical, 0 tenant leaks (E31) |
| Permissions reached existing tenants | **only if a migration remembered** — until E34/ADR-0043: `plan` compares every system role against the catalogue, `GET /identity/roles/drift` reports it, `POST /identity/roles/reconcile` repairs it (human-only, audited per role), `ROLE_RECONCILE` fails `ROLE-DRIFT` nightly, and migration `0024` backfilled every tenant (`granted 5` on the measured one). **E44/ADR-0053 closed what E34 left open:** a permission now leaves the catalogue by being **retired** (recorded in the database, and it cannot be granted again), a stale grant is reported as **retired** (a person may remove it, by name, audited) or **unknown** (a newer release's code — refused), the installation is asked and repaired in one operator sweep, and the backfill is chunked and no longer one transaction. A per-request authenticated read costs **4 statements / 2.76 ms** (D-111, measured) |
| API capacity decided | **workers = vCPU, 10 connections each** (E35/ADR-0044, 2 vCPU, 300k entries): at 32 clients p50 / p95 **208 / 293 ms** (default), 210 / 325 (handlers matched), 232 / 404 (pool 20), 316 / 489 (20 conns + 40 handlers), **146 / 241 (two workers)**; connections plateau at 10 per process. Cutting handlers does not help; more processes do |
| Posting throughput measured | Single door at **production size** (E39/ADR-0048, 306k-entry book, 2 vCPU): **133/s with one writer → 226/s with two**, p50 8.50 ms, p95 11.19 ms; a posting does not grow with the book. **Batch door** (E40/ADR-0049, same book): batches of 50 give **674/s (one writer) and 751/s (two)** — 1.35 ms per voucher — because a batch of 1 and a batch of 50 cost the same nine statements; batches of 200 are past the knee (a second writer queues at the counter: p50 292 → 569 ms). Earlier, on a 2k book: 117/s → ~160/s with eight writers (E30) |
| Statutory rules verified | **0** (by design — none invented) |
| Permissions defined | 49 (29 human-only, 20 AI-permitted) |
| System roles per tenant | 4 (OWNER, ADMIN, MEMBER, AI_AGENT) |
| Backend tests | **758 passing without a database; 1,372 passing on PostgreSQL 16.2** (E46: the suite has one configuration — the unit and API suites are **753 passed** with and without a database, and the suite's **69** `access.denied:*` rows a run against a live database are now owned by a disposable one) |
| Finance API routes | 67 under `/api/v1/finance` (E29 added the projection's control) (chart, ledger, statements, notes, package, close, imports, classification, drill-down, parties, receivables, payables) |
| Platform routes | 145 operations in total (E44 added the revocation door and the operator's sweep and repair): 11 approval kernel (`/api/v1/platform/approval-*`), 67 finance (E40 added the batch door), 22 procurement, the jobs, notifications and supervision routes, the rest tenancy/identity/audit/health |
| CI | 4 jobs: lint/types/tests, isolation evidence, PostgreSQL 16 integration, and **PostgreSQL 16 contract** (E46: the database-free suite run *with* a database, in a disposable one) |
| Real-engine security assertions | 49 (45 isolation + 4 negative control) on PostgreSQL 18.6 |
| ADRs | **55** (0001–0055) |

## 9. File map (what is where)

```
PROJECT_MEMORY.md                     ← you are here
backend/                              ← FastAPI app: tenancy, identity, audit, canonical SQL, tests
backend/sql/                          ← source of truth: schema, roles, RLS policies, triggers, seeds
backend/tests/rls/                    ← security evidence harness (node + PGlite = real PostgreSQL)
.github/workflows/ci.yml              ← CI: lint, types, tests, isolation evidence, PostgreSQL 16 (×2)
evidence/platform/                    ← actual Phase 1 test output
docs/reviews/EPIC_E01.md, EPIC_E02.md ← what was built, proven, and what remains
docs/adr/                             ← 16 binding decisions
docs/product/{PRD,FRS,SRS}.md         ← requirements
docs/architecture/                    ← system, DB, security, deployment, catalogue validation
docs/finance/                         ← accounting engine, posting rules, dimensions/R&D
docs/localization/                    ← Bangladesh pack + global framework
docs/plan/                            ← backlog, roadmap, budget, team & agent workflow, risks
docs/qa/TEST_STRATEGY.md              ← invariants, acceptance, evidence protocol
docs/legal/LICENSES_AND_IP.md         ← verified licence inventory + IP risks
docs/reviews/                         ← specification review, Phase 0 gate, epic E01/E02 records
docs/governance/MODULE_STATUS.md      ← status rules (register is generated)
docs/generated/                       ← dependency matrix, graph, status register (do not edit)
catalogue/                            ← modules.json (source of truth) + builder
tools/                                ← validator, register generator, tests
evidence/phase0/                      ← actual test output
```

## 10. Change log

| Date | Change | By |
|---|---|---|
| 14 Nov 2026 | E48.2 initial organisation-unit implementation: migration `0028` / SQL `113_organisation.sql`, tenant-scoped ORM, human-only permissions, create/as-of/history/revise API, overlap/parent/RLS/immutability triggers, and bitemporal correction planner retaining previously known values. The complete unit/API suite passed (790 tests); targeted temporal/schema/permission tests also passed. Strict mypy and Ruff passed. No live PostgreSQL migration or RLS test ran; persisted company configuration, confirmation/posting gate, provisional backfill and finance scope remain unimplemented. | CTO / architect agent |
| 14 Nov 2026 | Owner clarified E48 schema directions: half-open `[effective_from, effective_to)` intervals; backdated correction only through a human-authorized, reasoned, audited workflow that preserves prior values; company owns accounts directly (no separate chart entity); confirmation binds to the exact company-configuration version and is invalidated by required-setting changes. ADR-0057, E48 plan, and inventory updated. The correction history is implemented in the initial unit schema/helper; concurrent database behavior still needs PostgreSQL validation. | CTO / architect agent |
| 14 Nov 2026 | E48.1 repository inventory expanded at `docs/reviews/E48_ORG01_SCHEMA_INVENTORY.md` and linked from the E48 plan. It maps likely company-owned tables, current natural keys and bare-ID relationships, tenant RLS conventions, integrity triggers, and first-wave services; records tenant-level settings/period/GR/IR/approval facts and the absence of company-registration identity tables. No live database was available; this inventory is not a migration proof. | CTO / architect agent |
| 14 Nov 2026 | E48 started: added the pure `CompanyConfiguration` confirmation-readiness predicate and focused unit tests. It distinguishes absent tax-registration/sealing/lock-date sets from explicitly empty sets and makes no claim to authorize or verify legal identity. Company configuration/confirmation, finance scope and legacy backfill remain unimplemented; D-51/D-59/D-62 and D-93 remain open. |
| 14 Nov 2026 | Owner decisions recorded for E48–E50: prioritize ORG-01 before more business data; require maker-checker on every GR/IR write-off, restore and catch-up at every amount; adopt company/document-type number series rather than pooled gaps. ADR-0057–0059 record these as accepted directions. The owner also selected one provisional legacy company per tenant: copy only known tenant configuration, preserve provenance, and block new scoped postings until a human confirms legal identity and required settings. E48 plan (`docs/reviews/EPIC_E48_ORG01_PLAN.md`) defines FR-ORG-001/002 scope. No runtime behavior changed; D-51/D-59/D-62 and D-93 are not yet closed. |
| 14 Nov 2026 | E47 delivered and D-116 closed by merged PR #54 (`8cb63176ecaf230f442e90080ff6288f58d9d4d7`); all four GitHub CI jobs pass. D-116 uses seven independent repeats for each of 15 capacity cells and reports p50/p95/p99/RPS medians with observed min–max ranges. `evidence/platform/capacity.txt` preserves repeat-level results; `capacity_interval.txt` finds 0 of 30 separated p95 comparisons. Overlap means inconclusive, not equal; the matrix is not an SLA or confidence interval. ADR-0056 governs; deployment guidance no longer claims the old E35 comparisons establish a latency ranking. D-112 remains unresolved; D-108 is provisional policy; ADR-0052's hard connection budget is unaffected. Ruff/format, strict mypy, unit/API tests, six focused interval tests, live-PostgreSQL integration tests, and all four PR CI jobs passed. Reproduce: `ERP_CAP_ENTRIES=300000 ERP_CAP_ROUNDS=2 ERP_CAP_REPEATS=7 ./tools/run_capacity_checks.sh` | CTO / architect agent |
| 14 Nov 2026 | Phase 0 delivered: 13 ADRs, PRD/FRS/SRS, architecture, DB design, security, deployment, accounting engine, BD localisation, backlog, roadmap, budget, QA strategy, licence register, 187-module machine-readable catalogue + validator (27 tests passing) | CTO / architect agent |
| 14 Nov 2026 | Catalogue defects found by the validator and fixed: 1 dependency cycle, 4 scheduling contradictions, 6 edition mismatches | CTO / architect agent |
| 14 Nov 2026 | Phase 0 merged to `main` (PR #1, `53022ec`) after correcting weighted scores and the requirement count | CTO / architect agent |
| 14 Nov 2026 | E01 rebuilt (the first attempt was lost with a merged branch before it could be pushed) and E02 implemented: identity, permissions, AI authority enforced in the database, append-only audit, tenant lifecycle. 98 tests pass; 49 security assertions pass on PostgreSQL 18.6. ADR-0014/0015/0016 recorded. Evidence: `evidence/platform/` | CTO / architect agent |
| 16 Nov 2026 | E11 delivered: `PLT-13` slice 1 — the scheduler. Two tables, an index that is also a lock, three guards, nine `JOB-*` codes, seven routes, two permissions (one human-only), one handler and a runner CLI. 818 tests pass on PostgreSQL 16 (was 743), 529 without a database, both gate scripts PASS, 54 harness assertions across two new files. Three defects found and fixed (D-63 a failed run could be resurrected, D-64 a losing dispatch raised, D-65 a stale catalogue count); D-66 opened (the runner is unsupervised). ADR-0020 recorded | CTO / architect agent |
| 16 Nov 2026 | E12 delivered: `PLT-12` slice 1 — notifications. Three tables (two tenant-scoped, one global reference data), three guards, four indexes, eight `NOTIFY-*` codes, three routes, one job action, two permissions (one human-only). 862 tests pass on PostgreSQL 16 (was 818), 555 without a database, both gate scripts PASS, 82 harness assertions across two new files. Four defects found and fixed (D-67 the second door of the action list refused `NOTIFY_DELIVER`, D-68 an inbox route that assumed a user id, D-69 two drift tests that assumed every platform table is tenant data, D-70 a flaky assertion of its own); D-66 partly answered. ADR-0021 recorded | CTO / architect agent |
| 17 Nov 2026 | E13 delivered: `PLT-15` slice 1 — supervision. One global table (`platform.runner`, the second kind of unscoped table and a different one from reference data), one guard, one job action (`WATCH_SCHEDULE`), one message (`SCHEDULE_OVERDUE`), two routes (`GET /health/scheduler` unauthenticated, `GET /platform/runners` operator), two settings. 902 tests pass on PostgreSQL 16 (was 862), 578 without a database, both gate scripts PASS, 44 harness assertions across two new files (491 invariants / 228 controls in 27 files). Three defects found: D-71 `sql_files()` sorted `100_*` before `10_*` (fixed — the prefix is a number, and the harnesses sort the same way), D-72 two drift tests counted rows where they meant categories (fixed), D-73 a `MEMBER` holds no `platform.job.read` (recorded, left to the tenant). D-66 closed for the part code can close. ADR-0022 recorded | CTO / architect agent |
| 17 Nov 2026 | E14 delivered: the order-to-cash month, proved whole — one November of selling walked end to end against hand-computed figures (revenue 19,000, receivables 10,000, bank 108,500, result 18,500, both sides of the sheet 118,500, inflow 8,500, subledger = `1200` to the paisa, aging all-current, the close and the lock). 13 new integration tests; 915 tests pass on PostgreSQL 16 (was 902), 578 without a database, both gate scripts PASS. Found and fixed D-74 — the close reconciled GR/IR and not receivables — by adding a sixth step `AR_RECONCILED` (8 lines of product code, no schema change, two tests sharpened). ADR-0023 recorded | CTO / architect agent |
| 18 Nov 2026 | E25 delivered: undoing a mistake, closing D-92. E24's guards were each right — an immutable write-off row, a leg proof that refuses any journal into the GR/IR account without a document, no manual adjustment — and together they left a clerk who wrote off 100 units instead of 40 with no way back: the 60-unit bill for goods that had arrived was `PROC-MATCH-OVER`, against a delivery the ledger had been told never happened, and the only remaining move was to work around the ledger. A restore is now a row in the same table (`kind = 'RESTORE'`, `restores_id`, SQL `104`, migration `0018`) and a mirror journal — DR the line's own account, CR GR/IR — bounded by the named write-off and by what remains of it; `prc.gr_ir_expected` returns a signed amount so the leg proof accepts it without an exemption, and `prc.gr_ir_written_off` reports what stands released. One function and one guard serve both directions; the same human-only permission; append-only; period-locked; the schedule prints the net and a restored line is billable again. 10 integration + 6 unit/API tests; 1100 tests pass on PostgreSQL 16.2 (was 1084), 642 without a database (was 636), both gate scripts PASS; measured against `3467b77`, 17 fail. One route, two codes. ADR-0034 recorded | CTO / architect agent |
| 19 Nov 2026 | E26 delivered: the deliveries that came before the declaration, closing D-61. E09's refusal — *a GR/IR account is declared before the first delivery* — was right and had no second half: a tenant that received one pallet first could not un-receive it honestly, could not declare, and could not turn the accrual on, while the bill against it debited `2100` into a debit balance. A catch-up is now a row per order line (`prc.gr_ir_catch_up`, `batch_id`, SQL `105`, migration `0019`) plus the accrual that receipt would have made — DR the line's own account, CR the declared account — bounded by what the documents say was never accrued, refused on a repeat, dated into an open period only, and proved by a fifth arm of `prc.gr_ir_expected` so E09's leg guard needs no exemption; the stale-delivery refusal moved to a deferred constraint trigger (`trg_control_account_stale`) so a declaration and its catch-up commit as one act, while a lone declaration keeps E09's code and sentence. Append-only, RLS-forced, human-only, audited per row. 19 integration + 9 unit/API tests; 1128 tests pass on PostgreSQL 16.2 (was 1100), 651 without a database (was 642), both gate scripts PASS; measured against `7fa8296`, 28 fail. Three routes, one permission, three codes. Filed D-94 (a catch-up is not selective once a tenant is declared) and D-95 (nothing records when accruing started). ADR-0035 recorded | CTO / architect agent |
| 20 Nov 2026 | E27 delivered: the mailbox that can be tried again, closing D-96 and D-97 — and D-98, found while building. E12's two defects were one: the email transport had no witness (every test replaced `SmtpEmailSender` with a `Recorder`) and the dead letter had no door (the guard refused every update of a `DEAD` row), so the one path nobody had exercised was the one whose failures nobody could repair. Failures are now classified as the protocol classifies them — 5xx is `never` and is buried at once with `permanent = true`, 4xx spends an attempt, a refused socket is the minute's problem — and the transport is proved through a real SMTP server (`tests/smtp_server.py`, `socketserver` on `127.0.0.1:0`) in 20 integration tests; the dead letter got one human-only door (`POST /platform/notification-deliveries/{id}/replay`, `platform.notification.replay`), moving `DEAD → PENDING` with `replays` up, `permanent` cleared and **attempts and error kept**, enforced by the guard and audited with the person on it. SQL `106`, migration `0020` (which also re-reads the permission catalogue: 45 → 48 on a database at `0019`), one route, one permission (48 total, 29 human-only), one code. 20 integration + 26 unit + 5 API tests; 1180 tests pass on PostgreSQL 16.2 (was 1128), 684 without a database (was 651), both gate scripts PASS; measured against `a2dda74`, 7 of 8 claims fail. Filed D-99 (the attempts ceiling), D-100 (a replay buys one attempt), D-101 (two `NOTIFY_DELIVER` jobs, the first by code wins). ADR-0036 recorded | CTO / architect agent |
| 20 Nov 2026 | E28 delivered: the ledger under load, closing nothing and filing three. `ARCHITECTURE.md` §13 had claimed monthly partitions, projection tables and a 100M-line load test since E01; none was measured and a third did not exist. The instrument (`tools/load_ledger.py` + `tools/run_load_checks.sh`) fills one tenant with 500,006 entries / 1,000,012 lines over 200 accounts and times the service-layer paths as `app_rw`: posting 9 ms, journal page 16 ms at offset 5000, account ledger 68 ms, trial balance 1,759 ms — and 617 ms for the same query when the planner chooses the hash join instead of the nested loop (D-105) — RLS ~0 (1,904 vs 2,031 ms) — two plans with buffers in `evidence/platform/load_ledger.txt`. The finding: the transaction paths are fine, no index is missing, isolation is free, and only the as-of report is slow, linearly in history and unpredictably so by 2.8×, because the projection the design named does not exist. Partitioning deferred on the measurement. 5 integration tests keep the instrument honest; 1185 tests pass on PostgreSQL 16.2 (was 1180), 684 without a database, both gate scripts PASS. No schema, no migration, no route, no permission, no app code changed. Filed D-102 (projection due), D-103 (no partitions, and not needed yet), D-104 (the instrument is manual), D-105 (the plan flips). ADR-0037 recorded | CTO / architect agent |
| 14 Nov 2026 | E29 delivered: the projection the statements read, closing D-102 and (for the reports) D-105, and filing D-106. `fin.account_rollup` is one row per account per day per ledger flavour — 1,020,002 journal lines project into **1,202 rows** — maintained by `SECURITY DEFINER` triggers on `journal_entry` and `journal_line` and read by the trial balance, every statement, the close checklist, the ledger's opening balance, the notes and the GR/IR control. The trial balance went from **1,726 ms to 3 ms** on the same book, measured both ways in one instrument run; a posting is **10 ms** with the projection maintained inside its transaction (E28: 9 ms). The cache ships with its witness (`fin.verify_account_rollup`, 880 ms, names the drifting account with both figures), its rebuild (`fin.rebuild_account_rollup`, not granted to `app_rw`), and its door (`GET /finance/controls/account-rollup`, permission `finance.ledger.verify`, 49 permissions / 29 human-only). Fourteen new tests (11 integration, 4 API, and the load instrument measuring both shapes); **1200 tests pass on PostgreSQL 16.2** (was 1185), 688 without a database, both gate scripts PASS. Migration `0021` back-fills every tenant that has ever posted and refuses a destructive downgrade unless told to. Where it was written it found **D-106**: a permission added to the catalogue reaches an upgraded installation's roles only if something grants it. ADR-0038 recorded | CTO / architect agent |
| 14 Nov 2026 | E38 delivered: **the gate is on every door** — **D-122 found and closed**. Reading the posting path to instrument it for D-107 turned up a control that existed on one of two paths: a manual journal drafted then posted asked `require_approval(JOURNAL_POST)`, and the same journal created with `post=true` — the schema's default — asked nothing, so a tenant that had declared "1,000 BDT needs a second human" accepted 1,500 BDT without one. Reproduced on the E07 fixtures first, then fixed in one service function: `post_entry` asks the gate before it writes anything, so a refusal creates no entry and burns no gapless number (asserted); the scope is `MANUAL`, because a bill's, an invoice's, a closing run's and a reversal's journal carry their own action kinds, and gating them here would ask a tenant to approve an invoice twice; the refusal is a 409 naming the policy, the threshold, the amount and the workflow (draft it, request approval, post the draft). The price is measured on E30's harness (`tools/run_gate_checks.sh`, 200 postings per cell, real service and triggers): **11 statements and ~8–9 ms p50 per posting against 9 and 7.3–7.6 ms before** — two reads, the tenant's business day and then the policy, about **5 %** of a posting; a refusal costs 3 statements and 2 ms. The durable part is that the wiring list from E07 is now a **test**: `test_posting_doors.py` reads the package with `ast` and pins that exactly one function flips a journal to POSTED, that its callers are exactly the reviewed doors each with its gate, that the reversal exemption has a stated reason, and that no raw SQL sets the status — so a third door fails the suite instead of shipping. E07's review carries a correction; ARCHITECTURE and ACCOUNTING_ENGINE say where the gate lives. **1261 tests pass on PostgreSQL 16.2** (was 1248), 708 without a database, gate PASS, 141 routes, no migration. ADR-0047 recorded. D-107 remains open — a wrong ledger outranks a forecast | CTO / architect agent |
| 14 Nov 2026 | E39 delivered: **the write path measured at production size — D-107 closed, and D-123 filed**. Layered on a 2,000-entry book and a 300,000-entry one (`tools/load_ledger.py`), two instruments answer the two halves of the promise: `tools/posting_profile.py` posts 40 entries per tenant and reports the median of every statement, and the new `tools/posting_throughput.py` releases N writer processes together over a shared window and reports postings/s with each worker's own p50/p95. The feared answer did not survive contact: **nothing in a posting grows with the book** — p50 9.48 ms at 2,808 entries against 8.61 ms at 300,808, every statement an index lookup, and the projection's `FOR EACH ROW` line trigger is not a cost because `fin.sync_line_rollup` early-returns while the entry is `DRAFT` (probed: 0.39–0.47 ms with `session_replication_role = replica`, the same with triggers on). The cost was two reads that produced nothing the caller used: `session.refresh(entry)` after every write (1.40 ms, the largest single phase, a second SELECT of the row just written to fetch `created_at` — not on `JournalEntryRead` — and `version`, which Python sets) and E38's gate reading the tenant's calendar before it knew whether a policy existed (1.10 ms). Both removed: `fin.journal_entry` is mapped `eager_defaults=True` so the row's server defaults ride the `INSERT … RETURNING`, `_detached()` no longer re-reads, and `approval.policy_candidates`/`policy_on` read the policy first and apply effective dating in Python, so an ungated tenant never reads `platform.tenant`. A posting is **nine statements instead of eleven**; back to back on the same ≈302,000-entry book it went **149 → 201 postings/s** at two writers (p95 20.34 → 12.35 ms). The committed reading (`tools/run_write_checks.sh`, medians of three runs per cell) at 300,849 entries: **133/s one writer, 226/s two writers**, p50 8.50 ms, p95 11.19 ms — the ≥ 200/s and p95 < 120 ms promise is met **by the shape E35 already requires** (`workers = vCPU`), not by a bigger worker; one process is the ceiling at 133/s. The remaining ~4 ms of a 7.5 ms posting is round trips and ORM bookkeeping, so batching (one transaction, one gapless range, many vouchers) is **D-123**, filed rather than folded in. The durable part is the shape as a test: `test_posting_at_scale.py` pins nine statements, no read-back of the entry, no calendar read without a policy, a refusal that writes nothing and spends no number, and — because the refresh is gone — an object equal to the stored row column by column for a direct post, a posted draft and a reversal; `test_approval_maths.py` pins the lazy date with a stand-in session. ADR-0047 and EPIC_E38 carry dated corrections (the gate is one statement, not two) and the ADR index was backfilled (0036–0048). **1270 tests pass on PostgreSQL 16.2** (was 1261), 711 without a database, gate PASS, 141 routes, no migration. ADR-0048 recorded | CTO / architect agent |
| 14 Nov 2026 | E40 delivered: **many vouchers, one act — D-123 closed**. E39 left the debt on purpose: a posting is nine statements and ~7.5 ms, ~4 ms of it round trips, and it is paid per voucher because the door takes one. The answer is fewer payments, not a cheaper voucher. `POST /api/v1/finance/entries/batch` carries 1–200 vouchers in **one transaction**: the counter moves once and hands out a contiguous range (ADR-0009 unchanged — a rollback takes the range with it), the chart is read once for every account the batch names, the period once per distinct date, the approval policy once per currency with the business day read at most once, and the write is three `executemany` flushes — **nine statements whatever the batch carries**, pinned by a test that a batch of one and a batch of fifty issue the same statements in the same order. **All or nothing**: one bad voucher refuses the batch and names its index, so an import cannot half-load a day and a refusal burns no number; **audit per voucher** (the event carries `batch_size`), **idempotency per voucher** (a replay returns `created=false`, a key twice in one payload is CONFLICT), and a **receipt** instead of five hundred hydrated entries. The gate is the gate: `post_batch` joined E38's door list — and the door list failed first, exactly as designed — with `_assert_manual_batch_clears_the_gate`, which reads the policy once per currency and then judges every voucher by amount with `_over_threshold`, the same two lines the single door uses. Measured on the 306,237-entry book (`tools/run_batch_checks.sh`, medians of repeated runs): single door **111/s (1 writer), 198/s (2)**; batches of 50 **674/s and 751/s** — 4–6× — at **1.35 ms per voucher against 8.50**; batches of 200 are past the knee (a second writer queues at the counter row: p50 292 → 569 ms), so ~50 is the shape to recommend and the bound stays at 200. One worker carrying batches now outruns two workers carrying single postings — which matters because E35 buys throughput with processes. The accounting is checked rather than asserted: E29's projection witness and the trial balance after a batch, and after ~12,000 batch-posted vouchers both books hold numbers `1..N` gapless with no duplicates, the counter one past the last, drift 0; two concurrent batches of ten produce 1..20 exactly. **1286 tests pass on PostgreSQL 16.2** (was 1270), 717 without a database, gate PASS, 142 operations, no migration, no new permission. ADR-0049 recorded; ACCOUNTING_ENGINE §3.2 states the contract, DEPLOYMENT the sizing | CTO / architect agent |
| 14 Nov 2026 | E41 delivered: **a book the planner has been told about — D-110 closed, D-124 filed.** D-110 had been carried for two epics as a sentence with numbers that cancelled: PROJECT_MEMORY said the *stale* plan was the 95–105 ms hash join, ADR-0041 said the *fresh* first "after" run read 105 ms. E41 settled it by building the states instead of reading the code — its own first attempt measured a "stale" book that `load_ledger.generate` had analysed on the way in, which is the trap the epic then wrote down. On 600,000 entries / 1,200,000 lines, **no statistics** costs the drill-down **1,132 ms against 33.7 ms** (30–36×): the planner estimates **one row**, so it drives the join from `journal_entry` (550,000 index probes for a 2,000-row page, 2.2M buffer hits) instead of from the account's 3,000 lines; a **restored** copy behaves identically (**1,245 → 41.6 ms**) because `pg_dump` carries no statistics; and a book whose statistics describe a **tenth** of it costs **nothing** (107.3 → 103.8 ms). The defect is *absent* statistics, not old ones, and that decided the fix: `LEDGER_STATS_CHECK` (sixth job action, migration `0025`, SQL `111`, both doors) reads `pg_stat_user_tables` and `reltuples` — `pg_stats` is invisible to the runtime role, measured 0 rows as `app_rw` against 21 as a superuser, because every finance table has RLS on — and **fails the run** (`STATS-MISSING`, each table named with its row count) when a table the reports read holds more than 10,000 rows the planner was never told about; old statistics are *reported* (`behind`, autovacuum's own 50 + 10% trigger), never failed on. It **never repairs**: `ANALYZE` stays the operator's step, and `DEPLOYMENT.md`'s paragraph was rewritten — the restore case added, the "95–105 ms hash join" replaced with the measured mechanism, the control's declaration shown. `load_ledger.generate` grew `analyze=True` by default (an instrument may not decide what it measures by accident). The trial balance never moved (2.4–2.8 ms; it reads the projection). Underneath the measurement, **D-124 filed**: on a reused connection psycopg3 prepares `_LEDGER_SQL` after five executions and the generic plan costs **~620 ms against ~28 ms** — bigger than D-110, and separate. **723 tests pass without a database** (was 717), **578 integration tests on PostgreSQL 16.2** (was 569), gate PASS, 142 operations, 50 ADRs, one migration, no route, no permission. ADR-0050 recorded | CTO / architect agent |
| 14 Nov 2026 | E42 delivered: **a plan for the values it was given — D-124 closed, nothing filed.** E41 filed this as an oddity in its own instrument: on one connection the drill-down went from thirty milliseconds to six hundred, and it stepped around it rather than chasing it. The cause needed no code to be wrong — psycopg3 prepares a statement after **five** executions on a connection, PostgreSQL's `plan_cache_mode = auto` then compares a **generic** plan (planned without the parameter values) against the average custom cost, and on the drill-down the generic estimate is **3 rows** where the answer has 2,000, so the cheaper *estimate* wins: the driver walks **250,002 entries** by date and probes the line table once per entry finding nothing (1,002,215 buffer hits, 609 ms) instead of reading the account's 3,000 lines (112 ms, 20k buffers). Measured on a 600,000-entry analysed book, one connection, before and after: calls 1–10 read 96–140 ms, calls 11–13 read **624–697**; with `force_custom_plan` the same thirteen read 97–108 throughout, and `pg_prepared_statements` moves from `0g/5c` to `1g/5c` on exactly the call that the latency moves. `force_generic_plan` is slow from the first call, which is how the plan — not the preparation — is identified. Breadth: of four read paths measured, three never flip (trial balance 2.9 ms, the statements' movements query 2.9 ms, E29's projection witness 1.3 s for its own reasons); the drill-down is the one whose plan depends on a parameter's shape. Price: the write path does not move across three alternating runs per mode (1 writer 78/89/78 vs 85/85/82 vouchers/s; 2 writers 128/132/128 vs 132/109/105 — the gap changes sign), and the fix spends **no statement**: `plan_cache_mode` travels in the libpq startup packet from `_build_engine`, both engines, one place. ADR-0051 records the decision (over `prepare_threshold=None`, which removes the cliff but pays a parse every execution) and the knob `ERP_DB_PLAN_CACHE_MODE` whose default is the fix and whose `auto` fails the build. 6 integration tests (one of them proved to bite by running the suite with `auto`); **725 tests without a database, 584 integration tests on PostgreSQL 16.2**, gate PASS, 142 operations, **51 ADRs**, no migration, no route, no permission, no query rewritten | CTO / architect agent |
| 22 Nov 2026 | E43 delivered: **a process that says what it is carrying — D-117 and D-118 closed, nothing filed.** E35 sized the API by measuring it from *outside* (`pg_stat_activity`, a stopwatch, five configurations, two runs) because the process could not say what it was doing while it did it, and because `--workers N` multiplied the pool per process with nothing comparing the product against the server's `max_connections`. Both numbers now live inside, and both were checked against the outside view rather than asserted. **The gauge:** `GET /health/capacity` gained a `load` block — requests in flight (counted in the correlation middleware, where every request passes), handler threads busy and waiting (anyio's limiter, *captured at startup* because a sync route cannot fetch it — only the thread owning the event loop can — and read afterwards from any thread), and this process's own pool checked out. At 32 clients against the default pool 5 + 5 the API reported **33 in flight, 33 threads busy, 0 waiting, 10 connections checked out** while `pg_stat_activity` counted **11** for the same process (the extra one being the gauge's own request, which the evidence says in its header rather than subtracting a correction nobody can check later); with a **two-connection pool** and 48 clients the same route reported **40 threads busy, 9 waiting, 2 checked out**, 144 × `200` and no failures — the handler ceiling, the thread queue and the connection ceiling in one sample, the state D-112's asymmetry made visible and E35 had to infer. **The budget:** a worker opens **two** pools (runtime and admin), so the need is `workers × 2 × (pool + overflow)` — **twenty** per worker at the default 5 + 5, and the `workers × (pool + overflow)` in `DEPLOYMENT.md` and ADR-0044 was wrong by half; the doc and the ADR index now carry the correction. On a 100-connection server (3 superuser-reserved, 5 kept for operators) the default needs **20** of 97, two workers 40, four 80, **eight 160 and no fit** — and a configuration that cannot fit **refuses to boot**, naming the arithmetic that stopped it (`PLATFORM-DB-BUDGET: … 16 worker(s) x 160 connections per worker … = 2560, plus 5 kept for operators, against 97 available`). A server that cannot be asked is reported `known: false` and starts, because a capacity check must not become the outage it prevents; `ERP_DB_BUDGET_CHECK=false` is the deliberate override. The worker count is **declared** (`ERP_WORKER_PROCESSES`, 1–64) because a process cannot see uvicorn's `--workers` — the setting and the flag now sit side by side in `DEPLOYMENT.md`, and the refusal names the setting. "Not been told" is reported as `null` and `known: false`, never as `0`: an operator would act differently on "I cannot see" and "nothing is happening". **732 tests pass without a database** (was 725 — seven new, because the budget is arithmetic and needs no server), **589 integration tests on PostgreSQL 16.2** (was 584 — five new: they need a live server to answer `max_connections` and a live pool to watch), gate PASS, 142 operations, **52 ADRs**, no migration, no route, no permission, no query rewritten, no pool resized. ADR-0052 records it; `evidence/platform/capacity_gauge.txt` is the raw output, reproduced by `./tools/run_gauge_checks.sh` | CTO / architect agent |
| 22 Nov 2026 | E44 delivered: **authority leaves by name — D-113, D-114 and D-115 closed, nothing filed.** E34 filed three defects about its own reconciler and all three were one problem in three coats: the platform's own authority was a thing it could describe but not manage. It could say what a tenant should hold and add what was missing; it could not say what had become meaningless, could not take it away, could not ask about the whole installation at once, and could not grow its backfill past one statement. **A permission is now retired rather than deleted** (`platform.permission.retired_at` — the catalogue's word recorded in the database, the row kept so the grants that name it stay visible, and a trigger that refuses to grant a retired permission again, so a retirement is final), and the reconciler splits what it used to report as one list: a stale grant is **retired** (this installation withdrew the code) or **unknown** (this build has never heard of it — usually a newer release's code). **Only a person removes a grant, by naming it**: `POST /identity/roles/revoke-grants` is human-only (`identity.role.manage`), audited one grant at a time with the person on the row, and all-or-nothing, so a request naming one impossible grant removes nothing; a live permission is refused (that is a different decision) and an unknown code is refused (an old build that deletes a permission it has never seen is a rolling-deploy outage). **The database does the deleting**: `platform.revoke_retired_grant` is `SECURITY DEFINER`, owned by the DDL role, verifies that the tenant owns the role, and is the only place in the product where a grant is deleted — the runtime role holds no `DELETE` on `role_permission` at all. **The installation is asked once**: `GET /platform/role-drift` plans every tenant inside its own tenant context and answers over the operator door (a tenant's security is the tenant's own, so the per-tenant nightly `ROLE_RECONCILE` job is untouched), and `POST /platform/role-drift/reconcile` repairs in chunks — one tenant per transaction, audited per tenant, adding what the catalogue grants and never revoking. **The backfill is chunked, idempotent and resumable** (`python -m app.platform.identity.backfill`), and Alembic now runs **one transaction per migration** instead of one transaction for the whole upgrade; `0024` is *not* amended, because an installation that already ran it and one that has not must converge on the same schema, and this repository has never amended a merged migration. **751 tests pass without a database** (nineteen new), **606 integration tests on PostgreSQL 16.2** (seventeen new), gate PASS, **145 operations**, **53 ADRs**, one migration (`0026`), one SQL file (`112_role_retirement.sql`), **no new permission** — E44 adds nothing a tenant must be granted. ADR-0053 records it | CTO / architect agent |
| 22 Nov 2026 | E44 follow-up delivered: **the chunked backfill reached the upgrade path, and the authority split became one rule — D-113, D-114 and D-115 stay closed, nothing filed.** E44 built the chunked primitive (`grant_missing_on_connection`) and made Alembic run one transaction per migration, but the upgrade path still held `0024`'s single unchunked batch: `0024` is merged and may not be amended, and `0026` added no permission and so had nothing to backfill. The answer is **appended** — revision `0027` adds no schema and runs the chunked backfill as a step in the upgrade, granting what is missing, in batches, idempotently, never revoking, and never granting a permission the installation has withdrawn (the database refuses such a grant, and a backfill that tried would fail an upgrade over a code retired on purpose); its downgrade does nothing, because a rollback never takes authority away. The follow-up also made the two halves agree — the database's word about a withdrawal is the last word: a withdrawn permission is expected of nobody (not reported as missing, not tried by a repair, skipped by the backfill), and a grant **held** of a withdrawn permission is stale even if the running build still lists the code (reported as retired, removable by a person who names it) — and it *removed* a statement: the retirement mark now rides along with the grants in the same query, so `plan` reads no more than E34's did. ADR-0053's route count was wrong (`143`/`140`; measured **145**/**142**) and is corrected. **752 tests pass without a database** (twenty new), **611 integration tests on PostgreSQL 16.2** (twenty-two new), gate PASS, **145 operations**, **53 ADRs**, two migrations, no new permission | CTO / architect agent |
| 23 Nov 2026 | E45 delivered: **the balance sheet, measured.** The accounting engine's §13 row that said "Statements — not measured end to end: the balance sheet still cannot render on the load instrument's chart (`FIN-MAPPING-INCOMPLETE`)" was not a defect but an absence: the only book in the building was **a shape, not a company** (a hundred assets and a hundred liabilities — no equity, no revenue, no expense, and not one account mapped), so the accounting equation had nothing to compute from and the statements refused, correctly, by name. **The chart is now a company**: eleven control accounts (cash, receivables, inventory, plant; payables, a loan; capital, retained earnings; sales, cost of sales, operating expenses), widened with eighty customers, eighty stock locations and eighty suppliers so the drill-down still reads a fraction of the book, and written once in `backend/tools/statement_company.py` — the instrument's book and the tests' book are the same company at two widths. **Every account is mapped through the audited door** (`reporting.set_mapping`), **the opening position goes through the staged import** (`stage_import` → `post_import`), and **the volume is company-shaped** — five ordinary events, each balanced by construction, so `assets = liabilities + equity + result` holds at every entry. **Measured on 510,001 entries (1,020,003 lines, PG 16.2):** balance sheet 5 ms, P&L 4 ms, equity 10 ms, cash flow 4 ms, and **none of them grows with the book** (5.9 → 4.7 ms), while the drill-down — which reads the lines — goes 2.7 → 21.6 ms. **The agreement:** assets 2,205,000 = liabilities 520,000 + equity 600,000 + result 1,085,000, computed from the **account types** and not the captions (a loan mapped into a section the tenant calls "Share capital and reserves" is still a liability); the result is the same number in the income statement, the balance sheet and the equity statement; the cash flow reconciles to the movement on cash. **The refusal stands:** an account with a balance and no mapping still stops the statements, naming itself. **The golden files of §14.8 exist.** No migration, no SQL file, no new permission, no API change (145 operations). ADR-0054 recorded | CTO / architect agent |
| 23 Nov 2026 | E46 delivered: **the suite does not need a missing database — D-121 closed, nothing filed.** E36 filed the defect by running the gate twice: two API tests asserted `500 INTERNAL` "because there is no database here", so they passed only while the application DSN pointed at nothing, and failed the moment it pointed at a real installation, where the same two requests answer **200**. They were testing the right things — that the password-change gate does not lock a user out of the door that lets them change their password, and that the operator surface is behind the platform key — but they asked what the layer *behind* the route answered, and that answer depended on whether a server existed. Both now substitute the service they need at the seam (the house style: `monkeypatch.setattr(module.service, "function", …)`) and assert the **route's** answer: **200**, with the service asked, and the two 401 refusals kept where they were. **The suite has one configuration:** **753 passed** with and without a database (before: 751 passed and 2 failed against a live one). **CI now runs it twice** — the `postgres-contract` job runs the unit and API suites against a live PostgreSQL 16 in a **disposable** database (its own container, its own database, migrated with the canonical SQL so the routes really do reach a session), so a test that passes only because nothing is behind it fails the build. **The safety finding is on the record too:** against a live database the suite is **not read-only** — the guard audits every refusal it makes (`_record_denial`), so a run writes **69** `access.denied:*` rows (44 `ai-human-only`, 25 `missing-permission`, and nothing else) — so any gate that runs it against a database must own that database. The filed assertions are kept as the **control**: against a live database they must fail, and the evidence file shows them failing. **1,372 tests pass on PostgreSQL 16.2**, **758 without a database**, no migration, no SQL file, no permission, no API change (145 operations), **55 ADRs**. ADR-0055 records it; `evidence/platform/api_database_independence.txt` is the raw output, reproduced by `./tools/run_db_independence_checks.sh` | CTO / architect agent |
| 14 Nov 2026 | E37 delivered: **D-119 and D-120 closed** — the two sessions answered by building the alternative and measuring it. E36 left two sessions per authenticated request and refused to merge them on principle; E37 merged them in a probe (`backend/tools/request_session_probe.py`, `./tools/run_session_probe.sh`) and drove the real application in-process over the real 300,000-entry book in both configurations: sharing removes **one statement, one `set_config` and one commit per service call** (`4/2/2` → `3/1/1` on a read; `6/3/3` → `4/1/1` where a route calls two services), and is worth **0.25–0.43 ms** on a single-service route, ~1 ms on a two-service one, nothing the drill-down can detect. The price is the meaning, and three probes show it: two writes in one request still succeed with one commit instead of two; a write followed by a 4xx survives in both; but a write followed by a failure the route **catches** answers 200 with the write **gone**, because a service's rollback becomes the request's rollback — silent data loss for a third of a millisecond. Sharing does not even make a request atomic: nothing decides what a 4xx means for a write that preceded it. **Decided: one transaction per service call** (ADR-0046), with the condition that would reopen it (latency dominated by platform work, or request atomicity as a product feature with an error contract). D-120 closed the honest way: `test_request_budget.py` pins four statements and two transactions per authenticated read against a live database, plus the invariant behind the count (`set_config == commits`, `statements == 2 × commits`), so a route that quietly grows a session fails a test. The experiment is kept and documented, so the decision can be re-measured instead of re-argued. **1248 tests pass on PostgreSQL 16.2** (was 1245), 704 without a database, gate PASS, 141 routes, no production code changed. ADR-0046 recorded | CTO / architect agent |
| 14 Nov 2026 | E36 delivered: **D-111 narrowed** — the authentication every request pays for, from **4 statements (2.76 ms) to 2 (1.33–1.90 ms)**. `principal_from_token` read the tenant row, the app user, and roles joined to permissions after `set_config`; one query now returns the tenant's status, the user, the roles and the permissions, aggregating in SQL (`array_agg(DISTINCT …) FILTER`), and it still runs *through* RLS because the context is still set first — the resolution was never moved to the admin engine, and a principal resolved around RLS is a principal for the wrong tenant. The `LEFT JOIN` chain keeps the three refusals distinguishable and in order (`TENANT_UNKNOWN`, `TENANT_NOT_ACTIVE`, `AUTH_TOKEN_INVALID`), a user of tenant A presented under tenant B stays invisible (RLS, not query text), and a token claiming `OWNER` with all 49 permissions still resolves to whatever the tables say — revocation is immediate, which is the property the lookup exists for. Measured with the E34 instrument on E35's book (`tools/run_cost_checks.sh`, 300,000 entries, 2 vCPU, three runs each side): auth **1.33–1.90 ms**, `GET /tenancy/settings` 6.9 → 5.5–5.9 ms, trial balance 9.3 → 7.0–7.6 ms; `EXPLAIN (ANALYZE)` puts the new statement at **0.49 ms server-side**, index scans on `tenant_pkey` and `app_user_email_uniq`, so what is left is one round trip and one session rather than three reads. The platform *still* costs more than the 2.6 ms report it guards, because the route opens a session of its own: **D-119** files the lending decision (it would move every write's commit boundary, which the approval kernel and ADR-0009's counter depend on) and **D-120** files the absence of any bound on a route's statement count. 11 new integration tests, one of which counts the statements at the engine and fails at three; **1245 tests pass on PostgreSQL 16.2** (was 1234), 704 without a database, gate PASS. Filed D-121 (two API tests assert a 500 because “there is no database”, so the suite has two configurations and only one is green with the app DSN exported). ADR-0045 recorded | CTO / architect agent |
| 14 Nov 2026 | E35 delivered: capacity — **D-112 closed as refuted, D-108 decided**. E33's hypothesis (40 handlers in front of 10 connections causes the p95) was tested on five configurations in two independent runs (300,000 entries, 2 vCPU): handlers 40 → 10 **lengthened** the p95 (293 → 325, 392 → 400 ms) and cost throughput (5 → 4 rps) while the pool still plateaued at ten connections; pool 10 + 10 performed like 5 + 5 (232 / 404 vs 208 / 293); the worst cell was 20 connections with 40 handlers (316 / 489). **Two worker processes** were the only change that moved both numbers — 146 / 241 ms p50 / p95 at 32 clients, 6 rps, drill-down 459 → 308 ms — because a sync route in one process runs one bytecode stream at a time (GIL) while the second core idles. Decided: workers = vCPU, ten connections each; `ERP_HANDLER_THREADS` (0–512, default 0) is a bound an operator chooses; `GET /health/capacity` reports the effective limits so a setting that never reached the limiter fails visibly. Instrument `tools/run_capacity_checks.sh`; 6 new tests; **1234 tests pass on PostgreSQL 16.2** (was 1228), 704 without a database, gate PASS. Filed D-116 (two runs, 64-request cells, no interval), D-117 (no in-process saturation gauge), D-118 (`--workers N` multiplies the pool unchecked against `max_connections`). ADR-0044 recorded | CTO / architect agent |
| 14 Nov 2026 | E34 delivered: the permission reconciler, **closing D-106** and measuring the cost behind D-111. `seed_system_roles` runs once, at provisioning, so any permission added after a tenant exists reaches that tenant's roles only if something grants it — E24's, E26's, E27's and E29's all arrived that way, and two were granted by hand inside unrelated migrations. One comparison of `SYSTEM_ROLES` against the rows now backs four doors: `GET /identity/roles/drift` (readable by an agent), `POST /identity/roles/reconcile` (`identity.role.manage`, human-only, one `identity.role.reconcile` audit row per role with the person on it), the `ROLE_RECONCILE` job (SQL `110`, both doors; fifth closed action; **fails `ROLE-DRIFT` and never repairs**), and migration `0024`, which widens the vocabulary and backfills every existing tenant in Python against the catalogue, printing `granted 5 missing permission(s)`. Proved on an installation *built* to be old — the five grants E27/E29 added deleted → `5 missing grant(s) across 3 role(s)` (`OWNER` 2, `ADMIN` 2, `AI_AGENT` 1) → `0024` backfill → repaired over HTTP → consistent, with three audit rows naming `load@acme.test`. The downgrade refuses while a `ROLE_RECONCILE` job is declared and keeps every grant (a rollback must not de-authorise a tenant). Instrument `tools/role_reconcile_check.py`; the cost instrument `tools/request_cost.py` measures **4 statements / 2.76 ms** for `principal_from_token` before any route opens a session (`set_config`, tenant, app user, roles+permissions), `plan` 3 / 2.1 ms, a two-grant `apply` 5 / 3.5 ms — D-111 narrowed, not closed. 13 new tests (7 integration, 6 API); **1228 tests pass on PostgreSQL 16.2** (was 1215), 698 without a database, gate PASS, migration round-trips. Filed D-113 (unexpected grants reported, never removed), D-114 (`plan` is per tenant; `plan_all` schedules nothing), D-115 (the backfill is one transaction). ADR-0043 recorded | CTO / architect agent |
| 14 Nov 2026 | E33 delivered: the API under HTTP load, closing nothing and filing D-111 and D-112, and quantifying D-108. The first measurement through HTTP (300,305 entries / 600,610 lines, one uvicorn, pool 5 + 5, 2 vCPU): trial balance 12/63/251 ms at 1/8/32 clients, drill-down 57/514/2,305, posting 43/175/541, rollup verify 584/2,366/11,960, with `pg_stat_activity` sampled during every cell and plateauing at eleven connections. The defect: an exhausted pool raised `sqlalchemy.exc.TimeoutError`, nothing caught it, and the client waited 30 s and got **500 INTERNAL**. Fixed with `ERP_DB_POOL_TIMEOUT` (default 10 s), a `PLATFORM-BUSY` 503 and a `Retry-After`, handled once for every route. Measured on a pool of one at 64 clients × 2: **before** 126 served after a 35.8 s median (p95 41.3 s) and 2 × 500 in 86 s; **after** 120 × 503 in about a second, 8 served, 9 s. Filed D-111 (≈11 ms of platform per authenticated request against a 3 ms report) and D-112 (40 handler threads in front of 10 connections). 4 new tests; **1215 tests pass on PostgreSQL 16.2** (was 1211), 692 without a database, gate PASS. ADR-0042 recorded | CTO / architect agent |
| 14 Nov 2026 | E32 delivered: the drill-down asks for a page, closing D-109 in the median and filing D-110. E31 measured 1,116 ms median / 6.0 s p95 at sixteen readers on one account's ledger and filed it with three candidate causes; all three were real — 6,000 rows fetched so Python could keep 2,000 (95 ms), window totals summed from those fetched rows, and no covering index for the line-to-entry probe (44 ms nested loop, 36 ms with one, 17–26 ms with one and `LIMIT`, 0.035 ms for the totals from the projection). Fixed: `LIMIT` in the SQL, both ends of the report from `fin.account_rollup`, and `fin.entry_drill_idx` (SQL `109`, migration `0023`; write path unchanged within noise, 60 MB for 600k entries). **119 → 34 / 1,116 → 301 ms** (3.5–4.3× at 1/4/8/16 readers), p95 6.0 s → 2.3 s, control paths unmoved, 16/16 identical answers and 0 tenant leaks. The contract held by tests is a capped page with complete totals. The instrument stopped doubling its own book (it filled *to* a target by adding the target again, and counted a populated book as empty under RLS). 4 integration tests; **1211 tests pass on PostgreSQL 16.2** (was 1207), 688 without a database, gate PASS, migration round-trips. ADR-0041 recorded | CTO / architect agent |
| 14 Nov 2026 | E31 delivered: readers, and the night watch on the projection, filing D-109. Sixteen readers on 600,001 entries / 1,200,002 lines (2 vCPU): the trial balance **3 → 11 ms** (p95 28), journal page 14 → 29 ms, page at offset 5,000 9 → 43 ms, and **the drill-down 123 ms → 1,183 ms median / 6,196 ms p95** — the one path that degrades worse than linear, filed not patched. Correctness under load measured: **16/16** concurrent trial balances byte-identical to the single-reader answer, **0/16** interleaved two-tenant readings across the boundary. `LEDGER_PROJECTION_CHECK` added as a fourth closed job action (SQL `108`, migration `0022` — both the function and the constraint), runs E29's verifier, reports `as_of`/accounts/rows, fails `PROJECTION-DRIFT` with both figures per account, **never repairs**, and the alarm is the run's own status (`DEAD` at one attempt). 4 integration tests; **1207 tests pass on PostgreSQL 16.2** (was 1203), 688 without a database, both gate scripts PASS, the readers' instrument PASS, migration round-trips. ADR-0040 recorded | CTO / architect agent |
| 14 Nov 2026 | E30 delivered: writers — the first measurement with more than one connection, filing D-107 and D-108. On 2 vCPU, postings through the real service from 1/2/4/8 threads: **117 → 160 postings/s**, per-writer latency 117 → 20/s, p50 8 → 42 ms, p95 104 ms, **zero failures**. Throughput is flat and latency linear — a queue, not a slow query — and the mechanism is ADR-0009's gapless counter, proved by holding its row 1,500 ms (a posting into that tenant waits 1,516 ms; another tenant, 26 ms). Controls: four tenants × four writers bought **1.2×** (the machine at 2 vCPU, not the ledger), `synchronous_commit = off` bought nothing (not fsync), and same-account vs. spread-account writers are identical (E29's projection adds no contention). Afterwards 10,302 entries with no gaps, zero drift, balanced. Nothing optimised: 160/s = 576,000 entries/hour against a pilot that posts tens; the numbering trade-off (gapless vs pooled vs per-document-type) is on the record as an owner decision. 3 gate tests (1.7 s); **1203 tests pass on PostgreSQL 16.2** (was 1200), 688 without a database, both gate scripts PASS, both instruments PASS. ADR-0039 recorded | CTO / architect agent |
| 18 Nov 2026 | E24 delivered: an accrual that will never reverse, released on the record, closing D-60. E09 wrote its own edge into the schema header — nothing is written off — and that left a never-invoiced receipt standing on the GR/IR account for ever while the reconciliation passed (the accrual and its control agreed with each other). The remedies that existed were denials of the receipt: a correction receipt sets `received_quantity` to 0, a zero-quantity match bills nothing, a manual journal is refused by `assert_grir_leg`. A write-off is now a row (`prc.gr_ir_write_off`, SQL `103`, migration `0017`) plus a posted reversal — DR GR/IR / CR the order line's account at the order's price, bounded by received − billed − released including releases dated later. Two guards: immediate for the row, a deferrable constraint trigger for the journal at commit (the row is written while the entry is a draft), asked for by the service with `SET CONSTRAINTS ALL IMMEDIATE`; `prc.gr_ir_expected` gained the write-off as a third kind of document so E09's leg guard still guards the account — which is why `GRIR_RECONCILED` needed no change. Append-only by grant and by trigger, RLS-forced, human-only, period-locked, and subtracted from the schedule at the schedule's own date. Two routes, one permission, three codes; 18 integration + 7 unit/API tests; 1084 tests pass on PostgreSQL 16.2 (was 1059), 636 without a database (was 629), both gate scripts PASS. Measured against `54f0401`: 18 of 18 fail. Filed D-92 (a wrong write-off cannot be undone) and D-93 (who may release above an amount). ADR-0033 recorded | CTO / architect agent |
| 18 Nov 2026 | E23 delivered: what the close does not see, closing D-90 and D-91. The checklist reconciled receivables and never payables — and the reason was structural: `ap.reconciliation` opened its own session, so no step could reach it, while receivables had `reconcile_in_session` since E05. `AP_RECONCILED` is now the eighth step at `period.ends_on`, and both subledger steps are produced by one helper parameterised by side so they cannot drift. The draft step counted journals and not documents, so a draft bill was invisible to the close and, once locked, could never post on its own date: `NO_DRAFT_ENTRIES` keeps its code and now counts and names draft invoices and bills (20 names, 380 characters — twenty long numbers overflowed the 500-character column, found by the unit test written to bound it). 11 integration + 9 unit tests; 1059 tests pass on PostgreSQL 16.2 (was 1039), 629 without a database, both gate scripts PASS, no schema, no migration, no route, no permission, no error code; three walks corrected rather than weakened. Measured against `7b0a909`: 9 of the 11 fail. ADR-0032 recorded | CTO / architect agent |
| 18 Nov 2026 | E22 delivered: the aging report at a date, closing D-83. The report took a date and summed today's open amounts, then refused on today's reconciliation — so a month-end aging issued later was the present wearing the month's date, and it was withheld as soon as anything moved. An open amount at `as_of` is now `sign × (total − allocations on or before)`, signed as `open_amount_at_posting` signs each type and counting both allocation relationships (against a document, and the allocations that spend a credit note); the ledger uses the same date; the aging report always passes its own; `as_of=None` keeps the whole book and both reconciliation routes take `?as_of=`. The close's `AR_RECONCILED` step now reconciles `period.ends_on` like GR/IR — measured, not assumed: before the fix the step passed while naming 6,000 for a month that ended at 8,000, and six of seven new integration tests fail on `9637b66`. 7 integration + 5 unit + 3 API tests; 1039 tests pass on PostgreSQL 16.2 (was 1024), 620 without a database, both gate scripts PASS, no schema, no migration, no route, no permission, no error code. Filed D-90 (the close has no payables step). ADR-0031 recorded | CTO / architect agent |
| 18 Nov 2026 | E21 delivered: the period lock's second door. E20 found D-89 — recording a reversal is an update of a row inside the closed month, so after a close no entry there could ever be marked reversed, and the correction path was dead for every month a business reports on. The lock was contradicting its own ledger: `fin.guard_entry_immutable` already admits exactly that transition. It now admits a metadata-only `POSTED → REVERSED` update (every meaningful column identical, `version` excepted) and the guard requires the mark to name the posted reversal of that entry, in every period. 9 new integration tests, 6 new ledger assertions, control E (with the guard removed the lock alone still admits the mark and still refuses the tampered one); 1024 tests pass on PostgreSQL 16 (was 1015), 612 without a database, both gate scripts PASS, migration `0016` with a downgrade that refuses without an explicit decision; no table, column, index, route, permission or error code changed. ADR-0030 recorded (amending ADR-0026) | CTO / architect agent |
| 18 Nov 2026 | E20 delivered: what a date means. The localization document promised a per-company timezone since Phase 0 and nothing read it — every date the product invented was the server's UTC date, so a Dhaka tenant working after 18:00 UTC had reversals, statements, aging, approval policies and the GR/IR cut-off dated to the previous day, silently and into the month it had already reported on (**D-88**), with the mirror image west of UTC. One clock module now derives the business day from the tenant's region; the region table is closed and provisioning refuses an unknown region with `TENANT-REGION-UNKNOWN`; defaults move, supplied dates never do, and every report returns the day it used. Instants stay UTC. Proving the reversal path found **D-89** (a closed month's entries can never be marked reversed — an update into a locked period), recorded and pinned rather than patched. 10 integration tests with a frozen clock + 7 unit tests; 1015 tests pass on PostgreSQL 16 (was 998), 612 without a database, both gate scripts PASS, no schema change, no migration, one new error code, no new route. ADR-0029 recorded | CTO / architect agent |
| 18 Nov 2026 | E19 delivered: two writers, one ledger. The evidence pack's own admission — no multi-writer test had ever been run — is closed: four writers hand out entry numbers 1…40 with no gap and no duplicate, and four writers declaring one month produce one period and three `FIN-PERIOD-OVERLAP` refusals, so the sequence and the overlap lock are now proved rather than asserted. The third mechanism was missing: `run_close` read the period, decided, then locked it, so a posting that committed in between was neither seen by the checklist nor refused by the lock and landed inside a closed period (**D-86**) — fixed with `FOR UPDATE` on the period row before the first step and `FOR SHARE` on the posting path, so the race has two outcomes instead of three. Found and fixed **D-87** (a run's step order was sorted on `checked_at`, which is the transaction's start time and identical for every step). 8 concurrency tests with real threads and no sleeps, three clean consecutive runs; 998 tests pass on PostgreSQL 16 (was 990), 605 without a database, both gate scripts PASS, no route, permission, error code, SQL file or migration changed. ADR-0028 recorded | CTO / architect agent |
| 18 Nov 2026 | E18 delivered: the package a client receives. `/statements/package` assembled for a closed year and read back: 2026 result 60,000, prior 6,000, retained earnings 66,000 = bank, cash flow reconciled, every note tying after the closes, coverage complete, and the four statements checked against each other. 8 new integration tests + 5 unit tests; 990 tests pass on PostgreSQL 16 (was 976), 602 without a database, both gate scripts PASS, no route, no permission and no schema change; one new error code. Found and fixed **D-85** (the notes' independent query counted closing entries, so the package was withheld after every close) and closed the structural gap that let a D-77-shaped set ship: `RESULT_TIES` and `SHEET_TIES` now withhold a package whose statements disagree. ADR-0027 recorded | CTO / architect agent |
| 18 Nov 2026 | E17 delivered: the period lock's edges. A locked month can now transfer its result into retained earnings (migration `0015`: one trigger function replaced, the door exactly one entry wide), the close checklist names an untransferred result (a seventh step, `RESULT_TRANSFERRED`), and the calendar's refusals — a gap, a shared boundary day, a backwards period, an empty period — are proved. 15 new integration tests + 7 new negative assertions; 976 tests pass on PostgreSQL 16 (was 961), 597 without a database, both gate scripts PASS, 130 operations, no route and no permission added. Found and fixed **D-84** — `run_close` locked a period whose result was still unclosed, and the lock then refused the closing entry forever, forbidding the ordinary *lock the months, transfer at year end* close; the walk reaches E16's figures through the other door. ADR-0026 recorded | CTO / architect agent |
| 18 Nov 2026 | E16 delivered: a year of closes. Twelve monthly periods (2026, with 2025 beside them) closed in order and read back: the year's result 60,000, retained earnings 66,000 — **falling** by 6,000 in a December loss, so the cumulative figure is proved cumulative — prior year 6,000 as the comparative, bank = retained earnings, trial balance 330,000 a side with revenue and expense at nil. 12 new integration tests (AC1–AC8); 961 tests pass on PostgreSQL 16 (was 949), 597 without a database, both gate scripts PASS, 130 operations, no route and no permission added. Found and fixed **D-77** — a closing entry was counted as trading, so a closed month's income statement read nil and the **annual** statement read nil after twelve correct closes — with one predicate and one `include_closing` parameter in `reporting.py`, defaulting to include; two tests that asserted the old behaviour corrected. ADR-0025 recorded | CTO / architect agent |
| 17 Nov 2026 | E15 delivered: provenance. One route (`GET /finance/entries/{id}/trace`) resolves an entry to the document that wrote it for every module — invoice, receipt, bill, payment, goods receipt, manual, reversal, opening import, closing entry — and re-asserts four named checks in the close's vocabulary. 34 new tests (13 unit, 6 API, 15 integration); 949 tests pass on PostgreSQL 16 (was 915), 597 without a database, both gate scripts PASS, 130 operations. Found D-75 (the `source_id` conventions the ledger kept to itself) and D-76 ("no source" versus "not an identifier"); no schema, no new permission. ADR-0024 recorded | CTO / architect agent |
