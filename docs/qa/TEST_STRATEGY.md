# UNIVERSAL ERP — Test Strategy, Acceptance Criteria and Evidence Protocol

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Draft for review |
| Governed by | ADR-0010 |
| Rule | **No result is reported without the command, the output, the commit SHA and the date.** |

---


> **Implementation status (14 Nov 2026).** The accounting invariant harness (`INV-01…INV-20`) is
> not built yet — it arrives with epic E04. The platform-level slice of this strategy is live:
> lint, strict typing, 98 unit/API tests, 7 live-PostgreSQL integration tests, and 49 real-engine
> security assertions with a negative control. See [`docs/reviews/EPIC_E02.md`](../reviews/EPIC_E02.md)
> and `evidence/platform/`.

## 1. Philosophy

An ERP is not tested by checking that screens open. It is tested by proving that, after any sequence of operations, **the books are still true**. That gives the test architecture its shape:

1. **Invariants are the spine.** A small set of properties must hold after every operation, always. They run on every commit.
2. **Financial outputs are compared against independently produced answers.** A statement that agrees with itself is worthless; it must agree with an accountant's spreadsheet.
3. **Adversarial sequences matter more than happy paths.** Randomised transaction streams, concurrent posts, replays, reversals and backdated entries find what scenario tests miss.
4. **Evidence is an artefact, not a sentence.** Every gate has a committed evidence bundle.

## 2. Test layers

| Layer | What it proves | Tooling | Runs |
|---|---|---|---|
| Unit | Domain rules, money/rounding, tax calculation, state machines | pytest (domain layer, no DB) | Every commit |
| Integration | Module + real PostgreSQL: constraints, triggers, RLS, repositories | pytest + testcontainers-style ephemeral PG | Every commit |
| Contract | API shape and event schemas do not break consumers | OpenAPI diff, JSON-schema validation | Every PR |
| Architecture | Layer/tier rules, no cross-module SQL, no ledger writes outside the engine | import-linter, custom AST checks, catalogue validator | Every PR |
| Invariant / property | The books stay true under random and adversarial input | Hypothesis-style generators + SQL assertions | Every commit (fast set) / nightly (full) |
| Golden file | Statements, tax returns, payroll match independently computed values | Committed fixtures + reviewer signature | Every PR touching those engines |
| Flow (composition) | One business month walked end to end — documents, ledger, subledger, schedule, statements, close — against figures computed **by hand** from the documents | pytest + live PostgreSQL (`tests/integration/test_p2p_flow.py`) | Every commit |
| End-to-end | The 14-step business journey in a browser | Playwright | Nightly + release |
| Concurrency | No lost updates, no duplicate numbers, no negative stock | pytest-xdist + explicit parallel tests | Nightly |
| Performance | Latency/throughput within SRS budgets | k6 | Release candidate |
| Security | No cross-tenant access; authz correct; no injection | Attack suite + ZAP + dependency scan | Every PR (fast) / release (full) |
| Migration | Upgrade and rollback from the previous release on production-sized data | Alembic + seeded dataset | Every release |
| DR | Restore works and is fast enough | Scripted drill | Monthly + release |
| UAT | A real accountant can do their job | Scripted sessions with the pilot | Gate M4/M5 |
| AI evaluation | No leakage, no injection, no fabricated statutory values | Prompt suite + graders | Every AI change |

**The flow layer exists because every other layer is green when two of them disagree.** Each module
recomputes the truth rather than storing it twice — the receipt accrual, the bill's reversal, the open
schedule, the subledger, the statements, the close step — and each module's own tests compare it to
*that module's* idea of the numbers. A flow test supplies one oracle (arithmetic done by hand from the
purchase order and the documents, written as literals) and compares every layer to it. Epic E10 is the
procure-to-pay month; the same shape is expected for order-to-cash and import-to-cost.

## 3. The invariant catalogue

Each invariant is a named test with a fixed ID. All of them run on every relevant commit; failures block merge.

| ID | Invariant | How it is proven |
|---|---|---|
| INV-01 | Every voucher balances per book **and per currency layer** (transaction, functional, group) | SQL assertion over the last N postings + DB trigger test that bypasses the service to prove the trigger fires |
| INV-02 | No posting to a closed or locked period | Attempted post into each period state; assert typed error |
| INV-03 | No duplicate document numbers; `STRICT` sequences have zero gaps | 10k concurrent allocations across 8 workers; gap report query |
| INV-04 | Every posted voucher has ≥2 lines, a source document and a valid dimension set | SQL assertion + FK/orphan check |
| INV-05 | AP subledger total = supplier control account balance | Reconciliation query; assert difference = 0.000000 |
| INV-06 | AR subledger total = receivable control account balance | As above |
| INV-07 | Inventory value (stock ledger) = inventory GL balance | Property test: 5,000 random movements across 50 products, then compare |
| INV-08 | Fixed-asset cost and accumulated depreciation = asset GL balances | After each depreciation run |
| INV-09 | Payroll liabilities = payroll control accounts (when payroll enabled) | After each payroll run |
| INV-10 | Tax control accounts = tax subledger (return reconciliation) | Per period, before export |
| INV-11 | Project and R&D project costs = sum of GL lines carrying that dimension | Per project, per period |
| INV-12 | No cross-tenant read or write through any path | ≥40-case security suite (API, report, export, search, attachment, job, AI) |
| INV-13 | Reversals link to originals; original remains unchanged; net effect = 0 | Reverse every document type; assert balances |
| INV-14 | Duplicate API/webhook delivery creates one financial effect | Replay same idempotency key and webhook 10× |
| INV-15 | No posted row can be updated or deleted | Direct SQL `UPDATE`/`DELETE` must raise |
| INV-16 | No `float` in money paths; no account number literal in module code | Static checks + schema lint |
| INV-17 | Every tenant-scoped table has `tenant_id` and an RLS policy, and a context-free query returns zero rows | Schema introspection + runtime test |
| INV-18 | No document status moves backwards without an explicit reversal/rejection record | State-machine fuzz |
| INV-19 | Unverified or expired statutory rule blocks the output | Enable a rule, mark `UNVERIFIED`, attempt export, assert block with the rule named |
| INV-20 | An AI actor cannot execute a consequential action | Direct call with an AI token to post/reverse/close/file → `403` with `AUTH-AI-DENIED` |

## 4. Golden-file protocol

1. The accountant prepares the expected result in a spreadsheet **from the source documents**, without seeing the system output.
2. The spreadsheet is committed to `tests/golden/<area>/<case>/expected.csv` with a signed `review.md` (reviewer, date, what was computed, assumptions).
3. The test runs the same source documents through the system and compares to the paisa, with an explicit rounding policy.
4. A mismatch fails the build. Changing an expected value requires a new `review.md` — the git history is the audit trail of financial expectations.

Coverage at v1.0: trial balance, P&L, balance sheet, cash flow, AP aging, AR aging, VAT/VAT-return reconciliation, withholding computation, PDC lifecycle, landed cost allocation, stock valuation under each method, and the month-close trial balance for the scripted trading month.

## 5. The v1.0 acceptance script (the "14-step journey")

Executed as an automated Playwright test **and** manually by an independent person at gate M4. Every step lists its own assertions; the run produces a signed acceptance matrix.

| # | Step | Assertions |
|---|---|---|
| 1 | Create tenant, legal entity, branch, users, roles | Tenant isolated; SoD blocks a conflicting role grant |
| 2 | Configure fiscal year, currency, COA, tax framework, approval matrix | Config effective-dated; approval routes by amount |
| 3 | Create customer, supplier, products, price list | Duplicate detection; UoM conversion correct |
| 4 | Raise purchase requisition → approval → PO | Budget check; approval audit trail; PO price validation |
| 5 | Receive goods (GRN) | Stock ledger movement; GR/IR posting; **no** input tax recognised |
| 6 | Record supplier bill; 3-way match | Tolerance enforcement; input tax posted; payable created |
| 7 | AP postings and inventory valuation update | INV-05 and INV-07 = 0 difference |
| 8 | Sales quotation → order | Credit exposure checked; ATP checked |
| 9 | Deliver goods; issue invoice | COGS posted at correct cost; output tax posted; receivable created |
| 10 | Receive customer payment; pay supplier | Open items cleared; FX handling; bank balances updated |
| 11 | Import bank statement; reconcile | Auto-match above threshold; unmatched workflow; reconciliation status |
| 12 | Generate trial balance, P&L, balance sheet, aging | Match golden files; drill-down to source; totals tie |
| 13 | Run period close checklist | All blocking validations; sign-off captured; period locked |
| 14 | Demonstrate rejection, reversal, duplicate prevention, permission denied | Each produces the correct typed error and audit record; no financial effect duplicated |

**Acceptance:** all 14 steps pass, all 20 invariants hold at the end, the reconciliation dashboard shows 0 differences, and the trial balance balances.

## 6. Module acceptance criteria template

A module is `PRODUCTION_READY` only when:

| Criterion | Evidence |
|---|---|
| Functional requirements (FRS IDs) implemented | Traceability table in the module card, tests linked |
| Unit + integration + contract tests exist and pass | CI run with commit SHA |
| Tenant isolation and permissions tested | Isolation suite entries for its endpoints |
| Audit records produced for every mutation | Audit test |
| Accounting impact defined and verified | Posting rule fixtures + invariant run |
| Workflow paths (approve/reject/reverse) work | Workflow tests |
| Reports/exports reconcile to source | Report tests |
| Migration reviewed and reversible | Migration PR with rollback note |
| Error handling, concurrency, idempotency covered | Concurrency/idempotency tests |
| Documentation and release notes updated | Doc diff in PR |
| Known limitations stated | Module card "Limitations" section |

## 7. Performance testing

| Test | Shape | Pass condition |
|---|---|---|
| Posting throughput | 200 VU, 10 min, mixed vouchers | ≥200 vouchers/s, error < 0.1%, p95 ≤ 120 ms |
| Grid at scale | 1M-row ledger, 50 sorted/filtered pages | p95 ≤ 800 ms |
| Statements | 12-period P&L/BS with dimensions | p95 ≤ 1.5 s |
| Trial balance at 100M lines | Seeded partitioned dataset | p95 ≤ 2 s |
| Close run | Full close checklist on 3 years of data | Completes < 10 min, no timeout |
| Import | 100k-row CSV | ≥5,000 rows/min, errors reported per row |
| Soak | 8 hours at 100 VU | No memory growth > 10%, no connection leak |

Performance tests are run on production-shaped data with the same indexes and partitioning. A result produced on a laptop is not evidence.

## 8. Security testing

Automated: cross-tenant suite, permission matrix, object-level authorisation per endpoint, injection (SQL/NoSQL/template), SSRF, file-upload abuse, rate-limit behaviour, JWT tampering, session fixation, IDOR enumeration, export abuse, and AI prompt-injection/data-exfiltration cases.

Manual/contracted: external penetration test before GA and annually; findings with severity ≥ high must be closed before release, with the remediation evidence committed.

## 9. Migration and DR testing

**Migration:** apply the new release to a copy of the previous release's database with production-sized data; measure duration; run the invariant suite; roll back; run the invariant suite again. Both directions must pass.

**DR:** restore from the latest backup into an isolated environment; measure RTO; compare a hash of the trial balance, the AR aging and a document sample against production; record the drill in `evidence/<phase>/dr_drill.md`. A drill that is not recorded did not happen.

## 10. Defect severity and release criteria

| Severity | Definition | Release impact |
|---|---|---|
| S1 | Data loss, ledger imbalance, cross-tenant leak, security breach, unusable core flow | Release blocked; fix immediately |
| S2 | Wrong financial figure, broken major flow, no workaround | Release blocked |
| S3 | Broken minor flow with a workaround | May release with a documented workaround and owner acceptance |
| S4 | Cosmetic, text, minor UX | Release allowed; tracked |

**v1.0 exit:** zero S1/S2 open; every S3 with a workaround documented and owner-accepted; all 20 invariants green; all 14 acceptance steps green.

## 11. Evidence protocol

```
evidence/<phase>/<gate>/
  run.md            command, environment, commit SHA, date, operator
  output.txt        raw console output (not summarised)
  artefacts/        reports, screenshots, load-test JSON, SBOM, scan results
```

Rules: raw output only; no edited excerpts; evidence is append-only; a gate review cites file paths. If evidence is missing, the gate is not passed — regardless of what anyone remembers.

**Phase 0 evidence already committed:** `evidence/phase0/catalogue_validation.txt` and `evidence/phase0/catalogue_tests.txt` (27 tests, all passing).

## 12. Test data

Deterministic seed scripts produce a `trading-co` tenant (products, parties, COA, opening balances) and a `manufacturing-co` tenant for later phases. Personal data is synthetic. Production data is never copied into a test environment without anonymisation, and never into a developer device.

## 13. UAT

The pilot's accountant executes the 14-step journey plus their own month-end on their own documents, in a controlled environment, with an observer recording every friction point and defect. Sign-off is a named person, per step, with comments. UAT defects enter the same severity process; UAT is not "a demo with feedback".
