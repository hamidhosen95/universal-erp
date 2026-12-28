"""Native PostgreSQL proofs for E49 sequence configuration, allocation, and reasoned-gap replay."""

from __future__ import annotations

import datetime
import importlib.util
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.finance import numbering
from app.finance.schemas import (
    NumberingGapRead,
    NumberingGapSkip,
    NumberingSequenceCreate,
    NumberingSequenceShapeUpdate,
)
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.identity.service import bootstrap_owner
from app.platform.organisation.schemas import UnitCreate
from app.platform.organisation.service import create_unit

pytestmark = pytest.mark.integration


def _human(tenant_id: uuid.UUID) -> Principal:
    owner, _ = bootstrap_owner(
        tenant_id=tenant_id,
        email=f"numbering-{uuid.uuid4().hex[:12]}@test.invalid",
        display_name="Numbering owner",
    )
    from app.platform.identity.permissions import Permission

    return Principal(
        tenant_id=tenant_id,
        user_id=owner.id,
        email=owner.email,
        roles=("OWNER",),
        permissions=frozenset(Permission),
        actor_type="HUMAN",
    )


def _company(tenant_id: uuid.UUID, actor: Principal) -> uuid.UUID:
    today = datetime.date.today()
    suffix = uuid.uuid4().hex[:8].upper()
    group, _ = create_unit(
        tenant_id,
        UnitCreate(unit_type="GROUP", code=f"GR-{suffix}", name="Group", effective_from=today),
        actor=actor,
    )
    entity, _ = create_unit(
        tenant_id,
        UnitCreate(
            unit_type="LEGAL_ENTITY",
            code=f"LE-{suffix}",
            name="Legal entity",
            parent_unit_id=group.id,
            effective_from=today,
        ),
        actor=actor,
    )
    company, _ = create_unit(
        tenant_id,
        UnitCreate(
            unit_type="COMPANY",
            code=f"CO-{suffix}",
            name="Company",
            parent_unit_id=entity.id,
            effective_from=today,
        ),
        actor=actor,
    )
    return company.id


def test_company_sequence_create_list_and_pre_use_shape_update(migrated: None, tenant: uuid.UUID) -> None:
    actor = _human(tenant)
    company_id = _company(tenant, actor)
    created = numbering.create_sequence(
        tenant,
        NumberingSequenceCreate(
            company_id=company_id,
            document_type="PURCHASE_ORDER",
            prefix="PO-",
            padding=6,
        ),
        actor=actor,
    )
    assert created.company_id == company_id
    assert created.document_type == "PURCHASE_ORDER"
    assert created.next_value == 1
    assert created.gap_policy == "CONTROLLED"

    listed = numbering.list_sequences(tenant, company_id=company_id)
    assert [sequence.id for sequence in listed] == [created.id]

    changed = numbering.update_sequence_shape(
        tenant,
        company_id,
        "PURCHASE_ORDER",
        NumberingSequenceShapeUpdate(
            prefix="ORDER-",
            padding=8,
            expected_version=created.version,
            reason="Align the approved order numbering format",
        ),
        actor=actor,
    )
    assert changed.prefix == "ORDER-"
    assert changed.padding == 8
    assert changed.version == created.version + 1
    assert numbering.list_sequences(tenant, company_id=company_id)[0].version == changed.version


def test_supplier_bill_allocations_serialize_without_duplicates_or_lost_values(
    migrated: None, tenant: uuid.UUID
) -> None:
    actor = _human(tenant)
    company_id = _company(tenant, actor)
    sequence = numbering.create_sequence(
        tenant,
        NumberingSequenceCreate(
            company_id=company_id,
            document_type="SUPPLIER_BILL",
            prefix="AP-",
            padding=4,
        ),
        actor=actor,
    )

    writers = 6
    start = Barrier(writers)

    def allocate_once() -> str:
        start.wait(timeout=15)
        with tenant_session(tenant, actor) as session:
            return numbering.allocate_document_number(session, tenant, company_id, "SUPPLIER_BILL")

    with ThreadPoolExecutor(max_workers=writers) as pool:
        allocated = list(pool.map(lambda _: allocate_once(), range(writers)))

    assert sorted(allocated) == [f"AP-{value:04d}" for value in range(1, writers + 1)]
    with tenant_session(tenant) as session:
        next_value = session.execute(
            text("SELECT next_value FROM fin.numbering_sequence WHERE id = :sequence"),
            {"sequence": sequence.id},
        ).scalar_one()
    assert next_value == writers + 1


def test_reasoned_gap_skip_and_report_are_atomic_and_immutable(
    migrated: None,
    tenant: uuid.UUID,
    live_admin_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    actor = _human(tenant)
    company_id = _company(tenant, actor)
    sequence = numbering.create_sequence(
        tenant,
        NumberingSequenceCreate(
            company_id=company_id,
            document_type="PURCHASE_ORDER",
            prefix="PO-GAP-",
            padding=4,
        ),
        actor=actor,
    )

    request = NumberingGapSkip(
        expected_next_value=1,
        reason="Supplier requested a replacement order form",
    )
    start = Barrier(2)

    def skip_once() -> NumberingGapRead:
        start.wait(timeout=15)
        return numbering.skip_number(tenant, company_id, "PURCHASE_ORDER", request, actor=actor)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_skip = pool.submit(skip_once)
        retry_skip = pool.submit(skip_once)
        results = [first_skip.result(timeout=30), retry_skip.result(timeout=30)]

    skipped = results[0]
    assert results[0].id == results[1].id
    assert sorted(result.idempotent_replay for result in results) == [False, True]
    assert skipped.sequence_value == 1
    assert skipped.document_no == "PO-GAP-0001"
    assert skipped.reason == "Supplier requested a replacement order form"
    assert skipped.skipped_by == actor.user_id

    def gap_skip_audit_count(gap_id: uuid.UUID = skipped.id) -> int:
        with tenant_session(tenant) as session:
            return session.execute(
                text(
                    "SELECT count(*) FROM platform.audit_event "
                    "WHERE tenant_id = :tenant AND action = 'finance.numbering_sequence.gap.skip' "
                    "AND entity_type = 'fin.numbering_gap' AND entity_id = :gap_id"
                ),
                {"tenant": tenant, "gap_id": str(gap_id)},
            ).scalar_one()

    assert gap_skip_audit_count() == 1
    report = numbering.gap_report(tenant)
    assert report["gap_count"] == 1
    assert report["company_count"] == 1
    assert report["gaps"][0]["id"] == str(skipped.id)
    assert numbering.list_sequences(tenant, company_id=company_id)[0].next_value == 2

    from app.platform.tenancy.schemas import TenantCreate
    from app.platform.tenancy.service import provision_tenant

    other_tenant = provision_tenant(
        TenantCreate(
            slug=f"numbering-isolation-{uuid.uuid4().hex[:8]}",
            name="Numbering isolation tenant",
            region="bd-dhaka-1",
            created_by=uuid.uuid4(),
        )
    ).id
    assert numbering.list_gaps(other_tenant) == []
    with tenant_session(other_tenant) as session:
        assert session.execute(text("SELECT count(*) FROM fin.numbering_gap")).scalar_one() == 0

    from app.platform.jobs.handlers import gap_report
    from app.platform.notifications.service import inbox

    job_detail = gap_report(tenant)
    assert job_detail["gap_count"] == 1
    assert "gaps" not in job_detail
    gap_report(tenant)
    delivered = [
        message for message in inbox(tenant, actor.user_id) if message.template_code == "NUMBERING_GAPS"
    ]
    assert len(delivered) == 1
    assert skipped.reason not in delivered[0].subject + delivered[0].body
    assert str(skipped.skipped_by) not in delivered[0].subject + delivered[0].body
    assert skipped.reason not in str(job_detail)

    second_skip = numbering.skip_number(
        tenant,
        company_id,
        "PURCHASE_ORDER",
        NumberingGapSkip(expected_next_value=2, reason="A second revised order was withdrawn"),
        actor=actor,
    )
    newest_page = numbering.list_gaps(tenant, company_id=company_id, limit=1)
    older_page = numbering.list_gaps(tenant, company_id=company_id, limit=1, before_gap_id=newest_page[-1].id)
    assert [gap.id for gap in newest_page] == [second_skip.id]
    assert [gap.id for gap in older_page] == [skipped.id]

    third_skip = numbering.skip_number(
        tenant,
        company_id,
        "PURCHASE_ORDER",
        NumberingGapSkip(expected_next_value=3, reason="A third revised order was withdrawn"),
        actor=actor,
    )
    stable_older_page = numbering.list_gaps(
        tenant, company_id=company_id, limit=1, before_gap_id=newest_page[-1].id
    )
    assert third_skip.id not in {gap.id for gap in newest_page + older_page}
    assert [gap.id for gap in stable_older_page] == [skipped.id]
    gap_report(tenant)
    gap_report(tenant)
    updated_deliveries = [
        message for message in inbox(tenant, actor.user_id) if message.template_code == "NUMBERING_GAPS"
    ]
    assert len(updated_deliveries) == 2  # one alert for the new latest-gap key, deduped on its replay
    with pytest.raises(AppError) as invalid_cursor:
        numbering.list_gaps(tenant, company_id=company_id, before_gap_id=uuid.uuid4())
    assert invalid_cursor.value.code == ErrorCode.FIN_NUMBERING_NOT_FOUND
    another_company = _company(tenant, actor)
    with pytest.raises(AppError) as cross_company_cursor:
        numbering.list_gaps(tenant, company_id=another_company, before_gap_id=skipped.id)
    assert cross_company_cursor.value.code == ErrorCode.FIN_NUMBERING_NOT_FOUND

    free_sequence = numbering.create_sequence(
        tenant,
        NumberingSequenceCreate(
            company_id=company_id,
            document_type="SUPPLIER_BILL",
            prefix="AP-FREE-",
            padding=4,
            gap_policy="FREE",
        ),
        actor=actor,
    )
    free_gap = numbering.skip_number(
        tenant,
        company_id,
        "SUPPLIER_BILL",
        NumberingGapSkip(expected_next_value=1, reason="Supplier requested a free-policy skip"),
        actor=actor,
    )
    assert free_gap.sequence_value == 1
    assert free_gap.reason == "Supplier requested a free-policy skip"
    assert free_gap.skipped_by == actor.user_id
    free_replay = numbering.skip_number(
        tenant,
        company_id,
        "SUPPLIER_BILL",
        NumberingGapSkip(expected_next_value=1, reason="Supplier requested a free-policy skip"),
        actor=actor,
    )
    assert free_replay.id == free_gap.id and free_replay.idempotent_replay
    assert gap_skip_audit_count(free_gap.id) == 1
    with pytest.raises(AppError) as changed_free_reason:
        numbering.skip_number(
            tenant,
            company_id,
            "SUPPLIER_BILL",
            NumberingGapSkip(expected_next_value=1, reason="Changed free-policy reason"),
            actor=actor,
        )
    assert changed_free_reason.value.code == ErrorCode.CONFLICT
    assert gap_skip_audit_count(free_gap.id) == 1
    assert numbering.gap_report(tenant)["gap_count"] == 4
    assert {item.id for item in numbering.list_sequences(tenant, company_id=company_id)} >= {
        sequence.id,
        free_sequence.id,
    }

    replay = numbering.skip_number(
        tenant,
        company_id,
        "PURCHASE_ORDER",
        NumberingGapSkip(
            expected_next_value=1,
            reason="Supplier requested a replacement order form",
        ),
        actor=actor,
    )
    assert replay.id == skipped.id and replay.idempotent_replay
    assert gap_skip_audit_count() == 1

    different_actor = _human(tenant)
    with pytest.raises(AppError) as cross_actor_replay:
        numbering.skip_number(
            tenant,
            company_id,
            "PURCHASE_ORDER",
            NumberingGapSkip(
                expected_next_value=1,
                reason="Supplier requested a replacement order form",
            ),
            actor=different_actor,
        )
    assert cross_actor_replay.value.code == ErrorCode.CONFLICT
    assert gap_skip_audit_count() == 1

    unprivileged_actor = Principal(
        tenant_id=tenant,
        user_id=uuid.uuid4(),
        email="reader-without-numbering-permission@test.invalid",
        roles=(),
        permissions=frozenset(),
        actor_type="HUMAN",
    )
    before_denied_skip = numbering.list_sequences(tenant, company_id=company_id)[0].next_value
    with pytest.raises(AppError) as unauthorized_skip:
        numbering.skip_number(
            tenant,
            company_id,
            "PURCHASE_ORDER",
            NumberingGapSkip(
                expected_next_value=before_denied_skip,
                reason="Attempt from unauthorized reader",
            ),
            actor=unprivileged_actor,
        )
    assert unauthorized_skip.value.code == ErrorCode.AUTH_FORBIDDEN
    assert numbering.list_sequences(tenant, company_id=company_id)[0].next_value == before_denied_skip
    assert gap_skip_audit_count() == 1
    gaps_before_direct_denial = numbering.gap_report(tenant)["gap_count"]
    with pytest.raises(DBAPIError, match="ORG-ACTOR-INVALID"):
        with tenant_session(tenant, unprivileged_actor) as session:
            session.execute(
                text(
                    "SELECT * FROM fin.skip_document_number("
                    ":tenant, :company, 'PURCHASE_ORDER', :expected, "
                    "'Direct call from an unprivileged human')"
                ),
                {"tenant": tenant, "company": company_id, "expected": before_denied_skip},
            )
    assert numbering.list_sequences(tenant, company_id=company_id)[0].next_value == before_denied_skip
    assert numbering.gap_report(tenant)["gap_count"] == gaps_before_direct_denial
    assert gap_skip_audit_count() == 1

    with pytest.raises(AppError) as stale_counter:
        numbering.skip_number(
            tenant,
            company_id,
            "PURCHASE_ORDER",
            NumberingGapSkip(expected_next_value=1, reason="Supplier requested another revision"),
            actor=actor,
        )
    assert stale_counter.value.code == ErrorCode.CONFLICT

    with pytest.raises(DBAPIError, match="permission denied"):
        with tenant_session(tenant, actor) as session:
            session.execute(
                text("UPDATE fin.numbering_gap SET reason = 'rewritten' WHERE id = :gap"),
                {"gap": skipped.id},
            )
    with pytest.raises(DBAPIError, match="permission denied"):
        with tenant_session(tenant, actor) as session:
            session.execute(text("DELETE FROM fin.numbering_gap WHERE id = :gap"), {"gap": skipped.id})
    with pytest.raises(DBAPIError, match="permission denied"):
        with tenant_session(tenant, actor) as session:
            session.execute(
                text(
                    "INSERT INTO fin.numbering_gap "
                    "(id, tenant_id, sequence_id, company_id, document_type, sequence_value, "
                    "document_no, reason, skipped_by) "
                    "VALUES (:id, :tenant, :sequence, :company, 'PURCHASE_ORDER', 999, "
                    ":document_no, 'Forged manager reason', :actor)"
                ),
                {
                    "id": uuid.uuid4(),
                    "tenant": tenant,
                    "sequence": sequence.id,
                    "company": company_id,
                    "document_no": f"PO-GAP-{uuid.uuid4().hex[:8]}",
                    "actor": actor.user_id,
                },
            )

    assert numbering.gap_report(tenant)["gap_count"] == 4
    assert numbering.list_sequences(tenant, company_id=company_id)[0].id == sequence.id

    migration_path = (
        Path(__file__).resolve().parents[2] / "migrations" / "versions" / "0056_numbering_gaps.py"
    )
    spec = importlib.util.spec_from_file_location("numbering_gaps_migration_integration", migration_path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    monkeypatch.setenv("ERP_ALLOW_DESTRUCTIVE_DOWNGRADE", "1")
    engine = create_engine(live_admin_url, future=True)
    try:
        with pytest.raises(DBAPIError, match="FIN-NUMBERING-IMMUTABLE"):
            with engine.begin() as connection:
                connection.execute(
                    text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": str(tenant)}
                )
                connection.execute(
                    text("UPDATE fin.numbering_gap SET reason = 'privileged rewrite' WHERE id = :gap"),
                    {"gap": skipped.id},
                )
        with pytest.raises(DBAPIError, match="FIN-NUMBERING-IMMUTABLE"):
            with engine.begin() as connection:
                connection.execute(
                    text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": str(tenant)}
                )
                connection.execute(text("DELETE FROM fin.numbering_gap WHERE id = :gap"), {"gap": skipped.id})
        with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
            with pytest.raises(RuntimeError, match="Cannot downgrade 0056 while any reasoned numbering gaps"):
                migration.downgrade()
    finally:
        engine.dispose()


def test_gap_report_snapshot_is_consistent_with_a_concurrent_skip(migrated: None, tenant: uuid.UUID) -> None:
    actor = _human(tenant)
    company_id = _company(tenant, actor)
    numbering.create_sequence(
        tenant,
        NumberingSequenceCreate(
            company_id=company_id,
            document_type="PURCHASE_ORDER",
            prefix="PO-RACE-",
            padding=4,
        ),
        actor=actor,
    )
    start = Barrier(2)

    def skip() -> NumberingGapRead:
        start.wait(timeout=15)
        return numbering.skip_number(
            tenant,
            company_id,
            "PURCHASE_ORDER",
            NumberingGapSkip(expected_next_value=1, reason="Concurrency report race case"),
            actor=actor,
        )

    def report() -> dict[str, object]:
        start.wait(timeout=15)
        return numbering.gap_report(tenant)

    with ThreadPoolExecutor(max_workers=2) as pool:
        skip_future = pool.submit(skip)
        report_future = pool.submit(report)
        skipped = skip_future.result(timeout=30)
        snapshot = report_future.result(timeout=30)

    assert skipped.sequence_value == 1
    if snapshot["gap_count"] == 0:
        assert snapshot["report_key"] == "no-gaps"
        assert snapshot["gaps"] == []
    else:
        assert snapshot["gap_count"] == 1
        assert snapshot["report_key"] == str(skipped.id)
        assert len(snapshot["gaps"]) == 1
        assert snapshot["gaps"][0]["id"] == str(skipped.id)  # type: ignore[index]
