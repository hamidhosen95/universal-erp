# ADR-0056 — Capacity ranges are not an SLA

| Field | Value |
|---|---|
| Status | ACCEPTED |
| Date | 14 November 2026 |
| Related | ADR-0044 (capacity sizing), ADR-0052 (connection budget and in-process gauge), `docs/reviews/EPIC_E47.md` (D-116) |

## Context

E35's capacity matrix compared five configurations in two runs. Each run was useful for showing the instrument and the
shape of the queues, but two points per cell supplied no interval. The report also said that differences under about
20% were not separable on that machine, while subsequent prose treated differences from the same matrix as findings
and used them to recommend worker counts. D-116 records that mismatch.

A number without its variability invites a reader to treat a sample as a guarantee. A latency measured on one machine,
with one database and one book is not a service-level objective, and a median difference is not evidence that one
configuration is better if the repeats themselves spread across both values.

## Decision

1. **A cell is repeated, not rerun as one aggregate.** Each cell consists of N independent repeats. Every repeat uses
   fresh HTTP clients synchronized at the start; the JSON and the human-readable evidence retain each repeat.
2. **Report the median and observed range for every latency and throughput statistic.** The p50, p95, p99 and requests
   per second are summarized across repeats by their median, with the minimum and maximum per-repeat value shown beside
   each median. The per-repeat table remains the raw record. Counts and configured concurrency are exact protocol
   values, not estimates.
3. **Use a deliberately conservative comparison rule.** For p95, two configurations are called separated only when
   their observed ranges do not overlap. An overlap does not establish equality; it means this measurement did not
   separate them. A comparison within overlapping ranges is not a finding.
4. **Do not call the observed range a confidence interval.** It is the min–max spread of these observed repeats. It
   makes no claim about unobserved runs, a population distribution, confidence, or future production performance.
5. **The matrix is not an SLA or a production capacity promise.** It is a reproducible, machine-specific experiment.
   Operators must set service objectives from their own workload and deployment evidence and inspect the live
   `/health/capacity` gauges and `PLATFORM-BUSY` rate when changing configuration.
6. **Do not retain earlier comparative performance claims as demonstrated findings where this rule does not separate
   them.** ADR-0044's qualitative operating choices may remain as provisional defaults, but E35's two-run latency
   differences do not prove their performance advantage. In particular, the repeated E47 sweep did not separate any of
   its 30 p95 pairwise comparisons. The 40-versus-10 handler hypothesis (D-112) and worker/pool performance ranking
   are unresolved by this measurement; new evidence must separate observed ranges before claiming one is faster.
   The hard connection-budget arithmetic in ADR-0052 is independent and remains in force.

## Evidence and reproduction

The runner is `./tools/run_capacity_checks.sh`. The full 300,000-entry, seven-repeat experiment is reproduced with:

```bash
ERP_CAP_ENTRIES=300000 ERP_CAP_REPEATS=7 ./tools/run_capacity_checks.sh
```

`evidence/platform/capacity.txt` contains the protocol, configuration read-backs, and every per-repeat result.
`evidence/platform/capacity_interval.txt` contains the medians, observed ranges and pairwise p95 verdicts. The recorded
run produced **0 separated comparisons out of 30**. This is not evidence that all configurations perform equally; it
is evidence that this sweep did not distinguish their p95 ranges.

## Consequences

- The load instrument reports median-plus-range for p50, p95, p99 and throughput, and its output is machine-readable
  for the interval analyzer.
- Capacity guidance no longer publishes the old two-run point estimates as a performance ranking or SLA.
- Earlier D-112 and comparative D-108 performance conclusions are qualified: the repeated measurement does not
  separate the ranges. Connection budgeting and live process reporting remain actionable independently of latency.
- A future capacity comparison must retain repeat-level evidence and apply this rule before it is used to support a
  performance claim. Increasing repeat count alone does not transform a min–max range into a confidence interval.

## Alternatives

- **Keep two runs and quote the medians.** Rejected: it hides the spread and was the defect D-116 identified.
- **Use a parametric confidence interval or significance test.** Rejected for this decision: it would add distributional
  and sampling assumptions not established by the current instrument or protocol.
- **Treat overlap as proof that configurations are equal.** Rejected: overlap means inconclusive, not equivalent.
- **Publish the observed range as an SLA.** Rejected: this single-machine experiment says nothing about a contractual
  target or future deployment conditions.
