"""
Accounts router.

Handles account management operations for self-hosted ledger.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.presentation.dependencies import verify_bearer_token
from vestry.presentation.schemas.accounts import (
    AccountCreateRequest,
    AccountCreateResponse,
    AccountDeleteResponse,
    AccountResponse,
    AccountUpdateRequest,
    AccountUpdateResponse,
)

router = APIRouter()


def _get_repo(ledger_id: str | None = None) -> LedgerAccountRepository:
    return LedgerAccountRepository(ledger_id=ledger_id)


@router.get("/{account_id}", dependencies=[Depends(verify_bearer_token)])
async def get_account(
    account_id: str = Path(..., description="Ledger account ID"),
    ledger_id: str | None = Query(default=None, description="Optional ledger ID"),
) -> AccountResponse:
    """
    Fetch a single account by ID.

    Args:
        account_id: Ledger account ID.

    Returns:
        Account data.
    """
    try:
        repo = _get_repo(ledger_id)
        account_data = await repo.get_account_by_id(account_id)

        if not account_data:
            raise HTTPException(
                status_code=404, detail=f"Account {account_id} not found"
            )

        return AccountResponse(
            id=account_data.get("id", ""),
            name=account_data.get("name", ""),
            type=account_data.get("type", ""),
            currency_code=account_data.get("currency_code", "HKD"),
            current_balance=float(account_data.get("current_balance", 0) or 0),
            account_role=account_data.get("account_role"),
            include_net_worth=account_data.get("include_net_worth", True),
            notes=account_data.get("notes"),
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.put("/{account_id}", dependencies=[Depends(verify_bearer_token)])
async def update_account(
    request: AccountUpdateRequest,
    account_id: str = Path(..., description="Ledger account ID"),
    ledger_id: str | None = Query(default=None, description="Optional ledger ID"),
) -> AccountUpdateResponse:
    """
    Update an account in ledger.

    Args:
        request: Account update request with fields to update.
        account_id: Ledger account ID.

    Returns:
        Update result with updated account data.
    """
    try:
        repo = _get_repo(ledger_id)

        existing_account = await repo.get_account_by_id(account_id)
        if not existing_account:
            raise HTTPException(
                status_code=404, detail=f"Account {account_id} not found"
            )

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

        account_response = AccountResponse(
            id=updated_account.get("id", ""),
            name=updated_account.get("name", ""),
            type=updated_account.get("type", ""),
            currency_code=updated_account.get("currency_code", "HKD"),
            current_balance=float(updated_account.get("current_balance", 0) or 0),
            account_role=updated_account.get("account_role"),
            include_net_worth=updated_account.get("include_net_worth", True),
            notes=updated_account.get("notes"),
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
    ledger_id: str | None = Query(default=None, description="Optional ledger ID"),
) -> dict[str, Any]:
    """
    List all accounts, optionally filtered by type.

    Args:
        account_type: Optional account type filter (asset, liabilities, etc.).

    Returns:
        List of accounts.
    """
    try:
        repo = _get_repo(ledger_id)

        if account_type:
            normalized = "liability" if account_type == "liabilities" else account_type
            accounts = await repo.list_accounts(normalized)
        else:
            accounts = []
            for acct_type in ["asset", "liability", "expense", "income"]:
                accounts.extend(await repo.list_accounts(acct_type))

        return {
            "data": accounts,
            "count": len(accounts),
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post(
    "/",
    response_model=AccountCreateResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def create_account(request: AccountCreateRequest) -> AccountCreateResponse:
    """Create a ledger account."""
    try:
        repo = _get_repo(request.ledger_id)
        created = await repo.create_account(
            name=request.name,
            account_type=request.account_type,
            currency_code=request.currency_code,
            opening_balance=request.opening_balance,
            include_net_worth=request.include_net_worth,
            notes=request.notes,
            display_order=request.display_order,
        )
        return AccountCreateResponse(
            success=True,
            account=AccountResponse(
                id=created.get("id", ""),
                name=created.get("name", ""),
                type=created.get("type", ""),
                currency_code=created.get("currency_code", "HKD"),
                current_balance=float(created.get("current_balance", 0) or 0),
                account_role=created.get("account_role"),
                include_net_worth=created.get("include_net_worth", True),
                notes=created.get("notes"),
            ),
            message="Account created successfully",
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.delete(
    "/{account_id}",
    response_model=AccountDeleteResponse,
    dependencies=[Depends(verify_bearer_token)],
)
async def delete_account(
    account_id: str = Path(..., description="Ledger account ID"),
    ledger_id: str | None = Query(default=None, description="Optional ledger ID"),
) -> AccountDeleteResponse:
    """Delete an account."""
    try:
        repo = _get_repo(ledger_id)
        deleted = await repo.delete_account(account_id)
        if not deleted:
            raise HTTPException(
                status_code=404, detail=f"Account {account_id} not found"
            )
        return AccountDeleteResponse(
            success=True, message="Account deleted successfully"
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
