"""
Transactions router.

Provides CRUD operations for daily bookkeeping with self-hosted ledger.
"""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import ValidationError

from vestry.application.services.ledger_reads import LedgerReadService
from vestry.application.services.transaction_defaults_suggestion import (
    TransactionDefaultsSuggestionService,
)
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.domain.entities import Transaction
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.fx import MissingFxRatesError
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.tag_query import (
    CANONICAL_LEDGER_TAGS,
    TAG_QUERY_UNTAGGED,
    normalize_tags_for_api,
)
from vestry.presentation.dependencies import (
    CurrentUser,
    get_current_user,
)
from vestry.presentation.dependencies.providers import (
    get_market_data_engine,
    get_model_preferences_repository,
    get_typesafe_client,
)
from vestry.presentation.fx_errors import missing_fx_http_exception
from vestry.presentation.routers.transaction_parse import (
    router as transaction_parse_router,
)
from vestry.presentation.schemas.ledger_reads import (
    LedgerRecentSpendingReadResponse,
)
from vestry.presentation.schemas.transactions import (
    AccountsForTypeResponse,
    AllAccountsResponse,
    BusinessTagCountItem,
    BusinessTagsResponse,
    TransactionCategoryBreakdownItem,
    TransactionCategoryBreakdownResponse,
    TransactionCreateRequest,
    TransactionCreateResponse,
    TransactionDefaultsSuggestionRequest,
    TransactionDefaultsSuggestionResponse,
    TransactionDeleteResponse,
    TransactionListResponse,
    TransactionResponse,
    TransactionRestoreRequest,
    TransactionSummaryResponse,
    TransactionUpdateRequest,
)
from vestry.runtime.model_routing import (
    ModelPreferencesRepository,
    load_user_model_preferences,
    preferences_scope,
)
from vestry.runtime.provider_credentials import (
    load_actor_provider_credentials,
    provider_credentials_scope,
)

router = APIRouter()
router.include_router(transaction_parse_router)


def _get_repo() -> LedgerTransactionRepository:
    """Get repository instance."""
    return LedgerTransactionRepository(market_data_provider=get_market_data_engine())


def _get_transaction_module() -> LedgerTransactionModule:
    """Get the sole transaction write Module."""
    return LedgerTransactionModule(market_data_provider=get_market_data_engine())


def _get_ledger_repo() -> LedgerRepository:
    """Get the owner-scoped canonical Ledger context Interface."""
    return LedgerRepository()


def _get_defaults_service() -> TransactionDefaultsSuggestionService:
    """Get the canonical model-assisted bookkeeping-defaults service."""
    return TransactionDefaultsSuggestionService(
        market_data_provider=get_market_data_engine(), client=get_typesafe_client()
    )


def _normalize_filter_values(values: list[str] | None) -> list[str] | None:
    """Strip, de-duplicate, and discard empty/``all`` query values."""
    normalized: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        item = value.strip()
        if not item or item.casefold() == "all" or item in seen:
            continue
        seen.add(item)
        normalized.append(item)
    return normalized or None


def _normalize_tag(tag: str | None) -> str | None:
    """Normalize a single-value tag filter through the canonical list policy."""
    normalized = _normalize_filter_values([tag] if tag is not None else None)
    return normalized[0] if normalized else None


_TRANSACTION_MUTATION_CONFLICT_MARKERS = (
    "transaction revision conflict",
    "immutable source evidence for an installment contract",
    "managed by a domain workflow",
)


def _transaction_mutation_http_exception(exc: ValueError) -> HTTPException:
    """Map write validation separately from immutable accounting conflicts."""
    detail = str(exc)
    normalized_detail = detail.casefold()
    is_conflict = any(
        marker in normalized_detail for marker in _TRANSACTION_MUTATION_CONFLICT_MARKERS
    )
    return HTTPException(status_code=409 if is_conflict else 400, detail=detail)


def _transaction_response(
    transaction: Transaction,
    *,
    amount_base: Decimal,
    reporting_currency: str,
) -> TransactionResponse:
    """Serialize the canonical editable transaction projection for every read path."""
    return TransactionResponse(
        id=transaction.id,
        transaction_type=transaction.transaction_type.value,
        amount=float(transaction.amount),
        currency=transaction.currency,
        amount_base=float(amount_base),
        reporting_currency=reporting_currency,
        journal_entry_id=transaction.journal_entry_id,
        entry_kind=transaction.entry_kind,
        installment_kind=transaction.installment_kind,
        installment_payment_number=transaction.installment_payment_number,
        installment_payments_total=transaction.installment_payments_total,
        subscription_id=transaction.subscription_id,
        subscription_name=transaction.subscription_name,
        subscription_source_url=transaction.subscription_source_url,
        subscription_icon_key=transaction.subscription_icon_key,
        subscription_icon_url=transaction.subscription_icon_url,
        original_amount=(
            float(transaction.original_amount)
            if transaction.original_amount is not None
            else None
        ),
        original_currency=transaction.original_currency,
        settled_amount=(
            float(transaction.settled_amount)
            if transaction.settled_amount is not None
            else None
        ),
        settled_currency=transaction.settled_currency,
        executed_fx_rate=(
            float(transaction.executed_fx_rate)
            if transaction.executed_fx_rate is not None
            else None
        ),
        fx_fee_amount=(
            float(transaction.fx_fee_amount)
            if transaction.fx_fee_amount is not None
            else None
        ),
        fx_fee_currency=transaction.fx_fee_currency,
        fx_rate_source=transaction.fx_rate_source,
        reference_fx_rate=(
            float(transaction.reference_fx_rate)
            if transaction.reference_fx_rate is not None
            else None
        ),
        reference_fx_rate_source=transaction.reference_fx_rate_source,
        fx_gain_loss_amount=(
            float(transaction.fx_gain_loss_amount)
            if transaction.fx_gain_loss_amount is not None
            else None
        ),
        fx_gain_loss_currency=transaction.fx_gain_loss_currency,
        description=transaction.description,
        transaction_date=transaction.date,
        source_account=transaction.source_account or "",
        source_account_id=transaction.source_account_id,
        destination_account=transaction.destination_account or "",
        destination_account_id=transaction.destination_account_id,
        category=transaction.category,
        category_id=transaction.category_id,
        category_name=transaction.category_name,
        category_path=transaction.category_path,
        category_icon_key=transaction.category_icon_key,
        tags=normalize_tags_for_api(transaction.tags),
        exclude_from_budget=transaction.exclude_from_budget,
        exclude_from_ei=transaction.exclude_from_ei,
    )


# =============================================================================
# Transaction CRUD
# =============================================================================


@router.get(
    "/business-tags",
    response_model=BusinessTagsResponse,
    dependencies=[Depends(get_current_user)],
)
async def list_business_tags() -> BusinessTagsResponse:
    """Distinct business budget tags from stored transactions, with counts."""
    try:
        repo = _get_repo()
        payload = await repo.list_business_tag_counts()
        return BusinessTagsResponse(
            tags=[BusinessTagCountItem(**item) for item in payload["tags"]],
            total_transactions_with_business_tag=int(
                payload["total_transactions_with_business_tag"]
            ),
        )
    except Exception as exc:
        if isinstance(exc, MissingFxRatesError):
            raise missing_fx_http_exception(exc) from exc
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get(
    "/recent-spending",
    response_model=LedgerRecentSpendingReadResponse,
    dependencies=[Depends(get_current_user)],
)
async def recent_spending_read(
    limit: int = Query(20, ge=1, le=100),
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    account_id: str | None = Query(None),
    category_id: str | None = Query(None),
    category_names: list[str] | None = Query(
        None,
        description=(
            "Optional category names or path fragments to include, e.g. Dining, "
            "Groceries, Coffee."
        ),
    ),
    match_query: str | None = Query(
        None,
        description=(
            "Optional natural-language merchant/description query matched with the "
            "bookkeeping defaults transaction matcher."
        ),
    ),
    period: Literal["this_week", "recent"] = Query("this_week"),
) -> LedgerRecentSpendingReadResponse:
    try:
        payload = await LedgerReadService(
            market_data_provider=get_market_data_engine()
        ).recent_spending(
            limit=limit,
            start_date=start_date,
            end_date=end_date,
            account_id=account_id,
            category_id=category_id,
            category_names=category_names,
            match_query=match_query,
            period=period,
        )
        return LedgerRecentSpendingReadResponse.model_validate(payload)
    except Exception as exc:
        if isinstance(exc, MissingFxRatesError):
            raise missing_fx_http_exception(exc) from exc
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/list", dependencies=[Depends(get_current_user)])
async def list_transactions(
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(50, ge=1, le=500, description="Records per page"),
    account_id: UUID | None = Query(
        None, description="Filter by source or destination account before pagination"
    ),
    start_date: date | None = Query(None, description="Filter by start date"),
    end_date: date | None = Query(None, description="Filter by end date"),
    tag: list[str] | None = Query(
        None,
        description=(
            "Filter transactions by historical ledger tag. "
            f"Use `{TAG_QUERY_UNTAGGED}` for rows without any of: "
            f"{', '.join(CANONICAL_LEDGER_TAGS)}."
        ),
    ),
    category_id: list[str] | None = Query(
        None, description="Filter by category id (Accounts matrix drill-down)"
    ),
    root_category_id: UUID | None = Query(
        None, description="Filter by the root category saved at booking time"
    ),
    tag_operator: Literal["any", "not"] = Query(
        "any", description="Include or exclude the selected tag values."
    ),
    category_operator: Literal["any", "not"] = Query(
        "any", description="Include or exclude the selected category subtrees."
    ),
    include_descendants: bool = Query(
        True,
        description="When category_id is set, include all descendant categories.",
    ),
) -> TransactionListResponse:
    """
    List transactions with pagination and optional date/category filtering.

    Args:
        page: Page number (1-indexed).
        limit: Maximum records per page.
        start_date: Optional start date filter.
        end_date: Optional end date filter.
        category_id: Optional category filter (matrix drill-down).
        include_descendants: Roll a parent category into all descendant leaves.

    Returns:
        Paginated list of transactions.
    """
    try:
        repo = _get_repo()
        normalized_tags = _normalize_filter_values(tag)
        normalized_category_ids = _normalize_filter_values(category_id)
        account_filter = {"account_id": str(account_id)} if account_id else {}
        if isinstance(root_category_id, UUID):
            account_filter["root_category_id"] = str(root_category_id)

        if start_date and end_date:
            transactions = await repo.get_by_date_range(
                start_date,
                end_date,
                **account_filter,
                tag=normalized_tags,
                category_id=normalized_category_ids,
                include_descendants=include_descendants,
                tag_operator=tag_operator,
                category_operator=category_operator,
            )
            total = len(transactions)
            # Manual pagination for date-filtered results
            start_idx = (page - 1) * limit
            end_idx = start_idx + limit
            transactions = transactions[start_idx:end_idx]
        else:
            transactions, total = await repo.get_page(
                page=page,
                limit=limit,
                **account_filter,
                tag=normalized_tags,
                category_id=normalized_category_ids,
                include_descendants=include_descendants,
                tag_operator=tag_operator,
                category_operator=category_operator,
            )

        analytics = LedgerAnalyticsRepository(
            market_data_provider=get_market_data_engine()
        )
        amounts_base = await analytics.convert_projection_amounts_to_base(
            [(tx.amount, tx.currency, tx.date) for tx in transactions]
        )
        reporting_currency = await _get_ledger_repo().get_reporting_currency()

        return TransactionListResponse(
            transactions=[
                _transaction_response(
                    tx,
                    amount_base=ab,
                    reporting_currency=reporting_currency,
                )
                for tx, ab in zip(transactions, amounts_base, strict=True)
            ],
            total=total,
            page=page,
            limit=limit,
        )
    except Exception as exc:
        if isinstance(exc, MissingFxRatesError):
            raise missing_fx_http_exception(exc) from exc
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/summary", dependencies=[Depends(get_current_user)])
async def transaction_summary(
    account_id: UUID | None = Query(None, description="Filter summary by account"),
    start_date: date | None = Query(None, description="Filter by start date"),
    end_date: date | None = Query(None, description="Filter by end date"),
    tag: list[str] | None = Query(
        None,
        description=(
            "Filter summary by historical ledger tag. "
            f"Use `{TAG_QUERY_UNTAGGED}` for rows without any of: "
            f"{', '.join(CANONICAL_LEDGER_TAGS)}."
        ),
    ),
    category_id: list[str] | None = Query(
        None,
        description=("Filter summary by category id (includes descendants by default)"),
    ),
    tag_operator: Literal["any", "not"] = Query(
        "any", description="Include or exclude the selected tag values."
    ),
    category_operator: Literal["any", "not"] = Query(
        "any", description="Include or exclude the selected category subtrees."
    ),
    include_descendants: bool = Query(
        True,
        description="When category_id is set, include all descendant categories.",
    ),
) -> TransactionSummaryResponse:
    """Get tag/date/category-filtered transaction summary for the journal header."""
    try:
        analytics = LedgerAnalyticsRepository(
            market_data_provider=get_market_data_engine()
        )
        summary = await analytics.get_transaction_summary(
            **({"account_id": str(account_id)} if account_id else {}),
            start_date=start_date,
            end_date=end_date,
            tag=_normalize_filter_values(tag),
            category_id=_normalize_filter_values(category_id),
            include_descendants=include_descendants,
            tag_operator=tag_operator,
            category_operator=category_operator,
        )
        return TransactionSummaryResponse(**summary)
    except Exception as exc:
        if isinstance(exc, MissingFxRatesError):
            raise missing_fx_http_exception(exc) from exc
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/category-breakdown", dependencies=[Depends(get_current_user)])
async def transaction_category_breakdown(
    start_date: date | None = Query(None, description="Filter by start date"),
    end_date: date | None = Query(None, description="Filter by end date"),
    tag: str | None = Query(
        None,
        description=(
            "Filter breakdown by historical ledger tag. "
            f"Use `{TAG_QUERY_UNTAGGED}` for rows without any of: "
            f"{', '.join(CANONICAL_LEDGER_TAGS)}."
        ),
    ),
) -> TransactionCategoryBreakdownResponse:
    """Get expense totals grouped by category for the selected tag/date range."""
    try:
        analytics = LedgerAnalyticsRepository(
            market_data_provider=get_market_data_engine()
        )
        result = await analytics.get_transaction_category_breakdown(
            start_date=start_date,
            end_date=end_date,
            tag=_normalize_tag(tag),
        )
        return TransactionCategoryBreakdownResponse(
            items=[
                TransactionCategoryBreakdownItem(**item) for item in result["items"]
            ],
            total=int(result["total"]),
            currency=str(result["currency"]),
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post(
    "/suggest-defaults",
    response_model=TransactionDefaultsSuggestionResponse,
)
async def suggest_transaction_defaults(
    request: TransactionDefaultsSuggestionRequest,
    http_request: Request,
    current_user: Annotated[CurrentUser, Depends(get_current_user)],
    preferences_repository: Annotated[
        ModelPreferencesRepository, Depends(get_model_preferences_repository)
    ],
) -> TransactionDefaultsSuggestionResponse:
    """Suggest validated defaults through the transaction_defaults model slot."""
    prefs = await load_user_model_preferences(
        preferences_repository, actor=current_user.actor
    )
    credentials = await load_actor_provider_credentials(current_user.actor)

    async def disconnected() -> None:
        while (await http_request.receive())["type"] != "http.disconnect":
            pass

    try:
        with preferences_scope(prefs), provider_credentials_scope(credentials):
            evaluation = asyncio.create_task(
                _get_defaults_service().suggest(
                    query=request.query,
                    amount=request.amount,
                    transaction_type=request.transaction_type,
                )
            )
            disconnect = asyncio.create_task(disconnected())
            try:
                done, _ = await asyncio.wait(
                    {evaluation, disconnect}, return_when=asyncio.FIRST_COMPLETED
                )
                if disconnect in done:
                    raise HTTPException(status_code=499, detail="Request cancelled")
                result = evaluation.result()
            finally:
                evaluation.cancel()
                disconnect.cancel()
                await asyncio.gather(evaluation, disconnect, return_exceptions=True)
        return TransactionDefaultsSuggestionResponse.model_validate(result)
    except HTTPException:
        raise
    except ValidationError as exc:
        raise HTTPException(
            status_code=502,
            detail="Transaction defaults service returned an invalid response.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get(
    "/{transaction_id}",
    response_model=TransactionResponse,
    dependencies=[Depends(get_current_user)],
)
async def get_transaction(transaction_id: str) -> TransactionResponse:
    """Return one transaction using the same projection as the journal list."""
    try:
        repo = _get_repo()
        transaction = await repo.get_by_id(transaction_id)
        if transaction is None:
            raise HTTPException(status_code=404, detail="Transaction not found")

        analytics = LedgerAnalyticsRepository(
            market_data_provider=get_market_data_engine()
        )
        amount_base = (
            await analytics.convert_projection_amounts_to_base(
                [(transaction.amount, transaction.currency, transaction.date)]
            )
        )[0]
        return _transaction_response(
            transaction,
            amount_base=amount_base,
            reporting_currency=await _get_ledger_repo().get_reporting_currency(),
        )
    except HTTPException:
        raise
    except MissingFxRatesError as exc:
        raise missing_fx_http_exception(exc) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("", dependencies=[Depends(get_current_user)])
async def create_transaction(
    request: TransactionCreateRequest,
) -> TransactionCreateResponse:
    """
    Create a new transaction.

    Uses self-hosted ledger transaction semantics:
    - expense: source account outflow
    - income: destination account inflow
    - transfer: source account -> destination account

    Args:
        request: Transaction creation request.

    Returns:
        Created transaction with success status.
    """
    try:
        service = _get_transaction_module()
        payload = request.model_dump(by_alias=True, exclude_none=True)
        result = await service.create(payload)
        return TransactionCreateResponse.model_validate(result, strict=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.put("/{transaction_id}", dependencies=[Depends(get_current_user)])
async def update_transaction(
    transaction_id: str,
    request: TransactionUpdateRequest,
    http_request: Request = None,
) -> TransactionCreateResponse:
    """
    Update an existing transaction.

    Args:
        transaction_id: Transaction ID to update.
        request: Fields to update.

    Returns:
        Updated transaction with success status.
    """
    if (
        http_request is not None
        and http_request.headers.get("authorization", "").startswith(
            "Bearer vestry-device."
        )
        and request.expected_journal_entry_id is None
    ):
        raise HTTPException(
            status_code=428,
            detail="Device updates require the last read journal revision",
        )
    try:
        service = _get_transaction_module()
        payload = request.model_dump(by_alias=True, exclude_unset=True)
        result = await service.revise(transaction_id, payload)
        if result.get("success"):
            result["message"] = "Transaction updated successfully"
        return TransactionCreateResponse.model_validate(result, strict=False)
    except ValueError as exc:
        raise _transaction_mutation_http_exception(exc) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/{transaction_id}/restore", dependencies=[Depends(get_current_user)])
async def restore_transaction(
    transaction_id: str,
    request: TransactionRestoreRequest,
) -> TransactionCreateResponse:
    try:
        result = await _get_transaction_module().restore(
            transaction_id,
            expected_journal_entry_id=request.expected_journal_entry_id,
        )
        return TransactionCreateResponse.model_validate(result, strict=False)
    except ValueError as exc:
        raise _transaction_mutation_http_exception(exc) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.delete("/{transaction_id}", dependencies=[Depends(get_current_user)])
async def delete_transaction(
    transaction_id: str,
    expected_journal_entry_id: str | None = Query(None, min_length=36, max_length=36),
    http_request: Request = None,
) -> TransactionDeleteResponse:
    """
    Delete a transaction.

    Args:
        transaction_id: Transaction ID to delete.

    Returns:
        Deletion status.
    """
    if (
        http_request is not None
        and http_request.headers.get("authorization", "").startswith(
            "Bearer vestry-device."
        )
        and expected_journal_entry_id is None
    ):
        raise HTTPException(
            status_code=428,
            detail="Device deletes require the last read journal revision",
        )
    try:
        service = _get_transaction_module()
        if expected_journal_entry_id is None:
            success = await service.void(transaction_id)
        else:
            success = await service.void(
                transaction_id, expected_journal_entry_id=expected_journal_entry_id
            )

        return TransactionDeleteResponse(
            success=success,
            message="Transaction deleted successfully"
            if success
            else "Failed to delete transaction",
        )
    except ValueError as exc:
        raise _transaction_mutation_http_exception(exc) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


# =============================================================================
# Accounts for Transaction Form
# =============================================================================


@router.get("/accounts/for-type", dependencies=[Depends(get_current_user)])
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
        result = await repo.get_accounts_for_type(transaction_type)

        return AccountsForTypeResponse(
            source_accounts=[
                {
                    "id": acc["id"],
                    "name": acc["name"],
                    "account_type": acc["type"],
                    "currency_code": acc["currency_code"],
                    "current_balance": acc["current_balance"],
                    "card_network": acc.get("card_network") or "generic",
                    "card_last4": acc.get("card_last4"),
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
                    "card_network": acc.get("card_network") or "generic",
                    "card_last4": acc.get("card_last4"),
                }
                for acc in result["destination_accounts"]
            ],
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.get("/accounts/all", dependencies=[Depends(get_current_user)])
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
