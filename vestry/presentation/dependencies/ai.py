"""Request-scoped identity/configuration and HTTP lifecycle for shared AI calls."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from vestry.infrastructure.ai_usage import ai_usage_scope
from vestry.infrastructure.clients.deepseek_responses import DeepSeekHTTPError
from vestry.logging import get_logger
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.runtime.model_routing import load_user_model_preferences, preferences_scope
from vestry.runtime.model_routing.preferences import UserModelPreferences
from vestry.runtime.provider_credentials import (
    load_actor_provider_credentials,
    provider_credentials_scope,
)

AI_REQUEST_TIMEOUT_SECONDS = 90
logger = get_logger(__name__)


@dataclass(frozen=True)
class AIRequestRuntime:
    actor: str
    preferences: UserModelPreferences | None = None
    credentials: dict[str, str] | None = None

    @contextmanager
    def scope(self, scenario: str):
        credential_scope = (
            provider_credentials_scope(self.credentials)
            if self.credentials is not None
            else nullcontext()
        )
        with (
            preferences_scope(self.preferences),
            credential_scope,
            ai_usage_scope(user_id=self.actor, scenario=scenario),
        ):
            yield


async def get_ai_request_runtime(
    user: Annotated[CurrentUser, Depends(get_current_user)],
) -> AIRequestRuntime:
    from vestry.presentation.dependencies.providers import get_memory_service

    preferences = await load_user_model_preferences(
        get_memory_service(), actor=user.actor
    )
    credentials = await load_actor_provider_credentials(user.actor)
    return AIRequestRuntime(user.actor, preferences, credentials)


class AIRequestRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                async with asyncio.timeout(AI_REQUEST_TIMEOUT_SECONDS):
                    return await handler(request)
            except RequestValidationError as exc:
                # Do not echo rejected screenshots, credentials or prompts.
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "invalid_request",
                        "fields": [
                            {"loc": error["loc"], "type": error["type"]}
                            for error in exc.errors()
                        ],
                    },
                ) from exc
            except HTTPException:
                raise
            except (TimeoutError, httpx.TimeoutException) as exc:
                raise HTTPException(
                    status_code=504,
                    detail={"code": "ai_timeout", "message": "AI request timed out."},
                ) from exc
            except DeepSeekHTTPError as exc:
                status = 429 if exc.status_code == 429 else 502
                headers = (
                    {"Retry-After": str(max(1, int(exc.retry_after_seconds)))}
                    if exc.retry_after_seconds
                    else None
                )
                raise HTTPException(
                    status_code=status,
                    detail={
                        "code": "provider_unavailable",
                        "message": "The AI provider could not complete this request.",
                    },
                    headers=headers,
                ) from exc
            except RuntimeError as exc:
                message = str(exc).lower()
                if (
                    "not configured" in message
                    or "api_key" in message
                    or "is disabled" in message
                ):
                    raise HTTPException(
                        status_code=503,
                        detail={
                            "code": "provider_not_configured",
                            "message": "Configure the selected AI provider credential.",
                        },
                    ) from exc
                logger.error("ai_request_failed", error_type=type(exc).__name__)
                raise HTTPException(
                    status_code=502,
                    detail={"code": "ai_failed", "message": "AI request failed."},
                ) from exc
            except Exception as exc:
                logger.error("ai_request_failed", error_type=type(exc).__name__)
                raise HTTPException(
                    status_code=502,
                    detail={"code": "ai_failed", "message": "AI request failed."},
                ) from exc

        return handle
