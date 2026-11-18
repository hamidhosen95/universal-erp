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

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.finance import service as ledger
from app.finance.models import Account, JournalEntry, JournalLine
from app.platform.audit import service as audit
from app.platform.clock import tenant_business_date
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7
from app.procurement.models import ControlAccount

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
    ("PROC-GRIR-WRITE-OFF-INVALID", ErrorCode.PROC_GRIR_WRITE_OFF_INVALID),
    ("PROC-GRIR-NOT-DECLARED", ErrorCode.PROC_GRIR_NOT_DECLARED),
    ("PROC-GRIR-ACCOUNT-INVALID", ErrorCode.PROC_GRIR_ACCOUNT_INVALID),
    ("PROC-GRIR-LEG-INVALID", ErrorCode.PROC_GRIR_LEG_INVALID),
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
            raise AppError(
                ErrorCode.FIN_ACCOUNT_UNKNOWN, f"account {account_code} does not exist in this tenant"
            )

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


def gr_ir_account_id(session: Session, tenant_id: uuid.UUID) -> uuid.UUID | None:
    row = session.get(ControlAccount, (tenant_id, GR_IR_KIND))
    return row.account_id if row else None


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
) -> JournalEntry | None:
    """Create — but do not yet post — the entry that accrues a delivery.

    It is built first and posted last, in that order, for a reason the triggers make concrete: the
    receipt row must carry `entry_id` from the moment it is inserted (the pairing invariant), and the
    leg can only be proven once the receipt's lines exist. So the entry is drafted, the receipt and
    its lines are written, and `post_accrual()` flips it at the end of the same transaction.

    Returns `None` when the tenant has declared no GR/IR account, which is not an error: it is the
    absence the settings route and the close checklist report.
    """
    account_id = gr_ir_account_id(session, tenant_id)
    if account_id is None:
        return None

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

    period = ledger._find_period(session, tenant_id, received_on)  # noqa: SLF001
    entry = JournalEntry(
        id=uuid7(),
        tenant_id=tenant_id,
        entry_no=ledger._next_entry_no(session, tenant_id),  # noqa: SLF001
        entry_date=received_on,
        period_id=period.id,
        # E08 refuses an order in any currency but the tenant's, so a delivery is always valued in
        # the ledger's own currency and needs no rate.
        currency=_functional_currency(session, tenant_id),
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


def _functional_currency(session: Session, tenant_id: uuid.UUID) -> str:
    """The tenant's declared currency, in the same place and the same way E08 reads it."""
    value = session.execute(
        text("SELECT value FROM platform.tenant_setting " "WHERE tenant_id = :t AND key = 'currency'"),
        {"t": str(tenant_id)},
    ).scalar()
    return str(value or "BDT")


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
    tenant_id: uuid.UUID, *, as_of: datetime.date | None = None
) -> tuple[list[OpenLine], Decimal]:
    with tenant_session(tenant_id) as session:
        return _open_in_session(session, tenant_id, as_of)


def _open_in_session(
    session: Session, tenant_id: uuid.UUID, as_of: datetime.date | None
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
                   round(prc.gr_ir_written_off(l.id, :as_of), 4) AS written_off,
                   round((sum(g.quantity) - l.billed_quantity
                          - prc.gr_ir_written_off(l.id, :as_of))::numeric, 4) AS outstanding,
                   round(l.unit_price, 4)                AS unit_price,
                   round((sum(g.quantity) - l.billed_quantity
                          - prc.gr_ir_written_off(l.id, :as_of)) * l.unit_price, 4) AS value,
                   a.code                                AS account_code
              FROM prc.goods_receipt_line g
              JOIN prc.goods_receipt r      ON r.id = g.receipt_id
              JOIN prc.purchase_order_line l ON l.id = g.order_line_id
              JOIN prc.purchase_order o      ON o.id = l.order_id
              JOIN fin.account a             ON a.id = l.account_id
             WHERE g.tenant_id = :t
               AND r.received_on <= :as_of
             GROUP BY l.id, o.order_no, l.line_no, l.description, l.billed_quantity, l.unit_price, a.code
            HAVING sum(g.quantity) - l.billed_quantity
                   - prc.gr_ir_written_off(l.id, :as_of) > 0
             ORDER BY o.order_no, l.line_no
            """
        ),
        {"t": str(tenant_id), "as_of": cutoff},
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


def reconcile(tenant_id: uuid.UUID, *, as_of: datetime.date | None = None) -> GrirReconciliation:
    """The ledger's GR/IR balance against the valued open schedule. Reported, not thrown."""
    with tenant_session(tenant_id) as session:
        return _reconcile_in_session(session, tenant_id, as_of)


def reconcile_in_session(
    session: Session, tenant_id: uuid.UUID, *, as_of: datetime.date | None = None
) -> GrirReconciliation:
    """The same comparison, inside a caller's transaction — the close checklist's entry point."""
    return _reconcile_in_session(session, tenant_id, as_of)


def _reconcile_in_session(
    session: Session, tenant_id: uuid.UUID, as_of: datetime.date | None
) -> GrirReconciliation:
    cutoff = as_of or tenant_business_date(session, tenant_id)  # epic E20 (ADR-0029)
    settings = _settings_in_session(session, tenant_id)
    lines, value = _open_in_session(session, tenant_id, cutoff)
    if not settings.declared:
        return GrirReconciliation(False, None, cutoff, ZERO, value, ZERO - value, len(lines))
    balance = _ledger_balance(session, tenant_id, as_of=cutoff)
    return GrirReconciliation(
        True,
        settings.account_code,
        cutoff,
        balance,
        value,
        balance + value,  # the accrual is a credit, so the balance is negative
        len(lines),
    )


def _ledger_balance(session: Session, tenant_id: uuid.UUID, *, as_of: datetime.date) -> Decimal:
    account_id = gr_ir_account_id(session, tenant_id)
    if account_id is None:  # pragma: no cover - guarded by the caller reading the declaration
        return ZERO
    value = session.execute(
        text(
            """
            SELECT coalesce(round(sum(l.base_debit - l.base_credit), 4), 0)
              FROM fin.journal_line l
              JOIN fin.journal_entry e ON e.id = l.entry_id
             WHERE l.tenant_id = :t AND l.account_id = :a
               AND e.status IN ('POSTED', 'REVERSED')
               AND e.entry_date <= :as_of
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
    reason = reason.strip()
    quantity = round(quantity, 4)
    if quantity <= 0:
        raise AppError(ErrorCode.PROC_GRIR_WRITE_OFF_INVALID, "a write-off releases a positive quantity")
    if not 8 <= len(reason) <= 500:
        # A write-off with no reason is an adjustment nobody decided; the length is the cheap half of that
        # rule and the database enforces the same bound.
        raise AppError(
            ErrorCode.PROC_GRIR_WRITE_OFF_INVALID,
            "a write-off needs a reason of at least 8 characters — it releases a liability, and the "
            "reason is the difference between a decision and a disappearance",
        )

    with tenant_session(tenant_id) as session:
        row = session.execute(
            text(
                """
                SELECT l.id           AS line_id,
                       l.tenant_id    AS tenant_id,
                       l.account_id   AS account_id,
                       round(l.unit_price, 4) AS unit_price,
                       round((coalesce(r.received, 0) - l.billed_quantity)::numeric, 4) AS unbilled
                  FROM prc.purchase_order_line l
                  JOIN prc.purchase_order o ON o.id = l.order_id
                  LEFT JOIN (
                        SELECT g.order_line_id, sum(g.quantity) AS received
                          FROM prc.goods_receipt_line g
                         WHERE g.order_line_id IS NOT NULL
                         GROUP BY g.order_line_id
                  ) r ON r.order_line_id = l.id
                 WHERE l.tenant_id = :t AND o.order_no = :no AND l.line_no = :line
                """
            ),
            {"t": str(tenant_id), "no": order_no, "line": line_no},
        ).first()
        if row is None:
            raise AppError(ErrorCode.PROC_ORDER_UNKNOWN, f"order {order_no} has no line {line_no}")

        declared = gr_ir_account_id(session, tenant_id)
        if declared is None:
            raise AppError(
                ErrorCode.PROC_GRIR_NOT_DECLARED,
                "nothing is accrued for this tenant, so there is nothing to write off",
            )

        unit_price = Decimal(str(row.unit_price))
        amount = round(quantity * unit_price, 4)
        write_off_id = uuid7()
        period = ledger._find_period(session, tenant_id, written_off_on)  # noqa: SLF001
        entry = JournalEntry(
            id=uuid7(),
            tenant_id=tenant_id,
            entry_no=ledger._next_entry_no(session, tenant_id),  # noqa: SLF001
            entry_date=written_off_on,
            period_id=period.id,
            currency=_functional_currency(session, tenant_id),
            fx_rate=Decimal("1"),
            description=f"GR/IR write-off — {order_no} line {line_no}",
            source_type="PRC_GRIR_WRITE_OFF",
            # The row is the document, so the entry names the row: that binding is what lets the journal
            # prove the row and the row prove the journal, without either trusting the caller.
            source_id=str(write_off_id),
            status="DRAFT",
            correlation_id=correlation_id,
            created_by=actor.user_id,
        )
        session.add(entry)
        session.flush()
        legs = (
            (declared, amount, ZERO),
            (row.account_id, ZERO, amount),
        )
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
                    memo=f"write-off of {order_no} line {line_no}",
                )
            )
        session.flush()

        try:
            session.execute(
                text(
                    """
                    INSERT INTO prc.gr_ir_write_off (
                        id, tenant_id, order_line_id, quantity, unit_price, amount,
                        written_off_on, reason, entry_id, correlation_id, created_by
                    ) VALUES (
                        :id, :t, :line, :qty, :price, :amount,
                        :on, :reason, :entry, :corr, :by
                    )
                    """
                ),
                {
                    "id": str(write_off_id),
                    "t": str(tenant_id),
                    "line": str(row.line_id),
                    "qty": quantity,
                    "price": unit_price,
                    "amount": amount,
                    "on": written_off_on,
                    "reason": reason,
                    "entry": str(entry.id),
                    "corr": correlation_id,
                    "by": str(actor.user_id),
                },
            )
        except DBAPIError as exc:
            raise _translate(exc) from exc

        # Posted inside the same transaction the row was written in. The row's journal proof is deferred to
        # commit *by design* — the entry cannot exist, let alone be posted, before the row it belongs to —
        # so the service asks for it here rather than at the door: a refusal is then this module's refusal
        # (a code and a sentence) instead of a 500 escaping the transaction.
        post_accrual(session, entry, actor)

        try:
            session.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
        except DBAPIError as exc:
            raise _translate(exc) from exc

        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="procurement.gr_ir.write_off",
            entity_type="prc.gr_ir_write_off",
            entity_id=write_off_id,
            correlation_id=correlation_id,
            detail={
                "order_no": order_no,
                "line_no": line_no,
                "quantity": str(quantity),
                "amount": str(amount),
                "written_off_on": written_off_on.isoformat(),
                "reason": reason,
            },
        )
        return WriteOff(
            id=write_off_id,
            order_no=order_no,
            line_no=line_no,
            quantity=quantity,
            unit_price=unit_price,
            amount=amount,
            written_off_on=written_off_on,
            reason=reason,
            entry_id=entry.id,
        )


def write_off_list(tenant_id: uuid.UUID) -> list[WriteOff]:
    """Every write-off this tenant has made, newest first. Read-only: the rows are history."""
    with tenant_session(tenant_id) as session:
        rows = session.execute(
            text(
                """
                SELECT w.id, o.order_no, l.line_no, w.quantity, w.unit_price, w.amount,
                       w.written_off_on, w.reason, w.entry_id
                  FROM prc.gr_ir_write_off w
                  JOIN prc.purchase_order_line l ON l.id = w.order_line_id
                  JOIN prc.purchase_order o      ON o.id = l.order_id
                 WHERE w.tenant_id = :t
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
        )
        for row in rows
    ]
