"""Authenticated controls for local ChatGPT OAuth; responses contain no tokens."""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.runtime import chatgpt_auth as auth
from vestry.runtime.providers.openai_models import OPENAI_MODELS

router = APIRouter(prefix="/chatgpt", tags=["ChatGPT Connection"])
User = Annotated[CurrentUser, Depends(get_current_user)]


class ChatGPTProfileStatus(BaseModel):
    id: str
    label: str
    email: str | None
    registration: str
    status: Literal["pending", "connected", "disconnected", "reauth_required"]
    sharing: bool
    verification_pending: bool


class ChatGPTConnectionStatus(BaseModel):
    available: bool
    active_profile_id: str | None
    profiles: list[ChatGPTProfileStatus]


class ChatGPTLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile_id: str | None = Field(default=None, max_length=200)
    reconsent: bool = False


class ChatGPTLoginResponse(BaseModel):
    id: str
    authorization_url: str


class ChatGPTLoginStatus(BaseModel):
    id: str
    status: Literal["pending", "completed", "failed", "cancelled"]
    error: str | None
    profile_id: str | None


class ChatGPTDisconnectResponse(BaseModel):
    remote_revocation_confirmed: bool


class ChatGPTModel(BaseModel):
    id: str
    label: str
    efforts: list[str]
    context_window: int | None
    max_output_tokens: int | None


class ChatGPTModelCatalog(BaseModel):
    profile_id: str | None
    models: list[ChatGPTModel]


async def _call(operation: Awaitable[Any]) -> Any:
    try:
        return await operation
    except auth.ChatGPTAuthError as exc:
        raise HTTPException(
            status_code=503 if exc.retryable else 409,
            detail={"code": exc.code, "retryable": exc.retryable},
        ) from None


@router.get("", response_model=ChatGPTConnectionStatus)
async def status(user: User) -> Any:
    return await _call(auth.connection_status(user.actor))


@router.post("/login", response_model=ChatGPTLoginResponse)
async def login(payload: ChatGPTLoginRequest, user: User) -> Any:
    return await _call(
        auth.start_login(user.actor, payload.profile_id, reconsent=payload.reconsent)
    )


@router.get("/login/{attempt_id}", response_model=ChatGPTLoginStatus)
async def login_state(attempt_id: str, user: User) -> Any:
    try:
        return auth.login_status(user.actor, attempt_id)
    except auth.ChatGPTAuthError:
        raise HTTPException(
            status_code=404, detail="Sign-in attempt not found"
        ) from None


@router.delete("/login/{attempt_id}", status_code=204)
async def cancel(attempt_id: str, user: User) -> Response:
    await _call(auth.cancel_login(user.actor, attempt_id))
    return Response(status_code=204)


@router.put("/accounts/{profile_id}/active", response_model=ChatGPTConnectionStatus)
async def select(profile_id: str, user: User) -> Any:
    await _call(auth.select_profile(user.actor, profile_id))
    return await _call(auth.connection_status(user.actor))


@router.delete("/accounts/{profile_id}", response_model=ChatGPTDisconnectResponse)
async def disconnect(profile_id: str, user: User) -> ChatGPTDisconnectResponse:
    confirmed = await _call(auth.sign_out(user.actor, profile_id))
    return ChatGPTDisconnectResponse(remote_revocation_confirmed=confirmed)


@router.get("/models", response_model=ChatGPTModelCatalog)
async def models(user: User) -> ChatGPTModelCatalog:
    state = await _call(auth.connection_status(user.actor))
    profile_id = state["active_profile_id"]
    if profile_id is None:
        return ChatGPTModelCatalog(profile_id=None, models=[])
    rows = await _call(auth.list_models(user.actor, profile_id))
    published = {model.id: model for model in OPENAI_MODELS}
    result = []
    for row in rows:
        model = published.get(row["slug"])
        # Subscription discovery owns availability and capabilities. The API-key
        # product allowlist must not hide account-provided models.
        levels = row.get("supported_reasoning_levels")
        efforts = (
            [
                level["effort"]
                for level in levels
                if isinstance(level, dict) and isinstance(level.get("effort"), str)
            ]
            if isinstance(levels, list)
            else list(model.efforts)
            if model is not None
            else []
        )
        result.append(
            ChatGPTModel(
                id=row["slug"],
                label=row["display_name"],
                efforts=efforts,
                context_window=row.get("context_window")
                or row.get("max_context_window")
                or (model.context_window if model is not None else None),
                max_output_tokens=row.get("max_output_tokens")
                or (model.max_output_tokens if model is not None else None),
            )
        )
    return ChatGPTModelCatalog(profile_id=profile_id, models=result)
