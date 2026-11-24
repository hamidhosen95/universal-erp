"""Company confirmation readiness checks (E48 / ADR-0057).

This is deliberately a completeness predicate, not a confirmation action. A provisional
company cannot become confirmed merely because configuration happens to be populated:
a separate human-authorized, audited lifecycle operation must record that decision.
"""

from __future__ import annotations

import datetime
import re
import uuid
from dataclasses import dataclass

_CURRENCY_CODE = re.compile(r"^[A-Z]{3}$")


@dataclass(frozen=True, slots=True)
class LegalIdentity:
    """Owner-supplied legal identity; no tenant slug, name, or region is substituted."""

    legal_name: str | None
    jurisdiction_code: str | None


@dataclass(frozen=True, slots=True)
class CompanyConfiguration:
    """Values required before an authorized human can confirm a company.

    ``None`` means not configured. Empty tuples for tax registrations, sealing dates,
    or lock dates are explicit declarations that the set is empty, and are distinct
    from missing configuration. The account set is owned directly by the company (no
    separate reusable chart entity); it must contain at least one account. The model
    intentionally does not infer a legal registration from a tenant or company name.
    """

    legal_identity: LegalIdentity | None
    functional_currency: str | None
    fiscal_calendar_variant: str | None
    chart_account_ids: tuple[uuid.UUID, ...] | None
    tax_registration_set: tuple[str, ...] | None
    sealing_dates: tuple[datetime.date, ...] | None
    lock_dates: tuple[datetime.date, ...] | None


def missing_confirmation_fields(config: CompanyConfiguration) -> tuple[str, ...]:
    """Return required company settings that are absent or malformed, in stable order.

    This predicate is safe to share between a future API and the database-backed
    confirmation service. It does not authorize an actor, persist a status change,
    or assert that supplied legal information is true.
    """
    missing: list[str] = []
    identity = config.legal_identity
    if identity is None or not identity.legal_name or not identity.legal_name.strip():
        missing.append("legal_identity.legal_name")
    if identity is None or not identity.jurisdiction_code or not identity.jurisdiction_code.strip():
        missing.append("legal_identity.jurisdiction_code")
    if config.functional_currency is None or _CURRENCY_CODE.fullmatch(config.functional_currency) is None:
        missing.append("functional_currency")
    if not config.fiscal_calendar_variant or not config.fiscal_calendar_variant.strip():
        missing.append("fiscal_calendar_variant")
    if not config.chart_account_ids:
        missing.append("chart_of_accounts")
    for field_name in ("tax_registration_set", "sealing_dates", "lock_dates"):
        if getattr(config, field_name) is None:
            missing.append(field_name)
    return tuple(missing)


def is_confirmation_ready(config: CompanyConfiguration) -> bool:
    """Whether all mandatory settings are explicitly present and minimally valid."""
    return not missing_confirmation_fields(config)
