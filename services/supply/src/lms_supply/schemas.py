from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

WarehouseType = Literal["self", "platform", "third_party"]
WarehouseStatus = Literal["active", "disabled"]
AdjustmentChangeType = Literal["inbound", "outbound", "manual_adjust"]


class WarehouseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    type: WarehouseType
    status: WarehouseStatus = "active"


class WarehouseUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    type: WarehouseType | None = None
    status: WarehouseStatus | None = None


class WarehouseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    type: WarehouseType
    status: WarehouseStatus
    created_at: datetime
    updated_at: datetime | None


class WarehouseListResponse(BaseModel):
    items: list[WarehouseResponse]
    total: int
    page: int
    page_size: int


class SafetyStockUpdate(BaseModel):
    warehouse_id: UUID
    sku_id: UUID
    safety_stock: int = Field(ge=0)


class InventoryBalanceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    warehouse_id: UUID
    sku_id: UUID
    on_hand: int
    available: int
    reserved: int
    in_transit: int
    frozen: int
    safety_stock: int
    version: int
    updated_at: datetime | None


class InventoryBalanceListResponse(BaseModel):
    items: list[InventoryBalanceResponse]
    total: int
    page: int
    page_size: int


class InventoryAdjustmentCreate(BaseModel):
    warehouse_id: UUID
    sku_id: UUID
    change_type: AdjustmentChangeType
    qty: int
    reason: str | None = None

    @model_validator(mode="after")
    def _check_qty(self) -> InventoryAdjustmentCreate:
        """inbound/outbound 必须为正数；manual_adjust 允许正负但不允许 0。"""
        if self.change_type in ("inbound", "outbound") and self.qty <= 0:
            raise ValueError(f"{self.change_type} 要求 qty > 0")
        if self.change_type == "manual_adjust" and self.qty == 0:
            raise ValueError("manual_adjust 要求 qty 非零")
        return self


class InventoryLedgerResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    warehouse_id: UUID
    sku_id: UUID
    change_type: str
    qty_delta: int
    before_qty: int
    after_qty: int
    ref_type: str
    ref_id: UUID
    occurred_at: datetime


class InventoryLedgerListResponse(BaseModel):
    items: list[InventoryLedgerResponse]
    total: int
    page: int
    page_size: int
