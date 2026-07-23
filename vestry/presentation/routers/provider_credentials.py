"""Authenticated API for write-only, per-user provider credentials."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.runtime.provider_credentials import (
    USER_MANAGED_PROVIDERS,
    clear_credential,
    credential_status,
    normalize_user_managed_provider,
    store_credential,
)

router = APIRouter(prefix="/provider-credentials", tags=["Provider Credentials"])
AuthenticatedUser = Annotated[CurrentUser, Depends(get_current_user)]


class CredentialStatusResponse(BaseModel):
    configured: dict[str, bool]


class StoreCredentialRequest(BaseModel):
    api_key: str = Field(alias="apiKey", min_length=1, max_length=16_384)


def _provider_or_404(provider: str) -> str:
    try:
        return normalize_user_managed_provider(provider)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("", response_model=CredentialStatusResponse)
async def get_provider_credential_status(
    current_user: AuthenticatedUser,
) -> CredentialStatusResponse:
    try:
        configured = await credential_status(current_user.actor)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return CredentialStatusResponse(configured=configured)


@router.put("/{provider}", response_model=CredentialStatusResponse)
async def put_provider_credential(
    provider: str,
    payload: StoreCredentialRequest,
    current_user: AuthenticatedUser,
) -> CredentialStatusResponse:
    normalized = _provider_or_404(provider)
    try:
        await store_credential(current_user.actor, normalized, payload.api_key)
        configured = await credential_status(current_user.actor)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return CredentialStatusResponse(configured=configured)


@router.delete("/{provider}", status_code=204)
async def delete_provider_credential(
    provider: str,
    current_user: AuthenticatedUser,
) -> Response:
    normalized = _provider_or_404(provider)
    await clear_credential(current_user.actor, normalized)
    return Response(status_code=204)


__all__ = ["USER_MANAGED_PROVIDERS", "router"]
