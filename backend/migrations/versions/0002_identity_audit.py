"""0002 — identity, roles, permissions and the audit trail (epic E02)

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-14
"""

from __future__ import annotations

from alembic import op

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

FILES = [
    "20_platform_identity.sql",
    "30_platform_audit.sql",
    "40_seed_permissions.sql",
]


def upgrade() -> None:
    apply_sql_files(op.get_bind(), [SQL_DIR / name for name in FILES])


def downgrade() -> None:
    """Refused by default: this revision creates the audit trail and identity records.

    There is no data-preserving downgrade for an append-only audit log, so the only
    supported path is forward. Dropping it requires an explicit operator opt-in and a
    verified backup.
    """
    import os

    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0002 destroys identity records and the audit trail. Set "
            "ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 and take a verified backup first."
        )
    conn = op.get_bind()
    for table in (
        "user_role",
        "role_permission",
        "refresh_token",
        "app_user",
        "role",
        "audit_event",
    ):
        conn.exec_driver_sql(f"DROP TABLE IF EXISTS platform.{table} CASCADE")
