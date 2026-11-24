from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest

from app.finance import ap, ar
from app.finance.models import ArAging, CompanyArAging
from app.platform.errors import AppError, ErrorCode

BACKEND = Path(__file__).resolve().parents[2]
TENANT_ID = uuid.uuid4()
COMPANY_ID = uuid.uuid4()


class FakeSession:
    def __init__(self, values: dict[tuple[type[Any], tuple[Any, ...]], Any] | None = None) -> None:
        self.values = values or {}
        self.calls: list[tuple[type[Any], tuple[Any, ...]]] = []

    def get(self, model: type[Any], key: Any) -> Any:
        normalized = key if isinstance(key, tuple) else (key,)
        self.calls.append((model, normalized))
        return self.values.get((model, normalized))


@pytest.mark.parametrize("module", [ar, ap])
def test_company_aging_requires_company_edges_without_tenant_fallback(module: Any) -> None:
    session = FakeSession({(ArAging, (TENANT_ID,)): object()})

    with pytest.raises(AppError) as excinfo:
        module.aging_edges(session, TENANT_ID, company_id=COMPANY_ID)

    assert excinfo.value.code == ErrorCode.FIN_AR_AGING_INVALID
    assert "not used as a fallback" in excinfo.value.detail
    assert session.calls == [(CompanyArAging, (TENANT_ID, COMPANY_ID))]


@pytest.mark.parametrize("module", [ar, ap])
def test_company_aging_reads_only_its_company_edges(module: Any) -> None:
    company_row = type("AgingRow", (), {"edges": [0, 15, 45, 90]})()
    session = FakeSession({(CompanyArAging, (TENANT_ID, COMPANY_ID)): company_row})

    assert module.aging_edges(session, TENANT_ID, company_id=COMPANY_ID) == [0, 15, 45, 90]
    assert session.calls == [(CompanyArAging, (TENANT_ID, COMPANY_ID))]


def test_company_aging_table_is_tenant_owned_and_company_scoped() -> None:
    sql = (BACKEND / "sql" / "118_company_aging.sql").read_text()

    assert "PRIMARY KEY (tenant_id, company_id)" in sql
    assert "FOREIGN KEY (tenant_id, company_id)" in sql
    assert "REFERENCES platform.organisation_unit (tenant_id, id)" in sql
    assert "v_unit_type IS DISTINCT FROM 'COMPANY'" in sql
    assert "fin.assert_aging_edges(edges)" in sql
    assert "ALTER TABLE fin.company_ar_aging FORCE ROW LEVEL SECURITY" in sql
    assert "tenant settings are not used as a fallback" not in sql  # no implicit SQL-side fallback
    assert "GRANT SELECT, INSERT, UPDATE ON fin.company_ar_aging TO app_rw" in sql


def test_company_bucket_endpoints_expose_explicit_scope() -> None:
    api = (BACKEND / "app" / "finance" / "api.py").read_text()
    schemas = (BACKEND / "app" / "finance" / "schemas.py").read_text()

    assert "ar_api.get_aging(principal.tenant_id, company_id=company_id)" in api
    assert "ap_api.get_aging(principal.tenant_id, company_id=company_id)" in api
    assert "company_id=cmd.company_id" in api
    assert "class AgingSet(BaseModel):" in schemas
    assert "class AgingRead(BaseModel):\n    company_id: uuid.UUID | None = None" in schemas
