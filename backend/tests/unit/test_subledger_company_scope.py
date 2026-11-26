from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

from app.finance.schemas import ApDocumentCreate, ArDocumentCreate, ArLineIn
from app.platform.db.migrate import SQL_DIR

SUBLEDGER_SQL = (SQL_DIR / "115_subledger_company_scope.sql").read_text(encoding="utf-8")
NORMALISED_SQL = " ".join(SUBLEDGER_SQL.split())


def test_ar_and_ap_contracts_accept_company_scope_without_breaking_legacy_payloads() -> None:
    company_id = uuid.uuid4()
    line = ArLineIn(account_code="4000", amount=Decimal("10.00"))
    common = {
        "document_no": "DOC-1",
        "party_code": "PARTY-1",
        "document_date": datetime.date(2026, 1, 1),
        "lines": [line],
    }

    ar_scoped = ArDocumentCreate(**common, company_id=company_id)
    ap_scoped = ApDocumentCreate(**common, company_id=company_id, supplier_reference="SUP-1")
    ar_legacy = ArDocumentCreate(**common)
    ap_legacy = ApDocumentCreate(**common, supplier_reference="SUP-2")

    assert ar_scoped.company_id == company_id
    assert ap_scoped.company_id == company_id
    assert ar_legacy.company_id is None
    assert ap_legacy.company_id is None


def test_subledger_company_ddl_preserves_tenant_fk_and_gates_posted_document_consistency() -> None:
    for table in ("ar_document", "ap_document"):
        assert f"ALTER TABLE fin.{table} ADD COLUMN IF NOT EXISTS company_id uuid" in NORMALISED_SQL
        assert "FOREIGN KEY (tenant_id, company_id)" in NORMALISED_SQL
        assert f"ON fin.{table}" in NORMALISED_SQL
    assert "v_entry_company IS DISTINCT FROM NEW.company_id" in NORMALISED_SQL
    assert "a.company_id IS DISTINCT FROM NEW.company_id" in NORMALISED_SQL
    assert "subledger document cannot change company" in NORMALISED_SQL
    assert "BEFORE INSERT OR UPDATE OF company_id, status, entry_id" in NORMALISED_SQL
    assert "a credit note may only be set off against a document in the same company" in NORMALISED_SQL
    assert "an allocation journal must use the target document company" in NORMALISED_SQL
    assert "IF v_target.company_id IS NULL THEN" in NORMALISED_SQL
    assert "FROM fin.company_ar_control" in NORMALISED_SQL
    assert "FROM fin.ar_control WHERE tenant_id = NEW.tenant_id" in NORMALISED_SQL
    assert "trg_aa_allocation_company_scope" in NORMALISED_SQL
