from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

SPU_STATUSES = ("draft", "on_sale", "off_sale", "archived")
PLATFORMS = ("amazon", "ebay", "tiktok_shop", "temu")

AttributeType = Literal["text", "number", "select", "bool"]
ProjectStatus = Literal[
    "draft", "in_progress", "review", "approved", "rejected", "converted", "cancelled"
]
TransitionAction = Literal["start", "submit_review", "approve", "reject", "cancel", "convert"]
TaskStatus = Literal["todo", "in_progress", "done"]
SampleStatus = Literal["requested", "sampling", "shipped", "accepted", "rejected"]
SpuStatus = Literal["draft", "on_sale", "off_sale", "archived"]
PlatformCode = Literal["amazon", "ebay", "tiktok_shop", "temu"]


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    parent_id: UUID | None = None


class CategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    parent_id: UUID | None
    path: str


class AttributeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    type: AttributeType
    required: bool = False


class AttributeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    category_id: UUID
    name: str
    type: AttributeType
    required: bool


class DevelopmentProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    target_market: str | None = Field(default=None, max_length=100)
    target_platform: str | None = Field(default=None, max_length=50)
    target_cost: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    target_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    owner_id: UUID | None = None


class DevelopmentProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    target_market: str | None = Field(default=None, max_length=100)
    target_platform: str | None = Field(default=None, max_length=50)
    target_cost: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    target_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    owner_id: UUID | None = None

    @model_validator(mode="after")
    def _name_not_null(self) -> DevelopmentProjectUpdate:
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name 不能为空")
        return self


class DevelopmentProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    target_market: str | None
    target_platform: str | None
    target_cost: Decimal | None
    target_price: Decimal | None
    owner_id: UUID | None
    status: ProjectStatus
    created_at: datetime
    updated_at: datetime | None


class DevelopmentProjectListResponse(BaseModel):
    items: list[DevelopmentProjectResponse]
    total: int
    page: int
    page_size: int


class TransitionRequest(BaseModel):
    action: TransitionAction
    comment: str | None = Field(default=None, max_length=500)
    spu_code: str | None = Field(default=None, min_length=1, max_length=100)
    spu_name: str | None = Field(default=None, min_length=1, max_length=200)
    sku_codes: list[Annotated[str, Field(min_length=1, max_length=100)]] | None = None

    @model_validator(mode="after")
    def _convert_requires_product_fields(self) -> TransitionRequest:
        if self.action == "convert" and (
            not self.spu_code or not self.spu_name or not self.sku_codes
        ):
            raise ValueError("convert 需要 spu_code、spu_name 与至少一个 sku_code")
        return self


class TransitionResponse(DevelopmentProjectResponse):
    spu_id: UUID | None = None
    sku_ids: list[UUID] | None = None


class ReviewRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    reviewer_id: UUID
    decision: str
    comment: str | None
    created_at: datetime


class DevelopmentTaskCreate(BaseModel):
    project_id: UUID
    title: str = Field(min_length=1, max_length=200)
    assignee_id: UUID | None = None
    due_at: datetime | None = None


class DevelopmentTaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    assignee_id: UUID | None = None
    status: TaskStatus | None = None
    due_at: datetime | None = None

    @model_validator(mode="after")
    def _required_fields_not_null(self) -> DevelopmentTaskUpdate:
        for field in ("title", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} 不能为空")
        return self


class DevelopmentTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    title: str
    assignee_id: UUID | None
    status: TaskStatus
    due_at: datetime | None


class DevelopmentTaskListResponse(BaseModel):
    items: list[DevelopmentTaskResponse]
    total: int
    page: int
    page_size: int


class SampleCreate(BaseModel):
    stage: str = Field(min_length=1, max_length=50)
    result: str | None = Field(default=None, max_length=500)


class SampleUpdate(BaseModel):
    status: SampleStatus | None = None
    result: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _status_not_null(self) -> SampleUpdate:
        if "status" in self.model_fields_set and self.status is None:
            raise ValueError("status 不能为空")
        return self


class SampleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    stage: str
    status: SampleStatus
    result: str | None


class SpuCreate(BaseModel):
    code: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=200)
    category_id: UUID | None = None
    i18n: dict[str, Any] = Field(default_factory=dict)
    cost_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    sale_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    currency: str = Field(default="CNY", min_length=3, max_length=3)


class SpuUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    category_id: UUID | None = None
    status: SpuStatus | None = None
    i18n: dict[str, Any] = Field(default_factory=dict)
    cost_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    sale_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    currency: str = Field(default="CNY", min_length=3, max_length=3)

    @model_validator(mode="after")
    def _required_fields_not_null(self) -> SpuUpdate:
        for field in ("name", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} 不能为空")
        return self


class SpuResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    category_id: UUID | None
    status: SpuStatus
    i18n: dict[str, Any]
    cost_price: Decimal | None
    sale_price: Decimal | None
    currency: str


class SpuListResponse(BaseModel):
    items: list[SpuResponse]
    total: int
    page: int
    page_size: int


class SkuCreate(BaseModel):
    code: str = Field(min_length=1, max_length=100)
    barcode: str | None = Field(default=None, max_length=100)
    spec: dict[str, Any] = Field(default_factory=dict)
    cost_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    sale_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    currency: str | None = Field(default=None, min_length=3, max_length=3)


class SkuUpdate(BaseModel):
    barcode: str | None = Field(default=None, max_length=100)
    spec: dict[str, Any] | None = None
    status: str | None = Field(default=None, min_length=1, max_length=32)
    cost_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    sale_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    currency: str | None = Field(default=None, min_length=3, max_length=3)

    @model_validator(mode="after")
    def _required_fields_not_null(self) -> SkuUpdate:
        for field in ("spec", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} 不能为空")
        return self


class SkuResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    spu_id: UUID
    code: str
    barcode: str | None
    spec: dict[str, Any]
    status: str
    cost_price: Decimal | None
    sale_price: Decimal | None
    currency: str | None


class SkuResolveRequest(BaseModel):
    codes: list[str] | None = None
    ids: list[UUID] | None = None

    @model_validator(mode="after")
    def _validate_resolve_scope(self) -> SkuResolveRequest:
        if not (self.codes or self.ids):
            raise ValueError("codes 与 ids 至少提供一个非空列表")
        if len(self.codes or []) > 500 or len(self.ids or []) > 500:
            raise ValueError("单次最多解析 500 个 SKU")
        return self


class ResolvedSku(BaseModel):
    id: str
    code: str
    status: str


class SkuResolveResponse(BaseModel):
    items: list[ResolvedSku]
    missing_codes: list[str]
    missing_ids: list[str]


class ProductImageCreate(BaseModel):
    url: str = Field(min_length=1, max_length=1000)
    kind: str = Field(default="main", min_length=1, max_length=32)
    sort: int = Field(default=0, ge=0, le=2_147_483_647)


class ProductImageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    spu_id: UUID
    url: str
    kind: str
    sort: int


class ChannelMappingCreate(BaseModel):
    spu_id: UUID
    platform: PlatformCode
    channel_fields: dict[str, Any]


class ChannelMappingUpdate(BaseModel):
    channel_fields: dict[str, Any]


class ChannelMappingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    spu_id: UUID
    platform: PlatformCode
    channel_fields: dict[str, Any]


class SpuImportSku(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    barcode: str | None = Field(default=None, max_length=100)
    spec: dict[str, Any] = Field(default_factory=dict)
    cost_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    sale_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)


class SpuImportItem(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    category_id: UUID | None = None
    status: SpuStatus = "draft"
    i18n: dict[str, Any] = Field(default_factory=dict)
    cost_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    sale_price: Decimal | None = Field(default=None, max_digits=18, decimal_places=4)
    currency: str = Field(default="CNY", min_length=3, max_length=3)
    skus: list[SpuImportSku] = Field(default_factory=list)


class SpuImportRequest(BaseModel):
    import_key: str = Field(min_length=1, max_length=128)
    items: list[SpuImportItem] = Field(min_length=1, max_length=1000)


class SpuImportFailure(BaseModel):
    row: int
    code: str
    reason: str


class SpuImportResponse(BaseModel):
    import_id: UUID
    import_key: str
    total: int
    succeeded: int
    failed: int
    failures: list[SpuImportFailure]
