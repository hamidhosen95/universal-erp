"""Exact-decimal inventory valuation primitives (E47).

This module is intentionally a pure domain layer. Database persistence, company scope, GL posting,
permissions, and transactional movement integration belong to the E47 service/SQL boundary; callers
must not treat these calculations alone as a posted valuation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal
import uuid

ValuationMethod = Literal["FIFO", "MOVING_AVERAGE", "SPECIFIC"]
_QUANTITY_QUANTUM = Decimal("0.0001")
_VALUE_QUANTUM = Decimal("0.0001")


def _quantity(value: Decimal) -> Decimal:
    if not value.is_finite() or value <= 0 or value != value.quantize(_QUANTITY_QUANTUM):
        raise ValueError("quantity must be positive and have at most four decimal places")
    return value


def _unit_cost(value: Decimal) -> Decimal:
    if not value.is_finite() or value < 0 or value != value.quantize(_VALUE_QUANTUM):
        raise ValueError("unit cost must be non-negative and have at most four decimal places")
    return value


def _money(value: Decimal) -> Decimal:
    return value.quantize(_VALUE_QUANTUM, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class CostLayer:
    """An immutable receipt-cost identity with a changing available quantity in the state snapshot."""

    layer_id: uuid.UUID
    received_on: date
    quantity_remaining: Decimal
    unit_cost: Decimal
    value_remaining: Decimal | None = None

    def __post_init__(self) -> None:
        if self.quantity_remaining < 0 or self.quantity_remaining != self.quantity_remaining.quantize(
            _QUANTITY_QUANTUM
        ):
            raise ValueError("layer remaining quantity must be non-negative at four-decimal scale")
        _unit_cost(self.unit_cost)
        if self.value_remaining is None:
            object.__setattr__(self, "value_remaining", _money(self.quantity_remaining * self.unit_cost))
        elif self.value_remaining < 0 or self.value_remaining != self.value_remaining.quantize(
            _VALUE_QUANTUM
        ):
            raise ValueError("layer remaining value must be non-negative at four-decimal scale")


@dataclass(frozen=True)
class ValuationState:
    method: ValuationMethod
    quantity: Decimal = Decimal("0.0000")
    value: Decimal = Decimal("0.0000")
    layers: tuple[CostLayer, ...] = ()

    def __post_init__(self) -> None:
        if self.method not in ("FIFO", "MOVING_AVERAGE", "SPECIFIC"):
            raise ValueError("unsupported inventory valuation method")
        if self.quantity < 0 or self.quantity != self.quantity.quantize(_QUANTITY_QUANTUM):
            raise ValueError("on-hand quantity must be non-negative at four-decimal scale")
        if self.value < 0 or self.value != self.value.quantize(_VALUE_QUANTUM):
            raise ValueError("inventory value must be non-negative at four-decimal scale")
        if self.method == "MOVING_AVERAGE" and self.layers:
            raise ValueError("moving-average valuation uses the aggregate pool, not FIFO layers")
        if self.method != "MOVING_AVERAGE":
            if sum((layer.quantity_remaining for layer in self.layers), Decimal("0")) != self.quantity:
                raise ValueError("cost-layer quantities must equal the valuation state's on-hand quantity")
            if (
                sum((layer.value_remaining or Decimal("0") for layer in self.layers), Decimal("0"))
                != self.value
            ):
                raise ValueError("cost-layer values must equal the valuation state's inventory value")


@dataclass(frozen=True)
class SpecificAllocation:
    layer_id: uuid.UUID
    quantity: Decimal

    def __post_init__(self) -> None:
        _quantity(self.quantity)


@dataclass(frozen=True)
class IssueResult:
    state: ValuationState
    issue_value: Decimal
    allocations: tuple[SpecificAllocation, ...]


def receive(
    state: ValuationState,
    *,
    layer_id: uuid.UUID,
    received_on: date,
    quantity: Decimal,
    unit_cost: Decimal,
) -> ValuationState:
    """Add an explicitly-costed receipt; callers must supply the actual cost basis, never a guessed default."""
    quantity = _quantity(quantity)
    unit_cost = _unit_cost(unit_cost)
    received_value = _money(quantity * unit_cost)
    if state.method == "MOVING_AVERAGE":
        return ValuationState(
            method=state.method,
            quantity=state.quantity + quantity,
            value=state.value + received_value,
        )
    if any(layer.layer_id == layer_id for layer in state.layers):
        raise ValueError("receipt cost-layer identifier already exists")
    layers = (*state.layers, CostLayer(layer_id, received_on, quantity, unit_cost))
    return ValuationState(
        method=state.method,
        quantity=state.quantity + quantity,
        value=state.value + received_value,
        layers=layers,
    )


def issue(
    state: ValuationState,
    *,
    quantity: Decimal,
    specific_allocations: tuple[SpecificAllocation, ...] = (),
) -> IssueResult:
    """Value an issue and return a new state; insufficiency and invalid specific picks fail closed."""
    quantity = _quantity(quantity)
    if quantity > state.quantity:
        raise ValueError("issue quantity exceeds valued on-hand quantity")
    if state.method == "MOVING_AVERAGE":
        if specific_allocations:
            raise ValueError("specific layer allocations are only valid for specific identification")
        if state.quantity == 0:
            raise ValueError("cannot issue from an empty valuation pool")
        average_cost = state.value / state.quantity
        issue_value = _money(quantity * average_cost)
        if issue_value > state.value:
            issue_value = state.value
        return IssueResult(
            state=ValuationState(
                method=state.method,
                quantity=state.quantity - quantity,
                value=state.value - issue_value,
            ),
            issue_value=issue_value,
            allocations=(),
        )

    if state.method == "SPECIFIC":
        if not specific_allocations:
            raise ValueError("specific identification requires explicit source-layer allocations")
        if sum((a.quantity for a in specific_allocations), Decimal("0")) != quantity:
            raise ValueError("specific allocations must equal the issue quantity exactly")
        allocated: dict[uuid.UUID, Decimal] = {}
        by_id = {layer.layer_id: layer for layer in state.layers}
        for allocation in specific_allocations:
            if allocation.layer_id not in by_id:
                raise ValueError("specific allocation names an unknown cost layer")
            allocated[allocation.layer_id] = (
                allocated.get(allocation.layer_id, Decimal("0")) + allocation.quantity
            )
        remaining: list[CostLayer] = []
        issue_value = Decimal("0")
        for layer in state.layers:
            used = allocated.get(layer.layer_id, Decimal("0"))
            if used > layer.quantity_remaining:
                raise ValueError("specific allocation exceeds the selected layer's remaining quantity")
            assert layer.value_remaining is not None
            layer_issue_value = (
                layer.value_remaining
                if used == layer.quantity_remaining
                else min(
                    layer.value_remaining, _money(layer.value_remaining * used / layer.quantity_remaining)
                )
            )
            issue_value += layer_issue_value
            remaining.append(
                CostLayer(
                    layer.layer_id,
                    layer.received_on,
                    layer.quantity_remaining - used,
                    layer.unit_cost,
                    layer.value_remaining - layer_issue_value,
                )
            )
        specific_remaining = tuple(remaining)
        issue_value = _money(issue_value)
        return IssueResult(
            state=ValuationState(
                method=state.method,
                quantity=state.quantity - quantity,
                value=state.value - issue_value,
                layers=specific_remaining,
            ),
            issue_value=issue_value,
            allocations=specific_allocations,
        )

    if specific_allocations:
        raise ValueError("specific layer allocations are only valid for specific identification")
    remaining_to_issue = quantity
    issue_value = Decimal("0")
    new_layers: list[CostLayer] = []
    allocations: list[SpecificAllocation] = []
    ordered = sorted(state.layers, key=lambda layer: (layer.received_on, layer.layer_id.hex))
    for layer in ordered:
        used = min(layer.quantity_remaining, remaining_to_issue)
        assert layer.value_remaining is not None
        layer_issue_value = (
            (
                layer.value_remaining
                if used == layer.quantity_remaining
                else min(
                    layer.value_remaining, _money(layer.value_remaining * used / layer.quantity_remaining)
                )
            )
            if used
            else Decimal("0.0000")
        )
        if used:
            issue_value += layer_issue_value
            remaining_to_issue -= used
            allocations.append(SpecificAllocation(layer.layer_id, used))
        new_layers.append(
            CostLayer(
                layer.layer_id,
                layer.received_on,
                layer.quantity_remaining - used,
                layer.unit_cost,
                layer.value_remaining - layer_issue_value,
            )
        )
    if remaining_to_issue:
        raise ValueError("cost layers do not cover the valuation state's on-hand quantity")
    issue_value = _money(issue_value)
    return IssueResult(
        state=ValuationState(
            method=state.method,
            quantity=state.quantity - quantity,
            value=state.value - issue_value,
            layers=tuple(new_layers),
        ),
        issue_value=issue_value,
        allocations=tuple(allocations),
    )
