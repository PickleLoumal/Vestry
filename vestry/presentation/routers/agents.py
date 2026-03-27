"""
Agents router.

Handles AI agent pipeline endpoints with Dependency Injection.

Chat runtime:
- /analyze/sse: Streaming analysis with native SSE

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
    SessionDeleteResponse,
    SessionTitleLookupRequest,
    SessionTitleLookupResponse,
    SessionTitleUpdate,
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
# Chat endpoints
# =============================================================================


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
    Native SSE analysis stream.

    Emits `text/event-stream` with event types: `thinking`, `tool_start`,
    `tool_end`, `text`, `ref`, `source`, terminal `done`, or `error`.
    """
    effective_provider = body.provider or settings.llm_provider
    requested_model = body.model or "reasoning"
    if effective_provider == "gemini":
        resolved_model = settings.gemini_model
    elif effective_provider == "deepseek":
        resolved_model = (
            settings.deepseek_model
            if requested_model == "fast"
            else settings.deepseek_reasoning_model
        )
    else:
        resolved_model = settings.xai_model if requested_model == "fast" else settings.xai_reasoning_model
    logger.info(
        "sse_request_received",
        provider=effective_provider,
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
    Lightweight endpoint: frontend notifies backend of provider/model lane switch.

    Returns the resolved provider + model so the frontend gets instant confirmation.
    """
    requested_provider = body.get("provider", settings.llm_provider)
    effective_provider = requested_provider if requested_provider in ("xai", "gemini", "deepseek") else "xai"
    requested_model = body.get("model", "reasoning")
    effective_model = requested_model if requested_model in ("fast", "reasoning") else "reasoning"

    if effective_provider == "gemini":
        model = settings.gemini_model
    elif effective_provider == "deepseek":
        model = settings.deepseek_model if effective_model == "fast" else settings.deepseek_reasoning_model
    else:
        model = settings.xai_model if effective_model == "fast" else settings.xai_reasoning_model

    logger.info(
        "provider_switched",
        provider=effective_provider,
        model_lane=effective_model,
        model=model,
        source="frontend_config_panel",
    )
    return {
        "provider": effective_provider,
        "model": model,
        "model_lane": effective_model,
        "status": "ok",
    }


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


@router.post(
    "/session-titles",
    dependencies=[Depends(verify_bearer_token)],
    response_model=SessionTitleLookupResponse,
)
async def lookup_session_titles(
    body: SessionTitleLookupRequest,
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
) -> SessionTitleLookupResponse:
    """Return persisted custom titles for the requested session ids."""
    titles = await service.get_session_titles(body.session_ids)
    return SessionTitleLookupResponse(titles=titles)


@router.patch(
    "/sessions/{session_id}",
    dependencies=[Depends(verify_bearer_token)],
)
async def patch_session(
    session_id: str,
    body: SessionTitleUpdate,
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
) -> dict[str, str]:
    """Set the user-visible title for a chat session."""
    await service.set_session_title(session_id, body.title.strip())
    return {"status": "ok"}


@router.delete(
    "/sessions/{session_id}",
    dependencies=[Depends(verify_bearer_token)],
    response_model=SessionDeleteResponse,
)
async def delete_session(
    session_id: str,
    service: Annotated[AnalysisService, Depends(get_analysis_service)],
) -> SessionDeleteResponse:
    """Delete all stored messages and metadata for a session."""
    deleted = await service.delete_session(session_id)
    return SessionDeleteResponse(deleted=deleted)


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
