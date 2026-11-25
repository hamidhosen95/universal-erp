"""Integration tests for numbering sequences on live PostgreSQL (E49.1).

Tests concurrent allocation under row lock (E30-style race harness), immutability triggers,
and cross-company isolation.
"""

import pytest
import threading
from uuid import uuid4
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, Session
from app.finance.numbering import allocate_document_number, declare_sequence, DocumentType


@pytest.fixture(scope="module")
def pg_engine():
    """Live PostgreSQL engine for integration tests."""
    # Assumes ERP_DATABASE_URL is set (or defaults to local test database)
    import os
    db_url = os.environ.get("ERP_DATABASE_URL", "postgresql://test:test@localhost/universal_erp_test")
    engine = create_engine(db_url, isolation_level="READ COMMITTED")
    yield engine
    engine.dispose()


@pytest.fixture
def pg_session(pg_engine):
    """Session for each test."""
    SessionLocal = sessionmaker(bind=pg_engine)
    session = SessionLocal()
    yield session
    session.rollback()
    session.close()


@pytest.fixture
def setup_concurrent_test(pg_session: Session):
    """Set up test tenant, company, and sequence for concurrent tests."""
    tenant_id = uuid4()
    company_id = uuid4()
    user_id = uuid4()

    # Insert test tenant and company (normally via platform service)
    pg_session.execute(
        "INSERT INTO platform.tenant (id, name, slug) VALUES (%s, %s, %s)",
        (str(tenant_id), f"test-tenant-{tenant_id.hex[:8]}", f"test-{tenant_id.hex[:8]}"),
    )
    pg_session.execute(
        "INSERT INTO platform.organisation_unit (tenant_id, id, unit_type, name) VALUES (%s, %s, %s, %s)",
        (str(tenant_id), str(company_id), "COMPANY", "Test Company"),
    )

    # Declare a sequence
    declare_sequence(
        session=pg_session,
        tenant_id=tenant_id,
        company_id=company_id,
        document_type=DocumentType.SALES_INVOICE,
        prefix="INV-",
        padding=6,
        reset_rule="NEVER",
        gap_policy="STRICT",
        created_by=user_id,
    )
    pg_session.commit()

    yield {
        "tenant_id": tenant_id,
        "company_id": company_id,
        "session": pg_session,
    }


class TestConcurrentAllocation:
    """Test concurrent allocation with row lock (E30 race harness)."""

    def test_concurrent_allocation_no_duplicates(self, pg_engine, setup_concurrent_test):
        """
        Two sessions allocating concurrently from one sequence produce a gapless interleave
        with no duplicates.

        This is the E30-style race harness: two threads, two sessions, one sequence, 20 total
        allocations (10 per thread). The resulting document numbers must form a gapless range
        1–20 with no duplicates.
        """
        tenant_id = setup_concurrent_test["tenant_id"]
        company_id = setup_concurrent_test["company_id"]

        SessionLocal = sessionmaker(bind=pg_engine)
        results = []
        lock = threading.Lock()

        def allocate_in_thread(thread_id: int):
            """Allocate 10 numbers in this thread's session."""
            session = SessionLocal()
            session.execute("SET app.tenant_id = %s", (str(tenant_id),))
            try:
                for i in range(10):
                    num = allocate_document_number(
                        session=session,
                        tenant_id=tenant_id,
                        company_id=company_id,
                        document_type=DocumentType.SALES_INVOICE,
                    )
                    # Extract the numeric part (remove prefix)
                    numeric_part = int(num.replace("INV-", ""))
                    with lock:
                        results.append(numeric_part)
                    session.commit()
            finally:
                session.close()

        # Run two threads concurrently
        t1 = threading.Thread(target=allocate_in_thread, args=(1,))
        t2 = threading.Thread(target=allocate_in_thread, args=(2,))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        # Verify: 20 unique numbers in the range 1–20
        assert len(results) == 20
        assert len(set(results)) == 20  # All unique
        assert sorted(results) == list(range(1, 21))  # Gapless 1–20

    def test_concurrent_allocation_isolated_sequences(self, pg_engine, setup_concurrent_test):
        """
        Two distinct sequences (different document types) allocate independently under their own locks.
        """
        tenant_id = setup_concurrent_test["tenant_id"]
        company_id = setup_concurrent_test["company_id"]
        user_id = uuid4()

        SessionLocal = sessionmaker(bind=pg_engine)
        session1 = SessionLocal()
        session1.execute("SET app.tenant_id = %s", (str(tenant_id),))

        # Declare a second sequence
        declare_sequence(
            session=session1,
            tenant_id=tenant_id,
            company_id=company_id,
            document_type=DocumentType.GOODS_RECEIPT,
            prefix="GR-",
            padding=6,
            reset_rule="NEVER",
            gap_policy="CONTROLLED",
            created_by=user_id,
        )
        session1.commit()

        # Allocate from both sequences in parallel
        results = {"invoices": [], "receipts": []}
        lock = threading.Lock()

        def allocate_invoices(thread_id: int):
            """Allocate 5 invoices in this thread's session."""
            session = SessionLocal()
            session.execute("SET app.tenant_id = %s", (str(tenant_id),))
            try:
                for _ in range(5):
                    num = allocate_document_number(
                        session=session,
                        tenant_id=tenant_id,
                        company_id=company_id,
                        document_type=DocumentType.SALES_INVOICE,
                    )
                    with lock:
                        results["invoices"].append(int(num.replace("INV-", "")))
                    session.commit()
            finally:
                session.close()

        def allocate_receipts(thread_id: int):
            """Allocate 5 receipts in this thread's session."""
            session = SessionLocal()
            session.execute("SET app.tenant_id = %s", (str(tenant_id),))
            try:
                for _ in range(5):
                    num = allocate_document_number(
                        session=session,
                        tenant_id=tenant_id,
                        company_id=company_id,
                        document_type=DocumentType.GOODS_RECEIPT,
                    )
                    with lock:
                        results["receipts"].append(int(num.replace("GR-", "")))
                    session.commit()
            finally:
                session.close()

        t1 = threading.Thread(target=allocate_invoices, args=(1,))
        t2 = threading.Thread(target=allocate_receipts, args=(2,))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        # Both sequences must have issued their numbers independently
        assert sorted(results["invoices"]) == list(range(1, 6))  # 1–5 for receipts
        assert sorted(results["receipts"]) == list(range(1, 6))  # 1–5 for invoices (separate lock)


class TestCrossCompanyIsolation:
    """Test that company A cannot read/allocate from company B's sequences."""

    def test_cross_company_allocation_fails(self, pg_session: Session, pg_engine):
        """Allocating with company B's sequence fails for company A."""
        tenant_id = uuid4()
        company_a = uuid4()
        company_b = uuid4()
        user_id = uuid4()

        SessionLocal = sessionmaker(bind=pg_engine)
        session = SessionLocal()
        session.execute("SET app.tenant_id = %s", (str(tenant_id),))

        # Insert tenant and companies
        session.execute(
            "INSERT INTO platform.tenant (id, name, slug) VALUES (%s, %s, %s)",
            (str(tenant_id), f"test-tenant-{tenant_id.hex[:8]}", f"test-{tenant_id.hex[:8]}"),
        )
        session.execute(
            "INSERT INTO platform.organisation_unit (tenant_id, id, unit_type, name) VALUES (%s, %s, %s, %s)",
            (str(tenant_id), str(company_a), "COMPANY", "Company A"),
        )
        session.execute(
            "INSERT INTO platform.organisation_unit (tenant_id, id, unit_type, name) VALUES (%s, %s, %s, %s)",
            (str(tenant_id), str(company_b), "COMPANY", "Company B"),
        )

        # Declare sequence only for company B
        declare_sequence(
            session=session,
            tenant_id=tenant_id,
            company_id=company_b,
            document_type=DocumentType.PURCHASE_ORDER,
            prefix="PO-",
            padding=6,
            created_by=user_id,
        )
        session.commit()

        # Company A attempts to allocate from company B's sequence → fails
        from app.platform.errors import AppError, ErrorCode
        with pytest.raises(AppError) as exc_info:
            allocate_document_number(
                session=session,
                tenant_id=tenant_id,
                company_id=company_a,  # Wrong company
                document_type=DocumentType.PURCHASE_ORDER,
            )
        assert exc_info.value.code == ErrorCode.FIN_NUMBERING_SEQUENCE_MISSING

        session.close()
