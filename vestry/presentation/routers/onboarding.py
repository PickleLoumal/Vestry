"""Authenticated API for the conversational onboarding state machine."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from vestry.onboarding.errors import OnboardingError
from vestry.onboarding.models import OnboardingStep
from vestry.onboarding.service import OnboardingService, build_onboarding_service
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.schemas.onboarding import (
    OnboardingCompleteRequest,
    OnboardingCompleteResponse,
    OnboardingConfirmRequest,
    OnboardingConfirmResponse,
    OnboardingDraftReplaceRequest,
    OnboardingReviewProjectionResponse,
    OnboardingStageReviewResponse,
    OnboardingStateResponse,
    OnboardingWelcomeRequest,
)

router = APIRouter()


def get_onboarding_service() -> OnboardingService:
    return build_onboarding_service()


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]
OnboardingServiceDep = Annotated[OnboardingService, Depends(get_onboarding_service)]


def _state_response(state) -> OnboardingStateResponse:
    return OnboardingStateResponse.model_validate(state.to_dict())


@router.get("/state", response_model=OnboardingStateResponse)
async def get_onboarding_state(
    current_user: CurrentUserDep,
    service: OnboardingServiceDep,
) -> OnboardingStateResponse:
    return _state_response(await service.get_state(current_user.actor))


@router.post("/start", response_model=OnboardingStateResponse)
async def start_onboarding(
    current_user: CurrentUserDep,
    service: OnboardingServiceDep,
) -> OnboardingStateResponse:
    return _state_response(await service.start(current_user.actor))


@router.put("/welcome", response_model=OnboardingStateResponse)
async def save_onboarding_welcome(
    request: OnboardingWelcomeRequest,
    current_user: CurrentUserDep,
    service: OnboardingServiceDep,
) -> OnboardingStateResponse:
    try:
        state = await service.save_welcome(current_user.actor, request.locale)
    except OnboardingError as exc:
        raise HTTPException(status_code=409, detail=exc.to_detail()) from exc
    return _state_response(state)


@router.put(
    "/stages/{step}/draft",
    response_model=OnboardingStateResponse,
)
async def replace_onboarding_stage_draft(
    step: OnboardingStep,
    request: OnboardingDraftReplaceRequest,
    current_user: CurrentUserDep,
    service: OnboardingServiceDep,
) -> OnboardingStateResponse:
    try:
        state = await service.replace_stage_draft(
            current_user.actor,
            step,
            request.draft,
            request.expected_version,
        )
    except OnboardingError as exc:
        raise HTTPException(status_code=409, detail=exc.to_detail()) from exc
    return _state_response(state)


@router.post(
    "/stages/{step}/review",
    response_model=OnboardingStageReviewResponse,
)
async def review_onboarding_stage(
    step: OnboardingStep,
    request: OnboardingConfirmRequest,
    current_user: CurrentUserDep,
    service: OnboardingServiceDep,
) -> OnboardingStageReviewResponse:
    try:
        result = await service.review_stage(
            current_user.actor,
            step,
            request.expected_version,
        )
    except OnboardingError as exc:
        status_code = 422 if exc.code == "invalid_stage_draft" else 409
        raise HTTPException(status_code=status_code, detail=exc.to_detail()) from exc
    return OnboardingStageReviewResponse(
        state=_state_response(result.state),
        reviewed_step=result.reviewed_step,
        idempotent_retry=result.idempotent_retry,
    )


@router.get("/review", response_model=OnboardingReviewProjectionResponse)
async def get_onboarding_review_projection(
    current_user: CurrentUserDep,
    service: OnboardingServiceDep,
) -> OnboardingReviewProjectionResponse:
    try:
        result = await service.get_review_projection(current_user.actor)
    except OnboardingError as exc:
        raise HTTPException(status_code=409, detail=exc.to_detail()) from exc
    return OnboardingReviewProjectionResponse(
        state=_state_response(result.state),
        stage_versions=result.stage_versions,
        drafts=result.drafts,
        health_preview=result.health_preview,
        warnings=result.warnings,
    )


@router.post("/complete", response_model=OnboardingCompleteResponse)
async def complete_onboarding(
    request: OnboardingCompleteRequest,
    current_user: CurrentUserDep,
    service: OnboardingServiceDep,
) -> OnboardingCompleteResponse:
    try:
        result = await service.complete(
            current_user.actor,
            request.stage_versions,
        )
    except OnboardingError as exc:
        status_code = {
            "invalid_stage_draft": 422,
            "stage_application_failed": 503,
        }.get(exc.code, 409)
        raise HTTPException(status_code=status_code, detail=exc.to_detail()) from exc
    return OnboardingCompleteResponse(
        state=_state_response(result.state),
        entity_ids_by_type=result.entity_ids_by_type,
        health_snapshot=result.health_snapshot,
        idempotent_retry=result.idempotent_retry,
    )


@router.post(
    "/stages/{step}/confirm",
    response_model=OnboardingConfirmResponse,
)
async def confirm_onboarding_stage(
    step: OnboardingStep,
    request: OnboardingConfirmRequest,
    current_user: CurrentUserDep,
    service: OnboardingServiceDep,
) -> OnboardingConfirmResponse:
    try:
        result = await service.confirm(
            current_user.actor,
            step,
            request.expected_version,
        )
    except OnboardingError as exc:
        status_code = {
            "invalid_stage_draft": 422,
            "stage_application_failed": 503,
        }.get(exc.code, 409)
        raise HTTPException(status_code=status_code, detail=exc.to_detail()) from exc
    return OnboardingConfirmResponse(
        state=_state_response(result.state),
        confirmed_step=result.confirmed_step,
        created_entity_ids=result.created_entity_ids,
        idempotent_retry=result.idempotent_retry,
    )
