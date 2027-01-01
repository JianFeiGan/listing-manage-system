from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

WarehouseType = Literal["self", "platform", "third_party"]
WarehouseStatus = Literal["active", "disabled"]
AdjustmentChangeType = Literal["inbound", "outbound", "manual_adjust"]
SupplierStatus = Literal["active", "disabled"]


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


class SupplierCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    contact: dict[str, Any] = Field(default_factory=dict)
    qualifications: dict[str, Any] = Field(default_factory=dict)
    rating: Decimal = Field(default=Decimal("0"), ge=0, le=5)
    status: SupplierStatus = "active"


class SupplierUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    contact: dict[str, Any] | None = None
    qualifications: dict[str, Any] | None = None
    rating: Decimal | None = Field(default=None, ge=0, le=5)
    status: SupplierStatus | None = None

    @model_validator(mode="after")
    def _reject_blank_name(self) -> SupplierUpdate:
        """显式传 name: null 或 "" 拒绝，避免把供应商名称清空。"""
        if "name" in self.model_fields_set and (self.name is None or self.name == ""):
            raise ValueError("name 不能为空")
        return self


class SupplierResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    contact: dict[str, Any]
    qualifications: dict[str, Any]
    rating: Decimal
    status: SupplierStatus
    created_at: datetime
    updated_at: datetime | None


class SupplierListResponse(BaseModel):
    items: list[SupplierResponse]
    total: int
    page: int
    page_size: int


class SourcingOfferCreate(BaseModel):
    supplier_id: UUID
    sku_id: UUID
    price: Decimal = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    moq: int = Field(default=1, ge=1)
    lead_time_days: int = Field(default=0, ge=0)


class SourcingOfferUpdate(BaseModel):
    price: Decimal | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    moq: int | None = Field(default=None, ge=1)
    lead_time_days: int | None = Field(default=None, ge=0)


class SourcingOfferResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    supplier_id: UUID
    sku_id: UUID
    price: Decimal
    currency: str
    moq: int
    lead_time_days: int
    created_at: datetime
    updated_at: datetime | None


class SourcingOfferListResponse(BaseModel):
    items: list[SourcingOfferResponse]
    total: int
    page: int
    page_size: int


class PurchaseOrderLineCreate(BaseModel):
    sku_id: UUID
    qty: int = Field(gt=0)
    price: Decimal = Field(ge=0)


class PurchaseOrderCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    supplier_id: UUID
    currency: str = Field(default="CNY", min_length=3, max_length=3)
    expected_at: datetime | None = None
    remark: str | None = Field(default=None, max_length=500)
    lines: list[PurchaseOrderLineCreate] = Field(min_length=1, max_length=500)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)


class PurchaseOrderLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sku_id: UUID
    qty: int
    price: Decimal
    received_qty: int


class PurchaseOrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    supplier_id: UUID
    status: str
    total_amount: Decimal
    currency: str
    expected_at: datetime | None
    remark: str | None
    created_at: datetime
    updated_at: datetime | None


class PurchaseOrderDetailResponse(PurchaseOrderResponse):
    lines: list[PurchaseOrderLineResponse]


class PurchaseOrderListResponse(BaseModel):
    items: list[PurchaseOrderResponse]
    total: int
    page: int
    page_size: int


class PurchaseOrderReceiveLine(BaseModel):
    line_id: UUID
    qty: int = Field(gt=0)


class PurchaseOrderTransitionRequest(BaseModel):
    action: Literal["submit", "approve", "reject", "order", "cancel", "close", "receive"]
    comment: str | None = None
    warehouse_id: UUID | None = None
    lines: list[PurchaseOrderReceiveLine] | None = Field(default=None, min_length=1)


class ApprovalRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    biz_type: str
    biz_id: UUID
    node: str
    approver_id: UUID
    decision: str
    comment: str | None
    created_at: datetime


class PurchaseReturnLineCreate(BaseModel):
    sku_id: UUID
    qty: int = Field(gt=0)
    price: Decimal = Field(ge=0)


class PurchaseReturnCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    po_id: UUID
    warehouse_id: UUID
    reason: str | None = Field(default=None, max_length=500)
    lines: list[PurchaseReturnLineCreate] = Field(min_length=1)


class PurchaseReturnLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sku_id: UUID
    qty: int
    price: Decimal


class PurchaseReturnResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    po_id: UUID
    warehouse_id: UUID
    status: str
    reason: str | None
    created_at: datetime
    updated_at: datetime | None


class PurchaseReturnDetailResponse(PurchaseReturnResponse):
    lines: list[PurchaseReturnLineResponse]


class PurchaseReturnListResponse(BaseModel):
    items: list[PurchaseReturnResponse]
    total: int
    page: int
    page_size: int


class PurchaseReturnTransitionRequest(BaseModel):
    action: Literal["confirm", "cancel"]


class StockTransferLineCreate(BaseModel):
    sku_id: UUID
    qty: int = Field(gt=0)


class StockTransferCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    from_warehouse_id: UUID
    to_warehouse_id: UUID
    lines: list[StockTransferLineCreate] = Field(min_length=1, max_length=500)


class StockTransferLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sku_id: UUID
    qty: int


class StockTransferResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    from_warehouse_id: UUID
    to_warehouse_id: UUID
    status: str
    created_at: datetime
    updated_at: datetime | None


class StockTransferDetailResponse(StockTransferResponse):
    lines: list[StockTransferLineResponse]


class StockTransferListResponse(BaseModel):
    items: list[StockTransferResponse]
    total: int
    page: int
    page_size: int


class StockTransferTransitionRequest(BaseModel):
    action: Literal["ship", "receive", "cancel"]


class StockCountCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    warehouse_id: UUID


class StockCountLineUpsert(BaseModel):
    sku_id: UUID
    counted_qty: int = Field(ge=0)


class StockCountLinesUpdate(BaseModel):
    lines: list[StockCountLineUpsert] = Field(min_length=1, max_length=1000)


class StockCountLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sku_id: UUID
    book_qty: int
    counted_qty: int | None


class StockCountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    warehouse_id: UUID
    status: str
    created_at: datetime
    updated_at: datetime | None


class StockCountDetailResponse(StockCountResponse):
    lines: list[StockCountLineResponse]


class StockCountListResponse(BaseModel):
    items: list[StockCountResponse]
    total: int
    page: int
    page_size: int


class StockCountTransitionRequest(BaseModel):
    action: Literal["start", "complete", "cancel"]


class OpeningImportRow(BaseModel):
    """期初导入单行：字段均给默认值，单行非法数据进入 failures 而非整单 422。"""

    warehouse_name: str = ""
    sku_code: str = ""
    qty: int = 0


class OpeningImportRequest(BaseModel):
    import_key: str = Field(min_length=1, max_length=128)
    rows: list[OpeningImportRow] = Field(min_length=1, max_length=1000)


class OpeningImportFailure(BaseModel):
    row: int
    warehouse_name: str
    sku_code: str
    reason: str


class OpeningImportResponse(BaseModel):
    import_id: str
    import_key: str
    total: int
    succeeded: int
    failed: int
    failures: list[OpeningImportFailure]


class InventoryWarningResponse(BaseModel):
    warehouse_id: UUID
    sku_id: UUID
    on_hand: int
    available: int
    safety_stock: int
    warning_type: Literal["safety_stock", "out_of_stock"]


class ReconciliationItemInput(BaseModel):
    sku_id: UUID
    platform_qty: int = Field(ge=0)


class ReconciliationCreate(BaseModel):
    warehouse_id: UUID
    items: list[ReconciliationItemInput] = Field(min_length=1, max_length=1000)


class ReconciliationItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    sku_id: UUID
    local_qty: int
    platform_qty: int
    diff_qty: int
    status: str


class ReconciliationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    warehouse_id: UUID
    source: str
    status: str
    total: int
    mismatched: int


class ReconciliationDetailResponse(ReconciliationResponse):
    items: list[ReconciliationItemResponse]


class ReconciliationListResponse(BaseModel):
    items: list[ReconciliationResponse]
    total: int
    page: int
    page_size: int
