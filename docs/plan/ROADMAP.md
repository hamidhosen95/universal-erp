# UNIVERSAL ERP — Implementation Roadmap, Milestones and Gates

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Draft for approval |
| Horizon | Phase 0 complete → v1.0 (month 15) → full vision (month 44–48) |
| Companion | `BACKLOG.md` (effort), `BUDGET.md` (cost), `../qa/TEST_STRATEGY.md` (gates) |

---

## 1. Delivery doctrine

1. **One vertical slice first.** A Bangladesh trading/distribution/service company must transact end-to-end and close a month before breadth is attempted.
2. **Two-week increments, each potentially shippable.** No phase runs longer than four weeks without a demonstration to a real or proxy user.
3. **Every phase ends with a written gate review** containing evidence, defects, risks and a go/no-go — signed by the owner.
4. **Statutory work waits for professional review.** No filing output is enabled on the strength of internal testing alone.
5. **Breadth is demand-led after v1.0.** Manufacturing, HR, projects and industry packs are sequenced by paying-customer demand, not by catalogue order.

## 2. Timeline

```
Month   1  2  3  4  5  6  7  8  9 10 11 12 13 14 15
        ├──────── P1 Platform ────────┤
              ├────────── P2 Finance core ──────────┤
                          ├─────── P3 P2P / O2C ────────┤
                                        ├── P4 depth + hardening ──┤
        ├─── P0 ─┤  ├────── BD pack + professional review ──────┤
                                         ▲              ▲        ▲
                                    M3 finance      M4 pilot   M5 v1.0
                                    reconciles      UAT        RELEASE
```

| Phase | Window | Effort | Primary outcome |
|---|---|---:|---|
| **P0** Discovery & architecture | complete | — | This documentation set + ADRs (done; awaiting approval) |
| **P1** Platform foundation | M1–M4 (w1–16) | 102 pw | Two tenants isolated; identity, authz, audit, workflow, numbering, master data, document layer |
| **P2** Finance core | M3–M7 (w9–30) | 96 pw | Ledger that balances, posts, closes and reports |
| **P3** Procure-to-pay / order-to-cash | M5–M11 (w21–46) | 108 pw | Full buy and sell cycles with GL impact |
| **P4** Inventory depth + hardening | M8–M14 (w34–58) | 63 pw | Valuation reconciled, performance proven, deployable |
| **BD pack** | M3–M13 (parallel) | 40 pw + review | Verified statutory rules; blocked-until-verified behaviour |
| **QA/UAT/docs/PM** | throughout | 45 pw | Evidence for every gate |
| **v1.0 release** | **M15** | | Commercial release to pilot customers |

## 3. Milestones and gates

### M0 — Phase 0 approval (now)
**Owner decision required.** Approve ADR-0001/0004/0006/0007/0008, the 14 proposed prerequisite modules, the v1.0 scope and budget.
**Gate:** signed `docs/reviews/PHASE0_GATE.md`. No code starts before this.

### M1 — Platform foundation demonstrated (end of P1, month 4)
- Two tenants provisioned with RLS; cross-tenant suite green.
- A user can be created, given a role, and blocked by SoD.
- A master-data document generated from metadata, edited, approved, audited.
- An approval workflow routes by amount and escalates on SLA.
- CI enforces boundaries, contracts and licence policy.
**Gate:** architecture review + isolation evidence + owner demo. **Risk retired:** "can this team actually build the platform they designed?"

### M2 — Accounting invariants proven (mid P2, month 5)
- Voucher posting, reversal, period control, three-currency lines working.
- The 10 mandatory invariants run in CI; an intentional violation fails the build.
**Gate:** invariant evidence bundle. **Risk retired:** the ledger is correct before anything depends on it.

### M3 — Finance core closes a month (end of P2, month 7)
- COA, AP, AR, cash, bank, reconciliation, tax engine, statements.
- A scripted month of transactions produces a trial balance that balances and statements that match accountant-prepared golden files.
- Subledger reconciliation = 0; period close executed with a signed checklist.
**Gate:** accountant sign-off on golden files. **This is the product's credibility milestone.**

### M4 — End-to-end trading business (end of P3, month 11)
- Requisition → PO → GRN → bill → payment → bank reconciliation.
- Lead → quotation → order → delivery → invoice → receipt → dunning.
- Inventory valuation and COGS reconcile to GL.
- Pilot customer's real documents entered in a controlled environment.
**Gate:** pilot UAT matrix signed; no severity-1/2 defects.

### M5 — v1.0 release readiness (month 14–15)
- P4 depth complete, load test within SRS budgets, penetration test closed.
- Cloud and on-premise installed by someone who did not write the software.
- Bangladesh statutory gates closed for every enabled rule; blocked paths demonstrated.
- UAT complete, training delivered, runbooks published.
**Gate:** full release checklist (PRD §12) + owner sign-off.

### Post-v1.0 milestones
| Milestone | Window | Gate |
|---|---|---|
| M6 Manufacturing & quality (P5) | M16–M22 | Plan-to-produce cycle and variance reconcile |
| M7 HR, payroll, assets (P6) | M20–M27 | Independent payroll and depreciation recomputation |
| M8 Projects, contracts, R&D (P7) | M24–M31 | Project P&L reconciles; R&D genealogy traceable |
| M9 Statutory depth + second country (P8–P9) | M28–M34 | New country from configuration alone |
| M10 Industry packs (P10) | M30–M42 | Pack conformance suite + reference customer |
| M11 BI & AI (P11) | M32–M40 | Permission-leakage and AI evaluation |
| M12 SaaS commercialisation (P12) | M36–M43 | Billing/entitlement and offline licence E2E |
| M13 Hardening, HA, hybrid (P13) | M40–M48 | DR drill and failover evidence |

## 4. Staffing plan by phase

| Phase | Engineering | QA | Other | Peak FTE |
|---|---|---|---|---|
| P0 (done) | 1 architect | — | BA, PM | 3 |
| P1 | 5 (lead, 2 senior, 2 mid) | 1 | BA, architect 0.2 | 7 |
| P2 | 6 (+1 senior) | 1.5 | BA, accountant reviewer | 9 |
| P3 | 8 | 2 | BA, DevOps 0.5 | 11 |
| P4 | 8 | 2 | DevOps, pen-tester (contract) | 11 |
| P5–P7 | 12–14 | 3 | DevOps, 2 BA | 18 |
| P8–P13 | 14–18 | 3–4 | DevOps 2, BA 2, support 2 | 24 |

**Non-negotiable roles regardless of size:** an accounting reviewer with authority to reject a milestone, a named statutory reviewer per gate, and a security reviewer before any customer goes live.

## 5. Assumptions that move the dates

| Assumption | If wrong | Effect |
|---|---|---|
| Professional reviews available within 2 weeks of request | Reviews queue | Each week of delay moves the statutory gate, not the code |
| One pilot customer engaged from M3 | No real documents to test | UAT slips, v1.0 becomes v1.0-beta |
| Team staffed to plan | Vacancy | Linear slip (measured, not estimated) |
| No scope added to v1.0 | Any addition | Requires a named trade-off in writing |
| Statutory rules stable during build | Mid-year change | Pack re-review cycle (2–3 weeks) |

## 6. What the owner sees at each gate

A 45-minute demonstration on real (or pilot) data, a one-page evidence summary, a list of known defects with severity, a plain-language statement of what is *not* finished, and a decision request. No gate is passed on a slide deck.

## 7. Stop conditions (when to stop and rethink)

- The finance core cannot pass its invariants after two remediation cycles.
- The pilot customer's real month-end cannot be reproduced in-product after two iterations.
- The statutory review finds systemic errors in the accounting model (not in the rules).
- Cost to complete exceeds the approved envelope by more than 25% without a matching commercial case.

In any of these, work pauses and a written decision is brought to the owner. Sunk cost is not a reason to continue.
