"""A company-shaped book (epic E45, ADR-0054).

The statements had never been rendered on a real book. The only book anybody had was the load instrument's: a
hundred assets and a hundred liabilities, no equity, no revenue, no expense, and not one account mapped to a
statement section. The statements refused — by name, correctly (`FIN-MAPPING-INCOMPLETE`) — and the accounting
engine's performance table kept the row **"not measured end to end"**.

This module is the missing book: a company, not a shape.

* **a chart a company has** — cash, receivables, inventory and fixed assets; payables and a loan; capital and
  retained earnings; sales, cost of sales and operating expenses;
* **every account mapped**, through the product's own audited door (`reporting.set_mapping`), to the section its
  own type belongs in — a mapping is tenant data, and a chart nobody has mapped is a chart whose statements must
  refuse;
* **opening balances**, posted through the staged import, which is the ordinary engine and not a shortcut;
* **a year of trading**, one entry at a time through `fin.post_entry`, so every guard applies;
* **twelve closes**, each through the recorded checklist, each followed by the closing entry that transfers the
  month's result into retained earnings.

Nothing here writes raw SQL to the ledger. The point of an instrument that measures the product's own doors is
that it uses them.

The load instrument (`tools/load_ledger.py`) widens this chart with sub-ledgers — eighty customers, eighty stock
locations, eighty suppliers — so the drill-down still reads a fraction of the book; the control accounts below
are the same in both, which is what makes the two books comparable.
"""

from __future__ import annotations

import calendar
import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select

from app.finance import reporting
from app.finance import service as fin
from app.finance.models import ImportBatch, JournalEntry
from app.finance.schemas import (
    AccountCreate,
    ImportCreate,
    ImportRowIn,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    PeriodCreate,
)
from app.platform.identity.principal import Principal

CURRENCY = "BDT"

#: The company's chart: ``(code, name, account_type, is_cash, section)``. The section is the one the account's own
#: type belongs in, and the mapping is set through the audited door rather than inserted behind the product's back.
COMPANY_ACCOUNTS: tuple[tuple[str, str, str, bool, str], ...] = (
    ("1010", "Cash at bank", "ASSET", True, "BS-ASSET-CURRENT"),
    ("1110", "Trade receivables", "ASSET", False, "BS-ASSET-CURRENT"),
    ("1210", "Inventory", "ASSET", False, "BS-ASSET-CURRENT"),
    ("1510", "Property, plant and equipment", "ASSET", False, "BS-ASSET-NONCURRENT"),
    ("2010", "Trade payables", "LIABILITY", False, "BS-LIABILITY-CURRENT"),
    ("2510", "Long-term loan", "LIABILITY", False, "BS-LIABILITY-NONCURRENT"),
    ("3010", "Share capital", "EQUITY", False, "BS-EQUITY"),
    ("3110", "Retained earnings", "EQUITY", False, "BS-EQUITY-RETAINED"),
    ("4010", "Sales", "INCOME", False, "PL-INCOME"),
    ("5010", "Cost of sales", "EXPENSE", False, "PL-COGS"),
    ("5110", "Operating expenses", "EXPENSE", False, "PL-EXPENSE"),
)

#: The opening position: cash paid for by capital and by a loan.
OPENING_BALANCES: tuple[tuple[str, str, str], ...] = (
    ("1010", "1000000.0000", "0.0000"),
    ("3010", "0.0000", "600000.0000"),
    ("2510", "0.0000", "400000.0000"),
)


@dataclass(frozen=True)
class Company:
    """What the builder made: the tenant, the actor, and the calendar it traded on."""

    tenant_id: uuid.UUID
    actor: Principal
    year: int
    periods: tuple[tuple[uuid.UUID, dt.date], ...]
    """``(period id, period end)`` in calendar order."""

    @property
    def year_start(self) -> dt.date:
        return dt.date(self.year, 1, 1)

    @property
    def year_end(self) -> dt.date:
        return dt.date(self.year, 12, 31)


def month_ends(year: int) -> list[dt.date]:
    """The last day of each month of ``year``."""
    return [dt.date(year, month, calendar.monthrange(year, month)[1]) for month in range(1, 13)]


def build_company(
    tenant_id: uuid.UUID,
    actor: Principal,
    *,
    year: int = 2025,
    trade: bool = True,
) -> Company:
    """Build the chart, the mapping, the opening balances and a year of trading.

    ``trade=False`` stops after the opening balances, which is what a test that only wants a balance sheet
    needs.

    **Idempotent**, so the instrument can be run again over the same book: an account, a period, an opening
    batch and a month of trading that are already there are left alone rather than posted twice. An instrument
    that cannot be re-run is an instrument that is measured once and never again.
    """
    reporting.bootstrap_sections(tenant_id, actor=actor)
    existing_accounts = {account.code for account in fin.list_accounts(tenant_id)}
    for code, name, account_type, is_cash, _section in COMPANY_ACCOUNTS:
        if code in existing_accounts:
            continue
        fin.create_account(
            tenant_id,
            AccountCreate(code=code, name=name, account_type=account_type, is_cash=is_cash),
            actor=actor,
        )
    mapped = {m.account_code: m.section_code for m in reporting.list_mappings(tenant_id)}
    for code, _name, _type, _cash, section in COMPANY_ACCOUNTS:
        if mapped.get(code) == section:
            continue
        reporting.set_mapping(tenant_id, MappingSet(account_code=code, section_code=section), actor=actor)

    existing_periods = {period.code: period for period in fin.list_periods(tenant_id)}
    ends = month_ends(year)
    periods: list[tuple[uuid.UUID, dt.date]] = []
    for index, ends_on in enumerate(ends, start=1):
        code = f"{year}-{index:02d}"
        period = existing_periods.get(code)
        if period is None:
            period = fin.create_period(
                tenant_id,
                PeriodCreate(code=code, starts_on=dt.date(year, index, 1), ends_on=ends_on),
                actor=actor,
            )
        periods.append((period.id, ends_on))

    # The opening position, through the staged import: the ordinary engine, so the guards apply.
    if not _opening_posted(tenant_id):
        batch = reporting.stage_import(
            tenant_id,
            ImportCreate(
                entry_date=dt.date(year, 1, 1),
                currency=CURRENCY,
                rows=[
                    ImportRowIn(account_code=code, debit=debit, credit=credit, memo="Opening balance")
                    for code, debit, credit in OPENING_BALANCES
                ],
            ),
            actor=actor,
        )
        reporting.post_import(tenant_id, batch.id, actor=actor)

    if trade:
        for index, (period_id, ends_on) in enumerate(periods, start=1):
            if _period_has_entries(tenant_id, period_id):
                continue
            _trade_the_month(tenant_id, actor, ends_on, index)

    return Company(tenant_id=tenant_id, actor=actor, year=year, periods=tuple(periods))


def _opening_posted(tenant_id: uuid.UUID) -> bool:
    """Has this tenant already posted an opening batch?"""
    from app.platform.db.tenancy import tenant_session

    with tenant_session(tenant_id) as session:
        return bool(
            session.scalar(
                select(func.count())
                .select_from(ImportBatch)
                .where(ImportBatch.tenant_id == tenant_id, ImportBatch.status == "POSTED")
            )
        )


def _period_has_entries(tenant_id: uuid.UUID, period_id: uuid.UUID) -> bool:
    """Has this period already been traded in?

    Only the **trading** entries count: the opening balances are posted into the first period, and the
    closing entry is posted into the last. Counting either would make the check say "this month is done"
    for a month that has only ever been opened — and the year's first month would silently never trade.
    """
    from app.platform.db.tenancy import tenant_session

    with tenant_session(tenant_id) as session:
        return bool(
            session.scalar(
                select(func.count())
                .select_from(JournalEntry)
                .where(
                    JournalEntry.tenant_id == tenant_id,
                    JournalEntry.period_id == period_id,
                    JournalEntry.source_type == "MANUAL",
                )
            )
        )


def _trade_the_month(tenant_id: uuid.UUID, actor: Principal, ends_on: dt.date, month: int) -> None:
    """One month of ordinary trading: five entries, and two more in the months that earn them."""
    _post(
        tenant_id,
        actor,
        ends_on,
        "Sales on credit",
        [("1110", "120000.0000", "0.0000"), ("4010", "0.0000", "120000.0000")],
    )
    _post(
        tenant_id,
        actor,
        ends_on,
        "Cash received from customers",
        [("1010", "100000.0000", "0.0000"), ("1110", "0.0000", "100000.0000")],
    )
    _post(
        tenant_id,
        actor,
        ends_on,
        "Purchases on credit",
        [("1210", "70000.0000", "0.0000"), ("2010", "0.0000", "70000.0000")],
    )
    _post(
        tenant_id,
        actor,
        ends_on,
        "Paid to suppliers",
        [("2010", "60000.0000", "0.0000"), ("1010", "0.0000", "60000.0000")],
    )
    _post(
        tenant_id,
        actor,
        ends_on,
        "Operating expenses paid",
        [("5110", "25000.0000", "0.0000"), ("1010", "0.0000", "25000.0000")],
    )
    if month == 1:
        _post(
            tenant_id,
            actor,
            ends_on,
            "Equipment bought",
            [("1510", "90000.0000", "0.0000"), ("1010", "0.0000", "90000.0000")],
        )
    if month == 4:
        _post(
            tenant_id,
            actor,
            ends_on,
            "Cost of sales",
            [("5010", "55000.0000", "0.0000"), ("1210", "0.0000", "55000.0000")],
        )


def _post(
    tenant_id: uuid.UUID,
    actor: Principal,
    entry_date: dt.date,
    description: str,
    lines: list[tuple[str, str, str]],
) -> None:
    fin.post_entry(
        tenant_id,
        JournalEntryCreate(
            entry_date=entry_date,
            currency=CURRENCY,
            description=description,
            lines=[
                JournalLineIn(account_code=code, debit=debit, credit=credit) for code, debit, credit in lines
            ],
        ),
        actor=actor,
    )


def close_the_year(company: Company) -> list[str]:
    """Close every month through the recorded checklist, then transfer each month's result.

    Returns the close run statuses, so a caller can see the checklist rather than take it on trust.
    """
    statuses: list[str] = []
    closed = {period.id for period in fin.list_periods(company.tenant_id) if period.status == "CLOSED"}
    for period_id, _ends_on in company.periods:
        if period_id in closed:
            statuses.append("CLOSED")
            continue
        run = reporting.run_close(company.tenant_id, period_id, actor=company.actor)
        statuses.append(run.status)
        if run.status != "CLOSED":
            failed = [step for step in run.steps if step.status == "FAILED"]
            detail = "; ".join(f"{step.code}: {step.detail}" for step in failed)
            raise RuntimeError(f"the close refused: {detail}")
        reporting.post_closing_entries(company.tenant_id, period_id=period_id, actor=company.actor)
    return statuses


__all__ = [
    "COMPANY_ACCOUNTS",
    "CURRENCY",
    "Company",
    "OPENING_BALANCES",
    "build_company",
    "close_the_year",
    "month_ends",
]
