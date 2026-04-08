"""
Schemas for category and subcategory management.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CategoryCreateRequest(BaseModel):
    """Request payload for creating a category."""

    model_config = ConfigDict(strict=False)

    name: str = Field(..., min_length=1, max_length=255)
    category_type: Literal["income", "expense"] = Field(default="expense")
    parent_id: str | None = None
    notes: str | None = None
    icon_key: str | None = Field(default=None, max_length=64)


class CategoryUpdateRequest(BaseModel):
    """Request payload for updating a category."""

    model_config = ConfigDict(strict=False)

    name: str | None = Field(default=None, min_length=1, max_length=255)
    category_type: Literal["income", "expense"] | None = None
    parent_id: str | None = None
    notes: str | None = None
    icon_key: str | None = Field(default=None, max_length=64)


class CategoryResponse(BaseModel):
    """Category response payload."""

    model_config = ConfigDict(strict=True)

    id: str
    name: str
    category_type: str = Field(alias="type")
    parent_id: str | None = None
    full_path: str
    depth: int
    is_leaf: bool
    is_budgetable: bool = True
    notes: str | None = None
    icon_key: str | None = None


class CategoryListResponse(BaseModel):
    """List response for categories."""

    model_config = ConfigDict(strict=True)

    items: list[CategoryResponse]
    total: int


class CategoryDeleteResponse(BaseModel):
    """Deletion response for categories."""

    model_config = ConfigDict(strict=True)

    success: bool
    message: str
