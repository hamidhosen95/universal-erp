"""Company-scoped finance behavior against PostgreSQL (E48 / ORG-01).

This integration proof exercises effective company currency, declared controls, company-owned line
accounts, generated journal scope, and the exact-confirmation posting gate while retaining tenant RLS.
"""

from __future__ import annotations

import calendar
import datetime
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.finance import ap, ar
from app.finance import service as fin
from app.finance.schemas import (
    AccountCreate,
    ApDocumentCreate,
    ArDocumentCreate,
    ArLineIn,
    JournalEntryCreate,
    JournalLineIn,
    PartyCreate,
    PeriodCreate,
)
from app.platform.clock import tenant_business_date
from app.platform.db.engine import admin_session
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.identity.service import bootstrap_owner
from app.platform.organisation import company_service, service as organisation
from app.platform.organisation.schemas import CompanyConfigurationWrite, UnitCreate

pytestmark = pytest.mark.integration

D = Decimal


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


def test_scoped_ar_ap_use_company_currency_controls_accounts_and_journals(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    today = company_books["today"]
    first = company_books["first"]
    second = company_books["second"]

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

    with tenant_session(tenant, actor) as session:
        journal_companies = session.execute(
            text(
                "SELECT d.company_id AS document_company, j.company_id AS journal_company "
                "FROM fin.ar_document d JOIN fin.journal_entry j "
                "ON j.tenant_id = d.tenant_id AND j.id = d.entry_id "
                "WHERE d.tenant_id = :tenant AND d.id = :invoice "
                "UNION ALL "
                "SELECT d.company_id, j.company_id FROM fin.ap_document d JOIN fin.journal_entry j "
                "ON j.tenant_id = d.tenant_id AND j.id = d.entry_id "
                "WHERE d.tenant_id = :tenant AND d.id = :bill"
            ),
            {"tenant": tenant, "invoice": invoice.id, "bill": bill.id},
        ).all()
    assert len(journal_companies) == 2
    assert all(row.document_company == row.journal_company for row in journal_companies)
    assert {row.document_company for row in journal_companies} == {first["id"], second["id"]}


def test_scoped_manual_journal_requires_current_company_confirmation(company_books) -> None:  # type: ignore[no-untyped-def]
    tenant = company_books["tenant"]
    actor = company_books["actor"]
    first = company_books["first"]
    second = company_books["second"]
    today = company_books["today"]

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
    entry = fin.post_entry(tenant, command, actor=actor)
    assert entry.status == "POSTED"
    assert entry.company_id == first["id"]

    # A changed account set invalidates the exact configuration snapshot confirmed above.
    extra = fin.create_account(
        tenant,
        AccountCreate(code="81004", name="New scoped account", account_type="EXPENSE"),
        actor=actor,
    )
    company_service.assign_company_accounts(tenant, first["id"], [extra.id], actor=actor)

    with pytest.raises(AppError) as stale_confirmation:
        fin.post_entry(
            tenant, command.model_copy(update={"description": "Stale confirmation attempt"}), actor=actor
        )
    assert stale_confirmation.value.code == ErrorCode.ORG_COMPANY_UNCONFIRMED
