"""The provenance checks, as arithmetic (epic E15).

A trace's value is that its checks compare two computations that were made by different code, at
different times. These tests pin the comparison itself: the pass, the fail, the skip, and the fact that
"not applicable" never prints as "fine" — the vocabulary ADR-0019 started, ADR-0023 reused, and ADR-0024
inherits.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.finance.trace import (
    CHECKS,
    FAILED,
    NO_SOURCE,
    PASSED,
    SKIPPED,
    SOURCE_PERMISSION,
    amount_ties,
    check,
    entry_balanced,
    lines_mapped,
)
from app.platform.identity.permissions import Permission

D = Decimal


# ---------------------------------------------------------------- the vocabulary
def test_the_four_checks_are_named_and_ordered() -> None:
    """A reader needs them in this order: is the entry sound, is its origin real, does it agree, is it shown."""
    assert CHECKS == ("ENTRY_BALANCED", "SOURCE_RESOLVES", "AMOUNT_TIES", "LINES_MAPPED")


def test_a_status_outside_the_vocabulary_is_a_programming_error() -> None:
    with pytest.raises(AssertionError):
        check("ENTRY_BALANCED", "OK", "would print as fine")
    with pytest.raises(AssertionError):
        check("SOMETHING_ELSE", PASSED, "an unnamed check")


# ---------------------------------------------------------------- ENTRY_BALANCED
def test_a_balanced_entry_passes_with_both_figures() -> None:
    result = entry_balanced(D("6000"), D("6000"))
    assert result["status"] == PASSED
    assert "6000" in result["detail"]


def test_an_unbalanced_entry_fails_and_shows_both_sides() -> None:
    """Unreachable through the posting engine — which is exactly why the reader re-checks it."""
    result = entry_balanced(D("6000"), D("5999.99"))
    assert result["status"] == FAILED
    assert "6000" in result["detail"] and "5999.99" in result["detail"]


def test_a_zero_entry_is_balanced_by_arithmetic_even_though_it_cannot_be_posted() -> None:
    assert entry_balanced(D("0"), D("0"))["status"] == PASSED


# ---------------------------------------------------------------- AMOUNT_TIES
def test_an_invoice_debits_the_control_account_and_the_tie_ignores_the_side() -> None:
    """The question is whether the *amount* agrees, not which side the writing module chose."""
    assert amount_ties("control", D("10000"), D("10000"))["status"] == PASSED
    assert amount_ties("control", D("-10000"), D("10000"))["status"] == PASSED


def test_a_one_paisa_difference_fails() -> None:
    result = amount_ties("the allocation", D("6000"), D("5999.9999"))
    assert result["status"] == FAILED
    assert "5999.9999" in result["detail"]


def test_the_detail_names_the_thing_that_tied() -> None:
    """A failing check that does not say what it compared is a check nobody can act on."""
    result = amount_ties("goods receipt at the order's price", D("7200"), D("7200"))
    assert "goods receipt at the order's price" in result["detail"]


# ---------------------------------------------------------------- LINES_MAPPED
def test_every_line_mapped_passes_with_the_count() -> None:
    result = lines_mapped(2, 2, [])
    assert result["status"] == PASSED
    assert "2 line(s)" in result["detail"]


def test_one_unmapped_line_fails_and_names_the_accounts() -> None:
    """A balance in the ledger and in no statement is the difference between posted and presented."""
    result = lines_mapped(1, 3, ["5900", "5990"])
    assert result["status"] == FAILED
    assert result["detail"].startswith("2 of 3 line(s) in no statement section")
    assert "5900" in result["detail"] and "5990" in result["detail"]


def test_an_entry_with_no_lines_is_skipped_not_passed() -> None:
    assert lines_mapped(0, 0, [])["status"] == SKIPPED


# ---------------------------------------------------------------- the source kinds
def test_every_resolvable_kind_names_the_permission_that_opens_its_document() -> None:
    """Redaction is only honest if each kind says which permission would lift it (ADR-0024 §3)."""
    assert set(SOURCE_PERMISSION) == {
        "AR_DOCUMENT",
        "AR_ALLOCATION",
        "AP_DOCUMENT",
        "AP_ALLOCATION",
        "PRC_RECEIPT",
        "OPENING",
    }
    assert SOURCE_PERMISSION["AR_DOCUMENT"] is Permission.AR_READ
    assert SOURCE_PERMISSION["AP_ALLOCATION"] is Permission.AP_READ
    assert SOURCE_PERMISSION["PRC_RECEIPT"] is Permission.ORDERS_READ


def test_the_kinds_with_nothing_to_resolve_are_named() -> None:
    """`MANUAL`, `REVERSAL` and `CLOSING` are ledger facts: SOURCE_RESOLVES is SKIPPED, never PASSED."""
    assert NO_SOURCE == {"MANUAL", "REVERSAL", "CLOSING"}
    assert set(SOURCE_PERMISSION).isdisjoint(NO_SOURCE)
