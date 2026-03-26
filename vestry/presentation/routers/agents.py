"""
Agents router.

Handles AI agent pipeline endpoints with Dependency Injection.

v4.0 Architecture:
- /analyze/stream: Streaming analysis with progress events

Offline/manual verification:
- /verify: Deterministic Guardian check against cached/manual ground truth
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from vestry.agents.ledger import proposal_runtime_context
from vestry.application.services.analysis import AnalysisService
from vestry.config import settings
from vestry.logging import get_logger
from vestry.presentation.dependencies import (
    PipelineServiceDep,
    get_analysis_service,
    get_guardian_agent,
    get_memory_service,
    get_proposal_service,
    verify_bearer_token,
)
from vestry.presentation.schemas.agents import (
    ChatStreamRequest,
    ProposalDecisionRequest,
    ProposalDecisionResponse,
    ProposalResponse,
    VerifyRequest,
    VerifyResponse,
)
from vestry.presentation.schemas.streaming import DataReference, SseErrorPayload

logger = get_logger(__name__)
router = APIRouter()


def _proposal_response(record: object) -> ProposalResponse:
    if hasattr(record, "model_dump"):
        payload = record.model_dump(mode="json")
    elif isinstance(record, dict):
        payload = record
    else:
        raise TypeError("Unsupported proposal payload")
    return ProposalResponse(**payload)


# =============================================================================
# v4.0 Endpoints - Intent-Driven Architecture
# =============================================================================


@router.post(
    "/analyze/stream",
    dependencies=[Depends(verify_bearer_token)],
)
async def analyze_stream(
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
    body: ChatStreamRequest,
    actor: Annotated[str, Depends(verify_bearer_token)],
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
    requested_model = body.model or "reasoning"
    resolved_model = settings.xai_model if requested_model == "fast" else settings.xai_reasoning_model
    logger.info(
        "request_received",
        provider="xai",
        model=resolved_model,
        model_lane=requested_model,
        query_preview=body.query[:50],
    )

    async def generate():
        try:
            with proposal_runtime_context(
                session_id=body.session_id or "analysis-stream",
                actor=actor,
            ):
                async for chunk in service.deep_scan_stream(
                    query=body.query,
                    session_id=body.session_id,
                    provider=body.provider,
                    model=body.model,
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


@router.post(
    "/analyze/sse",
    dependencies=[Depends(verify_bearer_token)],
)
async def analyze_sse(
    pipeline: PipelineServiceDep,
    body: ChatStreamRequest,
    actor: Annotated[str, Depends(verify_bearer_token)],
) -> StreamingResponse:
    """
    Native SSE analysis stream (parallel to `/analyze/stream` NDJSON).

    Emits `text/event-stream` with event types: `thinking`, `tool_start`,
    `tool_end`, `text`, `ref`, `source`, terminal `done`, or `error`.
    """
    requested_model = body.model or "reasoning"
    resolved_model = settings.xai_model if requested_model == "fast" else settings.xai_reasoning_model
    logger.info(
        "sse_request_received",
        provider="xai",
        model=resolved_model,
        model_lane=requested_model,
        query_preview=body.query[:50],
    )

    async def generate():
        from vestry.application.services.pipeline import to_sse

        try:
            with proposal_runtime_context(
                session_id=body.session_id or "analysis-sse",
                actor=actor,
            ):
                async for chunk in pipeline.deep_scan_sse(
                    query=body.query,
                    session_id=body.session_id,
                    provider=body.provider,
                    model=body.model,
                ):
                    yield chunk
        except Exception as e:
            import traceback

            traceback.print_exc()
            yield to_sse(
                "error",
                SseErrorPayload(detail=str(e), code="STREAM_HANDLER", recoverable=True),
            )

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "X-Accel-Buffering": "no",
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

    Manual/offline verification endpoint for deterministic Guardian checks.

    This is no longer part of the primary ChatPage SSE UX. It remains available
    for offline evaluation, regression coverage, or explicit operator workflows
    that seed verification context separately.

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
    "/approve",
    dependencies=[Depends(verify_bearer_token)],
    response_model=ProposalDecisionResponse,
)
async def approve_proposal(
    body: ProposalDecisionRequest,
    actor: Annotated[str, Depends(verify_bearer_token)],
    proposal_service: Annotated[object, Depends(get_proposal_service)],
) -> ProposalDecisionResponse:
    """
    Approve or reject a pending ledger proposal.
    """
    try:
        if body.approved:
            proposal = await proposal_service.approve_proposal(
                body.proposal_id,
                actor=actor,
            )
        else:
            proposal = await proposal_service.reject_proposal(
                body.proposal_id,
                actor=actor,
            )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return ProposalDecisionResponse(proposal=_proposal_response(proposal))


@router.post(
    "/provider",
    dependencies=[Depends(verify_bearer_token)],
)
async def switch_provider(
    body: dict,
) -> dict:
    """
    Lightweight endpoint: frontend notifies backend of model lane switch.

    Logs the switch and returns the resolved Grok model so the frontend
    gets instant confirmation that the backend acknowledged the change.
    """
    requested_model = body.get("model", "reasoning")
    effective_model = requested_model if requested_model in ("fast", "reasoning") else "reasoning"
    model = settings.xai_model if effective_model == "fast" else settings.xai_reasoning_model
    logger.info(
        "model_switched",
        provider="xai",
        model_lane=effective_model,
        model=model,
        source="frontend_config_panel",
    )
    return {"provider": "xai", "model": model, "model_lane": effective_model, "status": "ok"}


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
