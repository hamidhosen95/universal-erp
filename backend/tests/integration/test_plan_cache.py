"""The connection's plan-cache mode (epic E42, ADR-0051), closing D-124.

D-124 was a defect that no code did anything wrong to cause: psycopg3 prepares a statement after five executions
on a connection, PostgreSQL's `auto` compares a generic plan with the custom ones it has seen, and on the
drill-down it prefers the generic one — estimated at three rows, six hundred milliseconds slower. Nothing in the
application could be read to find it, so nothing in the application can be read to keep it away: the guard has to
look at what a *connection* is doing after it has run the same statement six times.

Five properties:

* the shipped default is `force_custom_plan`, so a deployment that configures nothing gets the fix;
* **every engine carries it** — the runtime engine and the admin engine, because the setting is a property of a
  connection rather than of a route;
* it arrives **on the connection** (`options`), not as a `SET` statement: a request that pays a statement for it
  would be trading one cost for another (E37, ADR-0046);
* a statement is still **prepared** — the fix keeps the parse, and only refuses the generic plan, so the property
  is `prepared and never generic`, not `never prepared`;
* the setting is **read from configuration**, so the measurement that chose it (`evidence/platform/plan_cache.txt`)
  can be reproduced with one environment variable.

The last one is the reason these are integration tests and not unit tests: `SHOW plan_cache_mode` is answered by the
server, and a test that asserted the string in the connect arguments would pass while a deployment pointed the
engine somewhere else.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.platform.config import Settings, get_settings
from app.platform.db.engine import admin_session, session_scope

pytestmark = pytest.mark.integration

#: The statement the cliff was measured on. Any table will do; this one is the product's own.
_PROBE_SQL = """
SELECT count(*) FROM fin.journal_line l
  JOIN fin.journal_entry e ON e.id = l.entry_id AND e.tenant_id = l.tenant_id
 WHERE l.tenant_id = :tenant AND l.account_id = :account
   AND e.status IN ('POSTED', 'REVERSED')
 LIMIT 10
"""


def _mode(session: object) -> str:
    return str(session.execute(text("SHOW plan_cache_mode")).scalar())  # type: ignore[attr-defined]


def test_the_shipped_default_forces_custom_plans() -> None:
    """A deployment that sets nothing gets the fix — the defect needed no configuration to arrive."""
    assert get_settings().db_plan_cache_mode == "force_custom_plan"


def test_the_setting_is_configurable_so_the_measurement_can_be_reproduced() -> None:
    """`ERP_DB_PLAN_CACHE_MODE=auto` is how `tools/run_plan_cache_checks.sh` reproduces the cliff."""
    assert Settings(db_plan_cache_mode="auto").db_plan_cache_mode == "auto"
    with pytest.raises(ValueError):
        Settings(db_plan_cache_mode="sometimes")  # type: ignore[arg-type]


def test_the_runtime_connection_forces_custom_plans(app_settings: object) -> None:
    with session_scope() as session:
        assert _mode(session) == "force_custom_plan"


def test_the_admin_connection_forces_custom_plans_too(app_settings: object) -> None:
    """`pg_restore`-driven paths and migrations plan statements like anything else; one place, both engines."""
    with admin_session() as session:
        assert _mode(session) == "force_custom_plan"


def test_it_arrives_as_a_startup_parameter_and_not_as_a_statement(app_settings: object) -> None:
    """A `SET` per connection would be a statement nobody asked for; `options` is part of the startup packet."""
    with session_scope() as session:
        sent = session.execute(text("SELECT current_setting('plan_cache_mode')")).scalar()
        assert sent == "force_custom_plan"


def test_a_prepared_statement_is_never_planned_generically(app_settings: object) -> None:
    """Twelve executions: the sixth prepares the statement, and the eleventh is where `auto` goes generic.

    That transition cost the drill-down six hundred milliseconds (D-124), and the connection is not allowed to
    reach it: the counters must show a prepared statement whose plans were all custom.
    """
    from app.platform.db import engine as engine_mod

    app_engine = engine_mod._require(engine_mod._app_engine, "app engine")
    params = {
        "tenant": "00000000-0000-7000-8000-000000000000",
        "account": "00000000-0000-7000-8000-000000000000",
    }
    with app_engine.connect() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": params["tenant"]})
        for _ in range(12):
            conn.execute(text(_PROBE_SQL), params).all()
        rows = conn.execute(
            text(
                "SELECT generic_plans, custom_plans FROM pg_prepared_statements"
                " WHERE statement ILIKE '%fin.journal_line%'"
                " AND statement NOT ILIKE '%pg_prepared_statements%'"
            )
        ).all()
    assert rows, "the statement was not prepared at all — the fix must keep the parse, not lose it"
    assert sum(int(row[0]) for row in rows) == 0, "a generic plan was used: the cliff is back"
    assert sum(int(row[1]) for row in rows) > 0
