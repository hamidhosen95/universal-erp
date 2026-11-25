"""The E48 ownership preflight is revision-gated and read-only on PostgreSQL."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import DBAPIError

from tools.company_scope_preflight import _assert_schema_revision, _facts, build_report

pytestmark = pytest.mark.integration


def test_preflight_reads_current_schema_in_a_database_enforced_read_only_transaction(
    live_admin_url: str,
    migrated: None,
) -> None:
    engine = create_engine(live_admin_url, future=True)
    try:
        with engine.connect() as conn:
            # The canonical-DDL fixture doesn't create alembic_version. A session-local table supplies
            # the migrated revision marker without changing the shared fixture schema.
            with conn.begin():
                conn.exec_driver_sql(
                    "CREATE TEMP TABLE alembic_version (version_num varchar(32) PRIMARY KEY)"
                )
                conn.exec_driver_sql("INSERT INTO alembic_version VALUES ('0044')")

            with conn.begin():
                conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                _assert_schema_revision(conn)
                assert conn.exec_driver_sql("SHOW transaction_read_only").scalar_one() == "on"
                report = build_report(_facts(conn))
                with pytest.raises(DBAPIError, match="read-only transaction"):
                    with conn.begin_nested():
                        conn.exec_driver_sql("UPDATE platform.tenant SET name = name WHERE false")

            assert report["read_only"] is True
            assert report["schema_requirement"].startswith("numeric Alembic revision 0044")
    finally:
        engine.dispose()
