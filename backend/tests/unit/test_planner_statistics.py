"""What the planner knows, as a value (epic E41, ADR-0050).

The control's verdict is one predicate, and the predicate is the whole argument of the epic: a table is **unmeasured**
when the planner has no column statistics for it *and* it holds enough rows for the plan to matter. Everything else —
statistics that are merely old — is reported and not failed on, because E41 measured that state at a tenth and a
hundredth of the book and found no cost. These tests hold that line where a future reader will find it.
"""

from __future__ import annotations

import datetime

from app.platform.db import statistics
from app.platform.db.statistics import TableStatistics


def _table(**overrides: object) -> TableStatistics:
    fields: dict[str, object] = {
        "table": "fin.journal_entry",
        "live_rows": 600_000,
        "estimated_rows": 600_000.0,
        "modified_since_analyze": 0,
        "last_analyzed": datetime.datetime(2026, 11, 14, 3, 0, tzinfo=datetime.UTC),
    }
    fields.update(overrides)
    return TableStatistics(**fields)  # type: ignore[arg-type]


def test_a_big_table_with_no_statistics_is_unmeasured() -> None:
    unplanned = _table(estimated_rows=-1.0, last_analyzed=None, modified_since_analyze=600_000)

    assert unplanned.analyzed is False
    assert unplanned.unmeasured is True
    assert "never been told" in unplanned.describe()
    assert "600,000 rows" in unplanned.describe()


def test_a_small_table_with_no_statistics_is_not_unmeasured() -> None:
    """A fresh installation's book is a few hundred rows; its first nightly run must not be a page.

    E41 measured the floor rather than picked it: 1,000 entries un-analysed cost 6.4 ms against ~4 ms analysed — the
    same plan, the same work, and no reason to wake anybody up.
    """
    small = _table(live_rows=999, estimated_rows=-1.0, last_analyzed=None)

    assert small.analyzed is False
    assert small.unmeasured is False
    assert small.behind is False


def test_the_floor_is_the_boundary_it_says_it_is() -> None:
    assert _table(live_rows=statistics.UNMEASURED_ROWS, last_analyzed=None).unmeasured is True
    assert _table(live_rows=statistics.UNMEASURED_ROWS - 1, last_analyzed=None).unmeasured is False


def test_a_table_whose_statistics_are_old_is_behind_and_not_unmeasured() -> None:
    """Out-of-date statistics are reported, never failed on: the measurement refused to make them a failure."""
    old = _table(modified_since_analyze=120_000, estimated_rows=60_000.0)

    assert old.analyzed is True
    assert old.unmeasured is False
    assert old.owes_analyze == 50 + int(0.1 * 60_000)
    assert old.behind is True
    assert "modifications since" in old.describe()


def test_a_table_whose_book_has_not_moved_is_neither() -> None:
    quiet = _table(modified_since_analyze=10)

    assert quiet.behind is False
    assert quiet.unmeasured is False
    assert quiet.describe() == ("fin.journal_entry: 600,000 rows, last analysed 2026-11-14T03:00:00+00:00")


def test_the_autovacuum_threshold_is_mirrored_not_invented() -> None:
    """`behind` means what autovacuum's own trigger means, so the two cannot disagree about the same table."""
    assert statistics.AUTOVACUUM_ANALYZE_THRESHOLD == 50
    assert statistics.AUTOVACUUM_ANALYZE_SCALE_FACTOR == 0.1
    # Never analysed: there is no estimate to scale, so the fixed part alone decides.
    assert _table(last_analyzed=None, estimated_rows=-1.0, modified_since_analyze=99).behind is False
