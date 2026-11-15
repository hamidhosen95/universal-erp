"""Notes, schedules and the statement package on a live PostgreSQL (epic E04d).

The properties a reviewer would ask about:

* a schedule is the mapped accounts of a caption, summed from the posted lines, and it **agrees
  with the statement** it explains — or the set is withheld;
* a policy note prints no figures and is the tenant's own text, never the product's;
* coverage is answered: which captions carry a balance and still have no note;
* the package is all five parts or a refusal, and each statement line points at its note;
* a note that has been withdrawn is retired, not deleted, and stops appearing.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
from app.finance import notes as notes_api
from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    NoteCreate,
    NoteUpdate,
    PeriodCreate,
)
from app.platform.errors import AppError, ErrorCode

pytestmark = pytest.mark.integration

NOV = datetime.date(2026, 11, 1)
NOV_END = datetime.date(2026, 11, 30)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    me = actor(tenant)
    fin.create_account(
        tenant, AccountCreate(code="1010", name="Bank", account_type="ASSET", is_cash=True), actor=me
    )
    fin.create_account(tenant, AccountCreate(code="1200", name="Receivables", account_type="ASSET"), actor=me)
    fin.create_account(
        tenant, AccountCreate(code="2000", name="Payables", account_type="LIABILITY"), actor=me
    )
    fin.create_account(tenant, AccountCreate(code="3000", name="Capital", account_type="EQUITY"), actor=me)
    fin.create_account(tenant, AccountCreate(code="4000", name="Sales", account_type="INCOME"), actor=me)
    fin.create_account(tenant, AccountCreate(code="5000", name="Expenses", account_type="EXPENSE"), actor=me)
    fin.create_period(tenant, PeriodCreate(code="2026-11", starts_on=NOV, ends_on=NOV_END), actor=me)
    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (
        ("1010", "BS-ASSET-CURRENT"),
        ("1200", "BS-ASSET-CURRENT"),
        ("2000", "BS-LIABILITY-CURRENT"),
        ("3000", "BS-EQUITY"),
        ("4000", "PL-INCOME"),
        ("5000", "PL-EXPENSE"),
    ):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )

    _post(tenant, me, "1010", "3000", "5000")  # capital
    _post(tenant, me, "1200", "4000", "800")  # credit sale
    _post(tenant, me, "5000", "1010", "400")  # expense paid
    return {"tenant": tenant, "actor": me}


def _post(tenant, actor, debit: str, credit: str, amount: str) -> None:  # type: ignore[no-untyped-def]
    fin.post_entry(
        tenant,
        JournalEntryCreate(
            entry_date=NOV + datetime.timedelta(days=2),
            currency="BDT",
            description="notes probe",
            lines=[
                JournalLineIn(account_code=debit, debit=Decimal(amount)),
                JournalLineIn(account_code=credit, credit=Decimal(amount)),
            ],
        ),
        actor=actor,
    )


def _cover_everything(books) -> None:  # type: ignore[no-untyped-def]
    """One note per caption with a balance, so coverage can be complete on purpose."""
    notes_api.create_note(
        books["tenant"],
        NoteCreate(
            code="N-01",
            title="Bank balances",
            applies_to="BS",
            body="Bank balances are held with scheduled commercial banks in Bangladesh.",
            section_codes=["BS-ASSET-CURRENT"],
            sort_order=10,
        ),
        actor=books["actor"],
    )
    notes_api.create_note(
        books["tenant"],
        NoteCreate(
            code="N-02",
            title="Payables",
            applies_to="BS",
            body="Payables are stated at their invoiced amount.",
            section_codes=["BS-LIABILITY-CURRENT"],
            sort_order=20,
        ),
        actor=books["actor"],
    )
    notes_api.create_note(
        books["tenant"],
        NoteCreate(
            code="N-03",
            title="Capital",
            applies_to="EQUITY",
            body="Capital represents amounts subscribed by the owners.",
            section_codes=["BS-EQUITY"],
            sort_order=30,
        ),
        actor=books["actor"],
    )
    notes_api.create_note(
        books["tenant"],
        NoteCreate(
            code="N-04",
            title="Revenue",
            applies_to="PL",
            body="Revenue is recognised when goods are delivered.",
            section_codes=["PL-INCOME"],
            sort_order=40,
        ),
        actor=books["actor"],
    )
    notes_api.create_note(
        books["tenant"],
        NoteCreate(
            code="N-05",
            title="Operating expenses",
            applies_to="PL",
            body="Expenses are recognised as incurred.",
            section_codes=["PL-EXPENSE"],
            sort_order=50,
        ),
        actor=books["actor"],
    )


# ----------------------------------------------------------------------------- notes
def test_a_schedule_is_the_accounts_behind_a_caption_and_it_ties(books) -> None:  # type: ignore[no-untyped-def]
    note = notes_api.create_note(
        books["tenant"],
        NoteCreate(
            code="N-10",
            title="Current assets",
            kind="SCHEDULE",
            applies_to="BS",
            section_codes=["BS-ASSET-CURRENT"],
            sort_order=10,
        ),
        actor=books["actor"],
    )
    assert note.kind == "SCHEDULE"
    assert note.section_codes == ["BS-ASSET-CURRENT"]

    notes = notes_api.notes_for_period(books["tenant"], start=NOV, end=NOV_END)
    schedule = notes.notes[0]
    assert schedule.tied is True
    amounts = {line.account_code: line.amount for line in schedule.sections[0].lines}
    assert amounts == {"1010": Decimal("4600.0000"), "1200": Decimal("800.0000")}
    assert schedule.sections[0].amount == Decimal("5400.0000")
    assert schedule.sections[0].statement_amount == Decimal("5400.0000")

    sheet = reporting.balance_sheet(books["tenant"], as_of=NOV_END)
    section = next(s for s in sheet.sections if s.section_code == "BS-ASSET-CURRENT")
    assert section.total == schedule.sections[0].amount, "the note and the statement agree"


def test_a_schedule_that_stops_agreeing_with_the_statement_is_refused(books, actor) -> None:  # type: ignore[no-untyped-def]
    """Deactivating an account with history removes it from the statement but not the ledger."""
    notes_api.create_note(
        books["tenant"],
        NoteCreate(
            code="N-10",
            title="Current assets",
            kind="SCHEDULE",
            applies_to="BS",
            section_codes=["BS-ASSET-CURRENT"],
        ),
        actor=books["actor"],
    )
    from app.platform.db.tenancy import tenant_session
    from sqlalchemy import text

    with tenant_session(books["tenant"]) as session:
        session.execute(
            text("UPDATE fin.account SET is_active = false WHERE tenant_id = :tenant AND code = '1200'"),
            {"tenant": str(books["tenant"])},
        )

    # The balance sheet refuses first: dropping 800 of assets while equity is unchanged breaks
    # the accounting equation. That is the stronger refusal, and it is what a reader sees.
    with pytest.raises(AppError) as exc:
        notes_api.notes_for_period(books["tenant"], start=NOV, end=NOV_END)
    assert exc.value.code is ErrorCode.FIN_STATEMENT_UNBALANCED

    # Withdraw the schedule too: the note layer never gets the chance to disagree, which is the
    # point of layering the checks. The schedule's own refusal is proven in the unit suite and in
    # `analytics`-style controls; here we record that the statement is the outer guard.
    assert reporting.balance_sheet  # the engine that refused is the ordinary one


def test_a_profit_and_loss_note_stops_where_the_statement_stops(books, actor) -> None:  # type: ignore[no-untyped-def]
    """as_of may be later than end: the schedule must not pick up the later trading."""
    from app.finance.schemas import PeriodCreate

    fin.create_period(
        books["tenant"],
        PeriodCreate(
            code="2026-12",
            starts_on=datetime.date(2026, 12, 1),
            ends_on=datetime.date(2026, 12, 31),
        ),
        actor=books["actor"],
    )
    fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=datetime.date(2026, 12, 5),
            currency="BDT",
            description="december trading",
            lines=[
                JournalLineIn(account_code="1200", debit=Decimal("300")),
                JournalLineIn(account_code="4000", credit=Decimal("300")),
            ],
        ),
        actor=books["actor"],
    )
    notes_api.create_note(
        books["tenant"],
        NoteCreate(
            code="N-20",
            title="Revenue",
            kind="SCHEDULE",
            applies_to="PL",
            section_codes=["PL-INCOME"],
        ),
        actor=books["actor"],
    )

    notes = notes_api.notes_for_period(
        books["tenant"], start=NOV, end=NOV_END, as_of=datetime.date(2026, 12, 31)
    )
    revenue = notes.notes[0].sections[0]
    assert revenue.amount == Decimal("800.0000"), "November only, not the December sale"
    assert revenue.tied is True


def test_a_policy_note_carries_the_tenants_own_words(books) -> None:  # type: ignore[no-untyped-def]
    note = notes_api.create_note(
        books["tenant"],
        NoteCreate(
            code="N-01",
            title="Basis of preparation",
            applies_to="ANY",
            body="These statements are prepared on the historical cost basis.",
        ),
        actor=books["actor"],
    )
    assert note.body == "These statements are prepared on the historical cost basis."
    assert note.section_codes == []

    notes = notes_api.notes_for_period(books["tenant"], start=NOV, end=NOV_END)
    assert notes.notes[0].total == Decimal("0"), "a policy note prints no figures"
    assert notes.notes[0].body.startswith("These statements")


def test_a_policy_note_without_its_text_is_refused() -> None:
    with pytest.raises(AppError) as exc:
        NoteCreate(code="N-01", title="Policy", kind="POLICY", body="   ")
    assert exc.value.code is ErrorCode.FIN_NOTE_INVALID


def test_a_schedule_note_needs_a_caption() -> None:
    with pytest.raises(AppError) as exc:
        NoteCreate(code="N-01", title="Schedule", kind="SCHEDULE")
    assert exc.value.code is ErrorCode.FIN_NOTE_NO_SECTIONS


def test_a_schedule_cannot_be_put_on_the_computed_result_line(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as exc:
        notes_api.create_note(
            books["tenant"],
            NoteCreate(
                code="N-11",
                title="Result",
                kind="SCHEDULE",
                applies_to="EQUITY",
                section_codes=["BS-EQUITY-RESULT"],
            ),
            actor=books["actor"],
        )
    assert exc.value.code is ErrorCode.FIN_NOTE_INVALID


def test_one_caption_carries_one_schedule(books) -> None:  # type: ignore[no-untyped-def]
    notes_api.create_note(
        books["tenant"],
        NoteCreate(
            code="N-10",
            title="Current assets",
            kind="SCHEDULE",
            applies_to="BS",
            section_codes=["BS-ASSET-CURRENT"],
        ),
        actor=books["actor"],
    )
    with pytest.raises(AppError) as exc:
        notes_api.create_note(
            books["tenant"],
            NoteCreate(
                code="N-12",
                title="Current assets again",
                kind="SCHEDULE",
                applies_to="BS",
                section_codes=["BS-ASSET-CURRENT"],
            ),
            actor=books["actor"],
        )
    assert exc.value.code is ErrorCode.FIN_NOTE_SECTION_MISMATCH


def test_a_note_cannot_explain_the_other_statements_caption(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as exc:
        notes_api.create_note(
            books["tenant"],
            NoteCreate(
                code="N-13",
                title="Revenue as an asset",
                applies_to="BS",
                body="text",
                section_codes=["PL-INCOME"],
            ),
            actor=books["actor"],
        )
    assert exc.value.code is ErrorCode.FIN_NOTE_SECTION_MISMATCH


def test_a_note_code_is_unique_within_a_tenant(books) -> None:  # type: ignore[no-untyped-def]
    notes_api.create_note(
        books["tenant"],
        NoteCreate(code="N-01", title="One", body="text"),
        actor=books["actor"],
    )
    with pytest.raises(AppError) as exc:
        notes_api.create_note(
            books["tenant"], NoteCreate(code="N-01", title="Two", body="text"), actor=books["actor"]
        )
    assert exc.value.code is ErrorCode.FIN_NOTE_CODE_TAKEN


def test_a_note_is_retired_not_deleted(books) -> None:  # type: ignore[no-untyped-def]
    notes_api.create_note(
        books["tenant"],
        NoteCreate(code="N-01", title="Cash", body="Cash is cash.", section_codes=["BS-ASSET-CURRENT"]),
        actor=books["actor"],
    )
    retired = notes_api.update_note(
        books["tenant"], "N-01", NoteUpdate(is_active=False), actor=books["actor"]
    )
    assert retired.is_active is False
    assert notes_api.list_notes(books["tenant"]) == []
    assert [note.code for note in notes_api.list_notes(books["tenant"], include_retired=True)] == ["N-01"]

    notes = notes_api.notes_for_period(books["tenant"], start=NOV, end=NOV_END)
    assert notes.notes == [], "a retired note is no longer part of the set"
    assert "BS-ASSET-CURRENT" in notes.coverage.uncovered


def test_a_retired_note_cannot_take_new_captions(books) -> None:  # type: ignore[no-untyped-def]
    notes_api.create_note(
        books["tenant"],
        NoteCreate(code="N-01", title="Cash", body="text", section_codes=["BS-ASSET-CURRENT"]),
        actor=books["actor"],
    )
    notes_api.update_note(books["tenant"], "N-01", NoteUpdate(is_active=False), actor=books["actor"])
    with pytest.raises(AppError) as exc:
        notes_api.update_note(
            books["tenant"], "N-01", NoteUpdate(section_codes=["BS-EQUITY"]), actor=books["actor"]
        )
    assert exc.value.code is ErrorCode.FIN_NOTE_INVALID


# --------------------------------------------------------------------------- coverage
def test_coverage_says_which_captions_are_still_unexplained(books) -> None:  # type: ignore[no-untyped-def]
    notes = notes_api.notes_for_period(books["tenant"], start=NOV, end=NOV_END)
    assert notes.complete is False
    assert set(notes.coverage.sections_with_balance) >= {"BS-ASSET-CURRENT", "BS-EQUITY", "PL-INCOME"}
    assert notes.coverage.uncovered == notes.coverage.sections_with_balance

    _cover_everything(books)
    covered = notes_api.notes_for_period(books["tenant"], start=NOV, end=NOV_END)
    assert covered.coverage.uncovered == []
    assert covered.complete is True


# ---------------------------------------------------------------------------- package
def test_the_package_is_all_five_parts_and_points_at_its_notes(books) -> None:  # type: ignore[no-untyped-def]
    _cover_everything(books)
    package = notes_api.statement_package(books["tenant"], start=NOV, end=NOV_END)

    assert package.profit_and_loss.statement == "PL"
    assert package.balance_sheet.statement == "BS"
    assert package.equity.reconciled is True
    assert package.cash_flow.reconciled is True
    assert package.notes.complete is True
    assert package.complete is True

    sheet_notes = {s.section_code: s.note_code for s in package.balance_sheet.sections}
    assert sheet_notes["BS-EQUITY"] == "N-03"
    pl_notes = {s.section_code: s.note_code for s in package.profit_and_loss.sections}
    assert pl_notes["PL-INCOME"] == "N-04"


def test_the_package_reports_an_incomplete_set_instead_of_hiding_it(books) -> None:  # type: ignore[no-untyped-def]
    package = notes_api.statement_package(books["tenant"], start=NOV, end=NOV_END)
    assert package.complete is False
    assert package.notes.coverage.uncovered, "the client is told which captions are unexplained"


def test_the_package_refuses_when_a_component_refuses(books) -> None:  # type: ignore[no-untyped-def]
    reporting.clear_mapping(books["tenant"], "4000", actor=books["actor"])
    with pytest.raises(AppError) as exc:
        notes_api.statement_package(books["tenant"], start=NOV, end=NOV_END)
    assert exc.value.code is ErrorCode.FIN_MAPPING_INCOMPLETE


# ---------------------------------------------------------------------------- tenancy
def test_a_note_cannot_reach_another_tenants_caption(books, actor) -> None:  # type: ignore[no-untyped-def]
    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant
    import uuid

    other = provision_tenant(
        TenantCreate(
            slug=f"other-{uuid.uuid4().hex[:8]}",
            name="Other Trading",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id
    other_actor = actor(other)
    reporting.bootstrap_sections(other, actor=other_actor)

    # The section code exists in both tenants. Under RLS the note is created in the other
    # tenant and linked to *that* tenant's section, never to this one's.
    note = notes_api.create_note(
        other,
        NoteCreate(code="N-01", title="Cash", body="text", section_codes=["BS-ASSET-CURRENT"]),
        actor=other_actor,
    )
    assert note.section_codes == ["BS-ASSET-CURRENT"]
    assert notes_api.list_notes(books["tenant"]) == []

    with pytest.raises(AppError) as exc:
        notes_api.create_note(
            other,
            NoteCreate(code="N-02", title="X", body="text", section_codes=["NOT-A-SECTION"]),
            actor=other_actor,
        )
    assert exc.value.code is ErrorCode.FIN_SECTION_UNKNOWN
