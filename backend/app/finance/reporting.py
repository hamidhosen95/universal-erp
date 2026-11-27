"""Statements, period close and opening balances (epics E04b and E04c).

The ledger (epic E04) cannot be wrong. This module makes it *readable* and *closeable*
without inventing a statutory value:

* an account reaches a statement only through a tenant-owned **section map**, so no caption,
  order, account number or total is hard-coded;
* a statement **refuses to render** while any account with a balance is unmapped — the
  alternative (silently omitting it) produces a report that looks right and is wrong;
* a period closes through a **recorded checklist**, not by flipping a date;
* opening balances arrive as a **staged, balanced batch** that posts through the same engine
  as every other entry.

Epic E04c reads the same ledger three more ways, under the same rule — no invented figure:

* the **statement of changes in equity** rolls each equity account forward and ties the change
  to the result for the period;
* the **cash-flow statement** is indirect, and reconciles to the movement on the accounts the
  tenant flagged as cash. A section nobody classified blocks the statement instead of being
  swept into "operating";
* **comparatives** are the same model run over a second date range, not a second code path;
* every reported amount **drills down** to the posted lines behind it.
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import or_, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.finance import service as ledger
from app.finance.models import (
    Account,
    AccountMapping,
    CloseRun,
    CloseStep,
    FiscalPeriod,
    ImportBatch,
    ImportRow,
    JournalEntry,
    StatementSection,
)
from app.finance.schemas import (
    AccountLedgerOut,
    AccountRollupCheckOut,
    CashFlowLineOut,
    CashFlowOut,
    CloseRunRead,
    CloseStepRead,
    EquityRowOut,
    EquityStatementOut,
    ImportCreate,
    ImportRead,
    ImportRowRead,
    LedgerRowOut,
    MappingRead,
    MappingSet,
    RollupDriftRow,
    SectionCreate,
    SectionTotalOut,
    StatementLineOut,
    StatementOut,
)
from app.platform.audit import service as audit
from app.platform.clock import tenant_business_date
from app.platform.db.statistics import TableStatistics, table_statistics
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7

PL_TYPES = ("INCOME", "EXPENSE")
BS_TYPES = ("ASSET", "LIABILITY", "EQUITY")

#: The skeleton installed by `bootstrap_sections`. Structure only: generic captions, no
#: statutory wording, no amounts, no form numbers. It is **unverified** until a named
#: Bangladesh accountant approves the mapping (ADR-0013, owner decision 1 in EPIC_E04.md).
#: The trailing value is the section's **default cash-flow category** (epic E04c): also a
#: default, also unverified, and changeable per tenant through
#: `POST /finance/sections/{code}/cashflow-category`. It decides presentation only — the
#: statement reconciles to the cash accounts whatever the categories are.
DEFAULT_SECTIONS: tuple[tuple[str, str, str, str, int, bool, bool, str | None], ...] = (
    ("BS", "BS-ASSET-NONCURRENT", "Non-current assets", "DEBIT", 10, False, False, "INVESTING"),
    ("BS", "BS-ASSET-CURRENT", "Current assets", "DEBIT", 20, False, False, "OPERATING"),
    ("BS", "BS-LIABILITY-NONCURRENT", "Non-current liabilities", "CREDIT", 30, False, False, "FINANCING"),
    ("BS", "BS-LIABILITY-CURRENT", "Current liabilities", "CREDIT", 40, False, False, "OPERATING"),
    ("BS", "BS-EQUITY", "Share capital and reserves", "CREDIT", 50, False, False, "FINANCING"),
    ("BS", "BS-EQUITY-RETAINED", "Retained earnings", "CREDIT", 55, True, False, "FINANCING"),
    ("BS", "BS-EQUITY-RESULT", "Current period result", "CREDIT", 60, False, True, None),
    ("PL", "PL-INCOME", "Operating income", "CREDIT", 10, False, False, None),
    ("PL", "PL-OTHER-INCOME", "Other income", "CREDIT", 20, False, False, None),
    ("PL", "PL-COGS", "Cost of sales", "DEBIT", 30, False, False, None),
    ("PL", "PL-EXPENSE", "Operating expenses", "DEBIT", 40, False, False, None),
    ("PL", "PL-FINANCE", "Finance costs", "DEBIT", 50, False, False, None),
)


# ------------------------------------------------------------------------ pure model
@dataclass(frozen=True)
class Movement:
    """One account's movement (and where it reports) for a period."""

    account_code: str
    account_name: str
    account_type: str
    debit: Decimal
    credit: Decimal
    section_code: str | None = None
    section_name: str | None = None
    section_side: str | None = None
    sort_order: int = 9999
    statement: str | None = None
    is_retained_earnings: bool = False
    is_current_result: bool = False
    is_cash: bool = False
    cashflow_category: str | None = None

    @property
    def moved(self) -> bool:
        return self.debit != 0 or self.credit != 0

    @property
    def amount(self) -> Decimal:
        """The account's contribution, signed as the statement presents it."""
        if self.account_type in ("ASSET", "EXPENSE"):
            return self.debit - self.credit  # debit-normal
        return self.credit - self.debit  # credit-normal


def _unmapped(movements: list[Movement]) -> list[str]:
    return sorted({m.account_code for m in movements if m.moved and not m.section_code})


def build_statement(
    statement: str,
    movements: list[Movement],
    *,
    currency: str,
    as_of: datetime.date,
    period_start: datetime.date | None = None,
    computed_section: tuple[str, str, str, int] | None = None,
    prior: list[Movement] | None = None,
    company_id: uuid.UUID | None = None,
) -> StatementOut:
    """Render a statement, or refuse. Never omit a balance silently.

    `prior` renders the same statement over the comparison period and merges the two sets of
    figures into `prior_amount`/`prior_total`. The comparison period goes through exactly the
    same validation, so a prior period with an unmapped balance refuses just as loudly.
    """
    current = _build_single(
        statement,
        movements,
        currency=currency,
        as_of=as_of,
        period_start=period_start,
        computed_section=computed_section,
    )
    if company_id is not None:
        current = current.model_copy(update={"company_id": company_id})
    if prior is None:
        return current
    previous = _build_single(
        statement,
        prior,
        currency=currency,
        as_of=as_of,
        period_start=period_start,
        computed_section=computed_section,
    )
    return _with_comparatives(current, previous)


def _with_comparatives(current: StatementOut, previous: StatementOut) -> StatementOut:
    """Union of both periods' lines: a line that only moved last period still has to appear."""
    cur_sections = {s.section_code: s for s in current.sections}
    prev_sections = {s.section_code: s for s in previous.sections}
    merged: list[SectionTotalOut] = []
    for code in sorted(
        set(cur_sections) | set(prev_sections),
        key=lambda c: ((cur_sections.get(c) or prev_sections[c]).sort_order, c),
    ):
        cur = cur_sections.get(code)
        prev = prev_sections.get(code)
        meta = cur or prev
        assert meta is not None
        cur_lines = {line.account_code: line for line in (cur.lines if cur else [])}
        prev_lines = {line.account_code: line for line in (prev.lines if prev else [])}
        lines = [
            StatementLineOut(
                account_code=account,
                account_name=(cur_lines.get(account) or prev_lines[account]).account_name,
                amount=cur_lines[account].amount if account in cur_lines else Decimal("0"),
                prior_amount=prev_lines[account].amount if account in prev_lines else Decimal("0"),
            )
            for account in sorted(set(cur_lines) | set(prev_lines))
        ]
        # A computed section (the current-period result line) has no lines of its own: its
        # total comes from the statement, not from summing an empty list.
        total = (
            cur.total
            if cur is not None and not cur.lines
            else sum((line.amount for line in lines), Decimal("0"))
        )
        prior_total = (
            prev.total
            if prev is not None and not prev.lines
            else sum((line.prior_amount or Decimal("0") for line in lines), Decimal("0"))
        )
        merged.append(
            SectionTotalOut(
                section_code=code,
                section_name=meta.section_name,
                side=meta.side,
                sort_order=meta.sort_order,
                lines=lines,
                total=total,
                prior_total=prior_total,
            )
        )
    return current.model_copy(update={"sections": merged, "prior_net_result": previous.net_result})


def _build_single(
    statement: str,
    movements: list[Movement],
    *,
    currency: str,
    as_of: datetime.date,
    period_start: datetime.date | None = None,
    computed_section: tuple[str, str, str, int] | None = None,
) -> StatementOut:
    """The statement engine itself, for one period and one set of movements."""
    if statement not in ("BS", "PL"):
        raise AppError(ErrorCode.VALIDATION_FAILED, f"unknown statement {statement}")

    missing = _unmapped(movements)
    if missing:
        shown = ", ".join(missing[:20])
        more = "" if len(missing) <= 20 else f" (+{len(missing) - 20} more)"
        raise AppError(
            ErrorCode.FIN_MAPPING_INCOMPLETE,
            f"{len(missing)} account(s) with a balance are not mapped to a statement line: {shown}{more}",
            extra={"accounts": missing},
        )

    required_types = PL_TYPES if statement == "PL" else BS_TYPES
    included = [m for m in movements if m.moved and m.section_code and m.account_type in required_types]

    wrong = [m for m in included if m.statement != statement]
    if wrong:
        raise AppError(
            ErrorCode.FIN_SECTION_TYPE_MISMATCH,
            f"account {wrong[0].account_code} reports into a {wrong[0].statement} section",
        )

    grouped: dict[tuple[str, str, str, int], list[Movement]] = {}
    for movement in included:
        key = (
            str(movement.section_code),
            str(movement.section_name),
            str(movement.section_side),
            movement.sort_order,
        )
        grouped.setdefault(key, []).append(movement)

    sections: list[SectionTotalOut] = []
    for (code, name, side, order), members in sorted(grouped.items(), key=lambda kv: (kv[0][3], kv[0][0])):
        lines = [
            StatementLineOut(
                account_code=m.account_code,
                account_name=m.account_name,
                amount=m.amount,
            )
            for m in sorted(members, key=lambda m: m.account_code)
        ]
        sections.append(
            SectionTotalOut(
                section_code=code,
                section_name=name,
                side=side,
                sort_order=order,
                lines=lines,
                total=sum((line.amount for line in lines), Decimal("0")),
            )
        )

    total_debit = sum((m.debit for m in included), Decimal("0"))
    total_credit = sum((m.credit for m in included), Decimal("0"))

    if statement == "PL":
        income = sum((m.amount for m in included if m.account_type == "INCOME"), Decimal("0"))
        expense = sum((m.amount for m in included if m.account_type == "EXPENSE"), Decimal("0"))
        return StatementOut(
            statement="PL",
            currency=currency,
            as_of=as_of,
            period_start=period_start,
            sections=sections,
            total_debit=total_debit,
            total_credit=total_credit,
            net_result=income - expense,
            balanced=True,
        )

    # Balance sheet. Profit not yet closed into reserves is presented as a computed line, so
    # the statement balances both before and after the year-end closing entry — which is what
    # every real system does, and what makes the balance check meaningful rather than decorative.
    pl_movements = [m for m in movements if m.moved and m.account_type in PL_TYPES]
    income = sum((m.amount for m in pl_movements if m.account_type == "INCOME"), Decimal("0"))
    expense = sum((m.amount for m in pl_movements if m.account_type == "EXPENSE"), Decimal("0"))
    net_result = income - expense

    if net_result != 0:
        computed = computed_section or _computed_section(movements)
        if computed is None:
            raise AppError(
                ErrorCode.FIN_SECTION_MISSING,
                "a balance sheet needs one line flagged is_current_result to hold the period result",
            )
        code, name, side, order = computed
        sections = [s for s in sections if s.section_code != code]
        sections.append(
            SectionTotalOut(
                section_code=code,
                section_name=name,
                side=side,
                sort_order=order,
                lines=[],
                total=net_result,
            )
        )
        sections.sort(key=lambda s: (s.sort_order, s.section_code))

    # The identity is computed from account types, not from captions: a section can be
    # renamed by a tenant, the accounting equation cannot.
    assets = sum((m.amount for m in included if m.account_type == "ASSET"), Decimal("0"))
    liabilities = sum((m.amount for m in included if m.account_type == "LIABILITY"), Decimal("0"))
    equity = sum((m.amount for m in included if m.account_type == "EQUITY"), Decimal("0"))

    return StatementOut(
        statement="BS",
        currency=currency,
        as_of=as_of,
        period_start=None,
        sections=sections,
        total_debit=total_debit,
        total_credit=total_credit,
        net_result=net_result,
        balanced=assets == liabilities + equity + net_result,
    )


def _computed_section(movements: list[Movement]) -> tuple[str, str, str, int] | None:
    for movement in movements:
        if movement.is_current_result and movement.section_code:
            return (
                movement.section_code,
                str(movement.section_name),
                str(movement.section_side),
                movement.sort_order,
            )
    return None


def assert_balanced(statement: StatementOut) -> StatementOut:
    if statement.statement == "BS" and not statement.balanced:
        raise AppError(
            ErrorCode.FIN_STATEMENT_UNBALANCED,
            "assets do not equal liabilities plus equity; the ledger and the mapping disagree",
            extra={
                "total_debit": str(statement.total_debit),
                "total_credit": str(statement.total_credit),
            },
        )
    return statement


# ------------------------------------------------------------------------ sections
def create_section(
    tenant_id: uuid.UUID, cmd: SectionCreate, *, actor: Principal, correlation_id: str | None = None
) -> StatementSection:
    with tenant_session(tenant_id) as session:
        section = StatementSection(
            id=uuid7(),
            tenant_id=tenant_id,
            statement=cmd.statement,
            code=cmd.code,
            name=cmd.name.strip(),
            side=cmd.side,
            sort_order=cmd.sort_order,
            is_retained_earnings=cmd.is_retained_earnings,
            is_current_result=cmd.is_current_result,
            cashflow_category=cmd.cashflow_category,
            created_by=actor.user_id,
        )
        session.add(section)
        try:
            session.flush()
        except DBAPIError as exc:
            if ledger._is_duplicate(exc):  # noqa: SLF001 - same module family, one translator
                raise AppError(
                    ErrorCode.CONFLICT, f"section {cmd.statement}/{cmd.code} already exists"
                ) from exc
            raise ledger._translate(exc) from exc  # noqa: SLF001
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.section.create",
            entity_type="fin.statement_section",
            entity_id=section.id,
            correlation_id=correlation_id,
            detail={"statement": cmd.statement, "code": cmd.code},
        )
        session.refresh(section)
        _detach(session, section)
        return section


def bootstrap_sections(
    tenant_id: uuid.UUID, *, actor: Principal, correlation_id: str | None = None
) -> list[StatementSection]:
    """Install the skeleton. Idempotent: existing codes are left untouched."""
    with tenant_session(tenant_id) as session:
        existing = {
            (s.statement, s.code)
            for s in session.scalars(select(StatementSection).where(StatementSection.tenant_id == tenant_id))
        }
        created = 0
        for statement, code, name, side, order, retained, computed, category in DEFAULT_SECTIONS:
            if (statement, code) in existing:
                continue
            session.add(
                StatementSection(
                    id=uuid7(),
                    tenant_id=tenant_id,
                    statement=statement,
                    code=code,
                    name=name,
                    side=side,
                    sort_order=order,
                    is_retained_earnings=retained,
                    is_current_result=computed,
                    cashflow_category=category,
                    created_by=actor.user_id,
                )
            )
            created += 1
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.section.bootstrap",
            entity_type="fin.statement_section",
            entity_id=None,
            correlation_id=correlation_id,
            detail={"created": created, "template": "DEFAULT_SECTIONS (unverified)"},
        )
        rows = list(
            session.scalars(
                select(StatementSection)
                .where(StatementSection.tenant_id == tenant_id)
                .order_by(StatementSection.statement, StatementSection.sort_order, StatementSection.code)
            )
        )
        for row in rows:
            _detach(session, row)
        return rows


def list_sections(tenant_id: uuid.UUID) -> list[StatementSection]:
    with tenant_session(tenant_id) as session:
        rows = list(
            session.scalars(
                select(StatementSection)
                .where(StatementSection.tenant_id == tenant_id)
                .order_by(StatementSection.statement, StatementSection.sort_order, StatementSection.code)
            )
        )
        for row in rows:
            _detach(session, row)
        return rows


def _section_of(session: Session, tenant_id: uuid.UUID, code: str) -> StatementSection:
    section = session.scalar(
        select(StatementSection).where(StatementSection.tenant_id == tenant_id, StatementSection.code == code)
    )
    if section is None:
        raise AppError(ErrorCode.FIN_SECTION_UNKNOWN, f"statement section {code} does not exist")
    return section


def _account_of(session: Session, tenant_id: uuid.UUID, code: str) -> Account:
    account = session.scalar(select(Account).where(Account.tenant_id == tenant_id, Account.code == code))
    if account is None:
        raise AppError(ErrorCode.FIN_ACCOUNT_UNKNOWN, f"account {code} does not exist")
    return account


def set_mapping(
    tenant_id: uuid.UUID, cmd: MappingSet, *, actor: Principal, correlation_id: str | None = None
) -> MappingRead:
    with tenant_session(tenant_id) as session:
        account = _account_of(session, tenant_id, cmd.account_code)
        section = _section_of(session, tenant_id, cmd.section_code)
        mapping = session.get(AccountMapping, (tenant_id, account.id))
        if mapping is None:
            mapping = AccountMapping(
                tenant_id=tenant_id, account_id=account.id, section_id=section.id, mapped_by=actor.user_id
            )
            session.add(mapping)
        else:
            mapping.section_id = section.id
            mapping.mapped_at = datetime.datetime.now(datetime.UTC)
            mapping.mapped_by = actor.user_id
        try:
            session.flush()
        except DBAPIError as exc:
            raise ledger._translate(exc) from exc  # noqa: SLF001
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.account.map",
            entity_type="fin.account_mapping",
            entity_id=account.id,
            correlation_id=correlation_id,
            detail={"account": account.code, "section": section.code},
        )
        return MappingRead(
            account_code=account.code,
            account_name=account.name,
            account_type=account.account_type,
            section_code=section.code,
            section_name=section.name,
            statement=section.statement,
        )


def clear_mapping(
    tenant_id: uuid.UUID, account_code: str, *, actor: Principal, correlation_id: str | None = None
) -> None:
    """Remove a mapping. The account then has to be mapped again before a statement renders."""
    with tenant_session(tenant_id) as session:
        account = _account_of(session, tenant_id, account_code)
        mapping = session.get(AccountMapping, (tenant_id, account.id))
        if mapping is None:
            raise AppError(ErrorCode.CONFLICT, f"account {account_code} is not mapped")
        session.delete(mapping)
        session.flush()
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.account.unmap",
            entity_type="fin.account_mapping",
            entity_id=account.id,
            correlation_id=correlation_id,
            detail={"account": account.code},
        )


def list_mappings(tenant_id: uuid.UUID) -> list[MappingRead]:
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            select(Account, StatementSection)
            .join(AccountMapping, AccountMapping.account_id == Account.id)
            .join(StatementSection, StatementSection.id == AccountMapping.section_id)
            .where(Account.tenant_id == tenant_id)
            .order_by(Account.code)
        ).all()
        return [
            MappingRead(
                account_code=account.code,
                account_name=account.name,
                account_type=account.account_type,
                section_code=section.code,
                section_name=section.name,
                statement=section.statement,
            )
            for account, section in rows
        ]


def set_cashflow_category(
    tenant_id: uuid.UUID,
    section_code: str,
    category: str | None,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> StatementSection:
    """Classify a balance-sheet section as operating, investing or financing (tenant data)."""
    if category not in (None, "OPERATING", "INVESTING", "FINANCING"):
        raise AppError(ErrorCode.VALIDATION_FAILED, f"unknown cash-flow category {category}")
    with tenant_session(tenant_id) as session:
        section = _section_of(session, tenant_id, section_code)
        if section.statement != "BS":
            raise AppError(
                ErrorCode.VALIDATION_FAILED,
                "only a balance-sheet section carries a cash-flow category",
            )
        previous = section.cashflow_category
        section.cashflow_category = category
        session.flush()
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.section.cashflow_category",
            entity_type="fin.statement_section",
            entity_id=section.id,
            correlation_id=correlation_id,
            detail={"section": section.code, "from": previous, "to": category},
        )
        session.refresh(section)
        session.expunge(section)
        return section


def set_cash_flag(
    tenant_id: uuid.UUID,
    account_code: str,
    is_cash: bool,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> Account:
    """Declare (or un-declare) an asset account as cash."""
    with tenant_session(tenant_id) as session:
        account = _account_of(session, tenant_id, account_code)
        if is_cash and account.account_type != "ASSET":
            raise AppError(
                ErrorCode.FIN_CASH_ACCOUNT_INVALID,
                f"account {account.code} is a {account.account_type} account; only assets can be cash",
            )
        account.is_cash = is_cash
        session.flush()
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.account.cash_flag",
            entity_type="fin.account",
            entity_id=account.id,
            correlation_id=correlation_id,
            detail={"account": account.code, "is_cash": is_cash},
        )
        session.refresh(account)
        session.expunge(account)
        return account


# ------------------------------------------------------------------------ statements
#: Epic E29: the movements a statement needs, read from the projection (`fin.account_rollup`) rather than from the
#: lines. Same arithmetic — the projection is maintained by triggers on both tables the ledger is made of (SQL 107,
#: ADR-0038) — for a hundredth of the rows, and with no plan to choose between: E28 measured the line-level join at
#: 0.6-1.8 s per million lines depending on the shape PostgreSQL picked that afternoon.
_MOVEMENT_SQL = """
WITH company_movement AS (
    SELECT tenant_id, account_id, entry_date, closing, sum(debit) AS debit, sum(credit) AS credit
      FROM fin.account_company_rollup
     WHERE tenant_id = :tenant AND entry_date <= :end_date
       AND (CAST(:start_date AS date) IS NULL OR entry_date >= CAST(:start_date AS date))
     GROUP BY tenant_id, account_id, entry_date, closing
), movement AS (
    SELECT r.account_id,
           SUM(r.debit - coalesce(c.debit, 0)) AS debit,
           SUM(r.credit - coalesce(c.credit, 0)) AS credit
      FROM fin.account_rollup r
      LEFT JOIN company_movement c
        ON c.tenant_id = r.tenant_id AND c.account_id = r.account_id
       AND c.entry_date = r.entry_date AND c.closing = r.closing
     WHERE r.tenant_id = :tenant
       AND r.entry_date <= :end_date
       AND (CAST(:start_date AS date) IS NULL OR r.entry_date >= CAST(:start_date AS date))
       AND (CAST(:include_closing AS boolean) OR NOT r.closing)
     GROUP BY r.account_id
)
SELECT a.code, a.name, a.account_type,
       COALESCE(mv.debit, 0)  AS debit,
       COALESCE(mv.credit, 0) AS credit,
       s.code, s.name, s.side, s.sort_order, s.statement,
       COALESCE(s.is_retained_earnings, false), COALESCE(s.is_current_result, false),
       a.is_cash, s.cashflow_category
  FROM fin.account a
  LEFT JOIN movement mv ON mv.account_id = a.id
  LEFT JOIN fin.account_mapping m ON m.account_id = a.id AND m.tenant_id = a.tenant_id
  LEFT JOIN fin.statement_section s ON s.id = m.section_id AND s.tenant_id = a.tenant_id
 WHERE a.tenant_id = :tenant AND a.is_postable = true AND a.is_active = true
 ORDER BY a.code
"""

_COMPANY_MOVEMENT_SQL = """
WITH movement AS (
    SELECT r.account_id, SUM(r.debit) AS debit, SUM(r.credit) AS credit
      FROM fin.account_company_rollup r
     WHERE r.tenant_id = :tenant AND r.company_id = :company
       AND r.entry_date <= :end_date
       AND (CAST(:start_date AS date) IS NULL OR r.entry_date >= CAST(:start_date AS date))
       AND (CAST(:include_closing AS boolean) OR NOT r.closing)
     GROUP BY r.account_id
)
SELECT a.code, a.name, a.account_type,
       COALESCE(mv.debit, 0) AS debit, COALESCE(mv.credit, 0) AS credit,
       s.code, s.name, s.side, s.sort_order, s.statement,
       COALESCE(s.is_retained_earnings, false), COALESCE(s.is_current_result, false),
       a.is_cash, s.cashflow_category
  FROM fin.account a
  LEFT JOIN movement mv ON mv.account_id = a.id
  LEFT JOIN fin.account_mapping m ON m.account_id = a.id AND m.tenant_id = a.tenant_id
  LEFT JOIN fin.statement_section s ON s.id = m.section_id AND s.tenant_id = a.tenant_id
 WHERE a.tenant_id = :tenant AND a.company_id = :company
   AND a.is_postable = true AND a.is_active = true
 ORDER BY a.code
"""


def _load_movements(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    start: datetime.date | None,
    end: datetime.date,
    include_closing: bool = True,
    company_id: uuid.UUID | None = None,
) -> list[Movement]:
    """Movements for a range.

    `include_closing` defaults to **true** because most readers need the whole ledger: a balance
    sheet, an equity roll-forward, a trial balance and the close checklist itself all depend on the
    closing entries. Only the income statement passes `false`, and its reason is E16's finding: a
    closing entry inverts every profit-and-loss account, so including one turns a trading month into
    a nil one and a trading year into a nil year.
    """
    query = _COMPANY_MOVEMENT_SQL if company_id is not None else _MOVEMENT_SQL
    rows = session.execute(
        text(query),
        {
            "tenant": str(tenant_id),
            "company": str(company_id) if company_id is not None else None,
            "start_date": start,
            "end_date": end,
            "include_closing": include_closing,
        },
    ).all()
    return [
        Movement(
            account_code=code,
            account_name=name,
            account_type=account_type,
            debit=Decimal(debit),
            credit=Decimal(credit),
            section_code=section_code,
            section_name=section_name,
            section_side=section_side,
            sort_order=sort_order if sort_order is not None else 9999,
            statement=statement,
            is_retained_earnings=retained,
            is_current_result=computed,
            is_cash=is_cash,
            cashflow_category=cashflow_category,
        )
        for (
            code,
            name,
            account_type,
            debit,
            credit,
            section_code,
            section_name,
            section_side,
            sort_order,
            statement,
            retained,
            computed,
            is_cash,
            cashflow_category,
        ) in rows
    ]


def _computed_line(session: Session, tenant_id: uuid.UUID) -> tuple[str, str, str, int] | None:
    section = session.scalar(
        select(StatementSection).where(
            StatementSection.tenant_id == tenant_id, StatementSection.is_current_result
        )
    )
    if section is None:
        return None
    return (section.code, section.name, section.side, section.sort_order)


def _company_report_currency(
    session: Session, tenant_id: uuid.UUID, company_id: uuid.UUID, *, as_of: datetime.date
) -> str:
    """Resolve an exact company currency and refuse a history spanning a currency change."""
    unit_type = session.execute(
        text(
            "SELECT unit_type FROM platform.organisation_unit " "WHERE tenant_id = :tenant AND id = :company"
        ),
        {"tenant": str(tenant_id), "company": str(company_id)},
    ).scalar_one_or_none()
    if unit_type != "COMPANY":
        raise AppError(ErrorCode.ORG_UNIT_UNKNOWN, "company does not exist in this tenant")
    rows = (
        session.execute(
            text(
                "SELECT functional_currency FROM platform.company_configuration "
                "WHERE tenant_id = :tenant AND company_id = :company "
                "AND recorded_to IS NULL AND effective_from <= :as_of "
                "ORDER BY effective_from"
            ),
            {"tenant": str(tenant_id), "company": str(company_id), "as_of": as_of},
        )
        .scalars()
        .all()
    )
    currencies = {str(value) for value in rows if value is not None}
    if not currencies or len(currencies) != 1:
        raise AppError(
            ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE,
            "company statements require one effective functional currency across the reported history",
        )
    current = session.execute(
        text(
            "SELECT functional_currency FROM platform.company_configuration "
            "WHERE tenant_id = :tenant AND company_id = :company "
            "AND recorded_to IS NULL AND effective_from <= :as_of "
            "AND (effective_to IS NULL OR :as_of < effective_to)"
        ),
        {"tenant": str(tenant_id), "company": str(company_id), "as_of": as_of},
    ).scalar_one_or_none()
    if current is None:
        raise AppError(
            ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE,
            "company has no effective functional currency for the statement date",
        )
    return str(current)


def profit_and_loss(
    tenant_id: uuid.UUID,
    *,
    start: datetime.date,
    end: datetime.date,
    currency: str = "BDT",
    prior_start: datetime.date | None = None,
    prior_end: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> StatementOut:
    """Profit and loss for a range, optionally with the comparison period beside it."""
    if end < start:
        raise AppError(ErrorCode.VALIDATION_FAILED, "the period end cannot precede its start")
    if (prior_start is None) != (prior_end is None):
        raise AppError(
            ErrorCode.VALIDATION_FAILED,
            "a comparison period needs both a start and an end",
        )
    if prior_start is not None and prior_end is not None and prior_end < prior_start:
        raise AppError(ErrorCode.VALIDATION_FAILED, "the comparison period end precedes its start")
    with tenant_session(tenant_id) as session:
        if company_id is not None:
            currency = _company_report_currency(session, tenant_id, company_id, as_of=end)
            if prior_end is not None:
                prior_currency = _company_report_currency(session, tenant_id, company_id, as_of=prior_end)
                if prior_currency != currency:
                    raise AppError(
                        ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE,
                        "comparative company statements cannot span a functional-currency change",
                    )
        movements = _load_movements(
            session, tenant_id, start=start, end=end, include_closing=False, company_id=company_id
        )
        prior = (
            _load_movements(
                session,
                tenant_id,
                start=prior_start,
                end=prior_end,
                include_closing=False,
                company_id=company_id,
            )
            if prior_start is not None and prior_end is not None
            else None
        )
    return build_statement(
        "PL",
        movements,
        currency=currency,
        as_of=end,
        period_start=start,
        computed_section=None,
        prior=prior,
        company_id=company_id,
    )


def balance_sheet(
    tenant_id: uuid.UUID,
    *,
    as_of: datetime.date | None = None,
    currency: str = "BDT",
    prior_as_of: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> StatementOut:
    """Balance sheet as of a date, optionally with the comparison date beside it.

    `as_of` defaults to the **tenant's** business day (epic E20, ADR-0029) — the day being worked, not the
    server's. The statement says which date it used, so the default is never silent.
    """
    with tenant_session(tenant_id) as session:
        as_of = as_of or tenant_business_date(session, tenant_id)
        if company_id is not None:
            currency = _company_report_currency(session, tenant_id, company_id, as_of=as_of)
            if prior_as_of is not None:
                prior_currency = _company_report_currency(session, tenant_id, company_id, as_of=prior_as_of)
                if prior_currency != currency:
                    raise AppError(
                        ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE,
                        "comparative company statements cannot span a functional-currency change",
                    )
        movements = _load_movements(session, tenant_id, start=None, end=as_of, company_id=company_id)
        computed = _computed_line(session, tenant_id)
        prior = (
            _load_movements(session, tenant_id, start=None, end=prior_as_of, company_id=company_id)
            if prior_as_of is not None
            else None
        )
    if prior is not None:
        # Both columns must balance on their own before they are put next to each other.
        assert_balanced(
            build_statement(
                "BS", prior, currency=currency, as_of=prior_as_of or as_of, computed_section=computed
            )
        )
    return assert_balanced(
        build_statement(
            "BS",
            movements,
            currency=currency,
            as_of=as_of,
            computed_section=computed,
            prior=prior,
            company_id=company_id,
        )
    )


# ----------------------------------------------------- statement of changes in equity (E04c)
def _signed(account_type: str, debit: Decimal, credit: Decimal) -> Decimal:
    """Balance-sheet sign: a debit increases an asset and reduces everything else."""
    if account_type in PL_TYPES:
        return credit - debit
    if account_type == "ASSET":
        return debit - credit
    return credit - debit


def equity_statement(
    tenant_id: uuid.UUID,
    *,
    start: datetime.date,
    end: datetime.date,
    currency: str = "BDT",
    company_id: uuid.UUID | None = None,
) -> EquityStatementOut:
    if end < start:
        raise AppError(ErrorCode.VALIDATION_FAILED, "the period end cannot precede its start")
    with tenant_session(tenant_id) as session:
        if company_id is not None:
            currency = _company_report_currency(session, tenant_id, company_id, as_of=end)
        opening_movements = _load_movements(
            session, tenant_id, start=None, end=start - datetime.timedelta(days=1), company_id=company_id
        )
        range_movements = _load_movements(session, tenant_id, start=start, end=end, company_id=company_id)
        # Epic E16: the *result* of the period is trading only. The equity roll-forward still needs the
        # closing entries (they are the movement into retained earnings), but the result beside it must
        # not be the closing entry's inversion of every profit-and-loss account.
        result_movements = _load_movements(
            session, tenant_id, start=start, end=end, include_closing=False, company_id=company_id
        )
    return build_equity_statement(
        opening_movements,
        range_movements,
        currency=currency,
        start=start,
        end=end,
        result_movements=result_movements,
        company_id=company_id,
    )


def build_equity_statement(
    opening_movements: list[Movement],
    range_movements: list[Movement],
    *,
    currency: str,
    start: datetime.date,
    end: datetime.date,
    result_movements: list[Movement] | None = None,
    company_id: uuid.UUID | None = None,
) -> EquityStatementOut:
    """Roll every equity account forward, and tie the change to the result for the period.

    Two independent groupings have to agree before this renders:

    * the *ledger* balances over the range (sum of base debits equals sum of base credits);
    * every account sits in a section of the statement its own type belongs to. When those
      disagree the numbers below would still add up while meaning nothing, which is the exact
      failure this epic is built to make impossible.
    """
    unmapped = _unmapped(range_movements)
    if unmapped:
        raise AppError(
            ErrorCode.FIN_MAPPING_INCOMPLETE,
            f"{len(unmapped)} account(s) with a movement are not mapped: {', '.join(unmapped[:20])}",
            extra={"accounts": unmapped},
        )
    unmapped_opening = _unmapped(opening_movements)
    if unmapped_opening:
        raise AppError(
            ErrorCode.FIN_MAPPING_INCOMPLETE,
            "an opening balance is not mapped: " + ", ".join(unmapped_opening[:20]),
            extra={"accounts": unmapped_opening},
        )

    #: The period's result is computed from trading movements only when the caller supplies them
    #: (`equity_statement` does); a caller that passes nothing gets the raw range, which is what a
    #: period with no closing entry in it wants anyway.
    result_source = result_movements if result_movements is not None else range_movements

    def pl_result(movements: list[Movement]) -> Decimal:
        income = sum((m.amount for m in movements if m.moved and m.account_type == "INCOME"), Decimal("0"))
        expense = sum((m.amount for m in movements if m.moved and m.account_type == "EXPENSE"), Decimal("0"))
        return income - expense

    equity_types = ("EQUITY",)
    opening: dict[str, Decimal] = {}
    names: dict[str, str] = {}
    for movement in opening_movements:
        if movement.account_type in equity_types:
            names[movement.account_code] = movement.account_name
            opening[movement.account_code] = (
                opening.get(movement.account_code, Decimal("0")) + movement.amount
            )
    movement_in_equity: dict[str, Decimal] = {}
    for row_movement in range_movements:
        if row_movement.account_type in equity_types:
            names[row_movement.account_code] = row_movement.account_name
            movement_in_equity[row_movement.account_code] = (
                movement_in_equity.get(row_movement.account_code, Decimal("0")) + row_movement.amount
            )

    rows: list[EquityRowOut] = []
    for code in sorted(set(opening) | set(movement_in_equity)):
        opening_balance = opening.get(code, Decimal("0"))
        change = movement_in_equity.get(code, Decimal("0"))
        closing_balance = opening_balance + change
        if opening_balance == 0 and change == 0:
            continue
        rows.append(
            EquityRowOut(
                account_code=code,
                account_name=names[code],
                opening_balance=opening_balance,
                movement=change,
                closing_balance=closing_balance,
            )
        )

    opening_equity = sum((row.opening_balance for row in rows), Decimal("0"))
    closing_equity = sum((row.closing_balance for row in rows), Decimal("0"))
    movements_in_equity = sum((row.movement for row in rows), Decimal("0"))

    # Control 1: the ledger must balance over the range, in base currency.
    ledger_net = sum((m.debit - m.credit for m in range_movements if m.moved), Decimal("0"))
    # Control 2: an account must not report into the other statement's sections. Computed
    # from account types and section statements, which are independent facts.
    conflicts = sorted(
        {
            m.account_code
            for m in range_movements
            if m.moved and m.statement is not None and (m.account_type in PL_TYPES) != (m.statement == "PL")
        }
    )
    reconciled = ledger_net == 0 and not conflicts
    if not reconciled:
        raise AppError(
            ErrorCode.FIN_EQUITY_UNRECONCILED,
            "the equity movement does not agree with the ledger; the statement is withheld",
            extra={
                "ledger_net": str(ledger_net),
                "cross_statement_accounts": conflicts[:20],
            },
        )

    return EquityStatementOut(
        currency=currency,
        company_id=company_id,
        period_start=start,
        period_end=end,
        rows=rows,
        opening_equity=opening_equity,
        closing_equity=closing_equity,
        movements_in_equity=movements_in_equity,
        result_for_period=pl_result(result_source),
        # `unclosed_result_*` is the profit-and-loss residue still sitting on the ledger: the whole
        # range, closing entries included, so it falls to nil once the result has been transferred.
        unclosed_result_at_start=pl_result(opening_movements),
        unclosed_result_at_end=pl_result(opening_movements) + pl_result(range_movements),
        reconciled=reconciled,
    )


# ---------------------------------------------------------------- cash-flow statement (E04c)
def cash_flow_statement(
    tenant_id: uuid.UUID,
    *,
    start: datetime.date,
    end: datetime.date,
    currency: str = "BDT",
    company_id: uuid.UUID | None = None,
) -> CashFlowOut:
    if end < start:
        raise AppError(ErrorCode.VALIDATION_FAILED, "the period end cannot precede its start")
    with tenant_session(tenant_id) as session:
        if company_id is not None:
            currency = _company_report_currency(session, tenant_id, company_id, as_of=end)
        # Epic E16: `build_cash_flow_statement` derives the period's result from the profit-and-loss
        # accounts, and a closing entry inverts exactly those. Excluding it leaves the cash accounts
        # untouched (a closing entry moves no cash) and the result right — before this, a year of
        # closes reported a result of nil beside a cash movement of 60,000.
        movements = _load_movements(
            session, tenant_id, start=start, end=end, include_closing=False, company_id=company_id
        )
    return build_cash_flow_statement(
        movements, currency=currency, start=start, end=end, company_id=company_id
    )


def build_cash_flow_statement(
    movements: list[Movement],
    *,
    currency: str,
    start: datetime.date,
    end: datetime.date,
    company_id: uuid.UUID | None = None,
) -> CashFlowOut:
    """Indirect-method cash flow, reconciled against the movement on cash accounts.

    The statement is assembled from three tenant facts and nothing else: which accounts are
    cash, which balance-sheet section each account reports into, and which cash-flow category
    the tenant gave that section. A section with a balance and no category blocks the
    statement (`FIN-CASHFLOW-UNCLASSIFIED`) rather than being pushed into operating.
    """
    mapped = [m for m in movements if m.moved]
    unmapped = _unmapped(mapped)
    if unmapped:
        raise AppError(
            ErrorCode.FIN_MAPPING_INCOMPLETE,
            f"{len(unmapped)} account(s) with a movement are not mapped: {', '.join(unmapped[:20])}",
            extra={"accounts": unmapped},
        )

    cash = [m for m in mapped if m.is_cash]
    if not cash:
        raise AppError(
            ErrorCode.FIN_CASHFLOW_NO_CASH,
            "no account is flagged as cash, so a cash-flow statement has nothing to reconcile to",
        )

    non_cash_bs = [m for m in mapped if m.account_type in BS_TYPES and not m.is_cash]
    unclassified = sorted({str(m.section_code) for m in non_cash_bs if m.cashflow_category is None})
    if unclassified:
        raise AppError(
            ErrorCode.FIN_CASHFLOW_UNCLASSIFIED,
            "these balance-sheet sections moved but have no cash-flow category: " + ", ".join(unclassified),
            extra={"sections": unclassified},
        )

    grouped: dict[tuple[str, str, str], Decimal] = {}
    for movement in non_cash_bs:
        key = (
            str(movement.cashflow_category),
            str(movement.section_code),
            str(movement.section_name),
        )
        # Cash impact of a balance-sheet movement: a net debit consumes cash, a net credit
        # provides it — the same sign rule for an asset increase and a liability increase.
        impact = -(movement.debit - movement.credit)
        grouped[key] = grouped.get(key, Decimal("0")) + impact

    def lines_for(category: str) -> list[CashFlowLineOut]:
        return [
            CashFlowLineOut(
                section_code=section_code,
                section_name=section_name,
                category=category,  # type: ignore[arg-type]
                amount=amount,
            )
            for (cat, section_code, section_name), amount in sorted(
                grouped.items(), key=lambda item: (item[0][1], item[0][2])
            )
            if cat == category
        ]

    operating = lines_for("OPERATING")
    investing = lines_for("INVESTING")
    financing = lines_for("FINANCING")

    income = sum((m.amount for m in mapped if m.account_type == "INCOME"), Decimal("0"))
    expense = sum((m.amount for m in mapped if m.account_type == "EXPENSE"), Decimal("0"))
    result_for_period = income - expense

    net_operating = sum((line.amount for line in operating), Decimal("0"))
    net_investing = sum((line.amount for line in investing), Decimal("0"))
    net_financing = sum((line.amount for line in financing), Decimal("0"))
    net_cash_flow = result_for_period + net_operating + net_investing + net_financing

    cash_movement = sum((m.debit - m.credit for m in cash), Decimal("0"))
    reconciled = net_cash_flow == cash_movement
    if not reconciled:
        raise AppError(
            ErrorCode.FIN_CASHFLOW_UNRECONCILED,
            "the cash-flow statement does not reconcile to the movement on cash accounts",
            extra={
                "net_cash_flow": str(net_cash_flow),
                "cash_movement": str(cash_movement),
                "difference": str(net_cash_flow - cash_movement),
            },
        )

    return CashFlowOut(
        currency=currency,
        company_id=company_id,
        period_start=start,
        period_end=end,
        result_for_period=result_for_period,
        operating=operating,
        investing=investing,
        financing=financing,
        net_operating=net_operating,
        net_investing=net_investing,
        net_financing=net_financing,
        net_cash_flow=net_cash_flow,
        cash_movement=cash_movement,
        reconciled=reconciled,
        cash_accounts=sorted({m.account_code for m in cash}),
    )


# ------------------------------------------------------------------- the projection's witness (E29)
ROLLUP_DRIFT_LIMIT = 100


def verify_projection(tenant_id: uuid.UUID, *, as_of: datetime.date | None = None) -> AccountRollupCheckOut:
    """Does the projection still say what the lines say? (epic E29, ADR-0038)

    The projections in this module are now what the statements read, so a projection that is wrong is a statement
    that is wrong *quickly*. `fin.verify_account_rollup` recomputes the same figures from `fin.journal_line` and hands
    back only the accounts where the two disagree — so a clean answer costs one aggregate and says nothing, and a
    dirty one costs nothing extra and names the accounts.

    This is a control, not a report: it is O(book) on purpose, it is permission-separated from the reports
    (`finance.ledger.verify`) so that reading a trial balance does not entitle anybody to run a full-scan check, and
    it never repairs anything. Repair is `fin.rebuild_account_rollup(tenant)`, which an operator holds and the
    runtime role does not — an application that can fix its own projection can hide its own drift.
    """
    with tenant_session(tenant_id) as session:
        as_of = as_of or tenant_business_date(session, tenant_id)
        rows = session.execute(
            text(
                """
                SELECT account_id, code, projected_debit, ledger_debit,
                       projected_credit, ledger_credit, projected_lines, ledger_lines
                  FROM fin.verify_account_rollup(:tenant, :as_of)
                """
            ),
            {"tenant": str(tenant_id), "as_of": as_of},
        ).all()
        projection_rows = session.scalar(
            text(
                "SELECT count(*) FROM fin.account_rollup "
                "WHERE tenant_id = :tenant AND entry_date <= :as_of"
            ),
            {"tenant": str(tenant_id), "as_of": as_of},
        )
        company_projection_rows = session.scalar(
            text(
                "SELECT count(*) FROM fin.account_company_rollup "
                "WHERE tenant_id = :tenant AND entry_date <= :as_of"
            ),
            {"tenant": str(tenant_id), "as_of": as_of},
        )
        company_projections_checked = session.scalar(
            text(
                "SELECT count(*) FROM ("
                "SELECT company_id FROM fin.journal_entry WHERE tenant_id = :tenant AND company_id IS NOT NULL "
                "AND status IN ('POSTED', 'REVERSED') AND entry_date <= :as_of "
                "UNION SELECT company_id FROM fin.account_company_rollup "
                "WHERE tenant_id = :tenant AND entry_date <= :as_of) companies"
            ),
            {"tenant": str(tenant_id), "as_of": as_of},
        )
        company_drift_rows = session.execute(
            text(
                "SELECT c.company_id, d.account_id, d.code, d.projected_debit, d.ledger_debit, "
                "d.projected_credit, d.ledger_credit, d.projected_lines, d.ledger_lines "
                "FROM (SELECT company_id FROM fin.journal_entry WHERE tenant_id = :tenant AND company_id IS NOT NULL "
                "AND status IN ('POSTED', 'REVERSED') AND entry_date <= :as_of "
                "UNION SELECT company_id FROM fin.account_company_rollup "
                "WHERE tenant_id = :tenant AND entry_date <= :as_of) c "
                "CROSS JOIN LATERAL fin.verify_account_company_rollup(:tenant, c.company_id, :as_of) d"
            ),
            {"tenant": str(tenant_id), "as_of": as_of},
        ).all()
    drift = [
        RollupDriftRow(
            company_id=None,
            account_code=code,
            projected_debit=Decimal(projected_debit),
            ledger_debit=Decimal(ledger_debit),
            projected_credit=Decimal(projected_credit),
            ledger_credit=Decimal(ledger_credit),
            projected_lines=int(projected_lines),
            ledger_lines=int(ledger_lines),
        )
        for _account, code, projected_debit, ledger_debit, projected_credit, ledger_credit, projected_lines, ledger_lines in rows
    ]
    drift.extend(
        RollupDriftRow(
            company_id=company_id,
            account_code=code,
            projected_debit=Decimal(projected_debit),
            ledger_debit=Decimal(ledger_debit),
            projected_credit=Decimal(projected_credit),
            ledger_credit=Decimal(ledger_credit),
            projected_lines=int(projected_lines),
            ledger_lines=int(ledger_lines),
        )
        for company_id, _account, code, projected_debit, ledger_debit, projected_credit, ledger_credit, projected_lines, ledger_lines in company_drift_rows
    )
    return AccountRollupCheckOut(
        as_of=as_of,
        consistent=not drift,
        accounts_with_drift=len(drift),
        # The size of the tenant and company projections; both are derived from the same immutable ledger lines.
        projection_rows=int(projection_rows or 0),
        company_projections_checked=int(company_projections_checked or 0),
        company_projection_rows=int(company_projection_rows or 0),
        drift=drift[:ROLLUP_DRIFT_LIMIT],
        drift_truncated=len(drift) > ROLLUP_DRIFT_LIMIT,
    )


# ------------------------------------------------------- what the planner knows (E41, ADR-0050)
#: The ledger tables and both derived projections used by finance reports. If the planner has no statistics for these,
#: it plans the drill-down as if the book held one entry, and E41 measured that at 1,132 ms against 33.7 ms.
BOOK_TABLES = (
    "fin.journal_entry",
    "fin.journal_line",
    "fin.account_rollup",
    "fin.account_company_rollup",
)


def book_statistics(tenant_id: uuid.UUID) -> list[TableStatistics]:
    """What the planner knows about the tables the reports read (epic E41, ADR-0050).

    Read inside the tenant's transaction like every other service read, although the answer is a property of the
    database rather than of the tenant: `pg_stats` is not row-level-secured, and every tenant of an installation
    shares these three tables. A control that reports "the book cannot be planned" therefore reports the same thing
    to every tenant that asks, which is honest — the degradation is not one tenant's.
    """
    with tenant_session(tenant_id) as session:
        return table_statistics(session, BOOK_TABLES)


# --------------------------------------------------------------------- drill-down (E04c)
LEDGER_ROW_LIMIT = 2000

#: The page is bounded **in the database**. E31 measured the drill-down at 1.2 s median and 6.2 s p95 with sixteen
#: readers, and part of the reason was here: every call fetched a whole year of an account's lines — six thousand
#: rows, thirteen columns — so that Python could keep two thousand of them and sum the rest. A report that asks for
#: everything and throws most of it away pays for the throwing away on the event loop, where every reader queues.
_LEDGER_SQL = """
SELECT l.entry_id, e.entry_no, e.entry_date, e.description, e.source_type, e.status,
       l.debit, l.credit, l.base_debit, l.base_credit, l.currency,
       p.code AS rd_project_code, l.memo
  FROM fin.journal_line l
  JOIN fin.journal_entry e ON e.id = l.entry_id AND e.tenant_id = l.tenant_id
  LEFT JOIN fin.rd_project p ON p.id = l.rd_project_id AND p.tenant_id = l.tenant_id
 WHERE l.tenant_id = :tenant AND l.account_id = :account_id
   AND e.company_id IS NULL
   AND e.status IN ('POSTED', 'REVERSED')
   AND e.entry_date BETWEEN :start_date AND :end_date
 ORDER BY e.entry_date, e.entry_no, l.line_no
 LIMIT :limit
"""

#: Opening balance **and** window totals, from the projection (epic E32, ADR-0041). Both ends of the drill-down now
#: come from `fin.account_rollup`: before E29 the opening balance scanned every line before the window, and until E32
#: the totals summed whatever the page query had fetched — which is why a one-year drill-down had to fetch a year to
#: add it up. `lines` is the projection's own count, so `truncated` no longer depends on how much was fetched.
_LEDGER_TOTALS_SQL = """
WITH company_movement AS (
    SELECT tenant_id, account_id, entry_date, closing,
           sum(debit) AS debit, sum(credit) AS credit, sum(lines) AS lines
      FROM fin.account_company_rollup
     WHERE tenant_id = :tenant AND account_id = :account_id AND entry_date <= :end_date
     GROUP BY tenant_id, account_id, entry_date, closing
), legacy_movement AS (
    SELECT r.entry_date, r.debit - coalesce(c.debit, 0) AS debit,
           r.credit - coalesce(c.credit, 0) AS credit,
           r.lines - coalesce(c.lines, 0) AS lines
      FROM fin.account_rollup r
      LEFT JOIN company_movement c
        ON c.tenant_id = r.tenant_id AND c.account_id = r.account_id
       AND c.entry_date = r.entry_date AND c.closing = r.closing
     WHERE r.tenant_id = :tenant AND r.account_id = :account_id
)
SELECT COALESCE(SUM(debit) FILTER (WHERE entry_date < :start_date), 0) AS opening_debit,
       COALESCE(SUM(credit) FILTER (WHERE entry_date < :start_date), 0) AS opening_credit,
       COALESCE(SUM(debit) FILTER (WHERE entry_date >= :start_date AND entry_date <= :end_date), 0)
           AS window_debit,
       COALESCE(SUM(credit) FILTER (WHERE entry_date >= :start_date AND entry_date <= :end_date), 0)
           AS window_credit,
       COALESCE(SUM(lines) FILTER (WHERE entry_date >= :start_date AND entry_date <= :end_date), 0)
           AS window_lines
  FROM legacy_movement
"""


def account_ledger(
    tenant_id: uuid.UUID,
    account_code: str,
    *,
    start: datetime.date,
    end: datetime.date,
    currency: str = "BDT",
) -> AccountLedgerOut:
    """The posted lines behind one account's movement — the drill-down behind every line.

    Three reads, each from the cheapest place that can answer it (epic E32, ADR-0041): the **page** from
    `fin.journal_line`, bounded by `LEDGER_ROW_LIMIT` in the query rather than in Python; the **opening balance** and
    the **window totals** from `fin.account_rollup`, one row per account per day. Before E32 the totals were summed
    from the fetched rows, which meant a drill-down had to fetch a year of lines to report a year's movement.
    """
    if end < start:
        raise AppError(ErrorCode.VALIDATION_FAILED, "the period end cannot precede its start")
    with tenant_session(tenant_id) as session:
        account = session.scalar(
            select(Account).where(Account.tenant_id == tenant_id, Account.code == account_code)
        )
        if account is None:
            raise AppError(ErrorCode.FIN_ACCOUNT_UNKNOWN, f"no account with code {account_code}")
        params = {
            "tenant": str(tenant_id),
            "account_id": str(account.id),
            "start_date": start,
            "end_date": end,
        }
        rows = session.execute(text(_LEDGER_SQL), {**params, "limit": LEDGER_ROW_LIMIT}).all()
        totals = session.execute(text(_LEDGER_TOTALS_SQL), params).one()
        details = AccountLedgerOut(
            account_code=account.code,
            account_name=account.name,
            account_type=account.account_type,
            currency=currency,
            period_start=start,
            period_end=end,
            opening_balance=Decimal(totals.opening_debit) - Decimal(totals.opening_credit),
            rows=[
                LedgerRowOut(
                    entry_id=entry_id,
                    entry_no=entry_no,
                    entry_date=entry_date,
                    description=description,
                    source_type=source_type,
                    status=entry_status,
                    debit=Decimal(debit),
                    credit=Decimal(credit),
                    base_debit=Decimal(base_debit),
                    base_credit=Decimal(base_credit),
                    currency=line_currency,
                    rd_project_code=project_code,
                    memo=memo,
                )
                for (
                    entry_id,
                    entry_no,
                    entry_date,
                    description,
                    source_type,
                    entry_status,
                    debit,
                    credit,
                    base_debit,
                    base_credit,
                    line_currency,
                    project_code,
                    memo,
                ) in rows
            ],
            total_debit=Decimal(totals.window_debit),
            total_credit=Decimal(totals.window_credit),
            closing_balance=Decimal("0"),
            # The projection knows how many lines the window holds, so "there was more than fits" is answered
            # without fetching the part that did not fit.
            truncated=totals.window_lines > LEDGER_ROW_LIMIT,
        )
    details.closing_balance = details.opening_balance + details.total_debit - details.total_credit
    return details


# --------------------------------------------------------------------- period close
CLOSE_STEPS = (
    "PERIOD_OPEN",
    "NO_DRAFT_ENTRIES",
    "ALL_BALANCES_MAPPED",
    "LEDGER_BALANCED",
    # E09: goods received and not yet invoiced, reconciled rather than demanded to be nil.
    "GRIR_RECONCILED",
    # E14: the same argument on the other side of the ledger. A close that reconciles what the
    # business owes and says nothing about what it is owed is a checklist with a blind side.
    "AR_RECONCILED",
    # E23: the other side of the same blind spot (defect D-90). E14 added receivables because a close
    # that reconciles what the business owes and not what it is owed has a blind side; the mirror — what
    # it *owes* — was missing for nine epics. One helper now answers for both sides.
    "AP_RECONCILED",
    # E47: company/item carrying value must match the mapped inventory asset balance before lock.
    "INVENTORY_VALUATION_RECONCILED",
    # E17: the result. A lock that says nothing about an untransferred result hides the fact that the
    # period closed with profit sitting outside retained earnings (defect D-84). Reported, not blocked:
    # an untransferred result is a legitimate state, and the door now stays open after the lock.
    "RESULT_TRANSFERRED",
)

#: The two subledger steps, described once. A step's code decides which side it is about; everything else —
#: the skip when nothing is declared, the date, the sentence — is the same for both, which is the point.
SUBLEDGER_STEPS: dict[str, tuple[str, str, str]] = {
    "AR_RECONCILED": ("CUSTOMER", "customer", "receivables"),
    "AP_RECONCILED": ("SUPPLIER", "payable", "payables"),
}


def inventory_valuation_step(
    session: Session,
    tenant_id: uuid.UUID,
    ends_on: datetime.date,
    *,
    company_id: uuid.UUID | None,
) -> tuple[str, str, str]:
    """Reconcile a company valuation scope for the period, or explicitly skip legacy periods."""
    if company_id is None:
        return (
            "INVENTORY_VALUATION_RECONCILED",
            STEP_SKIPPED,
            "legacy tenant period has no company-specific inventory valuation scope",
        )
    policies = session.execute(
        text(
            "SELECT count(*) FROM inv.valuation_policy " "WHERE tenant_id = :tenant AND company_id = :company"
        ),
        {"tenant": tenant_id, "company": company_id},
    ).scalar_one()
    if not policies:
        return (
            "INVENTORY_VALUATION_RECONCILED",
            STEP_SKIPPED,
            "no company/item inventory valuation policies are configured",
        )
    drift = (
        session.execute(
            text(
                "SELECT inventory_account_id, currency, subledger_value, gl_value, drift "
                "FROM inv.verify_valuation_gl(:tenant, :through) "
                "WHERE company_id = :company ORDER BY inventory_account_id"
            ),
            {"tenant": tenant_id, "through": ends_on, "company": company_id},
        )
        .mappings()
        .all()
    )
    if drift:
        details = "; ".join(
            f"account {row['inventory_account_id']}: subledger {row['subledger_value']} "
            f"{row['currency']}, GL {row['gl_value']}, drift {row['drift']}"
            for row in drift[:5]
        )
        if len(drift) > 5:
            details += f"; and {len(drift) - 5} more account(s)"
        return "INVENTORY_VALUATION_RECONCILED", STEP_FAILED, details[:500]
    return (
        "INVENTORY_VALUATION_RECONCILED",
        STEP_PASSED,
        "company/item valuation subledger agrees with mapped GL inventory accounts",
    )


def subledger_step(
    code: str,
    session: Session,
    tenant_id: uuid.UUID,
    ends_on: datetime.date,
    *,
    company_id: uuid.UUID | None = None,
) -> tuple[str, str, str]:
    """Reconcile the selected scope, or every scope for a legacy tenant period."""
    from app.finance import ap, ar  # noqa: PLC0415 - reporting is imported by their module family

    party_type, label, plural = SUBLEDGER_STEPS[code]
    module = ar if party_type == "CUSTOMER" else ap
    from app.finance.models import (  # noqa: PLC0415 - shared finance models
        ApDocument,
        ArDocument,
        CompanyArControl,
    )
    from app.platform.organisation.models import CompanyConfigurationVersion  # noqa: PLC0415

    document_model = ArDocument if party_type == "CUSTOMER" else ApDocument
    missing_company_query = select(document_model.company_id).where(
        document_model.tenant_id == tenant_id,
        document_model.company_id.is_not(None),
        document_model.status == "POSTED",
        document_model.document_date <= ends_on,
        ~select(CompanyArControl.company_id)
        .where(
            CompanyArControl.tenant_id == document_model.tenant_id,
            CompanyArControl.company_id == document_model.company_id,
            CompanyArControl.party_type == party_type,
            CompanyArControl.account_id == document_model.control_account_id,
        )
        .exists(),
    )
    missing_currency_query = select(document_model.company_id).where(
        document_model.tenant_id == tenant_id,
        document_model.company_id.is_not(None),
        document_model.status == "POSTED",
        document_model.document_date <= ends_on,
        ~select(CompanyConfigurationVersion.company_id)
        .where(
            CompanyConfigurationVersion.tenant_id == document_model.tenant_id,
            CompanyConfigurationVersion.company_id == document_model.company_id,
            CompanyConfigurationVersion.recorded_to.is_(None),
            CompanyConfigurationVersion.functional_currency == document_model.currency,
            CompanyConfigurationVersion.effective_from <= document_model.document_date,
            or_(
                CompanyConfigurationVersion.effective_to.is_(None),
                document_model.document_date < CompanyConfigurationVersion.effective_to,
            ),
        )
        .exists(),
    )
    if company_id is not None:
        missing_company_query = missing_company_query.where(document_model.company_id == company_id)
        missing_currency_query = missing_currency_query.where(document_model.company_id == company_id)
    missing_company_ids = session.scalars(missing_company_query.distinct()).all()
    missing_currency_company_ids = session.scalars(missing_currency_query.distinct()).all()

    if company_id is not None:
        scopes: list[uuid.UUID | None] = (
            [company_id]
            if module.control_declared(session, tenant_id, party_type, company_id=company_id)
            else []
        )
    else:
        scopes = []
        if module.control_declared(session, tenant_id, party_type):
            scopes.append(None)  # the legacy tenant declaration covers only unscoped records
        scopes.extend(
            session.scalars(
                select(CompanyArControl.company_id).where(
                    CompanyArControl.tenant_id == tenant_id,
                    CompanyArControl.party_type == party_type,
                )
            ).all()
        )
    if not scopes and not missing_company_ids and not missing_currency_company_ids:
        return (
            code,
            STEP_SKIPPED,
            f"no {label} control account is declared; {plural} are not reconciled",
        )

    outcomes = [
        (scope, module.reconcile_in_session(session, tenant_id, as_of=ends_on, company_id=scope))
        for scope in scopes
    ]
    failed_count = (
        sum(not result.reconciled for _, result in outcomes)
        + len(missing_company_ids)
        + len(missing_currency_company_ids)
    )
    status = STEP_FAILED if failed_count else STEP_PASSED
    details = []
    if missing_company_ids:
        shown = ", ".join(str(scope) for scope in missing_company_ids[:4])
        suffix = "" if len(missing_company_ids) <= 4 else ", …"
        details.append(
            f"posted company documents lack a matching {label} control in "
            f"{len(missing_company_ids)} company scope(s): {shown}{suffix}"
        )
    if missing_currency_company_ids:
        shown = ", ".join(str(scope) for scope in missing_currency_company_ids[:4])
        suffix = "" if len(missing_currency_company_ids) <= 4 else ", …"
        details.append(
            f"posted company documents lack matching effective functional currency in "
            f"{len(missing_currency_company_ids)} company scope(s): {shown}{suffix}"
        )
    for scope, result in sorted(outcomes, key=lambda item: item[1].reconciled):
        prefix = f"company {scope}: " if scope is not None else "unscoped tenant: "
        details.append(
            f"{prefix}ledger {result.ledger_balance} against a subledger of {result.subledger_open} "
            f"({result.open_document_count} open document(s), difference {result.difference})"
        )
    detail = "; ".join(details)
    if len(detail) > 480:
        detail = detail[:440].rsplit("; ", 1)[0] + f"; scopes={len(details)}, failed={failed_count}"
    return code, status, detail


#: A step answers one of three things, and "not checked" is not "fine": a tenant that declares no
#: GR/IR account has its accrual step recorded as SKIPPED with the reason, never as PASSED, because a
#: checklist that cannot tell the two apart is not a checklist.
STEP_PASSED = "PASSED"
STEP_FAILED = "FAILED"
STEP_SKIPPED = "SKIPPED"


def _draft_count(
    session: Session, tenant_id: uuid.UUID, period: object, *, company_id: uuid.UUID | None = None
) -> int:
    from app.finance.models import FiscalPeriod

    assert isinstance(period, FiscalPeriod)
    scope_clause = "company_id IS NULL" if company_id is None else "company_id = :company"
    return int(
        session.scalar(
            text(
                "SELECT count(*) FROM fin.journal_entry "
                f"WHERE tenant_id = :t AND {scope_clause} AND status = 'DRAFT' "
                "AND entry_date BETWEEN :s AND :e"
            ),
            {
                "t": str(tenant_id),
                "company": str(company_id) if company_id is not None else None,
                "s": period.starts_on,
                "e": period.ends_on,
            },
        )
        or 0
    )


#: How many unfinished documents the checklist names before it stops counting them out. A reviewer needs
#: the first few by name to act; a close is not a report. The budget is a second bound, because a name can be
#: long: `CloseStep.detail` is 500 characters and a list that overflows it would be cut mid-document.
DRAFT_NAMES_SHOWN = 20
DRAFT_DETAIL_BUDGET = 380


def _draft_documents_in_session(
    session: Session,
    tenant_id: uuid.UUID,
    period: object,
    *,
    company_id: uuid.UUID | None = None,
) -> list[tuple[str, str]]:
    """Draft invoices and bills whose date falls in the period (epic E23, defect D-91).

    A draft is not in the ledger yet, so `_draft_count` cannot see it — but it carries the date it *will*
    post on, and after the lock that date is inside a closed month. A checklist that counts draft journals
    and not draft documents is counting half of the unfinished month.
    """
    from app.finance.models import FiscalPeriod

    assert isinstance(period, FiscalPeriod)
    names: list[tuple[str, str]] = []
    scope_clause = "company_id IS NULL" if company_id is None else "company_id = :company"
    sides = (
        ("fin.ar_document", "invoice"),
        ("fin.ap_document", "bill"),
    )
    for table, label in sides:
        rows = session.execute(
            text(
                f"SELECT document_no FROM {table} "  # noqa: S608 — table and scope clause are literals
                f"WHERE tenant_id = :t AND {scope_clause} AND status = 'DRAFT' "
                "AND document_date BETWEEN :s AND :e "
                "ORDER BY document_no"
            ),
            {
                "t": str(tenant_id),
                "company": str(company_id) if company_id is not None else None,
                "s": period.starts_on,
                "e": period.ends_on,
            },
        ).scalars()
        names.extend((number, label) for number in rows)
    return names


def draft_summary(entries: int, documents: Sequence[tuple[str, str]]) -> str:
    """The `NO_DRAFT_ENTRIES` detail: what is unfinished, by kind and by name (epic E23).

    Pure, so the wording can be proved without a database. A count tells a reviewer there is work; a name
    tells them which work — and a document with no entry beside it is exactly the case this step used to miss.
    """
    parts: list[str] = []
    if entries:
        parts.append(f"{entries} draft entr{'y' if entries == 1 else 'ies'}")
    if documents:
        shown: list[str] = []
        for number, label in documents[:DRAFT_NAMES_SHOWN]:
            candidate = f"{number} ({label})"
            # The first name is always printed, however long it is; after that the budget decides.
            if shown and len(", ".join([*shown, candidate])) > DRAFT_DETAIL_BUDGET:
                break
            shown.append(candidate)
        more = len(documents) - len(shown)
        suffix = f" and {more} more" if more > 0 else ""
        parts.append(
            f"{len(documents)} draft document{'s' if len(documents) != 1 else ''}: "
            f"{', '.join(shown)}{suffix}"
        )
    if not parts:
        return "no draft entries and no draft documents in the period"
    return " and ".join(parts) + " in the period"


def run_close(
    tenant_id: uuid.UUID,
    period_id: uuid.UUID,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> CloseRunRead:
    """Close a period through a recorded checklist.

    A run that fails is still recorded and returned: the refusal *is* the evidence. The
    period only locks when every step passes, and the run, its steps and the lock commit in
    one transaction — there is no state where a period is closed without a checklist.
    """
    from app.finance.models import FiscalPeriod

    with tenant_session(tenant_id) as session:
        # Epic E19: the row lock comes **first**, before a single step is checked. The checklist reads the
        # period and then applies a write to it; without this lock a posting could commit in between, so the
        # run would record "no drafts, balanced, reconciled" about a period that no longer matched the
        # verdict it froze (defect D-86). `FOR UPDATE` waits for in-flight postings (they hold `FOR SHARE`,
        # `service._find_period`) and refuses the ones that arrive afterwards.
        period = session.get(FiscalPeriod, period_id, with_for_update=True)
        if period is None or period.tenant_id != tenant_id:
            raise AppError(ErrorCode.FIN_PERIOD_NOT_FOUND, "period does not exist")
        run = CloseRun(
            id=uuid7(),
            tenant_id=tenant_id,
            period_id=period.id,
            status="STARTED",
            started_by=actor.user_id,
        )
        session.add(run)
        session.flush()

        results: list[tuple[str, str, str]] = []

        briefs = _draft_count(session, tenant_id, period, company_id=period.company_id)
        results.append(
            (
                "PERIOD_OPEN",
                STEP_PASSED if period.status == "OPEN" else STEP_FAILED,
                f"period {period.code} is {period.status.lower()}",
            )
        )
        # E23 / D-91: a draft *document* is not an entry yet, so counting journals counted half the
        # unfinished month. A bill keyed in November and left in draft blocks the close exactly as a draft
        # journal does — after the lock it can never post on its own date.
        drafts = _draft_documents_in_session(session, tenant_id, period, company_id=period.company_id)
        results.append(
            (
                "NO_DRAFT_ENTRIES",
                STEP_PASSED if briefs == 0 and not drafts else STEP_FAILED,
                draft_summary(briefs, drafts),
            )
        )

        movements = _load_movements(
            session,
            tenant_id,
            start=period.starts_on,
            end=period.ends_on,
            company_id=period.company_id,
        )
        unmapped = _unmapped(movements)
        results.append(
            (
                "ALL_BALANCES_MAPPED",
                STEP_PASSED if not unmapped else STEP_FAILED,
                "every account with a balance is mapped"
                if not unmapped
                else f"unmapped accounts: {', '.join(unmapped[:20])}",
            )
        )

        # The step that decides whether a period may close reads the same projection the statements read (E29):
        # a checklist that balanced on the lines while the balance sheet in front of the reader balanced on
        # something else would be two opinions about one ledger.
        if period.company_id is not None:
            totals = session.execute(
                text(
                    "SELECT coalesce(sum(debit), 0), coalesce(sum(credit), 0) "
                    "FROM fin.account_company_rollup WHERE tenant_id = :t AND company_id = :company "
                    "AND entry_date BETWEEN :s AND :e"
                ),
                {
                    "t": str(tenant_id),
                    "company": str(period.company_id),
                    "s": period.starts_on,
                    "e": period.ends_on,
                },
            ).one()
        else:
            totals = session.execute(
                text(
                    "WITH company_movement AS ("
                    "SELECT tenant_id, account_id, entry_date, closing, sum(debit) AS debit, sum(credit) AS credit "
                    "FROM fin.account_company_rollup WHERE tenant_id = :t AND entry_date BETWEEN :s AND :e "
                    "GROUP BY tenant_id, account_id, entry_date, closing) "
                    "SELECT COALESCE(SUM(r.debit - coalesce(c.debit, 0)), 0), "
                    "COALESCE(SUM(r.credit - coalesce(c.credit, 0)), 0) "
                    "FROM fin.account_rollup r LEFT JOIN company_movement c "
                    "ON c.tenant_id = r.tenant_id AND c.account_id = r.account_id "
                    "AND c.entry_date = r.entry_date AND c.closing = r.closing "
                    "WHERE r.tenant_id = :t AND r.entry_date BETWEEN :s AND :e"
                ),
                {"t": str(tenant_id), "s": period.starts_on, "e": period.ends_on},
            ).one()
        debit, credit = Decimal(totals[0]), Decimal(totals[1])
        results.append(
            (
                "LEDGER_BALANCED",
                STEP_PASSED if debit == credit else STEP_FAILED,
                f"debits {debit} = credits {credit}"
                if debit == credit
                else f"debits {debit} <> credits {credit}",
            )
        )

        # E09: the fifth step. It *reconciles*; it never demands a nil balance, because goods received
        # and not yet invoiced is exactly what the account is for — blocking on it would push a tenant
        # to postpone a month-end receipt, which is the behaviour the accrual exists to expose.
        from app.procurement import grir  # noqa: PLC0415 - procurement reads this module's ledger

        recon = grir.reconcile_in_session(
            session, tenant_id, as_of=period.ends_on, company_id=period.company_id
        )
        if not recon.declared:
            results.append(
                (
                    "GRIR_RECONCILED",
                    STEP_SKIPPED,
                    "no GR/IR account is declared; goods received are not accrued",
                )
            )
        else:
            results.append(
                (
                    "GRIR_RECONCILED",
                    STEP_PASSED if recon.agrees else STEP_FAILED,
                    f"ledger {recon.ledger_balance} against a schedule of {recon.schedule_value} "
                    f"({recon.lines} open line(s), difference {recon.difference})",
                )
            )

        # E14 and E23: the two subledgers. Reconciled, never demanded to be nil — a tenant with open
        # invoices is a tenant doing business, not a tenant with a problem. A tenant that has declared no
        # control account is SKIPPED with the reason, because "nothing to check" and "checked and fine"
        # must not print the same. One helper answers for both sides so the two steps cannot drift: an
        # asymmetry between them is exactly how D-90 survived nine epics (ADR-0032).
        results.append(
            subledger_step("AR_RECONCILED", session, tenant_id, period.ends_on, company_id=period.company_id)
        )
        results.append(
            subledger_step("AP_RECONCILED", session, tenant_id, period.ends_on, company_id=period.company_id)
        )
        results.append(
            inventory_valuation_step(session, tenant_id, period.ends_on, company_id=period.company_id)
        )

        # E17: has the period's result reached retained earnings? `movements` is the whole period,
        # closing entries included, so the residue is nil exactly when a closing entry has cleared the
        # profit-and-loss accounts. SKIPPED is not a soft pass: it names the amount that is still sitting
        # in the income statement and says it can still be transferred.
        income = sum((m.amount for m in movements if m.moved and m.account_type == "INCOME"), Decimal("0"))
        expense = sum((m.amount for m in movements if m.moved and m.account_type == "EXPENSE"), Decimal("0"))
        residue = income - expense
        results.append(
            (
                "RESULT_TRANSFERRED",
                STEP_PASSED if residue == 0 else STEP_SKIPPED,
                "the period's result is nil; nothing is left in the profit-and-loss accounts"
                if residue == 0
                else f"{residue} of result is still unclosed; it stays transferable after the lock "
                "(post_closing_entries)",
            )
        )

        assert [code for code, _, _ in results] == list(CLOSE_STEPS), "close checklist order drifted"

        for code, step_status, detail in results:
            session.add(
                CloseStep(
                    id=uuid7(),
                    tenant_id=tenant_id,
                    run_id=run.id,
                    code=code,
                    status=step_status,
                    detail=detail[:500],
                )
            )

        failed = [result for result in results if result[1] == STEP_FAILED]
        now = datetime.datetime.now(datetime.UTC)
        if failed:
            run.status = "FAILED"
            run.finished_at = now
            run.failure_code = ErrorCode.FIN_CLOSE_BLOCKED.value
            run.failure_detail = f"{failed[0][0]}: {failed[0][2]}"[:500]
        else:
            if period.company_id is not None:
                from app.platform.approval import service as approval  # noqa: PLC0415
                from app.platform.approval.schemas import ActionKind  # noqa: PLC0415

                currency = _company_report_currency(
                    session, tenant_id, period.company_id, as_of=period.ends_on
                )
                approval.require_approval(
                    session,
                    tenant_id=tenant_id,
                    action_kind=ActionKind.PERIOD_CLOSE.value,
                    subject_id=period.id,
                    amount=Decimal("0"),
                    currency=currency,
                    on_date=period.ends_on,
                    company_id=period.company_id,
                )
            period.status = "CLOSED"
            period.closed_at = now
            period.closed_by = actor.user_id
            run.status = "CLOSED"
            run.finished_at = now

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.period.close" if not failed else "finance.period.close_refused",
            entity_type="fin.close_run",
            entity_id=run.id,
            correlation_id=correlation_id,
            detail={
                "period": period.code,
                "status": run.status,
                "steps": {code: passed for code, passed, _ in results},
            },
        )
        try:
            session.flush()
        except DBAPIError as exc:
            if "FIN-VALUATION-DRIFT" in str(getattr(exc, "orig", exc)):
                raise AppError(
                    ErrorCode.FIN_CLOSE_BLOCKED,
                    "inventory valuation does not reconcile to the mapped GL inventory accounts",
                ) from exc
            raise
        # Epic E19 / D-87: `checked_at` carries `now()`, which is the *transaction's* start time — every step
        # of a run therefore has the same value, and `ORDER BY checked_at` sorted a constant. The order a run
        # reports is not decoration: `PERIOD_OPEN` comes first and `RESULT_TRANSFERRED` last, and the code
        # asserts that order before writing. So the order is read from the checklist's declaration, and a step
        # the declaration does not know is placed last rather than dropped.
        position = {code: index for index, code in enumerate(CLOSE_STEPS)}
        steps = sorted(
            session.scalars(select(CloseStep).where(CloseStep.run_id == run.id)),
            key=lambda step: (position.get(step.code, len(CLOSE_STEPS)), step.code),
        )
        payload = CloseRunRead.model_validate(run)
        payload.steps = [CloseStepRead.model_validate(step) for step in steps]
        return payload


def post_closing_entries(
    tenant_id: uuid.UUID,
    *,
    period_id: uuid.UUID,
    actor: Principal,
    description: str | None = None,
    correlation_id: str | None = None,
) -> JournalEntry:
    """Zero one period's profit-and-loss accounts into retained earnings.

    The period is the unit of closing. Epic E04b closed everything up to a date, which
    silently carried earlier periods' result into the same entry (defect D-19); the entry now
    names the period it closes, the database holds one live closing entry per period, and the
    range it clears is the period's own range.
    """
    with tenant_session(tenant_id) as session:
        period = session.scalar(
            select(FiscalPeriod).where(FiscalPeriod.tenant_id == tenant_id, FiscalPeriod.id == period_id)
        )
        if period is None:
            raise AppError(ErrorCode.FIN_PERIOD_NOT_FOUND, "no such fiscal period")
        # Epic E17: this used to refuse a closed period, which made the lock a one-way door — a period
        # locked before its result was transferred could never transfer it, so the result was stranded
        # in the profit-and-loss accounts forever (defect D-84). The transfer is allowed after the lock
        # and it is the *only* write that is: a trading entry into a locked period is still refused by
        # the service and by `fin.assert_period_open` (ADR-0026).
        existing = session.scalar(
            select(JournalEntry).where(
                JournalEntry.tenant_id == tenant_id,
                JournalEntry.closes_period_id == period_id,
                JournalEntry.status != "REVERSED",
            )
        )
        if existing is not None:
            # Idempotent replay: the key `closing:{period_id}` exists for exactly this. A
            # second *different* closing entry is impossible — the unique index says so.
            session.refresh(existing)
            session.expunge(existing)
            return existing
        movements = _load_movements(
            session,
            tenant_id,
            start=period.starts_on,
            end=period.ends_on,
            company_id=period.company_id,
        )
        pl_movements = [m for m in movements if m.moved and m.account_type in PL_TYPES]
        if not pl_movements:
            raise AppError(
                ErrorCode.FIN_CLOSE_BLOCKED,
                f"period {period.code} has no profit-and-loss movement to close",
            )
        target = session.scalar(
            select(Account)
            .join(AccountMapping, AccountMapping.account_id == Account.id)
            .join(StatementSection, StatementSection.id == AccountMapping.section_id)
            .where(
                Account.tenant_id == tenant_id,
                Account.company_id.is_not_distinct_from(period.company_id),
                StatementSection.is_retained_earnings,
            )
        )
        if target is None:
            raise AppError(
                ErrorCode.FIN_RETAINED_EARNINGS_MISSING,
                "no account is mapped to a section flagged is_retained_earnings",
            )
        target_code = target.code
        period_code = period.code
        period_ends_on = period.ends_on
        period_company_id = period.company_id
        period_currency = (
            _company_report_currency(session, tenant_id, period.company_id, as_of=period.ends_on)
            if period.company_id is not None
            else "BDT"
        )

    lines: list[dict[str, object]] = []
    total_debit = Decimal("0")
    total_credit = Decimal("0")
    for movement in sorted(pl_movements, key=lambda m: m.account_code):
        # zero the account: its debit becomes a credit and its credit becomes a debit
        if movement.credit > 0:
            lines.append({"account_code": movement.account_code, "debit": movement.credit})
            total_debit += movement.credit
        if movement.debit > 0:
            lines.append({"account_code": movement.account_code, "credit": movement.debit})
            total_credit += movement.debit

    # The profit-and-loss lines already carry debits = original credits and credits = original
    # debits. A net profit (credits exceed debits) is therefore a credit to retained earnings.
    if total_debit > total_credit:
        lines.append({"account_code": target_code, "credit": total_debit - total_credit})
    elif total_credit > total_debit:
        lines.append({"account_code": target_code, "debit": total_credit - total_debit})

    from app.finance.schemas import JournalEntryCreate, JournalLineIn

    cmd = JournalEntryCreate(
        entry_date=period_ends_on,
        currency=period_currency,
        company_id=period_company_id,
        fx_rate=Decimal("1"),
        description=(description or f"Closing entry for period {period_code} to retained earnings")[:500],
        source_type="CLOSING",
        idempotency_key=f"closing:{period_id}",
        lines=[JournalLineIn(**line) for line in lines],  # type: ignore[arg-type]
    )
    return ledger.post_entry(
        tenant_id,
        cmd,
        actor=actor,
        correlation_id=correlation_id,
        closes_period_id=period_id,
    )


def _detach(session: Session, obj: object) -> None:
    session.refresh(obj)
    session.expunge(obj)


# ------------------------------------------------------------------ opening balances
def _import_payload(session: Session, batch: ImportBatch) -> ImportRead:
    rows = list(
        session.scalars(select(ImportRow).where(ImportRow.batch_id == batch.id).order_by(ImportRow.row_no))
    )
    payload = ImportRead.model_validate(batch)
    payload.rows = [ImportRowRead.model_validate(row) for row in rows]
    return payload


def stage_import(
    tenant_id: uuid.UUID, cmd: ImportCreate, *, actor: Principal, correlation_id: str | None = None
) -> ImportRead:
    """Record an opening-balance batch and validate it. Nothing posts here.

    A rejected batch is **stored**, not discarded: the operator needs to see what was refused
    and why, and an auditor needs to know it was attempted.
    """
    total_debit = sum((row.debit for row in cmd.rows), Decimal("0"))
    total_credit = sum((row.credit for row in cmd.rows), Decimal("0"))

    failure: AppError | None = None
    detail: str | None = None

    with tenant_session(tenant_id) as session:
        batch = ImportBatch(
            id=uuid7(),
            tenant_id=tenant_id,
            kind="OPENING",
            status="STAGED",
            entry_date=cmd.entry_date,
            currency=cmd.currency,
            row_count=len(cmd.rows),
            total_debit=total_debit,
            total_credit=total_credit,
            created_by=actor.user_id,
        )
        session.add(batch)
        session.flush()

        for index, row in enumerate(cmd.rows, start=1):
            session.add(
                ImportRow(
                    id=uuid7(),
                    tenant_id=tenant_id,
                    batch_id=batch.id,
                    row_no=index,
                    account_code=row.account_code,
                    debit=row.debit,
                    credit=row.credit,
                    memo=row.memo,
                )
            )

        codes = {row.account_code for row in cmd.rows}
        accounts = {
            a.code: a
            for a in session.scalars(
                select(Account).where(Account.tenant_id == tenant_id, Account.code.in_(codes))
            )
        }
        unknown = sorted(codes - set(accounts))
        if unknown:
            failure = AppError(
                ErrorCode.FIN_ACCOUNT_UNKNOWN,
                f"unknown account code(s): {', '.join(unknown[:20])}",
            )
        elif total_debit != total_credit:
            failure = AppError(
                ErrorCode.FIN_IMPORT_UNBALANCED,
                f"debits {total_debit} do not equal credits {total_credit} — an opening batch must balance",
                extra={"total_debit": str(total_debit), "total_credit": str(total_credit)},
            )
        else:
            not_postable = sorted(code for code, account in accounts.items() if not account.is_postable)
            if not_postable:
                failure = AppError(
                    ErrorCode.FIN_ACCOUNT_NOT_POSTABLE,
                    f"summary account(s) cannot receive an opening balance: {', '.join(not_postable[:20])}",
                )
            else:
                try:
                    ledger._find_period(session, tenant_id, cmd.entry_date)  # noqa: SLF001
                except AppError as exc:
                    failure = exc

        if failure is not None:
            detail = failure.detail
            batch.status = "REJECTED"
            batch.failure_detail = detail[:500]

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.import.stage",
            entity_type="fin.import_batch",
            entity_id=batch.id,
            correlation_id=correlation_id,
            detail={
                "status": batch.status,
                "rows": len(cmd.rows),
                "total_debit": str(total_debit),
                "total_credit": str(total_credit),
                "failure": detail,
            },
        )
        payload = _import_payload(session, batch)

    if failure is not None:
        failure.extra = {**failure.extra, "batch_id": str(payload.id)}
        raise failure
    return payload


def post_import(
    tenant_id: uuid.UUID, batch_id: uuid.UUID, *, actor: Principal, correlation_id: str | None = None
) -> ImportRead:
    """Post a staged batch through the ordinary engine, then mark it posted.

    Two transactions on purpose: the entry exists before the batch records that it does, and
    the batch's idempotency key makes a retry converge on the same entry rather than posting
    the opening balances twice.
    """
    with tenant_session(tenant_id) as session:
        batch = session.get(ImportBatch, batch_id)
        if batch is None or batch.tenant_id != tenant_id:
            raise AppError(ErrorCode.CONFLICT, "import batch does not exist")
        if batch.status == "POSTED":
            raise AppError(
                ErrorCode.FIN_IMPORT_ALREADY_POSTED,
                "this batch has already been posted; reverse the entry instead",
                extra={"entry_id": str(batch.entry_id)},
            )
        if batch.status == "REJECTED":
            raise AppError(
                ErrorCode.FIN_IMPORT_UNBALANCED,
                f"this batch was rejected at validation: {batch.failure_detail}",
            )
        rows = [
            ImportRowRead.model_validate(row)
            for row in session.scalars(
                select(ImportRow).where(ImportRow.batch_id == batch.id).order_by(ImportRow.row_no)
            )
        ]
        entry_date = batch.entry_date
        currency = batch.currency

    from app.finance.schemas import JournalEntryCreate, JournalLineIn

    cmd = JournalEntryCreate(
        entry_date=entry_date,
        currency=currency,
        fx_rate=Decimal("1"),
        description=f"Opening balances (import {batch_id})"[:500],
        source_type="OPENING",
        idempotency_key=f"opening-import:{batch_id}",
        lines=[
            JournalLineIn(account_code=row.account_code, debit=row.debit, credit=row.credit, memo=row.memo)
            for row in rows
        ],
    )
    entry = ledger.post_entry(tenant_id, cmd, actor=actor, correlation_id=correlation_id)

    with tenant_session(tenant_id) as session:
        batch = session.get(ImportBatch, batch_id)
        assert batch is not None
        batch.status = "POSTED"
        batch.entry_id = entry.id
        batch.posted_at = datetime.datetime.now(datetime.UTC)
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.import.post",
            entity_type="fin.import_batch",
            entity_id=batch.id,
            correlation_id=correlation_id,
            detail={"entry_no": entry.entry_no, "rows": batch.row_count},
        )
        session.flush()
        return _import_payload(session, batch)


def list_imports(tenant_id: uuid.UUID) -> list[ImportRead]:
    with tenant_session(tenant_id) as session:
        batches = list(
            session.scalars(
                select(ImportBatch)
                .where(ImportBatch.tenant_id == tenant_id)
                .order_by(ImportBatch.created_at.desc())
            )
        )
        return [_import_payload(session, batch) for batch in batches]
