#!/usr/bin/env python3
"""Validate the UNIVERSAL ERP module catalogue and dependency graph.

Standard-library only, so the check can run in any CI image and in an
air-gapped on-premise build without extra packages.

Checks (errors block; warnings are recorded for the Phase 0 review):

  E001 baseline module count must equal 187
  E002 specification numbers must be exactly 1..187, unique
  E003 module ids must be unique
  E004 every dependency must reference a known module
  E005 a module may not depend on itself
  E006 the dependency graph must be acyclic (a cycle is a defect)
  E007 a module may not depend on a higher tier (upward dependency)
  E008 enumerations must be valid (tier/phase/priority/edition/status)
  E009 the transaction path may not depend on the side/commercial layer
  E010 industry packs must be unique and well formed

  W101 dependency on a proposed prerequisite (documented catalogue gap)
  W102 declared release phase is earlier than a dependency's phase
  W103 duplicate or near-duplicate module names
  W104 edition gap: a lower edition depends on a higher-edition module

Exit code: 0 when there are no errors, 1 otherwise.

Usage:
    python3 tools/validate_catalogue.py [--write-matrix] [--write-report]
                                        [--evidence PATH]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from collections import defaultdict

ROOT = pathlib.Path(__file__).resolve().parents[1]
CATALOGUE = ROOT / "catalogue" / "modules.json"

TIER_ORDER = {"0": 0, "1": 1, "2": 2, "3": 3, "4": 4, "S": 99}
PHASE_ORDER = {f"P{i}": i for i in range(1, 14)}
EDITION_ORDER = {"starter": 0, "pro": 1, "biz": 2, "ent": 3, "all": 0}
PRIORITIES = {1, 2, 3}
STATUSES = {"PLANNED", "PROTOTYPE", "PARTIAL", "PRODUCTION_READY", "DEPRECATED",
           "PROPOSED_AWAITING_OWNER_APPROVAL"}

# stop-words stripped before near-duplicate comparison
STOP = {"management", "system", "engine", "and", "&", "of", "the", "module", "services"}


class Result:
    def __init__(self) -> None:
        self.errors: list[dict] = []
        self.warnings: list[dict] = []

    def error(self, code: str, message: str, **ctx) -> None:
        self.errors.append({"code": code, "message": message, **ctx})

    def warn(self, code: str, message: str, **ctx) -> None:
        self.warnings.append({"code": code, "message": message, **ctx})

    @property
    def ok(self) -> bool:
        return not self.errors


def normalise(name: str) -> str:
    """Content words only: parentheticals and generic stop-words removed."""
    name = re.sub(r"\(.*?\)", " ", name)
    words = re.findall(r"[a-z0-9]+", name.lower())
    return " ".join(w for w in words if w not in STOP)


def find_cycles(adj: dict[str, list[str]]) -> list[list[str]]:
    """Return every elementary cycle found by iterative DFS (each reported once)."""
    WHITE, GREY, BLACK = 0, 1, 2
    colour = {n: WHITE for n in adj}
    stack: list[str] = []
    cycles: list[list[str]] = []
    seen: set[frozenset] = set()

    for start in sorted(adj):
        if colour[start] != WHITE:
            continue
        work: list[tuple[str, int]] = [(start, 0)]
        stack.append(start)
        colour[start] = GREY
        while work:
            node, idx = work[-1]
            children = adj[node]
            if idx < len(children):
                work[-1] = (node, idx + 1)
                child = children[idx]
                if colour.get(child, WHITE) == WHITE:
                    colour[child] = GREY
                    stack.append(child)
                    work.append((child, 0))
                elif colour[child] == GREY:
                    cycle = stack[stack.index(child):] + [child]
                    key = frozenset(cycle)
                    if key not in seen:
                        seen.add(key)
                        cycles.append(cycle)
            else:
                colour[node] = BLACK
                stack.pop()
                work.pop()
    return cycles


def topological_order(modules: list[dict]) -> list[str]:
    indeg = {m["id"]: 0 for m in modules}
    adj: dict[str, list[str]] = defaultdict(list)
    known = set(indeg)
    for m in modules:
        for d in m["deps"]:
            if d in known:
                adj[d].append(m["id"])
                indeg[m["id"]] += 1
    ready = sorted([n for n, c in indeg.items() if c == 0])
    order: list[str] = []
    while ready:
        node = ready.pop(0)
        order.append(node)
        for nxt in sorted(adj[node]):
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(nxt)
                ready.sort()
    return order


def longest_chain(modules: list[dict]) -> tuple[int, list[str]]:
    """Depth of the dependency DAG and one critical path (memoised)."""
    by_id = {m["id"]: m for m in modules}
    memo: dict[str, tuple[int, list[str]]] = {}
    on_stack: set[str] = set()

    def depth(mid: str) -> tuple[int, list[str]]:
        if mid in memo:
            return memo[mid]
        if mid in on_stack:  # cycle: already reported as an error, do not recurse
            return (1, [mid])
        on_stack.add(mid)
        deps = [d for d in by_id.get(mid, {}).get("deps", []) if d in by_id]
        if not deps:
            result = (1, [mid])
        else:
            best = max((depth(d) for d in deps), key=lambda t: t[0])
            result = (best[0] + 1, best[1] + [mid])
        on_stack.discard(mid)
        memo[mid] = result
        return result

    best_all = (0, [])
    for m in modules:
        d = depth(m["id"])
        if d[0] > best_all[0]:
            best_all = d
    return best_all


def validate(doc: dict) -> tuple[Result, dict]:
    res = Result()
    modules = doc["modules"]
    proposed = doc.get("proposed_prerequisites", [])
    packs = doc.get("industry_packs", [])

    by_id = {m["id"]: m for m in modules}
    proposed_ids = {p["id"] for p in proposed}
    pack_ids = {p["id"] for p in packs}

    # ---------------------------------------------------------------- E001
    if len(modules) != 187:
        res.error("E001", f"baseline must contain 187 modules, found {len(modules)}")

    # ---------------------------------------------------------------- E002
    nums = [m["n"] for m in modules]
    if sorted(nums) != list(range(1, 188)):
        missing = sorted(set(range(1, 188)) - set(nums))
        dupes = sorted({n for n in nums if nums.count(n) > 1})
        res.error("E002", f"specification numbers are not 1..187 (missing={missing}, duplicated={dupes})")

    # ---------------------------------------------------------------- E003
    if len(by_id) != len(modules):
        seen = set()
        for m in modules:
            if m["id"] in seen:
                res.error("E003", f"duplicate module id {m['id']}", module=m["id"])
            seen.add(m["id"])

    # ---------------------------------------------------------------- E008
    for m in modules + proposed:
        if str(m["tier"]) not in TIER_ORDER:
            res.error("E008", f"{m['id']}: invalid tier {m['tier']!r}", module=m["id"])
        if m.get("phase") not in PHASE_ORDER:
            res.error("E008", f"{m['id']}: invalid phase {m.get('phase')!r}", module=m["id"])
        if m.get("edition") not in EDITION_ORDER:
            res.error("E008", f"{m['id']}: invalid edition {m.get('edition')!r}", module=m["id"])
        if m.get("pri") is not None and m["pri"] not in PRIORITIES:
            res.error("E008", f"{m['id']}: invalid priority {m.get('pri')!r}", module=m["id"])
        if m.get("status") not in STATUSES:
            res.error("E008", f"{m['id']}: invalid status {m.get('status')!r}", module=m["id"])
        for d in m["deps"]:
            if d == m["id"]:
                res.error("E005", f"{m['id']} depends on itself", module=m["id"])
            elif d in proposed_ids:
                res.warn("W101", f"{m['id']} depends on proposed prerequisite {d} (not in the 187 baseline)",
                         module=m["id"], dep=d)
            elif d not in by_id:
                res.error("E004", f"{m['id']} depends on unknown module {d}", module=m["id"], dep=d)

    if len(pack_ids) != len(packs):
        res.error("E010", "duplicate industry pack ids")

    # ---------------------------------------------------------- E007 / E009
    for m in modules:
        mt = TIER_ORDER[str(m["tier"])]
        for d in m["deps"]:
            dep = by_id.get(d)
            if not dep:
                continue
            dt = TIER_ORDER[str(dep["tier"])]
            if dt == 99 and mt != 99:
                res.error("E009", f"{m['id']} (tier {m['tier']}) depends on side-layer module {d}",
                          module=m["id"], dep=d)
            elif dt > mt and mt != 99:
                res.error("E007", f"{m['id']} (tier {m['tier']}) depends on higher tier {d} (tier {dep['tier']})",
                          module=m["id"], dep=d)

    # ---------------------------------------------------------------- E006
    adj = {m["id"]: [d for d in m["deps"] if d in by_id] for m in modules}
    cycles = find_cycles(adj)
    for c in cycles:
        res.error("E006", "dependency cycle: " + " -> ".join(c), cycle=c)

    # ---------------------------------------------------------------- W102
    for m in modules:
        mp = PHASE_ORDER[m["phase"]]
        for d in m["deps"]:
            dep = by_id.get(d)
            if dep and PHASE_ORDER[dep["phase"]] > mp:
                res.warn("W102", f"{m['id']} scheduled {m['phase']} but depends on {d} scheduled {dep['phase']}",
                         module=m["id"], dep=d)

    # ---------------------------------------------------------------- W104
    for m in modules:
        me = EDITION_ORDER[m["edition"]]
        for d in m["deps"]:
            dep = by_id.get(d)
            if dep and EDITION_ORDER[dep["edition"]] > me:
                res.warn("W104", f"{m['id']} is {m['edition']} but depends on {d} which is {dep['edition']}",
                         module=m["id"], dep=d)

    # ---------------------------------------------------------------- W103
    norm: dict[str, list[str]] = defaultdict(list)
    for m in modules:
        norm[normalise(m["name"])].append(m["id"])
    for key, ids in norm.items():
        if len(ids) > 1:
            res.warn("W103", f"identical normalised name '{key}' shared by {ids}", modules=ids)
    names = {m["id"]: m["name"] for m in modules}
    ids_sorted = [m["id"] for m in modules]
    for i, a in enumerate(ids_sorted):
        for b in ids_sorted[i + 1:]:
            na, nb = normalise(names[a]), normalise(names[b])
            if na == nb:
                continue
            # same content words in a different order is still a duplicate
            if na and nb and set(na.split()) == set(nb.split()):
                res.warn("W103", f"near-duplicate names: {a} '{names[a]}' vs {b} '{names[b]}'", modules=[a, b])

    # ------------------------------------------------------------- statistics
    fan_in: dict[str, int] = defaultdict(int)
    for m in modules:
        for d in m["deps"]:
            if d in by_id:
                fan_in[d] += 1
    depth, critical_path = longest_chain(modules)
    order = topological_order(modules)
    stats = {
        "module_count": len(modules),
        "proposed_count": len(proposed),
        "pack_count": len(packs),
        "dependency_edges": sum(len([d for d in m["deps"] if d in by_id]) for m in modules),
        "edges_to_proposed": sum(len([d for d in m["deps"] if d in proposed_ids]) for m in modules),
        "dag_depth": depth,
        "critical_path": critical_path,
        "cycle_count": len(cycles),
        "topological_order": order,
        "tier_counts": {t: sum(1 for m in modules if str(m["tier"]) == t) for t in ["0", "1", "2", "3", "4", "S"]},
        "phase_counts": {p: sum(1 for m in modules if m["phase"] == p) for p in sorted(PHASE_ORDER, key=PHASE_ORDER.get)},
        "priority_counts": {str(p): sum(1 for m in modules if m["pri"] == p) for p in (1, 2, 3)},
        "domain_counts": {d: sum(1 for m in modules if m["domain"] == d) for d in sorted({m["domain"] for m in modules})},
        "fan_in": dict(sorted(fan_in.items(), key=lambda kv: -kv[1])),
        "roots": sorted(m["id"] for m in modules if not m["deps"]),
        "leaves": sorted(m["id"] for m in modules if fan_in.get(m["id"], 0) == 0),
        "modules_with_proposed_dep": sorted({m["id"] for m in modules if any(d in proposed_ids for d in m["deps"])}),
        "phase1_to_4_modules": [m["id"] for m in modules if PHASE_ORDER[m["phase"]] <= 4],
    }
    return res, stats


def render_console(res: Result, stats: dict) -> str:
    lines = []
    lines.append("UNIVERSAL ERP - module catalogue validation")
    lines.append("=" * 72)
    lines.append(f"baseline modules      : {stats['module_count']}")
    lines.append(f"proposed prerequisites: {stats['proposed_count']}")
    lines.append(f"industry packs        : {stats['pack_count']}")
    lines.append(f"dependency edges      : {stats['dependency_edges']} "
                 f"(+{stats['edges_to_proposed']} to proposed prerequisites)")
    lines.append(f"DAG depth             : {stats['dag_depth']}")
    lines.append(f"cycles                : {stats['cycle_count']}")
    lines.append(f"tier distribution     : {stats['tier_counts']}")
    lines.append(f"phase distribution    : {stats['phase_counts']}")
    lines.append(f"priority distribution : {stats['priority_counts']}")
    lines.append("")
    lines.append(f"ERRORS   : {len(res.errors)}")
    for e in res.errors:
        lines.append(f"  [{e['code']}] {e['message']}")
    lines.append(f"WARNINGS : {len(res.warnings)}")
    for w in res.warnings:
        lines.append(f"  [{w['code']}] {w['message']}")
    lines.append("")
    lines.append(f"critical path ({stats['dag_depth']} modules): " + " -> ".join(stats["critical_path"]))
    lines.append("")
    lines.append("modules with the most dependents:")
    for mid, c in list(stats["fan_in"].items())[:12]:
        lines.append(f"  {mid:<8} {c:>3} dependents")
    lines.append("")
    lines.append("RESULT: " + ("PASS (0 errors)" if res.ok else "FAIL"))
    return "\n".join(lines) + "\n"


def render_matrix(doc: dict, stats: dict) -> str:
    modules = doc["modules"]
    by_id = {m["id"]: m for m in modules}
    proposed = {p["id"]: p for p in doc["proposed_prerequisites"]}
    out: list[str] = []
    add = out.append

    add("# Module Dependency Matrix (generated)")
    add("")
    add("> **GENERATED FILE — do not edit by hand.**")
    add("> Source: `catalogue/modules.json` (built by `catalogue/build_catalogue.py`).")
    add("> Regenerate: `python3 tools/validate_catalogue.py --write-matrix`.")
    add("> Interpretation, findings and sequencing commentary live in")
    add("> `docs/architecture/MODULE_CATALOGUE_VALIDATION.md`.")
    add("")
    add("## 1. Verification summary")
    add("")
    add("| Metric | Value |")
    add("|---|---|")
    add(f"| Baseline functional modules | {stats['module_count']} |")
    add(f"| Proposed prerequisite modules (awaiting owner approval) | {stats['proposed_count']} |")
    add(f"| Industry packs (not counted in the 187) | {stats['pack_count']} |")
    add(f"| Dependency edges (baseline only) | {stats['dependency_edges']} |")
    add(f"| Edges to proposed prerequisites | {stats['edges_to_proposed']} |")
    add(f"| Dependency graph depth | {stats['dag_depth']} |")
    add(f"| Cycles detected | {stats['cycle_count']} |")
    add("")
    add("Tier distribution: " + ", ".join(f"T{k}={v}" for k, v in stats["tier_counts"].items()))
    add("")
    add("Phase distribution: " + ", ".join(f"{k}={v}" for k, v in stats["phase_counts"].items()))
    add("")
    add("## 2. Critical path")
    add("")
    add("The longest chain of modules that must be delivered in order. This path sets the")
    add("minimum possible programme duration regardless of how many people are added.")
    add("")
    add("```")
    for i, mid in enumerate(stats["critical_path"]):
        indent = "  " * i
        add(f"{indent}{mid} {by_id[mid]['name']}")
    add("```")
    add("")
    add("## 3. Full matrix")
    add("")
    add("Tier: 0 platform, 1 master data, 2 core engines, 3 operational, 4 derived, S side layer.")
    add("Priority: 1 = first commercial release, 2 = second release, 3 = demand-led.")
    add("")
    add("| # | ID | Module | Tier | Phase | Pri | Edition | Depends on | Dependents |")
    add("|---:|---|---|---:|---|---:|---|---|---:|")
    for m in modules:
        deps = []
        for d in m["deps"]:
            deps.append(f"`{d}`" + ("*" if d in proposed else ""))
        add(f"| {m['n']} | `{m['id']}` | {m['name']} | {m['tier']} | {m['phase']} | {m['pri']} "
            f"| {m['edition']} | {', '.join(deps) if deps else '—'} | {stats['fan_in'].get(m['id'], 0)} |")
    add("")
    add("`*` = dependency on a **proposed prerequisite** that is not part of the approved 187-module")
    add("baseline (`docs/architecture/MODULE_CATALOGUE_VALIDATION.md`, section 4).")
    add("")
    add("## 4. Most-depended-upon modules (build these first and freeze their APIs)")
    add("")
    add("| Rank | Module | Name | Dependents |")
    add("|---:|---|---|---:|")
    for rank, (mid, c) in enumerate(list(stats["fan_in"].items())[:20], start=1):
        add(f"| {rank} | `{mid}` | {by_id[mid]['name']} | {c} |")
    add("")
    add("## 5. Proposed prerequisites (NOT in the baseline)")
    add("")
    add("| ID | Name | Tier | Phase | Why it is needed |")
    add("|---|---|---:|---|---|")
    for pid, p in proposed.items():
        add(f"| `{pid}` | {p['name']} | {p['tier']} | {p['phase']} | {p['rationale']} |")
    add("")
    add("## 6. Build order for the first commercial release")
    add("")
    add("Modules scheduled in phases P1–P4, in dependency order "
        f"({len(stats['phase1_to_4_modules'])} modules):")
    add("")
    add("```")
    for mid in stats["topological_order"]:
        m = by_id[mid]
        if PHASE_ORDER[m["phase"]] <= 4:
            add(f"{m['phase']}  {mid:<8} {m['name']}")
    add("```")
    add("")
    add("## 7. Industry packs")
    add("")
    add("| ID | Pack | Phase | Min edition |")
    add("|---|---|---|---|")
    for p in doc["industry_packs"]:
        add(f"| `{p['id']}` | {p['name']} | {p['phase']} | {p['edition']} |")
    add("")
    return "\n".join(out) + "\n"


def render_mermaid(doc: dict) -> str:
    """Mermaid dependency graph, grouped by tier (renders on GitHub)."""
    modules = doc["modules"]
    proposed = {p["id"] for p in doc["proposed_prerequisites"]}
    lines = ["# Dependency Graph (generated)", "",
             "> **GENERATED FILE — do not edit by hand.** Rendered by GitHub, VS Code or any Mermaid viewer.",
             "> Node shape: rectangle = delivered module, dashed = proposed prerequisite.",
             ""]
    for tier in ["0", "1", "2", "3", "4", "S"]:
        group = [m for m in modules if str(m["tier"]) == tier]
        if not group:
            continue
        label = {"0": "Tier 0 — Platform", "1": "Tier 1 — Master data", "2": "Tier 2 — Core engines",
                 "3": "Tier 3 — Operational", "4": "Tier 4 — Derived", "S": "Side — commercial"}[tier]
        lines.append(f"## {label}")
        lines.append("")
        lines.append("```mermaid")
        lines.append("graph LR")
        ids = {m["id"] for m in group}
        for m in group:
            safe = m["id"].replace("-", "_")
            lines.append(f'  {safe}["{m["id"]}<br/>{m["name"][:34]}"]')
        for m in group:
            safe = m["id"].replace("-", "_")
            for d in m["deps"]:
                dsafe = d.replace("-", "_")
                if d in proposed:
                    lines.append(f'  {dsafe} -.-> {safe}')
                elif d in ids:
                    lines.append(f"  {dsafe} --> {safe}")
                else:
                    lines.append(f'  {dsafe}(["{d}"]) --> {safe}')
        lines.append("```")
        lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write-matrix", action="store_true", help="regenerate docs/generated/*.md")
    ap.add_argument("--write-report", action="store_true", help="write catalogue/dependency_report.json")
    ap.add_argument("--evidence", metavar="PATH", help="write the console report to PATH")
    ap.add_argument("--catalogue", default=str(CATALOGUE))
    args = ap.parse_args()

    doc = json.loads(pathlib.Path(args.catalogue).read_text(encoding="utf-8"))
    res, stats = validate(doc)

    console = render_console(res, stats)
    sys.stdout.write(console)

    if args.evidence:
        path = pathlib.Path(args.evidence)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(console, encoding="utf-8")

    if args.write_matrix:
        gen = ROOT / "docs" / "generated"
        gen.mkdir(parents=True, exist_ok=True)
        (gen / "MODULE_DEPENDENCY_MATRIX.md").write_text(render_matrix(doc, stats), encoding="utf-8")
        (gen / "DEPENDENCY_GRAPH.md").write_text(render_mermaid(doc), encoding="utf-8")
        print(f"\nwrote {gen / 'MODULE_DEPENDENCY_MATRIX.md'}")
        print(f"wrote {gen / 'DEPENDENCY_GRAPH.md'}")

    if args.write_report:
        path = ROOT / "catalogue" / "dependency_report.json"
        payload = {
            "generated_by": "tools/validate_catalogue.py",
            "catalogue": "catalogue/modules.json",
            "result": "PASS" if res.ok else "FAIL",
            "error_count": len(res.errors),
            "warning_count": len(res.warnings),
            "errors": res.errors,
            "warnings": res.warnings,
            "statistics": {k: v for k, v in stats.items() if k != "topological_order"},
            "topological_order": stats["topological_order"],
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {path}")

    return 0 if res.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
