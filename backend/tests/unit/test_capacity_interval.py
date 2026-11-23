"""The rule the capacity matrix is compared by (epic E47, ADR-0056; closing D-116).

D-116 was filed because the capacity matrix was two runs with no interval, and two decisions (D-112, D-108) rest on
differences that the same document said were not separable. The answer is a rule, and a rule that cannot fail is not a
rule: these tests prove the separation rule bites in both directions, and that the numbers the epic quotes are
computed from the repeats rather than asserted.
"""

from __future__ import annotations

from tools.capacity_interval import Cell, _interval_table, _separated, _verdict_table


def _cell(label: str, p95s: list[float], *, rpss: list[float] | None = None, concurrency: int = 32) -> Cell:
    return Cell(
        label=label,
        config=f"configuration {label}",
        scenario="GET trial balance",
        concurrency=concurrency,
        repeats=[
            {
                "count": 64,
                "p50": p95 * 0.7,
                "p95": p95,
                "p99": p95 * 1.05,
                "rps": (rpss or [5.0] * len(p95s))[index],
                "db_peak": 10,
                "statuses": {"200": 64},
            }
            for index, p95 in enumerate(p95s)
        ],
    )


def test_disjoint_ranges_are_separated() -> None:
    """One configuration is below the other on every repeat: the measurement separated them."""
    faster = _cell("A", [241, 238, 250])
    slower = _cell("E", [293, 288, 301])
    separated, why = _separated(faster, slower, "p95")
    assert separated is True
    assert "A is below E on every repeat" in why


def test_overlapping_ranges_are_not_separated() -> None:
    """The negative control: a difference inside the spread is not a finding."""
    default = _cell("A", [293, 325, 310])
    matched = _cell("B", [325, 300, 318])
    separated, why = _separated(default, matched, "p95")
    assert separated is False
    assert "overlap" in why


def test_a_single_overlapping_repeat_is_enough_to_stop_a_claim() -> None:
    """One repeat inside the other's range is enough: the rule does not average its way to a verdict."""
    default = _cell("A", [293, 288, 301])
    matched = _cell("B", [280, 290, 340])
    separated, _ = _separated(default, matched, "p95")
    assert separated is False


def test_the_median_is_over_the_repeats_and_the_range_is_what_they_spread() -> None:
    cell = _cell("A", [293, 325, 310])
    assert cell.p95 == 310
    assert cell.p95_range == (293, 325)


def test_the_interval_table_shows_each_latency_and_throughput_spread() -> None:
    row = next(line for line in _interval_table([_cell("A", [293, 325, 310])]) if "configuration A" in line)
    assert "217 (205–227)" in row
    assert "310 (293–325)" in row
    assert "326 (308–341)" in row
    assert "5.0 (5.0–5.0)" in row


def test_the_verdict_table_names_both_configurations_and_the_verdict() -> None:
    default = _cell("A", [293, 288, 301])
    matched = _cell("B", [325, 300, 318])
    row = next(line for line in _verdict_table([default, matched]) if "the observed ranges overlap" in line)
    assert "| A | B |" in row
    assert "no** — the observed ranges overlap" in row
