# UNIVERSAL ERP — Budget, Cost Model and Timeline

| Field | Value |
|---|---|
| Version | 1.0 (Phase 0) · 14 November 2026 |
| Status | Draft for owner approval |
| Currency | USD |
| Basis | Explicit assumptions, stated below; every number is traceable to an estimate in `BACKLOG.md` |
| Confidence | ±30% for v1.0 (scope is defined); ±50% for the full 187-module vision (scope is not yet designed) |

> **What this is.** A defensible cost model, not a quotation. It exists so the owner can decide whether to fund the programme, in what shape, and what stops if funding stops. It will be re-baselined at each phase gate against actuals.

---

## 1. The three numbers that matter

| Question | Answer | Confidence |
|---|---|---|
| **What does v1.0 cost from here?** | **≈ $580,000** over **14 months** | ±30% |
| **What does the full 187-module vision cost?** | **≈ $2.73M** over **~44–48 months** | ±50% |
| **What is the break-even customer count at v1.0 pricing?** | **≈ 90–140 paying tenants** (depending on edition mix) | ±40% |

Phase 0 (this documentation set) is complete at effectively zero incremental cost beyond the time spent.

## 2. Assumptions

| # | Assumption | Value used | Confidence |
|---|---|---|---|
| A1 | Engineering market | Bangladesh-based team with a fractional international architect | Medium |
| A2 | Blended fully-loaded engineering cost | see roster (§3) | Medium |
| A3 | AI coding-agent seats | $250/engineer/month | Medium |
| A4 | Productivity uplift from agents | **already assumed inside the estimates** (estimates are agent-assisted, not human-only) | Low — validated at M1 |
| A5 | Effort to v1.0 | 454 person-weeks | ±30% |
| A6 | Effort to full vision | +1,110 person-weeks | ±50% |
| A7 | Calendar to v1.0 | 14 months (dependency-constrained, not staff-constrained) | ±3 months |
| A8 | Statutory professional review | $25,000 for v1.0 (7 gates × 2 rounds) | Medium |
| A9 | Cloud/infrastructure during build | $1,500/month (dev + staging) | High |
| A10 | Contingency | 18% | — |

**A4 is the most important assumption in this document.** The AI-agent delivery model is the reason a 454-person-week v1.0 is plausible for a small team. It is also unproven in this codebase. It is validated explicitly at milestone M1; if the uplift is not real, effort to v1.0 rises ~35% and the calendar extends by 4–5 months. **This is the single largest financial risk in the plan** (see `RISKS.md` R-03).

## 3. Team roster and monthly cost (recommended scenario)

| Role | FTE | $/month | $/month total |
|---|---:|---:|---:|
| Engineering lead / architect (local) | 1.0 | 3,200 | 3,200 |
| Fractional enterprise architect (international) | 0.4 | 7,000 | 2,800 |
| Senior engineer | 3.0 | 2,400 | 7,200 |
| Mid-level engineer | 4.0 | 1,500 | 6,000 |
| Junior engineer | 2.0 | 900 | 1,800 |
| QA lead | 1.0 | 2,200 | 2,200 |
| QA engineer | 1.0 | 1,100 | 1,100 |
| DevOps / SRE | 0.5 | 2,600 | 1,300 |
| Product analyst / BA | 1.0 | 1,600 | 1,600 |
| AI coding-agent seats (9 engineering seats) | — | 250 | 2,250 |
| **Total** | **13.9 FTE** | | **$29,450/month** |

## 4. v1.0 cost build-up

| Line | Basis | Amount |
|---|---|---:|
| Labour | $29,450 × 14 months | $412,300 |
| Cloud, infrastructure, tooling (build phase) | $1,500 × 14 | $21,000 |
| Third-party services (email/SMS/CI/observability) | $600 × 14 | $8,400 |
| Statutory professional review (BD pack, 7 gates × 2 rounds) | 84 professional days | $25,000 |
| Legal & licence review | ADR-0001/0007 opinion, ToS, privacy | $8,000 |
| External penetration test (pre-release) | 1 engagement | $12,000 |
| Design/branding (UI kit, document templates) | one-off | $5,000 |
| **Subtotal** | | **$491,700** |
| Contingency 18% | | $88,506 |
| **Total to v1.0** | | **≈ $580,200** |
| Implied cost per person-week | $580,200 ÷ 454 pw | ≈ $1,278 |
| Implied cost per delivered module (70 modules incl. platform) | | ≈ $8,300 |

## 5. Post-v1.0 programme cost

| Line | Basis | Amount |
|---|---|---:|
| Labour (P5–P13) | ~$52,000/month average (team ramps to 18–24 FTE) × 30 months | $1,560,000 |
| Cloud, infrastructure, tooling | $4,000 × 30 | $120,000 |
| Third-party services | $1,000 × 30 | $30,000 |
| Statutory/pack reviews (BD updates + 2 new countries + 20 industry packs) | | $60,000 |
| Penetration tests (3 further engagements) | | $36,000 |
| Support tooling, hardware, licences | | $20,000 |
| **Subtotal** | | **$1,826,000** |
| Contingency 18% | | $328,680 |
| **Total post-v1.0** | | **≈ $2,154,700** |
| **Programme total (Phase 0 → full vision)** | | **≈ $2,734,900** |

## 6. Scenarios

| | **A — Lean** | **B — Recommended** | **C — Accelerated** |
|---|---|---|---|
| Peak FTE | 6 | 14 | 22 |
| Monthly burn | ~$11,000 | ~$29,450 | ~$48,000 |
| v1.0 at | **month 26** | **month 15** | **month 10–11** |
| v1.0 cost | ≈ $450,000 | ≈ $580,000 | ≈ $684,000 |
| Full vision cost | ≈ $1.20M | ≈ $2.73M | ≈ $3.4M |
| Full vision at | month 60+ | month 44–48 | month 30–34 |
| Main risk | Runway and relevance: competitors move, pilot customer waits 2 years | Balanced | Coordination cost; more parallel workstreams than the architecture has stable seams for; higher rework |
| When to choose | Cash-constrained; a slower, narrower product is acceptable | **Default recommendation** | A funded competitor threat and a proven team |

**Recommendation: Scenario B.** Scenario A delays the only thing that de-risks this product — a real customer reconciling real books. Scenario C spends 18% more to save 4 months while raising coordination risk on a codebase that does not yet exist; it becomes sensible only after v1.0, when the module seams have been proven.

## 7. Recurring operating cost after general availability

| Item | Monthly (at 100 tenants) | Note |
|---|---:|---|
| Cloud infrastructure | $3,000–$6,000 | Dominated by database size and report compute |
| Support (2 staff) | $3,400 | Scales with tenant count, not linearly |
| Pack maintenance (statutory updates) | $1,500 | Professional review time, recurring and unavoidable |
| Security, monitoring, tooling | $900 | |
| **Total** | **≈ $9,000–12,000/month** | ≈ $110k–145k/year |

Adding: engineering sustainment (2 engineers) ≈ $5,000/month. **Total run-rate ≈ $15,000–17,000/month ≈ $190k/year.**

## 8. Unit economics (assumptions requiring owner validation)

| Edition | Indicative price/month | Assumed gross margin |
|---|---:|---:|
| Starter | $29 | 80% |
| Professional | $119 | 82% |
| Business | $399 | 80% |
| Enterprise | $1,500+ | 65% (support-heavy) |

At a mix of 70% Starter / 20% Professional / 10% Business, average revenue per tenant ≈ $76/month → **≈ 105 tenants to cover the $8,000/month opex**; ≈ 210 to also cover two sustainment engineers. These are *assumptions to be tested with real price research*, not recommendations. Pricing is an owner decision and is scheduled for P12 with a competitive study.

## 9. Cost of delay

Each month of delay after month 15 costs ≈ $29,500 in burn plus the deferred revenue of the pilot pipeline. **But** releasing a finance product with a reconciliation defect costs far more: trust, churn and possible statutory liability. The budget therefore protects the QA and review lines (§4) explicitly; they are not discretionary.

## 10. What the owner's money buys, phase by phase

| Spend | What becomes true |
|---|---|
| First $120k (months 1–4) | A platform you can show: tenants, roles, approvals, audit, master data |
| Next $150k (months 5–9) | A ledger that balances and a month that closes — the credibility milestone |
| Next $180k (months 8–12) | A trading business running end-to-end: buy, sell, stock, bank, tax |
| Final $130k (months 12–15) | Release readiness: performance, security, deployment, statutory gates, training |

## 11. Governance of spend

- Monthly cost report against this model; variance > 10% explained in `PROJECT_MEMORY.md`.
- Any epic re-estimate above +25% triggers an owner decision (§`BACKLOG.md` §7).
- No paid service is enabled without owner approval (approval gate list in `03_ROADMAP_GOVERNANCE_ACCEPTANCE.md` §11).
- Professional review and penetration testing are *contractual obligations*, not optional line items.
