"""Note and schedule arithmetic, without a database (epic E04d).

`build_notes` is a pure function: it receives the statements as they will be printed and the
ledger as an independent aggregation sees it, and it has to decide three things —

* does each schedule agree with the statement it explains (and refuse if not)?
* which captions still have no explanation (coverage)?
* which note does a statement line point at?

Those are accounting judgements, so they are falsified here without PostgreSQL in the way.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest

from app.finance.notes import (
    LedgerTotal,
    NoteSpec,
    SectionAmounts,
    build_notes,
    cross_references,
)
from app.finance.schemas import SectionTotalOut, StatementLineOut
from app.platform.errors import AppError, ErrorCode

START = datetime.date(2026, 11, 1)
END = datetime.date(2026, 11, 30)


def section(
    statement: str,
    code: str,
    total: str,
    lines: dict[str, str] | None = None,
    *,
    computed: bool = False,
) -> SectionAmounts:
    return SectionAmounts(
        statement=statement,
        section_code=code,
        section_name=f"Section {code}",
        total=Decimal(total),
        lines={account: Decimal(amount) for account, amount in (lines or {}).items()},
        is_current_result=computed,
    )


def ledger(
    account: str,
    account_type: str,
    section_code: str,
    *,
    debit: str = "0",
    credit: str = "0",
) -> LedgerTotal:
    """A ledger total where the same figures serve both the range and the cumulative sums."""
    return LedgerTotal(
        account_code=account,
        account_name=f"Account {account}",
        account_type=account_type,
        section_code=section_code,
        range_debit=Decimal(debit),
        range_credit=Decimal(credit),
        cumulative_debit=Decimal(debit),
        cumulative_credit=Decimal(credit),
    )


def balance_sheet(*sections: SectionAmounts) -> list[SectionAmounts]:
    return list(sections)


def policy_note(code: str = "N-01", sections: tuple[str, ...] = ("BS-ASSET-CURRENT",)) -> NoteSpec:
    return NoteSpec(
        code=code,
        title="Cash and cash equivalents",
        kind="POLICY",
        applies_to="BS",
        sort_order=10,
        body="Cash comprises cash on hand and bank balances.",
        section_codes=sections,
    )


def schedule_note(code: str = "N-02", sections: tuple[str, ...] = ("BS-ASSET-CURRENT",)) -> NoteSpec:
    return NoteSpec(
        code=code,
        title="Current assets",
        kind="SCHEDULE",
        applies_to="BS",
        sort_order=20,
        body=None,
        section_codes=sections,
    )


def build(
    notes: list[NoteSpec], bs: list[SectionAmounts], pl: list[SectionAmounts], totals: list[LedgerTotal]
):
    return build_notes(notes, bs, pl, totals, currency="BDT", start=START, end=END, as_of=END)


# ------------------------------------------------------------------------ schedules
def test_a_schedule_that_agrees_with_its_statement_is_tied() -> None:
    notes = build(
        [schedule_note()],
        balance_sheet(section("BS", "BS-ASSET-CURRENT", "800", {"1010": "500", "1200": "300"})),
        [],
        [
            ledger("1010", "ASSET", "BS-ASSET-CURRENT", debit="500"),
            ledger("1200", "ASSET", "BS-ASSET-CURRENT", debit="300"),
        ],
    )
    note = notes.notes[0]
    assert note.tied is True
    assert note.total == Decimal("800")
    assert [(line.account_code, line.amount) for line in note.sections[0].lines] == [
        ("1010", Decimal("500")),
        ("1200", Decimal("300")),
    ]
    assert notes.complete is True, "the only caption with a balance is explained"


def test_a_schedule_that_disagrees_with_its_statement_is_refused() -> None:
    """The independent aggregation sees 900 where the statement prints 800 — refuse."""
    with pytest.raises(AppError) as exc:
        build(
            [schedule_note()],
            balance_sheet(section("BS", "BS-ASSET-CURRENT", "800", {"1010": "500", "1200": "300"})),
            [],
            [
                ledger("1010", "ASSET", "BS-ASSET-CURRENT", debit="500"),
                ledger("1200", "ASSET", "BS-ASSET-CURRENT", debit="400"),
            ],
        )
    assert exc.value.code is ErrorCode.FIN_NOTE_SCHEDULE_MISMATCH
    assert exc.value.extra["notes"] == [{"note": "N-02", "sections": ["BS-ASSET-CURRENT"]}]


def test_a_schedule_on_a_profit_and_loss_caption_uses_the_range_amounts() -> None:
    notes = build(
        [
            NoteSpec(
                code="N-05",
                title="Revenue",
                kind="SCHEDULE",
                applies_to="PL",
                sort_order=30,
                body=None,
                section_codes=("PL-INCOME",),
            )
        ],
        balance_sheet(section("BS", "BS-ASSET-CURRENT", "0")),
        [section("PL", "PL-INCOME", "1000", {"4000": "1000"})],
        [ledger("4000", "INCOME", "PL-INCOME", credit="1000")],
    )
    assert notes.notes[0].sections[0].statement == "PL"
    assert notes.notes[0].sections[0].amount == Decimal("1000")
    assert notes.notes[0].tied is True


def test_an_expense_schedule_is_presented_debit_positive() -> None:
    notes = build(
        [
            NoteSpec(
                code="N-06",
                title="Operating expenses",
                kind="SCHEDULE",
                applies_to="PL",
                sort_order=40,
                body=None,
                section_codes=("PL-EXPENSE",),
            )
        ],
        [],
        [section("PL", "PL-EXPENSE", "400", {"5000": "400"})],
        [ledger("5000", "EXPENSE", "PL-EXPENSE", debit="400")],
    )
    assert notes.notes[0].sections[0].lines[0].amount == Decimal("400")
    assert notes.notes[0].tied is True


def test_a_policy_note_explains_a_caption_without_printing_numbers() -> None:
    notes = build(
        [policy_note()],
        balance_sheet(section("BS", "BS-ASSET-CURRENT", "800")),
        [],
        [],
    )
    note = notes.notes[0]
    assert note.kind == "POLICY"
    assert note.total == Decimal("0")
    assert note.tied is True, "nothing to tie: a policy note carries no figures"
    assert notes.complete is True


# ------------------------------------------------------------------------ coverage
def test_coverage_names_the_captions_that_still_have_no_note() -> None:
    notes = build(
        [policy_note(sections=("BS-ASSET-CURRENT",))],
        balance_sheet(
            section("BS", "BS-ASSET-CURRENT", "800"),
            section("BS", "BS-LIABILITY-CURRENT", "800"),
        ),
        [section("PL", "PL-INCOME", "1000")],
        [],
    )
    coverage = notes.coverage
    assert coverage.sections_with_balance == [
        "BS-ASSET-CURRENT",
        "BS-LIABILITY-CURRENT",
        "PL-INCOME",
    ]
    assert coverage.uncovered == ["BS-LIABILITY-CURRENT", "PL-INCOME"]
    assert coverage.complete is False
    assert notes.complete is False, "the set is not complete and the package says so"


def test_a_computed_line_needs_no_note_because_the_result_is_the_pl() -> None:
    notes = build(
        [],
        balance_sheet(
            section("BS", "BS-ASSET-CURRENT", "0"),
            section("BS", "BS-EQUITY-RESULT", "400", computed=True),
        ),
        [section("PL", "PL-INCOME", "0")],
        [],
    )
    assert notes.coverage.uncovered == []
    assert notes.complete is True


def test_a_caption_with_no_balance_needs_no_note() -> None:
    notes = build(
        [],
        balance_sheet(section("BS", "BS-ASSET-CURRENT", "0")),
        [section("PL", "PL-INCOME", "0")],
        [],
    )
    assert notes.coverage.uncovered == []
    assert notes.complete is True


# ------------------------------------------------------------------ cross-references
def _total(code: str) -> SectionTotalOut:
    return SectionTotalOut(
        section_code=code,
        section_name=f"Section {code}",
        side="DEBIT",
        sort_order=10,
        lines=[StatementLineOut(account_code="1010", account_name="Cash", amount=Decimal("1"))],
        total=Decimal("1"),
    )


def test_a_statement_line_points_at_its_schedule_before_its_policy_note() -> None:
    codes = cross_references(
        [
            NoteSpec(
                code="N-01",
                title="Policy",
                kind="POLICY",
                applies_to="BS",
                sort_order=5,
                body="text",
                section_codes=("BS-ASSET-CURRENT",),
            ),
            schedule_note(),
        ],
        [_total("BS-ASSET-CURRENT"), _total("BS-OTHER")],
    )
    assert codes["BS-ASSET-CURRENT"] == "N-02", "the schedule is the more specific reference"
    assert codes["BS-OTHER"] == ""


def test_a_caption_with_only_a_policy_note_points_at_the_policy() -> None:
    codes = cross_references([policy_note()], [_total("BS-ASSET-CURRENT")])
    assert codes["BS-ASSET-CURRENT"] == "N-01"
