"""
Categories router.

Provides category and subcategory CRUD operations.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Path
from sqlalchemy.exc import IntegrityError

from vestry.ledger.repositories.category import (
    CategoryHasChildrenError,
    CategoryReorderError,
)
from vestry.logging import get_logger
from vestry.presentation.dependencies.ledger import CategoryRepositoryDep
from vestry.presentation.schemas.categories import (
    CategoryBulkDeleteRequest,
    CategoryBulkDeleteResponse,
    CategoryCreateRequest,
    CategoryDeleteResponse,
    CategoryListResponse,
    CategoryReorderRequest,
    CategoryResponse,
    CategoryUndoDeleteRequest,
    CategoryUpdateRequest,
)

router = APIRouter()
logger = get_logger(__name__)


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
        logger.exception("category_list_error")
        raise HTTPException(
            status_code=502, detail="Failed to fetch categories"
        ) from exc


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
            color=request.color,
            sort_order=request.sort_order,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return CategoryResponse.model_validate(row)


@router.patch("/reorder", response_model=CategoryListResponse)
async def reorder_categories(
    request: CategoryReorderRequest,
    repo: CategoryRepositoryDep,
) -> CategoryListResponse:
    """Batch reorder / reparent categories (max depth 1, same type only)."""
    try:
        items = await repo.reorder(
            [
                {
                    "id": item.id,
                    "parent_id": item.parent_id,
                    "sort_order": item.sort_order,
                }
                for item in request.items
            ]
        )
    except CategoryReorderError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return CategoryListResponse(
        items=[CategoryResponse.model_validate(item) for item in items],
        total=len(items),
    )


@router.post("/bulk-delete", response_model=CategoryBulkDeleteResponse)
async def bulk_delete_categories(
    request: CategoryBulkDeleteRequest,
    repo: CategoryRepositoryDep,
) -> CategoryBulkDeleteResponse:
    """Delete a category selection only when the full operation is valid."""
    try:
        deleted_count = await repo.delete_many(request.category_ids)
    except (CategoryHasChildrenError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return CategoryBulkDeleteResponse(
        success=True,
        deleted_count=deleted_count,
        message=f"Removed {deleted_count} categories",
    )


@router.post("/undo-delete", response_model=CategoryDeleteResponse)
async def undo_delete_category(
    request: CategoryUndoDeleteRequest,
    repo: CategoryRepositoryDep,
) -> CategoryDeleteResponse:
    try:
        await repo.undo_delete(request.undo_token)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="Category or budget changed; undo is unavailable"
        ) from exc
    return CategoryDeleteResponse(success=True, message="Category restored")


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
            color=patch.get("color"),
            sort_order=patch.get("sort_order"),
            patch_icon_key="icon_key" in patch,
            patch_parent_id="parent_id" in patch,
            patch_color="color" in patch,
            patch_notes="notes" in patch,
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
    try:
        undo_token = await repo.delete_with_undo(category_id)
    except CategoryHasChildrenError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not undo_token:
        raise HTTPException(status_code=404, detail="Category not found")
    return CategoryDeleteResponse(
        success=True, message="Category removed", undo_token=undo_token
    )
