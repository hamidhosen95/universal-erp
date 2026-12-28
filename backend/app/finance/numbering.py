"""Company-owned document number sequences (ADR-0059).

Declarations and pre-use shape changes are human-managed. E49.2 wires immediate company supplier-bill
posting, company goods receipts, and company purchase-order release to the constrained transactional
allocator; other consumer lifecycles remain caller-numbered pending their transaction semantics.
"""

from __future__ import annotations

import uuid
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.finance.schemas import (
    NumberingGapRead,
    NumberingGapSkip,
    NumberingSequenceCreate,
    NumberingSequenceRead,
    NumberingSequenceShapeUpdate,
)
from app.platform.audit import service as audit
from app.platform.db.tenancy import tenant_session
from app.platform.errors import AppError, ErrorCode
from app.platform.identity.principal import Principal
from app.platform.ids import uuid7

_SELECT_COLUMNS = """
    id, company_id, document_type, fiscal_year_id, branch_id, prefix, padding,
    reset_rule, gap_policy, next_value, last_issued_at, created_at, created_by,
    updated_at, updated_by, version
"""


def _translate(exc: DBAPIError) -> AppError:
    message = str(exc.orig)
    if "numbering_sequence_scope_uniq" in message:
        return AppError(ErrorCode.FIN_NUMBERING_TAKEN, "a sequence already exists for this company and type")
    markers = (
        ("FIN-NUMBERING-NOT-DECLARED", ErrorCode.FIN_NUMBERING_NOT_FOUND),
        ("FIN-NUMBERING-IMMUTABLE", ErrorCode.FIN_NUMBERING_IMMUTABLE),
        ("FIN-NUMBERING-REVIEW-REQUIRED", ErrorCode.FIN_NUMBERING_REVIEW_REQUIRED),
        ("FIN-NUMBERING-EXHAUSTED", ErrorCode.FIN_NUMBERING_EXHAUSTED),
        ("FIN-NUMBERING-CONFLICT", ErrorCode.CONFLICT),
        ("FIN-NUMBERING-INVALID", ErrorCode.FIN_NUMBERING_INVALID),
        ("ORG-PARENT-INVALID", ErrorCode.ORG_PARENT_INVALID),
        ("ORG-ACTOR-INVALID", ErrorCode.AUTH_FORBIDDEN),
    )
    for marker, code in markers:
        if marker in message:
            detail = message.split("CONTEXT:")[0].strip()[:400]
            if detail.startswith(marker):
                detail = detail[len(marker) :].lstrip(": ").strip()
            return AppError(code, detail or marker)
    return AppError(ErrorCode.FIN_NUMBERING_INVALID, "the sequence was refused by the database")


def allocate_document_number(
    session: Session,
    tenant_id: uuid.UUID,
    company_id: uuid.UUID,
    document_type: str,
) -> str:
    """Allocate within the caller's transaction; the document must commit or roll back with it."""
    try:
        row = session.execute(
            text("SELECT fin.allocate_document_number(:tenant, :company, :document_type, NULL)"),
            {"tenant": tenant_id, "company": company_id, "document_type": document_type},
        )
        return str(row.scalar_one())
    except DBAPIError as exc:
        raise _translate(exc) from exc


def create_sequence(
    tenant_id: uuid.UUID,
    cmd: NumberingSequenceCreate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> NumberingSequenceRead:
    gap_policy = cmd.gap_policy or ("FREE" if cmd.document_type == "SUPPLIER_BILL" else "CONTROLLED")
    try:
        with tenant_session(tenant_id, actor) as session:
            row = (
                session.execute(
                    text(
                        "INSERT INTO fin.numbering_sequence "
                        "(id, tenant_id, company_id, document_type, fiscal_year_id, branch_id, prefix, "
                        "padding, reset_rule, gap_policy, created_by) "
                        "VALUES (:id, :tenant, :company, :document_type, NULL, NULL, :prefix, "
                        ":padding, 'NEVER', :gap_policy, :actor) "
                        f"RETURNING {_SELECT_COLUMNS}"
                    ),
                    {
                        "id": uuid7(),
                        "tenant": tenant_id,
                        "company": cmd.company_id,
                        "document_type": cmd.document_type,
                        "prefix": cmd.prefix,
                        "padding": cmd.padding,
                        "gap_policy": gap_policy,
                        "actor": actor.user_id,
                    },
                )
                .mappings()
                .one()
            )
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action="finance.numbering_sequence.create",
                entity_type="fin.numbering_sequence",
                entity_id=row["id"],
                correlation_id=correlation_id,
                detail={
                    "company_id": str(row["company_id"]),
                    "document_type": row["document_type"],
                    "gap_policy": row["gap_policy"],
                },
            )
            return NumberingSequenceRead(**row)
    except DBAPIError as exc:
        raise _translate(exc) from exc


def list_sequences(
    tenant_id: uuid.UUID, *, company_id: uuid.UUID | None = None, limit: int = 100
) -> list[NumberingSequenceRead]:
    with tenant_session(tenant_id) as session:
        rows = (
            session.execute(
                text(
                    f"SELECT {_SELECT_COLUMNS} FROM fin.numbering_sequence "
                    "WHERE (CAST(:company AS uuid) IS NULL OR company_id = :company) "
                    "ORDER BY company_id, document_type LIMIT :limit"
                ),
                {"company": company_id, "limit": limit},
            )
            .mappings()
            .all()
        )
    return [NumberingSequenceRead(**row) for row in rows]


def skip_number(
    tenant_id: uuid.UUID,
    company_id: uuid.UUID,
    document_type: str,
    cmd: NumberingGapSkip,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> NumberingGapRead:
    """Consume one controlled/free number with a durable reason; strict sequences cannot skip."""
    try:
        with tenant_session(tenant_id, actor) as session:
            row = (
                session.execute(
                    text(
                        "SELECT * FROM fin.skip_document_number("
                        ":tenant, :company, :document_type, :expected_next_value, :reason)"
                    ),
                    {
                        "tenant": tenant_id,
                        "company": company_id,
                        "document_type": document_type,
                        "expected_next_value": cmd.expected_next_value,
                        "reason": cmd.reason,
                    },
                )
                .mappings()
                .one()
            )
            gap = (
                session.execute(
                    text(
                        "SELECT id, company_id, document_type, sequence_value, document_no, reason, "
                        "skipped_by, skipped_at FROM fin.numbering_gap "
                        "WHERE tenant_id = :tenant AND id = :gap_id"
                    ),
                    {"tenant": tenant_id, "gap_id": row["gap_id"]},
                )
                .mappings()
                .one()
            )
            if not row["is_replay"]:
                audit.record(
                    session,
                    tenant_id=tenant_id,
                    principal=actor,
                    action="finance.numbering_sequence.gap.skip",
                    entity_type="fin.numbering_gap",
                    entity_id=gap["id"],
                    correlation_id=correlation_id,
                    detail={
                        "company_id": str(company_id),
                        "document_type": document_type,
                        "document_no": gap["document_no"],
                        "reason": gap["reason"],
                    },
                )
            return NumberingGapRead(**gap, idempotent_replay=bool(row["is_replay"]))
    except DBAPIError as exc:
        raise _translate(exc) from exc


def list_gaps(
    tenant_id: uuid.UUID,
    *,
    company_id: uuid.UUID | None = None,
    limit: int = 100,
    before_gap_id: uuid.UUID | None = None,
) -> list[NumberingGapRead]:
    """Read a stable descending page; ``before_gap_id`` is the last row from the previous page."""
    with tenant_session(tenant_id) as session:
        cursor_at = None
        cursor_id = None
        if before_gap_id is not None:
            cursor = session.execute(
                text(
                    "SELECT skipped_at, id FROM fin.numbering_gap "
                    "WHERE tenant_id = :tenant AND id = :cursor_id "
                    "AND (CAST(:company AS uuid) IS NULL OR company_id = :company)"
                ),
                {"tenant": tenant_id, "cursor_id": before_gap_id, "company": company_id},
            ).first()
            if cursor is None:
                raise AppError(
                    ErrorCode.FIN_NUMBERING_NOT_FOUND, "gap-history cursor does not exist in this scope"
                )
            cursor_at, cursor_id = cursor

        cursor_clause = (
            "AND (skipped_at, id) < (:cursor_at, :cursor_id) " if before_gap_id is not None else ""
        )
        rows = (
            session.execute(
                text(
                    "SELECT id, company_id, document_type, sequence_value, document_no, reason, "
                    "skipped_by, skipped_at FROM fin.numbering_gap "
                    "WHERE tenant_id = :tenant "
                    "AND (CAST(:company AS uuid) IS NULL OR company_id = :company) "
                    f"{cursor_clause}"
                    "ORDER BY skipped_at DESC, id DESC LIMIT :limit"
                ),
                {
                    "tenant": tenant_id,
                    "company": company_id,
                    "limit": limit,
                    "cursor_at": cursor_at,
                    "cursor_id": cursor_id,
                },
            )
            .mappings()
            .all()
        )
    return [NumberingGapRead(**row) for row in rows]


def gap_report(tenant_id: uuid.UUID) -> dict[str, object]:
    """Summarize one consistent snapshot of the tenant's reasoned skips for ``GAP_REPORT``."""
    with tenant_session(tenant_id) as session:
        row = (
            session.execute(
                text(
                    "WITH summary AS ("
                    "  SELECT count(*)::int AS gap_count, count(DISTINCT company_id)::int AS company_count, "
                    "         (SELECT latest.id FROM fin.numbering_gap AS latest "
                    "           WHERE latest.tenant_id = :tenant "
                    "           ORDER BY latest.skipped_at DESC, latest.id DESC LIMIT 1) AS latest_id "
                    "    FROM fin.numbering_gap WHERE tenant_id = :tenant"
                    "), sample AS ("
                    "  SELECT id, company_id, document_type, sequence_value, document_no, reason, "
                    "         skipped_by, skipped_at FROM fin.numbering_gap WHERE tenant_id = :tenant "
                    "  ORDER BY skipped_at DESC, id DESC LIMIT 100"
                    ") "
                    "SELECT summary.gap_count, summary.company_count, summary.latest_id, "
                    "       coalesce(json_agg(to_jsonb(sample) ORDER BY sample.skipped_at DESC, sample.id DESC) "
                    "                FILTER (WHERE sample.id IS NOT NULL), '[]'::json) AS gaps "
                    "  FROM summary LEFT JOIN sample ON true "
                    " GROUP BY summary.gap_count, summary.company_count, summary.latest_id"
                ),
                {"tenant": tenant_id},
            )
            .mappings()
            .one()
        )
        sample = [NumberingGapRead(**gap) for gap in row["gaps"]]
    count = int(row["gap_count"])
    latest_id = row["latest_id"]
    return {
        "gap_count": count,
        "company_count": int(row["company_count"]),
        "report_key": str(latest_id) if latest_id is not None else "no-gaps",
        "truncated": count > len(sample),
        "gaps": [gap.model_dump(mode="json") for gap in sample],
    }


def update_sequence_shape(
    tenant_id: uuid.UUID,
    company_id: uuid.UUID,
    document_type: str,
    cmd: NumberingSequenceShapeUpdate,
    *,
    actor: Principal,
    correlation_id: str | None = None,
) -> NumberingSequenceRead:
    try:
        with tenant_session(tenant_id, actor) as session:
            session.execute(
                text(
                    "SELECT fin.update_document_number_shape("
                    ":tenant, :company, :document_type, :prefix, CAST(:padding AS smallint), :expected_version)"
                ),
                {
                    "tenant": tenant_id,
                    "company": company_id,
                    "document_type": document_type,
                    "prefix": cmd.prefix,
                    "padding": cmd.padding,
                    "expected_version": cmd.expected_version,
                },
            )
            row = (
                session.execute(
                    text(
                        f"SELECT {_SELECT_COLUMNS} FROM fin.numbering_sequence "
                        "WHERE tenant_id = :tenant AND company_id = :company "
                        "AND document_type = :document_type AND fiscal_year_id IS NULL AND branch_id IS NULL"
                    ),
                    {"tenant": tenant_id, "company": company_id, "document_type": document_type},
                )
                .mappings()
                .one()
            )
            audit.record(
                session,
                tenant_id=tenant_id,
                principal=actor,
                action="finance.numbering_sequence.shape.update",
                entity_type="fin.numbering_sequence",
                entity_id=row["id"],
                correlation_id=correlation_id,
                detail={
                    "company_id": str(company_id),
                    "document_type": document_type,
                    "prefix": row["prefix"],
                    "padding": row["padding"],
                    "reason": cmd.reason,
                    "version": row["version"],
                },
            )
            return NumberingSequenceRead(**row)
    except DBAPIError as exc:
        raise _translate(exc) from exc
