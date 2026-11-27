"""Wire contracts for inventory masters and quantity movements (epic E46)."""

from __future__ import annotations

import datetime
import uuid
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator, model_validator


_QUANTITY_SCALE = Decimal("0.0001")


def _four_decimal_places(value: Decimal) -> Decimal:
    if value != value.quantize(_QUANTITY_SCALE):
        raise ValueError("quantity supports at most four decimal places")
    return value


class StockItemCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=40, pattern=r"^[A-Z0-9][A-Z0-9._-]*$")
    description: str = Field(min_length=1, max_length=200)
    base_uom: str = Field(min_length=1, max_length=12, pattern=r"^[A-Z][A-Z0-9._-]*$")


class StockItemRead(BaseModel):
    id: uuid.UUID
    sku: str
    description: str
    base_uom: str
    status: str
    version: int


class WarehouseCreate(BaseModel):
    company_id: uuid.UUID | None = None
    code: str = Field(min_length=1, max_length=40, pattern=r"^[A-Z0-9][A-Z0-9._-]*$")
    name: str = Field(min_length=1, max_length=200)


class WarehouseRead(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID | None
    code: str
    name: str
    status: str
    version: int


class MovementLineIn(BaseModel):
    item_id: uuid.UUID
    warehouse_id: uuid.UUID
    quantity: Decimal = Field(gt=0)

    @field_validator("quantity")
    @classmethod
    def _scale(cls, value: Decimal) -> Decimal:
        return _four_decimal_places(value)


class MovementPost(BaseModel):
    company_id: uuid.UUID | None = None
    movement_on: datetime.date
    reason: str | None = Field(default=None, max_length=500)
    lines: list[MovementLineIn] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def _unique_locations(self) -> MovementPost:
        locations = [(line.item_id, line.warehouse_id) for line in self.lines]
        if len(locations) != len(set(locations)):
            raise ValueError("an item may appear only once per warehouse in a movement")
        return self


class TransferLineIn(BaseModel):
    item_id: uuid.UUID
    source_warehouse_id: uuid.UUID
    destination_warehouse_id: uuid.UUID
    quantity: Decimal = Field(gt=0)

    @field_validator("quantity")
    @classmethod
    def _scale(cls, value: Decimal) -> Decimal:
        return _four_decimal_places(value)

    @model_validator(mode="after")
    def _different_warehouses(self) -> TransferLineIn:
        if self.source_warehouse_id == self.destination_warehouse_id:
            raise ValueError("a transfer must move between two different warehouses")
        return self


class TransferPost(BaseModel):
    company_id: uuid.UUID | None = None
    movement_on: datetime.date
    reason: str | None = Field(default=None, max_length=500)
    lines: list[TransferLineIn] = Field(min_length=1, max_length=250)

    @model_validator(mode="after")
    def _unique_legs(self) -> TransferPost:
        locations: list[tuple[uuid.UUID, uuid.UUID]] = []
        for line in self.lines:
            locations.extend(
                (
                    (line.item_id, line.source_warehouse_id),
                    (line.item_id, line.destination_warehouse_id),
                )
            )
        if len(locations) != len(set(locations)):
            raise ValueError("each item and warehouse may appear only once in a transfer")
        return self


class AdjustmentLineIn(BaseModel):
    item_id: uuid.UUID
    warehouse_id: uuid.UUID
    quantity: Decimal = Field(gt=0)
    direction: str = Field(pattern="^(INCREASE|DECREASE)$")

    @field_validator("quantity")
    @classmethod
    def _scale(cls, value: Decimal) -> Decimal:
        return _four_decimal_places(value)


class AdjustmentPost(BaseModel):
    company_id: uuid.UUID | None = None
    movement_on: datetime.date
    reason: str = Field(min_length=8, max_length=500)
    lines: list[AdjustmentLineIn] = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason_not_blank(cls, value: str) -> str:
        if len(value.strip()) < 8:
            raise ValueError("adjustments require a reason of at least eight non-space characters")
        return value.strip()

    @model_validator(mode="after")
    def _unique_locations(self) -> AdjustmentPost:
        locations = [(line.item_id, line.warehouse_id) for line in self.lines]
        if len(locations) != len(set(locations)):
            raise ValueError("an item may appear only once per warehouse in an adjustment")
        return self


class MovementLineRead(BaseModel):
    line_no: int
    item_id: uuid.UUID
    sku: str
    warehouse_id: uuid.UUID
    warehouse_code: str
    direction: str
    quantity: Decimal


class MovementRead(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID | None
    movement_type: str
    movement_on: datetime.date
    reason: str | None
    idempotent_replay: bool = False
    lines: list[MovementLineRead]


class StockBalanceRead(BaseModel):
    item_id: uuid.UUID
    sku: str
    description: str
    base_uom: str
    warehouse_id: uuid.UUID
    warehouse_code: str
    company_id: uuid.UUID | None
    quantity_on_hand: Decimal


class MovementSummaryRead(BaseModel):
    id: uuid.UUID
    company_id: uuid.UUID | None
    movement_type: str
    movement_on: datetime.date
    posted_at: datetime.datetime
    reason: str | None
    line_count: int


class BalanceDriftRead(BaseModel):
    company_id: uuid.UUID | None
    warehouse_id: uuid.UUID
    item_id: uuid.UUID
    ledger_quantity: Decimal
    projected_quantity: Decimal


class BalanceCheckRead(BaseModel):
    consistent: bool
    positions_checked: int
    discrepancies: int
    discrepancies_truncated: bool
    drift: list[BalanceDriftRead]


class BalanceRebuildRead(BaseModel):
    tenant_id: uuid.UUID
    positions_rebuilt: int
