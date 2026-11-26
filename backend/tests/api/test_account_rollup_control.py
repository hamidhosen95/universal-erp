"""The projection's control door over HTTP (epic E29, ADR-0038).

The verifier is a full aggregate over a tenant's ledger, so it is a separate permission from reading the reports it
witnesses: `finance.entry.read` lets somebody read the trial balance, and `finance.ledger.verify` lets somebody
re-derive it and compare. What is under test here is that split and the response contract; the arithmetic of the
comparison is the integration suite's business.
"""

from __future__ import annotations

import datetime
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.finance import api as finance_api
from app.finance.schemas import AccountRollupCheckOut, RollupDriftRow
from app.platform.identity.permissions import Permission
from tests.conftest import principal

AS_OF = datetime.date(2026, 11, 30)


def _check(*, consistent: bool = True) -> AccountRollupCheckOut:
    return AccountRollupCheckOut(
        as_of=AS_OF,
        consistent=consistent,
        accounts_with_drift=0 if consistent else 1,
        projection_rows=412,
        drift=[]
        if consistent
        else [
            RollupDriftRow(
                account_code="1010",
                projected_debit=Decimal("0"),
                ledger_debit=Decimal("800"),
                projected_credit=Decimal("0"),
                ledger_credit=Decimal("0"),
                projected_lines=0,
                ledger_lines=1,
            )
        ],
    )


def test_the_control_route_answers_with_the_verdict(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def fake(tenant_id: Any, *, as_of: Any = None) -> AccountRollupCheckOut:
        seen["as_of"] = as_of
        return _check()

    monkeypatch.setattr(finance_api.reporting, "verify_projection", fake)
    as_principal(principal(permissions={Permission.LEDGER_VERIFY}))
    r = client.get("/api/v1/finance/controls/account-rollup")
    assert r.status_code == 200
    assert seen["as_of"] is None, "the route must not invent a date; the service resolves the tenant's day"
    assert r.json() == {
        "as_of": "2026-11-30",
        "consistent": True,
        "accounts_with_drift": 0,
        "projection_rows": 412,
        "company_projections_checked": 0,
        "company_projection_rows": 0,
        "drift": [],
        "drift_truncated": False,
    }


def test_drift_is_reported_with_both_figures_on_the_row(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        finance_api.reporting, "verify_projection", lambda tenant_id, *, as_of=None: _check(consistent=False)
    )
    as_principal(principal(permissions={Permission.LEDGER_VERIFY}))
    body = client.get("/api/v1/finance/controls/account-rollup").json()
    assert body["consistent"] is False
    assert body["accounts_with_drift"] == 1
    row = body["drift"][0]
    assert row["account_code"] == "1010"
    assert row["ledger_debit"] == "800"  # what the lines say
    assert row["projected_debit"] == "0"  # what the projection says — both, so nobody has to guess


def test_reading_the_trial_balance_does_not_let_you_run_the_verifier(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        finance_api.reporting,
        "verify_projection",
        lambda *a, **k: _check(),  # never reached
    )
    as_principal(principal(permissions={Permission.ENTRY_READ}))
    assert client.get("/api/v1/finance/controls/account-rollup").status_code == 403


def test_an_ai_actor_may_run_the_verifier_and_gain_no_authority_by_it(
    client: TestClient, as_principal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read-only check is a read. The AI boundary is about writing, and this route does not write."""
    from app.platform.identity.permissions import HUMAN_ONLY
    from app.platform.identity.principal import AI

    assert Permission.LEDGER_VERIFY not in HUMAN_ONLY
    monkeypatch.setattr(finance_api.reporting, "verify_projection", lambda *a, **k: _check())
    as_principal(principal(permissions={Permission.LEDGER_VERIFY}, actor_type=AI))
    assert client.get("/api/v1/finance/controls/account-rollup").status_code == 200
