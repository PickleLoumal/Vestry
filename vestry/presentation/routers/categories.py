"""
Categories router.

Provides category and subcategory CRUD operations.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path

from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.presentation.dependencies import verify_bearer_token
from vestry.presentation.schemas.categories import (
    CategoryCreateRequest,
    CategoryDeleteResponse,
    CategoryListResponse,
    CategoryResponse,
    CategoryUpdateRequest,
)

router = APIRouter()


def _get_repo() -> LedgerCategoryRepository:
    """Get repository instance."""
    return LedgerCategoryRepository()


@router.get("", dependencies=[Depends(verify_bearer_token)])
async def list_categories() -> CategoryListResponse:
    """
    List all categories.

    Returns:
        List of categories for dropdown selection.
    """
    try:
        repo = _get_repo()
        categories = await repo.list_categories()

        return CategoryListResponse(
            items=[CategoryResponse.model_validate(cat) for cat in categories],
            total=len(categories),
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post(
    "", response_model=CategoryResponse, dependencies=[Depends(verify_bearer_token)]
)
async def create_category(request: CategoryCreateRequest) -> CategoryResponse:
    """Create a category or subcategory."""
    repo = _get_repo()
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
    dependencies=[Depends(verify_bearer_token)],
)
async def get_category(
    category_id: str = Path(..., description="Category ID"),
) -> CategoryResponse:
    """Get one category by ID."""
    repo = _get_repo()
    row = await repo.get_by_id(category_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Category not found")
    return CategoryResponse.model_validate(row)


@router.patch(
    "/{category_id}",
    response_model=CategoryResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def update_category(
    request: CategoryUpdateRequest,
    category_id: str = Path(..., description="Category ID"),
) -> CategoryResponse:
    """Update a category, including parent relationship."""
    repo = _get_repo()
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
    dependencies=[Depends(verify_bearer_token)],
)
async def delete_category(
    category_id: str = Path(..., description="Category ID"),
) -> CategoryDeleteResponse:
    """Delete a category."""
    repo = _get_repo()
    deleted = await repo.delete(category_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Category not found")
    return CategoryDeleteResponse(success=True, message="Category deleted")
