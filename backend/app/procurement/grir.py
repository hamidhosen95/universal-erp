"""The GR/IR accrual: goods received, not yet invoiced (epic E09, ADR-0019).

E08 recorded a delivery as a quantity and posted nothing, deliberately: an accrual nobody reconciles
is worse than a stated gap. This module is the accrual, and `97_gr_ir.sql` is the reconciliation.

The accounting, in three lines:

    at receipt   DR  the order line's own account   (expense or asset — the buyer chose it)
                 CR  the tenant's GR/IR account     (a liability: received, not invoiced)

    at bill      DR  the tenant's GR/IR account     (the accrual clears, for the quantity billed)
                 CR  the supplier control account   (the bill creates the payable)

Five decisions are visible in this file and none of them is optional:

* **The declaration is the tenant's** and it is a row, not a setting: no declaration, no accrual.
  The absence is reported (`GrirSettings.declared`) rather than implied away.
* **The value is the order's**, never the receiver's: `quantity × the agreed unit price`, rounded per
  line. A receiver does not negotiate, and E08's matching already holds the bill to that number —
  which is why there is no price variance in this epic.
* **A receipt is accrued or it is not.** The entry is built first and posted last, so the receipt can
  carry `entry_id` from the moment it is inserted (the pairing invariant) while the leg can only be
  proven once the receipt's own lines exist.
* **The leg is proven by the database**, not asserted by this module: `prc.assert_grir_leg()`
  recomputes the expected movement and refuses a difference. The tolerance here is the same number.
* **An open balance is correct.** `reconcile()` compares the ledger with the valued open schedule and
  says whether they agree; it never demands zero. Only a difference fails a close.
"""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Sequence

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.finance import service as ledger
from app.finance.models import Account, JournalEntry, JournalLine
from app.platform.approval import service as approval_service
from app.platform.approval.schemas import ActionKind, RequestCreate
from app.platform.audit import service as audit
from app.platform.clock import tenant_business_date
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7
from app.procurement.models import (
    CompanyControlAccount,
    ControlAccount,
    GrIrApprovalProposal,
)
from app.procurement.schemas import GrirApprovalExecutionRead, GrirApprovalProposalRead

ZERO = Decimal("0")
#: The widest difference between a ledger balance and the valued schedule that still counts as
#: agreement: a twentieth of a paisa, above `numeric(20,4)` round-off and below anything postable.
#: `prc.assert_grir_leg()` compares at the same width, and `tests/unit/test_grir_maths.py` fails if
#: the two ever part company.
TOLERANCE = Decimal("0.00005")
GR_IR_KIND = "GR_IR"

#: The refusals this module can receive. Kept here rather than imported from the procurement
#: service, which imports this module — these markers are the whole of the accrual's vocabulary. Order
#: matters: the three write-off markers share a prefix with each other, so they are matched before the
#: declaration's.
_DB_ERROR_CODES: tuple[tuple[str, ErrorCode], ...] = (
    ("PROC-GRIR-WRITE-OFF-OVER", ErrorCode.PROC_GRIR_WRITE_OFF_OVER),
    ("PROC-GRIR-WRITE-OFF-IMMUTABLE", ErrorCode.PROC_GRIR_WRITE_OFF_IMMUTABLE),
    ("PROC-GRIR-CATCH-UP-OVER", ErrorCode.PROC_GRIR_CATCH_UP_OVER),
    ("PROC-GRIR-CATCH-UP-IMMUTABLE", ErrorCode.PROC_GRIR_CATCH_UP_IMMUTABLE),
    ("PROC-GRIR-CATCH-UP-INVALID", ErrorCode.PROC_GRIR_CATCH_UP_INVALID),
    ("PROC-GRIR-RESTORE-OVER", ErrorCode.PROC_GRIR_RESTORE_OVER),
    ("PROC-GRIR-RESTORE-INVALID", ErrorCode.PROC_GRIR_RESTORE_INVALID),
    ("PROC-GRIR-WRITE-OFF-INVALID", ErrorCode.PROC_GRIR_WRITE_OFF_INVALID),
    ("PROC-GRIR-NOT-DECLARED", ErrorCode.PROC_GRIR_NOT_DECLARED),
    ("PROC-GRIR-ACCOUNT-INVALID", ErrorCode.PROC_GRIR_ACCOUNT_INVALID),
    ("ORG-ACCOUNT-COMPANY-CONFLICT", ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT),
    ("ORG-COMPANY-CONFIG-INVALID", ErrorCode.ORG_COMPANY_CONFIG_INVALID),
    ("ORG-COMPANY-CONFIG-INCOMPLETE", ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE),
    ("ORG-COMPANY-UNCONFIRMED", ErrorCode.ORG_COMPANY_UNCONFIRMED),
    ("PROC-GRIR-LEG-INVALID", ErrorCode.PROC_GRIR_LEG_INVALID),
    ("PROC-GRIR-APPROVAL-INVALID", ErrorCode.PROC_GRIR_APPROVAL_INVALID),
    ("APPROVAL-NOT-APPROVED", ErrorCode.APPROVAL_NOT_APPROVED),
    ("ORG-ACCOUNT-COMPANY-CONFLICT", ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT),
)


def _translate(exc: DBAPIError) -> AppError:
    """Turn a raised marker into the code the contract promises, or say so honestly."""
    message = str(getattr(exc, "orig", exc))
    for marker, code in _DB_ERROR_CODES:
        if marker in message:
            sentence = message.split("CONTEXT:")[0].strip()[:400]
            if sentence.startswith(marker):
                sentence = sentence[len(marker) :].lstrip(": ").strip()
            return AppError(code, sentence)
    return AppError(ErrorCode.INTERNAL, "the GR/IR record was refused by the database")


# ------------------------------------------------------------------ the declaration
@dataclass(frozen=True)
class GrirSettings:
    """Whether the tenant accrues, and to which account. `declared = False` is a fact, not an error."""

    declared: bool
    account_id: uuid.UUID | None
    account_code: str | None
    account_name: str | None
    declared_at: datetime.datetime | None
    declared_by: uuid.UUID | None

    @property
    def is_on(self) -> bool:
        return self.declared


UNDECLARED = GrirSettings(False, None, None, None, None, None)


def read_settings(tenant_id: uuid.UUID) -> GrirSettings:
    with tenant_session(tenant_id) as session:
        return _settings_in_session(session, tenant_id)


def _settings_in_session(session: Session, tenant_id: uuid.UUID) -> GrirSettings:
    row = session.get(ControlAccount, (tenant_id, GR_IR_KIND))
    if row is None:
        return UNDECLARED
    account = session.get(Account, row.account_id)
    return GrirSettings(
        declared=True,
        account_id=row.account_id,
        account_code=account.code if account else None,
        account_name=account.name if account else None,
        declared_at=row.declared_at,
        declared_by=row.declared_by,
    )


def read_company_settings(tenant_id: uuid.UUID, company_id: uuid.UUID) -> GrirSettings:
    """Read one company's explicit declaration; never fall back to the tenant legacy row."""
    with tenant_session(tenant_id) as session:
        _assert_company_scope(session, tenant_id, company_id)
        return _company_settings_in_session(session, tenant_id, company_id)


def _assert_company_scope(session: Session, tenant_id: uuid.UUID, company_id: uuid.UUID) -> None:
    unit_type = session.execute(
        text("SELECT unit_type FROM platform.organisation_unit WHERE tenant_id = :t AND id = :c"),
        {"t": str(tenant_id), "c": str(company_id)},
    ).scalar_one_or_none()
    if unit_type is None:
        raise AppError(ErrorCode.ORG_COMPANY_CONFIG_UNKNOWN, "company was not found in this tenant")
    if unit_type != "COMPANY":
        raise AppError(ErrorCode.ORG_COMPANY_CONFIG_INVALID, "GR/IR scope must name a company")


def _company_settings_in_session(
    session: Session, tenant_id: uuid.UUID, company_id: uuid.UUID
) -> GrirSettings:
    row = session.get(CompanyControlAccount, (tenant_id, company_id, GR_IR_KIND))
    if row is None:
        return UNDECLARED
    account = session.get(Account, row.account_id)
    return GrirSettings(
        declared=True,
        account_id=row.account_id,
        account_code=account.code if account else None,
        account_name=account.name if account else None,
        declared_at=row.declared_at,
        declared_by=row.declared_by,
    )


def declare_company(
    tenant_id: uuid.UUID,
    company_id: uuid.UUID,
    *,
    account_code: str | None,
    actor: Principal,
    correlation_id: str | None = None,
) -> GrirSettings:
    """Declare, re-point, or withdraw company GR/IR setup without touching tenant settings.

    This is configuration groundwork only. The receipt path remains blocked until accounting,
    release, and reconciliation consumers all understand company scope.
    """
    with tenant_session(tenant_id, actor) as session:
        _assert_company_scope(session, tenant_id, company_id)
        existing = session.get(CompanyControlAccount, (tenant_id, company_id, GR_IR_KIND))
        if account_code is None:
            if existing is None:
                raise AppError(
                    ErrorCode.PROC_GRIR_NOT_DECLARED,
                    "this company has declared no GR/IR account to withdraw",
                )
            session.delete(existing)
            action = "procurement.company_gr_ir.withdraw"
            entity_id = None
            account_id = existing.account_id
        else:
            account = session.scalar(
                select(Account).where(
                    Account.tenant_id == tenant_id,
                    Account.company_id == company_id,
                    Account.code == account_code,
                )
            )
            if account is None:
                raise AppError(
                    ErrorCode.FIN_ACCOUNT_UNKNOWN,
                    f"account {account_code} does not exist in this company",
                )
            account_id = account.id
            if existing is None:
                existing = CompanyControlAccount(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    kind=GR_IR_KIND,
                    account_id=account.id,
                    declared_at=datetime.datetime.now(datetime.UTC),
                    declared_by=actor.user_id,
                )
                session.add(existing)
                action = "procurement.company_gr_ir.declare"
            else:
                existing.account_id = account.id
                existing.declared_at = datetime.datetime.now(datetime.UTC)
                existing.declared_by = actor.user_id
                action = "procurement.company_gr_ir.repoint"
            entity_id = None
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action=action,
            entity_type="prc.company_control_account",
            entity_id=entity_id,
            correlation_id=correlation_id,
            detail={
                "company_id": str(company_id),
                "kind": GR_IR_KIND,
                "account_id": str(account_id),
            },
        )
        return _company_settings_in_session(session, tenant_id, company_id)


def declare(
    tenant_id: uuid.UUID,
    *,
    account_code: str | None,
    actor: Principal,
    correlation_id: str | None = None,
) -> GrirSettings:
    """Declare, re-point or withdraw the account. A null code withdraws it.

    Every one of the three is refused by a trigger when it would strand a balance: an expense
    account, the supplier control account, a re-point while the old account holds value, a withdrawal
    while it holds value, and a *first* declaration made after deliveries that were never accrued.
    """
    with tenant_session(tenant_id, actor) as session:
        return _declare_in_session(
            session, tenant_id, account_code, actor=actor, correlation_id=correlation_id
        )


def _declare_in_session(
    session: Session,
    tenant_id: uuid.UUID,
    account_code: str | None,
    *,
    actor: Principal,
    correlation_id: str | None,
    check_stale: bool = True,
) -> GrirSettings:
    """The declaration itself, in a session the caller owns.

    Split out for epic E26: a catch-up on a tenant that has never declared must declare *and* accrue in one
    transaction, because the first-declaration refusal is a deferred check that the catch-up's own rows answer.
    Two HTTP requests cannot do that; one service call can (D-61). `check_stale=True` asks the database the
    stale-delivery question right here, so a declaration on its own is still refused at the door with E09's code
    and sentence; a catch-up passes `False` because *its own rows* are the answer, and they do not exist yet.
    """
    existing = session.get(ControlAccount, (tenant_id, GR_IR_KIND))

    if account_code is None:
        if existing is None:
            raise AppError(
                ErrorCode.PROC_GRIR_NOT_DECLARED,
                "this tenant has declared no GR/IR account to withdraw",
            )
        session.delete(existing)
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="procurement.gr_ir.withdraw",
            entity_type="prc.control_account",
            entity_id=None,
            correlation_id=correlation_id,
            detail={"kind": GR_IR_KIND},
        )
        return UNDECLARED

    account = session.scalar(
        select(Account).where(Account.tenant_id == tenant_id, Account.code == account_code)
    )
    if account is None:
        raise AppError(ErrorCode.FIN_ACCOUNT_UNKNOWN, f"account {account_code} does not exist in this tenant")

    if existing is None:
        session.add(
            ControlAccount(
                tenant_id=tenant_id,
                kind=GR_IR_KIND,
                account_id=account.id,
                declared_at=datetime.datetime.now(datetime.UTC),
                declared_by=actor.user_id,
                created_by=actor.user_id,
            )
        )
        action = "procurement.gr_ir.declare"
    else:
        existing.account_id = account.id
        existing.declared_at = datetime.datetime.now(datetime.UTC)
        existing.declared_by = actor.user_id
        existing.updated_by = actor.user_id
        action = "procurement.gr_ir.repoint"
    try:
        session.flush()
    except DBAPIError as exc:
        raise _translate(exc) from exc

    if check_stale:
        _ask_about_stale_deliveries(session)

    audit.record(
        session,
        tenant_id=tenant_id,
        principal=actor,
        action=action,
        entity_type="prc.control_account",
        entity_id=None,
        correlation_id=correlation_id,
        detail={"kind": GR_IR_KIND, "account_code": account.code},
    )
    return _settings_in_session(session, tenant_id)


def _ask_about_stale_deliveries(session: Session) -> None:
    """Fire `trg_control_account_stale` now instead of at commit, so a refusal keeps E09's code and sentence.

    The trigger stays deferred for the honest reason it was made deferred: a declaration and a catch-up are one
    act, and the catch-up's rows must exist before the question is asked. Asking early here costs nothing and
    means the thousandth caller of `declare()` gets `PROC-GRIR-ACCOUNT-INVALID` rather than a 500 from commit.
    """
    try:
        session.execute(text("SET CONSTRAINTS prc.trg_control_account_stale IMMEDIATE"))
    except DBAPIError as exc:
        raise _translate(exc) from exc


def gr_ir_account_id(
    session: Session, tenant_id: uuid.UUID, *, company_id: uuid.UUID | None = None
) -> uuid.UUID | None:
    """Resolve only the explicitly requested declaration; company reads never inherit the tenant row."""
    if company_id is not None:
        company_row = session.get(CompanyControlAccount, (tenant_id, company_id, GR_IR_KIND))
        return company_row.account_id if company_row else None
    tenant_row = session.get(ControlAccount, (tenant_id, GR_IR_KIND))
    return tenant_row.account_id if tenant_row else None


def assert_declared(tenant_id: uuid.UUID) -> GrirSettings:
    """The refusal for a caller who asked to accrue or reconcile while nothing is declared."""
    settings = read_settings(tenant_id)
    if not settings.declared:
        raise AppError(
            ErrorCode.PROC_GRIR_NOT_DECLARED,
            "this tenant has declared no GR/IR account, so goods received are not accrued; "
            "a human declares one with procurement.settings.manage",
        )
    return settings


# ------------------------------------------------------------------ the accrual at receipt
def build_receipt_accrual(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    receipt_id: uuid.UUID,
    receipt_no: str,
    received_on: datetime.date,
    lines: list[tuple[uuid.UUID, Decimal, str]],
    actor: Principal,
    correlation_id: str | None,
    company_id: uuid.UUID | None = None,
) -> JournalEntry | None:
    """Create — but do not yet post — the entry that accrues a delivery.

    It is built first and posted last, in that order, for a reason the triggers make concrete: the
    receipt row must carry `entry_id` from the moment it is inserted (the pairing invariant), and the
    leg can only be proven once the receipt's lines exist. So the entry is drafted, the receipt and
    its lines are written, and `post_accrual()` flips it at the end of the same transaction.

    Returns `None` for an undeclared tenant legacy scope, preserving its existing behavior. A company
    accrual requires its own declaration and never inherits the tenant account. Company receipt posting
    remains blocked at service and database layers while the other accounting consumers are incomplete.
    """
    if company_id is not None:
        _assert_company_scope(session, tenant_id, company_id)
    account_id = gr_ir_account_id(session, tenant_id, company_id=company_id)
    if account_id is None:
        if company_id is not None:
            raise AppError(
                ErrorCode.PROC_GRIR_NOT_DECLARED,
                "this company has no GR/IR declaration; company receipts cannot inherit tenant settings",
            )
        return None

    if company_id is not None:
        line_account_ids = {line_account for line_account, _, _ in lines}
        if line_account_ids:
            company_owned_ids = set(
                session.scalars(
                    select(Account.id).where(
                        Account.tenant_id == tenant_id,
                        Account.company_id == company_id,
                        Account.id.in_(line_account_ids),
                    )
                )
            )
            if company_owned_ids != line_account_ids:
                raise AppError(
                    ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT,
                    "every company GR/IR accrual line account must belong to the exact company",
                )

    legs: list[tuple[uuid.UUID, Decimal, Decimal, str]] = []
    total = ZERO
    for line_account, value, memo in lines:
        value = round(value, 4)
        total += value
        if value >= 0:
            legs.append((line_account, value, ZERO, memo))
        else:
            legs.append((line_account, ZERO, -value, memo))
    if total == 0:
        # A zero-value delivery accrues nothing; an entry of zeros would fail the two-line rule.
        return None
    if total > 0:
        legs.append((account_id, ZERO, total, "received, not invoiced"))
    else:
        legs.append((account_id, -total, ZERO, "received, not invoiced"))

    period = ledger._find_period(  # noqa: SLF001
        session, tenant_id, received_on, company_id=company_id
    )
    entry = JournalEntry(
        id=uuid7(),
        tenant_id=tenant_id,
        company_id=company_id,
        entry_no=ledger._next_entry_no(session, tenant_id),  # noqa: SLF001
        entry_date=received_on,
        period_id=period.id,
        # Unscoped E08 receipts retain the tenant currency. A scoped accrual uses the exact company's
        # effective functional currency for the receipt date; it never inherits the tenant setting.
        currency=_functional_currency(session, tenant_id, company_id=company_id, on_date=received_on),
        fx_rate=Decimal("1"),
        description=f"GR/IR accrual — receipt {receipt_no}",
        source_type="PRC_RECEIPT",
        source_id=str(receipt_id),
        status="DRAFT",
        correlation_id=correlation_id,
        created_by=actor.user_id,
    )
    session.add(entry)
    session.flush()
    for index, (leg_account, debit, credit, memo) in enumerate(legs, start=1):
        session.add(
            JournalLine(
                id=uuid7(),
                tenant_id=tenant_id,
                entry_id=entry.id,
                line_no=index,
                account_id=leg_account,
                debit=debit,
                credit=credit,
                currency=entry.currency,
                fx_rate=Decimal("1"),
                memo=memo,
            )
        )
    session.flush()
    return entry


def post_accrual(session: Session, entry: JournalEntry, actor: Principal) -> None:
    """Flip the drafted accrual to posted — the moment `prc.assert_grir_leg()` proves its value."""
    try:
        ledger._post_in_session(session, entry, actor)  # noqa: SLF001
    except DBAPIError as exc:
        raise _translate(exc) from exc


def _functional_currency(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    company_id: uuid.UUID | None = None,
    on_date: datetime.date | None = None,
) -> str:
    """Resolve the exact scope's currency; company accruals have no tenant-setting fallback."""
    if company_id is not None:
        if on_date is None:
            raise ValueError("company functional currency resolution requires an effective date")
        value = session.execute(
            text(
                "SELECT functional_currency FROM platform.company_configuration "
                "WHERE tenant_id = :tenant AND company_id = :company "
                "AND recorded_to IS NULL AND effective_from <= :on_date "
                "AND (effective_to IS NULL OR :on_date < effective_to) "
                "ORDER BY effective_from DESC LIMIT 1"
            ),
            {"tenant": str(tenant_id), "company": str(company_id), "on_date": on_date},
        ).scalar()
        if not value:
            raise AppError(
                ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE,
                "the company has no effective functional currency for the receipt date",
            )
        return str(value).upper()

    value = session.execute(
        text("SELECT value FROM platform.tenant_setting " "WHERE tenant_id = :t AND key = 'currency'"),
        {"t": str(tenant_id)},
    ).scalar()
    return str(value or "BDT").upper()


def matched_line_ids(session: Session, document_id: uuid.UUID) -> set[uuid.UUID]:
    """The bill lines that claim an order line — the ones the accrual pays for, not the expense."""
    rows = session.execute(
        text("SELECT document_line_id FROM prc.invoice_match WHERE document_id = :d"),
        {"d": str(document_id)},
    ).all()
    return {row.document_line_id for row in rows}


# ------------------------------------------------------------------ the valued open schedule
@dataclass(frozen=True)
class OpenLine:
    order_no: str
    line_no: int
    description: str
    received: Decimal
    billed: Decimal
    written_off: Decimal
    outstanding: Decimal
    unit_price: Decimal
    value: Decimal
    account_code: str


def open_schedule(
    tenant_id: uuid.UUID,
    *,
    as_of: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> tuple[list[OpenLine], Decimal]:
    with tenant_session(tenant_id) as session:
        if company_id is not None:
            _assert_company_scope(session, tenant_id, company_id)
        return _open_in_session(session, tenant_id, as_of, company_id=company_id)


def _open_in_session(
    session: Session,
    tenant_id: uuid.UUID,
    as_of: datetime.date | None,
    *,
    company_id: uuid.UUID | None = None,
) -> tuple[list[OpenLine], Decimal]:
    """What the account *should* hold: received and not yet billed, valued at the order's price.

    As-of is applied to the receipt date, not to when the row was written, so a schedule run for the
    period end describes the period end. Billed quantity is the current figure — a bill posted after
    the cut-off is a reconciling item between this and the ledger, which is exactly what the close
    step reports rather than hides (E09-6).
    """
    # Epic E20 / D-88: the tenant's business day, not the server's — the cut-off decides which receipts are
    # accrued, and that is an accounting boundary, not a machine timestamp (ADR-0029).
    cutoff = as_of or tenant_business_date(session, tenant_id)
    rows = session.execute(
        text(
            """
            SELECT o.order_no                            AS order_no,
                   l.line_no                             AS line_no,
                   l.description                         AS description,
                   round(sum(g.quantity)::numeric, 4)    AS received,
                   round(l.billed_quantity, 4)           AS billed,
                   -- Epic E24 / D-60: what was written off is no longer accrued, and the date matters —
                   -- a schedule as at 30 November is not moved by a decision taken in December.
                   round(prc.gr_ir_written_off_scoped(l.id, :company_id, :as_of), 4) AS written_off,
                   round((sum(g.quantity) - l.billed_quantity
                          - prc.gr_ir_written_off_scoped(l.id, :company_id, :as_of))::numeric, 4) AS outstanding,
                   round(l.unit_price, 4)                AS unit_price,
                   round((sum(g.quantity) - l.billed_quantity
                          - prc.gr_ir_written_off_scoped(l.id, :company_id, :as_of)) * l.unit_price, 4) AS value,
                   a.code                                AS account_code
              FROM prc.goods_receipt_line g
              JOIN prc.goods_receipt r      ON r.id = g.receipt_id
              JOIN prc.purchase_order_line l ON l.id = g.order_line_id
              JOIN prc.purchase_order o      ON o.id = l.order_id
              JOIN fin.account a             ON a.id = l.account_id
             WHERE g.tenant_id = :t
               AND o.company_id IS NOT DISTINCT FROM :company_id
               AND r.company_id IS NOT DISTINCT FROM :company_id
               -- Existing unscoped orders retain their historical line-account visibility. A company
               -- schedule additionally proves its line account belongs to the selected company.
               AND (:company_id IS NULL OR a.company_id = :company_id)
               AND r.received_on <= :as_of
             GROUP BY l.id, o.order_no, l.line_no, l.description, l.billed_quantity, l.unit_price, a.code
            HAVING sum(g.quantity) - l.billed_quantity
                   - prc.gr_ir_written_off_scoped(l.id, :company_id, :as_of) > 0
             ORDER BY o.order_no, l.line_no
            """
        ),
        {"t": str(tenant_id), "as_of": cutoff, "company_id": company_id},
    ).all()
    lines = [
        OpenLine(
            order_no=str(row.order_no),
            line_no=int(row.line_no),
            description=str(row.description),
            received=Decimal(row.received),
            billed=Decimal(row.billed),
            written_off=Decimal(row.written_off),
            outstanding=Decimal(row.outstanding),
            unit_price=Decimal(row.unit_price),
            value=Decimal(row.value),
            account_code=str(row.account_code),
        )
        for row in rows
    ]
    return lines, sum((line.value for line in lines), ZERO)


# ------------------------------------------------------------------ the reconciliation
@dataclass(frozen=True)
class GrirReconciliation:
    declared: bool
    account_code: str | None
    as_of: datetime.date
    ledger_balance: Decimal
    schedule_value: Decimal
    difference: Decimal
    lines: int

    @property
    def agrees(self) -> bool:
        return self.declared and abs(self.difference) <= TOLERANCE


def cutoff_for(tenant_id: uuid.UUID, as_of: datetime.date | None = None) -> datetime.date:
    """The cut-off a schedule run will use — asked separately so a caller can *echo* it (epic E20).

    A response that reports a cut-off different from the one it computed would be the same defect in a
    different place: the tenant must be able to see which day the figures describe.
    """
    if as_of is not None:
        return as_of
    with tenant_session(tenant_id) as session:
        return tenant_business_date(session, tenant_id)


def reconcile(
    tenant_id: uuid.UUID,
    *,
    as_of: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> GrirReconciliation:
    """The exact selected scope's GR/IR balance against its valued open schedule."""
    with tenant_session(tenant_id) as session:
        if company_id is not None:
            _assert_company_scope(session, tenant_id, company_id)
        return _reconcile_in_session(session, tenant_id, as_of, company_id=company_id)


def reconcile_in_session(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    as_of: datetime.date | None = None,
    company_id: uuid.UUID | None = None,
) -> GrirReconciliation:
    """The same comparison, inside a caller's transaction — the close checklist's entry point."""
    if company_id is not None:
        _assert_company_scope(session, tenant_id, company_id)
    return _reconcile_in_session(session, tenant_id, as_of, company_id=company_id)


def _reconcile_in_session(
    session: Session,
    tenant_id: uuid.UUID,
    as_of: datetime.date | None,
    *,
    company_id: uuid.UUID | None = None,
) -> GrirReconciliation:
    cutoff = as_of or tenant_business_date(session, tenant_id)  # epic E20 (ADR-0029)
    settings = (
        _company_settings_in_session(session, tenant_id, company_id)
        if company_id is not None
        else _settings_in_session(session, tenant_id)
    )
    lines, value = _open_in_session(session, tenant_id, cutoff, company_id=company_id)
    if not settings.declared:
        return GrirReconciliation(False, None, cutoff, ZERO, value, ZERO - value, len(lines))
    balance = _ledger_balance(session, tenant_id, as_of=cutoff, company_id=company_id)
    return GrirReconciliation(
        True,
        settings.account_code,
        cutoff,
        balance,
        value,
        balance + value,  # the accrual is a credit, so the balance is negative
        len(lines),
    )


def _ledger_balance(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    as_of: datetime.date,
    company_id: uuid.UUID | None = None,
) -> Decimal:
    account_id = gr_ir_account_id(session, tenant_id, company_id=company_id)
    if account_id is None:  # pragma: no cover - guarded by the caller reading the declaration
        return ZERO
    if company_id is not None:
        # The current rollup is tenant/account keyed, so it cannot safely answer a company query.
        # Read the selected company ledger rows directly until the projection itself carries scope.
        value = session.execute(
            text(
                """
                SELECT coalesce(round(sum(l.base_debit - l.base_credit), 4), 0)
                  FROM fin.journal_entry e
                  JOIN fin.journal_line l ON l.tenant_id = e.tenant_id AND l.entry_id = e.id
                 WHERE e.tenant_id = :t AND e.company_id = :company_id
                   AND e.status IN ('POSTED', 'REVERSED')
                   AND l.account_id = :a AND e.entry_date <= :as_of
                """
            ),
            {"t": str(tenant_id), "company_id": str(company_id), "a": str(account_id), "as_of": as_of},
        ).scalar()
        return Decimal(value or 0)
    value = session.execute(
        text(
            """
            -- Epic E29: the control's own balance comes from the same projection the statements read, so a
            -- reconciliation can never disagree with the balance sheet over which of them is right.
            WITH company_movement AS (
                SELECT tenant_id, account_id, entry_date, closing,
                       sum(debit) AS debit, sum(credit) AS credit
                  FROM fin.account_company_rollup
                 WHERE tenant_id = :t AND account_id = :a AND entry_date <= :as_of
                 GROUP BY tenant_id, account_id, entry_date, closing
            )
            SELECT coalesce(round(sum(r.debit - coalesce(c.debit, 0)
                                    - r.credit + coalesce(c.credit, 0)), 4), 0)
              FROM fin.account_rollup r
              LEFT JOIN company_movement c
                ON c.tenant_id = r.tenant_id AND c.account_id = r.account_id
               AND c.entry_date = r.entry_date AND c.closing = r.closing
             WHERE r.tenant_id = :t AND r.account_id = :a
               AND r.entry_date <= :as_of
            """
        ),
        {"t": str(tenant_id), "a": str(account_id), "as_of": as_of},
    ).scalar()
    return Decimal(value or 0)


# ================================================================== writing off an accrual (epic E24)
@dataclass(frozen=True)
class WriteOff:
    """One released accrual, as the product reports it."""

    id: uuid.UUID
    order_no: str
    line_no: int
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    written_off_on: datetime.date
    reason: str
    entry_id: uuid.UUID
    #: `WRITE_OFF` or `RESTORE` (epic E25) — the same record, two directions.
    kind: str = "WRITE_OFF"
    #: For a restore, the write-off it undoes.
    restores_id: uuid.UUID | None = None
    #: Explicit ownership; legacy entries remain null and company releases remain approval-gated.
    company_id: uuid.UUID | None = None


def write_off(
    tenant_id: uuid.UUID,
    *,
    order_no: str,
    line_no: int,
    quantity: Decimal,
    written_off_on: datetime.date,
    reason: str,
    actor: Principal,
    correlation_id: str | None = None,
) -> WriteOff:
    """Release the accrual on one order line, on the record and in the ledger (defect D-60).

    The liability is reversed where it was made: **DR the GR/IR account, CR the order line's own account**, for
    `quantity × unit_price`. That is the accrual undone, not income — nothing is earned by cancelling a debt
    that was never real (ADR-0033).

    The database has the last word. `prc.assert_gr_ir_write_off_valid` recomputes the value from the order,
    refuses more than is outstanding, and refuses a journal whose legs are not exactly this reversal.
    """
    reason = _released_reason(reason, ErrorCode.PROC_GRIR_WRITE_OFF_INVALID, "write-off")
    quantity = _released_quantity(quantity, ErrorCode.PROC_GRIR_WRITE_OFF_INVALID, "write-off")

    with tenant_session(tenant_id) as session:
        line = session.execute(
            text(
                """
                SELECT l.id           AS line_id,
                       l.tenant_id    AS tenant_id,
                       l.account_id   AS account_id,
                       round(l.unit_price, 4) AS unit_price,
                       o.order_no     AS order_no,
                       o.company_id   AS company_id,
                       l.line_no      AS line_no
                  FROM prc.purchase_order_line l
                  JOIN prc.purchase_order o ON o.id = l.order_id
                 WHERE l.tenant_id = :t AND o.order_no = :no AND l.line_no = :line
                """
            ),
            {"t": str(tenant_id), "no": order_no, "line": line_no},
        ).first()
        if line is None:
            raise AppError(ErrorCode.PROC_ORDER_UNKNOWN, f"order {order_no} has no line {line_no}")
        if line.company_id is not None:
            raise AppError(
                ErrorCode.PROC_GRIR_WRITE_OFF_INVALID,
                "company GR/IR write-offs are disabled until their scoped ADR-0058 approval workflow is implemented",
            )

        return _record_release_in_session(
            session,
            tenant_id=tenant_id,
            line=line,
            kind="WRITE_OFF",
            quantity=quantity,
            unit_price=Decimal(str(line.unit_price)),
            on=written_off_on,
            reason=reason,
            actor=actor,
            correlation_id=correlation_id,
            restores_id=None,
        )


def restore(
    tenant_id: uuid.UUID,
    *,
    write_off_id: uuid.UUID,
    quantity: Decimal,
    restored_on: datetime.date,
    reason: str,
    actor: Principal,
    correlation_id: str | None = None,
) -> WriteOff:
    """Put a written-off accrual back — the correction path D-92 deserves (ADR-0034).

    The mirror of the write-off: **DR the order line's own account, CR the GR/IR account**, for `quantity ×
    unit_price`, bounded by what the named write-off released and by what has not already been restored against it.
    The write-off itself stays exactly as it was: a restore is not an edit of the mistake, it is the next entry in
    the record.
    """
    reason = _released_reason(reason, ErrorCode.PROC_GRIR_RESTORE_INVALID, "restore")
    quantity = _released_quantity(quantity, ErrorCode.PROC_GRIR_RESTORE_INVALID, "restore")

    with tenant_session(tenant_id) as session:
        line = session.execute(
            text(
                """
                SELECT l.id           AS line_id,
                       l.tenant_id    AS tenant_id,
                       l.account_id   AS account_id,
                       round(l.unit_price, 4) AS unit_price,
                       o.order_no     AS order_no,
                       o.company_id   AS company_id,
                       l.line_no      AS line_no,
                       w.id           AS write_off_id,
                       w.kind         AS kind,
                       round(w.quantity, 4) AS released
                  FROM prc.gr_ir_write_off w
                  JOIN prc.purchase_order_line l ON l.id = w.order_line_id
                  JOIN prc.purchase_order o      ON o.id = l.order_id
                 WHERE w.tenant_id = :t AND w.id = :id
                """
            ),
            {"t": str(tenant_id), "id": str(write_off_id)},
        ).first()
        if line is None:
            # Row-level security does it first: another tenant's write-off is simply not a write-off here, and the
            # refusal says exactly that rather than implying the id was mistyped.
            raise AppError(
                ErrorCode.PROC_GRIR_RESTORE_INVALID,
                f"write-off {write_off_id} does not exist in this tenant",
            )
        if str(line.kind) != "WRITE_OFF":
            raise AppError(
                ErrorCode.PROC_GRIR_RESTORE_INVALID,
                f"{write_off_id} is itself a restore; undoing a restore is writing off again, "
                "which is a write-off",
            )
        if line.company_id is not None:
            raise AppError(
                ErrorCode.PROC_GRIR_RESTORE_INVALID,
                "company GR/IR restores are disabled until their scoped ADR-0058 approval workflow is implemented",
            )

        return _record_release_in_session(
            session,
            tenant_id=tenant_id,
            line=line,
            kind="RESTORE",
            quantity=quantity,
            unit_price=Decimal(str(line.unit_price)),
            on=restored_on,
            reason=reason,
            actor=actor,
            correlation_id=correlation_id,
            restores_id=write_off_id,
        )


def _released_quantity(quantity: Decimal, code: ErrorCode, what: str) -> Decimal:
    quantity = round(quantity, 4)
    if quantity <= 0:
        raise AppError(code, f"a {what} moves a positive quantity")
    return quantity


def _released_reason(reason: str, code: ErrorCode, what: str) -> str:
    """A release or a restore with no reason is an adjustment nobody decided; eight characters is the cheap
    half of that rule, and the database enforces the same bound."""
    reason = reason.strip()
    if not 8 <= len(reason) <= 500:
        verb = "releases a liability" if what == "write-off" else "puts a liability back"
        raise AppError(
            code,
            f"a {what} needs a reason of at least 8 characters — it {verb}, and the reason is the "
            "difference between a decision and a disappearance",
        )
    return reason


def _record_release_in_session(  # noqa: PLR0913 — one act, five facts, both directions
    session: Session,
    *,
    tenant_id: uuid.UUID,
    line: Any,
    kind: str,
    quantity: Decimal,
    unit_price: Decimal,
    on: datetime.date,
    reason: str,
    actor: Principal,
    correlation_id: str | None,
    restores_id: uuid.UUID | None,
) -> WriteOff:
    """Post one legacy unscoped release — company operations remain fail-closed pending ADR-0058.

    One implementation for both directions: the row, the journal, the two legs, the proof at commit and the audit
    entry are the same shape, and only the sign and the table's `kind` differ. A second copy would be a second place
    for the legs to drift (the E23 lesson, applied to a direction instead of a side).
    """
    if line.company_id is not None:
        error = (
            ErrorCode.PROC_GRIR_RESTORE_INVALID
            if kind == "RESTORE"
            else ErrorCode.PROC_GRIR_WRITE_OFF_INVALID
        )
        raise AppError(error, "company GR/IR releases are disabled until ADR-0058 approval is implemented")
    declared = gr_ir_account_id(session, tenant_id)
    if declared is None:
        raise AppError(
            ErrorCode.PROC_GRIR_NOT_DECLARED,
            "nothing is accrued for this tenant, so there is nothing to release or restore",
        )

    releasing = kind == "WRITE_OFF"
    amount = round(quantity * unit_price, 4)
    row_id = uuid7()
    period = ledger._find_period(session, tenant_id, on)  # noqa: SLF001
    entry = JournalEntry(
        id=uuid7(),
        tenant_id=tenant_id,
        entry_no=ledger._next_entry_no(session, tenant_id),  # noqa: SLF001
        entry_date=on,
        period_id=period.id,
        currency=_functional_currency(session, tenant_id),
        fx_rate=Decimal("1"),
        description=(
            f"GR/IR write-off — {line.order_no} line {line.line_no}"
            if releasing
            else f"GR/IR write-off restored — {line.order_no} line {line.line_no}"
        ),
        source_type="PRC_GRIR_WRITE_OFF",
        # The row is the document, so the entry names the row: that binding is what lets the journal prove the
        # row and the row prove the journal, without either trusting the caller.
        source_id=str(row_id),
        status="DRAFT",
        correlation_id=correlation_id,
        created_by=actor.user_id,
    )
    session.add(entry)
    session.flush()

    # A write-off debits the GR/IR account; a restore credits it. The other leg is always the order line's account.
    if releasing:
        legs = ((declared, amount, ZERO), (line.account_id, ZERO, amount))
    else:
        legs = ((line.account_id, amount, ZERO), (declared, ZERO, amount))
    for index, (account_id, debit, credit) in enumerate(legs, start=1):
        session.add(
            JournalLine(
                id=uuid7(),
                tenant_id=tenant_id,
                entry_id=entry.id,
                line_no=index,
                account_id=account_id,
                debit=debit,
                credit=credit,
                currency=entry.currency,
                fx_rate=Decimal("1"),
                memo=f"{'write-off' if releasing else 'restore'} of {line.order_no} line {line.line_no}",
            )
        )
    session.flush()

    try:
        session.execute(
            text(
                """
                INSERT INTO prc.gr_ir_write_off (
                    id, tenant_id, company_id, order_line_id, kind, restores_id, quantity, unit_price, amount,
                    written_off_on, reason, entry_id, correlation_id, created_by
                ) VALUES (
                    :id, :t, :company, :line, :kind, :restores, :qty, :price, :amount,
                    :on, :reason, :entry, :corr, :by
                )
                """
            ),
            {
                "id": str(row_id),
                "t": str(tenant_id),
                "company": str(line.company_id) if line.company_id else None,
                "line": str(line.line_id),
                "kind": kind,
                "restores": str(restores_id) if restores_id else None,
                "qty": quantity,
                "price": unit_price,
                "amount": amount,
                "on": on,
                "reason": reason,
                "entry": str(entry.id),
                "corr": correlation_id,
                "by": str(actor.user_id),
            },
        )
    except DBAPIError as exc:
        raise _translate(exc) from exc

    # Posted inside the same transaction the row was written in. The row's journal proof is deferred to commit *by
    # design* — the entry cannot exist, let alone be posted, before the row it belongs to — so the service asks for
    # it here rather than at the door: a refusal is then this module's refusal (a code and a sentence) instead of a
    # 500 escaping the transaction.
    post_accrual(session, entry, actor)

    try:
        session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    except DBAPIError as exc:
        raise _translate(exc) from exc

    audit.record(
        session,
        tenant_id=tenant_id,
        principal=actor,
        action="procurement.gr_ir.write_off" if releasing else "procurement.gr_ir.restore",
        entity_type="prc.gr_ir_write_off",
        entity_id=row_id,
        correlation_id=correlation_id,
        detail={
            "order_no": str(line.order_no),
            "line_no": int(line.line_no),
            "kind": kind,
            "quantity": str(quantity),
            "amount": str(amount),
            "written_off_on": on.isoformat(),
            "reason": reason,
            **({"restores_id": str(restores_id)} if restores_id else {}),
        },
    )
    return WriteOff(
        id=row_id,
        order_no=str(line.order_no),
        line_no=int(line.line_no),
        quantity=quantity,
        unit_price=unit_price,
        amount=amount,
        written_off_on=on,
        reason=reason,
        entry_id=entry.id,
        kind=kind,
        restores_id=restores_id,
        company_id=line.company_id,
    )


def write_off_list(tenant_id: uuid.UUID) -> list[WriteOff]:
    """Every release and restore this tenant has recorded, newest first. Read-only: the rows are history."""
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            text(
                """
                SELECT w.id, w.company_id, o.order_no, l.line_no, w.quantity, w.unit_price, w.amount,
                       w.written_off_on, w.reason, w.entry_id, w.kind, w.restores_id
                  FROM prc.gr_ir_write_off w
                  JOIN prc.purchase_order_line l ON l.id = w.order_line_id
                  JOIN prc.purchase_order o      ON o.id = l.order_id
                 WHERE w.tenant_id = :t AND o.company_id IS NULL AND w.company_id IS NULL
                 ORDER BY w.written_off_on DESC, o.order_no, l.line_no
                """
            ),
            {"t": str(tenant_id)},
        ).all()
    return [
        WriteOff(
            id=row.id,
            order_no=str(row.order_no),
            line_no=int(row.line_no),
            quantity=Decimal(str(row.quantity)),
            unit_price=Decimal(str(row.unit_price)),
            amount=Decimal(str(row.amount)),
            written_off_on=row.written_off_on,
            reason=str(row.reason),
            entry_id=row.entry_id,
            kind=str(row.kind),
            restores_id=row.restores_id,
            company_id=row.company_id,
        )
        for row in rows
    ]


# ============================================================ accruing what came before (epic E26)
@dataclass(frozen=True)
class StrandedLine:
    """An order line that received goods while nothing was declared, so no journal accrued them."""

    #: The two ids the accrual needs and the report does not print.
    line_id: uuid.UUID
    account_id: uuid.UUID
    order_no: str
    line_no: int
    account_code: str
    #: Received and never accrued, from the receipt lines that carry no entry.
    stranded: Decimal
    #: Claimed by an earlier catch-up.
    caught_up: Decimal
    unit_price: Decimal
    company_id: uuid.UUID | None = None

    @property
    def room(self) -> Decimal:
        """What is left to accrue: the stranded quantity less what a catch-up already claimed."""
        return round(self.stranded - self.caught_up, 4)

    @property
    def value(self) -> Decimal:
        return round(self.room * self.unit_price, 4)


@dataclass(frozen=True)
class CatchUpPreview:
    """What a declaration would leave un-accrued, and whether the accrual could be posted today."""

    declared: bool
    as_of: datetime.date
    #: Whether a period covering `as_of` is open — the accrual can only land in one that is.
    period_open: bool
    lines: tuple[StrandedLine, ...]

    @property
    def total_value(self) -> Decimal:
        return round(sum((line.value for line in self.lines), ZERO), 4)

    @property
    def clean(self) -> bool:
        """Nothing stranded: the declaration is safe, and a catch-up has nothing to do."""
        return not self.lines


@dataclass(frozen=True)
class CatchUpEntry:
    """One order line's late accrual, with the journal that carries it."""

    id: uuid.UUID
    batch_id: uuid.UUID
    order_no: str
    line_no: int
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal
    accrued_on: datetime.date
    reason: str
    entry_id: uuid.UUID
    company_id: uuid.UUID | None = None


@dataclass(frozen=True)
class CatchUp:
    """One act of migration: the batch and the lines it accrued."""

    batch_id: uuid.UUID
    accrued_on: datetime.date
    reason: str
    entries: tuple[CatchUpEntry, ...]

    @property
    def total_value(self) -> Decimal:
        return round(sum((entry.amount for entry in self.entries), ZERO), 4)


@dataclass(frozen=True)
class CatchUpRequest:
    """One line the caller wants accrued. A null quantity means *all of it*."""

    order_no: str
    line_no: int
    quantity: Decimal | None = None


def stranded_lines(tenant_id: uuid.UUID, *, as_of: datetime.date | None = None) -> CatchUpPreview:
    """What is received and never accrued, and whether a catch-up could be posted on `as_of`.

    Read-only, and available to anyone who may read orders: a tenant deciding whether to declare an account
    needs to know what the declaration would strand (defect D-61).
    """
    on = as_of or cutoff_for(tenant_id)
    with tenant_session(tenant_id) as session:
        rows = _stranded_rows(session, tenant_id)
        return CatchUpPreview(
            declared=gr_ir_account_id(session, tenant_id) is not None,
            as_of=on,
            period_open=_period_is_open(session, tenant_id, on),
            lines=tuple(rows.values()),
        )


def catch_up(  # noqa: PLR0913 — one act: what, when, why, who, and the declaration it needs
    tenant_id: uuid.UUID,
    *,
    lines: Sequence[CatchUpRequest],
    accrued_on: datetime.date,
    reason: str,
    actor: Principal,
    correlation_id: str | None = None,
    declare_account_code: str | None = None,
) -> CatchUp:
    """Accrue the deliveries a tenant received before it declared an account (defect D-61, ADR-0035).

    Each line becomes **the accrual that receipt would have made**: DR the order line's own account, CR the
    declared GR/IR account, for `quantity × the order price`, dated `accrued_on`. One batch names the act; one
    journal per line is the proof the database checks (`prc.assert_gr_ir_catch_up_valid`).

    `declare_account_code` makes the migration a single transaction. E09 refused a first declaration made after
    un-accrued deliveries, and that refusal is now the deferred check `trg_control_account_stale`: it asks at
    *commit* whether any received quantity is still never accrued, so the declaration and the catch-up that clears
    its caveat commit together. Two requests could not do that — hence one act (D-61).

    A catch-up is not reversible: it is the truth about a delivery. If it was wrong — the goods were not
    really received — the cure is a write-off, which is its inverse (ADR-0033), not an edit of this row.
    """
    reason = _catch_up_reason(reason)
    with tenant_session(tenant_id, actor) as session:
        for request in lines:
            requested_company = session.execute(
                text(
                    "SELECT o.company_id FROM prc.purchase_order o "
                    "JOIN prc.purchase_order_line l ON l.order_id = o.id AND l.tenant_id = o.tenant_id "
                    "WHERE o.tenant_id = :tenant AND o.order_no = :order_no AND l.line_no = :line_no"
                ),
                {"tenant": str(tenant_id), "order_no": request.order_no, "line_no": request.line_no},
            ).scalar_one_or_none()
            if requested_company is not None:
                raise AppError(
                    ErrorCode.PROC_GRIR_CATCH_UP_INVALID,
                    "company GR/IR catch-ups are disabled until their scoped ADR-0058 approval workflow is implemented",
                )

        if declare_account_code is not None:
            _declare_in_session(
                session,
                tenant_id,
                declare_account_code,
                actor=actor,
                correlation_id=correlation_id,
                check_stale=False,
            )
        declared = gr_ir_account_id(session, tenant_id)
        if declared is None:
            raise AppError(
                ErrorCode.PROC_GRIR_NOT_DECLARED,
                "a catch-up accrues to a declared account and none is declared: name the account in the same "
                "call (`declare_account_code`) — the declaration and the accrual are one migration, not two",
            )

        # The period decides, not this module: D-61's remedy was an accrual into an *open* period, and posting
        # into a reported one is exactly what the lock exists to prevent. `_find_period` refuses a closed one
        # with FIN-PERIOD-CLOSED, the same answer E24 and E25 give a release dated into a closed month.
        ledger._find_period(session, tenant_id, accrued_on)  # noqa: SLF001

        stranded = _stranded_rows(session, tenant_id)
        chosen = _choose_lines(lines, stranded)

        batch_id = uuid7()
        entries = tuple(
            _record_catch_up_in_session(
                session,
                tenant_id=tenant_id,
                line=line,
                declared=declared,
                quantity=quantity,
                accrued_on=accrued_on,
                reason=reason,
                batch_id=batch_id,
                actor=actor,
                correlation_id=correlation_id,
            )
            for line, quantity in chosen
        )

        # The row's journal proof is deferred to commit by design; the service asks for it now so a refusal is a
        # code and a sentence rather than a 500 escaping the transaction (the E24 lesson).
        try:
            session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        except DBAPIError as exc:
            raise _translate(exc) from exc

        return CatchUp(batch_id=batch_id, accrued_on=accrued_on, reason=reason, entries=entries)


def catch_up_list(tenant_id: uuid.UUID) -> list[CatchUpEntry]:
    """Every catch-up this tenant has recorded, newest first. Read-only: the rows are history."""
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            text(
                """
                SELECT c.id, c.batch_id, c.company_id, o.order_no, l.line_no, c.quantity, c.unit_price, c.amount,
                       c.accrued_on, c.reason, c.entry_id
                  FROM prc.gr_ir_catch_up c
                  JOIN prc.purchase_order_line l ON l.id = c.order_line_id
                  JOIN prc.purchase_order o      ON o.id = l.order_id
                 WHERE c.tenant_id = :t AND o.company_id IS NULL AND c.company_id IS NULL
                 ORDER BY c.accrued_on DESC, o.order_no, l.line_no
                """
            ),
            {"t": str(tenant_id)},
        ).all()
    return [
        CatchUpEntry(
            id=row.id,
            batch_id=row.batch_id,
            order_no=str(row.order_no),
            line_no=int(row.line_no),
            quantity=Decimal(str(row.quantity)),
            unit_price=Decimal(str(row.unit_price)),
            amount=Decimal(str(row.amount)),
            accrued_on=row.accrued_on,
            reason=str(row.reason),
            entry_id=row.entry_id,
            company_id=row.company_id,
        )
        for row in rows
    ]


def _catch_up_reason(reason: str) -> str:
    """A catch-up writes a liability into a period; the sentence saying why is part of the record."""
    reason = reason.strip()
    if not 8 <= len(reason) <= 500:
        raise AppError(
            ErrorCode.PROC_GRIR_CATCH_UP_INVALID,
            "a catch-up needs a reason of at least 8 characters — it states why quantity that was never "
            "accrued is being accrued now, and that sentence is the difference between a migration and a "
            "vanished month",
        )
    return reason


def _stranded_rows(session: Session, tenant_id: uuid.UUID) -> dict[tuple[str, int], StrandedLine]:
    """The lines with quantity received and never accrued, keyed by `(order_no, line_no)`."""
    rows = session.execute(
        text(
            """
            SELECT l.id AS line_id, l.account_id, o.order_no, o.company_id, l.line_no, a.code AS account_code,
                   round(l.unit_price, 4) AS unit_price,
                   prc.gr_ir_stranded(l.id) AS stranded,
                   prc.gr_ir_caught_up_scoped(l.id, NULL) AS caught_up
              FROM prc.purchase_order_line l
              JOIN prc.purchase_order o ON o.id = l.order_id
              JOIN fin.account a        ON a.id = l.account_id
             WHERE l.tenant_id = :t AND o.company_id IS NULL
               AND prc.gr_ir_stranded(l.id) - prc.gr_ir_caught_up_scoped(l.id, NULL) > 0
             ORDER BY o.order_no, l.line_no
            """
        ),
        {"t": str(tenant_id)},
    ).all()
    return {
        (str(row.order_no), int(row.line_no)): StrandedLine(
            line_id=row.line_id,
            account_id=row.account_id,
            order_no=str(row.order_no),
            line_no=int(row.line_no),
            account_code=str(row.account_code),
            stranded=Decimal(str(row.stranded)),
            caught_up=Decimal(str(row.caught_up)),
            unit_price=Decimal(str(row.unit_price)),
            company_id=row.company_id,
        )
        for row in rows
    }


def _choose_lines(
    lines: Sequence[CatchUpRequest],
    stranded: dict[tuple[str, int], StrandedLine],
) -> list[tuple[StrandedLine, Decimal]]:
    """Resolve the caller's request against what the documents say, and refuse every gap between them.

    No request means *everything stranded* — the migration case. A named line is accrued in full unless a
    quantity says otherwise, and a quantity larger than the room is refused here, before a journal exists.
    """
    if not lines:
        chosen = [(line, line.room) for line in stranded.values()]
        if not chosen:
            raise AppError(
                ErrorCode.PROC_GRIR_CATCH_UP_INVALID,
                "nothing is stranded: every receipt this tenant recorded is accrued, so there is nothing for a "
                "catch-up to do",
            )
        return chosen

    chosen = []
    seen: set[tuple[str, int]] = set()
    for request in lines:
        key = (request.order_no, request.line_no)
        if key in seen:
            raise AppError(
                ErrorCode.PROC_GRIR_CATCH_UP_INVALID,
                f"order {request.order_no} line {request.line_no} is named twice in one catch-up",
            )
        seen.add(key)
        line = stranded.get(key)
        if line is None:
            raise AppError(
                ErrorCode.PROC_GRIR_CATCH_UP_INVALID,
                f"order {request.order_no} line {request.line_no} has no received quantity that was never "
                "accrued; a catch-up accrues only what the documents say was missed",
            )
        quantity = round(request.quantity, 4) if request.quantity is not None else line.room
        if quantity <= 0:
            raise AppError(
                ErrorCode.PROC_GRIR_CATCH_UP_INVALID,
                f"a catch-up moves a positive quantity, and order {request.order_no} line "
                f"{request.line_no} asked for {quantity}",
            )
        if quantity > line.room:
            raise AppError(
                ErrorCode.PROC_GRIR_CATCH_UP_OVER,
                f"order {request.order_no} line {request.line_no} has {line.room} received and never accrued, "
                f"not {quantity}; re-running a catch-up refuses rather than accruing twice",
            )
        chosen.append((line, quantity))
    return chosen


def create_company_approval_proposal(
    tenant_id: uuid.UUID,
    *,
    company_id: uuid.UUID,
    operation_kind: str,
    effective_on: datetime.date,
    reason: str,
    actor: Principal,
    order_no: str | None = None,
    line_no: int | None = None,
    quantity: Decimal | None = None,
    write_off_id: uuid.UUID | None = None,
    lines: Sequence[CatchUpRequest] = (),
    correlation_id: str | None = None,
) -> GrirApprovalProposalRead:
    """Freeze a server-calculated company GR/IR proposal and its request in one transaction.

    This endpoint only submits an immutable ask. Execution is a separate operation that requires the
    exact independent approval and creates release rows and journals atomically.
    """
    if operation_kind not in {"WRITE_OFF", "RESTORE", "CATCH_UP"}:
        raise AppError(ErrorCode.APPROVAL_REQUEST_INVALID, "unsupported GR/IR proposal operation")
    reason = _released_reason(
        reason,
        ErrorCode.PROC_GRIR_CATCH_UP_INVALID
        if operation_kind == "CATCH_UP"
        else ErrorCode.PROC_GRIR_WRITE_OFF_INVALID,
        "catch-up" if operation_kind == "CATCH_UP" else "write-off",
    )
    if operation_kind == "CATCH_UP":
        reason = _catch_up_reason(reason)

    with tenant_session(tenant_id, actor) as session:
        _assert_company_scope(session, tenant_id, company_id)
        try:
            session.execute(
                text("SELECT platform.assert_company_posting_ready(:tenant, :company, :on_date)"),
                {"tenant": str(tenant_id), "company": str(company_id), "on_date": effective_on},
            )
        except DBAPIError as exc:
            raise _translate(exc) from exc
        ledger._find_period(session, tenant_id, effective_on, company_id=company_id)  # noqa: SLF001

        settings = _company_settings_in_session(session, tenant_id, company_id)
        if not settings.declared or settings.account_id is None:
            raise AppError(
                ErrorCode.PROC_GRIR_NOT_DECLARED,
                "this company has no GR/IR account; configure it before requesting a release or catch-up",
            )
        currency = _functional_currency(session, tenant_id, company_id=company_id, on_date=effective_on)
        proposal_lines: list[dict[str, str]] = []
        proposal_extras: dict[str, object] = {}

        if operation_kind == "WRITE_OFF":
            if not order_no or line_no is None or quantity is None:
                raise AppError(
                    ErrorCode.PROC_GRIR_WRITE_OFF_INVALID,
                    "a write-off proposal needs an order line and quantity",
                )
            qty = _released_quantity(quantity, ErrorCode.PROC_GRIR_WRITE_OFF_INVALID, "write-off")
            row = session.execute(
                text(
                    """
                    SELECT l.id AS line_id, l.line_no, l.unit_price, l.billed_quantity,
                           a.company_id AS account_company_id,
                           round(coalesce((
                               SELECT sum(g.quantity)
                                 FROM prc.goods_receipt_line g
                                 JOIN prc.goods_receipt r ON r.tenant_id = g.tenant_id AND r.id = g.receipt_id
                                WHERE g.tenant_id = l.tenant_id AND g.order_line_id = l.id
                                  AND g.company_id = :company AND r.company_id = :company
                                  AND r.received_on <= :on_date
                           ), 0), 4) AS received,
                           prc.gr_ir_written_off_scoped(l.id, :company, :on_date) AS released
                      FROM prc.purchase_order_line l
                      JOIN prc.purchase_order o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
                      JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
                     WHERE l.tenant_id = :tenant AND o.company_id = :company
                       AND o.order_no = :order_no AND l.line_no = :line_no
                     FOR UPDATE OF l
                    """
                ),
                {
                    "tenant": str(tenant_id),
                    "company": str(company_id),
                    "on_date": effective_on,
                    "order_no": order_no,
                    "line_no": line_no,
                },
            ).first()
            if row is None:
                raise AppError(
                    ErrorCode.PROC_ORDER_UNKNOWN, f"company order {order_no} has no line {line_no}"
                )
            if row.account_company_id != company_id:
                raise AppError(
                    ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT,
                    "the order line account is not owned by this company",
                )
            room = round(
                Decimal(str(row.received)) - Decimal(str(row.billed_quantity)) - Decimal(str(row.released)), 4
            )
            if qty > room:
                raise AppError(
                    ErrorCode.PROC_GRIR_WRITE_OFF_OVER,
                    f"only {room} remains outstanding on this company order line",
                )
            unit_price = Decimal(str(row.unit_price))
            proposal_lines.append(
                {
                    "order_line_id": str(row.line_id),
                    "order_no": order_no,
                    "line_no": str(line_no),
                    "quantity": str(qty),
                    "unit_price": str(unit_price),
                    "amount": str(round(qty * unit_price, 4)),
                }
            )

        elif operation_kind == "RESTORE":
            if write_off_id is None or quantity is None:
                raise AppError(
                    ErrorCode.PROC_GRIR_RESTORE_INVALID, "a restore proposal needs a write-off and quantity"
                )
            qty = _released_quantity(quantity, ErrorCode.PROC_GRIR_RESTORE_INVALID, "restore")
            row = session.execute(
                text(
                    """
                    SELECT w.id AS write_off_id, w.order_line_id, w.kind, w.quantity AS released_quantity,
                           w.written_off_on, l.line_no, l.unit_price, o.order_no, o.company_id,
                           coalesce((SELECT sum(r.quantity) FROM prc.gr_ir_write_off r
                                      WHERE r.tenant_id = w.tenant_id AND r.restores_id = w.id
                                        AND r.company_id = :company), 0) AS restored_quantity
                      FROM prc.gr_ir_write_off w
                      JOIN prc.purchase_order_line l ON l.tenant_id = w.tenant_id AND l.id = w.order_line_id
                      JOIN prc.purchase_order o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
                     WHERE w.tenant_id = :tenant AND w.id = :write_off_id
                       AND w.company_id = :company AND o.company_id = :company
                     FOR UPDATE OF w, l
                    """
                ),
                {"tenant": str(tenant_id), "company": str(company_id), "write_off_id": str(write_off_id)},
            ).first()
            if row is None or row.kind != "WRITE_OFF":
                raise AppError(
                    ErrorCode.PROC_GRIR_RESTORE_INVALID, "the named company write-off does not exist"
                )
            if row.written_off_on > effective_on:
                raise AppError(ErrorCode.PROC_GRIR_RESTORE_INVALID, "a restore cannot predate its write-off")
            room = round(Decimal(str(row.released_quantity)) - Decimal(str(row.restored_quantity)), 4)
            if qty > room:
                raise AppError(ErrorCode.PROC_GRIR_RESTORE_OVER, f"only {room} remains restorable")
            unit_price = Decimal(str(row.unit_price))
            proposal_lines.append(
                {
                    "order_line_id": str(row.order_line_id),
                    "order_no": str(row.order_no),
                    "line_no": str(row.line_no),
                    "quantity": str(qty),
                    "unit_price": str(unit_price),
                    "amount": str(round(qty * unit_price, 4)),
                }
            )
            proposal_extras["restores_id"] = str(write_off_id)

        else:
            rows = session.execute(
                text(
                    """
                    SELECT l.id AS line_id, l.account_id, o.order_no, l.line_no, l.unit_price,
                           a.code AS account_code,
                           round(coalesce((SELECT sum(g.quantity)
                               FROM prc.goods_receipt_line g
                               JOIN prc.goods_receipt r ON r.tenant_id = g.tenant_id AND r.id = g.receipt_id
                              WHERE g.tenant_id = l.tenant_id AND g.order_line_id = l.id
                                AND g.company_id = :company AND r.company_id = :company AND r.entry_id IS NULL), 0), 4) AS stranded,
                           prc.gr_ir_caught_up_scoped(l.id, :company) AS caught_up
                      FROM prc.purchase_order_line l
                      JOIN prc.purchase_order o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
                      JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
                     WHERE l.tenant_id = :tenant AND o.company_id = :company AND a.company_id = :company
                     ORDER BY o.order_no, l.line_no
                     FOR UPDATE OF l
                    """
                ),
                {"tenant": str(tenant_id), "company": str(company_id)},
            ).all()
            stranded = {
                (str(row.order_no), int(row.line_no)): StrandedLine(
                    line_id=row.line_id,
                    account_id=row.account_id,
                    order_no=str(row.order_no),
                    line_no=int(row.line_no),
                    account_code=str(row.account_code),
                    stranded=Decimal(str(row.stranded)),
                    caught_up=Decimal(str(row.caught_up)),
                    unit_price=Decimal(str(row.unit_price)),
                    company_id=company_id,
                )
                for row in rows
                if Decimal(str(row.stranded)) - Decimal(str(row.caught_up)) > 0
            }
            chosen = _choose_lines(lines, stranded)
            if len(chosen) > 200:
                raise AppError(
                    ErrorCode.PROC_GRIR_CATCH_UP_INVALID, "a catch-up proposal may include at most 200 lines"
                )
            for line, qty in chosen:
                proposal_lines.append(
                    {
                        "order_line_id": str(line.line_id),
                        "order_no": line.order_no,
                        "line_no": str(line.line_no),
                        "quantity": str(qty),
                        "unit_price": str(line.unit_price),
                        "amount": str(round(qty * line.unit_price, 4)),
                    }
                )

        total = round(sum((Decimal(item["amount"]) for item in proposal_lines), ZERO), 4)
        if total <= 0:
            raise AppError(
                ErrorCode.PROC_GRIR_CATCH_UP_INVALID, "a GR/IR approval proposal must have a positive amount"
            )
        snapshot: dict[str, object] = {
            "operation_kind": operation_kind,
            "company_id": str(company_id),
            "effective_on": effective_on.isoformat(),
            "reason": reason,
            "lines": proposal_lines,
            **proposal_extras,
        }
        proposal = GrIrApprovalProposal(
            id=uuid7(),
            tenant_id=tenant_id,
            company_id=company_id,
            operation_kind=operation_kind,
            snapshot=snapshot,
            amount=total,
            currency=currency,
            effective_on=effective_on,
            reason=reason,
            created_by=actor.user_id,
        )
        session.add(proposal)
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        approval_request = approval_service.request_in_session(
            session,
            tenant_id,
            RequestCreate(
                action_kind=ActionKind.GRIR_RELEASE,
                company_id=company_id,
                subject_id=proposal.id,
                amount=total,
                currency=currency,
            ),
            actor=actor,
            correlation_id=correlation_id,
        )
        session.refresh(proposal)
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="procurement.gr_ir.approval_proposal",
            entity_type="prc.gr_ir_approval_proposal",
            entity_id=proposal.id,
            correlation_id=correlation_id,
            detail={
                "operation_kind": operation_kind,
                "company_id": str(company_id),
                "amount": str(total),
                "approval_request_id": str(approval_request.id),
            },
        )
        return GrirApprovalProposalRead(
            id=proposal.id,
            company_id=proposal.company_id,
            operation_kind=proposal.operation_kind,
            amount=proposal.amount,
            currency=proposal.currency,
            effective_on=proposal.effective_on,
            reason=proposal.reason,
            snapshot=proposal.snapshot,
            created_at=proposal.created_at,
            created_by=proposal.created_by,
            approval_request_id=approval_request.id,
            approval_status=approval_request.status,
        )


def execute_company_approval_proposal(
    tenant_id: uuid.UUID,
    company_id: uuid.UUID,
    proposal_id: uuid.UUID,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> GrirApprovalExecutionRead:
    """Atomically consume an approved proposal into company release rows and balanced journals."""
    if actor.is_ai or actor.actor_type != "HUMAN":
        raise AppError(ErrorCode.AUTH_AI_DENIED, "company GR/IR execution requires an acting human")
    actor_id = actor.user_id
    if actor_id is None:
        raise AppError(ErrorCode.AUTH_FORBIDDEN, "company GR/IR execution requires a user identity")
    with tenant_session(tenant_id, actor) as session:
        row = session.execute(
            text(
                """
                SELECT p.id, p.company_id, p.operation_kind, p.snapshot, p.amount, p.currency,
                       p.effective_on, p.reason, p.created_by,
                       r.id AS approval_request_id, r.status AS approval_status,
                       r.requested_by, r.decided_by
                  FROM prc.gr_ir_approval_proposal p
                  JOIN platform.approval_request r
                    ON r.tenant_id = p.tenant_id AND r.company_id = p.company_id
                   AND r.action_kind = 'GRIR_RELEASE'
                   AND r.subject_table = 'prc.gr_ir_approval_proposal' AND r.subject_id = p.id
                 WHERE p.tenant_id = :tenant AND p.company_id = :company AND p.id = :proposal
                 FOR UPDATE OF p, r
                """
            ),
            {"tenant": str(tenant_id), "company": str(company_id), "proposal": str(proposal_id)},
        ).first()
        if row is None:
            raise AppError(ErrorCode.APPROVAL_SUBJECT_UNKNOWN, "no such GR/IR proposal in this company")
        permission = (
            "procurement.gr_ir.catch_up"
            if row.operation_kind == "CATCH_UP"
            else "procurement.gr_ir.write_off"
        )
        if not actor.has(permission):
            raise AppError(ErrorCode.AUTH_FORBIDDEN, f"execution requires {permission}")
        if row.approval_status != "APPROVED" or row.requested_by != row.created_by:
            raise AppError(ErrorCode.APPROVAL_NOT_APPROVED, "the company GR/IR proposal is not approved")
        if row.decided_by is None or row.decided_by == row.requested_by:
            raise AppError(
                ErrorCode.APPROVAL_SELF_DENIED, "the maker cannot execute a self-approved proposal"
            )
        if row.snapshot.get("operation_kind") != row.operation_kind or row.snapshot.get("company_id") != str(
            company_id
        ):
            raise AppError(
                ErrorCode.PROC_GRIR_APPROVAL_INVALID, "proposal metadata differs from its frozen snapshot"
            )

        action_request = approval_service.require_approval(
            session,
            tenant_id=tenant_id,
            action_kind=ActionKind.GRIR_RELEASE.value,
            subject_id=proposal_id,
            amount=Decimal(str(row.amount)),
            currency=str(row.currency),
            on_date=row.effective_on,
            company_id=company_id,
        )
        if action_request is None:  # defensive: GRIR_RELEASE never falls through the mandatory gate
            raise AppError(ErrorCode.APPROVAL_REQUIRED, "company GR/IR release requires an approved request")

        if row.operation_kind in {"WRITE_OFF", "RESTORE"}:
            if session.execute(
                text("SELECT 1 FROM prc.gr_ir_write_off WHERE tenant_id=:tenant AND id=:proposal"),
                {"tenant": str(tenant_id), "proposal": str(proposal_id)},
            ).first():
                raise AppError(ErrorCode.CONFLICT, "this approved proposal has already been executed")
        elif session.execute(
            text("SELECT 1 FROM prc.gr_ir_catch_up WHERE tenant_id=:tenant AND batch_id=:proposal LIMIT 1"),
            {"tenant": str(tenant_id), "proposal": str(proposal_id)},
        ).first():
            raise AppError(ErrorCode.CONFLICT, "this approved catch-up proposal has already been executed")

        _assert_company_scope(session, tenant_id, company_id)
        try:
            session.execute(
                text("SELECT platform.assert_company_posting_ready(:tenant, :company, :on_date)"),
                {"tenant": str(tenant_id), "company": str(company_id), "on_date": row.effective_on},
            )
        except DBAPIError as exc:
            raise _translate(exc) from exc
        period = ledger._find_period(session, tenant_id, row.effective_on, company_id=company_id)  # noqa: SLF001
        settings = _company_settings_in_session(session, tenant_id, company_id)
        if not settings.declared or settings.account_id is None:
            raise AppError(ErrorCode.PROC_GRIR_NOT_DECLARED, "this company has no GR/IR account")
        snapshot_lines = row.snapshot.get("lines")
        if not isinstance(snapshot_lines, list) or not snapshot_lines:
            raise AppError(
                ErrorCode.PROC_GRIR_APPROVAL_INVALID, "approved proposal has no immutable line snapshot"
            )
        if row.operation_kind != "CATCH_UP" and len(snapshot_lines) != 1:
            raise AppError(
                ErrorCode.PROC_GRIR_APPROVAL_INVALID, "single-line proposal has an invalid line count"
            )
        if row.operation_kind == "CATCH_UP" and len(snapshot_lines) > 200:
            raise AppError(
                ErrorCode.PROC_GRIR_APPROVAL_INVALID, "catch-up proposal exceeds the supported batch size"
            )

        session.execute(
            text("SELECT set_config('app.grir_approval_proposal_id', :proposal, true)"),
            {"proposal": str(proposal_id)},
        )
        entry_ids: list[uuid.UUID] = []
        for item in snapshot_lines:
            if not isinstance(item, dict):
                raise AppError(ErrorCode.PROC_GRIR_APPROVAL_INVALID, "proposal line snapshot is malformed")
            try:
                line_id = uuid.UUID(str(item["order_line_id"]))
                quantity = _released_quantity(
                    Decimal(str(item["quantity"])),
                    ErrorCode.PROC_GRIR_APPROVAL_INVALID,
                    "approved GR/IR operation",
                )
                amount = round(Decimal(str(item["amount"])), 4)
                unit_price = round(Decimal(str(item["unit_price"])), 4)
            except (KeyError, TypeError, ValueError) as exc:
                raise AppError(
                    ErrorCode.PROC_GRIR_APPROVAL_INVALID, "proposal line snapshot is malformed"
                ) from exc
            line = session.execute(
                text(
                    """
                    SELECT l.id AS line_id, l.account_id, l.unit_price, l.line_no,
                           o.order_no, o.company_id, a.company_id AS account_company_id
                      FROM prc.purchase_order_line l
                      JOIN prc.purchase_order o ON o.tenant_id = l.tenant_id AND o.id = l.order_id
                      JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id
                     WHERE l.tenant_id = :tenant AND l.id = :line AND o.company_id = :company
                     FOR UPDATE OF l
                    """
                ),
                {"tenant": str(tenant_id), "line": str(line_id), "company": str(company_id)},
            ).first()
            if line is None or line.account_company_id != company_id:
                raise AppError(
                    ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT,
                    "approved line is no longer in the exact company scope",
                )
            if (
                Decimal(str(line.unit_price)) != unit_price
                or str(line.order_no) != item.get("order_no")
                or int(line.line_no) != int(item.get("line_no", 0))
                or amount != round(quantity * unit_price, 4)
            ):
                raise AppError(
                    ErrorCode.PROC_GRIR_APPROVAL_INVALID, "approved proposal no longer matches the order line"
                )
            releasing = row.operation_kind == "WRITE_OFF"
            restoring = row.operation_kind == "RESTORE"
            catch_up = row.operation_kind == "CATCH_UP"
            if not (releasing or restoring or catch_up):
                raise AppError(ErrorCode.PROC_GRIR_APPROVAL_INVALID, "unknown operation in approved proposal")
            source_id = uuid7() if catch_up else proposal_id
            entry = JournalEntry(
                id=uuid7(),
                tenant_id=tenant_id,
                company_id=company_id,
                entry_no=ledger._next_entry_no(session, tenant_id),  # noqa: SLF001
                entry_date=row.effective_on,
                period_id=period.id,
                currency=str(row.currency),
                fx_rate=Decimal("1"),
                description=(f"GR/IR {row.operation_kind.lower()} — {line.order_no} line {line.line_no}"),
                source_type="PRC_GRIR_CATCH_UP" if catch_up else "PRC_GRIR_WRITE_OFF",
                source_id=str(source_id),
                status="DRAFT",
                correlation_id=correlation_id,
                created_by=actor_id,
            )
            session.add(entry)
            session.flush()
            if releasing:
                legs = ((settings.account_id, amount, ZERO), (line.account_id, ZERO, amount))
            else:
                legs = ((line.account_id, amount, ZERO), (settings.account_id, ZERO, amount))
            for leg_no, (account_id, debit, credit) in enumerate(legs, start=1):
                session.add(
                    JournalLine(
                        id=uuid7(),
                        tenant_id=tenant_id,
                        entry_id=entry.id,
                        line_no=leg_no,
                        account_id=line.account_id if account_id is None else account_id,
                        debit=debit,
                        credit=credit,
                        currency=entry.currency,
                        fx_rate=Decimal("1"),
                        memo=f"approved {row.operation_kind.lower()} of {line.order_no} line {line.line_no}",
                    )
                )
            session.flush()
            if catch_up:
                session.execute(
                    text(
                        """
                        INSERT INTO prc.gr_ir_catch_up
                            (id, tenant_id, company_id, batch_id, order_line_id, quantity, unit_price,
                             amount, accrued_on, reason, entry_id, correlation_id, created_by)
                        VALUES (:id, :tenant, :company, :batch, :line, :quantity, :unit_price,
                                :amount, :effective_on, :reason, :entry, :correlation, :actor)
                        """
                    ),
                    {
                        "id": str(source_id),
                        "tenant": str(tenant_id),
                        "company": str(company_id),
                        "batch": str(proposal_id),
                        "line": str(line_id),
                        "quantity": quantity,
                        "unit_price": unit_price,
                        "amount": amount,
                        "effective_on": row.effective_on,
                        "reason": row.reason,
                        "entry": str(entry.id),
                        "correlation": correlation_id,
                        "actor": str(actor_id),
                    },
                )
            else:
                restores_id = uuid.UUID(str(row.snapshot["restores_id"])) if restoring else None
                session.execute(
                    text(
                        """
                        INSERT INTO prc.gr_ir_write_off
                            (id, tenant_id, company_id, order_line_id, kind, restores_id, quantity,
                             unit_price, amount, written_off_on, reason, entry_id, correlation_id, created_by)
                        VALUES (:id, :tenant, :company, :line, :kind, :restores, :quantity,
                                :unit_price, :amount, :effective_on, :reason, :entry, :correlation, :actor)
                        """
                    ),
                    {
                        "id": str(proposal_id),
                        "tenant": str(tenant_id),
                        "company": str(company_id),
                        "line": str(line_id),
                        "kind": "RESTORE" if restoring else "WRITE_OFF",
                        "restores": str(restores_id) if restores_id else None,
                        "quantity": quantity,
                        "unit_price": unit_price,
                        "amount": amount,
                        "effective_on": row.effective_on,
                        "reason": row.reason,
                        "entry": str(entry.id),
                        "correlation": correlation_id,
                        "actor": str(actor_id),
                    },
                )
            entry_ids.append(entry.id)
            post_accrual(session, entry, actor)
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action=f"procurement.gr_ir.{row.operation_kind.lower()}",
                entity_type="fin.journal_entry",
                entity_id=entry.id,
                correlation_id=correlation_id,
                detail={
                    "proposal_id": str(proposal_id),
                    "order_no": str(line.order_no),
                    "line_no": int(line.line_no),
                    "quantity": str(quantity),
                    "amount": str(amount),
                },
            )
        try:
            session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="procurement.gr_ir.approval_proposal_execute",
            entity_type="prc.gr_ir_approval_proposal",
            entity_id=proposal_id,
            correlation_id=correlation_id,
            detail={
                "operation_kind": row.operation_kind,
                "company_id": str(company_id),
                "amount": str(row.amount),
                "entry_ids": [str(item) for item in entry_ids],
            },
        )
        return GrirApprovalExecutionRead(
            proposal_id=proposal_id,
            company_id=company_id,
            operation_kind=str(row.operation_kind),
            amount=Decimal(str(row.amount)),
            currency=str(row.currency),
            completed_at=datetime.datetime.now(datetime.UTC),
            completed_by=actor_id,
            entry_ids=entry_ids,
        )


def get_company_approval_proposal(
    tenant_id: uuid.UUID, company_id: uuid.UUID, proposal_id: uuid.UUID
) -> GrirApprovalProposalRead:
    """Expose the frozen lines and reason to a permitted approval reader/checker."""
    with tenant_session(tenant_id) as session:
        row = session.execute(
            text(
                """
                SELECT p.id, p.company_id, p.operation_kind, p.amount, p.currency,
                       p.effective_on, p.reason, p.snapshot, p.created_at, p.created_by,
                       r.id AS approval_request_id, r.status AS approval_status
                  FROM prc.gr_ir_approval_proposal p
                  JOIN platform.approval_request r
                    ON r.tenant_id = p.tenant_id AND r.company_id = p.company_id
                   AND r.action_kind = 'GRIR_RELEASE'
                   AND r.subject_table = 'prc.gr_ir_approval_proposal'
                   AND r.subject_id = p.id
                 WHERE p.tenant_id = :tenant AND p.company_id = :company AND p.id = :proposal
                """
            ),
            {"tenant": str(tenant_id), "company": str(company_id), "proposal": str(proposal_id)},
        ).first()
    if row is None:
        raise AppError(ErrorCode.APPROVAL_SUBJECT_UNKNOWN, "no such GR/IR proposal in this company")
    return GrirApprovalProposalRead(
        id=row.id,
        company_id=row.company_id,
        operation_kind=str(row.operation_kind),
        amount=Decimal(str(row.amount)),
        currency=str(row.currency),
        effective_on=row.effective_on,
        reason=str(row.reason),
        snapshot=row.snapshot,
        created_at=row.created_at,
        created_by=row.created_by,
        approval_request_id=row.approval_request_id,
        approval_status=str(row.approval_status),
    )


def _record_catch_up_in_session(  # noqa: PLR0913 — one act, five facts, and the batch that names it
    session: Session,
    *,
    tenant_id: uuid.UUID,
    line: StrandedLine,
    declared: uuid.UUID,
    quantity: Decimal,
    accrued_on: datetime.date,
    reason: str,
    batch_id: uuid.UUID,
    actor: Principal,
    correlation_id: str | None,
) -> CatchUpEntry:
    """Post one line's late accrual and return it: the row, the journal, the two legs, the audit entry."""
    amount = round(quantity * line.unit_price, 4)
    row_id = uuid7()
    period = ledger._find_period(session, tenant_id, accrued_on)  # noqa: SLF001
    entry = JournalEntry(
        id=uuid7(),
        tenant_id=tenant_id,
        entry_no=ledger._next_entry_no(session, tenant_id),  # noqa: SLF001
        entry_date=accrued_on,
        period_id=period.id,
        currency=_functional_currency(session, tenant_id),
        fx_rate=Decimal("1"),
        description=f"GR/IR catch-up — {line.order_no} line {line.line_no}",
        source_type="PRC_GRIR_CATCH_UP",
        source_id=str(row_id),
        status="DRAFT",
        correlation_id=correlation_id,
        created_by=actor.user_id,
    )
    session.add(entry)
    session.flush()

    # The accrual itself, late: the line's own account is debited, the declared one credited — the same two legs
    # a receipt's accrual posts, because it is the same accounting, only dated after the fact.
    for index, (account_id, debit, credit) in enumerate(
        ((line.account_id, amount, ZERO), (declared, ZERO, amount)), start=1
    ):
        session.add(
            JournalLine(
                id=uuid7(),
                tenant_id=tenant_id,
                entry_id=entry.id,
                line_no=index,
                account_id=account_id,
                debit=debit,
                credit=credit,
                currency=entry.currency,
                fx_rate=Decimal("1"),
                memo=f"catch-up of {line.order_no} line {line.line_no}",
            )
        )
    session.flush()

    try:
        session.execute(
            text(
                """
                INSERT INTO prc.gr_ir_catch_up (
                    id, tenant_id, company_id, batch_id, order_line_id, quantity, unit_price, amount,
                    accrued_on, reason, entry_id, correlation_id, created_by
                ) VALUES (
                    :id, :t, :company, :batch, :line, :qty, :price, :amount,
                    :on, :reason, :entry, :corr, :by
                )
                """
            ),
            {
                "id": str(row_id),
                "t": str(tenant_id),
                "company": str(line.company_id) if line.company_id else None,
                "batch": str(batch_id),
                "line": str(line.line_id),
                "qty": quantity,
                "price": line.unit_price,
                "amount": amount,
                "on": accrued_on,
                "reason": reason,
                "entry": str(entry.id),
                "corr": correlation_id,
                "by": str(actor.user_id),
            },
        )
    except DBAPIError as exc:
        raise _translate(exc) from exc

    post_accrual(session, entry, actor)

    audit.record(
        session,
        tenant_id=tenant_id,
        principal=actor,
        action="procurement.gr_ir.catch_up",
        entity_type="prc.gr_ir_catch_up",
        entity_id=row_id,
        correlation_id=correlation_id,
        detail={
            "batch_id": str(batch_id),
            "order_no": line.order_no,
            "line_no": line.line_no,
            "quantity": str(quantity),
            "amount": str(amount),
            "accrued_on": accrued_on.isoformat(),
            "reason": reason,
        },
    )
    return CatchUpEntry(
        id=row_id,
        batch_id=batch_id,
        order_no=line.order_no,
        line_no=line.line_no,
        quantity=quantity,
        unit_price=line.unit_price,
        amount=amount,
        accrued_on=accrued_on,
        reason=reason,
        entry_id=entry.id,
        company_id=line.company_id,
    )


def _period_is_open(session: Session, tenant_id: uuid.UUID, on_date: datetime.date) -> bool:
    """Would a posting dated `on_date` be accepted? Asked without locking: this is a preview."""
    status = session.scalar(
        text(
            """
            SELECT p.status FROM fin.fiscal_period p
             WHERE p.tenant_id = :t AND p.starts_on <= :on AND p.ends_on >= :on
            """
        ),
        {"t": str(tenant_id), "on": on_date},
    )
    return str(status) == "OPEN" if status is not None else False
