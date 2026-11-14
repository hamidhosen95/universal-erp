"""Permission catalogue and system role definitions (ADR-0008).

The same catalogue is seeded into `platform.permission` by
`backend/sql/40_seed_permissions.sql`; `tests/unit/test_permission_catalogue.py`
fails if the two ever disagree.
"""

from __future__ import annotations

from enum import StrEnum


class Permission(StrEnum):
    """Every permission the platform currently understands."""

    TENANT_READ = "tenancy.tenant.read"
    TENANT_MANAGE = "tenancy.tenant.manage"
    SETTINGS_WRITE = "tenancy.settings.write"
    USER_READ = "identity.user.read"
    USER_MANAGE = "identity.user.manage"
    ROLE_READ = "identity.role.read"
    ROLE_MANAGE = "identity.role.manage"
    AUDIT_READ = "audit.event.read"
    AUDIT_EXPORT = "audit.event.export"


#: Permissions an AI actor may never hold. ADR-0008: AI drafts; humans decide.
#: Enforced in three places on purpose — token issue, request authorisation, and a
#: database trigger that refuses the grant itself.
HUMAN_ONLY: frozenset[Permission] = frozenset(
    {
        Permission.TENANT_MANAGE,
        Permission.SETTINGS_WRITE,
        Permission.USER_MANAGE,
        Permission.ROLE_MANAGE,
        Permission.AUDIT_EXPORT,
    }
)

READ_ONLY: frozenset[Permission] = frozenset(p for p in Permission if p not in HUMAN_ONLY)

#: Roles created for every tenant at provisioning. `is_system` = cannot be deleted.
SYSTEM_ROLES: dict[str, tuple[str, frozenset[Permission]]] = {
    "OWNER": ("Owner", frozenset(Permission)),
    "ADMIN": (
        "Administrator",
        frozenset(p for p in Permission if p is not Permission.TENANT_MANAGE),
    ),
    "MEMBER": (
        "Member",
        frozenset({Permission.TENANT_READ, Permission.USER_READ, Permission.ROLE_READ}),
    ),
    # Grants exactly the non-human-only permissions — see HUMAN_ONLY above.
    "AI_AGENT": ("AI agent (drafting only)", READ_ONLY),
}


def is_human_only(code: str) -> bool:
    return code in HUMAN_ONLY
