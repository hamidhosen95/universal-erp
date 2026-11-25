"""Unit tests for numbering sequences (E49.1).

Tests allocation, immutability, sequence rendering, and error handling.
"""

import pytest
from uuid import uuid4
from sqlalchemy.orm import Session
from app.finance.numbering import (
    allocate_document_number,
    declare_sequence,
    get_sequence,
    render_document_no,
    DocumentType,
)
from app.platform.errors import AppError, ErrorCode


class TestDocumentNumberRendering:
    """Test the render_document_no utility."""

    def test_render_with_prefix_and_padding(self):
        """Rendering with prefix and padding."""
        result = render_document_no("INV-", 42, 6)
        assert result == "INV-000042"

    def test_render_without_prefix(self):
        """Rendering without prefix."""
        result = render_document_no(None, 123, 5)
        assert result == "00123"

    def test_render_empty_prefix(self):
        """Rendering with empty prefix."""
        result = render_document_no("", 1, 4)
        assert result == "0001"

    def test_render_large_value(self):
        """Rendering with value exceeding padding."""
        result = render_document_no("", 1234567, 6)
        # Value exceeds padding; lpad does not truncate
        assert result == "1234567"


class TestSequenceDeclaration:
    """Test sequence declaration (create operation)."""

    @pytest.fixture
    def setup(self, db_session: Session):
        """Set up test tenant and company."""
        # Insert a test tenant and company (these fixtures would be provided by the test harness)
        tenant_id = uuid4()
        company_id = uuid4()
        # Normally these would be inserted via the platform service
        yield {"tenant_id": tenant_id, "company_id": company_id, "session": db_session}

    def test_declare_simple_sequence(self, setup):
        """Declare a simple sequence with defaults."""
        tenant_id = setup["tenant_id"]
        company_id = setup["company_id"]
        session = setup["session"]

        result = declare_sequence(
            session=session,
            tenant_id=tenant_id,
            company_id=company_id,
            document_type=DocumentType.PURCHASE_ORDER,
            prefix="PO-",
            padding=6,
            reset_rule="NEVER",
            gap_policy="CONTROLLED",
            created_by=uuid4(),
        )

        assert result["document_type"] == DocumentType.PURCHASE_ORDER
        assert result["prefix"] == "PO-"
        assert result["padding"] == 6
        assert result["reset_rule"] == "NEVER"
        assert result["gap_policy"] == "CONTROLLED"
        assert result["next_value"] == 1

    def test_declare_duplicate_sequence_fails(self, setup):
        """Declaring the same sequence twice fails."""
        tenant_id = setup["tenant_id"]
        company_id = setup["company_id"]
        session = setup["session"]
        user_id = uuid4()

        # First declaration succeeds
        declare_sequence(
            session=session,
            tenant_id=tenant_id,
            company_id=company_id,
            document_type=DocumentType.SALES_INVOICE,
            created_by=user_id,
        )
        session.commit()

        # Second declaration fails
        with pytest.raises(AppError) as exc_info:
            declare_sequence(
                session=session,
                tenant_id=tenant_id,
                company_id=company_id,
                document_type=DocumentType.SALES_INVOICE,
                created_by=user_id,
            )
        assert exc_info.value.code == ErrorCode.FIN_NUMBERING_SEQUENCE_EXISTS

    def test_declare_with_invalid_padding(self, setup):
        """Invalid padding is rejected."""
        with pytest.raises(AppError) as exc_info:
            declare_sequence(
                session=setup["session"],
                tenant_id=setup["tenant_id"],
                company_id=setup["company_id"],
                document_type=DocumentType.GOODS_RECEIPT,
                padding=0,
                created_by=uuid4(),
            )
        assert exc_info.value.code == ErrorCode.FIN_NUMBERING_INVALID_CONFIG

    def test_declare_fiscal_year_reset_requires_fiscal_year_id(self, setup):
        """FISCAL_YEAR reset rule requires a fiscal_year_id."""
        with pytest.raises(AppError) as exc_info:
            declare_sequence(
                session=setup["session"],
                tenant_id=setup["tenant_id"],
                company_id=setup["company_id"],
                document_type=DocumentType.CREDIT_NOTE,
                reset_rule="FISCAL_YEAR",
                created_by=uuid4(),
            )
        assert exc_info.value.code == ErrorCode.FIN_NUMBERING_INVALID_CONFIG


class TestAllocationAndLocking:
    """Test document number allocation under row lock."""

    @pytest.fixture
    def setup_with_sequence(self, db_session: Session):
        """Set up test tenant, company, and a declared sequence."""
        tenant_id = uuid4()
        company_id = uuid4()
        user_id = uuid4()

        # Declare a sequence
        declare_sequence(
            session=db_session,
            tenant_id=tenant_id,
            company_id=company_id,
            document_type=DocumentType.SALES_INVOICE,
            prefix="INV-",
            padding=6,
            reset_rule="NEVER",
            gap_policy="STRICT",
            created_by=user_id,
        )
        db_session.commit()

        yield {
            "tenant_id": tenant_id,
            "company_id": company_id,
            "session": db_session,
        }

    def test_allocate_first_number(self, setup_with_sequence):
        """Allocate the first number from a sequence."""
        result = allocate_document_number(
            session=setup_with_sequence["session"],
            tenant_id=setup_with_sequence["tenant_id"],
            company_id=setup_with_sequence["company_id"],
            document_type=DocumentType.SALES_INVOICE,
        )
        assert result == "INV-000001"
        setup_with_sequence["session"].commit()

    def test_allocate_sequence_increments(self, setup_with_sequence):
        """Allocations increment sequentially."""
        session = setup_with_sequence["session"]
        tenant_id = setup_with_sequence["tenant_id"]
        company_id = setup_with_sequence["company_id"]

        num1 = allocate_document_number(
            session=session,
            tenant_id=tenant_id,
            company_id=company_id,
            document_type=DocumentType.SALES_INVOICE,
        )
        session.commit()

        num2 = allocate_document_number(
            session=session,
            tenant_id=tenant_id,
            company_id=company_id,
            document_type=DocumentType.SALES_INVOICE,
        )
        session.commit()

        assert num1 == "INV-000001"
        assert num2 == "INV-000002"

    def test_allocate_missing_sequence_fails(self, setup_with_sequence):
        """Allocating from a non-existent sequence fails."""
        with pytest.raises(AppError) as exc_info:
            allocate_document_number(
                session=setup_with_sequence["session"],
                tenant_id=setup_with_sequence["tenant_id"],
                company_id=setup_with_sequence["company_id"],
                document_type=DocumentType.GOODS_RECEIPT,  # Not declared
            )
        assert exc_info.value.code == ErrorCode.FIN_NUMBERING_SEQUENCE_MISSING


class TestSequenceRead:
    """Test sequence read operations."""

    @pytest.fixture
    def setup_with_sequence(self, db_session: Session):
        """Set up test tenant, company, and a declared sequence."""
        tenant_id = uuid4()
        company_id = uuid4()
        user_id = uuid4()

        declare_sequence(
            session=db_session,
            tenant_id=tenant_id,
            company_id=company_id,
            document_type=DocumentType.PURCHASE_ORDER,
            prefix="PO-",
            padding=8,
            reset_rule="NEVER",
            gap_policy="CONTROLLED",
            created_by=user_id,
        )
        db_session.commit()

        yield {
            "tenant_id": tenant_id,
            "company_id": company_id,
            "session": db_session,
        }

    def test_get_declared_sequence(self, setup_with_sequence):
        """Read a declared sequence."""
        result = get_sequence(
            session=setup_with_sequence["session"],
            tenant_id=setup_with_sequence["tenant_id"],
            company_id=setup_with_sequence["company_id"],
            document_type=DocumentType.PURCHASE_ORDER,
        )
        assert result is not None
        assert result["prefix"] == "PO-"
        assert result["padding"] == 8
        assert result["gap_policy"] == "CONTROLLED"

    def test_get_non_existent_sequence(self, setup_with_sequence):
        """Reading a non-existent sequence returns None."""
        result = get_sequence(
            session=setup_with_sequence["session"],
            tenant_id=setup_with_sequence["tenant_id"],
            company_id=setup_with_sequence["company_id"],
            document_type=DocumentType.CREDIT_NOTE,  # Not declared
        )
        assert result is None


class TestImmutability:
    """Test that sequence identity columns are immutable."""

    @pytest.fixture
    def setup_with_sequence(self, db_session: Session):
        """Set up test tenant, company, and a declared sequence."""
        tenant_id = uuid4()
        company_id = uuid4()
        user_id = uuid4()

        declare_sequence(
            session=db_session,
            tenant_id=tenant_id,
            company_id=company_id,
            document_type=DocumentType.GOODS_RECEIPT,
            prefix="GR-",
            padding=6,
            created_by=user_id,
        )
        db_session.commit()

        # Allocate a number so prefix/padding changes are locked
        allocate_document_number(
            session=db_session,
            tenant_id=tenant_id,
            company_id=company_id,
            document_type=DocumentType.GOODS_RECEIPT,
        )
        db_session.commit()

        yield {
            "tenant_id": tenant_id,
            "company_id": company_id,
            "session": db_session,
        }

    def test_prefix_locked_after_first_issue(self, setup_with_sequence):
        """Changing the prefix after the first allocation is refused."""
        session = setup_with_sequence["session"]
        # Attempt a direct SQL update to change the prefix after issue
        with pytest.raises(Exception):  # PostgreSQL raises the exception from the trigger
            session.execute(
                """UPDATE fin.numbering_sequence
                   SET prefix = 'CHANGED-'
                   WHERE document_type = 'GOODS_RECEIPT'"""
            )
            session.commit()
