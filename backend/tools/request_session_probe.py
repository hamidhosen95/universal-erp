"""Could one request share one transaction? (epic E37, ADR-0046) — an experiment, not production code.

E36 left the platform paying for **two sessions** on every authenticated request: the one that resolves the token's
subject, and the one the route's service opens a moment later. Each sets the tenant context with its own
`SELECT set_config`, so a four-statement request carries two statements that say the same thing. D-119 asked whether the
route could borrow the principal's session. ADR-0045 refused on principle — services open their own commit boundary, and
the approval kernel and the ledger depend on where a transaction ends — and left the question to an epic that could
measure it.

This is that measurement. It runs the **real application**, in-process, over the real book, in two configurations:

* ``per-service`` — what ships today: every `tenant_session` is its own session and its own transaction;
* ``shared`` — the alternative: one session per request, opened by middleware, joined by every `tenant_session`
  (including the authentication one), committed when the response is ready and rolled back if any exception passed
  through the session on the way.

The `shared` configuration is installed by rebinding `tenant_session` in the modules that imported it by name — a real
implementation would edit that one function instead; the rebinding exists because a prototype cannot. The three
semantic probes below are the part that matters: a saved millisecond is easy to show, an unchanged *meaning* is not.

    python tools/request_session_probe.py
"""

from __future__ import annotations

import contextlib
import datetime
import statistics
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.platform.api.deps import get_principal
from tools.load_ledger import _print

CONFIGURATIONS = ("per-service", "shared")
ROUNDS = 8


# --------------------------------------------------------------------------- what we count
@dataclass
class Tally:
    statements: list[str] = field(default_factory=list)
    commits: int = 0

    def reset(self) -> None:
        self.statements.clear()
        self.commits = 0

    @property
    def set_configs(self) -> int:
        return sum(1 for s in self.statements if s.startswith("SELECT set_config"))


def _engine() -> Any:
    from app.platform.db import engine as engine_module

    return engine_module._app_engine


@contextlib.contextmanager
def counting(tally: Tally) -> Iterator[None]:
    engine = _engine()

    def record(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
        tally.statements.append(" ".join(statement.split()))

    def committed(_conn: Any) -> None:
        # The DBAPI-level commit: one per transaction that actually reached PostgreSQL. `Session.after_commit` fires
        # twice for these sessions (`session.begin()` commits, then `session_scope` commits again), which would double
        # every count and hide exactly the number this probe is about.
        tally.commits += 1

    event.listen(engine, "before_cursor_execute", record)
    event.listen(engine, "commit", committed)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", record)
        event.remove(engine, "commit", committed)


# --------------------------------------------------------------------------- the alternative
_CURRENT: Any = None


@dataclass
class RequestContext:
    session: Session
    tenant_id: uuid.UUID | None = None
    poisoned: bool = False


def _install_shared_sessions() -> Callable[[], None]:
    """One session per request; every `tenant_session` joins it. Returns the undo."""
    import sys as _sys

    from app.platform.db import tenancy
    from app.platform.db.engine import _require, _app_sessionmaker
    from app.platform.errors import AppError, ErrorCode

    global _CURRENT
    from contextvars import ContextVar

    _CURRENT = ContextVar("probe_request", default=None)
    original = tenancy.tenant_session

    @contextlib.contextmanager
    def shared(tenant_id: uuid.UUID, actor: Any = None) -> Iterator[Session]:
        ctx: RequestContext | None = _CURRENT.get()
        if ctx is None:  # outside a request (a scheduler, a job): behave exactly as today
            with original(tenant_id, actor) as session:
                yield session
            return
        session = ctx.session
        if not session.in_transaction():
            session.begin()
            tenancy.set_tenant_context(session, tenant_id)
            ctx.tenant_id = tenant_id
            if actor is not None:
                tenancy.set_actor_context(session, actor.user_id, actor.actor_type)
        elif ctx.tenant_id is not None and ctx.tenant_id != tenant_id:
            raise AppError(ErrorCode.TENANT_REQUIRED, "one request cannot span two tenants")
        try:
            yield session
        except BaseException:
            # An exception passed through the session. The route may still produce a 4xx and the middleware will still
            # see a response, so the only place that can remember "do not commit this" is here.
            ctx.poisoned = True
            raise

    class Middleware:  # ASGI, so the context is set in the same task the route runs in
        def __init__(self, app: Any) -> None:
            self.app = app

        async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
            if scope["type"] != "http":
                await self.app(scope, receive, send)
                return
            session = _require(_app_sessionmaker, "app sessionmaker")()
            ctx = RequestContext(session=session)
            token = _CURRENT.set(ctx)
            try:
                await self.app(scope, receive, send)
                if session.in_transaction():
                    if ctx.poisoned:
                        session.rollback()
                    else:
                        session.commit()
            except BaseException:
                if session.in_transaction():
                    session.rollback()
                raise
            finally:
                _CURRENT.reset(token)
                session.close()

    rebinds: list[tuple[Any, str, Any]] = []
    for name, module in list(_sys.modules.items()):
        if getattr(module, "tenant_session", None) is original:
            rebinds.append((module, "tenant_session", original))
            setattr(module, "tenant_session", shared)
    tenancy.tenant_session = shared  # type: ignore[assignment]
    rebinds.append((tenancy, "tenant_session", original))
    _MIDDLEWARE[0] = Middleware

    def undo() -> None:
        for module, attr, value in rebinds:
            setattr(module, attr, value)
        _MIDDLEWARE[0] = None

    return undo


_MIDDLEWARE: list[Any] = [None]


# --------------------------------------------------------------------------- the book and the caller
def _tenant_and_user(slug: str) -> tuple[uuid.UUID, uuid.UUID]:
    from sqlalchemy import create_engine

    from app.platform.config import get_settings

    settings = get_settings()
    admin = create_engine(str(settings.database_admin_url), future=True)
    with admin.connect() as conn:
        tenant_id = conn.execute(text("SELECT id FROM platform.tenant WHERE slug = :s"), {"s": slug}).scalar()
        if tenant_id is None:
            raise SystemExit(f"no tenant with slug {slug!r}")
        user_id = conn.execute(
            text("SELECT id FROM platform.app_user WHERE tenant_id = :t ORDER BY created_at LIMIT 1"),
            {"t": str(tenant_id)},
        ).scalar()
    admin.dispose()
    return tenant_id, user_id


def _principal(tenant_id: uuid.UUID, user_id: uuid.UUID) -> Any:
    from app.platform.identity.permissions import Permission
    from app.platform.identity.principal import HUMAN, Principal

    return Principal(
        tenant_id=tenant_id,
        user_id=user_id,
        email="load@acme.test",
        roles=("OWNER",),
        permissions=frozenset(Permission),
        actor_type=HUMAN,
    )


def _token(tenant_id: uuid.UUID, user_id: uuid.UUID) -> str:
    """A real bearer token: the request authenticates through get_principal, or the measurement measures nothing."""
    from app.platform.config import get_settings
    from app.platform.identity.permissions import Permission
    from app.platform.identity.tokens import issue_access_token

    return issue_access_token(
        settings=get_settings(),
        user_id=user_id,
        tenant_id=tenant_id,
        email="load@acme.test",
        roles=["OWNER"],
        permissions=[permission.value for permission in Permission],
        actor_type="HUMAN",
    ).token


def _build_app(tenant_id: uuid.UUID) -> Any:
    """The real application, plus three probe routes that do what no product route does on purpose."""
    from fastapi import FastAPI

    from app.main import create_app
    from app.platform.errors import AppError, ErrorCode
    from app.platform.identity import service as identity

    app: FastAPI = create_app()
    seen: dict[str, Any] = {}

    def _new_user(tag: str) -> Any:
        return identity.create_user(
            tenant_id=tenant_id,
            email=f"probe-{tag}-{uuid.uuid4().hex[:10]}@acme.test",
            display_name=f"Probe {tag}",
            actor_type="HUMAN",
            role_codes=["MEMBER"],
            password="probe-password-value",
            actor=None,
        )[0]

    @app.get("/probe/two-reads", include_in_schema=False, dependencies=[Depends(get_principal)])
    def two_reads() -> dict[str, int]:
        """Two service calls in one request, deliberately the same cheap read twice.

        The point is the *session*, not the query: today this opens two more transactions, shared it opens none.
        """
        return {
            "roles_1": len(identity.list_roles(tenant_id)),
            "roles_2": len(identity.list_roles(tenant_id)),
        }

    @app.post("/probe/two-writes", include_in_schema=False, dependencies=[Depends(get_principal)])
    def two_writes() -> dict[str, str]:  # two services, one request
        first, second = _new_user("a"), _new_user("b")
        seen["two"] = (first.id, second.id)
        return {"first": str(first.id), "second": str(second.id)}

    @app.post("/probe/write-then-raise", include_in_schema=False, dependencies=[Depends(get_principal)])
    def write_then_raise() -> dict[str, str]:
        user = _new_user("raise")
        seen["raise"] = user.id
        raise AppError(ErrorCode.VALIDATION_FAILED, "the request fails after the write")

    @app.post("/probe/write-then-catch", include_in_schema=False, dependencies=[Depends(get_principal)])
    def write_then_catch() -> dict[str, Any]:
        user = _new_user("catch")
        seen["catch"] = user.id
        try:  # a route that recovers from a service failure and still answers 200
            identity.create_user(
                tenant_id=tenant_id,
                email="probe-dup@acme.test",
                display_name="First",
                actor_type="HUMAN",
                role_codes=["MEMBER"],
                password="probe-password-value",
                actor=None,
            )
            identity.create_user(
                tenant_id=tenant_id,
                email="probe-dup@acme.test",
                display_name="Second",
                actor_type="HUMAN",
                role_codes=["MEMBER"],
                password="probe-password-value",
                actor=None,
            )
        except AppError as exc:
            return {"first": str(user.id), "recovered_from": exc.code.value}
        return {"first": str(user.id), "recovered_from": None}

    app.state.probe_seen = seen
    return app


def _exists(user_id: uuid.UUID) -> bool:
    from sqlalchemy import create_engine

    from app.platform.config import get_settings

    admin = create_engine(str(get_settings().database_admin_url), future=True)
    with admin.connect() as conn:
        found = conn.execute(
            text("SELECT count(*) FROM platform.app_user WHERE id = :i"), {"i": str(user_id)}
        ).scalar()
    admin.dispose()
    return bool(found)


# --------------------------------------------------------------------------- one configuration
def _measure(config: str, *, tenant: str, rounds: int) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    from app.platform.config import get_settings
    from app.platform.db.engine import init_engines

    settings = get_settings()
    init_engines(settings)
    tenant_id, user_id = _tenant_and_user(tenant)
    app = _build_app(tenant_id)
    token = _token(tenant_id, user_id)

    undo = None
    if config == "shared":
        undo = _install_shared_sessions()
        app.add_middleware(_MIDDLEWARE[0])

    today = datetime.date.today()
    year_start = datetime.date(today.year, 1, 1)
    reads = (
        ("GET /tenancy/settings", "/api/v1/tenancy/settings"),
        ("GET /probe/two-reads (2 services)", "/probe/two-reads"),
        ("GET /finance/trial-balance", f"/api/v1/finance/trial-balance?as_of={today}"),
        (
            "GET /finance/accounts/1001/ledger",
            f"/api/v1/finance/accounts/1001/ledger?start={year_start}&end={today}",
        ),
    )
    rows: list[dict[str, Any]] = []
    semantics: list[dict[str, str]] = []
    tally = Tally()
    try:
        with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as client:
            for name, path in reads:
                client.get(path)
                samples: list[float] = []
                counts: list[int] = []
                set_configs: list[int] = []
                commits: list[int] = []
                for _ in range(rounds):
                    tally.reset()
                    with counting(tally):
                        started = time.perf_counter()
                        response = client.get(path)
                        samples.append((time.perf_counter() - started) * 1000)
                    if response.status_code != 200:
                        raise SystemExit(f"{name} answered {response.status_code}: {response.text[:200]}")
                    counts.append(len(tally.statements))
                    set_configs.append(tally.set_configs)
                    commits.append(tally.commits)
                rows.append(
                    {
                        "name": name,
                        "statements": round(statistics.median(counts)),
                        "set_configs": round(statistics.median(set_configs)),
                        "commits": round(statistics.median(commits)),
                        "p50": statistics.median(samples),
                    }
                )

            # ---- the semantics: what a second service, a failure and a recovery do to a write
            tally.reset()
            with counting(tally):
                response = client.post("/probe/two-writes")
            both = response.json()
            semantics.append(
                {
                    "probe": "two writes, one request",
                    "status": str(response.status_code),
                    "commits": str(tally.commits),
                    "outcome": f"both present: {_exists(uuid.UUID(both['first'])) and _exists(uuid.UUID(both['second']))}",
                }
            )

            tally.reset()
            with counting(tally):
                response = client.post("/probe/write-then-raise")
            seen = app.state.probe_seen["raise"]
            semantics.append(
                {
                    "probe": "a write, then the request fails (4xx)",
                    "status": str(response.status_code),
                    "commits": str(tally.commits),
                    "outcome": f"write survives: {_exists(seen)}",
                }
            )

            tally.reset()
            with counting(tally):
                response = client.post("/probe/write-then-catch")
            seen = app.state.probe_seen["catch"]
            semantics.append(
                {
                    "probe": "a write, then a caught failure, 200",
                    "status": str(response.status_code),
                    "commits": str(tally.commits),
                    "outcome": f"write survives: {_exists(seen)}",
                }
            )
    finally:
        if undo is not None:
            undo()
    return rows, semantics


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", default="load-api")
    parser.add_argument("--rounds", type=int, default=ROUNDS)
    args = parser.parse_args(argv)

    from app.platform.config import get_settings

    settings = get_settings()
    _print("# Could one request share one transaction? (epic E37, ADR-0046)\n")
    _print(f"# tenant `{args.tenant}` · {settings.env} · in-process ASGI · {args.rounds} calls per route\n")
    _print(
        "# per-service = what ships today; shared = one session per request, joined by every tenant_session\n"
    )

    results: dict[str, tuple[list[dict[str, Any]], list[dict[str, str]]]] = {}
    for config in CONFIGURATIONS:
        results[config] = _measure(config, tenant=args.tenant, rounds=args.rounds)

    _print("## What a read costs, by configuration\n")
    _print(
        "| route | per-service: statements / set_config / commits / p50 ms "
        "| shared: statements / set_config / commits / p50 ms |"
    )
    _print("|---|---|---|")
    for per, shared in zip(results["per-service"][0], results["shared"][0], strict=True):
        left = f"{per['statements']} / {per['set_configs']} / {per['commits']} / {per['p50']:.2f}"
        right = (
            f"{shared['statements']} / {shared['set_configs']} / {shared['commits']} / {shared['p50']:.2f}"
        )
        _print(f"| {per['name']} | {left} | {right} |")
    _print("")

    _print("## What it would mean (the three probes)\n")
    _print("| probe | per-service | shared |")
    _print("|---|---|---|")
    for per, shared in zip(results["per-service"][1], results["shared"][1], strict=True):
        _print(
            f"| {per['probe']} | {per['status']}, {per['outcome']} | {shared['status']}, {shared['outcome']} |"
        )
    _print("")
    _print("RESULT: measured")
    return 0


if __name__ == "__main__":
    sys.exit(main())
