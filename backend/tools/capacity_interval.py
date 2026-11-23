"""What the capacity matrix can and cannot say (epic E47, ADR-0056; closing D-116).

The capacity matrix (E35, ADR-0044) is five configurations measured twice, and the programme decided two things on
it: that matching the handler threads to the connections is **not** faster (D-112, closed as refuted), and that the
answer to a saturated pool is **more worker processes, not more connections** (D-108, decided). Two runs is not an
interval. The differences those decisions rest on — 293 → 325 ms and 293 → 241 ms — are 11% and 18%, and E35's own
text says differences under ~20% are not separable on that box. The decisions were therefore made on numbers the
same document declined to promise.

This tool is the answer, and it is deliberately assumption-free:

* a **cell** is *N independent repeats* of the same scenario at the same concurrency, each with fresh clients;
* the cell's number is the **median across repeats**, and the cell's **interval** is the **observed range** of the
  per-repeat numbers — the spread the measurement actually produced;
* two cells are **separated** only when their observed ranges **do not overlap**. Overlapping ranges do not prove
  the two are equal; they mean *this measurement did not separate them*, and a claim that needs them separated is
  not a finding.

The rule is conservative on purpose: it needs no distributional assumption, no bootstrap and no significance test,
and a reader can redo every number from the per-repeat tables in the matrix file.

    python tools/capacity_interval.py --cells cells.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class Cell:
    """One measured cell: a configuration, a scenario, a concurrency, and its repeats."""

    label: str
    config: str
    scenario: str
    concurrency: int
    repeats: list[dict[str, Any]]

    @property
    def key(self) -> tuple[str, int]:
        return (self.scenario, self.concurrency)

    @property
    def name(self) -> str:
        return f"{self.label} ({self.config})" if self.config else self.label

    def values(self, metric: str) -> list[float]:
        return [float(repeat[metric]) for repeat in self.repeats]

    @property
    def p95(self) -> float:
        return statistics.median(self.values("p95"))

    @property
    def p95_range(self) -> tuple[float, float]:
        values = self.values("p95")
        return (min(values), max(values))

    @property
    def p99(self) -> float:
        return statistics.median(self.values("p99"))

    @property
    def p99_range(self) -> tuple[float, float]:
        values = self.values("p99")
        return (min(values), max(values))

    @property
    def rps(self) -> float:
        return statistics.median(self.values("rps"))

    @property
    def rps_range(self) -> tuple[float, float]:
        values = self.values("rps")
        return (min(values), max(values))

    @property
    def db_peak(self) -> int:
        return max(int(repeat.get("db_peak", 0)) for repeat in self.repeats)


def _separated(a: Cell, b: Cell, metric: str) -> tuple[bool, str]:
    """Do the two cells' observed ranges overlap? If they do, this measurement did not separate them."""
    a_values = a.values(metric)
    b_values = b.values(metric)
    a_low, a_high = min(a_values), max(a_values)
    b_low, b_high = min(b_values), max(b_values)
    if a_high < b_low:
        return True, f"{a.label} is below {b.label} on every repeat"
    if b_high < a_low:
        return True, f"{b.label} is below {a.label} on every repeat"
    return False, "the observed ranges overlap"


def _interval_table(cells: Iterable[Cell]) -> list[str]:
    lines = [
        "| configuration | scenario | clients | n | p50 ms (range) | p95 ms (range) | p99 ms (range) | "
        "rps (range) | db conns (peak) |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for cell in cells:
        p50_values = cell.values("p50")
        p50_low, p50_high = min(p50_values), max(p50_values)
        p95_low, p95_high = cell.p95_range
        p99_low, p99_high = cell.p99_range
        rps_low, rps_high = cell.rps_range
        lines.append(
            f"| {cell.name} | {cell.scenario} | {cell.concurrency} | {len(cell.repeats)} | "
            f"{statistics.median(p50_values):.0f} ({p50_low:.0f}–{p50_high:.0f}) | "
            f"{cell.p95:.0f} ({p95_low:.0f}–{p95_high:.0f}) | "
            f"{cell.p99:.0f} ({p99_low:.0f}–{p99_high:.0f}) | "
            f"{cell.rps:.1f} ({rps_low:.1f}–{rps_high:.1f}) | {cell.db_peak} |"
        )
    return lines


def _verdict_table(cells: list[Cell]) -> list[str]:
    lines = [
        "| scenario | clients | A | B | median p95 difference | ranges | separated? |",
        "|---|---:|---|---|---:|---|---|",
    ]
    groups: dict[tuple[str, int], list[Cell]] = {}
    for cell in cells:
        groups.setdefault(cell.key, []).append(cell)
    for (scenario, concurrency), group in groups.items():
        group = sorted(group, key=lambda cell: cell.label)
        for index, left in enumerate(group):
            for right in group[index + 1 :]:
                separated, why = _separated(left, right, "p95")
                difference = right.p95 - left.p95
                share = (difference / left.p95 * 100) if left.p95 else 0.0
                lines.append(
                    f"| {scenario} | {concurrency} | {left.label} | {right.label} | "
                    f"{difference:+.0f} ms ({share:+.0f}%) | "
                    f"{left.p95_range[0]:.0f}–{left.p95_range[1]:.0f} vs "
                    f"{right.p95_range[0]:.0f}–{right.p95_range[1]:.0f} | "
                    f"{'**yes**' if separated else '**no**'} — {why} |"
                )
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cells", required=True, help="the JSON the instrument wrote (a list of cells)")
    parser.add_argument("--title", default="", help="a heading for the report")
    args = parser.parse_args(argv)

    raw = json.loads(Path(args.cells).read_text(encoding="utf-8"))
    cells = [
        Cell(
            label=str(item.get("label", "")),
            config=str(item.get("config", "")),
            scenario=str(item["scenario"]),
            concurrency=int(item["concurrency"]),
            repeats=list(item.get("repeats", [])),
        )
        for item in raw
    ]
    if not cells:
        print("no cells in the file")
        return 1

    print(f"# {args.title}" if args.title else "# The capacity matrix, with its interval")
    print()
    print("## The cells, and the spread each one produced")
    print()
    print("Each statistic is shown as the median across repeats, followed by its observed min–max range.")
    print()
    for line in _interval_table(cells):
        print(line)
    print()
    print("## Which differences this measurement separates")
    print()
    print(
        "Two cells are separated only when their observed ranges do not overlap. Overlapping ranges do not prove the "
        "two configurations are equal — they mean this measurement did not separate them, and a claim that needs them "
        "separated is not a finding."
    )
    print()
    for line in _verdict_table(cells):
        print(line)

    separated = 0
    total = 0
    groups: dict[tuple[str, int], list[Cell]] = {}
    for cell in cells:
        groups.setdefault(cell.key, []).append(cell)
    for group in groups.values():
        group = sorted(group, key=lambda cell: cell.label)
        for index, left in enumerate(group):
            for right in group[index + 1 :]:
                total += 1
                ok, _ = _separated(left, right, "p95")
                separated += 1 if ok else 0
    print()
    print(
        f"RESULT: {separated} of {total} comparisons separated by the observed ranges "
        f"({total - separated} not separated)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
