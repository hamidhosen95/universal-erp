"""Fail CI if E49 numbering integration cases are absent or skipped on native PostgreSQL."""

from __future__ import annotations

import argparse
import xml.etree.ElementTree as ET
from pathlib import Path

_MODULE_TOKEN = "test_numbering_service"
_REQUIRED_CASES = frozenset(
    {
        "test_company_sequence_create_list_and_pre_use_shape_update",
        "test_supplier_bill_allocations_serialize_without_duplicates_or_lost_values",
        "test_reasoned_gap_skip_and_report_are_atomic_and_immutable",
        "test_gap_report_snapshot_is_consistent_with_a_concurrent_skip",
    }
)


class NumberingIntegrationGateError(ValueError):
    """The JUnit report does not prove the native numbering integration ran."""


def validate_junit(path: Path) -> int:
    """Return the executed case count or refuse a missing, empty, or skipped E49 suite."""
    if not path.is_file():
        raise NumberingIntegrationGateError(f"native PostgreSQL integration report is missing: {path}")
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise NumberingIntegrationGateError(f"integration report is not valid JUnit XML: {exc}") from exc

    cases = [case for case in root.iter("testcase") if _MODULE_TOKEN in case.get("classname", "")]
    if not cases:
        raise NumberingIntegrationGateError(
            "no E49 numbering-service PostgreSQL integration cases were collected"
        )
    skipped = [case.get("name", "unknown") for case in cases if case.find("skipped") is not None]
    if skipped:
        raise NumberingIntegrationGateError(
            f"E49 numbering-service PostgreSQL integration cases were skipped: {skipped}"
        )
    executed_names = {case.get("name", "") for case in cases}
    missing = sorted(_REQUIRED_CASES - executed_names)
    if missing:
        raise NumberingIntegrationGateError(
            f"required native numbering integration cases are missing: {missing}"
        )
    return len(cases)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("junit_report", type=Path)
    args = parser.parse_args()
    try:
        count = validate_junit(args.junit_report)
    except NumberingIntegrationGateError as exc:
        parser.exit(1, f"{exc}\n")
    print(f"required native PostgreSQL numbering integration cases passed: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
