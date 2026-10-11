"""The homepage reads prepared prompts; no request starts an LLM run."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, model_validator

from vestry.application.services.chat_suggestions import (
    ChatSuggestionService,
    ChatSuggestionsResponse,
    PromptDraft,
    SuggestionSettings,
    fingerprint,
    utc_now,
)
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.auth import require_user_write_header
from vestry.presentation.dependencies.providers import get_chat_suggestion_service

router = APIRouter(prefix="/chat-suggestions", tags=["Chat suggestions"])


@router.get("", response_model=ChatSuggestionsResponse)
async def get_chat_suggestions(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[ChatSuggestionService, Depends(get_chat_suggestion_service)],
) -> ChatSuggestionsResponse:
    return await service.projection(user.actor)


class ConsumedPromptRequest(PromptDraft):
    id: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def valid_identity(self) -> "ConsumedPromptRequest":
        if self.id != fingerprint({"title": self.title, "prompt": self.prompt}):
            raise ValueError("Suggested prompt identity does not match its content")
        return self


@router.post(
    "/consumed", status_code=204, dependencies=[Depends(require_user_write_header)]
)
async def consume_chat_suggestion(
    body: ConsumedPromptRequest,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[ChatSuggestionService, Depends(get_chat_suggestion_service)],
) -> None:
    with ledger_owner_scope(user.actor):
        found = await service.store.consume(
            user.actor, body.model_dump(), now=utc_now()
        )
    if not found:
        raise HTTPException(status_code=404, detail="Suggested prompt no longer exists")
    service.wake()


@router.get("/settings", response_model=SuggestionSettings)
async def get_suggestion_settings(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[ChatSuggestionService, Depends(get_chat_suggestion_service)],
) -> SuggestionSettings:
    return await service.settings(user.actor)


@router.put(
    "/settings",
    response_model=SuggestionSettings,
    dependencies=[Depends(require_user_write_header)],
)
async def save_suggestion_settings(
    body: SuggestionSettings,
    user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[ChatSuggestionService, Depends(get_chat_suggestion_service)],
) -> SuggestionSettings:
    try:
        return await service.save_settings(user.actor, body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/refresh",
    response_model=ChatSuggestionsResponse,
    status_code=202,
    dependencies=[Depends(require_user_write_header)],
)
async def refresh_suggestions(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    service: Annotated[ChatSuggestionService, Depends(get_chat_suggestion_service)],
) -> ChatSuggestionsResponse:
    if not (await service.settings(user.actor)).enabled:
        raise HTTPException(
            status_code=409, detail="Enable suggested prompts before updating."
        )
    return await service.refresh(user.actor)
