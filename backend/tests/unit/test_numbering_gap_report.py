"""Unit contract for E49.3's consistent-snapshot gap-report projection."""

from __future__ import annotations

import contextlib
import datetime
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy.sql.elements import TextClause

from app.finance import numbering
from app.platform.errors import AppError, ErrorCode


def test_gap_report_maps_one_query_snapshot_into_the_summary_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id, company_id, gap_id, actor_id = (uuid.uuid4() for _ in range(4))
    skipped_at = datetime.datetime(2026, 11, 14, tzinfo=datetime.UTC)
    row = {
        "gap_count": 1,
        "company_count": 1,
        "latest_id": gap_id,
        "gaps": [
            {
                "id": str(gap_id),
                "company_id": str(company_id),
                "document_type": "PURCHASE_ORDER",
                "sequence_value": 7,
                "document_no": "PO-000007",
                "reason": "Supplier requested a revised order",
                "skipped_by": str(actor_id),
                "skipped_at": skipped_at.isoformat(),
            }
        ],
    }

    class Result:
        def mappings(self) -> Result:
            return self

        def one(self) -> dict[str, object]:
            return row

    class Session:
        calls = 0
        statement: TextClause | None = None
        parameters: dict[str, object] | None = None

        def execute(self, statement: TextClause, parameters: dict[str, object]) -> Result:
            self.calls += 1
            self.statement = statement
            self.parameters = parameters
            return Result()

    session = Session()

    @contextlib.contextmanager
    def tenant_session(requested_tenant: uuid.UUID) -> Iterator[Session]:
        assert requested_tenant == tenant_id
        yield session

    monkeypatch.setattr(numbering, "tenant_session", tenant_session)
    report = numbering.gap_report(tenant_id)

    assert session.calls == 1
    assert session.statement is not None
    assert "LIMIT 100" in session.statement.text
    assert "LEFT JOIN sample" in session.statement.text
    assert session.parameters == {"tenant": tenant_id}
    assert report["gap_count"] == 1
    assert report["company_count"] == 1
    assert report["report_key"] == str(gap_id)
    assert report["truncated"] is False
    assert report["gaps"] == [
        {
            "id": str(gap_id),
            "company_id": str(company_id),
            "document_type": "PURCHASE_ORDER",
            "sequence_value": 7,
            "document_no": "PO-000007",
            "reason": "Supplier requested a revised order",
            "skipped_by": str(actor_id),
            "skipped_at": skipped_at.isoformat().replace("+00:00", "Z"),
            "idempotent_replay": False,
        }
    ]


def test_gap_history_keyset_cursor_is_scoped_and_returns_older_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id, company_id, cursor_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    cursor_at = datetime.datetime(2026, 11, 14, tzinfo=datetime.UTC)
    calls: list[tuple[TextClause, dict[str, object]]] = []

    class CursorResult:
        def first(self) -> tuple[datetime.datetime, uuid.UUID]:
            return cursor_at, cursor_id

    class PageResult:
        def mappings(self) -> PageResult:
            return self

        def all(self) -> list[dict[str, object]]:
            return []

    class Session:
        def execute(self, statement: TextClause, parameters: dict[str, object]) -> CursorResult | PageResult:
            calls.append((statement, parameters))
            return CursorResult() if len(calls) == 1 else PageResult()

    session = Session()

    @contextlib.contextmanager
    def tenant_session(requested_tenant: uuid.UUID) -> Iterator[Session]:
        assert requested_tenant == tenant_id
        yield session

    monkeypatch.setattr(numbering, "tenant_session", tenant_session)
    page = numbering.list_gaps(tenant_id, company_id=company_id, limit=25, before_gap_id=cursor_id)

    assert page == []
    assert len(calls) == 2
    assert "company_id = :company" in calls[0][0].text
    assert calls[0][1] == {"tenant": tenant_id, "cursor_id": cursor_id, "company": company_id}
    assert "(skipped_at, id) < (:cursor_at, :cursor_id)" in calls[1][0].text
    assert calls[1][1] == {
        "tenant": tenant_id,
        "company": company_id,
        "limit": 25,
        "cursor_at": cursor_at,
        "cursor_id": cursor_id,
    }


def test_gap_history_refuses_a_cursor_outside_the_selected_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    tenant_id, company_id, cursor_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    calls: list[tuple[TextClause, dict[str, object]]] = []

    class Result:
        def first(self) -> None:
            return None

    class Session:
        def execute(self, statement: TextClause, parameters: dict[str, object]) -> Result:
            calls.append((statement, parameters))
            return Result()

    @contextlib.contextmanager
    def tenant_session(_tenant: uuid.UUID) -> Iterator[Session]:
        yield Session()

    monkeypatch.setattr(numbering, "tenant_session", tenant_session)
    with pytest.raises(AppError) as missing_cursor:
        numbering.list_gaps(tenant_id, company_id=company_id, before_gap_id=cursor_id)

    assert missing_cursor.value.code is ErrorCode.FIN_NUMBERING_NOT_FOUND
    assert len(calls) == 1
    assert "company_id = :company" in calls[0][0].text
    assert calls[0][1] == {"tenant": tenant_id, "cursor_id": cursor_id, "company": company_id}
