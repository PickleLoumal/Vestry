"""
Accounts router.

Handles account management operations for Firefly III.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path

from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository
from vestry.presentation.dependencies import verify_bearer_token
from vestry.presentation.schemas.accounts import (
    AccountResponse,
    AccountUpdateRequest,
    AccountUpdateResponse,
)

router = APIRouter()


@router.get("/{account_id}", dependencies=[Depends(verify_bearer_token)])
async def get_account(
    account_id: str = Path(..., description="Firefly III account ID"),
) -> AccountResponse:
    """
    Fetch a single account by ID.

    Args:
        account_id: Firefly III account ID.

    Returns:
        Account data.
    """
    try:
        repo = FireflyTransactionRepository()
        account_data = await repo.get_account_by_id(account_id)

        if not account_data:
            raise HTTPException(status_code=404, detail=f"Account {account_id} not found")

        attrs = account_data.get("attributes", {})
        return AccountResponse(
            id=account_data.get("id", ""),
            name=attrs.get("name", ""),
            type=attrs.get("type", ""),
            currency_code=attrs.get("currency_code", "HKD"),
            current_balance=float(attrs.get("current_balance", 0) or 0),
            account_role=attrs.get("account_role"),
            include_net_worth=attrs.get("include_net_worth", True),
            notes=attrs.get("notes"),
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.put("/{account_id}", dependencies=[Depends(verify_bearer_token)])
async def update_account(
    request: AccountUpdateRequest,
    account_id: str = Path(..., description="Firefly III account ID"),
) -> AccountUpdateResponse:
    """
    Update an account in Firefly III.

    Args:
        request: Account update request with fields to update.
        account_id: Firefly III account ID.

    Returns:
        Update result with updated account data.
    """
    try:
        repo = FireflyTransactionRepository()

        # Check if account exists first
        existing_account = await repo.get_account_by_id(account_id)
        if not existing_account:
            raise HTTPException(status_code=404, detail=f"Account {account_id} not found")

        # Update account
        updated_account = await repo.update_account(
            account_id=account_id,
            name=request.name,
            currency_code=request.currency_code,
            account_role=request.account_role,
            include_net_worth=request.include_net_worth,
            notes=request.notes,
        )

        if not updated_account:
            return AccountUpdateResponse(
                success=False,
                account=None,
                message="Failed to update account. Check server logs for details.",
            )

        attrs = updated_account.get("attributes", {})
        account_response = AccountResponse(
            id=updated_account.get("id", ""),
            name=attrs.get("name", ""),
            type=attrs.get("type", ""),
            currency_code=attrs.get("currency_code", "HKD"),
            current_balance=float(attrs.get("current_balance", 0) or 0),
            account_role=attrs.get("account_role"),
            include_net_worth=attrs.get("include_net_worth", True),
            notes=attrs.get("notes"),
        )

        return AccountUpdateResponse(
            success=True,
            account=account_response,
            message=f"Account {account_id} updated successfully",
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/", dependencies=[Depends(verify_bearer_token)])
async def list_accounts(
    account_type: str | None = None,
) -> dict[str, Any]:
    """
    List all accounts, optionally filtered by type.

    Args:
        account_type: Optional account type filter (asset, liabilities, etc.).

    Returns:
        List of accounts.
    """
    try:
        repo = FireflyTransactionRepository()

        if account_type:
            accounts = await repo._fetch_accounts_by_type(account_type)
        else:
            accounts = []
            for acct_type in ["asset", "liabilities", "expense", "revenue"]:
                accounts.extend(await repo._fetch_accounts_by_type(acct_type))

        return {
            "data": accounts,
            "count": len(accounts),
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

