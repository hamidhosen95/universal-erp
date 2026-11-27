"""Company-scoped finance behavior against PostgreSQL (E48 / ORG-01).

This integration proof exercises effective company currency, declared controls, company-owned line
accounts, generated journal scope, and the exact-confirmation posting gate while retaining tenant RLS.
"""

from __future__ import annotations

import calendar
import datetime
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.finance import ap, ar, reporting
from app.finance import service as fin
from app.platform.approval import service as approval
from app.platform.approval.schemas import ActionKind, PolicySet, RequestCreate
from app.procurement import service as procurement
from app.procurement.schemas import (
    MatchingConfirm,
    MatchingSet,
    OrderCreate,
    OrderLineIn,
    ReceiptCreate,
    ReceiptLineIn,
)
from app.finance.schemas import (
    AccountCreate,
    ApDocumentCreate,
    ArAllocationCreate,
    ArDocumentCreate,
    ArLineIn,
    JournalEntryCreate,
    JournalLineIn,
    PartyCreate,
    PeriodCreate,
    MappingSet,
    SectionCreate,
)
from app.platform.clock import tenant_business_date
from app.platform.db.engine import admin_session
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.permissions import Permission
from app.platform.identity.principal import Principal
from app.platform.identity.service import bootstrap_owner
from app.platform.organisation import company_service, service as organisation
from app.platform.organisation.schemas import CompanyConfigurationWrite, UnitCreate
from app.procurement import grir
from tools.company_scope_preflight import _facts

pytestmark = pytest.mark.integration

D = Decimal


def _create_company_period(
    tenant, actor, company_id, today: datetime.date, *, starts_on: datetime.date
) -> uuid.UUID:  # type: ignore[no-untyped-def]
    ends_on = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    period = fin.create_period(
        tenant,
        PeriodCreate(
            code=f"{today.year:04d}-{today.month:02d}",
            company_id=company_id,
            starts_on=starts_on,
            ends_on=ends_on,
        ),
        actor=actor,
    )
    return period.id


def _create_company(tenant, actor, *, suffix: str, currency: str, today: datetime.date) -> dict[str, object]:  # type: ignore[no-untyped-def]
    group, _ = organisation.create_unit(
        tenant,
        UnitCreate(unit_type="GROUP", code=f"G-{suffix}", name=f"Group {suffix}", effective_from=today),
        actor=actor,
    )
    legal_entity, _ = organisation.create_unit(
        tenant,
        UnitCreate(
            unit_type="LEGAL_ENTITY",
            code=f"LE-{suffix}",
            name=f"Legal entity {suffix}",
            parent_unit_id=group.id,
            effective_from=today,
        ),
        actor=actor,
    )
    company, _ = organisation.create_unit(
        tenant,
        UnitCreate(
            unit_type="COMPANY",
            code=f"CO-{suffix}",
            name=f"Company {suffix}",
            parent_unit_id=legal_entity.id,
            effective_from=today,
        ),
        actor=actor,
    )

    codes = {
        "ar_control": f"8{suffix}00",
        "ap_control": f"8{suffix}01",
        "income": f"8{suffix}02",
        "expense": f"8{suffix}03",
    }
    for key, code, account_type in (
        ("ar_control", codes["ar_control"], "ASSET"),
        ("ap_control", codes["ap_control"], "LIABILITY"),
        ("income", codes["income"], "INCOME"),
        ("expense", codes["expense"], "EXPENSE"),
    ):
        fin.create_account(
            tenant,
            AccountCreate(code=code, name=f"{key} {suffix}", account_type=account_type),
            actor=actor,
        )

    with tenant_session(tenant, actor) as session:
        account_ids = list(
            session.scalars(
                text("SELECT id FROM fin.account WHERE tenant_id = :tenant AND code = ANY(:codes)"),
                {"tenant": tenant, "codes": list(codes.values())},
            )
        )
    company_service.assign_company_accounts(tenant, company.id, account_ids, actor=actor)

    config = company_service.write_configuration(
        tenant,
        company.id,
        CompanyConfigurationWrite(
            effective_from=today,
            legal_name=f"Company {suffix} Ltd",
            jurisdiction_code="BD",
            functional_currency=currency,
            fiscal_calendar_variant="BD_STANDARD",
            tax_registration_set=[],
            sealing_dates=[],
            lock_dates=[],
        ),
        actor=actor,
    )[0]
    company_service.confirm_configuration(
        tenant,
        company.id,
        config.id,
        "Integration test setup",
        actor=actor,
    )
    ar.set_control(
        tenant,
        party_type="CUSTOMER",
        account_code=codes["ar_control"],
        company_id=company.id,
        actor=actor,
    )
    ap.set_control(tenant, account_code=codes["ap_control"], company_id=company.id, actor=actor)
    return {"id": company.id, **codes}


@pytest.fixture
def company_books(tenant, actor):  # type: ignore[no-untyped-def]
    base_actor = actor(tenant)
    owner, _ = bootstrap_owner(
        tenant_id=tenant,
        email=f"owner-{tenant.hex[:12]}@company-scope.test",
        display_name="Company scope owner",
    )
    me = Principal(
        tenant_id=tenant,
        user_id=owner.id,
        email=owner.email,
        roles=base_actor.roles,
        permissions=base_actor.permissions,
        actor_type=base_actor.actor_type,
    )
    with tenant_session(tenant, me) as session:
        today = tenant_business_date(session, tenant)
    starts = today.replace(day=1)
    ends = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    fin.create_period(
        tenant,
        PeriodCreate(code=f"{today.year:04d}-{today.month:02d}", starts_on=starts, ends_on=ends),
        actor=me,
    )
    first = _create_company(tenant, me, suffix="10", currency="USD", today=today)
    second = _create_company(tenant, me, suffix="20", currency="BDT", today=today)
    ar.create_party(
        tenant, PartyCreate(code="CUST-ORG", name="Scoped customer", payment_terms_days=30), actor=me
    )
    ar.create_party(
        tenant,
        PartyCreate(code="SUPP-ORG", name="Scoped supplier", party_type="SUPPLIER", payment_terms_days=30),
        actor=me,
    )
    return {"tenant": tenant, "actor": me, "today": today, "first": first, "second": second}


def _company_scope_write_snapshot(tenant: uuid.UUID) -> tuple[int, str | None, int, int, int]:
    """Capture durable effects that fail-closed company operations must never leave behind."""
    with admin_session() as session:
        row = session.execute(
            text(
                "SELECT "
                "(SELECT count(*) FROM fin.journal_entry WHERE tenant_id = :tenant) AS journal_count, "
                "(SELECT max(entry_no)::text FROM fin.journal_entry WHERE tenant_id = :tenant) AS latest_entry_no, "
                "(SELECT count(*) FROM prc.gr_ir_write_off WHERE tenant_id = :tenant) AS release_count, "
                "(SELECT count(*) FROM prc.gr_ir_catch_up WHERE tenant_id = :tenant) AS catch_up_count, "
                "(SELECT count(*) FROM prc.goods_receipt WHERE tenant_id = :tenant) AS receipt_count"
            ),
            {"tenant": tenant},
        ).one()
    return (
        int(row.journal_count),
        row.latest_entry_no,
        int(row.release_count),
        int(row.catch_up_count),
        int(row.receipt_count),
    )


def test_scoped_ar_ap_use_company_currency_controls_accounts_and_journals(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    today = company_books["today"]
    first = company_books["first"]
    second = company_books["second"]
    _create_company_period(tenant, actor, first["id"], today, starts_on=today.replace(day=1))
    _create_company_period(tenant, actor, second["id"], today, starts_on=today)

    with pytest.raises(AppError) as currency_error:
        ar.create_document(
            tenant,
            ArDocumentCreate(
                company_id=first["id"],
                document_no="ORG-INV-WRONG-CURRENCY",
                party_code="CUST-ORG",
                document_date=today,
                due_date=today,
                currency="BDT",
                lines=[ArLineIn(account_code=first["income"], amount=D("100"))],
            ),
            actor=actor,
        )
    assert currency_error.value.code == ErrorCode.FIN_CURRENCY_MISMATCH

    with pytest.raises(AppError) as account_error:
        ar.create_document(
            tenant,
            ArDocumentCreate(
                company_id=first["id"],
                document_no="ORG-INV-WRONG-ACCOUNT",
                party_code="CUST-ORG",
                document_date=today,
                due_date=today,
                currency="USD",
                lines=[ArLineIn(account_code=second["income"], amount=D("100"))],
            ),
            actor=actor,
        )
    assert account_error.value.code == ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT

    database_guarded_draft = ar.create_document(
        tenant,
        ArDocumentCreate(
            company_id=first["id"],
            document_no="ORG-INV-DB-GUARDS",
            party_code="CUST-ORG",
            document_date=today,
            due_date=today,
            currency="USD",
            lines=[ArLineIn(account_code=first["income"], amount=D("100"))],
        ),
        actor=actor,
    )
    with pytest.raises(DBAPIError) as database_currency_error:
        with tenant_session(tenant, actor) as session:
            session.execute(
                text(
                    "UPDATE fin.ar_document SET currency = 'BDT' WHERE tenant_id = :tenant AND id = :document"
                ),
                {"tenant": tenant, "document": database_guarded_draft.id},
            )
    assert "FIN-CURRENCY-MISMATCH" in str(database_currency_error.value)

    with admin_session() as session:
        session.execute(
            text(
                "UPDATE fin.ar_line SET account_id = ("
                "SELECT id FROM fin.account WHERE tenant_id = :tenant AND code = :other_account) "
                "WHERE tenant_id = :tenant AND document_id = :document"
            ),
            {
                "tenant": tenant,
                "other_account": second["income"],
                "document": database_guarded_draft.id,
            },
        )
    with pytest.raises(AppError) as database_account_error:
        ar.post_document(tenant, database_guarded_draft.id, actor=actor)
    assert database_account_error.value.code == ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT

    invoice = ar.create_document(
        tenant,
        ArDocumentCreate(
            company_id=first["id"],
            document_no="ORG-INV-USD",
            party_code="CUST-ORG",
            document_date=today,
            due_date=today,
            currency="USD",
            lines=[ArLineIn(account_code=first["income"], amount=D("100"))],
        ),
        actor=actor,
    )
    posted_invoice = ar.post_document(tenant, invoice.id, actor=actor)
    assert posted_invoice.status == "POSTED"

    procurement.set_matching_setting(
        tenant,
        MatchingSet(company_id=second["id"], requires_matching=False),
        actor=actor,
    )
    procurement.confirm_matching_setting(
        tenant,
        MatchingConfirm(
            company_id=second["id"],
            reason="Confirmed that this company does not require purchase-order matching",
        ),
        actor=actor,
    )

    bill = ap.create_document(
        tenant,
        ApDocumentCreate(
            company_id=second["id"],
            document_no="ORG-BILL-BDT",
            party_code="SUPP-ORG",
            document_date=today,
            due_date=today,
            supplier_reference="SAME-REF",
            currency="BDT",
            lines=[ArLineIn(account_code=second["expense"], amount=D("75"))],
        ),
        actor=actor,
    )
    posted_bill = ap.post_document(tenant, bill.id, actor=actor)
    assert posted_bill.status == "POSTED"

    credit_note = ar.create_document(
        tenant,
        ArDocumentCreate(
            company_id=first["id"],
            document_no="ORG-CN-USD",
            document_type="CREDIT_NOTE",
            party_code="CUST-ORG",
            document_date=today,
            currency="USD",
            lines=[ArLineIn(account_code=first["income"], amount=D("25"))],
        ),
        actor=actor,
    )
    ar.post_document(tenant, credit_note.id, actor=actor)
    ar.allocate(
        tenant,
        ArAllocationCreate(
            document_id=invoice.id,
            kind="CREDIT_NOTE",
            amount=D("25"),
            allocated_on=today,
            source_document_id=credit_note.id,
        ),
        actor=actor,
    )

    legacy_income = fin.create_account(
        tenant,
        AccountCreate(code="81007", name="Legacy AR scope probe", account_type="INCOME"),
        actor=actor,
    )
    legacy_control = fin.create_account(
        tenant,
        AccountCreate(code="11007", name="Legacy AR control", account_type="ASSET"),
        actor=actor,
    )
    ar.set_control(tenant, party_type="CUSTOMER", account_code=legacy_control.code, actor=actor)
    legacy_draft = ar.create_document(
        tenant,
        ArDocumentCreate(
            document_no="ORG-LEGACY-AR-SCOPE-PROBE",
            party_code="CUST-ORG",
            document_date=today,
            due_date=today,
            currency="BDT",
            lines=[ArLineIn(account_code=legacy_income.code, amount=D("10"))],
        ),
        actor=actor,
    )
    with admin_session() as session:
        session.execute(
            text(
                "UPDATE fin.ar_line SET account_id = ("
                "SELECT id FROM fin.account WHERE tenant_id = :tenant AND code = :company_account) "
                "WHERE tenant_id = :tenant AND document_id = :document"
            ),
            {"tenant": tenant, "company_account": first["income"], "document": legacy_draft.id},
        )

    with tenant_session(tenant, actor) as session:
        journal_companies = session.execute(
            text(
                "SELECT d.company_id AS document_company, j.company_id AS journal_company, p.company_id AS period_company "
                "FROM fin.ar_document d JOIN fin.journal_entry j "
                "ON j.tenant_id = d.tenant_id AND j.id = d.entry_id "
                "JOIN fin.fiscal_period p ON p.tenant_id = j.tenant_id AND p.id = j.period_id "
                "WHERE d.tenant_id = :tenant AND d.id = :invoice "
                "UNION ALL "
                "SELECT d.company_id, j.company_id, p.company_id FROM fin.ap_document d JOIN fin.journal_entry j "
                "ON j.tenant_id = d.tenant_id AND j.id = d.entry_id "
                "JOIN fin.fiscal_period p ON p.tenant_id = j.tenant_id AND p.id = j.period_id "
                "WHERE d.tenant_id = :tenant AND d.id = :bill"
            ),
            {"tenant": tenant, "invoice": invoice.id, "bill": bill.id},
        ).all()
    assert len(journal_companies) == 2
    assert all(row.document_company == row.journal_company == row.period_company for row in journal_companies)
    assert {row.document_company for row in journal_companies} == {first["id"], second["id"]}
    with admin_session() as session:
        tenant_facts = next(fact for fact in _facts(session.connection()) if fact.tenant_id == tenant)
    # Deliberately corrupted scoped and legacy draft lines remain visible to preflight.
    assert tenant_facts.company_configuration_non_company_target_count == 0
    assert tenant_facts.companies_with_incomplete_current_configuration_count == 0
    assert tenant_facts.company_confirmation_scope_mismatch_count == 0
    assert tenant_facts.company_confirmation_invalid_actor_count == 0
    assert tenant_facts.companies_missing_current_hierarchy_version_count == 0
    assert tenant_facts.companies_with_current_parent_scope_mismatch_count == 0
    assert tenant_facts.company_fiscal_period_non_company_owner_count == 0
    assert tenant_facts.fiscal_period_count == (
        tenant_facts.company_fiscal_period_count + tenant_facts.legacy_tenant_fiscal_period_count
    )
    assert tenant_facts.company_account_owner_type_mismatch_count == 0
    assert tenant_facts.account_count == (
        tenant_facts.already_owned_account_count + tenant_facts.legacy_account_count
    )
    assert tenant_facts.account_parent_company_scope_mismatch_count == 0
    assert tenant_facts.company_owned_accounts_with_ledger_history_count > 0
    assert tenant_facts.company_account_rollup_mismatch_count == 0
    assert tenant_facts.ar_document_count == (
        tenant_facts.scoped_ar_document_count + tenant_facts.legacy_ar_document_count
    )
    assert tenant_facts.ap_document_count == (
        tenant_facts.scoped_ap_document_count + tenant_facts.legacy_ap_document_count
    )
    assert tenant_facts.ar_ap_line_missing_tenant_document_count == 0
    assert tenant_facts.ar_ap_line_missing_tenant_account_count == 0
    assert tenant_facts.ar_line_account_scope_mismatch_count == 2
    assert tenant_facts.ap_line_account_scope_mismatch_count == 0
    assert tenant_facts.ar_ap_document_non_company_owner_count == 0
    assert tenant_facts.ar_ap_document_missing_tenant_journal_count == 0
    assert tenant_facts.ar_ap_document_journal_scope_mismatch_count == 0
    assert tenant_facts.ar_ap_document_account_scope_mismatch_count == 0
    assert tenant_facts.ar_control_missing_tenant_account_count == 0
    assert tenant_facts.ar_control_accounts_legacy == 1
    assert tenant_facts.ar_ap_allocation_count == 1
    assert tenant_facts.company_ar_ap_allocation_count == 1
    assert tenant_facts.legacy_ar_ap_allocation_count == 0
    assert tenant_facts.orphaned_ar_ap_allocation_count == 0
    assert tenant_facts.ar_ap_allocation_missing_source_or_journal_count == 0
    assert tenant_facts.ar_ap_allocation_count == (
        tenant_facts.company_ar_ap_allocation_count
        + tenant_facts.legacy_ar_ap_allocation_count
        + tenant_facts.orphaned_ar_ap_allocation_count
    )
    assert tenant_facts.ar_ap_allocation_scope_mismatch_count == 0
    assert tenant_facts.ap_withholding_account_scope_mismatch_count == 0
    assert tenant_facts.company_ar_ap_control_scope_mismatch_count == 0


def test_company_account_assignment_racing_confirmation_fails_closed(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    first = company_books["first"]
    today = company_books["today"]

    _, initial_count, _, initial_confirmation = company_service.get_configuration_status(
        tenant, first["id"], effective_on=today
    )
    assert initial_count == 4
    assert initial_confirmation is not None
    invalidating_account = fin.create_account(
        tenant,
        AccountCreate(code="89990", name="Confirmation invalidation account", account_type="EXPENSE"),
        actor=actor,
    )
    company_service.assign_company_accounts(tenant, first["id"], [invalidating_account.id], actor=actor)
    _, account_count_after_change, missing_after_change, stale_confirmation = (
        company_service.get_configuration_status(tenant, first["id"], effective_on=today)
    )
    assert account_count_after_change == 5
    assert missing_after_change == ()
    assert stale_confirmation is None
    with tenant_session(tenant, actor) as session:
        invalidated_state = session.execute(
            text(
                "SELECT company_confirmation FROM platform.organisation_unit "
                "WHERE tenant_id = :tenant AND id = :company"
            ),
            {"tenant": tenant, "company": first["id"]},
        ).scalar_one()
    assert invalidated_state == "UNCONFIRMED"

    new_configuration = company_service.write_configuration(
        tenant,
        first["id"],
        CompanyConfigurationWrite(
            effective_from=today,
            legal_name="Company 10 Ltd",
            jurisdiction_code="BD",
            functional_currency="USD",
            fiscal_calendar_variant="BD_STANDARD",
            tax_registration_set=[],
            sealing_dates=[],
            lock_dates=[],
        ),
        actor=actor,
    )[0]
    account = fin.create_account(
        tenant,
        AccountCreate(code="89991", name="Concurrent membership account", account_type="EXPENSE"),
        actor=actor,
    )
    barrier = threading.Barrier(2)

    def assign_account() -> None:
        barrier.wait(timeout=10)
        company_service.assign_company_accounts(tenant, first["id"], [account.id], actor=actor)

    def confirm_configuration() -> None:
        barrier.wait(timeout=10)
        company_service.confirm_configuration(
            tenant,
            first["id"],
            new_configuration.id,
            "Concurrent account assignment proof",
            actor=actor,
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        assignment = pool.submit(assign_account)
        confirmation = pool.submit(confirm_configuration)
        assignment.result(timeout=30)
        confirmation.result(timeout=30)

    config, account_count, missing, valid_confirmation = company_service.get_configuration_status(
        tenant, first["id"], effective_on=today
    )
    assert config.id == new_configuration.id
    assert account_count == 6
    assert missing == ()
    with tenant_session(tenant, actor) as session:
        confirmation_state = session.execute(
            text(
                "SELECT company_confirmation FROM platform.organisation_unit "
                "WHERE tenant_id = :tenant AND id = :company"
            ),
            {"tenant": tenant, "company": first["id"]},
        ).scalar_one()
    if confirmation_state == "CONFIRMED":
        assert valid_confirmation is not None
    else:
        assert confirmation_state == "UNCONFIRMED"
        assert valid_confirmation is None
    with admin_session() as session:
        tenant_facts = next(fact for fact in _facts(session.connection()) if fact.tenant_id == tenant)
    assert tenant_facts.stale_company_confirmation_count > 0


def test_scoped_manual_journal_requires_current_company_confirmation(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    first = company_books["first"]
    second = company_books["second"]
    today = company_books["today"]
    first_period_id = _create_company_period(
        tenant, actor, first["id"], today, starts_on=today.replace(day=1)
    )
    second_period_id = _create_company_period(tenant, actor, second["id"], today, starts_on=today)

    cross_company_command = JournalEntryCreate(
        company_id=first["id"],
        entry_date=today,
        currency="USD",
        description="Cross-company account must be refused",
        lines=[
            JournalLineIn(account_code=first["ar_control"], debit=D("125")),
            JournalLineIn(account_code=second["income"], credit=D("125")),
        ],
    )
    with pytest.raises(AppError) as cross_company_account:
        fin.post_entry(tenant, cross_company_command, actor=actor)
    assert cross_company_account.value.code == ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT

    command = JournalEntryCreate(
        company_id=first["id"],
        entry_date=today,
        currency="USD",
        description="Company-specific opening movement",
        lines=[
            JournalLineIn(account_code=first["ar_control"], debit=D("125")),
            JournalLineIn(account_code=first["income"], credit=D("125")),
        ],
    )
    draft = fin.post_entry(
        tenant,
        command.model_copy(update={"post": False, "description": "Wrong company period draft"}),
        actor=actor,
    )
    with pytest.raises(DBAPIError) as mismatched_period:
        with admin_session() as session:
            session.execute(
                text(
                    "UPDATE fin.journal_entry SET period_id = :period WHERE tenant_id = :tenant AND id = :entry"
                ),
                {"period": second_period_id, "tenant": tenant, "entry": draft.id},
            )
    assert "FIN-PERIOD-MISMATCH" in str(mismatched_period.value)

    entry = fin.post_draft(tenant, draft.id, actor=actor)
    assert entry.status == "POSTED"
    assert entry.company_id == first["id"]
    with tenant_session(tenant, actor) as session:
        period_company = session.execute(
            text(
                "SELECT p.company_id FROM fin.journal_entry e "
                "JOIN fin.fiscal_period p ON p.tenant_id = e.tenant_id AND p.id = e.period_id "
                "WHERE e.tenant_id = :tenant AND e.id = :entry"
            ),
            {"tenant": tenant, "entry": entry.id},
        ).scalar_one()
    assert period_company == first["id"]

    with pytest.raises(DBAPIError) as period_owner_immutable:
        with admin_session() as session:
            session.execute(
                text(
                    "UPDATE fin.fiscal_period SET company_id = :company WHERE tenant_id = :tenant AND id = :period"
                ),
                {"company": second["id"], "tenant": tenant, "period": first_period_id},
            )
    assert "fiscal period company ownership is immutable" in str(period_owner_immutable.value)

    # Preflight must expose a draft journal whose line account was corrupted outside the service.
    scope_probe = fin.post_entry(
        tenant,
        command.model_copy(update={"post": False, "description": "Preflight scope mismatch probe"}),
        actor=actor,
    )
    with admin_session() as session:
        session.execute(
            text(
                "UPDATE fin.journal_line SET account_id = ("
                "SELECT id FROM fin.account WHERE tenant_id = :tenant AND code = :wrong_account) "
                "WHERE tenant_id = :tenant AND entry_id = :entry AND account_id = ("
                "SELECT id FROM fin.account WHERE tenant_id = :tenant AND code = :right_account)"
            ),
            {
                "tenant": tenant,
                "entry": scope_probe.id,
                "right_account": first["income"],
                "wrong_account": second["income"],
            },
        )
    legacy_accounts = (
        fin.create_account(
            tenant,
            AccountCreate(code="81005", name="Legacy draft debit", account_type="ASSET"),
            actor=actor,
        ),
        fin.create_account(
            tenant,
            AccountCreate(code="81006", name="Legacy draft credit", account_type="INCOME"),
            actor=actor,
        ),
    )
    legacy_probe = fin.post_entry(
        tenant,
        JournalEntryCreate(
            entry_date=today,
            currency="BDT",
            description="Legacy journal scope mismatch probe",
            post=False,
            lines=[
                JournalLineIn(account_code=legacy_accounts[0].code, debit=D("10")),
                JournalLineIn(account_code=legacy_accounts[1].code, credit=D("10")),
            ],
        ),
        actor=actor,
    )
    with admin_session() as session:
        session.execute(
            text(
                "UPDATE fin.journal_line SET account_id = ("
                "SELECT id FROM fin.account WHERE tenant_id = :tenant AND code = :company_account) "
                "WHERE tenant_id = :tenant AND entry_id = :entry AND account_id = ("
                "SELECT id FROM fin.account WHERE tenant_id = :tenant AND code = :legacy_account)"
            ),
            {
                "tenant": tenant,
                "entry": legacy_probe.id,
                "company_account": first["income"],
                "legacy_account": legacy_accounts[1].code,
            },
        )
    with admin_session() as session:
        tenant_facts = next(fact for fact in _facts(session.connection()) if fact.tenant_id == tenant)
    assert tenant_facts.journal_line_account_scope_mismatch_count == 2
    assert tenant_facts.journal_line_missing_tenant_entry_count == 0
    assert tenant_facts.journal_line_missing_tenant_account_count == 0
    assert tenant_facts.journal_period_scope_mismatch_count == 0
    assert tenant_facts.journal_entry_missing_tenant_period_count == 0
    assert tenant_facts.journal_entry_non_company_owner_count == 0
    assert tenant_facts.journal_entry_count == (
        tenant_facts.already_scoped_entry_count + tenant_facts.legacy_journal_entry_count
    )

    # A changed account set invalidates the exact configuration snapshot confirmed above.
    extra = fin.create_account(
        tenant,
        AccountCreate(code="81004", name="New scoped account", account_type="EXPENSE"),
        actor=actor,
    )
    # Exercise the database ownership guard directly: the current account-set fingerprint must still fail closed.
    with tenant_session(tenant, actor) as session:
        session.execute(
            text(
                "UPDATE fin.account SET company_id = :company " "WHERE tenant_id = :tenant AND id = :account"
            ),
            {"company": first["id"], "tenant": tenant, "account": extra.id},
        )

    with pytest.raises(AppError) as stale_confirmation:
        fin.post_entry(
            tenant, command.model_copy(update={"description": "Stale confirmation attempt"}), actor=actor
        )
    assert stale_confirmation.value.code == ErrorCode.ORG_COMPANY_UNCONFIRMED


def test_scoped_posting_does_not_fall_back_to_legacy_tenant_period(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    first = company_books["first"]
    today = company_books["today"]

    with pytest.raises(AppError) as missing_company_period:
        fin.post_entry(
            tenant,
            JournalEntryCreate(
                company_id=first["id"],
                entry_date=today,
                currency="USD",
                description="A tenant period is not a company calendar",
                lines=[
                    JournalLineIn(account_code=first["ar_control"], debit=D("10")),
                    JournalLineIn(account_code=first["income"], credit=D("10")),
                ],
            ),
            actor=actor,
        )
    assert missing_company_period.value.code == ErrorCode.FIN_PERIOD_NOT_FOUND


def test_period_list_defaults_to_legacy_and_company_filter_is_exact(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    today = company_books["today"]
    first = company_books["first"]
    second = company_books["second"]

    legacy_ids = [row.id for row in fin.list_periods(tenant)]
    assert legacy_ids and all(row.company_id is None for row in fin.list_periods(tenant))

    first_period_id = _create_company_period(
        tenant, actor, first["id"], today, starts_on=today.replace(day=1)
    )
    second_period_id = _create_company_period(
        tenant, actor, second["id"], today, starts_on=today.replace(day=1)
    )

    assert [row.id for row in fin.list_periods(tenant)] == legacy_ids
    assert [row.id for row in fin.list_periods(tenant, company_id=first["id"])] == [first_period_id]
    assert [row.id for row in fin.list_periods(tenant, company_id=second["id"])] == [second_period_id]
    assert fin.list_periods(tenant, company_id=uuid.uuid4()) == []


def test_foreign_tenant_company_id_cannot_be_read_or_assigned(company_books, tenant, actor) -> None:  # type: ignore[no-untyped-def]
    current_tenant = company_books["tenant"]
    current_actor = company_books["actor"]
    today = company_books["today"]

    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    foreign_tenant = provision_tenant(
        TenantCreate(
            slug=f"foreign-{uuid.uuid4().hex[:10]}",
            name="Foreign tenant",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id
    foreign_base_actor = actor(foreign_tenant)
    foreign_owner, _ = bootstrap_owner(
        tenant_id=foreign_tenant,
        email=f"owner-{foreign_tenant.hex[:12]}@company-scope.test",
        display_name="Foreign tenant owner",
    )
    foreign_actor = Principal(
        tenant_id=foreign_tenant,
        user_id=foreign_owner.id,
        email=foreign_owner.email,
        roles=foreign_base_actor.roles,
        permissions=foreign_base_actor.permissions,
        actor_type=foreign_base_actor.actor_type,
    )
    group, _ = organisation.create_unit(
        foreign_tenant,
        UnitCreate(unit_type="GROUP", code="FOREIGN-G", name="Foreign group", effective_from=today),
        actor=foreign_actor,
    )
    legal_entity, _ = organisation.create_unit(
        foreign_tenant,
        UnitCreate(
            unit_type="LEGAL_ENTITY",
            code="FOREIGN-LE",
            name="Foreign legal entity",
            parent_unit_id=group.id,
            effective_from=today,
        ),
        actor=foreign_actor,
    )
    foreign_company, _ = organisation.create_unit(
        foreign_tenant,
        UnitCreate(
            unit_type="COMPANY",
            code="FOREIGN-CO",
            name="Foreign company",
            parent_unit_id=legal_entity.id,
            effective_from=today,
        ),
        actor=foreign_actor,
    )

    with tenant_session(current_tenant, current_actor) as session:
        invisible = session.execute(
            text("SELECT id FROM platform.organisation_unit WHERE id = :company"),
            {"company": foreign_company.id},
        ).scalar_one_or_none()
    assert invisible is None
    assert fin.list_periods(current_tenant, company_id=foreign_company.id) == []

    with pytest.raises(AppError) as foreign_period_owner:
        fin.create_period(
            current_tenant,
            PeriodCreate(
                code=f"{today.year:04d}-{today.month:02d}",
                company_id=foreign_company.id,
                starts_on=today,
                ends_on=today,
            ),
            actor=current_actor,
        )
    assert foreign_period_owner.value.code == ErrorCode.ORG_PARENT_INVALID


def test_company_period_close_uses_exact_scope_and_company_approval(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    today = company_books["today"]
    first = company_books["first"]
    second = company_books["second"]
    period_id = _create_company_period(tenant, actor, first["id"], today, starts_on=today.replace(day=1))
    second_period_id = _create_company_period(
        tenant, actor, second["id"], today, starts_on=today.replace(day=1)
    )

    # A draft owned by another company must not block this company's close.
    fin.post_entry(
        tenant,
        JournalEntryCreate(
            company_id=second["id"],
            entry_date=today,
            currency="BDT",
            description="Other-company draft does not block this close",
            post=False,
            lines=[
                JournalLineIn(account_code=second["expense"], debit=D("5")),
                JournalLineIn(account_code=second["income"], credit=D("5")),
            ],
        ),
        actor=actor,
    )

    with pytest.raises(AppError) as direct_close:
        fin.close_period(tenant, period_id, actor=actor)
    assert direct_close.value.code == ErrorCode.FIN_CLOSE_BLOCKED

    # Direct SQL cannot bypass the recorded checklist proof.
    with pytest.raises(DBAPIError) as direct_database_close:
        with admin_session() as session:
            session.execute(
                text(
                    "UPDATE fin.fiscal_period SET status = 'CLOSED', closed_at = now(), closed_by = :actor "
                    "WHERE tenant_id = :tenant AND id = :period"
                ),
                {"actor": actor.user_id, "tenant": tenant, "period": period_id},
            )
    assert "FIN-CLOSE-COMPANY-PROOF" in str(direct_database_close.value)

    approval.set_policy(
        tenant,
        PolicySet(
            action_kind=ActionKind.PERIOD_CLOSE,
            company_id=first["id"],
            threshold_amount=D("0"),
            currency="USD",
            approver_permission=Permission.PERIOD_CLOSE.value,
            requires_second_human=True,
            effective_from=today,
        ),
        actor=actor,
    )
    with pytest.raises(AppError) as no_approval:
        reporting.run_close(tenant, period_id, actor=actor)
    assert no_approval.value.code == ErrorCode.APPROVAL_REQUIRED

    request = approval.request(
        tenant,
        RequestCreate(
            action_kind=ActionKind.PERIOD_CLOSE,
            company_id=first["id"],
            subject_id=period_id,
            amount=D("0"),
            currency="USD",
        ),
        actor=actor,
    )
    checker_row, _ = bootstrap_owner(
        tenant_id=tenant,
        email=f"checker-{tenant.hex[:12]}@company-close.test",
        display_name="Company close checker",
    )
    checker = Principal(
        tenant_id=tenant,
        user_id=checker_row.id,
        email=checker_row.email,
        roles=actor.roles,
        permissions=actor.permissions,
        actor_type=actor.actor_type,
    )
    approval.approve(tenant, request.id, actor=checker)

    run = reporting.run_close(tenant, period_id, actor=actor)
    assert run.status == "CLOSED"
    assert next(step for step in run.steps if step.code == "NO_DRAFT_ENTRIES").status == "PASSED"
    with tenant_session(tenant, actor) as session:
        statuses = session.execute(
            text(
                "SELECT company_id, status FROM fin.fiscal_period WHERE tenant_id = :tenant AND id = ANY(:ids)"
            ),
            {"tenant": tenant, "ids": [period_id, second_period_id]},
        ).all()
    assert {row.company_id: row.status for row in statuses} == {
        first["id"]: "CLOSED",
        second["id"]: "OPEN",
    }
    with admin_session() as session:
        tenant_facts = next(fact for fact in _facts(session.connection()) if fact.tenant_id == tenant)
    assert tenant_facts.company_closed_period_count == 1
    assert tenant_facts.close_run_missing_tenant_period_count == 0
    assert tenant_facts.close_step_missing_tenant_run_count == 0
    assert tenant_facts.company_closed_periods_missing_close_run_count == 0
    assert tenant_facts.company_closed_periods_with_incomplete_close_steps_count == 0
    assert tenant_facts.company_closed_periods_missing_approved_close_request_count == 0


def test_company_result_transfer_posts_to_company_retained_earnings(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    today = company_books["today"]
    company = company_books["first"]
    period_id = _create_company_period(tenant, actor, company["id"], today, starts_on=today.replace(day=1))
    retained = fin.create_account(
        tenant,
        AccountCreate(code="81004", name="Company retained earnings", account_type="EQUITY"),
        actor=actor,
    )
    cash = fin.create_account(
        tenant,
        AccountCreate(code="81005", name="Company cash", account_type="ASSET"),
        actor=actor,
    )
    with tenant_session(tenant, actor) as session:
        additional_ids = list(
            session.scalars(
                text("SELECT id FROM fin.account WHERE tenant_id = :tenant AND code = ANY(:codes)"),
                {"tenant": tenant, "codes": [retained.code, cash.code]},
            )
        )
    company_service.assign_company_accounts(tenant, company["id"], additional_ids, actor=actor)
    config, _, _, _ = company_service.get_configuration_status(tenant, company["id"], effective_on=today)
    company_service.confirm_configuration(
        tenant, company["id"], config.id, "Confirm close accounts", actor=actor
    )

    for section in (
        SectionCreate(statement="PL", code="PL-CLOSE-INC", name="Income", side="CREDIT", sort_order=10),
        SectionCreate(statement="PL", code="PL-CLOSE-EXP", name="Expenses", side="DEBIT", sort_order=20),
        SectionCreate(
            statement="BS",
            code="BS-CLOSE-RETAIN",
            name="Retained earnings",
            side="CREDIT",
            sort_order=30,
            is_retained_earnings=True,
        ),
        SectionCreate(statement="BS", code="BS-CLOSE-CASH", name="Cash", side="DEBIT", sort_order=40),
    ):
        reporting.create_section(tenant, section, actor=actor)
    for account_code, section_code in (
        (company["income"], "PL-CLOSE-INC"),
        (company["expense"], "PL-CLOSE-EXP"),
        (retained.code, "BS-CLOSE-RETAIN"),
        (cash.code, "BS-CLOSE-CASH"),
    ):
        reporting.set_mapping(
            tenant, MappingSet(account_code=account_code, section_code=section_code), actor=actor
        )

    fin.post_entry(
        tenant,
        JournalEntryCreate(
            company_id=company["id"],
            entry_date=today,
            currency="USD",
            description="Company close result fixture",
            lines=[
                JournalLineIn(account_code=company["expense"], debit=D("60")),
                JournalLineIn(account_code=cash.code, debit=D("40")),
                JournalLineIn(account_code=company["income"], credit=D("100")),
            ],
        ),
        actor=actor,
    )
    closing = reporting.post_closing_entries(tenant, period_id=period_id, actor=actor)
    assert closing.company_id == company["id"]
    assert closing.currency == "USD"
    with tenant_session(tenant, actor) as session:
        lines = session.execute(
            text(
                "SELECT a.code, l.debit, l.credit FROM fin.journal_line l "
                "JOIN fin.account a ON a.id = l.account_id AND a.tenant_id = l.tenant_id "
                "WHERE l.tenant_id = :tenant AND l.entry_id = :entry ORDER BY a.code"
            ),
            {"tenant": tenant, "entry": closing.id},
        ).all()
    retained_line = next(line for line in lines if line.code == retained.code)
    assert (retained_line.debit, retained_line.credit) == (D("0.0000"), D("40.0000"))

    run = reporting.run_close(tenant, period_id, actor=actor)
    assert run.status == "CLOSED"
    assert fin.trial_balance(tenant, today, company_id=company["id"]).balanced


def test_company_aging_is_explicit_and_never_inherits_tenant_buckets(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    first = company_books["first"]
    second = company_books["second"]
    ar.set_aging(tenant, [0, 31, 61, 91], actor=actor)

    with pytest.raises(AppError) as no_company_configuration:
        ar.get_aging(tenant, company_id=first["id"])
    assert no_company_configuration.value.code == ErrorCode.FIN_AR_AGING_INVALID
    assert "not used as a fallback" in no_company_configuration.value.detail

    ar.set_aging(tenant, [0, 15, 45, 90], company_id=first["id"], actor=actor)
    ar.set_aging(tenant, [0, 20, 60, 120], company_id=second["id"], actor=actor)
    assert [bucket.from_days for bucket in ar.get_aging(tenant)] == [0, 31, 61, 91]
    assert [bucket.from_days for bucket in ar.get_aging(tenant, company_id=first["id"])] == [0, 15, 45, 90]
    assert [bucket.from_days for bucket in ap.get_aging(tenant, company_id=second["id"])] == [0, 20, 60, 120]

    with pytest.raises(DBAPIError) as invalid_database_edges:
        with admin_session() as session:
            session.execute(
                text(
                    "UPDATE fin.company_ar_aging SET edges = ARRAY[0, 0] "
                    "WHERE tenant_id = :tenant AND company_id = :company"
                ),
                {"tenant": tenant, "company": first["id"]},
            )
    assert "company_ar_aging_edges_chk" in str(invalid_database_edges.value)

    with admin_session() as session:
        tenant_facts = next(fact for fact in _facts(session.connection()) if fact.tenant_id == tenant)
    assert tenant_facts.aging_configuration_row_count == 1
    assert tenant_facts.company_aging_configuration_row_count == 2
    assert tenant_facts.companies_missing_company_aging_configuration == 0
    assert tenant_facts.company_aging_non_company_owner_count == 0


def test_company_aging_database_rejects_non_company_owner(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    first = company_books["first"]
    today = company_books["today"]
    business_unit, _ = organisation.create_unit(
        tenant,
        UnitCreate(
            unit_type="BUSINESS_UNIT",
            code="BU-AGING",
            name="Not a company",
            parent_unit_id=first["id"],
            effective_from=today,
        ),
        actor=actor,
    )

    with pytest.raises(DBAPIError) as invalid_owner:
        with admin_session() as session:
            session.execute(
                text(
                    "INSERT INTO fin.company_ar_aging (tenant_id, company_id, edges) "
                    "VALUES (:tenant, :company, ARRAY[0, 30, 60])"
                ),
                {"tenant": tenant, "company": business_unit.id},
            )
    assert "ORG-PARENT-INVALID" in str(invalid_owner.value)


def test_company_approval_lookup_is_exact_and_company_requests_match_subject(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    first = company_books["first"]
    second = company_books["second"]
    today = company_books["today"]
    _create_company_period(tenant, actor, first["id"], today, starts_on=today.replace(day=1))

    draft = fin.post_entry(
        tenant,
        JournalEntryCreate(
            company_id=first["id"],
            entry_date=today,
            currency="USD",
            description="Draft subject for company approval",
            post=False,
            lines=[
                JournalLineIn(account_code=first["ar_control"], debit=D("100")),
                JournalLineIn(account_code=first["income"], credit=D("100")),
            ],
        ),
        actor=actor,
    )
    approval.set_policy(
        tenant,
        PolicySet(
            action_kind=ActionKind.JOURNAL_POST,
            threshold_amount=D("1"),
            currency="USD",
            approver_permission="platform.approval.decide",
            effective_from=today,
        ),
        actor=actor,
    )
    approval.set_policy(
        tenant,
        PolicySet(
            company_id=first["id"],
            action_kind=ActionKind.JOURNAL_POST,
            threshold_amount=D("10000"),
            currency="USD",
            approver_permission="platform.approval.decide",
            effective_from=today,
        ),
        actor=actor,
    )
    approval.set_policy(
        tenant,
        PolicySet(
            company_id=second["id"],
            action_kind=ActionKind.JOURNAL_POST,
            threshold_amount=D("50"),
            currency="BDT",
            approver_permission="platform.approval.decide",
            effective_from=today,
        ),
        actor=actor,
    )

    with tenant_session(tenant, actor) as session:
        tenant_policy = approval.policy_for(
            session,
            tenant,
            ActionKind.JOURNAL_POST.value,
            "USD",
            today,
        )
        company_policy = approval.policy_for(
            session,
            tenant,
            ActionKind.JOURNAL_POST.value,
            "USD",
            today,
            company_id=first["id"],
        )
        no_fallback = approval.policy_for(
            session,
            tenant,
            ActionKind.JOURNAL_POST.value,
            "USD",
            today,
            company_id=second["id"],
        )
        second_company_policy = approval.policy_for(
            session,
            tenant,
            ActionKind.JOURNAL_POST.value,
            "BDT",
            today,
            company_id=second["id"],
        )
    assert tenant_policy is not None and tenant_policy.threshold_amount == D("1")
    assert company_policy is not None and company_policy.threshold_amount == D("10000")
    assert no_fallback is None
    assert second_company_policy is not None and second_company_policy.threshold_amount == D("50")

    with pytest.raises(AppError) as omitted_scope:
        approval.request(
            tenant,
            RequestCreate(
                action_kind=ActionKind.JOURNAL_POST,
                subject_id=draft.id,
                amount=D("100"),
                currency="USD",
            ),
            actor=actor,
        )
    assert omitted_scope.value.code == ErrorCode.APPROVAL_REQUEST_INVALID

    with pytest.raises(AppError) as cross_company_subject:
        approval.request(
            tenant,
            RequestCreate(
                action_kind=ActionKind.JOURNAL_POST,
                company_id=second["id"],
                subject_id=draft.id,
                amount=D("100"),
                currency="BDT",
            ),
            actor=actor,
        )
    assert cross_company_subject.value.code == ErrorCode.APPROVAL_REQUEST_INVALID

    created = approval.request(
        tenant,
        RequestCreate(
            action_kind=ActionKind.JOURNAL_POST,
            company_id=first["id"],
            subject_id=draft.id,
            amount=D("100"),
            currency="USD",
        ),
        actor=actor,
    )
    assert created.company_id == first["id"]

    with pytest.raises(AppError) as self_approval:
        approval.approve(tenant, created.id, actor=actor)
    assert self_approval.value.code == ErrorCode.APPROVAL_SELF_DENIED

    from app.platform.identity.permissions import HUMAN_ONLY
    from app.platform.identity.principal import AI

    ai_checker = Principal(
        tenant_id=tenant,
        user_id=uuid.uuid4(),
        email="ai-checker@company-scope.test",
        roles=("AI_AGENT",),
        permissions=actor.permissions - HUMAN_ONLY,
        actor_type=AI,
    )
    with pytest.raises(AppError) as blocked_ai_approval:
        approval.approve(tenant, created.id, actor=ai_checker)
    assert blocked_ai_approval.value.code == ErrorCode.APPROVAL_AI_DENIED

    checker_user, _ = bootstrap_owner(
        tenant_id=tenant,
        email=f"checker-{tenant.hex[:12]}@company-scope.test",
        display_name="Independent company approval checker",
    )
    checker = Principal(
        tenant_id=tenant,
        user_id=checker_user.id,
        email=checker_user.email,
        roles=actor.roles,
        permissions=actor.permissions,
        actor_type=actor.actor_type,
    )
    approved = approval.approve(tenant, created.id, reason="Independent human review", actor=checker)
    assert approved.status == "APPROVED"
    assert approved.decided_by == checker_user.id
    assert approved.company_id == first["id"]

    po_policy = approval.set_policy(
        tenant,
        PolicySet(
            company_id=first["id"],
            action_kind=ActionKind.PURCHASE_ORDER,
            threshold_amount=D("1"),
            currency="USD",
            approver_permission="platform.approval.decide",
            effective_from=today,
        ),
        actor=actor,
    )
    assert po_policy.company_id == first["id"]

    with admin_session() as session:
        tenant_facts = next(fact for fact in _facts(session.connection()) if fact.tenant_id == tenant)
    assert tenant_facts.company_approval_request_count == 1
    assert tenant_facts.approval_request_count == (
        tenant_facts.company_approval_request_count + tenant_facts.legacy_approval_request_count
    )
    assert tenant_facts.approval_request_non_company_owner_count == 0
    assert tenant_facts.approval_request_requester_tenant_mismatch_count == 0
    assert tenant_facts.approval_request_decider_human_tenant_mismatch_count == 0
    assert tenant_facts.approval_request_self_decision_with_second_human_required_count == 0
    assert tenant_facts.approval_request_invalid_decision_evidence_count == 0
    assert tenant_facts.approval_request_cancelled_by_non_requester_count == 0
    assert tenant_facts.approval_request_missing_tenant_subject_count == 0
    assert tenant_facts.approval_request_unrecognized_subject_count == 0
    assert tenant_facts.approval_request_action_subject_mismatch_count == 0
    assert tenant_facts.approval_request_scope_mismatch_count == 0
    assert tenant_facts.company_approval_policy_count == 3
    assert tenant_facts.approval_policy_count == (
        tenant_facts.company_approval_policy_count + tenant_facts.legacy_approval_policy_count
    )
    assert tenant_facts.company_approval_policy_company_type_mismatch_count == 0
    assert tenant_facts.approval_policy_invalid_permission_count == 0


def test_company_matching_setting_never_falls_back_to_tenant_policy(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    first = company_books["first"]
    second = company_books["second"]
    with admin_session() as session:
        session.execute(
            text(
                "INSERT INTO platform.tenant_setting (tenant_id, key, value) "
                "VALUES (:tenant, 'procurement.matching_required', 'true'::jsonb) "
                "ON CONFLICT (tenant_id, key) DO UPDATE SET value = EXCLUDED.value"
            ),
            {"tenant": tenant},
        )

    with tenant_session(tenant, actor) as session:
        assert procurement.matching_required(session, tenant) is True
        with pytest.raises(AppError) as no_company_setting:
            procurement.matching_required(session, tenant, company_id=first["id"])
    assert no_company_setting.value.code == ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE

    first_policy = procurement.set_matching_setting(
        tenant,
        MatchingSet(company_id=first["id"], requires_matching=True),
        actor=actor,
    )
    second_policy = procurement.set_matching_setting(
        tenant,
        MatchingSet(company_id=second["id"], requires_matching=False),
        actor=actor,
    )
    with pytest.raises(AppError) as unconfirmed:
        with tenant_session(tenant, actor) as session:
            procurement.matching_required(session, tenant, company_id=first["id"])
    assert unconfirmed.value.code == ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE

    confirmed_first = procurement.confirm_matching_setting(
        tenant,
        MatchingConfirm(company_id=first["id"], reason="Verified first company procurement requirements"),
        actor=actor,
    )
    confirmed_second = procurement.confirm_matching_setting(
        tenant,
        MatchingConfirm(company_id=second["id"], reason="Verified second company procurement requirements"),
        actor=actor,
    )
    assert first_policy.confirmed is False and confirmed_first.confirmed is True
    assert second_policy.confirmed is False and confirmed_second.confirmed is True
    with tenant_session(tenant, actor) as session:
        assert procurement.matching_required(session, tenant, company_id=first["id"]) is True
        assert procurement.matching_required(session, tenant, company_id=second["id"]) is False
        assert procurement.matching_required(session, tenant) is True

    procurement.set_matching_setting(
        tenant,
        MatchingSet(company_id=first["id"], requires_matching=False),
        actor=actor,
    )
    with pytest.raises(AppError) as stale_confirmation:
        with tenant_session(tenant, actor) as session:
            procurement.matching_required(session, tenant, company_id=first["id"])
    assert stale_confirmation.value.code == ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE

    with admin_session() as session:
        tenant_facts = next(fact for fact in _facts(session.connection()) if fact.tenant_id == tenant)
    assert tenant_facts.company_matching_policy_count == 2
    assert tenant_facts.company_matching_confirmation_count == 2
    assert tenant_facts.companies_missing_company_matching_policy == 0
    assert tenant_facts.company_matching_policy_not_currently_confirmed_count == 1
    assert tenant_facts.company_matching_stale_confirmation_count == 1
    assert tenant_facts.company_matching_invalid_confirmation_actor_count == 0
    assert tenant_facts.company_matching_non_company_owner_count == 0


def test_company_matching_database_rejects_non_company_scope(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    first = company_books["first"]
    today = company_books["today"]
    business_unit, _ = organisation.create_unit(
        tenant,
        UnitCreate(
            unit_type="BUSINESS_UNIT",
            code="BU-MATCH",
            name="Not a company",
            parent_unit_id=first["id"],
            effective_from=today,
        ),
        actor=actor,
    )
    with pytest.raises(AppError) as invalid_owner:
        procurement.set_matching_setting(
            tenant,
            MatchingSet(company_id=business_unit.id, requires_matching=True),
            actor=actor,
        )
    assert invalid_owner.value.code == ErrorCode.ORG_PARENT_INVALID


def test_company_purchase_order_approval_and_receipt_use_exact_company_scope(
    company_books,
) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    first = company_books["first"]
    today = company_books["today"]
    order = procurement.create_order(
        tenant,
        OrderCreate(
            company_id=first["id"],
            order_no="CO-PO-10",
            party_code="SUPP-ORG",
            order_date=today,
            lines=[
                OrderLineIn(
                    description="Company-specific expense",
                    account_code=first["expense"],
                    quantity=D("4"),
                    unit_price=D("12.50"),
                )
            ],
        ),
        actor=actor,
    )
    assert order.company_id == first["id"]
    assert order.currency == "USD"
    assert [row.id for row in procurement.list_orders(tenant, company_id=first["id"])] == [order.id]
    assert procurement.list_orders(tenant) == []

    legacy_expense = fin.create_account(
        tenant,
        AccountCreate(code="99920", name="Legacy PO expense", account_type="EXPENSE"),
        actor=actor,
    )
    legacy_order = procurement.create_order(
        tenant,
        OrderCreate(
            order_no="LEGACY-PO-PREFLIGHT",
            party_code="SUPP-ORG",
            order_date=today,
            lines=[
                OrderLineIn(
                    description="Legacy unscoped order",
                    account_code=legacy_expense.code,
                    quantity=D("1"),
                    unit_price=D("7.00"),
                )
            ],
        ),
        actor=actor,
    )
    assert legacy_order.company_id is None
    with admin_session() as session:
        tenant_facts = next(fact for fact in _facts(session.connection()) if fact.tenant_id == tenant)
    assert tenant_facts.purchase_order_count == 2
    assert tenant_facts.company_purchase_order_count == 1
    assert tenant_facts.company_purchase_order_past_draft_count == 0
    assert tenant_facts.company_purchase_order_approved_count == 0
    assert tenant_facts.company_purchase_order_closed_count == 0
    assert tenant_facts.legacy_purchase_order_count == 1
    assert tenant_facts.purchase_order_count == (
        tenant_facts.company_purchase_order_count + tenant_facts.legacy_purchase_order_count
    )
    assert tenant_facts.purchase_order_line_account_scope_mismatch_count == 0
    assert tenant_facts.invoice_match_scope_mismatch_count == 0

    with pytest.raises(DBAPIError) as database_account_scope:
        with admin_session() as session:
            session.execute(
                text(
                    "UPDATE prc.purchase_order_line SET account_id = "
                    "(SELECT id FROM fin.account WHERE tenant_id = :tenant AND code = :other_account) "
                    "WHERE tenant_id = :tenant AND order_id = :order"
                ),
                {"tenant": tenant, "other_account": company_books["second"]["expense"], "order": order.id},
            )
    assert "ORG-ACCOUNT-COMPANY-CONFLICT" in str(database_account_scope.value)

    approval.set_policy(
        tenant,
        PolicySet(
            action_kind=ActionKind.PURCHASE_ORDER,
            company_id=first["id"],
            threshold_amount=D("0"),
            currency="USD",
            approver_permission=Permission.APPROVAL_DECIDE.value,
            effective_from=today,
        ),
        actor=actor,
    )
    request = approval.request(
        tenant,
        RequestCreate(
            action_kind=ActionKind.PURCHASE_ORDER,
            company_id=first["id"],
            subject_id=order.id,
            amount=D("50"),
            currency="USD",
        ),
        actor=actor,
    )
    checker_row, _ = bootstrap_owner(
        tenant_id=tenant,
        email=f"checker-{tenant.hex[:12]}@company-po.test",
        display_name="Company PO checker",
    )
    checker = Principal(
        tenant_id=tenant,
        user_id=checker_row.id,
        email=checker_row.email,
        roles=actor.roles,
        permissions=actor.permissions,
        actor_type=actor.actor_type,
    )
    approval.approve(tenant, request.id, actor=checker)
    released = procurement.approve_order(tenant, order.order_no, company_id=first["id"], actor=actor)
    assert released.status == "APPROVED"

    before_company_release_refusals = _company_scope_write_snapshot(tenant)
    with pytest.raises(AppError) as blocked_company_write_off:
        grir.write_off(
            tenant,
            order_no=order.order_no,
            line_no=1,
            quantity=D("1"),
            written_off_on=today,
            reason="company release gate test",
            actor=actor,
        )
    assert blocked_company_write_off.value.code == ErrorCode.PROC_GRIR_WRITE_OFF_INVALID
    assert "ADR-0058" in blocked_company_write_off.value.detail

    with pytest.raises(AppError) as blocked_company_catch_up:
        grir.catch_up(
            tenant,
            lines=[grir.CatchUpRequest(order_no=order.order_no, line_no=1)],
            accrued_on=today,
            reason="company catch-up gate test",
            actor=actor,
        )
    assert blocked_company_catch_up.value.code == ErrorCode.PROC_GRIR_CATCH_UP_INVALID
    assert "ADR-0058" in blocked_company_catch_up.value.detail

    with tenant_session(tenant, actor) as session:
        line_id = session.execute(
            text(
                "SELECT id FROM prc.purchase_order_line "
                "WHERE tenant_id = :tenant AND order_id = :order AND line_no = 1"
            ),
            {"tenant": tenant, "order": order.id},
        ).scalar_one()

    with pytest.raises(DBAPIError) as blocked_direct_company_write_off:
        with tenant_session(tenant, actor) as session:
            session.execute(
                text(
                    "INSERT INTO prc.gr_ir_write_off "
                    "(id, tenant_id, order_line_id, kind, quantity, unit_price, amount, written_off_on, "
                    "reason, entry_id, created_by) "
                    "VALUES (:id, :tenant, :line, 'WRITE_OFF', 1, 12.5, 12.5, :today, "
                    "'direct company release test', :entry, :actor)"
                ),
                {
                    "id": uuid.uuid4(),
                    "tenant": tenant,
                    "line": line_id,
                    "today": today,
                    "entry": uuid.uuid4(),
                    "actor": actor.user_id,
                },
            )
    assert "ORG-ACCOUNT-COMPANY-CONFLICT" in str(blocked_direct_company_write_off.value)

    with pytest.raises(DBAPIError) as blocked_direct_company_restore:
        with tenant_session(tenant, actor) as session:
            session.execute(
                text(
                    "INSERT INTO prc.gr_ir_write_off "
                    "(id, tenant_id, order_line_id, kind, restores_id, quantity, unit_price, amount, "
                    "written_off_on, reason, entry_id, created_by) "
                    "VALUES (:id, :tenant, :line, 'RESTORE', :restore, 1, 12.5, 12.5, :today, "
                    "'direct company restore test', :entry, :actor)"
                ),
                {
                    "id": uuid.uuid4(),
                    "tenant": tenant,
                    "line": line_id,
                    "restore": uuid.uuid4(),
                    "today": today,
                    "entry": uuid.uuid4(),
                    "actor": actor.user_id,
                },
            )
    assert "ORG-ACCOUNT-COMPANY-CONFLICT" in str(blocked_direct_company_restore.value)

    with pytest.raises(DBAPIError) as blocked_direct_company_catch_up:
        with tenant_session(tenant, actor) as session:
            session.execute(
                text(
                    "INSERT INTO prc.gr_ir_catch_up "
                    "(id, tenant_id, batch_id, order_line_id, quantity, unit_price, amount, accrued_on, "
                    "reason, entry_id, created_by) "
                    "VALUES (:id, :tenant, :batch, :line, 1, 12.5, 12.5, :today, "
                    "'direct company catch-up test', :entry, :actor)"
                ),
                {
                    "id": uuid.uuid4(),
                    "tenant": tenant,
                    "batch": uuid.uuid4(),
                    "line": line_id,
                    "today": today,
                    "entry": uuid.uuid4(),
                    "actor": actor.user_id,
                },
            )
    assert "ORG-ACCOUNT-COMPANY-CONFLICT" in str(blocked_direct_company_catch_up.value)

    receipt = ReceiptCreate(
        receipt_no="CO-REC-10",
        received_on=today,
        lines=[ReceiptLineIn(order_line_no=1, quantity=D("1"))],
    )
    received = procurement.record_receipt(
        tenant, order.order_no, receipt, company_id=first["id"], actor=actor
    )
    assert received.company_id == first["id"]
    assert received.entry_id is None  # no company GR/IR account is declared; never inherit tenant settings

    direct_receipt_id = uuid.uuid4()
    with tenant_session(tenant, actor) as session:
        session.execute(
            text(
                "INSERT INTO prc.goods_receipt "
                "(id, tenant_id, order_id, receipt_no, received_on, received_by, company_id, created_by) "
                "VALUES (:id, :tenant, :order, 'CO-REC-DB', :today, :actor, :company, :actor)"
            ),
            {
                "id": direct_receipt_id,
                "tenant": tenant,
                "order": order.id,
                "today": today,
                "actor": actor.user_id,
                "company": first["id"],
            },
        )
    with admin_session() as session:
        receipt_row = session.execute(
            text("SELECT company_id, entry_id FROM prc.goods_receipt WHERE id = :id"),
            {"id": direct_receipt_id},
        ).one()
    assert receipt_row.company_id == first["id"] and receipt_row.entry_id is None
    after_company_receipts = _company_scope_write_snapshot(tenant)
    assert after_company_receipts[:4] == before_company_release_refusals[:4]
    assert after_company_receipts[4] == before_company_release_refusals[4] + 2


def test_company_grir_control_is_explicit_company_owned_and_never_falls_back(
    company_books,
) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    first = company_books["first"]
    second = company_books["second"]

    account = fin.create_account(
        tenant,
        AccountCreate(code="80109", name="Company GR/IR", account_type="LIABILITY"),
        actor=actor,
    )
    company_service.assign_company_accounts(tenant, first["id"], [account.id], actor=actor)
    declared = grir.declare_company(tenant, first["id"], account_code=account.code, actor=actor)
    assert declared.declared is True
    assert declared.account_code == account.code
    assert grir.read_company_settings(tenant, first["id"]).account_id == account.id
    assert grir.read_company_settings(tenant, second["id"]).declared is False
    assert grir.read_settings(tenant).declared is False

    today = company_books["today"]
    config, _, _, _ = company_service.get_configuration_status(tenant, first["id"], effective_on=today)
    company_service.confirm_configuration(
        tenant, first["id"], config.id, "Confirm the GR/IR account assignment for this test", actor=actor
    )
    _create_company_period(tenant, actor, first["id"], today, starts_on=today.replace(day=1))
    with pytest.raises(AppError) as blocked_company_grir_journal:
        fin.post_entry(
            tenant,
            JournalEntryCreate(
                company_id=first["id"],
                entry_date=today,
                currency="USD",
                description="Manual posting directly to company GR/IR is disabled",
                lines=[
                    JournalLineIn(account_code=first["expense"], debit=D("10")),
                    JournalLineIn(account_code=account.code, credit=D("10")),
                ],
            ),
            actor=actor,
        )
    assert blocked_company_grir_journal.value.code == ErrorCode.PROC_GRIR_ACCOUNT_INVALID

    with pytest.raises(AppError) as wrong_company_account:
        grir.declare_company(tenant, first["id"], account_code=str(second["ap_control"]), actor=actor)
    assert wrong_company_account.value.code == ErrorCode.FIN_ACCOUNT_UNKNOWN

    with pytest.raises(DBAPIError) as direct_cross_company_insert:
        with tenant_session(tenant, actor) as session:
            session.execute(
                text(
                    "INSERT INTO prc.company_control_account "
                    "(tenant_id, company_id, kind, account_id, declared_by) "
                    "SELECT :tenant, :company, 'GR_IR', a.id, :actor "
                    "FROM fin.account a WHERE a.tenant_id = :tenant AND a.code = :account_code"
                ),
                {
                    "tenant": tenant,
                    "company": first["id"],
                    "actor": actor.user_id,
                    "account_code": second["ap_control"],
                },
            )
    assert "ORG-ACCOUNT-COMPANY-CONFLICT" in str(direct_cross_company_insert.value)

    withdrawn = grir.declare_company(tenant, first["id"], account_code=None, actor=actor)
    assert withdrawn.declared is False


def test_legacy_receipts_remain_unscoped_after_company_scope_columns(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    today = company_books["today"]
    first = company_books["first"]
    legacy_expense = fin.create_account(
        tenant,
        AccountCreate(code="99910", name="Legacy procurement expense", account_type="EXPENSE"),
        actor=actor,
    )
    legacy_order = procurement.create_order(
        tenant,
        OrderCreate(
            order_no="LEGACY-PO-GRIR-SCOPE",
            party_code="SUPP-ORG",
            order_date=today,
            lines=[
                OrderLineIn(
                    description="Legacy unscoped item",
                    account_code=legacy_expense.code,
                    quantity=D("2"),
                    unit_price=D("3.00"),
                )
            ],
        ),
        actor=actor,
    )
    procurement.approve_order(tenant, legacy_order.order_no, actor=actor)
    with tenant_session(tenant, actor) as session:
        legacy_line_id = session.execute(
            text(
                "SELECT id FROM prc.purchase_order_line "
                "WHERE tenant_id = :tenant AND order_id = :order AND line_no = 1"
            ),
            {"tenant": tenant, "order": legacy_order.id},
        ).scalar_one()

    with pytest.raises(DBAPIError) as forged_write_off_scope:
        with tenant_session(tenant, actor) as session:
            session.execute(
                text(
                    "INSERT INTO prc.gr_ir_write_off "
                    "(id, tenant_id, company_id, order_line_id, kind, quantity, unit_price, amount, "
                    "written_off_on, reason, entry_id, created_by) "
                    "VALUES (:id, :tenant, :company, :line, 'WRITE_OFF', 1, 3, 3, :today, "
                    "'forged company release scope', :entry, :actor)"
                ),
                {
                    "id": uuid.uuid4(),
                    "tenant": tenant,
                    "company": first["id"],
                    "line": legacy_line_id,
                    "today": today,
                    "entry": uuid.uuid4(),
                    "actor": actor.user_id,
                },
            )
    assert "ORG-ACCOUNT-COMPANY-CONFLICT" in str(forged_write_off_scope.value)

    with pytest.raises(DBAPIError) as forged_catch_up_scope:
        with tenant_session(tenant, actor) as session:
            session.execute(
                text(
                    "INSERT INTO prc.gr_ir_catch_up "
                    "(id, tenant_id, company_id, batch_id, order_line_id, quantity, unit_price, amount, "
                    "accrued_on, reason, entry_id, created_by) "
                    "VALUES (:id, :tenant, :company, :batch, :line, 1, 3, 3, :today, "
                    "'forged company catch-up scope', :entry, :actor)"
                ),
                {
                    "id": uuid.uuid4(),
                    "tenant": tenant,
                    "company": first["id"],
                    "batch": uuid.uuid4(),
                    "line": legacy_line_id,
                    "today": today,
                    "entry": uuid.uuid4(),
                    "actor": actor.user_id,
                },
            )
    assert "ORG-ACCOUNT-COMPANY-CONFLICT" in str(forged_catch_up_scope.value)

    legacy_receipt = procurement.record_receipt(
        tenant,
        legacy_order.order_no,
        ReceiptCreate(
            receipt_no="LEGACY-GRN-GRIR-SCOPE",
            received_on=today,
            lines=[ReceiptLineIn(order_line_no=1, quantity=D("1"))],
        ),
        actor=actor,
    )
    assert legacy_receipt.company_id is None
    with admin_session() as session:
        tenant_facts = next(fact for fact in _facts(session.connection()) if fact.tenant_id == tenant)
    assert tenant_facts.goods_receipt_count == 1
    assert tenant_facts.company_goods_receipt_count == 0
    assert tenant_facts.legacy_goods_receipt_count == 1
    assert tenant_facts.goods_receipt_count == (
        tenant_facts.company_goods_receipt_count + tenant_facts.legacy_goods_receipt_count
    )
    assert tenant_facts.goods_receipt_missing_tenant_order_count == 0
    assert tenant_facts.receipt_scope_mismatch_count == 0
    assert tenant_facts.procurement_non_company_owner_count == 0
    assert tenant_facts.goods_receipt_line_count == 1
    assert tenant_facts.company_receipt_line_count == 0
    assert tenant_facts.legacy_receipt_line_count == 1
    assert tenant_facts.goods_receipt_line_count == (
        tenant_facts.company_receipt_line_count + tenant_facts.legacy_receipt_line_count
    )
    assert tenant_facts.goods_receipt_line_missing_tenant_parent_count == 0
    assert tenant_facts.receipt_line_scope_mismatch_count == 0
    assert tenant_facts.gr_ir_release_missing_tenant_parent_count == 0
    assert tenant_facts.gr_ir_release_scope_mismatch_count == 0
    assert tenant_facts.gr_ir_catch_up_missing_tenant_parent_count == 0
    assert tenant_facts.gr_ir_catch_up_scope_mismatch_count == 0
    assert tenant_facts.gr_ir_restore_missing_tenant_target_count == 0
    assert tenant_facts.gr_ir_restore_parent_mismatch_count == 0
    assert tenant_facts.company_gr_ir_control_scope_mismatch_count == 0
    assert tenant_facts.company_gr_ir_control_company_type_mismatch_count == 0
    assert tenant_facts.tenant_gr_ir_control_missing_tenant_account_count == 0
    assert tenant_facts.tenant_gr_ir_control_accounts_legacy == 0

    with pytest.raises(DBAPIError) as mismatched_receipt_scope:
        with tenant_session(tenant, actor) as session:
            session.execute(
                text(
                    "INSERT INTO prc.goods_receipt "
                    "(id, tenant_id, company_id, order_id, receipt_no, received_on, received_by) "
                    "VALUES (:id, :tenant, :company, :order, 'WRONG-COMPANY-GRN', :today, :actor)"
                ),
                {
                    "id": uuid.uuid4(),
                    "tenant": tenant,
                    "company": first["id"],
                    "order": legacy_order.id,
                    "today": today,
                    "actor": actor.user_id,
                },
            )
    assert "receipt company scope must exactly match its purchase order" in str(
        mismatched_receipt_scope.value
    )

    company_grir_account = fin.create_account(
        tenant,
        AccountCreate(code="8110", name="Company-specific GR/IR", account_type="LIABILITY"),
        actor=actor,
    )
    company_service.assign_company_accounts(tenant, first["id"], [company_grir_account.id], actor=actor)
    grir.declare_company(tenant, first["id"], account_code=company_grir_account.code, actor=actor)
    with admin_session() as session:
        tenant_facts = next(fact for fact in _facts(session.connection()) if fact.tenant_id == tenant)
    assert tenant_facts.company_gr_ir_control_count == 1
    assert tenant_facts.company_gr_ir_control_scope_mismatch_count == 0
    assert tenant_facts.company_gr_ir_control_company_type_mismatch_count == 0
    # The company leg proof must not treat a legacy unscoped receipt as a source in this company's books.
    with tenant_session(tenant, actor) as session:
        legacy_receipt_company_value = session.execute(
            text("SELECT prc.gr_ir_expected_company(:tenant, :company, 'PRC_RECEIPT', :receipt)"),
            {
                "tenant": tenant,
                "company": first["id"],
                "receipt": legacy_receipt.id,
            },
        ).scalar_one()
    assert legacy_receipt_company_value is None

    tenant_lines, tenant_total = grir.open_schedule(tenant, as_of=today)
    company_lines, company_total = grir.open_schedule(tenant, as_of=today, company_id=first["id"])
    second_company_lines, second_company_total = grir.open_schedule(
        tenant, as_of=today, company_id=company_books["second"]["id"]
    )
    assert [line.order_no for line in tenant_lines] == [legacy_order.order_no]
    assert tenant_total == D("3.0000")
    assert company_lines == [] and company_total == D("0")
    assert second_company_lines == [] and second_company_total == D("0")

    company_reconciliation = grir.reconcile(tenant, as_of=today, company_id=first["id"])
    second_reconciliation = grir.reconcile(tenant, as_of=today, company_id=company_books["second"]["id"])
    assert company_reconciliation.declared is True
    assert company_reconciliation.agrees is True
    assert company_reconciliation.schedule_value == company_reconciliation.ledger_balance == D("0")
    assert second_reconciliation.declared is False
    assert second_reconciliation.agrees is False


def test_company_grir_accrual_draft_uses_exact_account_currency_and_period(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    today = company_books["today"]
    company = company_books["first"]

    tenant_grir = fin.create_account(
        tenant,
        AccountCreate(code="91090", name="Legacy tenant GR/IR", account_type="LIABILITY"),
        actor=actor,
    )
    grir.declare(tenant, account_code=tenant_grir.code, actor=actor)
    company_grir = fin.create_account(
        tenant,
        AccountCreate(code="91091", name="Company GR/IR", account_type="LIABILITY"),
        actor=actor,
    )
    company_service.assign_company_accounts(tenant, company["id"], [company_grir.id], actor=actor)

    with tenant_session(tenant, actor) as session:
        expense_id = session.execute(
            text("SELECT id FROM fin.account WHERE tenant_id = :tenant AND code = :code"),
            {"tenant": tenant, "code": company["expense"]},
        ).scalar_one()
        unaccrued = grir.build_receipt_accrual(
            session,
            tenant_id=tenant,
            receipt_id=uuid.uuid4(),
            receipt_no="COMPANY-ACCRUAL-NO-DECLARATION",
            received_on=today,
            lines=[(expense_id, D("12.50"), "company test goods")],
            actor=actor,
            correlation_id=None,
            company_id=company["id"],
        )
        assert unaccrued is None  # no tenant GR/IR fallback; the receipt can be accrued by later catch-up

    grir.declare_company(tenant, company["id"], account_code=company_grir.code, actor=actor)
    period_id = _create_company_period(tenant, actor, company["id"], today, starts_on=today.replace(day=1))
    with tenant_session(tenant, actor) as session:
        expense_id = session.execute(
            text("SELECT id FROM fin.account WHERE tenant_id = :tenant AND code = :code"),
            {"tenant": tenant, "code": company["expense"]},
        ).scalar_one()
        second_expense_id = session.execute(
            text("SELECT id FROM fin.account WHERE tenant_id = :tenant AND code = :code"),
            {"tenant": tenant, "code": company_books["second"]["expense"]},
        ).scalar_one()
        with pytest.raises(AppError) as cross_company_line:
            grir.build_receipt_accrual(
                session,
                tenant_id=tenant,
                receipt_id=uuid.uuid4(),
                receipt_no="COMPANY-ACCRUAL-CROSS-COMPANY-LINE",
                received_on=today,
                lines=[(second_expense_id, D("12.50"), "wrong company's goods")],
                actor=actor,
                correlation_id=None,
                company_id=company["id"],
            )
        assert cross_company_line.value.code == ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT

        entry = grir.build_receipt_accrual(
            session,
            tenant_id=tenant,
            receipt_id=uuid.uuid4(),
            receipt_no="COMPANY-ACCRUAL-DRAFT",
            received_on=today,
            lines=[(expense_id, D("12.50"), "company test goods")],
            actor=actor,
            correlation_id=None,
            company_id=company["id"],
        )
        assert entry is not None
        assert entry.company_id == company["id"]
        assert entry.period_id == period_id
        assert entry.currency == "USD"
        assert entry.status == "DRAFT"
        legs = session.execute(
            text(
                "SELECT a.code, l.debit, l.credit FROM fin.journal_line l "
                "JOIN fin.account a ON a.tenant_id = l.tenant_id AND a.id = l.account_id "
                "WHERE l.tenant_id = :tenant AND l.entry_id = :entry ORDER BY l.line_no"
            ),
            {"tenant": tenant, "entry": entry.id},
        ).all()
        assert [(row.code, Decimal(row.debit), Decimal(row.credit)) for row in legs] == [
            (company["expense"], D("12.5000"), D("0.0000")),
            (company_grir.code, D("0.0000"), D("12.5000")),
        ]


def test_company_receipt_service_posts_exact_scope_accrual_and_reconciles(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    today = company_books["today"]
    company = company_books["first"]

    grir_account = fin.create_account(
        tenant,
        AccountCreate(code="91092", name="Company receipt GR/IR", account_type="LIABILITY"),
        actor=actor,
    )
    company_service.assign_company_accounts(tenant, company["id"], [grir_account.id], actor=actor)
    grir.declare_company(tenant, company["id"], account_code=grir_account.code, actor=actor)
    config, _, _, _ = company_service.get_configuration_status(tenant, company["id"], effective_on=today)
    company_service.confirm_configuration(
        tenant, company["id"], config.id, "Confirm receipt accrual accounts", actor=actor
    )
    _create_company_period(tenant, actor, company["id"], today, starts_on=today.replace(day=1))

    order = procurement.create_order(
        tenant,
        OrderCreate(
            company_id=company["id"],
            order_no="CO-GRIR-AUTO-1",
            party_code="SUPP-ORG",
            order_date=today,
            lines=[
                OrderLineIn(
                    description="Company receipt accrual test",
                    account_code=company["expense"],
                    quantity=D("2"),
                    unit_price=D("12.50"),
                )
            ],
        ),
        actor=actor,
    )
    procurement.approve_order(tenant, order.order_no, company_id=company["id"], actor=actor)
    receipt = procurement.record_receipt(
        tenant,
        order.order_no,
        ReceiptCreate(
            receipt_no="CO-GRIR-AUTO-GRN-1",
            received_on=today,
            lines=[ReceiptLineIn(order_line_no=1, quantity=D("1"))],
        ),
        company_id=company["id"],
        actor=actor,
    )
    assert receipt.company_id == company["id"]
    assert receipt.entry_id is not None and receipt.entry_no is not None

    with tenant_session(tenant, actor) as session:
        entry = session.execute(
            text(
                "SELECT company_id, entry_date, currency, status, source_type, source_id "
                "FROM fin.journal_entry WHERE tenant_id = :tenant AND id = :entry"
            ),
            {"tenant": tenant, "entry": receipt.entry_id},
        ).one()
        assert entry.company_id == company["id"]
        assert entry.entry_date == today
        assert entry.currency == "USD"
        assert entry.status == "POSTED"
        assert entry.source_type == "PRC_RECEIPT"
        assert entry.source_id == str(receipt.id)
        legs = session.execute(
            text(
                "SELECT a.company_id, a.code, l.debit, l.credit "
                "FROM fin.journal_line l JOIN fin.account a "
                "ON a.tenant_id = l.tenant_id AND a.id = l.account_id "
                "WHERE l.tenant_id = :tenant AND l.entry_id = :entry ORDER BY l.line_no"
            ),
            {"tenant": tenant, "entry": receipt.entry_id},
        ).all()
    assert [(row.company_id, row.code, D(row.debit), D(row.credit)) for row in legs] == [
        (company["id"], company["expense"], D("12.5000"), D("0.0000")),
        (company["id"], grir_account.code, D("0.0000"), D("12.5000")),
    ]
    reconciliation = grir.reconcile(tenant, as_of=today, company_id=company["id"])
    assert reconciliation.declared is True
    assert reconciliation.agrees is True
    assert reconciliation.ledger_balance == D("-12.5000")
    assert reconciliation.schedule_value == D("12.5000")
    assert reconciliation.difference == D("0.0000")


def test_company_statements_use_exact_company_projection_and_legacy_reports_exclude_it(
    company_books,
) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    today = company_books["today"]
    first = company_books["first"]
    second = company_books["second"]

    reporting.create_section(
        tenant,
        SectionCreate(statement="PL", code="PL-ORG-INC", name="Revenue", side="CREDIT", sort_order=10),
        actor=actor,
    )
    reporting.create_section(
        tenant,
        SectionCreate(statement="PL", code="PL-ORG-EXP", name="Expenses", side="DEBIT", sort_order=20),
        actor=actor,
    )
    reporting.create_section(
        tenant,
        SectionCreate(
            statement="BS",
            code="BS-ORG-CASH",
            name="Cash",
            side="DEBIT",
            sort_order=10,
            cashflow_category="OPERATING",
        ),
        actor=actor,
    )
    cash_accounts = {}
    for company, suffix in ((first, "10"), (second, "20")):
        cash = fin.create_account(
            tenant,
            AccountCreate(code=f"81{suffix}04", name=f"Cash {suffix}", account_type="ASSET"),
            actor=actor,
        )
        company_service.assign_company_accounts(tenant, company["id"], [cash.id], actor=actor)
        config, _, _, _ = company_service.get_configuration_status(tenant, company["id"], effective_on=today)
        company_service.confirm_configuration(
            tenant, company["id"], config.id, "Confirm added cash account for report test", actor=actor
        )
        cash_accounts[str(company["id"])] = cash
        reporting.set_mapping(
            tenant,
            MappingSet(account_code=company["income"], section_code="PL-ORG-INC"),
            actor=actor,
        )
        reporting.set_mapping(
            tenant,
            MappingSet(account_code=company["expense"], section_code="PL-ORG-EXP"),
            actor=actor,
        )
        reporting.set_mapping(
            tenant,
            MappingSet(account_code=cash.code, section_code="BS-ORG-CASH"),
            actor=actor,
        )
        _create_company_period(tenant, actor, company["id"], today, starts_on=today.replace(day=1))

    for company, currency, expense, cash in (
        (first, "USD", "10", "5"),
        (second, "BDT", "20", "10"),
    ):
        fin.post_entry(
            tenant,
            JournalEntryCreate(
                company_id=company["id"],
                entry_date=today,
                currency=currency,
                description=f"Scoped company {company['id']} report fixture",
                lines=[
                    JournalLineIn(account_code=company["expense"], debit=D(expense)),
                    JournalLineIn(account_code=cash_accounts[str(company["id"])].code, debit=D(cash)),
                    JournalLineIn(account_code=company["income"], credit=D(str(int(expense) + int(cash)))),
                ],
            ),
            actor=actor,
        )

    first_report = reporting.profit_and_loss(tenant, start=today, end=today, company_id=first["id"])
    second_report = reporting.profit_and_loss(tenant, start=today, end=today, company_id=second["id"])
    legacy_report = reporting.profit_and_loss(tenant, start=today, end=today)
    first_trial_balance = fin.trial_balance(tenant, today, company_id=first["id"])
    second_trial_balance = fin.trial_balance(tenant, today, company_id=second["id"])
    legacy_trial_balance = fin.trial_balance(tenant, today)
    assert first_trial_balance.company_id == first["id"]
    assert first_trial_balance.currency == "USD"
    assert (first_trial_balance.total_debit, first_trial_balance.total_credit) == (D("15.0000"), D("15.0000"))
    assert second_trial_balance.company_id == second["id"]
    assert (second_trial_balance.total_debit, second_trial_balance.total_credit) == (
        D("30.0000"),
        D("30.0000"),
    )
    assert legacy_trial_balance.company_id is None
    assert legacy_trial_balance.total_debit == legacy_trial_balance.total_credit == D("0")
    assert first_report.company_id == first["id"]
    assert first_report.currency == "USD"
    assert first_report.net_result == D("5.0000")
    assert second_report.company_id == second["id"]
    assert second_report.currency == "BDT"
    assert second_report.net_result == D("10.0000")
    assert legacy_report.company_id is None
    assert legacy_report.net_result == D("0")

    projection_check = reporting.verify_projection(tenant, as_of=today)
    assert projection_check.consistent is True
    assert projection_check.company_projections_checked == 2
    assert projection_check.company_projection_rows > 0

    with tenant_session(tenant, actor) as session:
        assert (
            session.execute(
                text("SELECT count(*) FROM fin.verify_account_company_rollup(:tenant, :company, :as_of)"),
                {"tenant": tenant, "company": first["id"], "as_of": today},
            ).scalar_one()
            == 0
        )
        assert (
            session.execute(
                text("SELECT count(*) FROM fin.verify_account_rollup(:tenant, :as_of)"),
                {"tenant": tenant, "as_of": today},
            ).scalar_one()
            == 0
        )
