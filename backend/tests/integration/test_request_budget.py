"""What one request costs, as a test rather than a stopwatch (epic E37, ADR-0046).

The number D-120 complained about: nothing bounded how many statements a route runs, so every performance claim in this
product rested on somebody remembering to run an instrument. The instrument still exists (`tools/request_cost.py`,
`tools/request_session_probe.py`), but the *budget* — what a request is allowed to spend before it does anything useful
— is now a test that fails when it changes.

Two things are pinned:

* **the shape of an authenticated read**: two statements for the authentication (the tenant context and the one query
  E36 wrote) and two for the route's own service (its own tenant context and its query), each transaction setting the
  tenant exactly once;
* **the identity between `set_config` and commits** — one tenant context per transaction is the invariant, and a
  request's statement count is `2 × (its transactions)`. A route that opens another service call is choosing to pay
  another transaction, and this test is where that choice becomes visible.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.main import create_app
from app.platform.config import get_settings
from app.platform.db import engine as engine_module
from app.platform.identity import service
from app.platform.identity.permissions import Permission
from app.platform.identity.tokens import issue_access_token

pytestmark = pytest.mark.integration


class Budget:
    """Statements and commits, counted at the engine over one request."""

    def __init__(self) -> None:
        self.statements: list[str] = []
        self.commits = 0

    def _statement(self, _conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
        self.statements.append(" ".join(statement.split()))

    def _commit(self, _conn: Any) -> None:
        self.commits += 1

    def __enter__(self) -> Budget:
        engine = engine_module._app_engine
        assert engine is not None, "engines must be initialised for this measurement"
        self._engine = engine
        event.listen(engine, "before_cursor_execute", self._statement)
        event.listen(engine, "commit", self._commit)
        return self

    def __exit__(self, *_exc: object) -> None:
        event.remove(self._engine, "before_cursor_execute", self._statement)
        event.remove(self._engine, "commit", self._commit)

    @property
    def set_configs(self) -> int:
        return sum(1 for s in self.statements if s.startswith("SELECT set_config"))


def _client(tenant: uuid.UUID) -> tuple[TestClient, str]:
    user, _password = service.create_user(
        tenant_id=tenant,
        email=f"budget-{uuid.uuid4().hex[:8]}@acme.test",
        display_name="Budget Probe",
        actor_type="HUMAN",
        role_codes=["MEMBER"],
        password="budget-probe-password",
        actor=None,
    )
    token = issue_access_token(
        settings=get_settings(),
        user_id=user.id,
        tenant_id=tenant,
        email="budget@acme.test",
        roles=["MEMBER"],
        permissions=[p.value for p in Permission],
        actor_type="HUMAN",
    ).token
    return TestClient(create_app(), headers={"Authorization": f"Bearer {token}"}), token


def _count(client: TestClient, path: str) -> Budget:
    client.get(path)  # warm: the first request pays for a connection the pool would otherwise open for us
    with Budget() as budget:
        response = client.get(path)
    assert response.status_code == 200, response.text
    return budget


def test_an_authenticated_read_costs_four_statements_two_of_them_the_tenant_context(
    tenant: uuid.UUID,
) -> None:
    client, _token = _client(tenant)
    with client:
        budget = _count(client, "/api/v1/tenancy/settings")

    assert len(budget.statements) == 4, budget.statements
    assert budget.set_configs == 2, budget.statements
    # The authentication: the tenant context, then the one query E36 wrote (ADR-0045).
    assert budget.statements[0].startswith("SELECT set_config")
    assert "tenant_status" in budget.statements[1]
    # The route: its own session, its own tenant context, its own read.
    assert budget.statements[2].startswith("SELECT set_config")
    assert budget.commits == 2, "one transaction for the principal, one for the route"


def test_a_report_costs_the_same_platform_and_one_more_read(tenant: uuid.UUID) -> None:
    import datetime

    client, _token = _client(tenant)
    with client:
        budget = _count(client, f"/api/v1/finance/trial-balance?as_of={datetime.date.today()}")

    assert len(budget.statements) == 4, budget.statements
    assert budget.set_configs == 2
    assert budget.commits == 2


def test_the_tenant_context_is_set_exactly_once_per_transaction(tenant: uuid.UUID) -> None:
    """The invariant behind the budget: `set_config` is per transaction, so statements are 2 × transactions."""
    client, _token = _client(tenant)
    with client:
        for path in (
            "/api/v1/tenancy/settings",
            "/api/v1/identity/roles",
        ):
            budget = _count(client, path)
            assert budget.set_configs == budget.commits, (path, budget.set_configs, budget.commits)
            assert len(budget.statements) == 2 * budget.commits, (path, budget.statements)
