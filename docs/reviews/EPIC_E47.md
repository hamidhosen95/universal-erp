# EPIC E47 — A capacity matrix with its observed range

**Status: delivered and merged** in PR #54 (merge commit `8cb63176ecaf230f442e90080ff6288f58d9d4d7`; all four GitHub CI jobs pass). Decision: `docs/adr/ADR-0056-capacity-ranges-are-not-an-sla.md`. Instrument:
`./tools/run_capacity_checks.sh` and `backend/tools/load_api.py`. Raw evidence:
`evidence/platform/capacity.txt`; computed ranges and verdicts: `evidence/platform/capacity_interval.txt`.
**Closes D-116.** The rule is median plus observed min–max per repeated cell; two cells are called separated only when
their p95 ranges do not overlap.

## 1. What D-116 was

E35's five-configuration capacity matrix had two runs per cell. That was enough to show how the measurement was made,
but not enough to put a range around its numbers. E35, E43 and the deployment guide then used point differences from
that matrix to compare handler limits, pool sizes and worker counts, even though E35 itself cautioned that small
differences were not separable. D-116 asked for repeated observations and an explicit interval before the matrix was
used as an SLA.

The answer is intentionally not a confidence interval. This instrument has not established a sampling distribution or
its assumptions. The range is exactly what was observed: min to max of independent repeat-level measurements.

## 2. The rule

For every configuration/scenario/concurrency cell:

1. Run **N independent repeats**, each with a fresh set of synchronized HTTP clients.
2. Report each repeat as its own raw observation. Report the median across repeats and the observed min–max range for
   **p50, p95, p99 and requests per second**.
3. Compare p95 ranges. Two cells are separated only if their observed ranges do not overlap. If they overlap, the
   result is **not separated** — not equal, not equivalent, and not a finding that one is faster.
4. Do not quote these machine-specific numbers as an SLA or as a promise about another deployment.

This comparison rule is deliberately assumption-free and conservative. It does not claim a probability or infer a
range beyond the repeats that were actually run.

## 3. The measurement

Reproduced with:

```bash
ERP_CAP_ENTRIES=300000 ERP_CAP_REPEATS=7 ./tools/run_capacity_checks.sh
```

Five configurations (A–E), a 2 vCPU machine, PostgreSQL 16.2 and a 300,000-entry book. Each cell has seven repeats.
For the 8-client cells each repeat sends 16 requests; for the 32-client trial-balance cells each repeat sends 64.
There are 15 cells total: trial balance at 8 and 32 clients, plus drill-down at 8 clients, for each configuration.
The API reports its effective limits at startup; the instrument samples `pg_stat_activity` during each repeat.

The complete evidence, including every repeat, configuration read-back, engine version and protocol, is in
`evidence/platform/capacity.txt`. `backend/tools/capacity_interval.py` derives the median/range table and pairwise
verdicts from the same cell JSON; the runner stores the report at `evidence/platform/capacity_interval.txt`.

**Result: 0 of 30 pairwise p95 comparisons separated by observed ranges.** All p50, p95, p99 and throughput medians
are printed with their corresponding repeat ranges in both the aggregate instrument output and the interval report.
The underlying repeat rows remain in the raw evidence. The result does not say the configurations are equal; it says
this measurement did not distinguish their observed p95 ranges.

## 4. What this changes in the record

The two-run E35 numbers remain historical raw observations, but are no longer a performance finding, an SLA or proof
that one configuration beats another. E47's repeated p95 ranges overlap for every pair. Therefore:

- E35's conclusion that reducing handlers refuted D-112 by making the p95 worse is not supported by the repeated
  comparison. D-112's performance hypothesis is **unresolved**, not refuted by this evidence.
- The E35 comparisons do not establish that a wider pool is equivalent to a narrower one or that another worker
  improves latency. D-108's chosen pool/worker defaults are retained as provisional operating policy, not as a measured
  performance ranking.
- ADR-0052's connection-budget arithmetic and startup refusal are independent of this latency comparison and remain
  in force. The live `/health/capacity` read-back and `PLATFORM-BUSY` signal remain the operator feedback.
- A future comparison that needs a performance conclusion must retain its repeats and produce non-overlapping observed
  ranges under ADR-0056 before calling one configuration faster. If the observed ranges overlap, the honest result is
  that the experiment did not separate them.

Deployment guidance in `docs/architecture/DEPLOYMENT.md` has been corrected accordingly: budget connections, verify
the settings actually reached the process, and size from the deployment's own workload rather than extrapolating the
matrix.

## 5. Defects

| ID | Defect | Status |
|---|---|---|
| **D-116** | (E35) The capacity matrix used two runs per cell, without an interval; point differences were liable to be read as performance findings or an SLA. | **Closed.** Every cell now has seven independent repeats; p50, p95, p99 and throughput are reported as median plus observed range, every repeat is retained, and the non-overlap rule yields 0 of 30 separated p95 comparisons in the recorded sweep. The evidence is explicitly not a confidence interval or an SLA |
| **D-112** | (E33/E35) Whether handler count causes a performance difference at the tested load. | **Unresolved by E47.** E35's two-run refutation is not a finding under ADR-0056; the repeated p95 ranges overlap. No latency ranking is claimed |

No application route, permission, schema, migration or runtime default changed. The change is to the measurement,
interpretation and deployment record. Focused guard: `backend/tests/unit/test_capacity_interval.py` (6 tests).
