"""Database-free tests for the CI gate that requires native E49 PostgreSQL evidence."""

from __future__ import annotations

import pytest

from tools.require_native_numbering_integration import NumberingIntegrationGateError, validate_junit


def test_gate_accepts_numbering_cases_that_actually_ran(tmp_path) -> None:  # type: ignore[no-untyped-def]
    report = tmp_path / "results.xml"
    expected = [
        "test_company_sequence_create_list_and_pre_use_shape_update",
        "test_supplier_bill_allocations_serialize_without_duplicates_or_lost_values",
        "test_reasoned_gap_skip_and_report_are_atomic_and_immutable",
        "test_gap_report_snapshot_is_consistent_with_a_concurrent_skip",
    ]
    cases = "".join(
        f'<testcase classname="tests.integration.test_numbering_service" name="{name}" />'
        for name in expected
    )
    report.write_text(
        f"<testsuite>{cases}"
        '<testcase classname="tests.integration.test_other" name="unrelated" /></testsuite>',
        encoding="utf-8",
    )

    assert validate_junit(report) == 4


def test_gate_refuses_missing_or_invalid_reports(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(NumberingIntegrationGateError, match="report is missing"):
        validate_junit(tmp_path / "missing.xml")

    malformed = tmp_path / "malformed.xml"
    malformed.write_text("<testsuite", encoding="utf-8")
    with pytest.raises(NumberingIntegrationGateError, match="valid JUnit XML"):
        validate_junit(malformed)


def test_gate_refuses_incomplete_required_numbering_coverage(tmp_path) -> None:  # type: ignore[no-untyped-def]
    partial = tmp_path / "partial.xml"
    partial.write_text(
        '<testsuite><testcase classname="tests.integration.test_numbering_service" '
        'name="test_reasoned_gap_skip_and_report_are_atomic_and_immutable" /></testsuite>',
        encoding="utf-8",
    )
    with pytest.raises(
        NumberingIntegrationGateError, match="required native numbering integration cases are missing"
    ):
        validate_junit(partial)


def test_gate_refuses_absent_or_skipped_numbering_cases(tmp_path) -> None:  # type: ignore[no-untyped-def]
    absent = tmp_path / "absent.xml"
    absent.write_text(
        '<testsuite><testcase classname="tests.integration.other" name="unrelated" /></testsuite>'
    )
    with pytest.raises(NumberingIntegrationGateError, match="no E49 numbering-service"):
        validate_junit(absent)

    skipped = tmp_path / "skipped.xml"
    skipped.write_text(
        '<testsuite><testcase classname="tests.integration.test_numbering_service" name="needs-db">'
        '<skipped message="no database" /></testcase></testsuite>',
        encoding="utf-8",
    )
    with pytest.raises(NumberingIntegrationGateError, match="cases were skipped"):
        validate_junit(skipped)
