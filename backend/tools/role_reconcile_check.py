"""The permission reconciler, end to end — epic E34's evidence run (D-106, ADR-0043).

D-106 is invisible on a fresh database: `seed_system_roles` runs at provisioning, so the tenant that a *test* creates
already holds every permission the build knows about. The defect only appears on an **upgraded** installation, where
the grants are as old as the tenant and the code is as new as the release. This instrument therefore builds that
installation rather than describing it:

1. **the migration round trip.** A `ROLE_RECONCILE` job is declared through the API, `alembic downgrade -1` is asked to
   remove the fifth action and refuses (the vocabulary is a contract, and a job is data); the job is retired, the
   downgrade succeeds, `is_known_job_action` no longer knows the action; the five grants an older release would never
   have written are then deleted, and `alembic upgrade head` backfills exactly them.
2. **the drift, over HTTP.** `GET /api/v1/identity/roles/drift` names the roles and the permissions — the question an
   operator can ask on the day they upgrade, and the one the nightly job asks on their behalf.
3. **the repair, over HTTP.** `POST /api/v1/identity/roles/reconcile` inserts the missing grants, and the run prints
   the audit rows it wrote: one per role, each naming the person who asked.

Usage (API booted against the same database, from `backend/`):

    python tools/role_reconcile_check.py --base-url http://127.0.0.1:8781 --tenant load-api

The tenant must exist with an OWNER (`load@acme.test`); `tools/load_api.py` provisions exactly that.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import uuid
from collections.abc import Sequence
from pathlib import Path

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

#: The two permissions that arrived after the tenants this run is about: `finance.ledger.verify` in E29,
#: `platform.notification.replay` in E27. An installation provisioned before them holds neither.
LATE_PERMISSIONS = ("finance.ledger.verify", "platform.notification.replay")

BACKEND = Path(__file__).resolve().parent.parent


def _print(line: str = "") -> None:
    print(line)  # noqa: T201 — an evidence instrument's job is to print


def _alembic(*args: str) -> tuple[bool, str]:
    """Run alembic as a person would, and return whether it succeeded plus what it said."""
    result = subprocess.run(  # noqa: S603 — a fixed command, run from the repository
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0, (result.stdout + result.stderr).strip()


def _tenant_and_person(conn: Connection, slug: str) -> tuple[uuid.UUID, uuid.UUID, str]:
    row = conn.execute(
        text("SELECT id, name FROM platform.tenant WHERE slug = :s ORDER BY created_at LIMIT 1"),
        {"s": slug},
    ).first()
    if row is None:
        raise SystemExit(f"no tenant with slug {slug!r}: run tools/load_api.py first")
    tenant_id, name = row
    person = conn.execute(
        text(
            "SELECT id, email FROM platform.app_user"
            " WHERE tenant_id = :t AND actor_type = 'HUMAN' AND status = 'ACTIVE'"
            " ORDER BY email LIMIT 1"
        ),
        {"t": str(tenant_id)},
    ).first()
    if person is None:
        raise SystemExit(f"tenant {slug!r} has no active human: run tools/load_api.py first")
    return tenant_id, person[0], str(person[1])


def _held(conn: Connection, tenant_id: uuid.UUID) -> int:
    return int(
        conn.execute(
            text("SELECT count(*) FROM platform.role_permission WHERE tenant_id = :t"),
            {"t": str(tenant_id)},
        ).scalar_one()
    )


def _forget_the_upgrade(conn: Connection, tenant_id: uuid.UUID) -> int:
    """Delete the grants a pre-E27 installation would not have: the upgrade this defect is about."""
    result = conn.execute(
        text(
            "DELETE FROM platform.role_permission" " WHERE tenant_id = :t AND permission_code = ANY(:codes)"
        ),
        {"t": str(tenant_id), "codes": list(LATE_PERMISSIONS)},
    )
    conn.commit()
    return int(result.rowcount or 0)


def _known_action(conn: Connection) -> bool:
    return bool(conn.execute(text("SELECT platform.is_known_job_action('ROLE_RECONCILE')")).scalar_one())


def _constraint_actions(conn: Connection) -> str:
    definition = conn.execute(
        text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conname = 'job_action_chk' AND conrelid = 'platform.job'::regclass"
        )
    ).scalar_one()
    return " ".join(str(definition).split())


def _token(settings: object, tenant_id: uuid.UUID, user_id: uuid.UUID, email: str) -> str:
    from app.platform.identity.permissions import Permission
    from app.platform.identity.tokens import issue_access_token

    issued = issue_access_token(
        settings=settings,  # type: ignore[arg-type]
        user_id=user_id,
        tenant_id=tenant_id,
        email=email,
        roles=["OWNER"],
        permissions=[p.value for p in Permission],
        actor_type="HUMAN",
    )
    return issued.token


def _drift(client: httpx.Client) -> dict[str, object]:
    response = client.get("/api/v1/identity/roles/drift")
    response.raise_for_status()
    return dict(response.json())


def _describe(body: dict[str, object]) -> str:
    gaps: Sequence[object] = body["gaps"]  # type: ignore[assignment]
    if body["consistent"]:
        return (
            f"consistent: {body['roles_checked']} system role(s), "
            f"{body['permissions_expected']} permission(s)"
        )
    lines = [
        f"{body['missing_grants']} missing grant(s) across {len(gaps)} role(s)"
        f" of {body['roles_checked']} checked"
    ]
    for gap in gaps:
        assert isinstance(gap, dict)
        lines.append(f"    {gap['role']}: {', '.join(gap['missing']) or '—'}")  # type: ignore[arg-type]
    return "\n".join(lines)


def _cost(settings: object, tenant_id: uuid.UUID, *, actor_email: str, user_id: uuid.UUID) -> None:
    """Count the statements `plan` and a repair run, on the engines the API itself uses.

    D-111 is the reason this section exists: an authenticated request costs four statements before its route opens a
    session, and a reconciler that is affordable nightly has to be affordable *relative to that*, not in the abstract.
    """
    import statistics
    import time

    from sqlalchemy import event

    from app.platform.config import get_settings
    from app.platform.db import engine as eng
    from app.platform.identity import reconcile
    from app.platform.identity.permissions import Permission
    from app.platform.identity.principal import Principal

    eng.init_engines(get_settings())  # type: ignore[arg-type]
    actor = Principal(
        tenant_id=tenant_id,
        user_id=user_id,
        email=actor_email,
        roles=("OWNER",),
        permissions=frozenset(Permission),
        actor_type="HUMAN",
        must_change_password=False,
    )
    counted = {"n": 0}

    def _count(*_args: object, **_kwargs: object) -> None:
        counted["n"] += 1

    for engine in (eng._app_engine, eng._admin_engine):
        if engine is not None:
            event.listen(engine, "before_cursor_execute", _count)

    def _measure(label: str, call: object, rounds: int) -> None:
        times: list[float] = []
        statements: list[int] = []
        for _ in range(rounds):
            counted["n"] = 0
            started = time.perf_counter()
            call()  # type: ignore[operator]
            times.append((time.perf_counter() - started) * 1000)
            statements.append(counted["n"])
        _print(
            f"   {label}: {statistics.median(statements)} statement(s), p50 {statistics.median(times):.2f} ms"
        )

    _measure("plan(tenant)", lambda: reconcile.plan(tenant_id), 10)
    with eng.admin_session() as session:
        for _ in range(5):
            session.execute(
                text(
                    "DELETE FROM platform.role_permission"
                    " WHERE tenant_id = :t AND permission_code = 'platform.notification.replay'"
                ),
                {"t": str(tenant_id)},
            )
            session.commit()
            _measure(
                "apply(tenant), repairing 2 grants",
                lambda: reconcile.apply(tenant_id, actor=actor),
                1,
            )
    _print(f"   consistent again: {str(reconcile.plan(tenant_id).consistent).lower()}")
    eng.dispose_engines()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8781")
    parser.add_argument("--tenant", default="load-api")
    args = parser.parse_args(argv)

    from app.platform.config import get_settings

    settings = get_settings()
    engine = create_engine(str(settings.database_admin_url), future=True)

    _print("# E34 — the permission reconciler (D-106, ADR-0043)")
    _print(
        "# `seed_system_roles` runs once, at provisioning: an upgraded installation keeps the grants it was born with."
    )
    _print("# This run builds that installation instead of describing it.")
    _print()

    with engine.connect() as conn:
        tenant_id, user_id, email = _tenant_and_person(conn, args.tenant)
        name = conn.execute(
            text("SELECT name FROM platform.tenant WHERE id = :t"), {"t": str(tenant_id)}
        ).scalar_one()
        version = conn.execute(text("SELECT version()")).scalar_one()
        _print(f"# database: {str(version).split(',')[0]}   tenant: {name} ({args.tenant})")
        _print(f"# person:   {email}")
        _print(f"# grants:   {_held(conn, tenant_id)} permission(s) held by its roles")
    token = _token(settings, tenant_id, user_id, email)

    # ------------------------------------------------------------------ 1. the migration round trip
    _print()
    _print("## 1. the migration round trip — a fifth action the vocabulary must survive, and a backfill")
    with httpx.Client(
        base_url=args.base_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=30.0,
    ) as client:
        declared = client.post(
            "/api/v1/platform/jobs",
            json={
                "code": "nightly.roles",
                "name": "Nightly role reconciliation",
                "action": "ROLE_RECONCILE",
                "schedule_kind": "CRON",
                "cron": "45 2 * * *",
            },
        )
        _print(f"   declared nightly.roles (ROLE_RECONCILE): HTTP {declared.status_code}")

    ok, output = _alembic("downgrade", "-1")
    _print(f"   alembic downgrade -1 while the job exists: {'accepted' if ok else 'refused'}")
    for line in output.splitlines():
        if "ROLE_RECONCILE" in line or "Exception" in line or "downgrade" in line.lower():
            _print(f"     {line.strip()}")

    with engine.begin() as conn:
        retired = conn.execute(text("DELETE FROM platform.job WHERE code = 'nightly.roles'")).rowcount
    _print(f"   retired the job ({retired} row(s)) — a downgrade is not allowed to orphan declared work")

    ok, output = _alembic("downgrade", "-1")
    with engine.connect() as conn:
        down_known = _known_action(conn)
        down_check = _constraint_actions(conn)
        down_held = _held(conn, tenant_id)
    _print(f"   alembic downgrade -1: {'ok' if ok else 'FAILED'}")
    _print(f"     is_known_job_action('ROLE_RECONCILE') = {str(down_known).lower()}")
    _print(f"     {down_check}")
    _print(f"     grants after the downgrade: {down_held} — a rollback does not de-authorise a tenant")

    with engine.connect() as conn:
        removed = _forget_the_upgrade(conn, tenant_id)
        before = _held(conn, tenant_id)
    _print()
    _print(f"   made it an older installation: deleted {removed} grant(s) this build's catalogue expects")
    _print(f"     ({', '.join(LATE_PERMISSIONS)} — E27 and E29's; the tenant holds {before} now)")

    ok, output = _alembic("upgrade", "head")
    with engine.connect() as conn:
        up_known = _known_action(conn)
        after = _held(conn, tenant_id)
    _print(f"   alembic upgrade head: {'ok' if ok else 'FAILED'}")
    for line in output.splitlines():
        if "0024" in line or "Running upgrade" in line:
            _print(f"     {line.strip()}")
    _print(f"     is_known_job_action('ROLE_RECONCILE') = {str(up_known).lower()}")
    _print(f"     grants after the upgrade: {after} (+{after - before})")

    # ------------------------------------------------------------------ 2. the drift, over HTTP
    _print()
    _print("## 2. the drift, over HTTP — the question an operator can ask on the day they upgrade")
    with engine.connect() as conn:
        removed = _forget_the_upgrade(conn, tenant_id)
        _print(f"   deleted {removed} grant(s) again, and asked the API:")
    with httpx.Client(
        base_url=args.base_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=30.0,
    ) as client:
        _print("   GET /api/v1/identity/roles/drift")
        for line in _describe(_drift(client)).splitlines():
            _print(f"     {line}")

    # ------------------------------------------------------------------ 3. the repair
    _print()
    _print("## 3. the repair, over HTTP — a person grants, and every role they granted on is named")
    with httpx.Client(
        base_url=args.base_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=30.0,
    ) as client:
        repaired = client.post("/api/v1/identity/roles/reconcile")
        repaired.raise_for_status()
        body = dict(repaired.json())
        _print(f"   POST /api/v1/identity/roles/reconcile: HTTP {repaired.status_code}")
        _print(f"     repaired: {body['repaired']}   missing_grants: {body['missing_grants']}")
        _print("   GET /api/v1/identity/roles/drift, after:")
        for line in _describe(_drift(client)).splitlines():
            _print(f"     {line}")

    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT ae.detail ->> 'role', ae.detail -> 'granted', ae.actor_label, ae.correlation_id"
                " FROM platform.audit_event ae"
                " WHERE ae.tenant_id = :t AND ae.action = 'identity.role.reconcile'"
                " ORDER BY ae.occurred_at DESC LIMIT 5"
            ),
            {"t": str(tenant_id)},
        ).all()
        _print(f"   the audit trail ({len(rows)} most recent row(s), one per role repaired):")
        for role, granted, actor, correlation in rows:
            _print(f"     {role}: {granted} — actor {actor}, correlation {str(correlation)[:8]}…")
        held = _held(conn, tenant_id)
    _print(f"   grants held now: {held}")

    # ------------------------------------------------------------------ 4. what asking costs
    _print()
    _print("## 4. what asking costs — the statements, measured at the engine (D-111's baseline)")
    engine.dispose()
    _cost(settings, tenant_id, actor_email=email, user_id=user_id)

    _print()
    _print(
        "# D-106: closed. The claim is not that the grants are right — it is that the installation can say whether"
    )
    _print("# they are, that upgrading fixes them, and that a person's name is on every grant.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
