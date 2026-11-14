# Module Status Governance

| Field | Value |
|---|---|
| Version | 1.0 · 14 November 2026 |
| Register | `docs/generated/MODULE_STATUS_REGISTER.md` (generated — do not edit) |
| Source of truth | `catalogue/modules.json` (`status` field per module) |

## Rule

Implementation status is recorded in exactly one place: the `status` field of the module catalogue, rendered into the generated register. It is **never** inferred from a document, a demo, a commit message or a roadmap.

| State | Means | Requires |
|---|---|---|
| `PLANNED` | Specified, not started | — |
| `PROTOTYPE` | Throwaway exploration; **not** deployable, no data guarantees | A linked spike note |
| `PARTIAL` | Some behaviours implemented and tested; known gaps listed | Module card with a "Limitations" section |
| `PRODUCTION_READY` | All acceptance criteria in `docs/qa/TEST_STRATEGY.md` §6 met | Evidence bundle + gate sign-off |
| `DEPRECATED` | Superseded; retained for traceability | Replacement module ID |

## Current position (Phase 0)

**All 187 modules are `PLANNED`. Zero modules are `PRODUCTION_READY`.** No application code exists. This document set is a design, and is described as such everywhere it appears.

## How status advances

1. Engineer/agent opens a PR that changes `status` in `catalogue/modules.json` **and** links the evidence.
2. CI regenerates the register (`tools/generate_status_register.py`) and fails if the register is stale.
3. QA Lead approves the status change; for `PRODUCTION_READY` the phase gate sign-off is also required.
4. The register diff is included in the release notes, so a customer can see exactly what changed.

## Anti-patterns explicitly forbidden

- Marking a module `PRODUCTION_READY` because the screens work.
- Marking `PARTIAL` without listing what is missing.
- Publishing a capability in marketing that is not `PRODUCTION_READY` in the register.
- Regenerating the register by hand.
