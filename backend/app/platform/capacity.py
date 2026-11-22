"""How much work this process will take on at once — and, since E43, how much it is carrying.

Two numbers decide how an API built this way behaves under load, and until E33 neither was a decision:

* **the connection pool** — `db_pool_size + db_max_overflow`, ten by default (E30/ADR-0039, E33/ADR-0042);
* **the handler threads** — every route in this product is a *sync* function, so Starlette runs it on anyio's worker
  thread pool, whose limit is **40** and which this application never chose. Forty handlers in front of ten connections
  means up to thirty requests holding a thread while they wait for a connection: the pool's `pool_timeout` decides their
  fate, and what a client sees depends on a number nobody picked.

`apply_handler_limit` makes the second number a setting. The default is **0**, which keeps anyio's own limit, because
`evidence/platform/capacity.txt` shows that cutting the handlers to the connections does not shorten the tail — it
lengthened it in both runs — and because the tidy fix cannot work by construction: with no more handlers than
connections, a request stops waiting *in the pool* (where `db_pool_timeout` bounds it and answers 503) and starts
waiting for a thread, where nothing bounds it and nothing can answer. `docs/adr/ADR-0044-add-processes-not-connections.md`
records the measurement and the sizing this epic adopted instead (more worker processes, ten connections each).

**E43 added the other half of the question.** Everything above says what the process *will* take; nothing said what it
*is* taking, which is why E35's sizing decision had to be made from an external sweep of `pg_stat_activity` and a wall
clock (D-117). `capacity_snapshot` now reports a `load` block — requests in flight, handler threads busy and waiting,
connections checked out of this process's own pool — so an operator, a load balancer or a test can ask a *running*
process what it is carrying instead of inferring it.

It also reports a `budget`, and `check_connection_budget` **refuses to start** a process whose configuration cannot fit
inside the server's `max_connections` (D-118): connections are allocated per worker, a `--workers 4` start multiplies
the pool four times, and nothing in the product used to notice when that arithmetic exceeded the server.

Nothing here changes what a request *does*; it only decides how many requests may be doing it, and says how many are.
"""

from __future__ import annotations

import threading

import anyio.to_thread
from anyio import CapacityLimiter

from app.platform.config import Settings


#: What the limit was when the application started. anyio's limiter can only be read from a thread that is running an
#: event loop — and a sync route is by definition not — so the startup applies the limit, reads back what anyio says,
#: and keeps the answer here for the routes that report it.
_applied: int | None = None

#: The limiter itself, captured at startup for the same reason: `current_default_thread_limiter()` needs the loop that
#: owns it, but the object it returns can be read from any thread afterwards (`borrowed_tokens`, `statistics()`).
_limiter: CapacityLimiter | None = None

#: Requests this process is handling right now: incremented when a request enters the middleware, decremented when the
#: response has been produced. It is the number that tells "busy" from "queued" — the difference between the requests
#: the server has accepted and the ones anyio has actually handed a thread.
_in_flight = 0
_in_flight_lock = threading.Lock()

#: What `check_connection_budget` found at startup, read by `GET /health/capacity`. A deployment that changes
#: `max_connections` changes it with a restart, so the answer is taken once rather than re-read per request.
_budget: dict[str, object] | None = None

#: Connections no pool of ours may claim: a migration, a `pg_dump`, a `psql` session, the monitoring agent. Five is a
#: floor rather than a promise, and it is stated here so the arithmetic in the refusal message is checkable.
OPERATOR_RESERVE = 5


def effective_handler_threads() -> int:
    """The limit anyio is enforcing, read live. Must be called from a running event loop (the lifespan, or a test)."""
    return int(anyio.to_thread.current_default_thread_limiter().total_tokens)


def apply_handler_limit(threads: int) -> int:
    """Set the worker-thread limit for the life of this process. Returns the limit now in force.

    `threads == 0` leaves anyio's default alone — the setting exists so an operator **can** bound the process, not
    because the application knows better than the measurement. It also captures the limiter object (E43), because the
    routes that report the *load* run on the other side of the boundary that makes it unreadable-by-name.
    """
    global _applied, _limiter
    limiter = anyio.to_thread.current_default_thread_limiter()
    if threads:
        limiter.total_tokens = threads
    _limiter = limiter
    _applied = int(limiter.total_tokens)
    return _applied


# ------------------------------------------------------------------ what the process is carrying (E43)
def request_started() -> None:
    """Count a request in. Called by the API's middleware, before any handler runs."""
    global _in_flight
    with _in_flight_lock:
        _in_flight += 1


def request_finished() -> None:
    """Count a request out. Called by the API's middleware, after the response has been produced."""
    global _in_flight
    with _in_flight_lock:
        _in_flight -= 1


def requests_in_flight() -> int:
    with _in_flight_lock:
        return _in_flight


def _handler_load() -> dict[str, int | None]:
    """Threads busy and threads waiting, as the limiter sees them.

    `busy` is the number of sync handlers currently holding a worker thread; `waiting` is the number of requests the
    event loop has accepted and handed to anyio, which are queued for one. Their sum is not `in_flight` — a request can
    be waiting for a connection while holding its thread, which is the state that made D-112 look like a handler problem.
    """
    limiter = _limiter
    if limiter is None:
        return {"busy": None, "waiting": None, "limit": None}
    stats = limiter.statistics()
    return {
        "busy": int(stats.borrowed_tokens),
        "waiting": int(stats.tasks_waiting),
        "limit": int(stats.total_tokens),
    }


def _pool_load() -> dict[str, int | None]:
    """What this process's own pool is doing, from the pool rather than from the server.

    The runtime engine is the one that saturates (E33: it plateaus at exactly `pool + overflow`); the admin engine is
    counted in the budget, not reported here, because a status route that opens an admin connection to describe the
    admin pool would be measuring itself.
    """
    from app.platform.db import engine as engine_mod

    engine = engine_mod._app_engine
    if engine is None:
        return {"checked_out": None, "in_use": None, "overflow_in_use": None, "available": None}
    pool = engine.pool
    checked_out = int(pool.checkedout())  # type: ignore[attr-defined]
    size = int(pool.size())  # type: ignore[attr-defined]
    return {
        "checked_out": checked_out,
        "in_use": min(checked_out, size),
        "overflow_in_use": max(0, checked_out - size),
        "available": max(0, size - checked_out),
    }


# ------------------------------------------------------------------ the connection budget (E43, D-118)
def connection_budget(
    settings: Settings, *, max_connections: int, superuser_reserved: int
) -> dict[str, object]:
    """Does this process's configuration fit inside the server it is pointed at?

    Pure arithmetic, so it can be tested without a server: each worker opens **two** pools — the runtime engine and the
    admin engine, both `pool + overflow` wide — and the server keeps `superuser_reserved_connections` for itself and
    whatever an operator needs while a deployment is running.
    """
    per_worker = 2 * (settings.db_pool_size + settings.db_max_overflow)
    needed = settings.worker_processes * per_worker
    available = max_connections - superuser_reserved
    return {
        "known": True,
        "worker_processes": settings.worker_processes,
        "per_worker": per_worker,
        "needed": needed,
        "available": available,
        "max_connections": max_connections,
        "superuser_reserved": superuser_reserved,
        "operator_reserve": OPERATOR_RESERVE,
        "fits": needed + OPERATOR_RESERVE <= available,
    }


def server_limits() -> tuple[int, int]:
    """`max_connections` and `superuser_reserved_connections`, read from the server as the admin role.

    Public because the evidence runner needs the same two numbers the refusal quotes — read twice, they would be two
    answers; read once and quoted, they are one.
    """
    from sqlalchemy import text

    from app.platform.db.engine import admin_session

    with admin_session() as session:
        max_connections = int(
            session.execute(text("SELECT current_setting('max_connections')::int")).scalar_one()
        )
        reserved = int(
            session.execute(
                text("SELECT current_setting('superuser_reserved_connections')::int")
            ).scalar_one()
        )
    return max_connections, reserved


def check_connection_budget(settings: Settings) -> dict[str, object]:
    """Measure the configuration against the server, and **refuse to start** if it cannot fit.

    Refusing is the point of D-118: a `--workers 8` start multiplies a pool of ten into eighty connections, the
    multiplication happens per process, and until this check the only symptom was the database refusing connections at
    the worst possible moment. A server that cannot be asked (an unreachable database, a managed service that hides
    `max_connections`) is reported as `known: false` rather than guessed at, and does not refuse anything.
    """
    global _budget
    try:
        max_connections, reserved = server_limits()
    except Exception:  # noqa: BLE001 — a check that cannot read the server must not become the outage
        _budget = {"known": False}
        return _budget
    budget = connection_budget(settings, max_connections=max_connections, superuser_reserved=reserved)
    _budget = budget
    if settings.db_budget_check and not budget["fits"]:
        raise RuntimeError(
            "PLATFORM-DB-BUDGET: this configuration cannot fit the database's connections — "
            f"{budget['worker_processes']} worker(s) x {budget['per_worker']} connections per worker "
            f"(runtime pool {settings.db_pool_size} + {settings.db_max_overflow} overflow, and the same again for the "
            f"admin engine) = {budget['needed']}, plus {OPERATOR_RESERVE} kept for operators, against "
            f"{budget['available']} available ({max_connections} max_connections - {reserved} superuser-reserved). "
            "Lower ERP_DB_POOL_SIZE/ERP_DB_MAX_OVERFLOW, lower ERP_WORKER_PROCESSES, or raise max_connections "
            "(DEPLOYMENT.md)."
        )
    return budget


def capacity_snapshot(settings: Settings) -> dict[str, object]:
    """What this process was configured with, what it is enforcing, and **what it is carrying** (E43).

    Read by `GET /health/capacity`, so an operator (and this epic's instrument) can ask a *running* process what it is
    doing rather than inferring it from the environment it was started with or from `pg_stat_activity` outside it.
    """
    connections = settings.db_pool_size + settings.db_max_overflow
    return {
        "status": "ok",
        "handlers": {
            "configured": settings.handler_threads,
            "effective": _applied,
            "connections": connections,
        },
        "connections": {
            "pool": settings.db_pool_size,
            "overflow": settings.db_max_overflow,
            "total": connections,
            "timeout_seconds": settings.db_pool_timeout,
        },
        "load": {
            "requests": {"in_flight": requests_in_flight()},
            "handlers": _handler_load(),
            "pool": _pool_load(),
        },
        "budget": _budget if _budget is not None else {"known": False},
    }


__all__ = [
    "OPERATOR_RESERVE",
    "apply_handler_limit",
    "capacity_snapshot",
    "check_connection_budget",
    "connection_budget",
    "effective_handler_threads",
    "request_finished",
    "request_started",
    "requests_in_flight",
    "server_limits",
]
