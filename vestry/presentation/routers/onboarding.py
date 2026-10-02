"""Authenticated API for the form-driven onboarding lifecycle."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response

from vestry.config import get_settings
from vestry.imports.service import CsvImportService
from vestry.onboarding.errors import InvalidStageDraftError, OnboardingError
from vestry.onboarding.service import (
    CsvOnboardingImport,
    OnboardingService,
    build_onboarding_service,
)
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.routers.csv_imports import get_csv_import_service
from vestry.presentation.schemas.onboarding import (
    OnboardingCompleteRequest,
    OnboardingCompleteResponse,
    OnboardingDraftReplaceRequest,
    OnboardingStateResponse,
)

router = APIRouter()
_debug_reset_lock = asyncio.Lock()


def get_onboarding_service() -> OnboardingService:
    return build_onboarding_service()


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]
OnboardingServiceDep = Annotated[OnboardingService, Depends(get_onboarding_service)]
CsvImportServiceDep = Annotated[CsvImportService, Depends(get_csv_import_service)]


@router.post("/debug/reset", status_code=204, include_in_schema=False)
async def reset_onboarding_test_account(current_user: CurrentUserDep) -> Response:
    """Temporary local button for the same fixed account as reset_onboarding.py."""
    settings = get_settings()
    home = os.environ.get("VESTRY_DATA_HOME")
    if (
        not settings.is_local_app_runtime
        or not home
        or current_user.actor != "c119c043-2f16-45a2-886c-4d8d6cf48f6d"
    ):
        raise HTTPException(status_code=404, detail="Not found")

    from scripts import reset_onboarding
    from vestry.presentation.dependencies import get_session_manager
    from vestry.runtime.chat_turn_control import ChatTurnControlError

    async with _debug_reset_lock:
        try:
            await reset_onboarding.initialize_ledger_engine(settings.ledger_db_dsn)
            target, _, _ = await reset_onboarding.inspect_ledger()
            inventory = await reset_onboarding.inspect_rag(
                settings.runtime_dsn, target.owner_user_id
            )
            manager = get_session_manager()
            if manager is None:
                raise HTTPException(status_code=503, detail="Chat runtime is not ready")
            for session_id in inventory.session_ids:
                await manager.close_for_delete(
                    session_id, owner_user_id=target.owner_user_id
                )
            await reset_onboarding.reset_onboarding_account(
                home=Path(home),
                ledger_dsn=settings.ledger_db_dsn,
                runtime_dsn=settings.runtime_dsn,
                dry_run=False,
            )
        except ChatTurnControlError as exc:
            raise HTTPException(
                status_code=409,
                detail="Stop active test-account chats before resetting.",
            ) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        finally:
            await reset_onboarding.close_ledger_engine()
    return Response(status_code=204)


def _state_response(state) -> OnboardingStateResponse:
    return OnboardingStateResponse.model_validate(state.to_dict())


def _raise_http_error(exc: OnboardingError) -> None:
    status_code = {
        "invalid_stage_draft": 422,
        "stage_application_failed": 503,
    }.get(exc.code, 409)
    raise HTTPException(status_code=status_code, detail=exc.to_detail()) from exc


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


@router.put("/draft", response_model=OnboardingStateResponse)
async def replace_onboarding_draft(
    request: OnboardingDraftReplaceRequest,
    current_user: CurrentUserDep,
    service: OnboardingServiceDep,
) -> OnboardingStateResponse:
    try:
        state = await service.replace_draft(
            current_user.actor,
            current_step=request.current_step,
            draft=request.draft,
            expected_version=request.expected_version,
        )
    except OnboardingError as exc:
        _raise_http_error(exc)
    return _state_response(state)


@router.post("/complete", response_model=OnboardingCompleteResponse)
async def complete_onboarding(
    request: OnboardingCompleteRequest,
    current_user: CurrentUserDep,
    service: OnboardingServiceDep,
    csv_service: CsvImportServiceDep,
) -> OnboardingCompleteResponse:
    try:
        state = await service.get_state(current_user.actor)
        csv_import: CsvOnboardingImport | None = None
        session_id = state.draft.get("csv_import_session_id")
        if state.draft.get("source") == "csv" and isinstance(session_id, str):
            try:
                parsed_session_id = UUID(session_id)
            except ValueError as exc:
                raise InvalidStageDraftError(
                    "The selected CSV import identifier is invalid"
                ) from exc
            session = await csv_service.get_import(
                owner_user_id=current_user.actor,
                session_id=parsed_session_id,
            )
            if session is not None:
                setup = session.entity_setup or {}
                csv_import = CsvOnboardingImport(
                    session_id=str(session.id),
                    accounts_confirmed=bool(setup.get("accounts_confirmed_at")),
                    categories_confirmed=bool(setup.get("categories_confirmed_at")),
                    account_ids=sorted(
                        {
                            str(row["entity_id"])
                            for row in session.account_matches
                            if row.get("entity_id")
                        }
                    ),
                    category_ids=sorted(
                        {
                            str(row["entity_id"])
                            for row in session.category_matches
                            if row.get("entity_id")
                        }
                    ),
                )
        result = await service.complete(
            current_user.actor,
            expected_version=request.expected_version,
            csv_import=csv_import,
        )
    except OnboardingError as exc:
        _raise_http_error(exc)
    return OnboardingCompleteResponse(
        state=_state_response(result.state),
        entity_ids_by_type=result.entity_ids_by_type,
        health_snapshot=result.health_snapshot,
        idempotent_retry=result.idempotent_retry,
    )
