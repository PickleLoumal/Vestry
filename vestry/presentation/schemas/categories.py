"""
Schemas for category and subcategory management.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _normalize_color(value: str | None) -> str | None:
    if value is None:
        return None
    raw = value.strip()
    if not raw:
        return None
    if not raw.startswith("#"):
        raw = f"#{raw}"
    body = raw[1:]
    if len(body) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in body):
        msg = "color must be a #RRGGBB hex value"
        raise ValueError(msg)
    return f"#{body.upper()}"


def _normalize_name(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    if not normalized:
        raise ValueError("category name cannot be blank")
    return normalized


class CategoryCreateRequest(BaseModel):
    """Request payload for creating a category."""

    model_config = ConfigDict(strict=False, extra="forbid")

    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description=(
            "Name within an income/expense type and parent. Different types or "
            "parents may share the same name; returned IDs identify each category."
        ),
    )
    category_type: Literal["income", "expense"] = Field(default="expense")
    parent_id: str | None = None
    notes: str | None = None
    icon_key: str | None = Field(default=None, max_length=64)
    color: str | None = Field(default=None, max_length=7)
    sort_order: int | None = Field(default=None, ge=0)

    @field_validator("color")
    @classmethod
    def validate_color(cls, value: str | None) -> str | None:
        return _normalize_color(value)

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, value: str) -> str:
        normalized = _normalize_name(value)
        if normalized is None:  # pragma: no cover - required field
            raise ValueError("category name is required")
        return normalized


class CategoryUpdateRequest(BaseModel):
    """Request payload for updating a category."""

    model_config = ConfigDict(strict=False)

    name: str | None = Field(default=None, min_length=1, max_length=255)
    category_type: Literal["income", "expense"] | None = None
    parent_id: str | None = None
    notes: str | None = None
    icon_key: str | None = Field(default=None, max_length=64)
    color: str | None = Field(default=None, max_length=7)
    sort_order: int | None = Field(default=None, ge=0)

    @field_validator("color")
    @classmethod
    def validate_color(cls, value: str | None) -> str | None:
        return _normalize_color(value)

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        return _normalize_name(value)


class CategoryReorderItem(BaseModel):
    """One row in a sibling reorder / reparent batch."""

    model_config = ConfigDict(strict=False)

    id: str
    parent_id: str | None = None
    sort_order: int = Field(..., ge=0)


class CategoryReorderRequest(BaseModel):
    """Batch reorder / reparent categories (max depth 1)."""

    model_config = ConfigDict(strict=False)

    items: list[CategoryReorderItem] = Field(..., min_length=1)


class CategoryBulkDeleteRequest(BaseModel):
    """Delete a validated category selection atomically."""

    model_config = ConfigDict(strict=False)

    category_ids: list[str] = Field(..., min_length=1, max_length=500)


class CategoryBulkDeleteResponse(BaseModel):
    """Result of an atomic category selection deletion."""

    model_config = ConfigDict(strict=True)

    success: bool
    deleted_count: int
    message: str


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
    color: str | None = None
    sort_order: int = 0
    archived_at: datetime | None = None
    created_at: datetime | None = None
    transaction_count: int = 0
    last_applied_at: datetime | None = None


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
    undo_token: str | None = None


class CategoryUndoDeleteRequest(BaseModel):
    """An opaque server-owned category removal receipt."""

    undo_token: str
