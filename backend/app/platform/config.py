"""Runtime configuration. Values come from the environment only (no secrets in code)."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, TypeAdapter, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_APP_DSN = "postgresql+psycopg://app_rw:app_rw@localhost:5432/universal_erp"
_DEFAULT_ADMIN_DSN = "postgresql+psycopg://app_ddl:app_ddl@localhost:5432/universal_erp"


def _dsn(value: str) -> PostgresDsn:
    """Validated DSN default (keeps the field type honest for static checking)."""
    return TypeAdapter(PostgresDsn).validate_python(value)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ERP_", env_file=".env", extra="ignore")

    env: Literal["dev", "test", "staging", "prod"] = "dev"
    api_prefix: str = "/api/v1"

    # Application role: subject to Row Level Security (ADR-0003).
    database_url: PostgresDsn = Field(default_factory=lambda: _dsn(_DEFAULT_APP_DSN))
    # DDL / provisioning role: BYPASSRLS, used only where no tenant context can exist.
    database_admin_url: PostgresDsn = Field(default_factory=lambda: _dsn(_DEFAULT_ADMIN_DSN))
    db_pool_size: int = 5
    db_max_overflow: int = 5
    #: How long a request may wait for a pooled connection before it is told to come back (epic E33, ADR-0042).
    #: SQLAlchemy's own default is 30 s, which means a saturated pool is a 30-second hang that ends in a 500; E33
    #: measured it and chose 10 s with a typed `PLATFORM-BUSY` 503 and a `Retry-After`. A request that has not
    #: started its first query in ten seconds has not been served, and its client deserves to know.
    db_pool_timeout: int = Field(default=10, ge=1, le=120)
    db_statement_timeout_ms: int = 15_000
    #: Which plan a prepared statement is executed with (epic E42, ADR-0051). psycopg3 prepares a statement after
    #: five executions on a connection, and PostgreSQL's `auto` then compares a generic plan — planned without the
    #: parameter values — with the custom plans it has seen. On this product's drill-down the generic plan costs
    #: **624–697 ms against 97–108 ms**, and it arrives silently on the eleventh request through any pooled
    #: connection. `force_custom_plan` keeps the statement prepared (the parse is still saved) and plans it for the
    #: values it was given; the planning cost the write path pays instead is measured in `evidence/platform/plan_cache.txt`.
    #: `auto` exists so that measurement can be reproduced, not so a deployment can choose the cliff.
    db_plan_cache_mode: Literal["auto", "force_custom_plan", "force_generic_plan"] = "force_custom_plan"
    #: How many worker processes this deployment runs (epic E43, ADR-0052). The application cannot see uvicorn's
    #: `--workers` flag, so a deployment states it — and the connection budget D-118 could not check depends on it:
    #: every worker opens its own runtime pool *and* its own admin pool, so `--workers 4` with the default 5 + 5 is
    #: forty connections before anything has been asked of the server. `DEPLOYMENT.md` sizes this at one per vCPU.
    worker_processes: int = Field(default=1, ge=1, le=64)
    #: Refuse to start when the connection budget above cannot fit the server's `max_connections` (epic E43, D-118).
    #: The default is to refuse, because the alternative is a process that starts healthy and fails under load; an
    #: installation whose database cannot be asked (`max_connections` hidden by a managed service) gets `known: false`
    #: and starts regardless. Set it to false only to start a process you know is over budget.
    db_budget_check: bool = True
    #: How many request handlers may run at once (epic E35, ADR-0044). Every route is a sync function, so Starlette
    #: runs it on anyio's worker threads, whose limit is 40 unless the application says otherwise — and this one never
    #: did, which meant a ten-connection pool was being fed by forty handlers. **0 keeps anyio's default**, and that is
    #: the shipped default on purpose: E35 measured the alternative and the queue moved from the pool (where
    #: `db_pool_timeout` bounds it with a 503) to the thread pool (where nothing does). Set it to bound the process.
    handler_threads: int = Field(default=0, ge=0, le=512)

    # Provisioning is an internal operator action until the ops console exists (PA-12).
    platform_admin_key: str = Field(default="dev-only-change-me", min_length=8)

    # Until identity lands in epic E02, a tenant may be asserted by header in dev/test only.
    # In staging/prod this is ignored and the request is rejected (ADR-0003 §2).
    allow_dev_tenant_header: bool = True

    # --- Identity (epic E02) ------------------------------------------------
    jwt_secret: str = Field(default="dev-only-jwt-secret-change-me", min_length=16)
    jwt_issuer: str = "https://api.universal-erp.example"
    jwt_audience: str = "universal-erp-api"
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 43_200
    # Login throttling (per email+tenant); a crude but real brake on credential stuffing.
    login_max_attempts: int = 5
    login_lockout_seconds: int = 300

    # --- Notifications (epic E12) -------------------------------------------
    # No transport by default, and that is a decision rather than an omission: a product that believes
    # it sent an alarm is worse than one that knows it did not. The delivery is retried and buried as
    # DEAD, where the monitoring route shows it (`docs/adr/ADR-0021-notification-semantics.md`).
    email_transport: Literal["none", "console", "smtp"] = "none"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_from: str | None = None
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_starttls: bool = True
    smtp_timeout_seconds: float = 10.0
    #: How long the fleet may be silent before `GET /health/scheduler` calls it stale (epic E13). Five
    #: pass intervals of the shipped CLI with a wide margin: this is the point at which silence is a
    #: fact, not a heartbeat interval.
    runner_stale_seconds: int = 300
    #: How late a job may be before the watchdog calls it overdue. A job ten seconds late is a normal
    #: scheduler; an alarm that fires on normal is an alarm that gets filtered.
    schedule_grace_seconds: int = 900

    @field_validator("allow_dev_tenant_header")
    @classmethod
    def _only_outside_production(cls, v: bool, info: object) -> bool:
        data = getattr(info, "data", {}) or {}
        if data.get("env", "dev") in ("staging", "prod") and v:
            raise ValueError("tenant header assertion is not permitted outside dev/test")
        return v

    @model_validator(mode="after")
    def _no_default_secrets_in_production(self) -> Settings:
        """Refuse to boot in staging/prod with development secrets in place."""
        if self.env in ("staging", "prod"):
            if self.jwt_secret.startswith("dev-only"):
                raise ValueError("ERP_JWT_SECRET must be set outside dev/test")
            if self.platform_admin_key.startswith("dev-only"):
                raise ValueError("ERP_PLATFORM_ADMIN_KEY must be set outside dev/test")
        return self

    @property
    def is_production(self) -> bool:
        return self.env in ("staging", "prod")


@lru_cache
def get_settings() -> Settings:
    return Settings()
