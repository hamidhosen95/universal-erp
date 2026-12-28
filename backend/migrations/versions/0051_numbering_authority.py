"""0051 — secure E49.1 number-sequence declaration and correct nullable scope keys."""

from __future__ import annotations

import os

from alembic import op
from sqlalchemy import text

from app.platform.db.migrate import SQL_DIR, apply_sql_files

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    apply_sql_files(conn, [SQL_DIR / "1286_numbering_authority.sql"])
    conn.execute(
        text(
            """
            INSERT INTO platform.role_permission (tenant_id, role_id, permission_code)
            SELECT r.tenant_id, r.id, 'finance.numbering.manage'
              FROM platform.role r
             WHERE r.is_system AND r.code IN ('OWNER', 'ADMIN')
            ON CONFLICT (role_id, permission_code) DO NOTHING
            """
        )
    )


def downgrade() -> None:
    if os.environ.get("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE") != "1":
        raise RuntimeError(
            "Downgrade 0051 removes number-sequence management controls. "
            "Set ERP_ALLOW_DESTRUCTIVE_DOWNGRADE=1 only after review."
        )
    conn = op.get_bind()
    if conn.exec_driver_sql("SELECT EXISTS (SELECT 1 FROM fin.numbering_sequence)").scalar_one():
        raise RuntimeError("Cannot downgrade 0051 while a number-sequence declaration exists.")

    # Restore the pre-0051 trigger/grant behavior while retaining the corrected nullable-scope key.
    apply_sql_files(conn, [SQL_DIR / "1285_numbering.sql"])
    conn.exec_driver_sql(
        "GRANT EXECUTE ON FUNCTION fin.allocate_document_number(uuid, uuid, text, uuid) TO PUBLIC"
    )
    conn.exec_driver_sql(
        "DROP FUNCTION IF EXISTS fin.update_document_number_shape(uuid, uuid, text, text, smallint, integer)"
    )
    conn.exec_driver_sql(
        "DELETE FROM platform.role_permission WHERE permission_code = 'finance.numbering.manage'"
    )
    conn.exec_driver_sql("DELETE FROM platform.permission WHERE code = 'finance.numbering.manage'")
