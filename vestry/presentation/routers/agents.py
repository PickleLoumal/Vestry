"""
Agents router.

Handles AI agent pipeline endpoints with Dependency Injection.
"""

from __future__ import annotations

from typing import Annotated, Any, Union

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import StreamingResponse

from vestry.application.services.analysis import AnalysisService
from vestry.application.services.chat import ChatAnalysisService
from vestry.presentation.dependencies import get_analysis_service, verify_bearer_token
from vestry.presentation.schemas.agents import (
    ChatAnalysisRequest,
    ChatStreamRequest,
    ChatStreamRequestV3,
    DeepScanRequest,
)
from vestry.presentation.schemas.contracts import (
    ChatContractResponse,
    DeepContextFramework,
    GeneralAdviceResponse,
    StrategicSimulationMatrix,
    TacticalActionProtocol,
)
from vestry.presentation.schemas.widgets import WidgetResponse

router = APIRouter()


@router.post("/deepscan", dependencies=[Depends(verify_bearer_token)])
async def agents_deepscan(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    body: DeepScanRequest = Body(default_factory=DeepScanRequest),
) -> dict[str, Any]:
    """
    Run comprehensive deep scan analysis.

    Executes Scout -> Quant -> Guardian -> Strategist pipeline.

    Args:
        service: AnalysisService injected via DI.
        body: Deep scan parameters.

    Returns:
        Analysis results from agent pipeline.
    """
    try:
        result = await service.deep_scan(
            portfolio=body.portfolio,
            query=body.query,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return result


@router.post("/chat/stream", dependencies=[Depends(verify_bearer_token)])
async def chat_stream(body: ChatStreamRequest) -> StreamingResponse:
    """
    Generic RAG-enhanced chat stream with semantic routing.

    Pipeline: Quick Reply -> Semantic Router -> LangGraph -> Response
    """
    service = ChatAnalysisService()

    async def generate():
        try:
            async for chunk in service.stream_chat(query=body.query):
                yield chunk
        except Exception as e:
            import json
            import traceback

            traceback.print_exc()
            yield json.dumps({"type": "error", "detail": str(e)}) + "\n"

    return StreamingResponse(generate(), media_type="application/x-ndjson")


@router.post("/chat/analyze", dependencies=[Depends(verify_bearer_token)])
async def chat_analyze(body: ChatAnalysisRequest) -> StreamingResponse:
    """
    Analyze spending scenario with Scout + Quant + Strategist (Streaming).

    Returns NDJSON stream of logs followed by final result.
    """
    service = ChatAnalysisService()

    async def generate():
        try:
            async for chunk in service.stream_spending_scenario(
                scenario_query=body.query,
                proposed_expense=body.proposed_expense,
                expense_currency=body.expense_currency,
                portfolio_context=body.portfolio_context,
            ):
                yield chunk
        except Exception as e:
            import json
            import traceback

            traceback.print_exc()
            yield json.dumps({"type": "error", "detail": str(e)}) + "\n"

    return StreamingResponse(generate(), media_type="application/x-ndjson")


# =============================================================================
# v3 Endpoints - Structured Output with OpenAPI Schema
# =============================================================================


@router.post(
    "/chat/v3/stream",
    dependencies=[Depends(verify_bearer_token)],
    response_model=Union[
        TacticalActionProtocol,
        StrategicSimulationMatrix,
        DeepContextFramework,
        GeneralAdviceResponse,
    ],
    responses={
        200: {
            "description": "Structured financial contract response",
            "content": {
                "application/json": {
                    "examples": {
                        "tactical_action": {
                            "summary": "RSU Vesting Decision",
                            "value": {
                                "response_type": "tactical_action",
                                "decision_id": "uuid-here",
                                "intent": "RSU_VESTING",
                            },
                        },
                        "simulation_matrix": {
                            "summary": "Buy vs Rent Analysis",
                            "value": {
                                "response_type": "simulation_matrix",
                                "simulation_title": "10-Year Housing Decision",
                            },
                        },
                    }
                }
            },
        }
    },
)
async def chat_stream_v3(
    body: ChatStreamRequestV3,
) -> ChatContractResponse:
    """
    Chat v3.0 with structured financial contract outputs.

    This endpoint returns strongly-typed responses that can be:
    - TacticalActionProtocol: RSU/TLH/Rebalance decisions
    - StrategicSimulationMatrix: Buy vs Rent / FIRE comparisons
    - DeepContextFramework: Financial concept explanations
    - GeneralAdviceResponse: Fallback for general queries

    The response_type field determines which widget to render in the frontend.
    All response schemas are available via OpenAPI codegen.
    """
    service = ChatAnalysisService()

    # Collect full response from stream (for non-streaming endpoint)
    result = None
    async for chunk in service.stream_chat(query=body.query):
        import json

        msg = json.loads(chunk.strip())
        if msg.get("type") == "result":
            result = msg.get("data", {}).get("result", {})
            break
        elif msg.get("type") == "error":
            from fastapi import HTTPException

            raise HTTPException(status_code=500, detail=msg.get("detail"))

    return result or {}


# =============================================================================
# SDUI v3.0 Endpoints - Server-Driven UI
# =============================================================================


@router.post(
    "/sdui/analyze",
    dependencies=[Depends(verify_bearer_token)],
    response_model=WidgetResponse,
    responses={
        200: {
            "description": "SDUI Widget Response with layout and widgets",
            "content": {
                "application/json": {
                    "examples": {
                        "expense_breakdown": {
                            "summary": "Expense Analysis",
                            "value": {
                                "protocol_version": "1.0",
                                "layout": {
                                    "sections": [
                                        {
                                            "id": "summary",
                                            "layout": "row",
                                            "widgets": [
                                                {
                                                    "widget": "stat_card",
                                                    "title": "Total Expense",
                                                    "value": 45320,
                                                    "unit": "HKD",
                                                }
                                            ],
                                        }
                                    ]
                                },
                                "health_warning": None,
                            },
                        }
                    }
                }
            },
        }
    },
)
async def sdui_analyze(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    body: ChatStreamRequest,
) -> WidgetResponse:
    """
    SDUI v3.0: Analyze query and return Server-Driven UI response.

    This endpoint implements the SDUI architecture:
    1. Query → Orchestrator (intent classification)
    2. Quant executes with health reporting
    3. Health-based routing (error/onboarding/normal)
    4. Strategist generates semantic intent
    5. Presenter generates deterministic WidgetResponse

    The response contains a recursive layout structure with typed widgets
    that the frontend renders directly without additional logic.

    Returns:
        WidgetResponse with protocol_version, layout (sections + widgets),
        and optional health_warning.
    """
    try:
        result = await service.deep_scan_sdui(query=body.query)
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post(
    "/sdui/analyze/stream",
    dependencies=[Depends(verify_bearer_token)],
)
async def sdui_analyze_stream(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    body: ChatStreamRequest,
) -> StreamingResponse:
    """
    SDUI v3.0: Analyze query with streaming progress events.

    Returns NDJSON stream with:
    - type: "event" for progress updates (with event, agent, timestamp, duration_ms, progress, message)
    - type: "result" for final WidgetResponse

    Example event:
    {
        "type": "event",
        "event": "pipeline_sdui_quant_complete",
        "agent": "Quant",
        "timestamp": "2025-12-21T04:42:30.123456Z",
        "duration_ms": 1250,
        "elapsed_ms": 3500,
        "message": "Ledger analysis complete: HEALTHY",
        "progress": 0.5,
        "metadata": {"health_status": "HEALTHY", "has_data": true}
    }
    """
    async def generate():
        try:
            async for chunk in service.deep_scan_sdui_stream(query=body.query):
                yield chunk
        except Exception as e:
            import json
            import traceback

            traceback.print_exc()
            yield json.dumps({"type": "error", "detail": str(e)}) + "\n"

    return StreamingResponse(generate(), media_type="application/x-ndjson")
