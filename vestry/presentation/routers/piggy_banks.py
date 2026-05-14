"""
Piggy Banks Router — savings goals linked to asset accounts.

CRUD and metadata stay on piggy rows; deposits and withdrawals always book
ledger transfers between user-chosen asset accounts (see add/remove).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from vestry.ledger.repositories.fx import MissingFxRatesError
from vestry.ledger.repositories.piggy_bank import LedgerPiggyBankRepository
from vestry.logging import get_logger
from vestry.presentation.dependencies import get_current_user
from vestry.presentation.fx_errors import missing_fx_http_exception
from vestry.presentation.schemas.piggy_banks import (
    PiggyBankCreateRequest,
    PiggyBankCreateResponse,
    PiggyBankDeleteResponse,
    PiggyBankEventResponse,
    PiggyBankEventsResponse,
    PiggyBankLinkedAccountResponse,
    PiggyBankListResponse,
    PiggyBankMoneyRequest,
    PiggyBankResponse,
    PiggyBankUpdateRequest,
)

logger = get_logger(__name__)

router = APIRouter(dependencies=[Depends(get_current_user)])


def _get_repository() -> LedgerPiggyBankRepository:
    """Get piggy bank repository instance."""
    return LedgerPiggyBankRepository()


def _map_to_response(piggy_bank) -> PiggyBankResponse:
    """Map domain entity to response schema."""
    linked = [
        PiggyBankLinkedAccountResponse(
            id=a.id,
            name=a.name,
            include_ledger_balance=bool(a.include_ledger_balance),
        )
        for a in (piggy_bank.linked_accounts or [])
    ]
    return PiggyBankResponse(
        id=piggy_bank.id,
        name=piggy_bank.name,
        account_id=piggy_bank.account_id,
        account_name=piggy_bank.account_name,
        linked_accounts=linked,
        currency_code=piggy_bank.currency_code,
        target_currency=piggy_bank.target_currency or piggy_bank.currency_code,
        current_amount=float(piggy_bank.current_amount),
        target_amount=float(piggy_bank.target_amount) if piggy_bank.target_amount else None,
        percentage=piggy_bank.percentage,
        left_to_save=float(piggy_bank.left_to_save) if piggy_bank.left_to_save else None,
        save_per_month=float(piggy_bank.save_per_month) if piggy_bank.save_per_month else None,
        start_date=piggy_bank.start_date,
        target_date=piggy_bank.target_date,
        notes=piggy_bank.notes,
        active=piggy_bank.active,
        order=piggy_bank.order,
        object_group_id=piggy_bank.object_group_id,
        object_group_title=piggy_bank.object_group_title,
    )


# =============================================================================
# Read Endpoints
# =============================================================================


@router.get("/list", response_model=PiggyBankListResponse)
async def list_piggy_banks():
    """
    List all piggy banks.

    Returns all virtual savings goals with their current progress.
    """
    repo = _get_repository()

    try:
        piggy_banks = await repo.get_all()
        summary = await repo.get_reporting_summary(piggy_banks)
        return PiggyBankListResponse(
            piggy_banks=[_map_to_response(pb) for pb in piggy_banks],
            total=len(piggy_banks),
            **summary,
        )
    except Exception as e:
        if isinstance(e, MissingFxRatesError):
            raise missing_fx_http_exception(e) from e
        logger.exception("piggy_banks_list_error", error=str(e))
        raise HTTPException(status_code=500, detail="Failed to fetch piggy banks") from e


@router.get("/{piggy_bank_id}", response_model=PiggyBankResponse)
async def get_piggy_bank(
    piggy_bank_id: str,
):
    """
    Get a single piggy bank by ID.
    """
    repo = _get_repository()

    try:
        piggy_bank = await repo.get_by_id(piggy_bank_id)
        if piggy_bank is None:
            raise HTTPException(status_code=404, detail="Piggy bank not found")
        return _map_to_response(piggy_bank)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("piggy_bank_get_error", error=str(e), piggy_bank_id=piggy_bank_id)
        raise HTTPException(status_code=500, detail="Failed to fetch piggy bank") from e


@router.get("/account/{account_id}", response_model=PiggyBankListResponse)
async def get_piggy_banks_for_account(
    account_id: str,
):
    """
    Get all piggy banks linked to a specific account.
    """
    repo = _get_repository()

    try:
        piggy_banks = await repo.get_by_account(account_id)
        summary = await repo.get_reporting_summary(piggy_banks)
        return PiggyBankListResponse(
            piggy_banks=[_map_to_response(pb) for pb in piggy_banks],
            total=len(piggy_banks),
            **summary,
        )
    except Exception as e:
        if isinstance(e, MissingFxRatesError):
            raise missing_fx_http_exception(e) from e
        logger.exception("piggy_banks_by_account_error", error=str(e), account_id=account_id)
        raise HTTPException(status_code=500, detail="Failed to fetch piggy banks") from e


@router.get("/{piggy_bank_id}/events", response_model=PiggyBankEventsResponse)
async def get_piggy_bank_events(
    piggy_bank_id: str,
):
    """
    Get the event history for a piggy bank.

    Shows all deposits and withdrawals for this savings goal.
    """
    repo = _get_repository()

    try:
        events = await repo.get_events(piggy_bank_id)
        return PiggyBankEventsResponse(
            events=[
                PiggyBankEventResponse(
                    id=e.id,
                    amount=float(e.amount),
                    currency=e.currency,
                    date=e.date,
                    piggy_bank_id=e.piggy_bank_id,
                    piggy_bank_name=e.piggy_bank_name,
                    transaction_journal_id=e.transaction_journal_id,
                )
                for e in events
            ],
            total=len(events),
        )
    except Exception as e:
        logger.exception("piggy_bank_events_error", error=str(e), piggy_bank_id=piggy_bank_id)
        raise HTTPException(status_code=500, detail="Failed to fetch piggy bank events") from e


# =============================================================================
# Write Endpoints
# =============================================================================


@router.post("", response_model=PiggyBankCreateResponse)
async def create_piggy_bank(
    request: PiggyBankCreateRequest,
):
    """
    Create a new piggy bank (savings goal).

    The piggy bank will be linked to the specified asset account.
    Initial amount defaults to 0 if not specified.
    """
    repo = _get_repository()

    try:
        piggy_bank = await repo.create(
            name=request.name,
            account_ids=list(request.account_ids or ()),
            target_amount=request.target_amount,
            target_currency=request.target_currency,
            current_amount=request.current_amount,
            start_date=request.start_date,
            target_date=request.target_date,
            notes=request.notes,
            object_group_title=request.object_group_title,
            include_ledger_balance_by_account_id=request.include_ledger_balance_by_account_id,
        )

        if piggy_bank:
            logger.info(
                "piggy_bank_created_via_api",
                piggy_bank_id=piggy_bank.id,
                name=request.name,
            )
            return PiggyBankCreateResponse(
                success=True,
                piggy_bank=_map_to_response(piggy_bank),
                message=f"Piggy bank '{request.name}' created successfully",
            )
        else:
            return PiggyBankCreateResponse(
                success=False,
                piggy_bank=None,
                message="Failed to create piggy bank",
            )
    except Exception as e:
        if isinstance(e, ValueError):
            raise HTTPException(status_code=400, detail=str(e)) from e
        logger.exception("piggy_bank_create_error", error=str(e))
        raise HTTPException(status_code=500, detail="Failed to create piggy bank") from e


@router.put("/{piggy_bank_id}", response_model=PiggyBankCreateResponse)
async def update_piggy_bank(
    piggy_bank_id: str,
    request: PiggyBankUpdateRequest,
):
    """
    Update an existing piggy bank.

    Only provided fields will be updated.
    """
    repo = _get_repository()

    try:
        piggy_bank = await repo.update(
            piggy_bank_id=piggy_bank_id,
            name=request.name,
            target_amount=request.target_amount,
            target_currency=request.target_currency,
            current_amount=request.current_amount,
            start_date=request.start_date,
            target_date=request.target_date,
            notes=request.notes,
            active=request.active,
            object_group_title=request.object_group_title,
            account_ids=request.account_ids,
            include_ledger_balance_by_account_id=request.include_ledger_balance_by_account_id,
        )

        if piggy_bank:
            logger.info(
                "piggy_bank_updated_via_api",
                piggy_bank_id=piggy_bank_id,
            )
            return PiggyBankCreateResponse(
                success=True,
                piggy_bank=_map_to_response(piggy_bank),
                message="Piggy bank updated successfully",
            )
        else:
            return PiggyBankCreateResponse(
                success=False,
                piggy_bank=None,
                message="Failed to update piggy bank",
            )
    except Exception as e:
        if isinstance(e, ValueError):
            raise HTTPException(status_code=400, detail=str(e)) from e
        logger.exception("piggy_bank_update_error", error=str(e), piggy_bank_id=piggy_bank_id)
        raise HTTPException(status_code=500, detail="Failed to update piggy bank") from e


@router.delete("/{piggy_bank_id}", response_model=PiggyBankDeleteResponse)
async def delete_piggy_bank(
    piggy_bank_id: str,
):
    """
    Delete a piggy bank.

    This only removes the savings goal - it does not affect
    the actual account balance.
    """
    repo = _get_repository()

    try:
        success = await repo.delete(piggy_bank_id)
        if success:
            logger.info(
                "piggy_bank_deleted_via_api",
                piggy_bank_id=piggy_bank_id,
            )
            return PiggyBankDeleteResponse(
                success=True,
                message="Piggy bank deleted successfully",
            )
        else:
            return PiggyBankDeleteResponse(
                success=False,
                message="Failed to delete piggy bank",
            )
    except Exception as e:
        logger.exception("piggy_bank_delete_error", error=str(e), piggy_bank_id=piggy_bank_id)
        raise HTTPException(status_code=500, detail="Failed to delete piggy bank") from e


# =============================================================================
# Money Management Endpoints
# =============================================================================


@router.post("/{piggy_bank_id}/add", response_model=PiggyBankCreateResponse)
async def add_money_to_piggy_bank(
    piggy_bank_id: str,
    request: PiggyBankMoneyRequest,
):
    """
    Deposit into a goal: posts a ledger transfer from ``from_account_id`` to
    ``to_account_id``. The destination must be one of the goal's linked accounts.
    """
    repo = _get_repository()

    try:
        piggy_bank = await repo.add_money(
            piggy_bank_id,
            request.amount,
            from_account_id=request.from_account_id,
            to_account_id=request.to_account_id,
        )

        if piggy_bank:
            logger.info(
                "piggy_bank_money_added",
                piggy_bank_id=piggy_bank_id,
                amount=str(request.amount),
            )
            return PiggyBankCreateResponse(
                success=True,
                piggy_bank=_map_to_response(piggy_bank),
                message=f"Added {request.amount} to piggy bank",
            )
        else:
            return PiggyBankCreateResponse(
                success=False,
                piggy_bank=None,
                message="Failed to add money to piggy bank",
            )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        logger.exception(
            "piggy_bank_add_money_error",
            error=str(e),
            piggy_bank_id=piggy_bank_id,
        )
        raise HTTPException(status_code=500, detail="Failed to add money") from e


@router.post("/{piggy_bank_id}/remove", response_model=PiggyBankCreateResponse)
async def remove_money_from_piggy_bank(
    piggy_bank_id: str,
    request: PiggyBankMoneyRequest,
):
    """
    Withdraw from a goal: posts a transfer from a linked account
    (``from_account_id``) to ``to_account_id``, and reduces the goal virtual balance.
    """
    repo = _get_repository()

    try:
        piggy_bank = await repo.remove_money(
            piggy_bank_id,
            request.amount,
            from_account_id=request.from_account_id,
            to_account_id=request.to_account_id,
        )

        if piggy_bank:
            logger.info(
                "piggy_bank_money_removed",
                piggy_bank_id=piggy_bank_id,
                amount=str(request.amount),
            )
            return PiggyBankCreateResponse(
                success=True,
                piggy_bank=_map_to_response(piggy_bank),
                message=f"Removed {request.amount} from piggy bank",
            )
        else:
            return PiggyBankCreateResponse(
                success=False,
                piggy_bank=None,
                message="Failed to remove money from piggy bank",
            )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        logger.exception(
            "piggy_bank_remove_money_error",
            error=str(e),
            piggy_bank_id=piggy_bank_id,
        )
        raise HTTPException(status_code=500, detail="Failed to remove money") from e
