"""How much work this process will take on at once (epic E35, ADR-0044).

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

Nothing here changes what a request *does*; it only decides how many requests may be doing it.
"""

from __future__ import annotations

import anyio.to_thread

from app.platform.config import Settings


#: What the limit was when the application started. anyio's limiter can only be read from a thread that is running an
#: event loop — and a sync route is by definition not — so the startup applies the limit, reads back what anyio says,
#: and keeps the answer here for the routes that report it.
_applied: int | None = None


def effective_handler_threads() -> int:
    """The limit anyio is enforcing, read live. Must be called from a running event loop (the lifespan, or a test)."""
    return int(anyio.to_thread.current_default_thread_limiter().total_tokens)


def apply_handler_limit(threads: int) -> int:
    """Set the worker-thread limit for the life of this process. Returns the limit now in force.

    `threads == 0` leaves anyio's default alone — the setting exists so an operator **can** bound the process, not
    because the application knows better than the measurement.
    """
    global _applied
    if threads:
        anyio.to_thread.current_default_thread_limiter().total_tokens = threads
    _applied = effective_handler_threads()
    return _applied


def capacity_snapshot(settings: Settings) -> dict[str, object]:
    """What this process was configured with, and what it is enforcing — the two are not always the same.

    Read by `GET /health/capacity`, so an operator (and this epic's instrument) can ask a *running* process what it is
    doing rather than inferring it from the environment it was started with.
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
    }


__all__ = ["apply_handler_limit", "capacity_snapshot", "effective_handler_threads"]
