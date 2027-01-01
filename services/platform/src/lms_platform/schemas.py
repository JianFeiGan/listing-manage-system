from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

PLATFORMS = ("amazon", "ebay", "tiktok_shop", "temu")

PlatformCode = Literal["amazon", "ebay", "tiktok_shop", "temu"]
AccountStatus = Literal["active", "disabled"]
ShopStatus = Literal["pending", "active", "disabled"]


class PlatformAccountCreate(BaseModel):
    platform: PlatformCode
    name: str = Field(min_length=1, max_length=200)


class PlatformAccountUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    status: AccountStatus | None = None


class PlatformAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    platform: str
    name: str
    status: str


class PlatformAccountListResponse(BaseModel):
    items: list[PlatformAccountResponse]
    total: int
    page: int
    page_size: int


class ShopCreate(BaseModel):
    platform_account_id: UUID
    external_id: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=200)
    country: str | None = Field(default=None, min_length=2, max_length=2)
    marketplace: str | None = Field(default=None, max_length=100)


class ShopUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    country: str | None = Field(default=None, min_length=2, max_length=2)
    marketplace: str | None = Field(default=None, max_length=100)
    status: ShopStatus | None = None


class ShopResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    platform_account_id: UUID
    external_id: str
    name: str
    country: str | None
    marketplace: str | None
    status: str


class ShopListResponse(BaseModel):
    items: list[ShopResponse]
    total: int
    page: int
    page_size: int


class CredentialCreate(BaseModel):
    platform: PlatformCode
    client_id: str = Field(min_length=1)
    client_secret: str = Field(min_length=1)


class CredentialResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    platform: str
    status: str


class AuthorizeBody(BaseModel):
    code: str = Field(min_length=1)
    state: str = Field(min_length=1)


class AuthorizeUrlResponse(BaseModel):
    authorize_url: str
    state: str


class AuthorizeResponse(BaseModel):
    shop_id: UUID
    status: str
    expires_at: datetime | None
