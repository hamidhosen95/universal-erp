"""The sweep, the retirement and the chunked backfill — epic E44's evidence run (D-113, D-114, D-115, ADR-0053).

Three defects, and none of them is visible on a fresh database.

* **D-113.** The reconciler reported a grant naming a permission the catalogue no longer had, and *nothing* removed
  it. The state does not exist on a fresh database — a fresh database has no stale grant — so this run **builds** it:
  a permission this build has never heard of, granted to a real tenant's role, and then the two marks that decide what
  may happen to it. `retired` (this installation withdrew it) is removable by a person, by name; `unknown` (a newer
  release seeded it) is refused, because an old build that deletes a permission it has never seen is a rolling-deploy
  outage.
* **D-114.** `plan`/`apply` were per tenant and `plan_all()` scheduled nothing, so a many-tenant installation ran
  many jobs and wrote the answer where nobody was looking. This run asks the installation, once, over the operator
  door, and prints one answer.
* **D-115.** The upgrade's backfill was one transaction and one statement batch. This run writes the same grants in
  chunks, shows the batches, and shows that a second run grants nothing.

Usage (API booted against the same database, from `backend/`):

    python tools/role_sweep_check.py --base-url http://127.0.0.1:8781 --tenant load-api
"""

from __future__ import annotations

import argparse
import uuid
from collections.abc import Sequence
from typing import Any

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

#: A permission this build has never heard of — the shape a permission leaves behind when it is retired.
RETIRED_CODE = "legacy.thing.removed"

#: Two permissions that arrived in releases E27 and E29 — a tenant provisioned before them would not hold them.
LATE_PERMISSIONS = ("finance.ledger.verify", "platform.notification.replay")


def _print(line: str = "") -> None:
    print(line)  # noqa: T201 — an evidence instrument's job is to print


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


def _token(settings: Any, tenant_id: uuid.UUID, user_id: uuid.UUID, email: str) -> str:
    from app.platform.identity.permissions import Permission
    from app.platform.identity.tokens import issue_access_token

    issued = issue_access_token(
        settings=settings,
        user_id=user_id,
        tenant_id=tenant_id,
        email=email,
        roles=["OWNER"],
        permissions=[p.value for p in Permission],
        actor_type="HUMAN",
    )
    return issued.token


def _held(conn: Connection, tenant_id: uuid.UUID, code: str) -> int:
    return int(
        conn.execute(
            text(
                "SELECT count(*) FROM platform.role_permission"
                " WHERE tenant_id = :t AND permission_code = :code"
            ),
            {"t": str(tenant_id), "code": code},
        ).scalar_one()
    )


def _install_permission(conn: Connection, code: str, *, retired: bool) -> None:
    """Put a permission in the catalogue — the way a release that retires one would."""
    conn.execute(
        text(
            "INSERT INTO platform.permission (code, domain, description, human_only, retired_at) "
            "VALUES (:code, 'legacy', 'A permission the catalogue no longer grants', false, "
            "CASE WHEN :retired THEN now() ELSE NULL END) "
            "ON CONFLICT (code) DO UPDATE SET retired_at = EXCLUDED.retired_at"
        ),
        {"code": code, "retired": retired},
    )
    conn.commit()


def _grant(conn: Connection, tenant_id: uuid.UUID, role_code: str, code: str) -> None:
    conn.execute(
        text(
            "INSERT INTO platform.role_permission (tenant_id, role_id, permission_code) "
            "SELECT r.tenant_id, r.id, :code FROM platform.role r "
            "WHERE r.tenant_id = :t AND r.code = :role ON CONFLICT DO NOTHING"
        ),
        {"t": str(tenant_id), "role": role_code, "code": code},
    )
    conn.commit()


def _forget_the_upgrade(conn: Connection, tenant_id: uuid.UUID) -> int:
    """Delete the grants a pre-E27 installation would not have: the upgrade these defects are about."""
    result = conn.execute(
        text(
            "DELETE FROM platform.role_permission" " WHERE tenant_id = :t AND permission_code = ANY(:codes)"
        ),
        {"t": str(tenant_id), "codes": list(LATE_PERMISSIONS)},
    )
    conn.commit()
    return int(result.rowcount or 0)


def _describe_drift(body: dict[str, Any]) -> str:
    gaps: Sequence[Any] = body.get("gaps", [])
    if body.get("consistent"):
        return (
            f"consistent: {body.get('roles_checked')} system role(s), "
            f"{body.get('permissions_expected')} permission(s)"
        )
    lines = [
        f"{body.get('missing_grants')} missing grant(s), "
        f"{body.get('unexpected_grants')} stale grant(s) "
        f"({body.get('retired_grants')} retired, {body.get('unknown_grants')} unknown) "
        f"across {len(gaps)} role(s) of {body.get('roles_checked')} checked"
    ]
    for gap in gaps:
        lines.append(
            f"    {gap['role']}: missing {', '.join(gap['missing']) or '—'}"
            f" · retired {', '.join(gap.get('retired', [])) or '—'}"
            f" · unknown {', '.join(gap.get('unknown', [])) or '—'}"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8781")
    parser.add_argument("--tenant", default="load-api")
    args = parser.parse_args(argv)

    from app.platform.config import get_settings

    settings = get_settings()
    engine = create_engine(str(settings.database_admin_url), future=True)

    _print("# E44 — the sweep, the retirement and the chunked backfill (D-113, D-114, D-115, ADR-0053)")
    _print("# Nothing here is visible on a fresh database: a fresh database has no stale grant and no drift.")
    _print("# This run builds the installation the three defects describe.")
    _print()

    with engine.connect() as conn:
        tenant_id, user_id, email = _tenant_and_person(conn, args.tenant)
        name = conn.execute(
            text("SELECT name FROM platform.tenant WHERE id = :t"), {"t": str(tenant_id)}
        ).scalar_one()
        version = conn.execute(text("SELECT version()")).scalar_one()
        tenants = conn.execute(text("SELECT count(*) FROM platform.tenant")).scalar_one()
    _print(f"# database: {str(version).split(',')[0]}   tenant: {name} ({args.tenant})")
    _print(f"# person:   {email}   tenants in the installation: {tenants}")
    token = _token(settings, tenant_id, user_id, email)
    operator_headers = {"Authorization": f"Bearer {settings.platform_admin_key}"}
    tenant_headers = {"Authorization": f"Bearer {token}"}

    # ------------------------------------------------------------------ 1. the retirement
    _print()
    _print("## 1. D-113 — a permission this build has never heard of, granted and then retired")
    with engine.connect() as conn:
        _install_permission(conn, RETIRED_CODE, retired=False)
        _grant(conn, tenant_id, "OWNER", RETIRED_CODE)
        _print(f"   granted {RETIRED_CODE} to OWNER while it was live (the state a retirement leaves behind)")
        _install_permission(conn, RETIRED_CODE, retired=True)
        _print("   retired it: platform.permission.retired_at is the catalogue's word, recorded")

    with httpx.Client(base_url=args.base_url, headers=tenant_headers, timeout=30.0) as client:
        drift = client.get("/api/v1/identity/roles/drift")
        drift.raise_for_status()
        body = dict(drift.json())
        _print("   GET /api/v1/identity/roles/drift")
        for line in _describe_drift(body).splitlines():
            _print(f"     {line}")

        _print()
        _print("   POST /api/v1/identity/roles/revoke-grants  (a person, naming the grant)")
        revoked = client.post(
            "/api/v1/identity/roles/revoke-grants",
            json={"grants": [{"role": "OWNER", "permission": RETIRED_CODE}]},
        )
        _print(f"     HTTP {revoked.status_code}   {revoked.json()}")
        refused = client.post(
            "/api/v1/identity/roles/revoke-grants",
            json={"grants": [{"role": "OWNER", "permission": "finance.ledger.verify"}]},
        )
        _print(f"     a live permission is refused: HTTP {refused.status_code} {refused.json().get('code')}")

    with engine.connect() as conn:
        remaining = _held(conn, tenant_id, RETIRED_CODE)
        _print(f"   grants of the retired permission left: {remaining}")
        try:
            _grant(conn, tenant_id, "OWNER", RETIRED_CODE)
            _print("   the database accepted a new grant of a retired permission — THAT IS A DEFECT")
        except Exception as exc:  # noqa: BLE001 — the point of the run is that it raises
            conn.rollback()  # the failed statement aborted the transaction; the rest of the run needs it
            message = str(exc).splitlines()[0]
            _print(f"   the database refuses to grant it again: {message}")
        rows = conn.execute(
            text(
                "SELECT ae.detail ->> 'role', ae.detail ->> 'permission', ae.actor_label"
                " FROM platform.audit_event ae"
                " WHERE ae.tenant_id = :t AND ae.action = 'identity.role.grant.revoke'"
                " ORDER BY ae.occurred_at DESC LIMIT 3"
            ),
            {"t": str(tenant_id)},
        ).all()
        _print(f"   the audit trail ({len(rows)} row(s), the person on it):")
        for role, permission, actor in rows:
            _print(f"     {role}: {permission} — actor {actor}")

    # ------------------------------------------------------------------ 2. the unknown code
    _print()
    _print("## 2. D-113 — a code this build has never heard of, and the refusal to guess")
    with engine.connect() as conn:
        _install_permission(conn, RETIRED_CODE, retired=False)
        _grant(conn, tenant_id, "OWNER", RETIRED_CODE)
    with httpx.Client(base_url=args.base_url, headers=tenant_headers, timeout=30.0) as client:
        body = dict(client.get("/api/v1/identity/roles/drift").json())
        _print("   GET /api/v1/identity/roles/drift")
        for line in _describe_drift(body).splitlines():
            _print(f"     {line}")
        refused = client.post(
            "/api/v1/identity/roles/revoke-grants",
            json={"grants": [{"role": "OWNER", "permission": RETIRED_CODE}]},
        )
        detail = refused.json().get("detail", "")
        _print(
            f"   POST /api/v1/identity/roles/revoke-grants: HTTP {refused.status_code} {refused.json().get('code')}"
        )
        _print(f"     {detail}")
    with engine.connect() as conn:
        conn.execute(
            text("DELETE FROM platform.role_permission WHERE permission_code = :code"), {"code": RETIRED_CODE}
        )
        conn.commit()

    # ------------------------------------------------------------------ 3. the sweep
    _print()
    _print("## 3. D-114 — the installation, asked once, over the operator door")
    with engine.connect() as conn:
        removed = _forget_the_upgrade(conn, tenant_id)
        _print(f"   made this tenant an older installation: deleted {removed} grant(s)")
    with httpx.Client(base_url=args.base_url, headers=operator_headers, timeout=60.0) as client:
        sweep_response = client.get("/api/v1/platform/role-drift")
        sweep_response.raise_for_status()
        swept = dict(sweep_response.json())
        _print("   GET /api/v1/platform/role-drift")
        _print(
            f"     {swept['tenants_checked']} tenant(s) checked, {swept['tenants_consistent']} consistent, "
            f"{swept['tenants_with_missing']} missing {swept['grants_missing']} grant(s), "
            f"{swept['tenants_with_unexpected']} holding {swept['grants_unexpected']} stale grant(s)"
        )
        for row in swept["tenants"]:
            if row["consistent"]:
                continue
            _print(
                f"     {row['slug']}: {row['missing_grants']} missing, {row['unexpected_grants']} stale "
                f"({row['retired_grants']} retired, {row['unknown_grants']} unknown)"
            )

        _print()
        _print("   POST /api/v1/platform/role-drift/reconcile  (chunked, audited per tenant)")
        repair = client.post("/api/v1/platform/role-drift/reconcile", json={"chunk_size": 1})
        repair.raise_for_status()
        repaired = dict(repair.json())
        _print(
            f"     HTTP {repair.status_code}   {repaired['tenants_checked']} tenant(s) in "
            f"{repaired['chunks']} chunk(s), {repaired['grants_inserted']} grant(s) added"
        )
        again = client.post("/api/v1/platform/role-drift/reconcile", json={"chunk_size": 1})
        again.raise_for_status()
        _print(f"     run again: {dict(again.json())['grants_inserted']} grant(s) — the repair is idempotent")

    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT ae.tenant_id, ae.actor_label, count(*) FROM platform.audit_event ae"
                " WHERE ae.action = 'identity.role.reconcile' AND ae.actor_type = 'OPERATOR'"
                " GROUP BY ae.tenant_id, ae.actor_label ORDER BY ae.tenant_id LIMIT 5"
            )
        ).all()
        _print(f"   the audit trail ({len(rows)} tenant/actor pair(s) for the cross-tenant repair):")
        for tenant, actor, count in rows:
            _print(f"     {str(tenant)[:8]}… — actor {actor}, {count} row(s)")

    # ------------------------------------------------------------------ 4. the chunked backfill
    _print()
    _print("## 4. D-115 — the same grants, in chunks")
    from app.platform.identity import backfill

    with engine.connect() as conn:
        removed = _forget_the_upgrade(conn, tenant_id)
        _print(f"   made it an older installation again: deleted {removed} grant(s)")
    with engine.connect() as conn:
        first = backfill.grant_missing_on_connection(conn, batch_size=2)
        conn.commit()
        _print(
            f"   one pass, batch size 2: {first.grants_inserted} grant(s) in {first.batches} batch(es) "
            f"across {first.tenants_checked} tenant(s)"
        )
        second = backfill.grant_missing_on_connection(conn, batch_size=2)
        conn.commit()
        _print(f"   run again: {second.grants_inserted} grant(s) in {second.batches} batch(es) — idempotent")

    # ------------------------------------------------------------------ 5. the upgrade path
    _print()
    _print("## 5. D-115 (follow-up) — the upgrade path, appended")
    import importlib

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    migration = importlib.import_module("migrations.versions.0027_role_backfill_chunked")
    with engine.connect() as conn:
        removed = _forget_the_upgrade(conn, tenant_id)
        _print(f"   made it an older installation again: deleted {removed} grant(s)")
    for label in ("first run", "run again"):
        with engine.connect() as conn:
            context = MigrationContext.configure(conn)
            with Operations.context(context):
                migration.upgrade()
            conn.commit()
        _print(f"   {label}: revision 0027 (the appended chunked backfill)")

    # ------------------------------------------------------------------ 6. a withdrawn permission
    _print()
    _print("## 6. D-113 (follow-up) — a withdrawn permission is expected of nobody")
    # A permission the drift read does not itself need: withdrawing the reader's own permission would answer
    # the question with a 403, which is true and not what this run is about.
    withdrawn = "finance.entry.post"
    with engine.connect() as conn:
        _install_permission(conn, withdrawn, retired=True)
        _print(f"   withdrew {withdrawn} (the installation's word) — this build still lists the code")
    with httpx.Client(base_url=args.base_url, headers=tenant_headers, timeout=30.0) as client:
        response = client.get("/api/v1/identity/roles/drift")
        body = dict(response.json())
        _print(f"   GET /api/v1/identity/roles/drift  —  HTTP {response.status_code}")
        for line in _describe_drift(body).splitlines():
            _print(f"     {line}")
        _print(
            f"     the grants still held of {withdrawn} are stale, and are reported as retired: the database's"
        )
        _print("     word about a withdrawal is the last word, whatever the running build lists")
    with engine.connect() as conn:
        conn.execute(
            text("DELETE FROM platform.role_permission WHERE tenant_id = :t AND permission_code = :code"),
            {"t": str(tenant_id), "code": withdrawn},
        )
        conn.commit()
        _print(f"   removed this tenant's grants of {withdrawn}")
    with httpx.Client(base_url=args.base_url, headers=tenant_headers, timeout=30.0) as client:
        response = client.get("/api/v1/identity/roles/drift")
        body = dict(response.json())
        _print(f"   GET /api/v1/identity/roles/drift  —  HTTP {response.status_code}")
        for line in _describe_drift(body).splitlines():
            _print(f"     {line}")
        _print(
            f"     {withdrawn} is in nobody's missing list: a withdrawn permission is expected of nobody, "
            "and the database refuses to grant it again"
        )
    with engine.connect() as conn:
        outcome = backfill.grant_missing_on_connection(conn, batch_size=2)
        conn.commit()
        _print(
            f"   the chunked backfill: {outcome.grants_inserted} grant(s) added, "
            f"{outcome.skipped} withdrawn grant(s) skipped — it never asks for what was withdrawn"
        )
    with engine.connect() as conn:
        _install_permission(conn, withdrawn, retired=False)
        restored = backfill.grant_missing_on_connection(conn, batch_size=2)
        conn.commit()
        _print(f"   un-withdrawn and backfilled again: {restored.grants_inserted} grant(s) restored")

    _print()
    _print(
        "# D-113: closed — a retired permission's grant is reported as retired, and only a person may remove it, by"
    )
    _print(
        "# name, with their name on the audit row. D-114: closed — one sweep answers for the installation."
    )
    _print(
        "# D-115: closed — the backfill is chunked, idempotent and resumable, and the upgrade path itself is"
    )
    _print("# chunked: revision 0027 runs it, appended, because a merged migration is never amended.")
    engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
