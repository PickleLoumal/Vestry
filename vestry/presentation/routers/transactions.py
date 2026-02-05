"""
Transactions router.

Provides CRUD operations for daily bookkeeping with Firefly III.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository
from vestry.presentation.dependencies import verify_bearer_token
from vestry.presentation.schemas.transactions import (
    AccountsForTypeResponse,
    AllAccountsResponse,
    TransactionCreateRequest,
    TransactionCreateResponse,
    TransactionDeleteResponse,
    TransactionListResponse,
    TransactionResponse,
    TransactionUpdateRequest,
)

router = APIRouter()


def _get_repo() -> FireflyTransactionRepository:
    """Get repository instance."""
    return FireflyTransactionRepository()


def _map_type_to_firefly(tx_type: str) -> str:
    """Map frontend type to Firefly III type."""
    mapping = {
        "expense": "withdrawal",
        "income": "deposit",
        "transfer": "transfer",
    }
    return mapping.get(tx_type, "withdrawal")


def _map_firefly_to_type(firefly_type: str) -> str:
    """Map Firefly III type to frontend type."""
    mapping = {
        "withdrawal": "expense",
        "deposit": "income",
        "transfer": "transfer",
    }
    return mapping.get(firefly_type.lower(), "expense")


# =============================================================================
# Transaction CRUD
# =============================================================================


@router.get("/raw", dependencies=[Depends(verify_bearer_token)])
async def transactions_raw(
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(50, ge=1, le=500, description="Records per page"),
) -> dict[str, Any]:
    """
    Fetch raw transactions from Firefly III.

    Args:
        page: Page number (1-indexed).
        limit: Maximum records per page.

    Returns:
        Raw Firefly API response.
    """
    try:
        repo = _get_repo()
        return await repo.get_raw_page(page=page, limit=limit)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/list", dependencies=[Depends(verify_bearer_token)])
async def list_transactions(
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(50, ge=1, le=500, description="Records per page"),
    start_date: date | None = Query(None, description="Filter by start date"),
    end_date: date | None = Query(None, description="Filter by end date"),
) -> TransactionListResponse:
    """
    List transactions with pagination and optional date filtering.

    Args:
        page: Page number (1-indexed).
        limit: Maximum records per page.
        start_date: Optional start date filter.
        end_date: Optional end date filter.

    Returns:
        Paginated list of transactions.
    """
    try:
        repo = _get_repo()

        if start_date and end_date:
            transactions = await repo.get_by_date_range(start_date, end_date)
            total = len(transactions)
            # Manual pagination for date-filtered results
            start_idx = (page - 1) * limit
            end_idx = start_idx + limit
            transactions = transactions[start_idx:end_idx]
        else:
            transactions, total = await repo.get_page(page=page, limit=limit)

        return TransactionListResponse(
            transactions=[
                TransactionResponse(
                    id=tx.id,
                    # Domain TransactionType enum already has correct values (expense/income/transfer)
                    transaction_type=tx.transaction_type.value,
                    amount=float(tx.amount),
                    currency=tx.currency,
                    description=tx.description,
                    transaction_date=tx.date,
                    source_account=tx.source_account or "",
                    destination_account=tx.destination_account or "",
                    category=tx.category,
                    tags=tx.tags,
                )
                for tx in transactions
            ],
            total=total,
            page=page,
            limit=limit,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("", dependencies=[Depends(verify_bearer_token)])
async def create_transaction(
    request: TransactionCreateRequest,
) -> TransactionCreateResponse:
    """
    Create a new transaction.

    Uses Firefly III's double-entry bookkeeping:
    - expense: Asset account -> Expense account
    - income: Revenue account -> Asset account
    - transfer: Asset account -> Asset account

    Args:
        request: Transaction creation request.

    Returns:
        Created transaction with success status.
    """
    try:
        repo = _get_repo()
        firefly_type = _map_type_to_firefly(request.transaction_type)

        tx = await repo.create_transaction(
            transaction_type=firefly_type,
            amount=request.amount,
            description=request.description,
            tx_date=request.transaction_date,
            source_id=request.source_account_id,
            destination_id=request.destination_account_id,
            category_name=request.category_name,
            tags=request.tags if request.tags else None,
            notes=request.notes,
        )

        if tx:
            return TransactionCreateResponse(
                success=True,
                transaction=TransactionResponse(
                    id=tx.id,
                    # Domain TransactionType enum already has correct values
                    transaction_type=tx.transaction_type.value,
                    amount=float(tx.amount),
                    currency=tx.currency,
                    description=tx.description,
                    transaction_date=tx.date,
                    source_account=tx.source_account or "",
                    destination_account=tx.destination_account or "",
                    category=tx.category,
                    tags=tx.tags,
                ),
                message="Transaction created successfully",
            )
        else:
            return TransactionCreateResponse(
                success=False,
                transaction=None,
                message="Failed to create transaction",
            )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.put("/{transaction_id}", dependencies=[Depends(verify_bearer_token)])
async def update_transaction(
    transaction_id: str,
    request: TransactionUpdateRequest,
) -> TransactionCreateResponse:
    """
    Update an existing transaction.

    Args:
        transaction_id: Transaction ID to update.
        request: Fields to update.

    Returns:
        Updated transaction with success status.
    """
    try:
        repo = _get_repo()

        firefly_type = None
        if request.transaction_type:
            firefly_type = _map_type_to_firefly(request.transaction_type)

        tx = await repo.update_transaction(
            transaction_id=transaction_id,
            transaction_type=firefly_type,
            amount=request.amount,
            description=request.description,
            tx_date=request.transaction_date,
            source_id=request.source_account_id,
            destination_id=request.destination_account_id,
            category_name=request.category_name,
            tags=request.tags,
        )

        if tx:
            return TransactionCreateResponse(
                success=True,
                transaction=TransactionResponse(
                    id=tx.id,
                    # Domain TransactionType enum already has correct values
                    transaction_type=tx.transaction_type.value,
                    amount=float(tx.amount),
                    currency=tx.currency,
                    description=tx.description,
                    transaction_date=tx.date,
                    source_account=tx.source_account or "",
                    destination_account=tx.destination_account or "",
                    category=tx.category,
                    tags=tx.tags,
                ),
                message="Transaction updated successfully",
            )
        else:
            return TransactionCreateResponse(
                success=False,
                transaction=None,
                message="Failed to update transaction",
            )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.delete("/{transaction_id}", dependencies=[Depends(verify_bearer_token)])
async def delete_transaction(
    transaction_id: str,
) -> TransactionDeleteResponse:
    """
    Delete a transaction.

    Args:
        transaction_id: Transaction ID to delete.

    Returns:
        Deletion status.
    """
    try:
        repo = _get_repo()
        success = await repo.delete_transaction(transaction_id)

        return TransactionDeleteResponse(
            success=success,
            message="Transaction deleted successfully" if success else "Failed to delete transaction",
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# =============================================================================
# Accounts for Transaction Form
# =============================================================================


@router.get("/accounts/for-type", dependencies=[Depends(verify_bearer_token)])
async def get_accounts_for_type(
    transaction_type: Literal["expense", "income", "transfer"] = Query(
        description="Transaction type to get accounts for"
    ),
) -> AccountsForTypeResponse:
    """
    Get accounts suitable for a transaction type.

    - expense: source = asset accounts, destination = expense accounts
    - income: source = revenue accounts, destination = asset accounts
    - transfer: source = asset accounts, destination = asset accounts

    Args:
        transaction_type: Type of transaction.

    Returns:
        Source and destination account options.
    """
    try:
        repo = _get_repo()
        firefly_type = _map_type_to_firefly(transaction_type)
        result = await repo.get_accounts_for_type(firefly_type)

        return AccountsForTypeResponse(
            source_accounts=[
                {
                    "id": acc["id"],
                    "name": acc["name"],
                    "account_type": acc["type"],
                    "currency_code": acc["currency_code"],
                    "current_balance": acc["current_balance"],
                }
                for acc in result["source_accounts"]
            ],
            destination_accounts=[
                {
                    "id": acc["id"],
                    "name": acc["name"],
                    "account_type": acc["type"],
                    "currency_code": acc["currency_code"],
                    "current_balance": acc["current_balance"],
                }
                for acc in result["destination_accounts"]
            ],
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/accounts/all", dependencies=[Depends(verify_bearer_token)])
async def get_all_accounts() -> AllAccountsResponse:
    """
    Get all accounts of all types.

    Returns:
        List of all accounts.
    """
    try:
        repo = _get_repo()
        accounts = await repo.get_all_accounts()

        return AllAccountsResponse(
            accounts=[
                {
                    "id": acc["id"],
                    "name": acc["name"],
                    "account_type": acc["type"],
                    "currency_code": acc["currency_code"],
                    "current_balance": acc["current_balance"],
                }
                for acc in accounts
            ]
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
