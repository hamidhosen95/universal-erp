"""The subledger arithmetic, shared by receivables and payables (epics E05 and E06).

Both sides of the ledger ask the same five questions — where does an amount land, how signed is a
document, how overdue is an item, does the subledger agree with its control account, and is a
difference allowed to survive — and the answer differs only in the sign. They are written once
here so that a fix to one is a fix to both.

Two things are deliberately *not* here: anything that touches the database, and anything that
knows the word "customer" or "supplier". The direction lives in `payables.AP` and
`receivables.AR`, which are descriptors (party type, control account type, which document types
increase the balance, whether the balance is a debit or a credit).

Why the sign rule matters enough to have its own paragraph: a document's open amount is stored in
**ledger sign**, so `sum(open_amount)` equals the control account's `sum(debit - credit)` and
`reconcile()` is a plain comparison. If a payable had been stored as a positive "amount payable",
a reconciliation would have to negate one side — and would then also pass with *both* sides wrong.
"""

from __future__ import annotations

import datetime
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from app.finance.schemas import AgingRowOut
from app.platform.errors import AppError, ErrorCode

ZERO = Decimal("0")

#: Document types that increase the balance of the *debit* side (receivables).
DEBIT_TYPES: tuple[str, ...] = ("INVOICE", "DEBIT_NOTE")


@dataclass(frozen=True)
class Bucket:
    """One aging bucket: `from_days` to `to_days` overdue, both ends inclusive."""

    index: int
    from_days: int
    to_days: int | None

    @property
    def label(self) -> str:
        if self.to_days is None:
            return f"{self.from_days}+"
        if self.from_days == self.to_days:
            return f"{self.from_days}"
        return f"{self.from_days}\u2013{self.to_days}"


def buckets_from_edges(edges: Sequence[int]) -> list[Bucket]:
    """Turn tenant-supplied bucket edges into buckets, refusing anything ambiguous.

    `{0, 31, 61, 91}` means 0-30, 31-60, 61-90 and 91+. Edges must start at zero and strictly
    increase: a gap would silently lose an amount, an overlap would count it twice, and both are
    refused rather than repaired.
    """
    values = list(edges)
    if not values:
        raise AppError(ErrorCode.FIN_AR_AGING_INVALID, "at least one aging edge is required")
    if len(values) > 12:
        raise AppError(ErrorCode.FIN_AR_AGING_INVALID, "at most 12 aging edges are supported")
    if values[0] != 0:
        raise AppError(
            ErrorCode.FIN_AR_AGING_INVALID,
            f"the first aging edge must be 0, not {values[0]}",
        )
    for previous, current in zip(values, values[1:], strict=False):
        if current <= previous:
            raise AppError(
                ErrorCode.FIN_AR_AGING_INVALID,
                f"aging edges must strictly increase: {current} follows {previous}",
            )
    for value in values:
        if value < 0 or value > 3650:
            raise AppError(
                ErrorCode.FIN_AR_AGING_INVALID,
                f"aging edges must lie between 0 and 3650 days, got {value}",
            )

    buckets: list[Bucket] = []
    for index, start in enumerate(values):
        end = values[index + 1] - 1 if index + 1 < len(values) else None
        buckets.append(Bucket(index=index, from_days=start, to_days=end))
    return buckets


def bucket_index(days_overdue: int, buckets: Sequence[Bucket]) -> int:
    """Which bucket an amount that is `days_overdue` overdue belongs to (last bucket is open)."""
    for bucket in buckets:
        if bucket.to_days is None or days_overdue <= bucket.to_days:
            return bucket.index
    return len(buckets) - 1  # pragma: no cover - the last bucket is always open-ended


@dataclass(frozen=True)
class OpenItem:
    """One open document, as the aging report sees it."""

    party_code: str
    party_name: str
    due_date: datetime.date
    open_amount: Decimal


def age(
    items: Iterable[OpenItem], as_of: datetime.date, edges: Sequence[int]
) -> tuple[list[AgingRowOut], list[Decimal], Decimal]:
    """Age open items into buckets per party.

    An item not yet due sits in the first bucket, because it is not overdue at all: `days_overdue`
    is clamped at zero rather than allowed to go negative and invent a "future" bucket.
    """
    buckets = buckets_from_edges(edges)
    rows: dict[str, dict[str, object]] = {}
    for item in items:
        row = rows.setdefault(
            item.party_code,
            {
                "party_name": item.party_name,
                "amounts": [ZERO for _ in buckets],
            },
        )
        days = (as_of - item.due_date).days
        index = bucket_index(max(days, 0), buckets)
        amounts = row["amounts"]
        assert isinstance(amounts, list)
        amounts[index] = amounts[index] + item.open_amount

    totals = [ZERO for _ in buckets]
    out: list[AgingRowOut] = []
    for code in sorted(rows):
        amounts = rows[code]["amounts"]
        assert isinstance(amounts, list)
        for index, amount in enumerate(amounts):
            totals[index] = totals[index] + amount
        out.append(
            AgingRowOut(
                party_code=code,
                party_name=str(rows[code]["party_name"]),
                buckets=amounts,
                total=sum(amounts, ZERO),
            )
        )
    return out, totals, sum(totals, ZERO)


@dataclass(frozen=True)
class Reconciliation:
    subledger: Decimal
    ledger: Decimal

    @property
    def difference(self) -> Decimal:
        return self.subledger - self.ledger

    @property
    def reconciled(self) -> bool:
        return self.difference == ZERO


def reconcile(subledger: Decimal, ledger_total: Decimal) -> Reconciliation:
    """Compare the subledger with the ledger. The comparison never rounds a difference away."""
    return Reconciliation(subledger=subledger, ledger=ledger_total)


def assert_reconciled(
    result: Reconciliation,
    *,
    what: str,
    code: ErrorCode = None,  # type: ignore[assignment]
) -> Reconciliation:
    """A difference is a refusal: the report is withheld rather than printed with a footnote."""
    if not result.reconciled:
        raise AppError(
            code or ErrorCode.FIN_AR_UNRECONCILED,
            f"{what}: the subledger says {result.subledger} and the ledger says {result.ledger}"
            f" (difference {result.difference})",
            extra={"subledger": str(result.subledger), "ledger": str(result.ledger)},
        )
    return result


def open_amount_at_posting(
    document_type: str,
    total: Decimal,
    *,
    primary_types: Sequence[str] = DEBIT_TYPES,
    liability_side: bool = False,
) -> Decimal:
    """The signed open amount a document creates when it posts, in *ledger* sign.

    A receivable is a debit, so an invoice opens positive. A payable is a credit, so a bill opens
    **negative** — and `sum(open_amount)` therefore equals the control account's `sum(debit -
    credit)` on both sides with no negation anywhere in the comparison. Storing a positive "amount
    payable" instead would let a reconciliation pass with one side negated, and with both wrong.
    """
    mine = document_type in primary_types
    if liability_side:
        return -total if mine else total
    return total if mine else -total


def allocation_effect(kind: str, amount: Decimal) -> tuple[Decimal, Decimal]:
    """The journal legs of an allocation, as (debit, credit) on the *non-control* account.

    A receipt debits cash; a write-off debits an expense; a credit-note set-off posts nothing at
    all, because both documents are already in the ledger and the move is subledger-only. A
    payment is the mirror and is built by `payables` from the same helper with the sides swapped —
    this function answers "does money move, and by how much", which is the same question on both
    sides.
    """
    if kind == "CREDIT_NOTE":
        return ZERO, ZERO
    return amount, amount
