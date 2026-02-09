"""
Agents router.

Handles AI agent pipeline endpoints with Dependency Injection.

v4.0 Architecture:
- /analyze: Synchronous analysis with intent-driven routing
- /analyze/stream: Streaming analysis with progress events

v7.0 Verification:
- /verify: Post-hoc number verification against ground truth
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from vestry.application.services.analysis import AnalysisService
from vestry.config import settings
from vestry.logging import get_logger
from vestry.presentation.dependencies import (
    get_analysis_service,
    get_guardian_agent,
    get_memory_service,
    verify_bearer_token,
)
from vestry.presentation.schemas.agents import ChatStreamRequest, VerifyRequest, VerifyResponse
from vestry.presentation.schemas.streaming import DataReference, ResultChunk

logger = get_logger(__name__)
router = APIRouter()


# =============================================================================
# v4.0 Endpoints - Intent-Driven Architecture
# =============================================================================


@router.post(
    "/analyze",
    dependencies=[Depends(verify_bearer_token)],
    response_model=ResultChunk,
    responses={
        200: {
            "description": "ResultChunk with markdown response",
            "content": {
                "application/json": {
                    "examples": {
                        "expense_breakdown": {
                            "summary": "Example markdown response for expense breakdown",
                            "value": {
                                "type": "result",
                                "markdown": "Your total expense for last_month was [[Total Expense:HKD 45,320:quant]].",
                                "source_urls": [],
                            },
                        }
                    }
                }
            },
        }
    },
)
async def analyze(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    body: ChatStreamRequest,
) -> ResultChunk:
    """
    v6.1: Analyze query and return markdown response payload.

    This endpoint implements the intent-driven architecture:
    1. Query -> Orchestrator (intent classification with taxonomy)
    2. Agents execute based on intent.required_agents
    3. Health-based routing (error/onboarding/normal)
    4. Output tool generates markdown content
    5. Pipeline assembles markdown payload

    Returns:
        ResultChunk with markdown and source URLs.
    """
    try:
        result = await service.deep_scan(
            query=body.query,
            session_id=body.session_id,
            provider=body.provider,
        )
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post(
    "/analyze/stream",
    dependencies=[Depends(verify_bearer_token)],
)
async def analyze_stream(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    body: ChatStreamRequest,
) -> StreamingResponse:
    """
    v4.0: Analyze query with streaming progress events.

    Returns NDJSON stream with:
    - type: "event" for progress updates (with event, agent, timestamp, duration_ms, progress, message)
    - type: "result" for final ResultChunk (markdown payload)

    Example event:
    {
        "type": "event",
        "event": "pipeline_quant_complete",
        "agent": "Quant",
        "timestamp": "2025-12-21T04:42:30.123456Z",
        "duration_ms": 1250,
        "elapsed_ms": 3500,
        "message": "Ledger analysis complete: HEALTHY",
        "progress": 0.5,
        "metadata": {"health_status": "HEALTHY", "has_data": true}
    }
    """
    provider = body.provider or settings.llm_provider
    model = settings.gemini_model if provider == "gemini" else settings.xai_model
    logger.info("request_received", provider=provider, model=model, query_preview=body.query[:50])

    async def generate():
        try:
            async for chunk in service.deep_scan_stream(
                query=body.query,
                session_id=body.session_id,
                provider=body.provider,
            ):
                yield chunk
        except Exception as e:
            import json
            import traceback

            traceback.print_exc()
            yield json.dumps({"type": "error", "detail": str(e)}) + "\n"

    return StreamingResponse(
        generate(),
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no",  # Disable nginx/proxy buffering
            "Connection": "keep-alive",
        },
    )


# =============================================================================
# v7.0 Verification Endpoint
# =============================================================================


@router.post(
    "/verify",
    dependencies=[Depends(verify_bearer_token)],
    response_model=VerifyResponse,
    responses={
        200: {
            "description": "Verification map with matched claims",
        },
        404: {
            "description": "Verification context not found for session",
        },
    },
)
async def verify_response(
    body: VerifyRequest,
    guardian: Annotated[object, Depends(get_guardian_agent)],
    memory: Annotated[object, Depends(get_memory_service)],
) -> VerifyResponse:
    """
    Verify numbers in a markdown response against ground truth data.

    Requires that the session's analysis has already completed (context is cached).
    The frontend calls this after receiving a ResultChunk to annotate verified numbers.

    Flow:
    1. Look up cached verification context by session_id
    2. Run Guardian deterministic matcher against quant/scout ground truth
    3. Return VerificationMap for frontend annotation engine
    """
    if memory is None:
        raise HTTPException(
            status_code=503,
            detail="Memory service unavailable — verification requires cached context.",
        )

    ctx = await memory.get_verification_context(body.session_id)
    if ctx is None:
        raise HTTPException(
            status_code=404,
            detail=f"No verification context for session {body.session_id}. "
            "Context expires after 1 hour or was never stored.",
        )

    # Reconstruct DataReference objects if available
    references: list[DataReference] | None = None
    if ctx.references:
        try:
            references = [DataReference(**r) for r in ctx.references]
        except Exception:
            references = None

    try:
        result = await guardian.verify(
            markdown=body.markdown,
            quant_data=ctx.quant_data,
            scout_data=ctx.scout_data,
            references=references,
        )
        return VerifyResponse(**result.model_dump())
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post(
    "/provider",
    dependencies=[Depends(verify_bearer_token)],
)
async def switch_provider(
    body: dict,
) -> dict:
    """
    Lightweight endpoint: frontend notifies backend of provider switch.

    Logs the switch and returns the resolved model name so the frontend
    gets instant confirmation that the backend acknowledged the change.
    """
    provider = body.get("provider", "xai")
    effective = provider if provider in ("xai", "gemini") else "xai"
    model = settings.gemini_model if effective == "gemini" else settings.xai_model
    logger.info(
        "provider_switched",
        provider=effective,
        model=model,
        source="frontend_config_panel",
    )
    return {"provider": effective, "model": model, "status": "ok"}


@router.get(
    "/sessions",
    dependencies=[Depends(verify_bearer_token)],
    response_model=list[str],
)
async def get_sessions(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    limit: int = 100,
) -> list[str]:
    """
    Get list of active session IDs.

    Returns:
        List of session IDs ordered by most recent activity.
    """
    return await service.get_sessions(limit=limit)


@router.get(
    "/sessions/{session_id}/history",
    dependencies=[Depends(verify_bearer_token)],
)
async def get_session_history(
    session_id: str,
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    limit: int = 50,
) -> list[dict]:
    """
    Get conversation history for a specific session.

    Returns:
        List of interactions (query + response_summary) ordered by time.
    """
    return await service.get_session_history(session_id=session_id, limit=limit)
