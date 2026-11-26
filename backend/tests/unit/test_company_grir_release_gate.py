from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.platform.errors import AppError, ErrorCode
from app.procurement import grir
from tests.conftest import principal

BACKEND = Path(__file__).resolve().parents[2]


def test_company_grir_restore_refuses_before_recording_a_release(monkeypatch: pytest.MonkeyPatch) -> None:
    company_id = uuid.uuid4()
    row = SimpleNamespace(
        line_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        account_id=uuid.uuid4(),
        unit_price=Decimal("12.50"),
        order_no="COMPANY-PO-1",
        company_id=company_id,
        line_no=1,
        write_off_id=uuid.uuid4(),
        kind="WRITE_OFF",
        released=Decimal("1"),
    )

    class Session:
        def execute(self, *_args: object, **_kwargs: object) -> SimpleNamespace:
            return SimpleNamespace(first=lambda: row)

    class SessionContext:
        def __enter__(self) -> Session:
            return Session()

        def __exit__(self, *_args: object) -> None:
            return None

    recorded = False

    def record_release(*_args: object, **_kwargs: object) -> None:
        nonlocal recorded
        recorded = True

    monkeypatch.setattr(grir, "tenant_session", lambda *_args, **_kwargs: SessionContext())
    monkeypatch.setattr(grir, "_record_release_in_session", record_release)

    with pytest.raises(AppError) as blocked:
        grir.restore(
            uuid.uuid4(),
            write_off_id=row.write_off_id,
            quantity=Decimal("1"),
            restored_on=datetime.date(2026, 11, 14),
            reason="company restore gate test",
            actor=principal(),
        )

    assert blocked.value.code == ErrorCode.PROC_GRIR_RESTORE_INVALID
    assert "company GR/IR restores are disabled" in blocked.value.detail
    assert not recorded


def test_company_grir_release_and_catch_up_are_closed_in_service_and_sql() -> None:
    sql = (BACKEND / "sql" / "126_company_grir_release_block.sql").read_text()
    migration = (BACKEND / "migrations" / "versions" / "0041_company_grir_release_block.py").read_text()
    service = (BACKEND / "app" / "procurement" / "grir.py").read_text()

    assert "CREATE OR REPLACE FUNCTION prc.block_company_grir_release_until_approved()" in sql
    assert "BEFORE INSERT ON prc.gr_ir_write_off" in sql
    assert "BEFORE INSERT ON prc.gr_ir_catch_up" in sql
    assert "o.company_id IS NULL" in service
    assert "company GR/IR write-offs are disabled" in service
    assert "company GR/IR restores are disabled" in service
    assert "company GR/IR catch-ups are disabled" in service
    assert 'down_revision = "0040"' in migration


def test_release_rows_carry_exact_parent_company_without_backfill() -> None:
    sql = (BACKEND / "sql" / "127_company_grir_release_scope.sql").read_text()
    migration = (BACKEND / "migrations" / "versions" / "0042_company_grir_release_scope.py").read_text()

    assert "ADD COLUMN IF NOT EXISTS company_id uuid" in sql
    assert "NEW.company_id IS DISTINCT FROM v_company" in sql
    assert "gr_ir_written_off_scoped" in sql
    assert "gr_ir_caught_up_scoped" in sql
    assert "w.company_id IS NULL" in sql
    assert "c.company_id IS NULL" in sql
    assert "UPDATE prc.gr_ir_write_off" not in sql
    assert "UPDATE prc.gr_ir_catch_up" not in sql
    assert 'down_revision = "0041"' in migration
