"""Does every system role still hold what the catalogue says it holds? (epic E34, ADR-0043; epic E44, ADR-0053)

E29 found this defect while writing something else and named it D-106: **`seed_system_roles` runs once, at
provisioning**. A tenant provisioned in February keeps February's grants forever, so the release that adds a
permission — `finance.ledger.verify` in E29, `platform.notification.replay` in E27, every one of E24's and E26's —
teaches the running code about a permission that **no role in an existing installation holds**. The route answers 403,
the operator reads "permission is required", and the permission exists everywhere except on the role that should have
it. A fresh database never shows it, which is why it survived five releases.

The defect has two halves and this module is both:

* `plan(tenant)` — a **read**. It compares what `SYSTEM_ROLES` says each system role holds with what the tenant's rows
  actually say, and returns the difference. It repairs nothing, and it is what the nightly job reports.
* `apply(tenant, actor)` — the **repair**. It inserts the missing grants and audits every one with the person who asked
  for it. A repair that changed somebody's authority without naming them is not a repair.

Neither touches a tenant's own roles: a custom role belongs to the tenant, and the platform has no opinion about it.

**E44 adds the third door, and the classification that makes it possible (D-113).** `unexpected` — a grant naming a
permission the catalogue does not have — used to be one undifferentiated list, and nothing could act on it. It is now
two kinds, and the difference is the whole of the decision:

* **retired** — this installation withdrew the code on purpose (`platform.permission.retired_at`), so the grant is dead
  authority that a person may remove by naming it (`revoke_grants`);
* **unknown** — this build has never heard of the code, which usually means a *newer* release seeded it. The platform
  will not remove it: an old build that deletes a permission it has never seen is a rolling-deploy outage.

Neither is ever removed by a reconciliation, a job or a migration. A removal is a decision, it has a person's name on
it, and it is audited one grant at a time.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.platform.audit import service as audit
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.models import PermissionRecord, Role, RolePermission
from app.platform.identity.permissions import SYSTEM_ROLES, Permission
from app.platform.identity.principal import Principal


@dataclass(frozen=True)
class RoleGap:
    """One system role and the catalogue permissions it does not hold."""

    role_code: str
    missing: tuple[str, ...]
    unexpected: tuple[str, ...] = ()
    #: Of `unexpected`: the codes this installation retired (epic E44, ADR-0053).
    retired: tuple[str, ...] = ()
    #: Of `unexpected`: the codes this build has never heard of, which may belong to a newer release.
    unknown: tuple[str, ...] = ()


@dataclass(frozen=True)
class DriftReport:
    """What one tenant's system roles hold against what the catalogue grants them.

    `roles_checked` and `permissions_expected` are here so that a healthy answer can be told apart from an empty one:
    a reconciler that looked at nothing and a reconciler that found nothing must not read the same in a job history.
    """

    tenant_id: uuid.UUID
    roles_checked: int
    permissions_expected: int
    gaps: tuple[RoleGap, ...]

    @property
    def consistent(self) -> bool:
        return not self.gaps

    @property
    def missing_count(self) -> int:
        return sum(len(gap.missing) for gap in self.gaps)

    @property
    def unexpected_count(self) -> int:
        """Grants naming a permission the catalogue does not grant this role — retired or unknown."""
        return sum(len(gap.unexpected) for gap in self.gaps)

    @property
    def retired_count(self) -> int:
        """Of the unexpected grants, the ones this installation retired: dead authority, removable by a person."""
        return sum(len(gap.retired) for gap in self.gaps)

    @property
    def unknown_count(self) -> int:
        """Of the unexpected grants, the ones this build has never heard of: not removable on this build's word."""
        return sum(len(gap.unknown) for gap in self.gaps)

    def describe(self) -> str:
        if self.consistent:
            return f"{self.roles_checked} system role(s) hold all {self.permissions_expected} catalogue permission(s)"
        parts = [f"{gap.role_code}: {', '.join(gap.missing)}" for gap in self.gaps if gap.missing]
        detail = f"{self.missing_count} missing grant(s) — " + "; ".join(parts)
        stale = [f"{gap.role_code}: {', '.join(gap.retired)}" for gap in self.gaps if gap.retired]
        if stale:
            detail += f"; {self.retired_count} retired grant(s) — " + "; ".join(stale)
        unknown = [f"{gap.role_code}: {', '.join(gap.unknown)}" for gap in self.gaps if gap.unknown]
        if unknown:
            detail += f"; {self.unknown_count} unknown grant(s) — " + "; ".join(unknown)
        return detail


@dataclass(frozen=True)
class RevokedGrant:
    """One grant that left, by name, because a person asked for it."""

    role_code: str
    permission_code: str


def _expected() -> dict[str, set[str]]:
    return {
        code: {str(permission) for permission in permissions}
        for code, (_name, permissions) in SYSTEM_ROLES.items()
    }


@dataclass(frozen=True)
class _RoleState:
    """One role in the tenant: what it holds, and which of its grants this installation withdrew.

    `retired` is the subset of `permissions` the installation has withdrawn. It rides along with the grant in the
    same statement — `platform.permission` is a global catalogue with no row-level policy, so a left join costs no
    extra round trip (epic E44 follow-up, ADR-0053).
    """

    role_id: uuid.UUID
    is_system: bool
    permissions: frozenset[str]
    retired: frozenset[str]


def _roles(session: Session, tenant_id: uuid.UUID) -> dict[str, _RoleState]:
    """Every role in the tenant, whether it is a system one, and the permissions it holds.

    The catalogue is compared against the **system** roles only — a custom role belongs to the tenant, and the platform
    has no opinion about what it should hold. A *retired* permission is different: the catalogue withdrew it, so a
    grant naming it is dead authority wherever it sits, and the tenant's own roles are looked at for that too.
    """
    roles: dict[str, _RoleState] = {}
    for role_id, code, is_system in session.execute(
        select(Role.id, Role.code, Role.is_system).where(Role.tenant_id == tenant_id)
    ).all():
        roles[code] = _RoleState(
            role_id=role_id,
            is_system=bool(is_system),
            permissions=frozenset(),
            retired=frozenset(),
        )
    held: dict[str, set[str]] = {}
    withdrawn: dict[str, set[str]] = {}
    for code, permission, retired_at in session.execute(
        select(Role.code, RolePermission.permission_code, PermissionRecord.retired_at)
        .join(RolePermission, RolePermission.role_id == Role.id)
        .outerjoin(PermissionRecord, PermissionRecord.code == RolePermission.permission_code)
        .where(Role.tenant_id == tenant_id)
    ).all():
        if code not in roles:
            continue
        held.setdefault(code, set()).add(str(permission))
        if retired_at is not None:
            withdrawn.setdefault(code, set()).add(str(permission))
    return {
        code: _RoleState(
            role_id=state.role_id,
            is_system=state.is_system,
            permissions=frozenset(held.get(code, set())),
            retired=frozenset(withdrawn.get(code, set())),
        )
        for code, state in roles.items()
    }


def _retired_codes(session: Session) -> set[str]:
    """The codes this installation has retired (epic E44, ADR-0053)."""
    rows = session.execute(
        select(PermissionRecord.code).where(PermissionRecord.retired_at.is_not(None))
    ).all()
    return {str(code) for (code,) in rows}


def _compare(session: Session, tenant_id: uuid.UUID) -> tuple[DriftReport, dict[str, uuid.UUID]]:
    expected = _expected()
    roles = _roles(session, tenant_id)
    catalogue = {permission for permissions in expected.values() for permission in permissions}
    gaps: list[RoleGap] = []
    role_ids: dict[str, uuid.UUID] = {}
    for code, state in roles.items():
        role_ids[code] = state.role_id
        want = expected.get(code, set()) if state.is_system else set()
        missing = tuple(sorted(want - state.permissions))
        # A grant this installation withdrew is stale authority **whatever the build's catalogue says**: the database
        # is the authority for what was withdrawn (ADR-0053), so a code that is both live in the build and retired in
        # the installation is reported as retired, not as expected.
        stale = (state.permissions - catalogue) | state.retired
        unexpected = tuple(sorted(stale))
        if missing or unexpected:
            gaps.append(
                RoleGap(
                    role_code=code,
                    missing=missing,
                    unexpected=unexpected,
                    retired=tuple(sorted(state.retired)),
                    unknown=tuple(sorted(stale - state.retired)),
                )
            )
    # A withdrawn permission is expected of nobody: it must not be reported as missing, and a repair must not try to
    # grant it (the database refuses that grant). The retirement list is therefore read only when something is
    # missing — a healthy tenant pays nothing for it, and the grants' own retirement marks came with the grants.
    if any(gap.missing for gap in gaps):
        withdrawn = _retired_codes(session)
        if withdrawn:
            gaps = [
                RoleGap(
                    role_code=gap.role_code,
                    missing=tuple(code for code in gap.missing if code not in withdrawn),
                    unexpected=gap.unexpected,
                    retired=gap.retired,
                    unknown=gap.unknown,
                )
                for gap in gaps
            ]
            gaps = [gap for gap in gaps if gap.missing or gap.unexpected]
    report = DriftReport(
        tenant_id=tenant_id,
        roles_checked=sum(1 for state in roles.values() if state.is_system),
        permissions_expected=len(catalogue),
        gaps=tuple(gaps),
    )
    return report, role_ids


def plan(tenant_id: uuid.UUID) -> DriftReport:
    """What is missing, without changing anything. The read the nightly job makes."""
    with tenant_session(tenant_id) as session:
        report, _ids = _compare(session, tenant_id)
    return report


def apply(
    tenant_id: uuid.UUID,
    *,
    actor: Principal | None = None,
    correlation_id: str | None = None,
) -> DriftReport:
    """Grant every missing catalogue permission to the tenant's system roles, and audit each one.

    Only the missing grants are inserted, only on system roles, and each one is audited with the person who asked.
    A repair that changed somebody's authority without naming them is not a repair.
    """
    with tenant_session(tenant_id) as session:
        report, role_ids = _compare(session, tenant_id)
        if report.consistent:
            return report
        for gap in report.gaps:
            if not gap.missing:
                continue
            role_id = role_ids[gap.role_code]
            for permission in gap.missing:
                session.add(RolePermission(tenant_id=tenant_id, role_id=role_id, permission_code=permission))
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action="identity.role.reconcile",
                entity_type="role",
                entity_id=role_id,
                correlation_id=correlation_id,
                detail={"role": gap.role_code, "granted": list(gap.missing)},
            )
    return report


def revoke_grants(
    tenant_id: uuid.UUID,
    grants: Sequence[tuple[str, str]],
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> list[RevokedGrant]:
    """Remove named grants of **retired** permissions, and audit each one (epic E44, ADR-0053, closing D-113).

    The person names what goes; the platform decides whether it may. A grant of a live permission is refused (that is
    not this door), a code this build has never heard of is refused (it may belong to a newer release), and a grant that
    is not there is reported as absent rather than treated as a failure. The deletion itself is the database's:
    `platform.revoke_retired_grant` is the only place in the product where a grant is deleted, and the runtime role
    holds no DELETE of its own.

    All or nothing: every named grant is checked before the first one is removed, so a request that names one
    impossible grant removes nothing at all.
    """
    if not grants:
        return []
    with tenant_session(tenant_id) as session:
        roles = {
            code: role_id
            for role_id, code in session.execute(
                select(Role.id, Role.code).where(Role.tenant_id == tenant_id)
            ).all()
        }
        retired = _retired_codes(session)
        build_catalogue = {str(permission) for permission in Permission}

        planned: list[tuple[str, uuid.UUID, str]] = []
        for role_code, permission_code in grants:
            role_id = roles.get(role_code)
            if role_id is None:
                raise AppError(ErrorCode.ROLE_UNKNOWN, f"unknown role: {role_code}")
            # The database's word comes first: a permission this installation withdrew is dead authority, and a
            # person may remove it whether or not this build still lists the code — the build and the installation
            # must not be able to disagree about what was withdrawn. Then the build's catalogue: a live permission is
            # not removed through this door. A code that is neither belongs to a release this build has never seen,
            # and an old build that deletes it is a rolling-deploy outage.
            if permission_code in retired:
                reason = ""
            elif permission_code in build_catalogue:
                reason = "live-permission"
            else:
                reason = "unknown-code"
            if reason:
                raise AppError(
                    ErrorCode.PERMISSION_NOT_RETIRED,
                    f"permission '{permission_code}' is not a retired permission, so this door will not remove it"
                    + (
                        "; this build has never heard of the code, and it may belong to a newer release"
                        if reason == "unknown-code"
                        else "; a live permission is not removed through this door"
                    ),
                    extra={"role": role_code, "permission": permission_code, "reason": reason},
                )
            planned.append((role_code, role_id, permission_code))

        revoked: list[RevokedGrant] = []
        for role_code, role_id, permission_code in planned:
            removed = session.execute(
                text("SELECT platform.revoke_retired_grant(:tenant, :role, :permission)"),
                {"tenant": str(tenant_id), "role": str(role_id), "permission": permission_code},
            ).scalar()
            if removed:
                revoked.append(RevokedGrant(role_code=role_code, permission_code=permission_code))
                audit.record(
                    session,
                    tenant_id=tenant_id,
                    principal=actor,
                    action="identity.role.grant.revoke",
                    entity_type="role",
                    entity_id=role_id,
                    correlation_id=correlation_id,
                    detail={"role": role_code, "permission": permission_code},
                )
    return revoked


__all__ = ["DriftReport", "RevokedGrant", "RoleGap", "apply", "plan", "revoke_grants"]
