"""Every door into the ledger, on one page (epic E38, ADR-0047).

E07's review listed "four call sites" for the approval gate and counted the wiring as finished. It was not: `post_entry`
posts a journal when `post=true`, and it never asked the gate, so the same ledger movement had two doors — draft it and
post the draft (gated), or create it with `post=true` (not gated at all). Nothing failed, because nothing looked at the
set of doors as a set.

This test is that look, made permanent. It reads the source with `ast` rather than running it, and pins two things:

* **one place flips a journal to `POSTED`** — `_post_in_session`, which is how the database's own guarantees
  (balance, period, immutability) stay in one path rather than in each caller;
* **the functions that call it are exactly the doors the approval gate knows about**, and each one either clears the
  gate or documents why it does not (`post_draft` calls `require_approval`; `post_entry` calls
  `_assert_manual_post_clears_the_gate`).

The reviewed database-owned inventory document door is separately pinned to E47's movement trigger and the
`INVENTORY_VALUATION` source type. Any other new caller, `status = "POSTED"` assignment, or raw SQL update fails this
test until somebody adds it to the reviewed set on purpose.
"""

from __future__ import annotations

import ast
import pathlib

APP = pathlib.Path(__file__).resolve().parents[2] / "app"

FLIP_FUNCTION = "_post_in_session"

#: The doors into a POSTED journal, and the gate each one clears. Editing this list is the point: it is the review.
#: `None` is a door that deliberately does not gate, and `EXEMPT` says why — an exemption without a reason is the
#: defect this file exists to prevent.
DOORS: dict[str, str | None] = {
    # A draft posted later: the E07 gate, unchanged.
    "post_draft": "require_approval",
    # A journal that arrives already posted (the hole E38 closed): it may not skip the approval with the draft.
    "post_entry": "_assert_manual_post_clears_the_gate",
    # Many journals in one transaction (epic E40): the same gate, judged before anything is written, with the policy
    # read once for the batch and the refusal naming the voucher's index.
    "post_batch": "_assert_manual_batch_clears_the_gate",
    # A reversal of something already on the ledger: gating it would let a wrong entry stand until a human approves
    # undoing a mistake, and the reversal moves no new obligation — it answers an entry that was already posted.
    "reverse_entry": None,
}

EXEMPT: dict[str, str] = {
    "reverse_entry": "a reversal answers an entry that is already on the ledger; it creates no new obligation, and "
    "gating it would mean a mistake needs approval before it can be corrected",
}


def _functions(tree: ast.AST) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:  # type: ignore[type-arg]
    return [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def _calls(function: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            target = node.func
            if isinstance(target, ast.Name):
                found.add(target.id)
            elif isinstance(target, ast.Attribute):
                found.add(target.attr)
    return found


def _is_journal(expr: ast.expr) -> bool:
    """The receiver's name says it is a journal, not a bill, an invoice or an import batch."""
    name = expr.id if isinstance(expr, ast.Name) else getattr(expr, "attr", "")
    return bool(name) and "entry" in name.lower()


def test_only_one_function_flips_a_journal_to_posted() -> None:
    """`document.status = "POSTED"` (a bill), `batch.status = "POSTED"` (an import) are other doors, gated elsewhere."""
    offenders: list[str] = []
    for path in sorted(APP.rglob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        for function in _functions(tree):
            for node in ast.walk(function):
                if not isinstance(node, ast.Assign):
                    continue
                targets = [
                    t
                    for t in node.targets
                    if isinstance(t, ast.Attribute) and t.attr == "status" and _is_journal(t.value)
                ]
                if targets and isinstance(node.value, ast.Constant) and node.value.value == "POSTED":
                    offenders.append(f"{path.relative_to(APP)}::{function.name}")
    assert sorted(offenders) == ["finance/service.py::_post_in_session"], (
        "a journal now reaches POSTED somewhere else: add it to DOORS with the gate it clears, or remove it. "
        f"Found: {offenders}"
    )


def test_the_doors_into_the_ledger_are_the_reviewed_set() -> None:
    tree = ast.parse((APP / "finance" / "service.py").read_text())
    callers = {
        function.name
        for function in _functions(tree)
        if FLIP_FUNCTION in _calls(function) and function.name != FLIP_FUNCTION
    }
    assert callers == set(DOORS), (
        "the doors into POSTED changed: a new caller must be added to DOORS (with its gate) deliberately. "
        f"Found {sorted(callers)}, expected {sorted(DOORS)}"
    )


def test_every_door_clears_a_gate() -> None:
    tree = ast.parse((APP / "finance" / "service.py").read_text())
    bodies = {function.name: function for function in _functions(tree)}
    for door, gate in DOORS.items():
        assert door in bodies, f"{door} is listed as a door but does not exist"
        if gate is None:
            assert door in EXEMPT, f"{door} is exempt from the gate without a stated reason"
            continue
        assert gate in _calls(bodies[door]), f"{door} no longer calls {gate}"


def test_raw_sql_posting_is_limited_to_the_inventory_document_door() -> None:
    """Only E47's governed movement trigger may auto-post a non-manual source journal in SQL."""
    offenders: list[str] = []
    for path in sorted(list(APP.rglob("*.py")) + list((APP.parent / "sql").glob("*.sql"))):
        text = path.read_text()
        lowered = " ".join(text.lower().split())
        if "update fin.journal_entry" in lowered and "status" in lowered and "posted" in lowered:
            offenders.append(str(path.relative_to(APP.parent)))
    assert offenders == [
        "sql/135_inventory_valuation.sql"
    ], f"raw SQL flips a journal to POSTED outside the reviewed inventory door: {offenders}"
    valuation_sql = " ".join((APP.parent / "sql/135_inventory_valuation.sql").read_text().lower().split())
    assert valuation_sql.count("update fin.journal_entry set status = 'posted'") == 1
    assert "source_type, source_id, status, idempotency_key" in valuation_sql
    assert "'inventory_valuation'" in valuation_sql
    assert "create constraint trigger trg_stock_movement_line_valuation" in valuation_sql
