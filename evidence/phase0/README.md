# Phase 0 Evidence

Raw output only. Do not edit these files by hand — regenerate with `tools/run_phase0_checks.sh`.

| File | Produced by | What it proves |
|---|---|---|
| `catalogue_validation.txt` | `tools/validate_catalogue.py` | The 187-module catalogue is complete (spec numbers 1–187, unique IDs), acyclic, tier-consistent, free of side-layer leakage, and free of scheduling contradictions. Includes the 69 warnings, which are the documented findings. |
| `catalogue_tests.txt` | `python3 -m unittest discover -s tools/tests -v` | 27 tests: 16 invariants on the real catalogue, 11 negative tests proving the validator detects cycles, duplicates, unknown/self/upward/side-layer dependencies, invalid enums, scheduling and naming defects. |

## Reproduce

```bash
tools/run_phase0_checks.sh
```

Environment of record: Python 3.11.2, standard library only (no third-party test dependencies), Linux x86-64.
Output is deterministic; `DeterminismTests.test_committed_catalogue_matches_generator` fails if
`catalogue/modules.json` drifts from `catalogue/build_catalogue.py`.

## What this evidence does *not* prove

That the modules are well specified at feature level, that the estimates are right, or that any
requirement is implemented. Nothing is implemented. Module status: 187 of 187 `PLANNED`
(`docs/generated/MODULE_STATUS_REGISTER.md`).
