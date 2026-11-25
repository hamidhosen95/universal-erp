from __future__ import annotations

from pathlib import Path

from app.main import create_app


def test_org_contract_documents_implemented_routes() -> None:
    contract = (Path(__file__).resolve().parents[3] / "docs/architecture/ORG-01_API_CONTRACT.md").read_text()
    paths = set(create_app().openapi()["paths"])
    documented = {
        "/api/v1/organisation/units",
        "/api/v1/organisation/units/{unit_id}/history",
        "/api/v1/organisation/units/{unit_id}/versions",
        "/api/v1/organisation/companies/{company_id}/configuration",
        "/api/v1/organisation/companies/{company_id}/configuration/confirm",
        "/api/v1/organisation/companies/{company_id}/accounts",
        "/api/v1/finance/periods",
        "/api/v1/finance/trial-balance",
        "/api/v1/finance/statements/profit-and-loss",
        "/api/v1/finance/periods/{period_id}/close-run",
        "/api/v1/procurement/companies/{company_id}/gr-ir",
        "/api/v1/procurement/companies/{company_id}/gr-ir/open",
        "/api/v1/procurement/companies/{company_id}/gr-ir/reconciliation",
    }

    assert documented <= paths
    for path in documented:
        assert path in contract
