"""The approval gate's arithmetic and vocabulary, without a database (epic E07).

The database tests prove maker != checker is enforced; these prove the *decision* the gate makes
before any SQL runs — which policy applies, whether the amount crosses it, and what a caller is told
when the approval that exists does not cover the action in front of them.

The service is fed a stand-in session: it reads a *list* of policy candidates from `session.scalars(...)`,
falls back to `session.scalar(...)` only for the tenant's region when a policy exists to date, and takes
`.first()` of the latest request — a known order, so the fake is honest about what it stands in for and
nothing else. Since E39 the fake also counts the calendar read, because *not* making it is the point of
the fast path (ADR-0048).
"""

from __future__ import annotations

import datetime
import re
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.platform.approval import service
from app.platform.approval.models import ApprovalPolicy, ApprovalRequest
from app.platform.approval.schemas import ActionKind, RequestStatus
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import HUMAN_ONLY, Permission

SQL = Path(__file__).resolve().parents[2] / "sql" / "95_platform_approval.sql"
TENANT = uuid.UUID("0192f0aa-0000-7000-8000-00000000000a")
SUBJECT = uuid.UUID("0192f0cc-0000-7000-8000-0000000000a1")
TODAY = datetime.date(2026, 11, 15)


class _One:
    """A queued answer: iterable (a list of policy candidates) and `.first()`-able (the latest request)."""

    def __init__(self, value: Any) -> None:
        self._value = value

    def first(self) -> Any:
        return self._value

    def __iter__(self) -> Any:
        return iter([] if self._value is None else [self._value])


class _FakeSession:
    """Returns the queued answers in call order: policies first, then the latest request."""

    def __init__(self, *answers: Any) -> None:
        self._answers = list(answers)
        self.calls = 0
        self.calendar_calls = 0

    def scalars(self, *_args: Any, **_kwargs: Any) -> _One:
        self.calls += 1
        return _One(self._answers.pop(0))

    def scalar(self, *_args: Any, **_kwargs: Any) -> Any:
        """`tenant_region` reads `platform.tenant` this way — counted, because it must be skipped."""
        self.calendar_calls += 1
        return "bd-dhaka-1"


def _policy(
    threshold: str = "50000", *, currency: str = "BDT", effective_from: datetime.date = TODAY
) -> ApprovalPolicy:
    return ApprovalPolicy(
        id=uuid.uuid4(),
        tenant_id=TENANT,
        action_kind=ActionKind.AP_PAYMENT.value,
        threshold_amount=Decimal(threshold),
        currency=currency,
        approver_permission=Permission.APPROVAL_DECIDE.value,
        requires_second_human=True,
        effective_from=effective_from,
        is_active=True,
        version=1,
    )


def _request(status: str = RequestStatus.APPROVED.value, amount: str = "60000") -> ApprovalRequest:
    return ApprovalRequest(
        id=uuid.uuid4(),
        tenant_id=TENANT,
        action_kind=ActionKind.AP_PAYMENT.value,
        subject_table="fin.ap_document",
        subject_id=SUBJECT,
        amount=Decimal(amount),
        currency="BDT",
        requested_by=uuid.uuid4(),
        status=status,
        version=1,
    )


# ------------------------------------------------------------------ vocabulary drift
def test_the_action_kinds_match_the_database_constraint() -> None:
    text = SQL.read_text()
    declared = re.search(r"action_kind IN \(([^)]+)\)", text)
    assert declared is not None
    in_sql = set(re.findall(r"'([A-Z_]+)'", declared.group(1)))
    assert in_sql == {kind.value for kind in ActionKind}


def test_every_action_kind_names_the_table_its_subject_lives_in() -> None:
    declared = re.search(r"subject_table IN \(([^)]+)\)", SQL.read_text())
    assert declared is not None
    in_sql = set(re.findall(r"'([a-z_.]+)'", declared.group(1)))
    assert set(service.SUBJECT_TABLE.values()) <= in_sql
    assert set(service.SUBJECT_TABLE) == {kind.value for kind in ActionKind}


def test_the_approval_permissions_are_human_only_where_they_must_be() -> None:
    """A threshold a machine could satisfy is not a control (ADR-0008)."""
    assert Permission.APPROVAL_DECIDE in HUMAN_ONLY
    assert Permission.APPROVAL_MANAGE in HUMAN_ONLY
    assert Permission.APPROVAL_REQUEST not in HUMAN_ONLY
    assert Permission.APPROVAL_READ not in HUMAN_ONLY


def test_requests_have_exactly_four_states_and_one_of_them_is_open() -> None:
    text = SQL.read_text()
    declared = re.search(r"status IN \(([^)]+)\)", text)
    assert declared is not None
    in_sql = set(re.findall(r"'([A-Z]+)'", declared.group(1)))
    assert in_sql == {state.value for state in RequestStatus}
    assert len([s for s in RequestStatus]) == 4
    assert [s for s in RequestStatus if s.value == "REQUESTED"] == [RequestStatus.REQUESTED]


# ------------------------------------------------------------------ the gate
def test_no_policy_means_no_change() -> None:
    """The default of the whole epic: an existing tenant behaves exactly as it did."""
    session = _FakeSession(None)
    assert (
        service.require_approval(
            session,
            tenant_id=TENANT,
            action_kind=ActionKind.AP_PAYMENT.value,
            subject_id=SUBJECT,
            amount=Decimal("999999"),
            currency="BDT",
            on_date=TODAY,
        )
        is None
    )
    assert session.calls == 1  # the request was never even looked for


def test_below_the_threshold_no_approval_is_needed() -> None:
    session = _FakeSession(_policy("50000"))
    assert (
        service.require_approval(
            session,
            tenant_id=TENANT,
            action_kind=ActionKind.AP_PAYMENT.value,
            subject_id=SUBJECT,
            amount=Decimal("49999.9999"),
            currency="BDT",
            on_date=TODAY,
        )
        is None
    )


def test_the_threshold_is_inclusive() -> None:
    """`>=` rather than `>`: a limit of 50,000 that lets 50,000 through is the limit a human meant."""
    session = _FakeSession(_policy("50000"), None)
    with pytest.raises(AppError) as excinfo:
        service.require_approval(
            session,
            tenant_id=TENANT,
            action_kind=ActionKind.AP_PAYMENT.value,
            subject_id=SUBJECT,
            amount=Decimal("50000"),
            currency="BDT",
            on_date=TODAY,
        )
    assert excinfo.value.code is ErrorCode.APPROVAL_REQUIRED


def test_a_currency_the_policy_does_not_cover_is_not_covered() -> None:
    """A policy for BDT says nothing about a USD payment — the lookup is by currency too."""
    session = _FakeSession(None)
    assert (
        service.require_approval(
            session,
            tenant_id=TENANT,
            action_kind=ActionKind.AP_PAYMENT.value,
            subject_id=SUBJECT,
            amount=Decimal("60000"),
            currency="USD",
            on_date=TODAY,
        )
        is None
    )


def test_an_unapproved_request_refuses_the_action_with_its_status() -> None:
    session = _FakeSession(_policy(), _request(RequestStatus.REQUESTED.value))
    with pytest.raises(AppError) as excinfo:
        service.require_approval(
            session,
            tenant_id=TENANT,
            action_kind=ActionKind.AP_PAYMENT.value,
            subject_id=SUBJECT,
            amount=Decimal("60000"),
            currency="BDT",
            on_date=TODAY,
        )
    assert excinfo.value.code is ErrorCode.APPROVAL_NOT_APPROVED
    assert excinfo.value.extra["status"] == "REQUESTED"


def test_a_rejected_request_does_not_authorise_anything() -> None:
    session = _FakeSession(_policy(), _request(RequestStatus.REJECTED.value))
    with pytest.raises(AppError) as excinfo:
        service.require_approval(
            session,
            tenant_id=TENANT,
            action_kind=ActionKind.AP_PAYMENT.value,
            subject_id=SUBJECT,
            amount=Decimal("60000"),
            currency="BDT",
            on_date=TODAY,
        )
    assert excinfo.value.code is ErrorCode.APPROVAL_NOT_APPROVED


def test_an_approval_for_a_smaller_amount_does_not_cover_a_grown_action() -> None:
    """The bug this catches: approve 60,000, edit the bill to 90,000, pay."""
    session = _FakeSession(_policy(), _request(amount="60000"))
    with pytest.raises(AppError) as excinfo:
        service.require_approval(
            session,
            tenant_id=TENANT,
            action_kind=ActionKind.AP_PAYMENT.value,
            subject_id=SUBJECT,
            amount=Decimal("90000"),
            currency="BDT",
            on_date=TODAY,
        )
    assert excinfo.value.code is ErrorCode.APPROVAL_AMOUNT_CHANGED
    assert excinfo.value.extra["approved_amount"] == "60000"


def test_an_approval_for_the_same_amount_lets_the_action_through() -> None:
    approved = _request(amount="60000")
    session = _FakeSession(_policy(), approved)
    result = service.require_approval(
        session,
        tenant_id=TENANT,
        action_kind=ActionKind.AP_PAYMENT.value,
        subject_id=SUBJECT,
        amount=Decimal("60000"),
        currency="BDT",
        on_date=TODAY,
    )
    assert result is approved


def test_the_refusal_quotes_both_the_amount_and_the_threshold() -> None:
    """A caller has to be able to explain the refusal without reading the policy table."""
    session = _FakeSession(_policy("50000"), None)
    with pytest.raises(AppError) as excinfo:
        service.require_approval(
            session,
            tenant_id=TENANT,
            action_kind=ActionKind.AP_PAYMENT.value,
            subject_id=SUBJECT,
            amount=Decimal("60000"),
            currency="BDT",
            on_date=TODAY,
        )
    extra = excinfo.value.extra
    assert extra["threshold_amount"] == "50000"
    assert extra["amount"] == "60000"
    assert extra["subject_id"] == str(SUBJECT)


# ------------------------------------------------------------------ policy evaluation shape
def test_requires_approval_returns_the_policy_that_governs() -> None:
    policy = _policy("100")
    session = _FakeSession(policy)
    found = service.requires_approval(
        session,
        tenant_id=TENANT,
        action_kind=ActionKind.AP_PAYMENT.value,
        amount=Decimal("100"),
        currency="BDT",
        on_date=TODAY,
    )
    assert found is policy


def test_policy_selection_is_effective_dated_on_the_given_day() -> None:
    """A policy declared for next month must not apply today — the query carries the date."""
    session = _FakeSession(None)
    assert (
        service.policy_for(
            session,
            TENANT,
            ActionKind.AP_PAYMENT.value,
            "BDT",
            datetime.date(2026, 10, 31),
        )
        is None
    )


def test_zero_threshold_governs_every_amount_including_zero() -> None:
    """How a tenant says "every close needs a second pair of eyes" (see `close_period`)."""
    session = _FakeSession(_policy("0"), None)
    with pytest.raises(AppError) as excinfo:
        service.require_approval(
            session,
            tenant_id=TENANT,
            action_kind=ActionKind.PERIOD_CLOSE.value,
            subject_id=SUBJECT,
            amount=Decimal("0"),
            currency="BDT",
            on_date=TODAY,
        )
    assert excinfo.value.code is ErrorCode.APPROVAL_REQUIRED


def test_the_nine_approval_codes_are_distinct_and_prefixed() -> None:
    codes = [c for c in ErrorCode if c.value.startswith("APPROVAL-")]
    assert len(codes) >= 9
    assert len({c.value for c in codes}) == len(codes)
    for code in codes:
        assert code.value.startswith("APPROVAL-")


def test_a_rejection_requires_a_reason_in_the_database() -> None:
    assert "approval_request_reason_chk" in SQL.read_text()
    assert "length(btrim(decision_reason)) > 0" in SQL.read_text()


def test_an_open_request_is_unique_per_subject() -> None:
    text = SQL.read_text()
    assert "approval_request_open_uniq" in text
    assert "WHERE status = 'REQUESTED'" in text


def test_nothing_may_be_deleted() -> None:
    """A policy is retired and a request is history: no DELETE grant for either."""
    text = SQL.read_text()
    grants = [
        line.strip()
        for line in text.splitlines()
        if line.strip().upper().startswith("GRANT") and "approval" in line
    ]
    assert grants, "the grant block must exist"
    for grant in grants:
        assert "DELETE" not in grant.upper(), grant


# ------------------------------------------------------------------ E39: the gate pays for the answer
def test_a_tenant_without_a_policy_reads_no_calendar() -> None:
    """The ordinary write path: one query, and the tenant's day is never resolved (ADR-0048).

    Before E39 the gate read the region (one more statement) before it could know there was no policy to date
    against it — and then threw the day away. Every posting in every tenant without a policy paid for it.
    """
    session = _FakeSession(None)
    found = service.requires_approval(
        session,
        tenant_id=TENANT,
        action_kind=ActionKind.JOURNAL_POST.value,
        amount=Decimal("10"),
        currency="BDT",
    )
    assert found is None
    assert session.calls == 1
    assert session.calendar_calls == 0


def test_a_policy_in_force_still_reads_the_tenant_day() -> None:
    """The fast path must not become a skipped answer: with a candidate, the day decides whether it applies."""
    policy = _policy("1")
    session = _FakeSession(policy)
    found = service.requires_approval(
        session,
        tenant_id=TENANT,
        action_kind=ActionKind.AP_PAYMENT.value,
        amount=Decimal("10"),
        currency="BDT",
    )
    assert found is policy
    assert session.calendar_calls == 1


def test_policy_on_picks_the_newest_row_already_in_force() -> None:
    """Effective dating applied in Python, over the rows already read — same rule as the SQL predicate."""
    older = _policy("500", effective_from=datetime.date(2026, 1, 1))
    newer = _policy("900", effective_from=datetime.date(2026, 11, 1))
    future = _policy("100", effective_from=datetime.date(2027, 1, 1))
    assert service.policy_on([future, newer, older], TODAY) is newer
    assert service.policy_on([future], TODAY) is None
    assert service.policy_on([older], datetime.date(2025, 12, 31)) is None
