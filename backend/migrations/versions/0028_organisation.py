"""0028 — tenant-owned, effective-dated organisation units (E48 / ADR-0057)."""

from __future__ import annotations

import os

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / "113_organisation.sql"])
    # New system roles receive the catalogue permissions; existing installations converge via the same catalogue.
    from app.platform.identity.backfill import grant_missing_on_connection

    outcome = grant_missing_on_connection(op.get_bind())
    print(f"    0028 role grants: {outcome.describe()}")  # noqa: T201 — migration progress log


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0028 destroys organisation history. Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 "
            "and take a verified backup first."
        )
    conn = op.get_bind()
    conn.exec_driver_sql("DROP TABLE IF EXISTS platform.organisation_unit_version CASCADE")
    conn.exec_driver_sql("DROP TABLE IF EXISTS platform.organisation_unit CASCADE")
    conn.exec_driver_sql(
        "DELETE FROM platform.role_permission WHERE permission_code IN "
        "('platform.organisation.read', 'platform.organisation.manage')"
    )
    conn.exec_driver_sql(
        "DELETE FROM platform.permission WHERE code IN "
        "('platform.organisation.read', 'platform.organisation.manage')"
    )
