"""Authenticated API for write-only, per-user provider credentials."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.runtime.credential_verification import (
    CredentialVerificationError,
    verify_provider_credential,
)
from vestry.runtime.provider_credentials import (
    USER_MANAGED_PROVIDERS,
    clear_credential,
    credential_status,
    normalize_user_managed_provider,
    store_credential,
)

router = APIRouter(prefix="/provider-credentials", tags=["Provider Credentials"])
AuthenticatedUser = Annotated[CurrentUser, Depends(get_current_user)]
MAX_PROVIDER_API_KEY_LENGTH = 16_384


class CredentialStatusResponse(BaseModel):
    configured: dict[str, bool]


class StoreCredentialRequest(BaseModel):
    api_key: str = Field(
        alias="apiKey",
        json_schema_extra={
            "minLength": 1,
            "maxLength": MAX_PROVIDER_API_KEY_LENGTH,
        },
    )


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
    api_key = payload.api_key
    if len(api_key) > MAX_PROVIDER_API_KEY_LENGTH:
        raise HTTPException(
            status_code=422,
            detail=(f"API key exceeds {MAX_PROVIDER_API_KEY_LENGTH} characters"),
        )
    try:
        await verify_provider_credential(
            normalized, api_key, owner_user_id=current_user.actor
        )
        await store_credential(current_user.actor, normalized, api_key)
        configured = await credential_status(current_user.actor)
    except CredentialVerificationError as exc:
        # Upstream 401 is not a Vestry login failure. Never forward it as 401.
        raise HTTPException(
            status_code=503 if exc.retryable else 422,
            detail={"code": exc.code, "retryable": exc.retryable},
        ) from None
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
