"""The close checklist's own arithmetic and wording, without a database (epic E23).

Two things here are rules a reviewer can check on paper: **what the checklist is** (its steps, in order, and
the fact that its two subledger steps are described once and not twice) and **what it says** about unfinished
work. The database proof — that a draft bill actually blocks a month and a manual line against `2000`
actually fails the payables step — is `tests/integration/test_close_both_sides_and_drafts.py`.
"""

from __future__ import annotations

import pytest

from app.finance import reporting
from app.finance.reporting import CLOSE_STEPS, DRAFT_NAMES_SHOWN, SUBLEDGER_STEPS, draft_summary


# ------------------------------------------------------------------ what the checklist is
def test_the_checklist_is_eight_steps_in_a_declared_order() -> None:
    """The run asserts its results against this tuple, so the tuple is the promise."""
    assert list(CLOSE_STEPS) == [
        "PERIOD_OPEN",
        "NO_DRAFT_ENTRIES",
        "ALL_BALANCES_MAPPED",
        "LEDGER_BALANCED",
        "GRIR_RECONCILED",
        "AR_RECONCILED",
        "AP_RECONCILED",
        "RESULT_TRANSFERRED",
    ]


def test_both_subledgers_are_described_once() -> None:
    """E14's argument, completed in E23: a checklist that reconciles one side has a blind side."""
    assert set(SUBLEDGER_STEPS) == {"AR_RECONCILED", "AP_RECONCILED"}
    receivable, payable = SUBLEDGER_STEPS["AR_RECONCILED"], SUBLEDGER_STEPS["AP_RECONCILED"]
    assert receivable[0] == "CUSTOMER" and payable[0] == "SUPPLIER"
    # The three names differ; the shape does not. Anything else would be two implementations again.
    assert receivable[1:] == ("customer", "receivables")
    assert payable[1:] == ("payable", "payables")


def test_a_subledger_step_with_no_declaration_says_so_through_one_helper() -> None:
    """The skip wording is derived from the side, so neither side can drift into saying something else."""
    from app.finance.reporting import STEP_SKIPPED

    assert STEP_SKIPPED == "SKIPPED"  # not PASSED: "not checked" is a different fact (ADR-0019)


# ------------------------------------------------------------------ what it says about unfinished work
def test_nothing_unfinished_says_so_in_words() -> None:
    assert draft_summary(0, []) == "no draft entries and no draft documents in the period"


def test_one_draft_entry_still_keeps_its_old_sentence() -> None:
    """The step's code and its sentence survived the sharpening — a consumer that matched on it still can."""
    assert draft_summary(1, []) == "1 draft entry in the period"
    assert draft_summary(3, []) == "3 draft entries in the period"


def test_a_draft_document_is_named_not_merely_counted() -> None:
    """A count tells a reviewer there is work; a name tells them which work."""
    assert draft_summary(0, [("BILL-3", "bill")]) == "1 draft document: BILL-3 (bill) in the period"
    assert (
        draft_summary(1, [("INV-9", "invoice"), ("BILL-3", "bill")])
        == "1 draft entry and 2 draft documents: INV-9 (invoice), BILL-3 (bill) in the period"
    )


def test_the_names_stop_at_twenty_and_say_how_many_were_left() -> None:
    documents = [(f"INV-{index:02d}", "invoice") for index in range(1, DRAFT_NAMES_SHOWN + 4)]
    summary = draft_summary(0, documents)

    assert summary.startswith(f"{DRAFT_NAMES_SHOWN + 3} draft documents: INV-01 (invoice)")
    assert "INV-20 (invoice)" in summary
    assert "INV-21" not in summary  # the twenty-first name is not printed
    assert "and 3 more in the period" in summary


def test_the_detail_is_bounded_because_a_close_is_not_a_report() -> None:
    """`CloseStep.detail` is 500 characters in the schema; a long name list must not overflow it.

    Counting names is not enough — a document number can be long — so the list also stops at a character
    budget, and the remainder becomes "and N more". Found by writing this test: 20 long names produce 688
    characters, which the column would have cut mid-name.
    """
    documents = [(f"DOCUMENT-NUMBER-{index:03d}", "invoice") for index in range(200)]
    summary = draft_summary(250, documents)

    assert len(summary) < 500
    assert summary.startswith("250 draft entries and 200 draft documents: DOCUMENT-NUMBER-000 (invoice)")
    assert summary.endswith(" more in the period")
    # Nothing is silently dropped: the names shown plus the names counted out are all 200 of them.
    shown = summary.count("(invoice)")
    claimed = int(summary.rsplit("and ", 1)[1].split(" ")[0])
    assert shown + claimed == 200


def test_an_unknown_step_code_is_a_programming_error_not_a_skipped_step() -> None:
    """A third subledger is a deliberate act: it must be added to the table, not silently skipped."""
    with pytest.raises(KeyError):
        reporting.SUBLEDGER_STEPS["XX_RECONCILED"]
