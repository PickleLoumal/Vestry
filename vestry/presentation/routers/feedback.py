"""Hosted, Supabase-authenticated beta-feedback endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from vestry.feedback.postgres import (
    FeedbackRateLimitError,
    FeedbackRepository,
    FeedbackSubmissionRecord,
)
from vestry.logging import get_logger
from vestry.presentation.dependencies.auth import (
    SupabaseIdentity,
    get_supabase_identity,
)
from vestry.presentation.schemas.feedback import FeedbackCreate, FeedbackReceipt

logger = get_logger(__name__)
router = APIRouter(prefix="/feedback", tags=["Feedback"])
AuthenticatedIdentity = Annotated[SupabaseIdentity, Depends(get_supabase_identity)]


@router.post("", response_model=FeedbackReceipt, response_model_by_alias=True)
async def submit_feedback(
    payload: FeedbackCreate,
    request: Request,
    response: Response,
    identity: AuthenticatedIdentity,
) -> FeedbackReceipt:
    repository = FeedbackRepository()
    try:
        receipt = await repository.submit(
            owner_user_id=identity.actor,
            submission=FeedbackSubmissionRecord(
                idempotency_key=payload.idempotency_key,
                category=payload.category,
                source=payload.source,
                reasons=tuple(payload.reasons),
                message=payload.message,
                allow_contact=payload.allow_contact,
                context=payload.context.model_dump(exclude_none=True)
                if payload.context
                else None,
                diagnostics=payload.diagnostics.model_dump(
                    mode="json", exclude_none=True
                )
                if payload.diagnostics
                else None,
                installation_id=payload.installation_id,
                app_version=payload.app_version,
                build_sha=payload.build_sha,
                platform=payload.platform,
                architecture=payload.architecture,
                locale=payload.locale,
            ),
        )
    except FeedbackRateLimitError as exc:
        raise HTTPException(
            status_code=429, detail="Too many feedback submissions"
        ) from exc

    if receipt.created:
        response.status_code = 201
        worker = getattr(request.app.state, "feedback_notification_worker", None)
        if worker is not None:
            worker.wake()
        logger.info(
            "feedback_received",
            feedback_id=str(receipt.id),
            source=payload.source,
            category=payload.category,
        )
    return FeedbackReceipt(
        id=receipt.id,
        short_id=receipt.short_id,
        state="queued_for_notification" if receipt.created else "received",
        created_at=receipt.created_at,
    )
