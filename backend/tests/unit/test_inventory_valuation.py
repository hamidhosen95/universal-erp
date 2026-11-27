"""Exact-decimal E47 valuation primitives; persistence and GL parity are covered separately."""

from __future__ import annotations

import datetime
import random
import uuid
from decimal import Decimal

import pytest

from app.inventory.valuation import (
    CostLayer,
    SpecificAllocation,
    ValuationState,
    issue,
    receive,
)

D = Decimal


def _layer(on: int, quantity: str, cost: str, *, seed: int) -> CostLayer:
    return CostLayer(
        uuid.UUID(int=seed),
        datetime.date(2026, 1, on),
        D(quantity),
        D(cost),
    )


def test_fifo_consumes_oldest_layers_and_preserves_quantity_and_value() -> None:
    state = ValuationState("FIFO")
    state = receive(
        state,
        layer_id=uuid.UUID(int=2),
        received_on=datetime.date(2026, 1, 2),
        quantity=D("3"),
        unit_cost=D("7.50"),
    )
    state = receive(
        state,
        layer_id=uuid.UUID(int=1),
        received_on=datetime.date(2026, 1, 1),
        quantity=D("2"),
        unit_cost=D("5.00"),
    )

    result = issue(state, quantity=D("4"))

    assert result.issue_value == D("25.0000")
    assert [(a.layer_id.int, a.quantity) for a in result.allocations] == [
        (1, D("2")),
        (2, D("2")),
    ]
    assert result.state.quantity == D("1.0000")
    assert result.state.value == D("7.5000")
    assert sum((layer.quantity_remaining for layer in result.state.layers), D("0")) == result.state.quantity
    assert (
        sum((layer.value_remaining or D("0") for layer in result.state.layers), D("0")) == result.state.value
    )


def test_moving_average_uses_weighted_cost_and_carries_exact_value() -> None:
    state = ValuationState("MOVING_AVERAGE")
    state = receive(
        state,
        layer_id=uuid.UUID(int=1),
        received_on=datetime.date(2026, 1, 1),
        quantity=D("2"),
        unit_cost=D("10"),
    )
    state = receive(
        state,
        layer_id=uuid.UUID(int=2),
        received_on=datetime.date(2026, 1, 2),
        quantity=D("3"),
        unit_cost=D("20"),
    )

    result = issue(state, quantity=D("2"))

    assert result.issue_value == D("32.0000")
    assert result.state.quantity == D("3.0000")
    assert result.state.value == D("48.0000")
    assert result.state.layers == ()


def test_specific_identification_consumes_only_the_named_layer() -> None:
    state = ValuationState("SPECIFIC")
    first, second = uuid.UUID(int=1), uuid.UUID(int=2)
    state = receive(
        state, layer_id=first, received_on=datetime.date(2026, 1, 1), quantity=D("4"), unit_cost=D("4")
    )
    state = receive(
        state, layer_id=second, received_on=datetime.date(2026, 1, 2), quantity=D("3"), unit_cost=D("9")
    )

    result = issue(
        state,
        quantity=D("2"),
        specific_allocations=(SpecificAllocation(second, D("2")),),
    )

    assert result.issue_value == D("18.0000")
    assert result.state.quantity == D("5.0000")
    assert result.state.value == D("25.0000")
    assert {layer.layer_id: layer.quantity_remaining for layer in result.state.layers} == {
        first: D("4.0000"),
        second: D("1.0000"),
    }


@pytest.mark.parametrize(
    ("method", "allocations"),
    [
        ("FIFO", ()),
        ("MOVING_AVERAGE", ()),
    ],
)
def test_all_methods_refuse_issues_beyond_valued_on_hand(method: str, allocations: tuple) -> None:
    state = ValuationState(method)  # type: ignore[arg-type]
    state = receive(
        state,
        layer_id=uuid.UUID(int=1),
        received_on=datetime.date(2026, 1, 1),
        quantity=D("1"),
        unit_cost=D("2"),
    )
    with pytest.raises(ValueError, match="exceeds valued on-hand"):
        issue(state, quantity=D("1.0001"), specific_allocations=allocations)


def test_specific_identification_requires_complete_valid_layer_picks() -> None:
    state = ValuationState("SPECIFIC")
    layer_id = uuid.UUID(int=1)
    state = receive(
        state, layer_id=layer_id, received_on=datetime.date(2026, 1, 1), quantity=D("2"), unit_cost=D("5")
    )
    state = receive(
        state,
        layer_id=uuid.UUID(int=3),
        received_on=datetime.date(2026, 1, 2),
        quantity=D("1"),
        unit_cost=D("6"),
    )

    with pytest.raises(ValueError, match="requires explicit"):
        issue(state, quantity=D("1"))
    with pytest.raises(ValueError, match="equal the issue quantity"):
        issue(state, quantity=D("1"), specific_allocations=(SpecificAllocation(layer_id, D("0.5")),))
    with pytest.raises(ValueError, match="unknown cost layer"):
        issue(state, quantity=D("1"), specific_allocations=(SpecificAllocation(uuid.UUID(int=2), D("1")),))
    with pytest.raises(ValueError, match="exceeds the selected layer"):
        issue(state, quantity=D("2.5"), specific_allocations=(SpecificAllocation(layer_id, D("2.5")),))


def test_fifo_and_specific_conserve_value_under_randomized_receipt_issue_sequences() -> None:
    rng = random.Random(4701)
    for method in ("FIFO", "SPECIFIC"):
        state = ValuationState(method)  # type: ignore[arg-type]
        for index in range(1, 25):
            quantity = D(rng.randint(1, 30)) / D("10")
            unit_cost = D(rng.randint(0, 2500)) / D("100")
            state = receive(
                state,
                layer_id=uuid.UUID(int=index),
                received_on=datetime.date(2026, 1, 1) + datetime.timedelta(days=index),
                quantity=quantity,
                unit_cost=unit_cost,
            )
            if index % 3 == 0:
                issue_quantity = min(state.quantity, D(rng.randint(1, 10)) / D("10"))
                if method == "SPECIFIC":
                    eligible = [layer for layer in state.layers if layer.quantity_remaining > 0]
                    picked = eligible[0]
                    issue_quantity = min(issue_quantity, picked.quantity_remaining)
                    picks = (SpecificAllocation(picked.layer_id, issue_quantity),)
                else:
                    picks = ()
                result = issue(state, quantity=issue_quantity, specific_allocations=picks)
                assert result.state.quantity == state.quantity - issue_quantity
                assert result.state.value == state.value - result.issue_value
                assert (
                    sum((layer.quantity_remaining for layer in result.state.layers), D("0"))
                    == result.state.quantity
                )
                assert (
                    sum((layer.value_remaining or D("0") for layer in result.state.layers), D("0"))
                    == result.state.value
                )
                state = result.state


def test_weighted_average_conserves_value_under_randomized_receipt_issue_sequences() -> None:
    rng = random.Random(4702)
    state = ValuationState("MOVING_AVERAGE")
    for index in range(1, 80):
        if state.quantity == 0 or rng.random() < 0.65:
            quantity = D(rng.randint(1, 50)) / D("10")
            unit_cost = D(rng.randint(0, 5000)) / D("100")
            state = receive(
                state,
                layer_id=uuid.UUID(int=index),
                received_on=datetime.date(2026, 2, 1) + datetime.timedelta(days=index),
                quantity=quantity,
                unit_cost=unit_cost,
            )
        else:
            issue_quantity = min(state.quantity, D(rng.randint(1, 50)) / D("10"))
            result = issue(state, quantity=issue_quantity)
            assert result.state.quantity == state.quantity - issue_quantity
            assert result.state.value == state.value - result.issue_value
            state = result.state


@pytest.mark.parametrize("method", ["FIFO", "MOVING_AVERAGE", "SPECIFIC"])
def test_four_decimal_random_sequences_conserve_the_exact_book_value(method: str) -> None:
    """Exercise adversarial quantity/cost scales and assert receipts = issues + carrying value."""
    rng = random.Random(47_000 + sum(ord(char) for char in method))
    state = ValuationState(method)  # type: ignore[arg-type]
    received_value = D("0.0000")
    issued_value = D("0.0000")

    def scaled(ticks: int) -> Decimal:
        return D(ticks).scaleb(-4)

    for index in range(1, 101):
        quantity = scaled(rng.randint(1, 5000))
        unit_cost = scaled(rng.randint(0, 3_000_000))
        before = state.value
        state = receive(
            state,
            layer_id=uuid.UUID(int=index),
            received_on=datetime.date(2026, 3, 1) + datetime.timedelta(days=index),
            quantity=quantity,
            unit_cost=unit_cost,
        )
        received_value += state.value - before

        if state.quantity == 0 or rng.random() >= 0.6:
            continue
        quantity_ticks = int(state.quantity * D("10000"))
        issue_quantity = scaled(rng.randint(1, quantity_ticks))
        picks: tuple[SpecificAllocation, ...] = ()
        if method == "SPECIFIC":
            left = int(issue_quantity * D("10000"))
            allocations: list[SpecificAllocation] = []
            for layer in state.layers:
                available = int(layer.quantity_remaining * D("10000"))
                used = min(left, available)
                if used:
                    allocations.append(SpecificAllocation(layer.layer_id, scaled(used)))
                    left -= used
                if left == 0:
                    break
            assert left == 0
            picks = tuple(allocations)

        result = issue(state, quantity=issue_quantity, specific_allocations=picks)
        issued_value += result.issue_value
        state = result.state
        assert state.quantity >= 0 and state.value >= 0
        assert state.value == received_value - issued_value

    assert state.value == received_value - issued_value


def test_fifo_rounding_residual_is_carried_to_the_last_quantity_unit() -> None:
    state = ValuationState("FIFO")
    state = receive(
        state,
        layer_id=uuid.UUID(int=1),
        received_on=datetime.date(2026, 1, 1),
        quantity=D("0.0003"),
        unit_cost=D("0.5000"),
    )
    first = issue(state, quantity=D("0.0001"))
    second = issue(first.state, quantity=D("0.0001"))
    final = issue(second.state, quantity=D("0.0001"))

    assert state.value == D("0.0002")
    assert first.issue_value + second.issue_value + final.issue_value == state.value
    assert final.state.quantity == final.state.value == D("0.0000")


def test_rejects_invalid_cost_and_duplicate_layer_identity() -> None:
    state = ValuationState("FIFO")
    with pytest.raises(ValueError, match="unit cost must be non-negative"):
        receive(
            state,
            layer_id=uuid.UUID(int=1),
            received_on=datetime.date(2026, 1, 1),
            quantity=D("1"),
            unit_cost=D("-1"),
        )
    state = receive(
        state,
        layer_id=uuid.UUID(int=1),
        received_on=datetime.date(2026, 1, 1),
        quantity=D("1"),
        unit_cost=D("1"),
    )
    with pytest.raises(ValueError, match="identifier already exists"):
        receive(
            state,
            layer_id=uuid.UUID(int=1),
            received_on=datetime.date(2026, 1, 2),
            quantity=D("1"),
            unit_cost=D("1"),
        )
