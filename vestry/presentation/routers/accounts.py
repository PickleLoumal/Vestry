"""
Accounts router.

Handles account management operations for self-hosted ledger.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path

from vestry.application.services.credit_card_payment import (
    CreditCardPaymentSnapshotConflictError,
)
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.application.services.reconciliation import (
    ReconciliationError,
    ReconciliationIdempotencyConflictError,
    ReconciliationStaleBalanceError,
)
from vestry.ledger.currencies import quantize_currency_amount
from vestry.ledger.repositories.account import _UNSET, LedgerAccountRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.dependencies.ledger import (
    AccountReconciliationServiceDep,
    AccountRepositoryDep,
    CreditCardPaymentServiceDep,
    CreditCardStatementRepositoryDep,
)
from vestry.presentation.dependencies.providers import get_market_data_engine
from vestry.presentation.schemas.accounts import (
    AccountActivitySummaryResponse,
    AccountArchiveResponse,
    AccountArchiveStateResponse,
    AccountBalanceHistoryResponse,
    AccountCreateRequest,
    AccountCreateResponse,
    AccountDeleteResponse,
    AccountIdentitiesResponse,
    AccountListResponse,
    AccountPreviewResponse,
    AccountResponse,
    AccountUpdateRequest,
    AccountUpdateResponse,
    CreditCardCycleUpdateRequest,
    CreditCardStatementCarryForwardRequest,
    CreditCardStatementManualCloseRequest,
    CreditCardStatementPaymentPreviewRequest,
    CreditCardStatementPaymentPreviewResponse,
    CreditCardStatementPaymentRequest,
    CreditCardStatementPaymentResponse,
    CreditCardStatementResponse,
)
from vestry.presentation.schemas.financial_wire import financial_wire_type
from vestry.presentation.schemas.ledger_reads import (
    LedgerAccountsReadResponse,
    LedgerCardStatementReadResponse,
    LedgerCreditCardPaymentOptionsReadResponse,
)
from vestry.presentation.schemas.reconciliations import (
    ReconciliationRecordResponse,
    TargetBalancePreviewRequest,
    TargetBalancePreviewResponse,
    TargetBalanceReconcileRequest,
    TargetBalanceReconcileResponse,
)

# Router-level auth binds actor TZ ContextVar before body validators that call
# ledger_business_date() (e.g. AccountCreateRequest.opening_balance_as_of).
router = APIRouter(dependencies=[Depends(get_current_user)])
logger = get_logger(__name__)


def _account_response_from_dict(account_data: dict[str, Any]) -> AccountResponse:
    return AccountResponse(
        id=account_data.get("id", ""),
        name=account_data.get("name", ""),
        type=account_data.get("type", ""),
        is_liquid=account_data.get("is_liquid"),
        debt_class=account_data.get("debt_class"),
        currency_code=account_data["currency_code"],
        current_balance=float(account_data.get("current_balance", 0) or 0),
        opening_balance_as_of=account_data.get("opening_balance_as_of"),
        archived_at=account_data.get("archived_at"),
        current_balance_reporting=(
            float(account_data["current_balance_reporting"])
            if account_data.get("current_balance_reporting") is not None
            else None
        ),
        reporting_currency=account_data.get("reporting_currency"),

        include_net_worth=account_data.get("include_net_worth", True),
        is_system=bool(account_data.get("is_system", False)),
        system_purpose=account_data.get("system_purpose"),
        managed_by_goal_id=account_data.get("managed_by_goal_id"),
        notes=account_data.get("notes"),
        card_network=account_data.get("card_network") or "generic",
        card_last4=account_data.get("card_last4"),
        credit_card=account_data.get("credit_card"),
        last_activity_date=account_data.get("last_activity_date"),
        balance_changes=account_data.get("balance_changes"),
        purchase_count_90d=account_data.get("purchase_count_90d"),
    )


@router.get("/identities", response_model=AccountIdentitiesResponse)
async def read_account_identities(
    repo: AccountRepositoryDep,
) -> AccountIdentitiesResponse:
    """Use the full roster's owner and visibility boundary for label-only reads."""
    try:
        rows = await repo.get_account_identities(include_goal_virtual=True)
        return AccountIdentitiesResponse(data=rows, count=len(rows))
    except Exception as exc:
        logger.exception("account_identities_read_failed")
        raise HTTPException(
            status_code=502, detail="Unable to read account identities"
        ) from exc


@router.get("/archive-state", response_model=AccountArchiveStateResponse)
async def read_account_archive_state(
    repo: AccountRepositoryDep,
) -> AccountArchiveStateResponse:
    """Read archive identities without loading unrelated account financial facts."""
    try:
        return AccountArchiveStateResponse(
            archived_account_ids=await repo.list_archived_account_ids()
        )
    except Exception as exc:
        logger.exception("account_archive_state_read_failed")
        raise HTTPException(
            status_code=502, detail="Unable to read account archive state"
        ) from exc


@router.post(
    "/{account_id}/reconciliations/preview", response_model=TargetBalancePreviewResponse
)
async def preview_account_reconciliation(
    request: TargetBalancePreviewRequest,
    svc: AccountReconciliationServiceDep,
    account_id: str,
) -> TargetBalancePreviewResponse:
    try:
        return TargetBalancePreviewResponse.model_validate(
            await svc.preview_target_balance(
                account_id=account_id,
                target_balance=request.target_balance,
                as_of=request.as_of,
            )
        )
    except (ReconciliationError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post(
    "/{account_id}/reconciliations/target-balance",
    response_model=TargetBalanceReconcileResponse,
)
async def reconcile_account_target_balance(
    request: TargetBalanceReconcileRequest,
    svc: AccountReconciliationServiceDep,
    account_id: str = Path(..., description="Ledger account ID"),
) -> TargetBalanceReconcileResponse:
    try:
        raw = await svc.apply_target_balance(
            account_id=account_id,
            target_balance=request.target_balance,
            currency=request.currency,
            expected_current_balance=request.expected_current_balance,
            idempotency_key=request.idempotency_key,
            transaction_date=request.date,
            notes=request.notes,
        )
    except ReconciliationStaleBalanceError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "stale_balance",
                "current_balance": format(
                    quantize_currency_amount(exc.current_balance, request.currency), "f"
                ),
            },
        ) from exc
    except ReconciliationIdempotencyConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "idempotency_conflict",
                "message": str(exc),
            },
        ) from exc
    except ReconciliationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("account_reconciliation_failed")
        raise HTTPException(
            status_code=502,
            detail="Unable to reconcile account balance. Please try again later.",
        ) from exc

    return TargetBalanceReconcileResponse(
        reconciliation=ReconciliationRecordResponse.model_validate(
            raw["reconciliation"]
        ),
        idempotent_retry=bool(raw.get("idempotent_retry")),
    )


@router.get(
    "/{account_id}/reconciliations",
    response_model=list[ReconciliationRecordResponse],
)
async def list_account_reconciliations(
    repo: AccountRepositoryDep,
    svc: AccountReconciliationServiceDep,
    account_id: str = Path(..., description="Ledger account ID"),
) -> list[ReconciliationRecordResponse]:
    if not await repo.get_account_by_id(account_id, archived=None):
        raise HTTPException(status_code=404, detail=f"Account {account_id} not found")
    rows = await svc.list_reconciliations(account_id=account_id)
    return [ReconciliationRecordResponse.model_validate(r) for r in rows]


@router.get(
    "/{account_id}/reconciliations/{reconciliation_id}",
    response_model=ReconciliationRecordResponse,
)
async def get_account_reconciliation(
    svc: AccountReconciliationServiceDep,
    account_id: str = Path(..., description="Ledger account ID"),
    reconciliation_id: str = Path(..., description="Reconciliation row ID"),
) -> ReconciliationRecordResponse:
    row = await svc.get_reconciliation(
        account_id=account_id,
        reconciliation_id=reconciliation_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Reconciliation not found")
    return ReconciliationRecordResponse.model_validate(row)


@router.get(
    "/{account_id}/balance-history", response_model=AccountBalanceHistoryResponse
)
async def account_balance_history(
    repo: AccountRepositoryDep,
    account_id: str,
    period: Literal["1m", "3m", "6m", "all"] = "1m",
    start_date: date | None = None,
    end_date: date | None = None,
) -> AccountBalanceHistoryResponse:
    if (start_date is None) != (end_date is None):
        raise HTTPException(
            status_code=422, detail="Provide both start_date and end_date"
        )
    if start_date is not None and end_date is not None and start_date > end_date:
        raise HTTPException(
            status_code=422, detail="start_date must not exceed end_date"
        )
    result = await repo.get_balance_history(
        account_id,
        months={"1m": 1, "3m": 3, "6m": 6, "all": None}[period],
        start_date=start_date,
        end_date=end_date,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return AccountBalanceHistoryResponse.model_validate(result)


@router.get(
    "/{account_id}/activity-summary", response_model=AccountActivitySummaryResponse
)
async def account_activity_summary(
    repo: AccountRepositoryDep, account_id: str
) -> AccountActivitySummaryResponse:
    try:
        return AccountActivitySummaryResponse.model_validate(
            await repo.get_activity_summary(account_id)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get(
    "/{account_id}/preview",
    response_model=AccountPreviewResponse,
)
async def get_account_preview(
    repo: AccountRepositoryDep,
    account_id: str = Path(..., description="Ledger account ID"),
) -> AccountPreviewResponse:
    """Fetch the compact account preview used by chat mention hover cards."""
    try:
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


@router.get(
    "/read-summary",
    response_model=financial_wire_type(LedgerAccountsReadResponse),
)
async def read_accounts_summary(
    current_user: CurrentUser = Depends(get_current_user),
) -> LedgerAccountsReadResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            market_data_provider = get_market_data_engine()
            payload = await LedgerReadService(
                market_data_provider=market_data_provider,
                account_repo=LedgerAccountRepository(
                    market_data_provider=market_data_provider,
                    owner_user_id=current_user.actor,
                ),
            ).accounts_summary()
        return LedgerAccountsReadResponse.model_validate(payload)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get(
    "/credit-cards/statement-preview",
    response_model=financial_wire_type(LedgerCardStatementReadResponse),
)
async def read_credit_card_statement_preview(
    current_user: CurrentUser = Depends(get_current_user),
    account_id: str | None = None,
) -> LedgerCardStatementReadResponse:
    try:
        with ledger_owner_scope(current_user.actor):
            market_data_provider = get_market_data_engine()
            payload = await LedgerReadService(
                market_data_provider=market_data_provider,
                account_repo=LedgerAccountRepository(
                    market_data_provider=market_data_provider,
                    owner_user_id=current_user.actor,
                ),
            ).card_statement_preview(account_id=account_id)
        return LedgerCardStatementReadResponse.model_validate(payload)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get(
    "/credit-cards/payment-options",
    response_model=financial_wire_type(LedgerCreditCardPaymentOptionsReadResponse),
)
async def read_credit_card_payment_options(
    as_of: date,
    current_user: CurrentUser = Depends(get_current_user),
    account_id: str | None = None,
) -> LedgerCreditCardPaymentOptionsReadResponse:
    """Return the same scoped payment-intake snapshot used by chat tools."""

    try:
        with ledger_owner_scope(current_user.actor):
            market_data_provider = get_market_data_engine()
            payload = await LedgerReadService(
                market_data_provider=market_data_provider,
                account_repo=LedgerAccountRepository(
                    market_data_provider=market_data_provider,
                    owner_user_id=current_user.actor,
                ),
            ).credit_card_payment_options(account_id=account_id, as_of=as_of)
        return LedgerCreditCardPaymentOptionsReadResponse.model_validate(payload)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get(
    "/{account_id}/statements",
    response_model=list[CreditCardStatementResponse],
)
async def list_credit_card_statements(
    statement_repo: CreditCardStatementRepositoryDep,
    account_id: str = Path(..., description="Ledger account ID"),
) -> list[CreditCardStatementResponse]:
    try:
        rows = await statement_repo.list_statements(account_id)
        return [CreditCardStatementResponse.model_validate(row) for row in rows]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post(
    "/{account_id}/statements/{statement_id}/payment-preview",
    response_model=CreditCardStatementPaymentPreviewResponse,
)
async def preview_credit_card_payment(
    request: CreditCardStatementPaymentPreviewRequest,
    payment_service: CreditCardPaymentServiceDep,
    account_id: str,
    statement_id: str,
) -> CreditCardStatementPaymentPreviewResponse:
    try:
        result = await payment_service.preview_payment(
            account_id=account_id,
            statement_id=statement_id,
            mode=request.mode,
            custom_amount=request.custom_amount,
            funding_account_id=request.funding_account_id,
            funding_amount=request.funding_amount,
        )
        return CreditCardStatementPaymentPreviewResponse.model_validate(result)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post(
    "/{account_id}/statements/{statement_id}/pay",
    response_model=CreditCardStatementPaymentResponse,
)
async def pay_credit_card_statement(
    request: CreditCardStatementPaymentRequest,
    payment_service: CreditCardPaymentServiceDep,
    account_id: str = Path(..., description="Ledger account ID"),
    statement_id: str = Path(..., description="Credit-card statement ID"),
) -> CreditCardStatementPaymentResponse:
    try:
        result = await payment_service.pay_statement(
            account_id=account_id,
            statement_id=statement_id,
            mode=request.mode,
            custom_amount=(
                None if request.custom_amount is None else str(request.custom_amount)
            ),
            funding_account_id=request.funding_account_id,
            funding_amount=(
                None if request.funding_amount is None else str(request.funding_amount)
            ),
            approved_payment_amount=request.approved_payment_amount,
            payment_date=request.payment_date,
            expected_snapshot_fingerprint=request.expected_snapshot_fingerprint,
            idempotency_key=request.idempotency_key,
        )
        return CreditCardStatementPaymentResponse.model_validate(result)
    except (CreditCardPaymentSnapshotConflictError, ReconciliationError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.patch(
    "/{account_id}/statements/{statement_id}/carry-forward",
    response_model=CreditCardStatementResponse,
)
async def update_credit_card_statement_carry_forward(
    request: CreditCardStatementCarryForwardRequest,
    statement_repo: CreditCardStatementRepositoryDep,
    account_id: str = Path(..., description="Ledger account ID"),
    statement_id: str = Path(..., description="Credit-card statement ID"),
) -> CreditCardStatementResponse:
    try:
        row = await statement_repo.update_carry_forward(
            account_id=account_id,
            statement_id=statement_id,
            disabled=request.disabled,
            note=request.note,
        )
        return CreditCardStatementResponse.model_validate(row)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.patch(
    "/{account_id}/statements/{statement_id}/manual-close",
    response_model=CreditCardStatementResponse,
)
async def update_credit_card_statement_manual_close(
    request: CreditCardStatementManualCloseRequest,
    statement_repo: CreditCardStatementRepositoryDep,
    account_id: str = Path(..., description="Ledger account ID"),
    statement_id: str = Path(..., description="Credit-card statement ID"),
) -> CreditCardStatementResponse:
    try:
        row = await statement_repo.update_manual_close(
            account_id=account_id,
            statement_id=statement_id,
            closed=request.closed,
            close_date=request.close_date,
            note=request.note,
        )
        return CreditCardStatementResponse.model_validate(row)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.patch(
    "/{account_id}/current-cycle", response_model=list[CreditCardStatementResponse]
)
async def update_credit_card_current_cycle(
    request: CreditCardCycleUpdateRequest,
    statement_repo: CreditCardStatementRepositoryDep,
    account_id: str = Path(..., description="Ledger account ID"),
) -> list[CreditCardStatementResponse]:
    try:
        rows = await statement_repo.update_current_cycle(
            account_id,
            closing_date=request.closing_date,
            due_date=request.due_date,
            expected_closing_date=request.expected_closing_date,
            expected_due_date=request.expected_due_date,
        )
        return [CreditCardStatementResponse.model_validate(row) for row in rows]
    except ValueError as exc:
        raise HTTPException(
            status_code=409 if "Refresh and try again" in str(exc) else 400,
            detail=str(exc),
        ) from exc


@router.get("/{account_id}", response_model=AccountResponse)
async def get_account(
    repo: AccountRepositoryDep,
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
        account_data = await repo.get_account_by_id(account_id, archived=None)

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


@router.put("/{account_id}")
async def update_account(
    request: AccountUpdateRequest,
    repo: AccountRepositoryDep,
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
        existing_account = await repo.get_account_by_id(account_id)
        if not existing_account:
            raise HTTPException(
                status_code=404, detail=f"Account {account_id} not found"
            )

        updated_account = await repo.update_account(
            account_id=account_id,
            name=request.name,
            currency_code=request.currency_code,
            account_type=request.account_type,
            is_liquid=(
                request.is_liquid if "is_liquid" in request.model_fields_set else _UNSET
            ),
            debt_class=(
                request.debt_class
                if "debt_class" in request.model_fields_set
                else _UNSET
            ),
            opening_balance=request.opening_balance,
            include_net_worth=request.include_net_worth,
            notes=request.notes if "notes" in request.model_fields_set else _UNSET,
            opening_balance_as_of=request.opening_balance_as_of,
            display_order=request.display_order,
            card_network=request.card_network,
            card_last4=(
                request.card_last4
                if "card_last4" in request.model_fields_set
                else _UNSET
            ),
            credit_card=(
                request.credit_card.model_dump(exclude_unset=True)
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


@router.get("/", response_model=AccountListResponse)
async def list_accounts(
    repo: AccountRepositoryDep,
    account_type: str | None = None,
    archived: bool = False,
) -> AccountListResponse:
    """
    List all accounts, optionally filtered by type.

    Args:
        account_type: Optional account type filter (asset, liabilities, etc.).

    Returns:
        List of accounts.
    """
    try:
        if account_type:
            normalized = "liability" if account_type == "liabilities" else account_type
            accounts = await repo.list_accounts(
                normalized, archived=archived, include_balance_changes=True
            )
        else:
            accounts = []
            for acct_type in ["asset", "liability"]:
                accounts.extend(
                    await repo.list_accounts(
                        acct_type, archived=archived, include_balance_changes=True
                    )
                )

        return AccountListResponse(
            data=[_account_response_from_dict(account) for account in accounts],
            count=len(accounts),
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post(
    "/{account_id}/archive",
    response_model=AccountArchiveResponse,
)
async def archive_account(
    repo: AccountRepositoryDep,
    account_id: str = Path(..., description="Ledger account ID"),
) -> AccountArchiveResponse:
    """Archive an account without deleting its financial history."""
    try:
        if not await repo.archive_account(account_id):
            raise HTTPException(
                status_code=404, detail=f"Account {account_id} not found"
            )
        account = await repo.get_account_by_id(account_id, archived=True)
        if account is None:
            raise HTTPException(status_code=404, detail="Archived account not found")
        return AccountArchiveResponse(
            success=True,
            account=_account_response_from_dict(account),
            message="Account archived successfully",
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post(
    "/{account_id}/restore",
    response_model=AccountArchiveResponse,
)
async def restore_account(
    repo: AccountRepositoryDep,
    account_id: str = Path(..., description="Ledger account ID"),
) -> AccountArchiveResponse:
    """Restore a previously archived account."""
    try:
        if not await repo.restore_account(account_id):
            raise HTTPException(
                status_code=404, detail=f"Account {account_id} not found"
            )
        account = await repo.get_account_by_id(account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="Restored account not found")
        return AccountArchiveResponse(
            success=True,
            account=_account_response_from_dict(account),
            message="Account restored successfully",
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post(
    "/",
    response_model=AccountCreateResponse,
)
async def create_account(
    request: AccountCreateRequest,
    repo: AccountRepositoryDep,
) -> AccountCreateResponse:
    """Create a ledger account."""
    try:
        created = await repo.create_account(
            name=request.name,
            account_type=request.account_type,
            is_liquid=request.is_liquid,
            debt_class=request.debt_class,
            currency_code=request.currency_code,
            opening_balance=request.opening_balance,
            opening_balance_as_of=request.opening_balance_as_of,
            include_net_worth=request.include_net_worth,
            notes=request.notes,
            display_order=request.display_order,
            card_network=request.card_network,
            card_last4=request.card_last4,
            credit_card=request.credit_card.model_dump(exclude_unset=True)
            if request.credit_card is not None
            else None,
            seed_statement=request.seed_statement.model_dump()
            if request.seed_statement is not None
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
)
async def delete_account(
    repo: AccountRepositoryDep,
    account_id: str = Path(..., description="Ledger account ID"),
) -> AccountDeleteResponse:
    """Delete an account."""
    try:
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
