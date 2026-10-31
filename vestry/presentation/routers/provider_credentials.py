"""Authenticated API for write-only, per-user provider credentials."""

from __future__ import annotations

from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from vestry.config import settings
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.runtime.credential_verification import (
    CredentialVerificationError,
    verify_provider_credential,
)
from vestry.runtime.online_session import online_token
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
    mode: Literal["managed", "direct"] = "direct"
    available: dict[str, bool] = Field(default_factory=dict)
    models: dict[str, list[str]] = Field(default_factory=dict)
    service_status: Literal[
        "ready", "sign_in_required", "not_configured", "unavailable"
    ] = "ready"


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
    if settings.inference_mode == "managed":
        result = CredentialStatusResponse(configured={}, mode="managed")
        token = online_token(current_user.actor)
        endpoint = settings.inference_gateway_url
        if not endpoint:
            result.service_status = "not_configured"
        elif not token:
            result.service_status = "sign_in_required"
        else:
            try:
                url = httpx.URL(endpoint)
                if url.scheme != "https" or url.userinfo or url.query or url.fragment:
                    raise ValueError("Invalid gateway URL")
                async with httpx.AsyncClient(
                    timeout=10, follow_redirects=False
                ) as client:
                    response = await client.get(
                        endpoint.rstrip("/") + "/v1/models",
                        headers={"Authorization": f"Bearer {token}"},
                    )
                response.raise_for_status()
                result.models = response.json()["models"]
                if not isinstance(result.models, dict) or any(
                    not isinstance(models, list)
                    or not all(isinstance(m, str) for m in models)
                    for models in result.models.values()
                ):
                    raise ValueError("Invalid gateway catalog")
                result.available = {
                    provider: bool(models) for provider, models in result.models.items()
                }
                if not any(result.available.values()):
                    result.service_status = "not_configured"
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                result.models, result.available = {}, {}
                result.service_status = "unavailable"
        return result
    try:
        configured = await credential_status(current_user.actor)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return CredentialStatusResponse(configured=configured, available=configured)


@router.put("/{provider}", response_model=CredentialStatusResponse)
async def put_provider_credential(
    provider: str,
    payload: StoreCredentialRequest,
    current_user: AuthenticatedUser,
) -> CredentialStatusResponse:
    if settings.inference_mode == "managed":
        raise HTTPException(
            status_code=409, detail="AI credentials are managed by Vestry"
        )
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
    return CredentialStatusResponse(configured=configured, available=configured)


@router.delete("/{provider}", status_code=204)
async def delete_provider_credential(
    provider: str,
    current_user: AuthenticatedUser,
) -> Response:
    normalized = _provider_or_404(provider)
    await clear_credential(current_user.actor, normalized)
    return Response(status_code=204)


__all__ = ["USER_MANAGED_PROVIDERS", "router"]
