"""What the planner knows about a table (epic E41, ADR-0050).

A report's cost is not a property of its SQL alone: the planner chooses the plan from statistics about the book, and
statistics are gathered by `ANALYZE` — which nothing in this product runs. `pg_dump` does not carry them either, so a
restored copy of a book starts with none, and a copy nobody writes to never has any gathered. E41 measured what that
costs: on 600,000 entries / 1,200,000 lines the same drill-down took **1,132 ms** with no statistics against **33.7 ms**
with them — 30–36× across three runs — because with no statistics the planner believes `fin.journal_entry` holds one
row and drives the join from the wrong side.

This module is the fact, not the fix: four questions about a set of tables — how many rows are in them, what the
planner thinks is in them, when they were last analysed, and how far the book has moved since. The control
(`platform.jobs.handlers.ledger_stats_check`) reports it and fails the run; **repairing it is `ANALYZE`**, an operator's
act, and nothing here runs it.

**Why the question is asked of `pg_stat_user_tables` and not of `pg_stats`.** The honest witness would be "does the
planner hold column statistics", and `pg_stats` answers it — but only to a role RLS does not apply to. Its definition
ends `AND (c.relrowsecurity = false OR NOT row_security_active(c.oid))`, and every table here has RLS on, so as
`app_rw` the view returns **zero rows for the book whether or not statistics exist** (E41 measured 0 as the runtime
role against 21 as the superuser on the same table; `SET row_security = off` does not change it, and `pg_statistic`
itself is closed to roles outside `pg_read_all_stats`). A control that read `pg_stats` as the runtime role would fail
every run for ever; one that read it as the provisioning role would put a `BYPASSRLS` session inside a tenant job to
answer a question that a public catalog already answers.

So the fact is taken from the public counters: `last_analyze`/`last_autoanalyze` say whether the planner was ever told
about the table, and `pg_class.reltuples` says what it was told. The one state this reads as *absent* when it is not
is a `pg_stat_reset()` — which clears the timestamps and leaves the statistics — and that is an operator announcing
that they no longer want to be told; the repair it would prompt is one `ANALYZE`, which is harmless.

Two predicates, and they are deliberately not the same:

* `TableStatistics.unmeasured` is the one that **fails a run**. It means the planner has never been told about a table
  that is large enough for the plan to matter, which is measured to be a 30–36× regression. The floor
  (`UNMEASURED_ROWS`) exists because a fresh installation's book is a few hundred rows and costs the same either way —
  E41 measured 1,000 entries un-analysed at 6.4 ms against ~4 ms analysed — and a control that pages on the first
  night of every installation is a control that gets switched off.
* `TableStatistics.behind` is the one that is **reported and not failed on**. It is autovacuum's own trigger for
  `ANALYZE` (`n_mod_since_analyze` past 50 + 10% of the table), so it says the book has moved since the statistics were
  taken. E41 measured that state twice and found **no cost**: a book grown tenfold with statistics still describing the
  tenth measured **107.3 ms against 103.8 ms** analysed in the same run, and explicit 10× and 100× under-count probes
  measured 40.4 ms and 38.4 ms against 59.5 ms analysed. The planner does not need the count to be right, it needs to
  have one. Failing a run on `behind`
  would have been a guess that the measurement refused.
"""

from __future__ import annotations

import datetime
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session

#: Below this many rows, a table without statistics costs what a table with them costs. A fresh installation holds a
#: few hundred entries, and its first nightly run must not be a page.
UNMEASURED_ROWS = 10_000

#: autovacuum's own `ANALYZE` trigger — `autovacuum_analyze_threshold` and `autovacuum_analyze_scale_factor`'s
#: defaults — mirrored so that "the book has moved since the statistics were taken" means here what it means there.
AUTOVACUUM_ANALYZE_THRESHOLD = 50
AUTOVACUUM_ANALYZE_SCALE_FACTOR = 0.1

_STATISTICS_SQL = """
SELECT c.oid::regclass::text                        AS table_name,
       coalesce(s.n_live_tup, 0)                    AS live_rows,
       coalesce(c.reltuples, -1)                    AS estimated_rows,
       coalesce(s.n_mod_since_analyze, 0)           AS modified_since_analyze,
       greatest(s.last_analyze, s.last_autoanalyze) AS last_analyzed
  FROM unnest(cast(:tables AS text[])) AS requested(name)
  JOIN pg_class c ON c.oid = to_regclass(requested.name)
  LEFT JOIN pg_stat_user_tables s ON s.relid = c.oid
 ORDER BY requested.name
"""


@dataclass(frozen=True)
class TableStatistics:
    """One table, as the planner currently sees it."""

    table: str
    #: Rows the statistics collector counts (`pg_stat_user_tables.n_live_tup`), not a `count(*)`.
    live_rows: int
    #: Rows the planner believes are there (`pg_class.reltuples`); `-1` means no estimate has ever been taken.
    estimated_rows: float
    modified_since_analyze: int
    #: The last time the planner was told about this table, by hand or by autovacuum. `None` means never.
    last_analyzed: datetime.datetime | None

    @property
    def analyzed(self) -> bool:
        """Has the planner ever been told what is in this table?"""
        return self.last_analyzed is not None

    @property
    def unmeasured(self) -> bool:
        """Large enough for the plan to matter, and the planner has nothing to plan it with."""
        return not self.analyzed and self.live_rows >= UNMEASURED_ROWS

    @property
    def owes_analyze(self) -> int:
        """How many modifications autovacuum's own threshold allows before the statistics are considered behind."""
        return AUTOVACUUM_ANALYZE_THRESHOLD + int(
            AUTOVACUUM_ANALYZE_SCALE_FACTOR * max(self.estimated_rows, 0)
        )

    @property
    def behind(self) -> bool:
        """Has the book moved past the point where autovacuum would have analysed it? Reported, never failed on."""
        return self.analyzed and self.modified_since_analyze > self.owes_analyze

    def describe(self) -> str:
        """One sentence an operator can act on, with every number that decided it."""
        if self.unmeasured:
            return (
                f"{self.table}: {self.live_rows:,} rows and the planner has never been told about it — it plans the "
                f"table as if it held one row"
            )
        if self.behind:
            assert self.last_analyzed is not None  # `behind` implies analysed
            return (
                f"{self.table}: {self.live_rows:,} rows, statistics taken "
                f"{self.last_analyzed.isoformat()}, {self.modified_since_analyze:,} modifications since "
                f"(autovacuum allows {self.owes_analyze:,})"
            )
        when = "never" if self.last_analyzed is None else self.last_analyzed.isoformat()
        return f"{self.table}: {self.live_rows:,} rows, last analysed {when}"


def table_statistics(session: Session, tables: Sequence[str]) -> list[TableStatistics]:
    """The planner's view of `tables`, in the order they were asked for.

    Raises `LookupError` when a named table does not exist: a control that cannot find the book it was told to watch
    must fail rather than report on a shorter list. (`to_regclass` returns NULL for a name it cannot resolve, and the
    join then drops it — which is how a check quietly examines two tables and says everything is fine.)
    """
    if not tables:
        return []
    rows = session.execute(text(_STATISTICS_SQL), {"tables": list(tables)}).all()
    found = [
        TableStatistics(
            table=str(table_name),
            live_rows=int(live_rows or 0),
            estimated_rows=float(estimated_rows),
            modified_since_analyze=int(modified_since_analyze or 0),
            last_analyzed=last_analyzed,
        )
        for table_name, live_rows, estimated_rows, modified_since_analyze, last_analyzed in rows
    ]
    missing = [name for name in tables if name not in {row.table for row in found}]
    if missing:
        raise LookupError(f"no such table: {', '.join(missing)}")
    return found


__all__ = [
    "AUTOVACUUM_ANALYZE_SCALE_FACTOR",
    "AUTOVACUUM_ANALYZE_THRESHOLD",
    "UNMEASURED_ROWS",
    "TableStatistics",
    "table_statistics",
]
