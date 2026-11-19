"""The permission reconciler (epic E34, closing D-106).

`seed_system_roles` runs once, at **provisioning**. A release that adds a permission therefore teaches the code about
a permission that no role in an existing installation holds: the route answers 403, the operator reads "permission is
required", and the permission exists everywhere except on the role that should have it. E24's, E26's, E27's and E29's
all arrived that way; E29 granted its own by hand and filed the rest as D-106. A fresh database never shows it, which
is how it survived five releases — so these tests **produce** the upgraded installation: they delete the grants an
older release would not have written, and then ask what the system does about it.

Four properties:

* `plan` names the gap and **changes nothing** (the read the nightly job makes);
* `apply` inserts exactly the missing grants, **only** on system roles, and audits each role with the person on it;
* the job **fails on drift and never repairs** — after a drifted run the gap is still there;
* a freshly provisioned tenant is consistent, so the alarm has a quiet baseline.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest
from sqlalchemy import text

from app.platform.db.engine import admin_session
from app.platform.identity import reconcile
from app.platform.identity.permissions import SYSTEM_ROLES, Permission
from app.platform.jobs import runner
from app.platform.jobs import service as jobs
from app.platform.jobs.schemas import JobAction, JobCreate, ScheduleKind

pytestmark = pytest.mark.integration

#: Two permissions that arrived in releases E27 and E29 — a tenant provisioned before them would not hold them.
LATE_PERMISSIONS = ("finance.ledger.verify", "platform.notification.replay")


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


def test_a_freshly_provisioned_tenant_is_consistent(tenant) -> None:  # type: ignore[no-untyped-def]
    """The baseline the alarm needs: nothing missing, and the report says what it examined."""
    report = reconcile.plan(tenant)
    assert report.consistent is True
    assert report.missing_count == 0
    assert report.roles_checked == len(SYSTEM_ROLES) == 4
    assert report.permissions_expected == len(Permission)
    assert "hold all" in report.describe()


def test_plan_names_every_missing_grant_and_changes_nothing(tenant) -> None:  # type: ignore[no-untyped-def]
    """The upgraded installation, read: five grants are named and none is written."""
    assert _forget_an_upgrade(tenant) > 0
    before = _held(tenant, "OWNER")

    report = reconcile.plan(tenant)

    assert report.consistent is False
    assert report.missing_count > 0
    gaps = {gap.role_code: set(gap.missing) for gap in report.gaps}
    assert gaps["OWNER"] == set(LATE_PERMISSIONS)
    assert gaps["ADMIN"] == set(LATE_PERMISSIONS)
    # AI_AGENT never holds human-only permissions, so it is missing the human-run one only.
    assert gaps["AI_AGENT"] == {"finance.ledger.verify"}
    assert _held(tenant, "OWNER") == before, "plan() must not write"


def test_apply_grants_only_the_missing_and_audits_the_person(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    """The repair: exactly the gap, on system roles, with the person on every role's audit row."""
    _forget_an_upgrade(tenant)
    me = actor(tenant)

    report = reconcile.apply(tenant, actor=me, correlation_id="reconcile-test")

    assert report.consistent is False  # the report describes what *was* missing
    assert _held(tenant, "OWNER") == {p.value for p in Permission}
    assert reconcile.plan(tenant).consistent is True

    with admin_session() as session:
        audited = session.execute(
            text(
                "SELECT count(*) FROM platform.audit_event"
                " WHERE tenant_id = :t AND action = 'identity.role.reconcile'"
            ),
            {"t": str(tenant)},
        ).scalar()
    assert audited and audited >= 3  # OWNER, ADMIN, AI_AGENT each got at least one grant


def test_apply_is_idempotent_and_audits_nothing_when_there_is_nothing_to_do(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    me = actor(tenant)
    before = reconcile.plan(tenant)
    assert before.consistent is True

    after = reconcile.apply(tenant, actor=me)

    assert after.consistent is True
    with admin_session() as session:
        audited = session.execute(
            text(
                "SELECT count(*) FROM platform.audit_event"
                " WHERE tenant_id = :t AND action = 'identity.role.reconcile'"
            ),
            {"t": str(tenant)},
        ).scalar()
    assert audited == 0


def _run_now(tenant: uuid.UUID, person: Any, *, max_attempts: int = 3) -> str:
    jobs.declare_job(
        tenant,
        JobCreate(
            code="nightly.roles",
            name="Nightly role reconciliation",
            action=JobAction.ROLE_RECONCILE,
            schedule_kind=ScheduleKind.CRON,
            cron="45 2 * * *",
            max_attempts=max_attempts,
        ),
        actor=person,
    )
    with admin_session() as session:
        session.execute(
            text(
                "UPDATE platform.job SET next_run_at = now() - interval '1 minute'"
                " WHERE tenant_id = :t AND code = 'nightly.roles'"
            ),
            {"t": str(tenant)},
        )
    jobs.dispatch_due(tenant, now=datetime.datetime.now(datetime.UTC))
    runner.pass_once(runner_id="role-reconcile-test")
    return str(jobs.list_runs(tenant)[0].status)


def test_the_nightly_job_succeeds_and_says_what_it_examined(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    status = _run_now(tenant, actor(tenant))
    assert status == "SUCCEEDED"

    run = jobs.list_runs(tenant)[0]
    assert run.detail["roles_checked"] == 4
    assert run.detail["permissions_expected"] == len(Permission)
    assert run.detail["missing_grants"] == 0


def test_the_nightly_job_fails_on_drift_and_never_repairs(tenant, actor) -> None:  # type: ignore[no-untyped-def]
    """The alarm. One attempt, so the verdict is final (`DEAD`), and the gap is still there afterwards — a handler that
    repaired what it checks could hide what it found, and would be granting itself authority on a timer."""
    _forget_an_upgrade(tenant)

    status = _run_now(tenant, actor(tenant), max_attempts=1)

    assert status == "DEAD"
    run = jobs.list_runs(tenant)[0]
    assert run.error_code == "ROLE-DRIFT"
    assert "OWNER" in (run.error_detail or "")
    assert "finance.ledger.verify" in (run.error_detail or "")
    assert "identity.role.manage" in (run.error_detail or "")
    assert reconcile.plan(tenant).consistent is False, "the job must not repair"


def test_the_action_is_known_to_both_doors(tenant) -> None:  # type: ignore[no-untyped-def]
    """E12's rule: the trigger's function and the constraint must agree, or one door calls the other a liar."""
    from app.platform.jobs.handlers import HANDLERS

    assert "ROLE_RECONCILE" in HANDLERS
    with admin_session() as session:
        known = session.execute(text("SELECT platform.is_known_job_action('ROLE_RECONCILE')")).scalar()
    assert known is True
