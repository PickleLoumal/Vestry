"""
Categories router.

Provides category listing for transaction forms.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository
from vestry.presentation.dependencies import verify_bearer_token
from vestry.presentation.schemas.transactions import (
    CategoriesListResponse,
    CategoryResponse,
)

router = APIRouter()


def _get_repo() -> FireflyTransactionRepository:
    """Get repository instance."""
    return FireflyTransactionRepository()


@router.get("", dependencies=[Depends(verify_bearer_token)])
async def list_categories() -> CategoriesListResponse:
    """
    List all categories.

    Returns:
        List of categories for dropdown selection.
    """
    try:
        repo = _get_repo()
        categories = await repo.get_categories()

        return CategoriesListResponse(
            categories=[
                CategoryResponse(
                    id=cat["id"],
                    name=cat["name"],
                    notes=cat.get("notes"),
                )
                for cat in categories
            ]
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
