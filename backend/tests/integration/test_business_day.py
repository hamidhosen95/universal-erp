"""What a date means (epic E20).

`docs/localization/BANGLADESH.md` promises a per-company timezone. Until E20 nothing read it: every default
date in the money path was `datetime.date.today()`, the **server's** date in UTC. A tenant in Dhaka (UTC+6) is
already in tomorrow between 18:00 and 24:00 UTC, so the product dated the tenant's acts a day earlier than the
day the tenant was working in.

That is defect **D-88**, and the proof is a clock rather than an opinion: the server is frozen at
2026-01-31T19:30Z, which is 01:30 on 1 February in Dhaka and 19:30 on 31 January in London. No sleeps and no
real time — `clock.now()` is the single seam.
"""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from app.finance import reporting
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    JournalEntryCreate,
    JournalLineIn,
    MappingSet,
    PeriodCreate,
)
from app.platform import clock
from app.platform.approval import service as approval
from app.platform.approval.schemas import PolicySet
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import HUMAN, Principal
from app.platform.identity.permissions import Permission
from app.platform.tenancy.schemas import TenantCreate
from app.platform.tenancy.service import get_tenant, provision_tenant

pytestmark = pytest.mark.integration

D = Decimal

#: 2026-01-31T19:30Z — 1 February 01:30 in Dhaka, still 31 January in London and in New York.
LATE_JANUARY = datetime.datetime(2026, 1, 31, 19, 30, tzinfo=datetime.UTC)
JANUARY_END = datetime.date(2026, 1, 31)
FEBRUARY_START = datetime.date(2026, 2, 1)

BANK, REVENUE, RETAINED = "1010", "4000", "3100"


@pytest.fixture
def frozen(monkeypatch):  # type: ignore[no-untyped-def]
    """Freeze the one clock the product asks the time from."""

    def at(instant: datetime.datetime) -> None:
        monkeypatch.setattr(clock, "now", lambda: instant)

    at(LATE_JANUARY)
    return at


def _tenant_in(region: str) -> uuid.UUID:
    return provision_tenant(
        TenantCreate(
            slug=f"zone-{uuid.uuid4().hex[:8]}",
            name="Zone Trading",
            region=region,
            created_by=uuid.uuid4(),
        )
    ).id


def _principal(tenant_id: uuid.UUID) -> Principal:
    return Principal(
        tenant_id=tenant_id,
        user_id=uuid.uuid4(),
        email="zone@example.test",
        actor_type=HUMAN,
        permissions=frozenset(Permission),
    )


def _chart(tenant_id: uuid.UUID) -> Principal:
    """The smallest book that can trade and be reported on: accounts, two periods, mappings."""
    me = _principal(tenant_id)
    for code, name, kind, cash in (
        (BANK, "Bank", "ASSET", True),
        (REVENUE, "Sales", "INCOME", False),
        (RETAINED, "Retained earnings", "EQUITY", False),
    ):
        fin.create_account(
            tenant_id, AccountCreate(code=code, name=name, account_type=kind, is_cash=cash), actor=me
        )
    fin.create_period(
        tenant_id,
        PeriodCreate(code="2026-01", starts_on=datetime.date(2026, 1, 1), ends_on=JANUARY_END),
        actor=me,
    )
    fin.create_period(
        tenant_id,
        PeriodCreate(code="2026-02", starts_on=FEBRUARY_START, ends_on=datetime.date(2026, 2, 28)),
        actor=me,
    )
    reporting.bootstrap_sections(tenant_id, actor=me)
    for account_code, section_code in (
        (BANK, "BS-ASSET-CURRENT"),
        (RETAINED, "BS-EQUITY-RETAINED"),
        (REVENUE, "PL-INCOME"),
    ):
        reporting.set_mapping(
            tenant_id, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )
    return me


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    """A Dhaka tenant with January and February open, and the principal that set it up."""
    me = actor(tenant)
    for code, name, kind, cash in (
        (BANK, "Bank", "ASSET", True),
        (REVENUE, "Sales", "INCOME", False),
        (RETAINED, "Retained earnings", "EQUITY", False),
    ):
        fin.create_account(
            tenant, AccountCreate(code=code, name=name, account_type=kind, is_cash=cash), actor=me
        )
    january = fin.create_period(
        tenant,
        PeriodCreate(code="2026-01", starts_on=datetime.date(2026, 1, 1), ends_on=JANUARY_END),
        actor=me,
    )
    february = fin.create_period(
        tenant,
        PeriodCreate(code="2026-02", starts_on=FEBRUARY_START, ends_on=datetime.date(2026, 2, 28)),
        actor=me,
    )
    reporting.bootstrap_sections(tenant, actor=me)
    for account_code, section_code in (
        (BANK, "BS-ASSET-CURRENT"),
        (RETAINED, "BS-EQUITY-RETAINED"),
        (REVENUE, "PL-INCOME"),
    ):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=me
        )
    return {"tenant": tenant, "actor": me, "january": january, "february": february}


def _post(books, on: datetime.date, amount: str, description: str):  # type: ignore[no-untyped-def]
    return fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=on,
            currency="BDT",
            description=description,
            lines=[
                JournalLineIn(account_code=BANK, debit=D(amount)),
                JournalLineIn(account_code=REVENUE, credit=D(amount)),
            ],
        ),
        actor=books["actor"],
    )


# ------------------------------------------------------------------ AC1: whose day is it
def test_the_tenant_s_day_is_its_region_s_day_not_the_server_s(frozen, app_settings) -> None:  # type: ignore[no-untyped-def]
    """The same instant is two different days either side of UTC+6 — and the mirror image west of UTC."""
    assert app_settings is not None
    dhaka = _tenant_in("bd-dhaka-1")
    london = _tenant_in("gb-london-1")

    with tenant_session(dhaka) as session:
        assert clock.tenant_business_date(session, dhaka) == FEBRUARY_START
    with tenant_session(london) as session:
        assert clock.tenant_business_date(session, london) == JANUARY_END

    # West of UTC the error runs the other way: at 02:00Z on 1 February New York has not got there yet.
    frozen(datetime.datetime(2026, 2, 1, 2, 0, tzinfo=datetime.UTC))
    new_york = _tenant_in("us-east-1")
    with tenant_session(dhaka) as session:
        assert clock.tenant_business_date(session, dhaka) == FEBRUARY_START
    with tenant_session(new_york) as session:
        assert clock.tenant_business_date(session, new_york) == JANUARY_END


def test_the_zone_the_dates_mean_is_visible_on_the_tenant(frozen, app_settings) -> None:  # type: ignore[no-untyped-def]
    assert app_settings is not None
    assert get_tenant(_tenant_in("bd-dhaka-1")).timezone == "Asia/Dhaka"
    assert get_tenant(_tenant_in("us-east-1")).timezone == "America/New_York"


def test_a_region_with_no_known_zone_cannot_become_a_tenant(frozen, app_settings) -> None:  # type: ignore[no-untyped-def]
    """Fail closed: a tenant whose day cannot be computed would date every act wrongly, silently."""
    assert app_settings is not None
    with pytest.raises(AppError) as raised:
        _tenant_in("xx-nowhere-9")
    assert raised.value.code is ErrorCode.TENANT_REGION_UNKNOWN
    assert raised.value.status == 422
    assert "xx-nowhere-9" in raised.value.detail
    assert "bd-dhaka-1" in raised.value.detail, "the refusal names the regions the product knows"


# ------------------------------------------------------------------ AC2: the reversal's date
def test_a_reversal_with_no_date_is_dated_to_the_tenant_s_day(books, frozen) -> None:  # type: ignore[no-untyped-def]
    """D-88's money consequence, without the lock in the way.

    At 19:30Z on 31 January a Dhaka tenant is working on 1 February. Before E20 the reversal was dated
    31 January — the month the tenant had already reported on — and February's own period went unused.
    """
    first = _post(books, JANUARY_END, "100", "the last sale of January")
    second = _post(books, JANUARY_END, "40", "a second sale, to be dated by its caller")

    reversal = fin.reverse_entry(
        books["tenant"], first.id, reason="wrong customer on the last day", actor=books["actor"]
    )
    assert reversal.entry_date == FEBRUARY_START, "the tenant's day, not the server's"
    assert reversal.period_id == books["february"].id
    assert first.period_id == books["january"].id

    # An explicit date is never reinterpreted — the caller's calendar wins.
    explicit = fin.reverse_entry(
        books["tenant"],
        second.id,
        reason="dated by the caller",
        actor=books["actor"],
        reversal_date=JANUARY_END,
    )
    assert explicit.entry_date == JANUARY_END
    assert explicit.period_id == books["january"].id


def test_a_closed_month_s_entry_reversed_with_no_date_is_recorded_on_the_tenant_s_day(books, frozen) -> None:  # type: ignore[no-untyped-def]
    """E20 and E21 compose, and this is the case that proves it.

    E20 found **D-89** here: at 19:30Z on 31 January a Dhaka tenant's reversal was dated 31 January, inside
    the month just closed — and even an explicit February date could not record the mark, because the mark is
    an update into the locked month. E20 pinned that as a limitation. **E21 fixed it**: the lock now admits the
    metadata transition, so the tenant's own day dates the reversal and the closed month keeps its figures.
    """
    entry = _post(books, JANUARY_END, "100", "January, now locked")
    reporting.run_close(books["tenant"], books["january"].id, actor=books["actor"])

    reversal = fin.reverse_entry(
        books["tenant"], entry.id, reason="wrong customer, next morning", actor=books["actor"]
    )
    assert reversal.entry_date == FEBRUARY_START, "the tenant's day, not the server's"
    assert reversal.period_id == books["february"].id

    marked = fin.get_entry(books["tenant"], entry.id)
    assert marked.status == "REVERSED"
    assert marked.reversed_by_id == reversal.id
    balance = fin.trial_balance(books["tenant"], datetime.date(2026, 2, 28))
    assert balance.total_debit == balance.total_credit
    assert all(row.balance == D("0") for row in balance.rows), "the pair nets to nothing over both months"


# ------------------------------------------------------------------ AC3: reports
def test_a_report_asked_for_today_is_about_the_tenant_s_today(books, frozen) -> None:  # type: ignore[no-untyped-def]
    """A default invisible in the answer is a default the reader cannot check — so the answer carries it."""
    _post(books, JANUARY_END, "250", "January's last sale")

    sheet = reporting.balance_sheet(books["tenant"])
    assert sheet.as_of == FEBRUARY_START
    assert sheet.net_result == D("250"), "the January trade is still on the sheet"

    balance = fin.trial_balance(books["tenant"])
    assert balance.as_of == FEBRUARY_START

    # An explicit date is never reinterpreted — including one in the past.
    assert reporting.balance_sheet(books["tenant"], as_of=JANUARY_END).as_of == JANUARY_END
    assert fin.trial_balance(books["tenant"], JANUARY_END).as_of == JANUARY_END


def test_the_same_instant_is_a_different_reporting_day_for_each_tenant(frozen, app_settings) -> None:  # type: ignore[no-untyped-def]
    """Two tenants, one instant, two business days — which is why the fix cannot be 'add six hours'."""
    assert app_settings is not None
    dhaka = _tenant_in("bd-dhaka-1")
    london = _tenant_in("gb-london-1")
    _chart(dhaka)
    _chart(london)

    assert reporting.balance_sheet(dhaka).as_of == FEBRUARY_START
    assert reporting.balance_sheet(london).as_of == JANUARY_END
    assert fin.trial_balance(dhaka).as_of == FEBRUARY_START
    assert fin.trial_balance(london).as_of == JANUARY_END


# ------------------------------------------------------------------ AC4: effective dating
def test_an_approval_policy_in_force_today_is_judged_on_the_tenant_s_today(books, actor, frozen) -> None:  # type: ignore[no-untyped-def]
    """Effective dating is how the approval kernel picks the rule (ADR-0007): judging it on the server's day
    flips the authority matrix a day late — or a day early, west of UTC."""
    policy = PolicySet(
        action_kind="JOURNAL_POST",
        threshold_amount=D("1000"),
        currency="BDT",
        approver_permission=Permission.ENTRY_POST.value,
        effective_from=FEBRUARY_START,
    )
    approval.set_policy(books["tenant"], policy, actor=books["actor"])

    dhaka_gate = approval.gate(
        books["tenant"],
        action_kind="JOURNAL_POST",
        subject_id=uuid.uuid4(),
        amount=D("5000"),
        currency="BDT",
    )
    assert dhaka_gate.approval_required is True, "1 February in Dhaka: the policy is in force"

    explicit = approval.gate(
        books["tenant"],
        action_kind="JOURNAL_POST",
        subject_id=uuid.uuid4(),
        amount=D("5000"),
        currency="BDT",
        on_date=JANUARY_END,
    )
    assert explicit.approval_required is False, "the caller's date still wins"


def test_the_grir_cutoff_is_the_tenant_s_day(books, frozen) -> None:  # type: ignore[no-untyped-def]
    """The accrual cut-off decides which receipts are accrued — an accounting boundary, not a timestamp."""
    from app.procurement import grir

    assert grir.cutoff_for(books["tenant"]) == FEBRUARY_START
    assert grir.cutoff_for(books["tenant"], JANUARY_END) == JANUARY_END


# ------------------------------------------------------------------ AC5: instants stay instants
def test_the_timestamps_stay_utc(books) -> None:  # type: ignore[no-untyped-def]
    """E20-4: a business day is a calendar concept; an instant is not. The ledger keeps instants in UTC."""
    entry = _post(books, FEBRUARY_START, "10", "posted just after the tenant's midnight")
    assert entry.posted_at is not None
    assert entry.posted_at.utcoffset() == datetime.timedelta(0), "posted_at is an instant, recorded in UTC"
    assert entry.entry_date == FEBRUARY_START
    # The business day is derived from the same instant, and it is the Dhaka day, not the UTC one.
    assert entry.posted_at.astimezone(ZoneInfo("Asia/Dhaka")).date() == clock.business_date("Asia/Dhaka")
