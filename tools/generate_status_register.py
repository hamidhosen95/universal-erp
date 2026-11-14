#!/usr/bin/env python3
"""Generate the module status register from catalogue/modules.json.

Status values are read from the catalogue; at Phase 0 every module is PLANNED.
The register is the ONLY place module implementation status is recorded, and it
must never be edited by hand (see docs/governance/MODULE_STATUS.md).
"""
import json, pathlib
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parents[1]
doc = json.loads((ROOT / "catalogue" / "modules.json").read_text(encoding="utf-8"))
mods, props, packs = doc["modules"], doc["proposed_prerequisites"], doc["industry_packs"]

counts = Counter(m["status"] for m in mods)
out = []
a = out.append
a("# Module Status Register (generated)")
a("")
a("> **GENERATED FILE — do not edit.** Source: `catalogue/modules.json`.")
a("> Regenerate: `python3 tools/generate_status_register.py`.")
a("> Status may only advance with the evidence defined in `docs/qa/TEST_STRATEGY.md` §6.")
a("")
a("## Summary")
a("")
a("| Status | Count |")
a("|---|---:|")
for s in ["PLANNED", "PROTOTYPE", "PARTIAL", "PRODUCTION_READY", "DEPRECATED"]:
    a(f"| {s} | {counts.get(s, 0)} |")
a(f"| **Total** | **{len(mods)}** |")
a("")
a("No module is `PRODUCTION_READY`. Nothing in this product has been built yet.")
a("")
a("## Baseline modules (187)")
a("")
a("| # | ID | Module | Tier | Phase | Pri | Edition | Status |")
a("|---:|---|---|---:|---|---:|---|---|")
for m in mods:
    a(f"| {m['n']} | `{m['id']}` | {m['name']} | {m['tier']} | {m['phase']} | {m['pri']} | {m['edition']} | {m['status']} |")
a("")
a("## Proposed prerequisites (not part of the baseline)")
a("")
a("| ID | Module | Tier | Phase | Status |")
a("|---|---|---:|---|---|")
for p in props:
    a(f"| `{p['id']}` | {p['name']} | {p['tier']} | {p['phase']} | {p['status']} |")
a("")
a("## Industry packs")
a("")
a("| ID | Pack | Phase | Edition | Status |")
a("|---|---|---|---|---|")
for p in packs:
    a(f"| `{p['id']}` | {p['name']} | {p['phase']} | {p['edition']} | {p['status']} |")
a("")

dest = ROOT / "docs" / "generated" / "MODULE_STATUS_REGISTER.md"
dest.write_text("\n".join(out) + "\n", encoding="utf-8")
print(f"wrote {dest}")
