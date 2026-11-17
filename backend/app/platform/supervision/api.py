"""The two routes supervision needs, and why they are two (epic E13).

`GET /health/scheduler` takes **no credentials**, because the thing that calls it is a load balancer or an
uptime monitor, and a monitor with a credential is a monitor that will one day be stopped by a rotated
secret. It answers one question — is a runner beating inside the window — with 200 when the answer is
`ok` and 503 when it is `stale` or `never`, so a probe that only looks at status codes still works.

`GET /platform/runners` is the **fleet**, and it is operator-credentialed rather than tenant-permissioned:
a runner serves every tenant, and the hostnames of the fleet are the deployment's business, not a tenant's.
No tenant token reaches this route, which is the point.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.platform.api.deps import require_platform_admin
from app.platform.identity.principal import Principal
from app.platform.supervision import service
from app.platform.supervision.schemas import RunnerRead, SchedulerHealth

#: Unprefixed, because a monitor should not have to know which version of the API is deployed to ask
#: whether anything is alive. The second router is the fleet, and it lives under the API prefix with
#: every other operator route.
health_router = APIRouter(tags=["supervision"])
router = APIRouter(tags=["supervision"])

OperatorDep = Annotated[Principal, Depends(require_platform_admin)]


@health_router.get(
    "/health/scheduler",
    response_model=SchedulerHealth,
    summary="Is a runner beating? (unauthenticated; 503 when the fleet is stale or never started)",
)
def scheduler_health(response: Response) -> SchedulerHealth:
    health = service.health()
    if health.status != "ok":
        # A monitor alerts on the status code. Returning 200 with a sad payload would make the one caller
        # this route exists for have to parse JSON to learn what it already knows how to check.
        response.status_code = 503
    return health


@router.get(
    "/platform/runners",
    response_model=list[RunnerRead],
    summary="The runner fleet and its last beat (operator credential)",
)
def fleet(principal: OperatorDep, limit: int = 50) -> list[RunnerRead]:
    return service.fleet(limit=limit)
