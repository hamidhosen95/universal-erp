"""Notes, schedules and the complete statement package (epic E04d).

A set of financial statements is only complete when each caption can be explained. This module
adds that layer without writing a single word of disclosure text of its own:

* a **note** is tenant data — code, title, kind, and, for a policy note, the tenant's own text;
* a **schedule** is computed: the mapped accounts of one or more sections, summed from the posted
  lines by an aggregation that is *deliberately separate* from the statement engine, then compared
  against the statement it explains. A schedule that does not agree with its statement refuses
  (`FIN-NOTE-SCHEDULE-MISMATCH`) rather than quietly disagreeing in print;
* **coverage** is answered, not assumed: which sections carry a balance and still have no note is
  part of the response, and `complete` says whether the set is whole.
"""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from typing import Literal

from sqlalchemy import delete, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.finance import reporting
from app.finance.models import Note, NoteSection, StatementSection
from app.finance.schemas import (
    CashFlowOut,
    EquityStatementOut,
    PackageCheckOut,
    NoteCreate,
    NoteOut,
    NoteRead,
    NotesCoverageOut,
    NotesOut,
    NoteSectionOut,
    NoteUpdate,
    ScheduleLineOut,
    SectionTotalOut,
    StatementOut,
    StatementPackageOut,
)
from app.platform.audit import service as audit
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7


# ------------------------------------------------------------------------ pure model
@dataclass(frozen=True)
class NoteSpec:
    """A note as the report sees it: no ORM, no session."""

    code: str
    title: str
    kind: str
    applies_to: str
    sort_order: int
    body: str | None
    section_codes: tuple[str, ...] = ()


@dataclass(frozen=True)
class SectionAmounts:
    """One section as the statements present it, plus the accounts behind it."""

    statement: str
    section_code: str
    section_name: str
    total: Decimal
    lines: dict[str, Decimal] = field(default_factory=dict)
    is_current_result: bool = False


@dataclass(frozen=True)
class LedgerTotal:
    """One account, summed from the posted lines by the notes' own aggregation."""

    account_code: str
    account_name: str
    account_type: str
    section_code: str
    range_debit: Decimal
    range_credit: Decimal
    cumulative_debit: Decimal
    cumulative_credit: Decimal

    def amount(self, statement: str) -> Decimal:
        """The amount the way that statement presents it, without asking the statement engine."""
        if statement == "PL":
            if self.account_type == "INCOME":
                return self.range_credit - self.range_debit
            return self.range_debit - self.range_credit
        if self.account_type == "ASSET":
            return self.cumulative_debit - self.cumulative_credit
        return self.cumulative_credit - self.cumulative_debit


def _note_statement(note: NoteSpec, sections: dict[str, SectionAmounts]) -> str:
    """Which statement a note's schedule is compared against."""
    if note.applies_to == "PL":
        return "PL"
    if note.applies_to in ("BS", "EQUITY", "CASHFLOW"):
        return "BS"
    # ANY: follow the sections the note actually explains, so a note can span either statement.
    statements = {sections[code].statement for code in note.section_codes if code in sections}
    return "PL" if statements == {"PL"} else "BS"


def build_notes(
    note_specs: list[NoteSpec],
    balances: list[SectionAmounts],
    profit_and_loss: list[SectionAmounts],
    ledger: list[LedgerTotal],
    *,
    currency: str,
    start: datetime.date,
    end: datetime.date,
    as_of: datetime.date,
) -> NotesOut:
    """Assemble the notes, prove each schedule against its statement, and answer coverage."""
    by_statement = {
        "BS": {s.section_code: s for s in balances},
        "PL": {s.section_code: s for s in profit_and_loss},
    }
    sections: dict[str, SectionAmounts] = {**by_statement["BS"], **by_statement["PL"]}
    ledger_by_section: dict[str, list[LedgerTotal]] = {}
    for total in ledger:
        ledger_by_section.setdefault(total.section_code, []).append(total)

    notes: list[NoteOut] = []
    untied: list[dict[str, object]] = []
    for spec in sorted(note_specs, key=lambda n: (n.sort_order, n.code)):
        statement = _note_statement(spec, sections)
        note_sections: list[NoteSectionOut] = []
        for section_code in spec.section_codes:
            section = sections.get(section_code)
            report = by_statement.get(statement, {}).get(section_code)
            statement_amount = report.total if report is not None else Decimal("0")
            totals = sorted(ledger_by_section.get(section_code, []), key=lambda t: t.account_code)
            lines = [
                ScheduleLineOut(
                    account_code=total.account_code,
                    account_name=total.account_name,
                    amount=total.amount(statement),
                    statement_amount=(report.lines.get(total.account_code) if report is not None else None),
                )
                for total in totals
            ]
            amount = sum((line.amount for line in lines), Decimal("0"))
            line_disagrees = any(
                line.statement_amount is not None and line.statement_amount != line.amount for line in lines
            )
            note_sections.append(
                NoteSectionOut(
                    section_code=section_code,
                    section_name=section.section_name if section is not None else section_code,
                    statement=statement,
                    amount=amount,
                    statement_amount=statement_amount,
                    # A policy note prints no figures, so there is nothing to disagree with. The
                    # tie-out is a property of a schedule, not of every note.
                    tied=True
                    if spec.kind == "POLICY"
                    else (amount == statement_amount and not line_disagrees),
                    lines=lines,
                )
            )
        tied = all(section.tied for section in note_sections) if note_sections else True
        if spec.kind == "SCHEDULE" and not tied:
            untied.append(
                {
                    "note": spec.code,
                    "sections": [s.section_code for s in note_sections if not s.tied],
                }
            )
        notes.append(
            NoteOut(
                code=spec.code,
                title=spec.title,
                kind=spec.kind,
                applies_to=spec.applies_to,
                sort_order=spec.sort_order,
                body=spec.body,
                sections=note_sections,
                total=sum((s.amount for s in note_sections), Decimal("0")),
                tied=tied,
            )
        )

    if untied:
        raise AppError(
            ErrorCode.FIN_NOTE_SCHEDULE_MISMATCH,
            "a note's schedule does not agree with the statement it explains; the set is withheld",
            extra={"notes": untied},
        )

    # A computed line has no accounts to explain and needs no note: the result it presents is
    # the statement of profit or loss itself. Only captions built from accounts are covered.
    with_balance = sorted(
        code
        for statement in by_statement.values()
        for code, section in statement.items()
        if section.total != 0 and not section.is_current_result
    )
    with_notes = sorted({code for spec in note_specs for code in spec.section_codes})
    uncovered = [code for code in with_balance if code not in set(with_notes)]
    coverage = NotesCoverageOut(
        sections_with_balance=with_balance,
        sections_with_notes=with_notes,
        uncovered=uncovered,
        complete=not uncovered,
    )

    return NotesOut(
        currency=currency,
        period_start=start,
        period_end=end,
        as_of=as_of,
        notes=notes,
        coverage=coverage,
        complete=coverage.complete,
    )


def cross_references(
    note_specs: list[NoteSpec],
    sections: list[SectionTotalOut],
) -> dict[str, str]:
    """Which note a statement section points at: its schedule if it has one, else a policy note."""
    schedules: dict[str, str] = {}
    policies: dict[str, str] = {}
    for spec in sorted(note_specs, key=lambda n: (n.sort_order, n.code)):
        for code in spec.section_codes:
            if spec.kind == "SCHEDULE":
                schedules.setdefault(code, spec.code)
            else:
                policies.setdefault(code, spec.code)
    return {
        code: schedules.get(code) or policies.get(code) or "" for code in {s.section_code for s in sections}
    }


# ------------------------------------------------------------------- persistence layer
def _specs(session: Session, tenant_id: uuid.UUID, *, include_retired: bool = False) -> list[NoteSpec]:
    stmt = select(Note).where(Note.tenant_id == tenant_id)
    if not include_retired:
        stmt = stmt.where(Note.is_active.is_(True))
    rows = list(session.scalars(stmt.order_by(Note.sort_order, Note.code)))
    links = session.execute(
        select(NoteSection.note_id, StatementSection.code)
        .join(StatementSection, StatementSection.id == NoteSection.section_id)
        .where(NoteSection.tenant_id == tenant_id)
        .order_by(StatementSection.code)
    ).all()
    by_note: dict[uuid.UUID, list[str]] = {}
    for note_id, code in links:
        by_note.setdefault(note_id, []).append(code)
    return [
        NoteSpec(
            code=row.code,
            title=row.title,
            kind=row.kind,
            applies_to=row.applies_to,
            sort_order=row.sort_order,
            body=row.body,
            section_codes=tuple(by_note.get(row.id, [])),
        )
        for row in rows
    ]


def _note_of(session: Session, tenant_id: uuid.UUID, code: str) -> Note:
    note = session.scalar(select(Note).where(Note.tenant_id == tenant_id, Note.code == code))
    if note is None:
        raise AppError(ErrorCode.FIN_NOTE_UNKNOWN, f"no note with code {code}")
    return note


def _sections_of(session: Session, tenant_id: uuid.UUID, codes: list[str]) -> list[StatementSection]:
    sections: list[StatementSection] = []
    for code in codes:
        section = session.scalar(
            select(StatementSection).where(
                StatementSection.tenant_id == tenant_id, StatementSection.code == code
            )
        )
        if section is None:
            raise AppError(ErrorCode.FIN_SECTION_UNKNOWN, f"statement section {code} does not exist")
        sections.append(section)
    return sections


def _link(
    session: Session, tenant_id: uuid.UUID, note: Note, sections: list[StatementSection], *, actor: Principal
) -> None:
    for section in sections:
        session.add(
            NoteSection(
                tenant_id=tenant_id,
                note_id=note.id,
                section_id=section.id,
                created_by=actor.user_id,
            )
        )


def _read(session: Session, tenant_id: uuid.UUID, note: Note) -> NoteRead:
    codes = list(
        session.scalars(
            select(StatementSection.code)
            .join(NoteSection, NoteSection.section_id == StatementSection.id)
            .where(NoteSection.note_id == note.id, NoteSection.tenant_id == tenant_id)
            .order_by(StatementSection.code)
        )
    )
    payload = NoteRead.model_validate(note)
    payload.section_codes = codes
    return payload


def create_note(
    tenant_id: uuid.UUID, cmd: NoteCreate, *, actor: Principal, correlation_id: str | None = None
) -> NoteRead:
    """Create a note. The text is the tenant's; the product supplies none."""
    with tenant_session(tenant_id) as session:
        sections = _sections_of(session, tenant_id, cmd.section_codes)
        computed = [s.code for s in sections if s.is_current_result]
        if cmd.kind == "SCHEDULE" and computed:
            raise AppError(
                ErrorCode.FIN_NOTE_INVALID,
                f"{', '.join(computed)} is a computed line and cannot carry a schedule note",
            )
        note = Note(
            id=uuid7(),
            tenant_id=tenant_id,
            code=cmd.code,
            title=cmd.title.strip(),
            kind=cmd.kind,
            body=cmd.body.strip() if cmd.body else None,
            applies_to=cmd.applies_to,
            sort_order=cmd.sort_order,
            created_by=actor.user_id,
        )
        session.add(note)
        try:
            session.flush()
        except DBAPIError as exc:
            if "note_code_uniq" in str(exc):
                raise AppError(ErrorCode.FIN_NOTE_CODE_TAKEN, f"note code {cmd.code} already exists") from exc
            raise _translate(exc) from exc
        _link(session, tenant_id, note, sections, actor=actor)
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.note.create",
            entity_type="fin.note",
            entity_id=note.id,
            correlation_id=correlation_id,
            detail={"code": note.code, "kind": note.kind, "sections": cmd.section_codes},
        )
        return _read(session, tenant_id, note)


def update_note(
    tenant_id: uuid.UUID,
    code: str,
    cmd: NoteUpdate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> NoteRead:
    """Change a note. Retiring one (`is_active: false`) is how a note is withdrawn."""
    with tenant_session(tenant_id) as session:
        note = _note_of(session, tenant_id, code)
        changes = cmd.model_dump(exclude_unset=True)
        for attribute in ("title", "body", "applies_to", "sort_order", "is_active"):
            if attribute in changes and changes[attribute] is not None:
                value = changes[attribute]
                setattr(note, attribute, value.strip() if isinstance(value, str) else value)
        if note.kind == "POLICY" and not (note.body or "").strip():
            raise AppError(
                ErrorCode.FIN_NOTE_INVALID,
                "a policy note needs its text; clearing it would leave a caption unexplained",
            )
        if "section_codes" in changes and changes["section_codes"] is not None:
            sections = _sections_of(session, tenant_id, changes["section_codes"])
            computed = [s.code for s in sections if s.is_current_result]
            if note.kind == "SCHEDULE" and computed:
                raise AppError(
                    ErrorCode.FIN_NOTE_INVALID,
                    f"{', '.join(computed)} is a computed line and cannot carry a schedule note",
                )
            if note.kind == "SCHEDULE" and not sections:
                raise AppError(
                    ErrorCode.FIN_NOTE_NO_SECTIONS,
                    "a schedule note needs at least one statement section",
                )
            session.execute(
                delete(NoteSection).where(NoteSection.tenant_id == tenant_id, NoteSection.note_id == note.id)
            )
            session.flush()
            _link(session, tenant_id, note, sections, actor=actor)
        try:
            session.flush()
        except DBAPIError as exc:
            raise _translate(exc) from exc
        audit.record(
            session,
            tenant_id=tenant_id,
            principal=actor,
            action="finance.note.update",
            entity_type="fin.note",
            entity_id=note.id,
            correlation_id=correlation_id,
            detail={"code": note.code, "changed": sorted(changes)},
        )
        return _read(session, tenant_id, note)


def list_notes(tenant_id: uuid.UUID, *, include_retired: bool = False) -> list[NoteRead]:
    with tenant_session(tenant_id) as session:
        stmt = select(Note).where(Note.tenant_id == tenant_id)
        if not include_retired:
            stmt = stmt.where(Note.is_active.is_(True))
        return [
            _read(session, tenant_id, note)
            for note in session.scalars(stmt.order_by(Note.sort_order, Note.code))
        ]


# ------------------------------------------------------------------------ the reports
#: The notes' own view of the ledger. One row per account, aggregated straight from the posted
#: lines — deliberately not the statement engine's query, so that a disagreement between the two
#: is detectable rather than invisible.
_LEDGER_SQL = """
WITH company_movement AS (
    SELECT tenant_id, account_id, entry_date, closing,
           sum(debit) AS debit, sum(credit) AS credit
      FROM fin.account_company_rollup
     WHERE tenant_id = :tenant AND entry_date <= :as_of
     GROUP BY tenant_id, account_id, entry_date, closing
), legacy_movement AS (
    SELECT r.tenant_id, r.account_id, r.entry_date, r.closing,
           r.debit - coalesce(c.debit, 0) AS debit,
           r.credit - coalesce(c.credit, 0) AS credit
      FROM fin.account_rollup r
      LEFT JOIN company_movement c
        ON c.tenant_id = r.tenant_id AND c.account_id = r.account_id
       AND c.entry_date = r.entry_date AND c.closing = r.closing
     WHERE r.tenant_id = :tenant AND r.entry_date <= :as_of
)
SELECT a.code, a.name, a.account_type, s.code AS section_code,
       -- The range is closed at both ends: a profit-and-loss note must stop where the statement
       -- stops even when the balance sheet is drawn at a later date.
       --
       -- Epic E18 / D-85: a closing entry is *not* part of a period's trading (epic E16, ADR-0025), and
       -- this query summed it anyway — so a closed period's revenue schedule read nil against a statement
       -- that read 5,000, the tie-out fired, and the whole package was withheld exactly when a year-end
       -- set is asked for. A profit-and-loss account's range therefore excludes closing entries; its
       -- cumulative figure does not, because retained earnings on the balance sheet is made of them.
       COALESCE(SUM(r.debit)  FILTER (
           WHERE r.entry_date BETWEEN :start_date AND :end_date
             AND (a.account_type NOT IN ('INCOME', 'EXPENSE') OR NOT r.closing)), 0) AS range_debit,
       COALESCE(SUM(r.credit) FILTER (
           WHERE r.entry_date BETWEEN :start_date AND :end_date
             AND (a.account_type NOT IN ('INCOME', 'EXPENSE') OR NOT r.closing)), 0) AS range_credit,
       COALESCE(SUM(r.debit), 0)  AS cumulative_debit,
       COALESCE(SUM(r.credit), 0) AS cumulative_credit
  FROM legacy_movement r
  JOIN fin.account a ON a.id = r.account_id AND a.tenant_id = r.tenant_id
  JOIN fin.account_mapping m ON m.account_id = a.id AND m.tenant_id = a.tenant_id
  JOIN fin.statement_section s ON s.id = m.section_id AND s.tenant_id = a.tenant_id
 WHERE r.tenant_id = :tenant
   AND r.entry_date <= :as_of
 GROUP BY a.code, a.name, a.account_type, s.code
"""


def _ledger_totals(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    start: datetime.date,
    end: datetime.date,
    as_of: datetime.date,
) -> list[LedgerTotal]:
    rows = session.execute(
        text(_LEDGER_SQL),
        {"tenant": str(tenant_id), "start_date": start, "end_date": end, "as_of": as_of},
    ).all()
    return [
        LedgerTotal(
            account_code=code,
            account_name=name,
            account_type=account_type,
            section_code=section_code,
            range_debit=Decimal(range_debit),
            range_credit=Decimal(range_credit),
            cumulative_debit=Decimal(cumulative_debit),
            cumulative_credit=Decimal(cumulative_credit),
        )
        for (
            code,
            name,
            account_type,
            section_code,
            range_debit,
            range_credit,
            cumulative_debit,
            cumulative_credit,
        ) in rows
    ]


def _amounts(statement: StatementOut) -> list[SectionAmounts]:
    return [
        SectionAmounts(
            statement=statement.statement,
            section_code=section.section_code,
            section_name=section.section_name,
            total=section.total,
            lines={line.account_code: line.amount for line in section.lines},
            # A section that presents a total with no lines behind it is the computed result
            # line; every other section is built from its accounts.
            is_current_result=not section.lines and section.total != 0,
        )
        for section in statement.sections
    ]


def notes_for_period(
    tenant_id: uuid.UUID,
    *,
    start: datetime.date,
    end: datetime.date,
    as_of: datetime.date | None = None,
    profit_and_loss: StatementOut | None = None,
    balance_sheet: StatementOut | None = None,
    currency: str = "BDT",
) -> NotesOut:
    """The notes for one period, with every schedule proven against its statement."""
    as_of = as_of or end
    pnl = profit_and_loss or reporting.profit_and_loss(tenant_id, start=start, end=end)
    sheet = balance_sheet or reporting.balance_sheet(tenant_id, as_of=as_of)
    with tenant_session(tenant_id) as session:
        specs = _specs(session, tenant_id)
        ledger = _ledger_totals(session, tenant_id, start=start, end=end, as_of=as_of)
    return build_notes(
        specs,
        _amounts(sheet),
        _amounts(pnl),
        ledger,
        currency=currency,
        start=start,
        end=end,
        as_of=as_of,
    )


def annotate(tenant_id: uuid.UUID, statement: StatementOut) -> StatementOut:
    """Put a note reference on each statement section, so a caption points at its explanation."""
    with tenant_session(tenant_id) as session:
        specs = _specs(session, tenant_id)
    codes = cross_references(specs, statement.sections)
    sections = [
        section.model_copy(update={"note_code": codes.get(section.section_code) or None})
        for section in statement.sections
    ]
    return statement.model_copy(update={"sections": sections})


def annotate_cash_flow(tenant_id: uuid.UUID, statement: CashFlowOut) -> CashFlowOut:
    with tenant_session(tenant_id) as session:
        specs = _specs(session, tenant_id)
    mapping: dict[str, str] = {}
    schedules: dict[str, str] = {}
    policies: dict[str, str] = {}
    for spec in sorted(specs, key=lambda n: (n.sort_order, n.code)):
        for code in spec.section_codes:
            if spec.kind == "SCHEDULE":
                schedules.setdefault(code, spec.code)
            else:
                policies.setdefault(code, spec.code)
    mapping = {**policies, **schedules}

    def annotate_lines(lines: list[object]) -> list[object]:
        return [
            line.model_copy(update={"note_code": mapping.get(line.section_code)})  # type: ignore[attr-defined]
            for line in lines
        ]

    return statement.model_copy(
        update={
            "operating": annotate_lines(list(statement.operating)),
            "investing": annotate_lines(list(statement.investing)),
            "financing": annotate_lines(list(statement.financing)),
        }
    )


#: Package checks (epic E18). Each statement validates *itself*; these compare the four with each other.
CHECK_PASSED: Literal["PASSED", "FAILED"] = "PASSED"
CHECK_FAILED: Literal["PASSED", "FAILED"] = "FAILED"


def package_checks(
    profit_and_loss: StatementOut,
    balance_sheet: StatementOut,
    equity: EquityStatementOut,
    currency: str = "BDT",
) -> list[PackageCheckOut]:
    """Do the statements in the package agree with each other?

    Each component already proves itself: the balance sheet balances, the cash flow reconciles to the cash
    accounts, the equity statement reconciles to the ledger, every schedule ties to its caption. None of
    that compares one statement with another, and defect D-77 — an income statement that read nil beside a
    balance sheet holding the year's profit — was internally well-formed four times over.

    Two comparisons, both of them things a reader would check by hand:

    * `RESULT_TIES` — the result the income statement reports and the result the equity statement rolls
      forward are the same number, over the same range, under the same rule;
    * `SHEET_TIES` — the result the balance sheet presents as unclosed is the residue the equity statement
      says has not been transferred, so the result is presented exactly once.

    A `FAILED` check withholds the package (ADR-0027 §3): this is the deliverable, not a diagnostic.
    """

    def passed(code: str, ok: bool, detail: str) -> PackageCheckOut:
        status = CHECK_PASSED if ok else CHECK_FAILED
        return PackageCheckOut(code=code, status=status, detail=detail)

    result_ties = profit_and_loss.net_result == equity.result_for_period
    sheet_ties = balance_sheet.net_result == equity.unclosed_result_at_end
    return [
        passed(
            "RESULT_TIES",
            result_ties,
            f"the income statement's result {profit_and_loss.net_result} against the equity statement's "
            f"{equity.result_for_period}",
        ),
        passed(
            "SHEET_TIES",
            sheet_ties,
            f"the result presented on the balance sheet {balance_sheet.net_result} against the unclosed "
            f"result in equity {equity.unclosed_result_at_end}",
        ),
    ]


def statement_package(
    tenant_id: uuid.UUID,
    *,
    start: datetime.date,
    end: datetime.date,
    as_of: datetime.date | None = None,
    prior_start: datetime.date | None = None,
    prior_end: datetime.date | None = None,
    currency: str = "BDT",
) -> StatementPackageOut:
    """The complete set, or the refusal of the component that cannot be trusted.

    `prior_start`/`prior_end` give the income statement its comparison column, computed by the same engine
    under the same rule (epics E04c and E16) — an annual package without one is not a statutory set, and a
    tenant had no way to ask for one through this route.
    """
    as_of = as_of or end
    pnl = reporting.profit_and_loss(
        tenant_id, start=start, end=end, prior_start=prior_start, prior_end=prior_end
    )
    sheet = reporting.balance_sheet(tenant_id, as_of=as_of)
    equity: EquityStatementOut = reporting.equity_statement(tenant_id, start=start, end=end)
    cash_flow: CashFlowOut = reporting.cash_flow_statement(tenant_id, start=start, end=end)
    notes = notes_for_period(
        tenant_id,
        start=start,
        end=end,
        as_of=as_of,
        profit_and_loss=pnl,
        balance_sheet=sheet,
        currency=currency,
    )
    checks = package_checks(pnl, sheet, equity, currency=currency)
    failed = [check for check in checks if check.status == CHECK_FAILED]
    if failed:
        raise AppError(
            ErrorCode.FIN_PACKAGE_UNRECONCILED,
            "the statements in this package do not agree with each other; the set is withheld",
            extra={"checks": [{"code": c.code, "detail": c.detail} for c in failed]},
        )
    return StatementPackageOut(
        currency=currency,
        period_start=start,
        period_end=end,
        as_of=as_of,
        profit_and_loss=annotate(tenant_id, pnl),
        balance_sheet=annotate(tenant_id, sheet),
        equity=equity,
        cash_flow=annotate_cash_flow(tenant_id, cash_flow),
        notes=notes,
        checks=checks,
        complete=notes.complete,
    )


def _translate(exc: DBAPIError) -> AppError:
    """Map the database's own note refusals onto the contract."""
    message = str(exc)
    for code in (
        ErrorCode.FIN_NOTE_NO_SECTIONS,
        ErrorCode.FIN_NOTE_SECTION_MISMATCH,
        ErrorCode.FIN_NOTE_INVALID,
    ):
        if code.value in message:
            return AppError(code, message.split("\n")[0].split(": ", 1)[-1])
    return AppError(ErrorCode.CONFLICT, "the note could not be stored")
