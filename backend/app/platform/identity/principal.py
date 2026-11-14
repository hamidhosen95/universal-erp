"""The authenticated caller, as the rest of the application sees it."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

HUMAN = "HUMAN"
AI = "AI"
OPERATOR = "OPERATOR"


@dataclass(frozen=True)
class Principal:
    """A verified identity. Never constructed from unverified input."""

    tenant_id: uuid.UUID | None
    user_id: uuid.UUID | None
    email: str
    roles: tuple[str, ...] = ()
    permissions: frozenset[str] = field(default_factory=frozenset)
    actor_type: str = HUMAN
    must_change_password: bool = False

    @property
    def is_ai(self) -> bool:
        return self.actor_type == AI

    @property
    def is_operator(self) -> bool:
        return self.actor_type == OPERATOR

    def has(self, permission: str) -> bool:
        return permission in self.permissions


__all__ = ["AI", "HUMAN", "OPERATOR", "Principal"]
