"""Maker-checker on a live PostgreSQL (epic E07).

The properties a reviewer would ask about, each of which is a way an approval control fails:

* with **no policy**, nothing changes — the regression that decides whether this epic is safe to
  merge (the default is data, not code);
* above the threshold, the action is refused with `APPROVAL-REQUIRED` and a reason a caller can act
  on;
* a second human approves, and the same action then succeeds;
* the **database**, not the service, refuses a self-approval — proved by doing it with the service
  absent (`_raw_update`);
* a decision is final: the second approve is refused, and a rejection leaves the bill untouched;
* an approval is about an amount that was true when it was asked for: a bill that grows afterwards
  needs a new approval;
* the checker must hold the permission the policy names, and no decision can be recorded by nobody
  or in somebody else's name;
* an AI identity cannot decide, at the service and in the database.

The subtle one, recorded in the review as a divergence from the gate: **the requester may execute an
approved action**. The alternative — only the checker may pay — would make one person both approve
and pay, which is less segregation, not more.
"""

from __future__ import annotations

import contextlib
import datetime
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.finance import ap
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    ApAllocationCreate,
    ApDocumentCreate,
    ArLineIn,
    JournalEntryCreate,
    JournalLineIn,
    PartyCreate,
    PeriodCreate,
)
from app.platform.approval import service as approval
from app.platform.approval.schemas import (
    ActionKind,
    PolicySet,
    RequestCreate,
    RequestStatus,
)
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import HUMAN, Principal
from app.platform.identity.service import create_user
from tests.conftest import TENANT_ID  # noqa: F401  (kept for parity with the other suites)

pytestmark = pytest.mark.integration

D = Decimal
NOV = datetime.date(2026, 11, 1)
NOV_END = datetime.date(2026, 11, 30)


@pytest.fixture
def books(tenant, actor):  # type: ignore[no-untyped-def]
    """A tenant with a chart, one open period, a supplier and a real maker/checker pair.

    The makers are real `platform.app_user` rows, not a synthetic principal: an approval names a
    person, and a foreign key that says so is worth more than a UUID from a test fixture.
    """
    me = actor(tenant)
    for code, name, kind, cash in (
        ("1010", "Bank", "ASSET", True),
        ("2000", "Trade payables", "LIABILITY", False),
        ("5000", "Expenses", "EXPENSE", False),
        ("5100", "Rent", "EXPENSE", False),
    ):
        fin.create_account(
            tenant, AccountCreate(code=code, name=name, account_type=kind, is_cash=cash), actor=me
        )
    fin.create_period(tenant, PeriodCreate(code="2026-11", starts_on=NOV, ends_on=NOV_END), actor=me)
    ap.ar.create_party(
        tenant,
        PartyCreate(code="SUPP-1", name="Acme Supplier", party_type="SUPPLIER", payment_terms_days=30),
        actor=me,
    )
    ap.set_control(tenant, account_code="2000", actor=me)

    maker_row, _ = create_user(
        tenant_id=tenant,
        email="maker@acme.test",
        display_name="Maker",
        actor_type="HUMAN",
        role_codes=["OWNER"],
        password="maker-password-value",
        actor=None,
    )
    checker_row, _ = create_user(
        tenant_id=tenant,
        email="checker@acme.test",
        display_name="Checker",
        actor_type="HUMAN",
        role_codes=["OWNER"],
        password="checker-password-value",
        actor=None,
    )
    clerk_row, _ = create_user(
        tenant_id=tenant,
        email="clerk@acme.test",
        display_name="Clerk",
        actor_type="HUMAN",
        role_codes=["MEMBER"],
        password="clerk-password-value",
        actor=None,
    )

    def _principal(
        user_id: uuid.UUID, email: str, roles: tuple[str, ...], perms: frozenset[str]
    ) -> Principal:
        return Principal(
            tenant_id=tenant,
            user_id=user_id,
            email=email,
            roles=roles,
            permissions=perms,
            actor_type=HUMAN,
        )

    return {
        "tenant": tenant,
        "actor": me,
        "maker": _principal(maker_row.id, "maker@acme.test", ("OWNER",), frozenset(Permission)),
        "checker": _principal(checker_row.id, "checker@acme.test", ("OWNER",), frozenset(Permission)),
        "clerk": _principal(
            clerk_row.id,
            "clerk@acme.test",
            ("MEMBER",),
            frozenset({Permission.APPROVAL_READ, Permission.APPROVAL_DECIDE}),
        ),
    }


def _bill(books, **overrides):  # type: ignore[no-untyped-def]
    payload: dict[str, object] = {
        "document_no": f"BILL-{uuid.uuid4().hex[:6]}",
        "party_code": "SUPP-1",
        "document_date": datetime.date(2026, 11, 5),
        "supplier_reference": f"SUP-{uuid.uuid4().hex[:8]}",
        "lines": [ArLineIn(account_code="5000", amount=D("60000"))],
    }
    payload.update(overrides)
    return ap.create_document(
        books["tenant"],
        ApDocumentCreate(**payload),
        actor=books["maker"],  # type: ignore[arg-type]
    )


def _pay(books, document_id: uuid.UUID, amount: str = "60000", actor: Any = None):  # type: ignore[no-untyped-def]
    return ap.allocate(
        books["tenant"],
        ApAllocationCreate(
            document_id=document_id,
            kind="PAYMENT",
            amount=D(amount),
            allocated_on=datetime.date(2026, 11, 20),
            bank_account_code="1010",
        ),
        actor=actor or books["maker"],  # type: ignore[arg-type]
    )


def _policy(books, *, threshold: str = "50000", kind: str = "AP_PAYMENT", **overrides: Any) -> Any:  # type: ignore[no-untyped-def]
    payload: dict[str, object] = {
        "action_kind": kind,
        "threshold_amount": D(threshold),
        "currency": "BDT",
        "approver_permission": Permission.APPROVAL_DECIDE.value,
        "effective_from": datetime.date(2026, 11, 1),
    }
    payload.update(overrides)
    return approval.set_policy(
        books["tenant"],
        PolicySet(**payload),
        actor=books["actor"],  # type: ignore[arg-type]
    )


def _ask(
    books, subject_id: uuid.UUID, *, amount: str = "60000", kind: str = "AP_PAYMENT", actor: Any = None
) -> Any:  # type: ignore[no-untyped-def]
    return approval.request(
        books["tenant"],
        RequestCreate(
            action_kind=ActionKind(kind),
            subject_id=subject_id,
            amount=D(amount),
            currency="BDT",
        ),
        actor=actor or books["maker"],  # type: ignore[arg-type]
    )


def _approved_bill(books, *, total: str = "60000") -> uuid.UUID:  # type: ignore[no-untyped-def]
    """A posted bill whose payment has been approved by the checker."""
    document = _bill(books, lines=[ArLineIn(account_code="5000", amount=D(total))])
    ap.post_document(books["tenant"], document.id, actor=books["maker"])
    request = _ask(books, document.id, amount=total)
    approval.approve(books["tenant"], request.id, actor=books["checker"])
    return document.id


# ------------------------------------------------------------------ the default: nothing changes
def test_with_no_policy_a_payment_needs_no_approval(books) -> None:  # type: ignore[no-untyped-def]
    """The regression that decides whether this epic is safe: no row, no change."""
    document = _bill(books)
    ap.post_document(books["tenant"], document.id, actor=books["maker"])
    allocation = _pay(books, document.id)
    assert allocation.kind == "PAYMENT"
    assert approval.list_requests(books["tenant"]) == []


# ------------------------------------------------------------------ the gate
def test_above_the_threshold_the_payment_is_refused_with_a_reason(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    document = _bill(books)
    ap.post_document(books["tenant"], document.id, actor=books["maker"])
    with pytest.raises(AppError) as excinfo:
        _pay(books, document.id)
    assert excinfo.value.code is ErrorCode.APPROVAL_REQUIRED
    assert excinfo.value.extra["threshold_amount"] == "50000.0000"


def test_below_the_threshold_the_payment_still_happens(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books, threshold="70000")
    document = _bill(books)
    ap.post_document(books["tenant"], document.id, actor=books["maker"])
    assert _pay(books, document.id).amount == D("60000")


def test_a_policy_declared_for_the_future_does_not_apply_today(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books, effective_from=datetime.date(2027, 1, 1))
    document = _bill(books)
    ap.post_document(books["tenant"], document.id, actor=books["maker"])
    assert _pay(books, document.id).amount == D("60000")


def test_a_second_human_approves_and_the_payment_then_succeeds(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    document = _bill(books)
    ap.post_document(books["tenant"], document.id, actor=books["maker"])
    request = _ask(books, document.id)
    assert request.status == "REQUESTED"
    decided = approval.approve(books["tenant"], request.id, actor=books["checker"])
    assert decided.status == "APPROVED"
    allocation = _pay(books, document.id)
    assert allocation.amount == D("60000")


def test_the_requester_may_execute_what_a_checker_approved(books) -> None:  # type: ignore[no-untyped-def]
    """Divergence from the gate, recorded in the review: the alternative is worse segregation.

    Making the checker the only person who may pay would give one human both halves of the control.
    """
    _policy(books)
    document_id = _approved_bill(books)
    assert _pay(books, document_id, actor=books["maker"]).amount == D("60000")


def test_the_checker_may_also_execute_it(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    document_id = _approved_bill(books)
    assert _pay(books, document_id, actor=books["checker"]).amount == D("60000")


def test_an_approval_for_one_bill_does_not_authorise_another(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    first = _bill(books)
    second = _bill(books)
    ap.post_document(books["tenant"], first.id, actor=books["maker"])
    ap.post_document(books["tenant"], second.id, actor=books["maker"])
    request = _ask(books, first.id)
    approval.approve(books["tenant"], request.id, actor=books["checker"])
    assert _pay(books, first.id).amount == D("60000")
    with pytest.raises(AppError) as excinfo:
        _pay(books, second.id)
    assert excinfo.value.code is ErrorCode.APPROVAL_REQUIRED


# ------------------------------------------------------------------ decisions are final
def test_a_self_approval_is_refused_by_the_service(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    document = _bill(books)
    ap.post_document(books["tenant"], document.id, actor=books["maker"])
    request = _ask(books, document.id)
    with pytest.raises(AppError) as excinfo:
        approval.approve(books["tenant"], request.id, actor=books["maker"])
    assert excinfo.value.code is ErrorCode.APPROVAL_SELF_DENIED


def test_a_second_decision_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    document = _bill(books)
    ap.post_document(books["tenant"], document.id, actor=books["maker"])
    request = _ask(books, document.id)
    approval.approve(books["tenant"], request.id, actor=books["checker"])
    with pytest.raises(AppError) as excinfo:
        approval.reject(books["tenant"], request.id, reason="changed my mind", actor=books["checker"])
    assert excinfo.value.code is ErrorCode.APPROVAL_DECIDED


def test_a_rejection_leaves_the_bill_unpaid_and_unmoved(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    document = _bill(books)
    ap.post_document(books["tenant"], document.id, actor=books["maker"])
    before = ap.get_document(books["tenant"], document.id).open_amount
    request = _ask(books, document.id)
    rejected = approval.reject(
        books["tenant"], request.id, reason="no purchase order", actor=books["checker"]
    )
    assert rejected.status == "REJECTED"
    assert ap.get_document(books["tenant"], document.id).open_amount == before
    with pytest.raises(AppError) as excinfo:
        _pay(books, document.id)
    assert excinfo.value.code is ErrorCode.APPROVAL_NOT_APPROVED


def test_a_requester_may_withdraw_their_own_request(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    document = _bill(books)
    ap.post_document(books["tenant"], document.id, actor=books["maker"])
    request = _ask(books, document.id)
    cancelled = approval.cancel(books["tenant"], request.id, reason="entered twice", actor=books["maker"])
    assert cancelled.status == "CANCELLED"
    with pytest.raises(AppError) as excinfo:
        _pay(books, document.id)
    assert excinfo.value.code is ErrorCode.APPROVAL_NOT_APPROVED


def test_someone_else_cannot_cancel_your_request(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    request = _ask(books, _bill(books).id)
    with pytest.raises(AppError) as excinfo:
        approval.cancel(books["tenant"], request.id, reason="not mine", actor=books["checker"])
    assert excinfo.value.code is ErrorCode.APPROVAL_SELF_DENIED


def test_a_second_open_request_for_the_same_subject_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    document = _bill(books)
    _ask(books, document.id)
    with pytest.raises(AppError) as excinfo:
        _ask(books, document.id)
    assert excinfo.value.code is ErrorCode.APPROVAL_REQUEST_EXISTS


# ------------------------------------------------------------------ the record is about a fact
def test_a_bill_that_grows_after_approval_needs_a_new_approval(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books, kind="AP_BILL_POST")
    document = _bill(books)
    request = _ask(books, document.id, kind="AP_BILL_POST")
    approval.approve(books["tenant"], request.id, actor=books["checker"])
    ap.update_document(
        books["tenant"],
        document.id,
        ApDocumentCreate(
            document_no=document.document_no,
            party_code="SUPP-1",
            document_date=document.document_date,
            supplier_reference=document.supplier_reference,
            lines=[ArLineIn(account_code="5000", amount=D("90000"))],
        ),
        actor=books["maker"],
    )
    with pytest.raises(AppError) as excinfo:
        ap.post_document(books["tenant"], document.id, actor=books["maker"])
    assert excinfo.value.code is ErrorCode.APPROVAL_AMOUNT_CHANGED


def test_a_request_about_a_subject_that_does_not_exist_is_refused(books) -> None:  # type: ignore[no-untyped-def]
    """A request is about a document that exists, in the tenant asking. No subject, no record."""
    with pytest.raises(AppError) as excinfo:
        _ask(books, uuid.uuid4())
    assert excinfo.value.code is ErrorCode.APPROVAL_SUBJECT_UNKNOWN


# ------------------------------------------------------------------ who may answer
def test_a_checker_without_the_named_permission_cannot_approve(books) -> None:  # type: ignore[no-untyped-def]
    """`platform.approval.decide` is held; the policy asks for something the clerk does not have."""
    _policy(books, approver_permission=Permission.AP_PAY.value)
    document = _bill(books)
    request = _ask(books, document.id)
    with pytest.raises(AppError) as excinfo:
        approval.approve(books["tenant"], request.id, actor=books["clerk"])
    assert excinfo.value.code is ErrorCode.APPROVAL_PERMISSION_MISSING


def test_an_ai_actor_cannot_decide(books) -> None:  # type: ignore[no-untyped-def]
    """The service refuses first; the database refuses the same act in `rls_approval_control`."""
    from app.platform.identity.principal import AI

    _policy(books)
    document = _bill(books)
    request = _ask(books, document.id)
    machine = Principal(
        tenant_id=books["tenant"],
        user_id=books["checker"].user_id,
        email="checker@acme.test",
        roles=("OWNER",),
        permissions=frozenset(Permission) - frozenset({}),
        actor_type=AI,
    )
    with pytest.raises(AppError) as excinfo:
        approval.approve(books["tenant"], request.id, actor=machine)
    assert excinfo.value.code is ErrorCode.APPROVAL_AI_DENIED


def test_a_policy_cannot_name_a_permission_a_machine_may_hold(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AppError) as excinfo:
        _policy(books, approver_permission=Permission.APPROVAL_REQUEST.value)
    assert excinfo.value.code is ErrorCode.APPROVAL_POLICY_INVALID


# ------------------------------------------------------------------ the database, service absent
def test_the_database_refuses_a_self_approval_with_the_service_bypassed(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    document = _bill(books)
    request = _ask(books, document.id)
    with pytest.raises(DBAPIError) as excinfo, tenant_session(books["tenant"], books["maker"]) as session:
        session.execute(
            text(
                "UPDATE platform.approval_request"
                " SET status = 'APPROVED', decided_by = :me, decided_at = now()"
                " WHERE id = :id"
            ),
            {"me": str(books["maker"].user_id), "id": str(request.id)},
        )
    assert "APPROVAL-SELF-DENIED" in str(excinfo.value.orig)


def test_the_database_refuses_a_decision_recorded_by_nobody(books) -> None:  # type: ignore[no-untyped-def]
    """No actor in scope: the fail-closed direction, proved without the service."""
    _policy(books)
    document = _bill(books)
    request = _ask(books, document.id)
    with pytest.raises(DBAPIError) as excinfo, tenant_session(books["tenant"]) as session:
        session.execute(
            text(
                "UPDATE platform.approval_request"
                " SET status = 'APPROVED', decided_by = :other, decided_at = now()"
                " WHERE id = :id"
            ),
            {"other": str(books["checker"].user_id), "id": str(request.id)},
        )
    assert "APPROVAL-ACTOR-MISSING" in str(excinfo.value.orig)


def test_the_database_refuses_a_decision_in_somebody_elses_name(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books)
    document = _bill(books)
    request = _ask(books, document.id)
    with pytest.raises(DBAPIError) as excinfo, tenant_session(books["tenant"], books["checker"]) as session:
        session.execute(
            text(
                "UPDATE platform.approval_request"
                " SET status = 'APPROVED', decided_by = :other, decided_at = now()"
                " WHERE id = :id"
            ),
            {"other": str(books["clerk"].user_id), "id": str(request.id)},
        )
    assert "APPROVAL-DECISION-INVALID" in str(excinfo.value.orig)


def test_the_database_refuses_a_request_made_in_somebody_elses_name(books) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(DBAPIError) as excinfo, tenant_session(books["tenant"], books["checker"]) as session:
        session.execute(
            text(
                "INSERT INTO platform.approval_request"
                " (id, tenant_id, action_kind, subject_table, subject_id, amount, currency, requested_by)"
                " VALUES (:id, :t, 'AP_PAYMENT', 'fin.ap_document', :s, 1000, 'BDT', :maker)"
            ),
            {
                "id": str(uuid.uuid4()),
                "t": str(books["tenant"]),
                "s": str(uuid.uuid4()),
                "maker": str(books["maker"].user_id),
            },
        )
    assert "APPROVAL-REQUEST-INVALID" in str(excinfo.value.orig)


def test_the_amount_and_subject_are_frozen_after_the_ask(books) -> None:  # type: ignore[no-untyped-def]
    """Run as the owner, so the *trigger* is the thing refusing and not the column grant.

    The runtime role cannot touch `amount` at all (the UPDATE grant is column-scoped to the
    decision), which is the belt; this proves the braces.
    """
    from app.platform.db.engine import admin_session

    _policy(books)
    document = _bill(books)
    request = _ask(books, document.id)
    with pytest.raises(DBAPIError) as excinfo, admin_session() as session:
        session.execute(
            text(
                "SELECT set_config('app.tenant_id', :t, true),"
                "       set_config('app.actor_id', :a, true),"
                "       set_config('app.actor_type', 'HUMAN', true)"
            ),
            {"t": str(books["tenant"]), "a": str(books["checker"].user_id)},
        )
        session.execute(
            text("UPDATE platform.approval_request SET amount = 1000 WHERE id = :id"),
            {"id": str(request.id)},
        )
    assert "APPROVAL-IMMUTABLE" in str(excinfo.value.orig)


# ------------------------------------------------------------------ the other gated actions
def test_a_manual_journal_can_require_approval_before_it_reaches_the_ledger(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books, kind="JOURNAL_POST", threshold="1000")
    entry = fin.post_entry(
        books["tenant"],
        JournalEntryCreate(
            entry_date=datetime.date(2026, 11, 10),
            currency="BDT",
            description="Rent accrual",
            lines=[
                JournalLineIn(account_code="5100", debit=D("1500")),
                JournalLineIn(account_code="2000", credit=D("1500")),
            ],
            post=False,
        ),
        actor=books["maker"],
    )
    with pytest.raises(AppError) as excinfo:
        fin.post_draft(books["tenant"], entry.id, actor=books["maker"])
    assert excinfo.value.code is ErrorCode.APPROVAL_REQUIRED
    request = approval.request(
        books["tenant"],
        RequestCreate(
            action_kind=ActionKind.JOURNAL_POST,
            subject_id=entry.id,
            amount=D("1500"),
            currency="BDT",
        ),
        actor=books["maker"],
    )
    approval.approve(books["tenant"], request.id, actor=books["checker"])
    posted = fin.post_draft(books["tenant"], entry.id, actor=books["maker"])
    assert posted.status == "POSTED"


def test_closing_a_period_can_require_approval(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books, kind="PERIOD_CLOSE", threshold="0")
    period = fin.list_periods(books["tenant"])[0]
    with pytest.raises(AppError) as excinfo:
        fin.close_period(books["tenant"], period.id, actor=books["maker"])
    assert excinfo.value.code is ErrorCode.APPROVAL_REQUIRED
    request = approval.request(
        books["tenant"],
        RequestCreate(
            action_kind=ActionKind.PERIOD_CLOSE,
            subject_id=period.id,
            amount=D("0"),
            currency="BDT",
        ),
        actor=books["maker"],
    )
    approval.approve(books["tenant"], request.id, actor=books["checker"])
    closed = fin.close_period(books["tenant"], period.id, actor=books["maker"])
    assert closed.status == "CLOSED"


def test_retiring_the_policy_returns_the_tenant_to_the_default(books) -> None:  # type: ignore[no-untyped-def]
    policy = _policy(books)
    document = _bill(books)
    ap.post_document(books["tenant"], document.id, actor=books["maker"])
    with pytest.raises(AppError):
        _pay(books, document.id)
    approval.retire_policy(books["tenant"], policy.id, actor=books["actor"])
    assert _pay(books, document.id).amount == D("60000")


# ------------------------------------------------------------------ the record itself
def test_the_request_and_the_decision_are_audited(books) -> None:  # type: ignore[no-untyped-def]
    from app.platform.audit.models import AuditEvent
    from sqlalchemy import select

    _policy(books)
    document = _bill(books)
    request = _ask(books, document.id)
    approval.approve(books["tenant"], request.id, actor=books["checker"])
    with tenant_session(books["tenant"]) as session:
        actions = set(
            session.scalars(select(AuditEvent.action).where(AuditEvent.tenant_id == books["tenant"])).all()
        )
    assert {
        "platform.approval.policy_set",
        "platform.approval.request",
        "platform.approval.approved",
    } <= actions


def test_the_pending_queue_is_the_set_the_reader_can_decide(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books, approver_permission=Permission.APPROVAL_DECIDE.value)
    document = _bill(books)
    request = _ask(books, document.id)
    queue = approval.pending_for(books["tenant"], books["checker"])
    assert [row.id for row in queue] == [request.id]
    # The clerk holds approval.decide in this fixture's principal but not the policy's permission
    # (the policy names approval.decide, so they do); assert the filter is real by asking someone
    # who lacks it.
    from app.platform.identity.principal import Principal as _P

    nobody = _P(
        tenant_id=books["tenant"],
        user_id=books["clerk"].user_id,
        email="clerk@acme.test",
        roles=("MEMBER",),
        permissions=frozenset({Permission.APPROVAL_READ}),
        actor_type=HUMAN,
    )
    assert approval.pending_for(books["tenant"], nobody) == []
    assert RequestStatus.REQUESTED.value == request.status


def test_a_manual_journal_posted_directly_also_needs_approval(books) -> None:  # type: ignore[no-untyped-def]
    """The second door (epic E38). A journal that skips the draft cannot skip the approval with it."""
    _policy(books, kind="JOURNAL_POST", threshold="1000")
    with pytest.raises(AppError) as excinfo:
        fin.post_entry(
            books["tenant"],
            JournalEntryCreate(
                entry_date=datetime.date(2026, 11, 10),
                currency="BDT",
                description="Rent accrual, posted on the way in",
                lines=[
                    JournalLineIn(account_code="5100", debit=D("1500")),
                    JournalLineIn(account_code="2000", credit=D("1500")),
                ],
                post=True,
            ),
            actor=books["maker"],
        )
    assert excinfo.value.code is ErrorCode.APPROVAL_REQUIRED


# --------------------------------------------------------------------------- the second door (epic E38)


def _manual(amount: str, *, currency: str = "BDT", post: bool = True, source_type: str = "MANUAL"):  # type: ignore[no-untyped-def]
    return JournalEntryCreate(
        entry_date=datetime.date(2026, 11, 10),
        currency=currency,
        description="Rent accrual",
        lines=[
            JournalLineIn(account_code="5100", debit=D(amount)),
            JournalLineIn(account_code="2000", credit=D(amount)),
        ],
        post=post,
        source_type=source_type,
    )


def test_with_no_policy_a_direct_post_still_posts(books) -> None:  # type: ignore[no-untyped-def]
    """The regression that decides whether the gate is safe to add: the default is data, not code."""
    entry = fin.post_entry(books["tenant"], _manual("1500"), actor=books["maker"])
    assert entry.status == "POSTED"


def test_below_the_threshold_a_direct_post_still_posts(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books, kind="JOURNAL_POST", threshold="1000")
    entry = fin.post_entry(books["tenant"], _manual("900"), actor=books["maker"])
    assert entry.status == "POSTED"


def test_a_document_journal_is_not_gated_by_the_journal_policy(books) -> None:  # type: ignore[no-untyped-def]
    """The policy is about a manual journal. A bill's journal is approved as a bill, not twice."""
    _policy(books, kind="JOURNAL_POST", threshold="1000")
    entry = fin.post_entry(books["tenant"], _manual("1500", source_type="AP_DOCUMENT"), actor=books["maker"])
    assert entry.status == "POSTED"


def test_a_policy_in_another_currency_does_not_gate_this_journal(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books, kind="JOURNAL_POST", threshold="1000", currency="USD")
    entry = fin.post_entry(books["tenant"], _manual("1500", currency="BDT"), actor=books["maker"])
    assert entry.status == "POSTED"


def test_the_refusal_says_which_way_through(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books, kind="JOURNAL_POST", threshold="1000")
    with pytest.raises(AppError) as excinfo:
        fin.post_entry(books["tenant"], _manual("1500"), actor=books["maker"])
    extra = excinfo.value.extra
    assert extra["action_kind"] == "JOURNAL_POST"
    assert D(extra["threshold_amount"]) == D("1000")
    assert D(extra["amount"]) == D("1500")
    assert "draft" in extra["guidance"] and "post the draft" in extra["guidance"]


def test_a_refused_direct_post_writes_nothing_and_burns_no_entry_number(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books, kind="JOURNAL_POST", threshold="1000")
    before = _entry_count(books["tenant"])
    with pytest.raises(AppError):
        fin.post_entry(books["tenant"], _manual("1500"), actor=books["maker"])
    assert _entry_count(books["tenant"]) == before
    # The counter was not consumed either: the next journal keeps the run gapless (ADR-0009).
    first = fin.post_entry(books["tenant"], _manual("10"), actor=books["maker"])
    second = fin.post_entry(books["tenant"], _manual("20"), actor=books["maker"])
    assert second.entry_no == first.entry_no + 1


def test_the_same_journal_through_the_draft_door_still_needs_and_then_honours_an_approval(books) -> None:  # type: ignore[no-untyped-def]
    _policy(books, kind="JOURNAL_POST", threshold="1000")
    draft = fin.post_entry(books["tenant"], _manual("1500", post=False), actor=books["maker"])
    with pytest.raises(AppError) as excinfo:
        fin.post_draft(books["tenant"], draft.id, actor=books["maker"])
    assert excinfo.value.code is ErrorCode.APPROVAL_REQUIRED
    request = approval.request(
        books["tenant"],
        RequestCreate(
            action_kind=ActionKind.JOURNAL_POST,
            subject_id=draft.id,
            amount=D("1500"),
            currency="BDT",
        ),
        actor=books["maker"],
    )
    approval.approve(books["tenant"], request.id, actor=books["checker"])
    assert fin.post_draft(books["tenant"], draft.id, actor=books["maker"]).status == "POSTED"


def test_the_api_refuses_a_direct_post_with_a_409_and_the_way_through(books) -> None:  # type: ignore[no-untyped-def]
    """The door the customer's client actually knocks on: `POST /finance/entries` with `post: true`."""
    _policy(books, kind="JOURNAL_POST", threshold="1000")
    with _api_client(books["maker"]) as client:
        response = client.post(
            "/api/v1/finance/entries",
            json={
                "entry_date": "2026-11-10",
                "currency": "BDT",
                "description": "Rent accrual",
                "lines": [
                    {"account_code": "5100", "debit": "1500"},
                    {"account_code": "2000", "credit": "1500"},
                ],
                "post": True,
            },
        )
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "APPROVAL-REQUIRED"
    assert "draft" in body["detail"]


def _entry_count(tenant: uuid.UUID) -> int:  # type: ignore[no-untyped-def]
    with tenant_session(tenant) as session:
        return int(session.scalar(text("SELECT count(*) FROM fin.journal_entry")) or 0)


@contextlib.contextmanager
def _api_client(principal: Principal):  # type: ignore[no-untyped-def]
    """The real application over the real database, with a token for this principal."""
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.platform.config import get_settings
    from app.platform.identity.tokens import issue_access_token

    assert principal.tenant_id is not None
    token = issue_access_token(
        settings=get_settings(),
        user_id=principal.user_id,
        tenant_id=principal.tenant_id,
        email=principal.email,
        roles=list(principal.roles),
        permissions=sorted(principal.permissions),
        actor_type=principal.actor_type,
    ).token
    with TestClient(create_app(), headers={"Authorization": f"Bearer {token}"}) as client:
        yield client
