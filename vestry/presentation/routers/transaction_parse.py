"""Transaction consumer of the shared AI HTTP runtime; parsing never writes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from vestry.application.services.transaction_parse import (
    TransactionParseService,
    require_bookable_parse,
)
from vestry.application.services.transaction_parse import (
    load_transaction_parse_context as _desktop_context,
)
from vestry.application.services.transaction_parse_contract import (
    TransactionParseContext,
    TransactionParseError,
    TransactionParseRequest,
    TransactionParseResponse,
)
from vestry.presentation.dependencies.ai import (
    AIRequestRoute,
    AIRequestRuntime,
    get_ai_request_runtime,
)


async def get_transaction_parse_context(
    request: TransactionParseRequest,
    _runtime: Annotated[AIRequestRuntime, Depends(get_ai_request_runtime)],
) -> TransactionParseContext:
    if request.context is not None:
        return request.context

    from vestry.presentation.dependencies.providers import get_market_data_engine

    return await _desktop_context(market_data_provider=get_market_data_engine())


async def require_device_context(
    request: TransactionParseRequest,
) -> TransactionParseContext:
    if request.context is None:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "context_required",
                "message": "Send device account/category context.",
            },
        )
    return request.context


router = APIRouter(route_class=AIRequestRoute)


@router.post("/parse", response_model=TransactionParseResponse)
async def parse_transaction(
    request: TransactionParseRequest,
    runtime: Annotated[AIRequestRuntime, Depends(get_ai_request_runtime)],
    context: Annotated[TransactionParseContext, Depends(get_transaction_parse_context)],
) -> TransactionParseResponse:
    try:
        with runtime.scope("transaction_parse"):
            result = await TransactionParseService().parse(
                text=request.text,
                images=request.images,
                context=context,
            )
        response = TransactionParseResponse(**result)
        if request.context is None:
            require_bookable_parse(response, uses_float_amount=True)
        return response
    except TransactionParseError as exc:
        raise HTTPException(
            status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}
        ) from exc
