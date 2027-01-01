from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

AttributeType = Literal["text", "number", "select", "bool"]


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
