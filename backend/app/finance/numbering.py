"""Numbering sequences: declared-data model for per-document-type company number series.

Implements ADR-0059: separate business-document sequences by company and document type,
with fiscal-year and branch dimensions, all declared as data. Allocation is transactional
(SELECT … FOR UPDATE under the posting lock) using the same discipline as the ledger counter
(ADR-0039).
"""

from typing import Optional
from uuid import UUID
from sqlalchemy import text, select
from sqlalchemy.orm import Session
from app.platform.errors import AppError, ErrorCode
from app.platform.db import get_db
from app.platform.audit import record_event


# Document type enumeration (mirrors the SQL reference table)
class DocumentType:
    PURCHASE_ORDER = "PURCHASE_ORDER"
    GOODS_RECEIPT = "GOODS_RECEIPT"
    SALES_INVOICE = "SALES_INVOICE"
    CREDIT_NOTE = "CREDIT_NOTE"
    DEBIT_NOTE = "DEBIT_NOTE"
    SUPPLIER_BILL = "SUPPLIER_BILL"


def allocate_document_number(
    session: Session,
    tenant_id: UUID,
    company_id: UUID,
    document_type: str,
    fiscal_year_id: Optional[UUID] = None,
    idempotency_key: Optional[str] = None,
) -> str:
    """
    Allocate the next document number for a sequence under row lock.

    Called inside the posting transaction; allocation and document persistence commit or fail
    together. A retry with the same idempotency_key returns the same number (idempotency).

    Args:
        session: SQLAlchemy session bound to the tenant's database
        tenant_id: tenant UUID
        company_id: company UUID
        document_type: document type (e.g., SALES_INVOICE)
        fiscal_year_id: optional fiscal year for FISCAL_YEAR reset sequences
        idempotency_key: optional idempotency key (for retry detection; not yet implemented in core)

    Returns:
        The rendered document number (e.g., "INV000001")

    Raises:
        AppError: if no sequence is declared or allocation fails
    """
    try:
        # Call the SQL allocation function; it handles the SELECT … FOR UPDATE
        result = session.execute(
            text(
                "SELECT fin.allocate_document_number(:tenant_id, :company_id, :doc_type, :fy_id, :idempotency_key)"
            ),
            {
                "tenant_id": str(tenant_id),
                "company_id": str(company_id),
                "doc_type": document_type,
                "fy_id": str(fiscal_year_id) if fiscal_year_id else None,
                "idempotency_key": idempotency_key,
            },
        )
        document_no = result.scalar()
        return document_no
    except Exception as e:
        # Catch allocation failures: missing sequence, etc.
        error_msg = str(e)
        if "No numbering sequence declared" in error_msg:
            raise AppError(
                code=ErrorCode.FIN_NUMBERING_SEQUENCE_MISSING,
                message=f"No numbering sequence declared for document type {document_type} in company {company_id}",
                detail=error_msg,
            )
        # Other allocation errors (e.g., fiscal year mismatch)
        raise AppError(
            code=ErrorCode.FIN_NUMBERING_ALLOCATION_FAILED,
            message=f"Failed to allocate document number for {document_type}",
            detail=error_msg,
        )


def declare_sequence(
    session: Session,
    tenant_id: UUID,
    company_id: UUID,
    document_type: str,
    prefix: Optional[str] = None,
    padding: int = 6,
    reset_rule: str = "NEVER",
    gap_policy: str = "FREE",
    fiscal_year_id: Optional[UUID] = None,
    created_by: UUID = None,
) -> dict:
    """
    Declare a numbering sequence for a company and document type (human-only).

    Sequences are immutable after first issue. This is the declaration API, not the allocation
    function; it is called by humans with finance.settings.manage permission.

    Args:
        session: SQLAlchemy session bound to the tenant's database
        tenant_id: tenant UUID
        company_id: company UUID
        document_type: document type (e.g., SALES_INVOICE)
        prefix: optional prefix (e.g., "INV-")
        padding: number of digits for zero-padding (1-18, default 6)
        reset_rule: "NEVER" or "FISCAL_YEAR" (default "NEVER")
        gap_policy: "STRICT", "CONTROLLED", or "FREE" (default "FREE")
        fiscal_year_id: required if reset_rule is "FISCAL_YEAR"
        created_by: user ID (for audit)

    Returns:
        The declared sequence record

    Raises:
        AppError: if the sequence already exists, company is missing, or parameters are invalid
    """
    # Validate reset_rule and fiscal_year_id
    if reset_rule == "FISCAL_YEAR" and not fiscal_year_id:
        raise AppError(
            code=ErrorCode.FIN_NUMBERING_INVALID_CONFIG,
            message="Fiscal year is required when reset_rule is FISCAL_YEAR",
        )

    # Validate padding
    if padding < 1 or padding > 18:
        raise AppError(
            code=ErrorCode.FIN_NUMBERING_INVALID_CONFIG,
            message="Padding must be between 1 and 18",
        )

    # Validate gap_policy
    if gap_policy not in ("STRICT", "CONTROLLED", "FREE"):
        raise AppError(
            code=ErrorCode.FIN_NUMBERING_INVALID_CONFIG,
            message=f"Gap policy must be STRICT, CONTROLLED, or FREE; got {gap_policy}",
        )

    try:
        # Insert the sequence row
        result = session.execute(
            text("""
                INSERT INTO fin.numbering_sequence
                (tenant_id, company_id, document_type, fiscal_year_id, prefix, padding, reset_rule, gap_policy, created_by)
                VALUES (:tenant_id, :company_id, :doc_type, :fy_id, :prefix, :padding, :reset_rule, :gap_policy, :created_by)
                RETURNING tenant_id, company_id, document_type, fiscal_year_id, prefix, padding, reset_rule, gap_policy, next_value, created_at
            """),
            {
                "tenant_id": str(tenant_id),
                "company_id": str(company_id),
                "doc_type": document_type,
                "fy_id": str(fiscal_year_id) if fiscal_year_id else None,
                "prefix": prefix,
                "padding": padding,
                "reset_rule": reset_rule,
                "gap_policy": gap_policy,
                "created_by": str(created_by),
            },
        )
        row = result.fetchone()

        # Audit
        record_event(
            session=session,
            tenant_id=tenant_id,
            entity_type="NUMBERING_SEQUENCE",
            entity_id=None,  # Composite key; details in event_detail
            action="DECLARE",
            detail={
                "company_id": str(company_id),
                "document_type": document_type,
                "prefix": prefix,
                "padding": padding,
                "reset_rule": reset_rule,
                "gap_policy": gap_policy,
                "fiscal_year_id": str(fiscal_year_id) if fiscal_year_id else None,
            },
            user_id=created_by,
        )

        return {
            "tenant_id": row[0],
            "company_id": row[1],
            "document_type": row[2],
            "fiscal_year_id": row[3],
            "prefix": row[4],
            "padding": row[5],
            "reset_rule": row[6],
            "gap_policy": row[7],
            "next_value": row[8],
            "created_at": row[9],
        }
    except Exception as e:
        error_msg = str(e)
        if "already exists" in error_msg or "UNIQUE" in error_msg:
            raise AppError(
                code=ErrorCode.FIN_NUMBERING_SEQUENCE_EXISTS,
                message=f"Numbering sequence already declared for {document_type} in company {company_id}",
                detail=error_msg,
            )
        elif "FOREIGN KEY" in error_msg:
            raise AppError(
                code=ErrorCode.ORG_COMPANY_NOT_FOUND,
                message=f"Company {company_id} not found in tenant {tenant_id}",
                detail=error_msg,
            )
        else:
            raise AppError(
                code=ErrorCode.FIN_NUMBERING_DECLARATION_FAILED,
                message=f"Failed to declare numbering sequence for {document_type}",
                detail=error_msg,
            )


def get_sequence(
    session: Session,
    tenant_id: UUID,
    company_id: UUID,
    document_type: str,
    fiscal_year_id: Optional[UUID] = None,
) -> Optional[dict]:
    """
    Retrieve a declared sequence (read-only).

    Args:
        session: SQLAlchemy session bound to the tenant's database
        tenant_id: tenant UUID
        company_id: company UUID
        document_type: document type
        fiscal_year_id: optional fiscal year filter

    Returns:
        The sequence record, or None if not found
    """
    try:
        result = session.execute(
            text("""
                SELECT tenant_id, company_id, document_type, fiscal_year_id, branch_id,
                       prefix, padding, reset_rule, gap_policy, next_value, last_issued_at, created_at
                FROM fin.numbering_sequence
                WHERE tenant_id = :tenant_id
                  AND company_id = :company_id
                  AND document_type = :doc_type
                  AND fiscal_year_id IS NOT DISTINCT FROM :fy_id
                  AND branch_id IS NULL
            """),
            {
                "tenant_id": str(tenant_id),
                "company_id": str(company_id),
                "doc_type": document_type,
                "fy_id": str(fiscal_year_id) if fiscal_year_id else None,
            },
        )
        row = result.fetchone()
        if not row:
            return None
        return {
            "tenant_id": row[0],
            "company_id": row[1],
            "document_type": row[2],
            "fiscal_year_id": row[3],
            "branch_id": row[4],
            "prefix": row[5],
            "padding": row[6],
            "reset_rule": row[7],
            "gap_policy": row[8],
            "next_value": row[9],
            "last_issued_at": row[10],
            "created_at": row[11],
        }
    except Exception as e:
        raise AppError(
            code=ErrorCode.FIN_NUMBERING_READ_FAILED,
            message="Failed to retrieve numbering sequence",
            detail=str(e),
        )


# Utility function: render a document number (prefix || lpad(value, padding, '0'))
def render_document_no(prefix: Optional[str], value: int, padding: int) -> str:
    """
    Render a document number from its components.

    Args:
        prefix: optional prefix (e.g., "INV-")
        value: the numeric value
        padding: zero-padding width

    Returns:
        The rendered document number
    """
    return (prefix or "") + str(value).zfill(padding)
