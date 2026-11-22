"""The installation's own sweep (epic E44, ADR-0053, closing D-114 and D-115).

D-114 said: *"`plan`/`apply` are per tenant, one tenant per call. `plan_all()` exists and nothing schedules it: a
fifty-tenant installation runs fifty jobs, and the nightly report is written into `platform.job_run` where nobody is
looking unless a run goes `DEAD`."* D-115 said the backfill that upgrades an installation is **one transaction**, so a
large installation takes it all at once.

These tests build the installation those two sentences describe — several tenants, one of them drifted, exactly as an
upgraded installation is — and ask what the sweep does with it:

* the sweep asks **every** tenant and answers with one report that says how many tenants it examined;
* the repair is **chunked**: one chunk per batch of tenants, each tenant's grants in its own transaction, so a
  failure at tenant 400 leaves the 399 before it granted;
* the repair is **idempotent**: running it again grants nothing, which is what makes an interrupted run safe to
  repeat;
* the grants it adds are **audited**, with the operator on the row.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from app.platform.db.engine import admin_session
from app.platform.identity import backfill, reconcile, sweep
from app.platform.identity.principal import OPERATOR, Principal
from app.platform.tenancy.schemas import TenantCreate
from app.platform.tenancy.service import provision_tenant

pytestmark = pytest.mark.integration

#: Two permissions that arrived in releases E27 and E29 — a tenant provisioned before them would not hold them.
LATE_PERMISSIONS = ("finance.ledger.verify", "platform.notification.replay")

OPERATOR = Principal(
    tenant_id=None,
    user_id=None,
    email="platform-operator",
    actor_type=OPERATOR,
    permissions=frozenset(),
)


def _second_tenant() -> uuid.UUID:
    return provision_tenant(
        TenantCreate(
            slug=f"sweep-{uuid.uuid4().hex[:8]}",
            name="Second Trading",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id


def _forget_an_upgrade(tenant: uuid.UUID) -> int:
    """Make the tenant look like an installation provisioned before those permissions existed."""
    with admin_session() as session:
        result = session.execute(
            text(
                "DELETE FROM platform.role_permission WHERE tenant_id = :t AND permission_code = ANY(:codes)"
            ),
            {"t": str(tenant), "codes": list(LATE_PERMISSIONS)},
        )
        return int(result.rowcount or 0)


def _held(tenant: uuid.UUID, role_code: str) -> set[str]:
    with admin_session() as session:
        return {
            row[0]
            for row in session.execute(
                text(
                    "SELECT rp.permission_code FROM platform.role_permission rp"
                    " JOIN platform.role r ON r.id = rp.role_id"
                    " WHERE rp.tenant_id = :t AND r.code = :c"
                ),
                {"t": str(tenant), "c": role_code},
            ).all()
        }


def test_the_sweep_asks_every_tenant_and_says_how_many(tenant) -> None:  # type: ignore[no-untyped-def]
    """One answer for the installation, and the answer says what it examined."""
    other = _second_tenant()
    _forget_an_upgrade(tenant)

    report = sweep.sweep()

    assert report.tenants_checked >= 2
    rows = {row.tenant_id: row for row in report.tenants}
    assert rows[tenant].missing_grants > 0
    assert rows[tenant].consistent is False
    assert rows[other].consistent is True
    assert report.tenants_with_missing >= 1
    assert report.grants_missing >= 1
    assert report.consistent is False
    assert "tenant(s) checked" in report.describe()


def test_the_repair_is_chunked_and_audits_the_operator(tenant) -> None:  # type: ignore[no-untyped-def]
    """Chunk size one is one chunk per tenant, and every grant is audited with the operator on the row."""
    other = _second_tenant()
    _forget_an_upgrade(tenant)

    report = sweep.repair([tenant, other], actor=OPERATOR, chunk_size=1)

    assert report.tenants_checked == 2
    assert report.chunks == 2
    assert report.grants_inserted > 0
    assert report.complete is True
    assert "finance.ledger.verify" in _held(tenant, "OWNER")

    with admin_session() as session:
        audited = session.execute(
            text(
                "SELECT count(*) FROM platform.audit_event"
                " WHERE tenant_id = :t AND action = 'identity.role.reconcile' AND actor_type = 'OPERATOR'"
            ),
            {"t": str(tenant)},
        ).scalar()
    assert audited and audited >= 1, "a grant added without somebody on the row is not a grant"


def test_the_repair_is_idempotent(tenant) -> None:  # type: ignore[no-untyped-def]
    """An interrupted run is safe to repeat, because repeating it grants nothing."""
    other = _second_tenant()
    _forget_an_upgrade(tenant)
    sweep.repair([tenant, other], actor=OPERATOR, chunk_size=1)

    again = sweep.repair([tenant, other], actor=OPERATOR, chunk_size=1)

    assert again.grants_inserted == 0
    assert again.tenants_granted == 0


def test_one_tenant_that_fails_does_not_stop_the_others(tenant, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    """The chunked promise: a failure at tenant 400 leaves the 399 before it granted."""
    other = _second_tenant()
    _forget_an_upgrade(tenant)
    broken = tenant

    original = reconcile.apply

    def _apply(tenant_id: uuid.UUID, **kwargs: object) -> reconcile.DriftReport:
        if tenant_id == broken:
            raise RuntimeError("this tenant's database is on fire")
        return original(tenant_id, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(reconcile, "apply", _apply)

    report = sweep.repair([tenant, other], actor=OPERATOR, chunk_size=1)

    assert len(report.failures) == 1
    assert report.failures[0].tenant_id == tenant
    assert "on fire" in report.failures[0].error
    assert report.complete is False
    # The other tenant was granted despite the failure.
    assert "finance.ledger.verify" in _held(other, "OWNER")


def test_the_migration_shaped_backfill_writes_in_batches(tenant) -> None:  # type: ignore[no-untyped-def]
    """The shape a migration uses: chunked statements inside the caller's transaction, idempotent."""
    _forget_an_upgrade(tenant)

    with admin_session() as session:
        first = backfill.grant_missing_on_connection(session.connection(), batch_size=2)
        second = backfill.grant_missing_on_connection(session.connection(), batch_size=2)

    assert first.grants_inserted > 0
    assert first.batches == (first.grants_inserted + 1) // 2
    assert second.grants_inserted == 0, "the backfill must be idempotent"
    assert second.batches == 0
    assert "finance.ledger.verify" in _held(tenant, "OWNER")
    assert reconcile.plan(tenant).consistent is True


def test_the_sweep_reports_a_tenant_it_could_not_read(tenant, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    """A tenant whose plan fails is reported as a failure, and the sweep still answers for the others."""
    _second_tenant()

    def _plan(tenant_id: uuid.UUID) -> reconcile.DriftReport:
        raise RuntimeError("this tenant's database is on fire")

    monkeypatch.setattr(reconcile, "plan", _plan)

    report = sweep.sweep()

    assert report.failures
    assert "on fire" in report.failures[0]
