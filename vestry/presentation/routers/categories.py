"""
Categories router.

Provides category and subcategory CRUD operations.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Path

from vestry.presentation.dependencies.ledger import CategoryRepositoryDep
from vestry.presentation.schemas.categories import (
    CategoryCreateRequest,
    CategoryDeleteResponse,
    CategoryListResponse,
    CategoryResponse,
    CategoryUpdateRequest,
)

router = APIRouter()


@router.get("")
async def list_categories(repo: CategoryRepositoryDep) -> CategoryListResponse:
    """
    List all categories.

    Returns:
        List of categories for dropdown selection.
    """
    try:
        categories = await repo.list_categories()

        return CategoryListResponse(
            items=[CategoryResponse.model_validate(cat) for cat in categories],
            total=len(categories),
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("", response_model=CategoryResponse)
async def create_category(
    request: CategoryCreateRequest,
    repo: CategoryRepositoryDep,
) -> CategoryResponse:
    """Create a category or subcategory."""
    try:
        row = await repo.create(
            name=request.name,
            category_type=request.category_type,
            parent_id=request.parent_id,
            notes=request.notes,
            icon_key=request.icon_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return CategoryResponse.model_validate(row)


@router.get(
    "/{category_id}",
    response_model=CategoryResponse,
)
async def get_category(
    repo: CategoryRepositoryDep,
    category_id: str = Path(..., description="Category ID"),
) -> CategoryResponse:
    """Get one category by ID."""
    row = await repo.get_by_id(category_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Category not found")
    return CategoryResponse.model_validate(row)


@router.patch(
    "/{category_id}",
    response_model=CategoryResponse,
)
async def update_category(
    request: CategoryUpdateRequest,
    repo: CategoryRepositoryDep,
    category_id: str = Path(..., description="Category ID"),
) -> CategoryResponse:
    """Update a category, including parent relationship."""
    patch = request.model_dump(exclude_unset=True)
    try:
        row = await repo.update(
            category_id=category_id,
            name=patch.get("name"),
            parent_id=patch.get("parent_id"),
            notes=patch.get("notes"),
            category_type=patch.get("category_type"),
            icon_key=patch.get("icon_key"),
            patch_icon_key="icon_key" in patch,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if row is None:
        raise HTTPException(status_code=404, detail="Category not found")
    return CategoryResponse.model_validate(row)


@router.delete(
    "/{category_id}",
    response_model=CategoryDeleteResponse,
)
async def delete_category(
    repo: CategoryRepositoryDep,
    category_id: str = Path(..., description="Category ID"),
) -> CategoryDeleteResponse:
    """Delete a category."""
    deleted = await repo.delete(category_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Category not found")
    return CategoryDeleteResponse(success=True, message="Category deleted")
