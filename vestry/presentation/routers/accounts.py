"""
Accounts router.

Handles account management operations for self-hosted ledger.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path

from vestry.application.services.reconciliation import (
    AccountReconciliationService,
    ReconciliationError,
    ReconciliationStaleBalanceError,
)
from vestry.ledger.repositories.account import LedgerAccountRepository, _UNSET
from vestry.presentation.dependencies import get_current_user
from vestry.presentation.schemas.accounts import (
    AccountCreateRequest,
    AccountCreateResponse,
    AccountDeleteResponse,
    AccountPreviewResponse,
    AccountResponse,
    AccountUpdateRequest,
    AccountUpdateResponse,
)
from vestry.presentation.schemas.reconciliations import (
    ReconciliationRecordResponse,
    TargetBalanceReconcileRequest,
    TargetBalanceReconcileResponse,
)

router = APIRouter()


def _get_repo() -> LedgerAccountRepository:
    return LedgerAccountRepository()


def _account_response_from_dict(account_data: dict[str, Any]) -> AccountResponse:
    return AccountResponse(
        id=account_data.get("id", ""),
        name=account_data.get("name", ""),
        type=account_data.get("type", ""),
        subtype=account_data.get("subtype"),
        currency_code=account_data.get("currency_code", "HKD"),
        current_balance=float(account_data.get("current_balance", 0) or 0),
        current_balance_reporting=(
            float(account_data["current_balance_reporting"])
            if account_data.get("current_balance_reporting") is not None
            else None
        ),
        reporting_currency=account_data.get("reporting_currency"),
        account_role=account_data.get("account_role"),
        include_net_worth=account_data.get("include_net_worth", True),
        notes=account_data.get("notes"),
        card_network=account_data.get("card_network") or "generic",
        credit_card=account_data.get("credit_card"),
        last_activity_date=account_data.get("last_activity_date"),
    )


@router.post(
    "/{account_id}/reconciliations/target-balance",
    dependencies=[Depends(get_current_user)],
    response_model=TargetBalanceReconcileResponse,
)
async def reconcile_account_target_balance(
    request: TargetBalanceReconcileRequest,
    account_id: str = Path(..., description="Ledger account ID"),
) -> TargetBalanceReconcileResponse:
    svc = AccountReconciliationService()
    try:
        raw = await svc.apply_target_balance(
            account_id=account_id,
            target_balance=request.target_balance,
            currency=request.currency,
            expected_current_balance=request.expected_current_balance,
            idempotency_key=request.idempotency_key,
            notes=request.notes,
        )
    except ReconciliationStaleBalanceError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_balance",
                "current_balance": float(exc.current_balance),
            },
        ) from exc
    except ReconciliationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return TargetBalanceReconcileResponse(
        reconciliation=ReconciliationRecordResponse.model_validate(
            raw["reconciliation"]
        ),
        idempotent_retry=bool(raw.get("idempotent_retry")),
    )


@router.get(
    "/{account_id}/reconciliations",
    dependencies=[Depends(get_current_user)],
    response_model=list[ReconciliationRecordResponse],
)
async def list_account_reconciliations(
    account_id: str = Path(..., description="Ledger account ID"),
) -> list[ReconciliationRecordResponse]:
    repo = _get_repo()
    if not await repo.get_account_by_id(account_id):
        raise HTTPException(status_code=404, detail=f"Account {account_id} not found")
    svc = AccountReconciliationService()
    rows = await svc.list_reconciliations(account_id=account_id)
    return [ReconciliationRecordResponse.model_validate(r) for r in rows]


@router.get(
    "/{account_id}/reconciliations/{reconciliation_id}",
    dependencies=[Depends(get_current_user)],
    response_model=ReconciliationRecordResponse,
)
async def get_account_reconciliation(
    account_id: str = Path(..., description="Ledger account ID"),
    reconciliation_id: str = Path(..., description="Reconciliation row ID"),
) -> ReconciliationRecordResponse:
    svc = AccountReconciliationService()
    row = await svc.get_reconciliation(
        account_id=account_id,
        reconciliation_id=reconciliation_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Reconciliation not found")
    return ReconciliationRecordResponse.model_validate(row)


@router.get(
    "/{account_id}/preview",
    dependencies=[Depends(get_current_user)],
    response_model=AccountPreviewResponse,
)
async def get_account_preview(
    account_id: str = Path(..., description="Ledger account ID"),
) -> AccountPreviewResponse:
    """Fetch the compact account preview used by chat mention hover cards."""
    try:
        repo = _get_repo()
        preview = await repo.get_account_preview(account_id)
        if preview is None:
            raise HTTPException(
                status_code=404, detail=f"Account {account_id} not found"
            )
        return AccountPreviewResponse.model_validate(preview)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/{account_id}", dependencies=[Depends(get_current_user)])
async def get_account(
    account_id: str = Path(..., description="Ledger account ID"),
) -> AccountResponse:
    """
    Fetch a single account by ID.

    Args:
        account_id: Ledger account ID.

    Returns:
        Account data.
    """
    try:
        repo = _get_repo()
        account_data = await repo.get_account_by_id(account_id)

        if not account_data:
            raise HTTPException(
                status_code=404, detail=f"Account {account_id} not found"
            )

        return _account_response_from_dict(account_data)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.put("/{account_id}", dependencies=[Depends(get_current_user)])
async def update_account(
    request: AccountUpdateRequest,
    account_id: str = Path(..., description="Ledger account ID"),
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
        repo = _get_repo()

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
            card_network=request.card_network,
            subtype=(
                request.subtype if "subtype" in request.model_fields_set else _UNSET
            ),
            credit_card=(
                request.credit_card.model_dump()
                if request.credit_card is not None
                and "credit_card" in request.model_fields_set
                else (None if "credit_card" in request.model_fields_set else _UNSET)
            ),
        )

        if not updated_account:
            return AccountUpdateResponse(
                success=False,
                account=None,
                message="Failed to update account. Check server logs for details.",
            )

        account_response = _account_response_from_dict(updated_account)

        return AccountUpdateResponse(
            success=True,
            account=account_response,
            message=f"Account {account_id} updated successfully",
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/", dependencies=[Depends(get_current_user)])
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
        repo = _get_repo()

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
    dependencies=[Depends(get_current_user)],
)
async def create_account(request: AccountCreateRequest) -> AccountCreateResponse:
    """Create a ledger account."""
    try:
        repo = _get_repo()
        created = await repo.create_account(
            name=request.name,
            account_type=request.account_type,
            subtype=request.subtype,
            currency_code=request.currency_code,
            opening_balance=request.opening_balance,
            include_net_worth=request.include_net_worth,
            notes=request.notes,
            display_order=request.display_order,
            card_network=request.card_network,
            credit_card=request.credit_card.model_dump()
            if request.credit_card is not None
            else None,
        )
        return AccountCreateResponse(
            success=True,
            account=_account_response_from_dict(created),
            message="Account created successfully",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.delete(
    "/{account_id}",
    response_model=AccountDeleteResponse,
    dependencies=[Depends(get_current_user)],
)
async def delete_account(
    account_id: str = Path(..., description="Ledger account ID"),
) -> AccountDeleteResponse:
    """Delete an account."""
    try:
        repo = _get_repo()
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
