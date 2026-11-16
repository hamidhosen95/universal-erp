"""Job scheduling (epic E11).

The engine is four nouns and one rule: a **job** a tenant declared, a **run** which is one attempt at
one scheduled instant, a **runner** that claims work and calls a **handler**, and the rule that a job
never has two live runs — enforced by `job_run_active_uniq`, a unique index, not by the runner's care.

Deliveries are **at-least-once** (ADR-0020): a runner that dies between doing the work and recording it
leaves the work to be repeated, so a handler must be safe to run twice. The registry's only entry,
`CONTROL_RECONCILE`, is read-only for exactly that reason.
"""
