"""The inbox and the delivery log (epic E12).

Two routes a person uses and one an operator uses:

* `GET /platform/notifications` is **your** inbox: the in-app deliveries addressed to you. It is scoped
  by `principal.user_id`, not by a query parameter, so there is no way to ask for somebody else's.
* `POST /platform/notifications/{id}/read` is the read mark, which belongs to the recipient — the
  database refuses it on anyone else's behalf even if this module is bypassed.
* `GET /platform/notification-deliveries` is the operational view: what was sent, and — the reason it
  exists — what **could not be**. It enumerates who was told what, which is a fact about people, so
  `platform.notification.monitor` is human-only (ADR-0008, ADR-0021).
* `POST /platform/notification-deliveries/{id}/replay` (epic E27) is the door out of the dead-letter state: an
  email the transport buried goes back in the queue, once more, on a person's say-so. It carries its own
  human-only permission — seeing that an alarm was lost is monitoring, mailing everybody again is an act.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.platform.api.deps import require_permission
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from app.platform.notifications import service
from app.platform.notifications.schemas import DeliveryRead

router = APIRouter(tags=["notifications"])


def _tenant(principal: Principal) -> uuid.UUID:
    if principal.tenant_id is None:
        raise AppError(ErrorCode.AUTH_FORBIDDEN, "this credential is not acting inside a tenant")
    return principal.tenant_id


def _me(principal: Principal) -> uuid.UUID:
    """The inbox is addressed to a *person*; a credential without a user profile has no inbox."""
    if principal.user_id is None:
        raise AppError(ErrorCode.AUTH_FORBIDDEN, "this credential has no user profile")
    return principal.user_id


@router.get(
    "/platform/notifications",
    response_model=list[DeliveryRead],
    summary="Your inbox: the messages addressed to you, newest first",
)
def inbox(
    principal: Annotated[Principal, Depends(require_permission(Permission.NOTIFICATION_READ))],
    unread_only: bool = False,
    limit: int = 50,
) -> list[DeliveryRead]:
    return service.inbox(_tenant(principal), _me(principal), unread_only=unread_only, limit=limit)


@router.post(
    "/platform/notifications/{delivery_id}/read",
    response_model=DeliveryRead,
    summary="Mark one of your messages read",
)
def mark_read(
    delivery_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_permission(Permission.NOTIFICATION_READ))],
) -> DeliveryRead:
    return service.mark_read(_tenant(principal), _me(principal), delivery_id, actor=principal)


@router.get(
    "/platform/notification-deliveries",
    response_model=list[DeliveryRead],
    summary="Every delivery in the tenant, including the ones that never arrived (human-only)",
)
def deliveries(
    principal: Annotated[Principal, Depends(require_permission(Permission.NOTIFICATION_MONITOR))],
    status: str | None = None,
    limit: int = 100,
) -> list[DeliveryRead]:
    return service.deliveries(_tenant(principal), status=status, limit=limit)


@router.post(
    "/platform/notification-deliveries/{delivery_id}/replay",
    response_model=DeliveryRead,
    summary="Put a buried delivery back in the queue, once (human-only)",
)
def replay(
    delivery_id: uuid.UUID,
    principal: Annotated[Principal, Depends(require_permission(Permission.NOTIFICATION_REPLAY))],
) -> DeliveryRead:
    return service.replay(_tenant(principal), delivery_id, actor=principal)
