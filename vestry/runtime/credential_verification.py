"""Bounded provider checks before a user-supplied credential replaces a saved key.

Model-list checks establish authentication, not balance or inference access.
GLM and Voyage use tiny inference probes; see docs/architecture/api-key-verification.md.
Never expose upstream bodies, exception strings, or the submitted secret.
"""

from __future__ import annotations

import asyncio
import ssl
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from vestry.config import settings
from vestry.infrastructure.ai_pricing import estimate_voyage_embedding_cost_usd_ticks
from vestry.infrastructure.ai_usage import record_ai_usage
from vestry.infrastructure.credit_costs import (
    ProviderUsageAttempt,
    mark_provider_usage_attempt_uncertain,
    start_provider_usage_attempt,
)
from vestry.runtime.provider_credentials import normalize_user_managed_provider


class CredentialVerificationError(Exception):
    def __init__(self, code: str, *, retryable: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


@dataclass(frozen=True)
class Probe:
    url: str
    body: dict[str, Any] | None = None


def _probe(provider: str) -> Probe:
    if provider == "typesafe":
        return Probe("https://api.typesafe.ai/v1/models")
    if provider == "glm":
        return Probe(
            f"{settings.glm_base_url.rstrip('/')}/chat/completions",
            {
                "model": settings.glm_model,
                "messages": [{"role": "user", "content": "Hi"}],
                "max_tokens": 1,
                "thinking": {"type": "disabled"},
                "stream": False,
            },
        )
    if provider == "voyage":
        return Probe(
            "https://api.voyageai.com/v1/embeddings",
            {"model": settings.voyage_model, "input": ["Hi"], "input_type": "query"},
        )
    if provider == "gemini":
        base = (
            settings.gemini_base_url
            or "https://generativelanguage.googleapis.com/v1beta"
        )
        return Probe(f"{base.rstrip('/')}/models")
    bases = {
        "xai": settings.grok_base_url,
        "deepseek": settings.deepseek_base_url,
        "qwen": settings.qwen_base_url,
    }
    return Probe(f"{bases[provider].rstrip('/')}/models")


def _client(provider: str) -> httpx.AsyncClient:
    verify: bool | ssl.SSLContext = True
    if provider == "qwen":
        ca_bundle = (settings.qwen_tls_ca_bundle or "").strip()
        verify = (
            ssl.create_default_context(cafile=str(Path(ca_bundle).expanduser()))
            if ca_bundle
            else settings.qwen_verify_ssl
        )
    return httpx.AsyncClient(
        timeout=httpx.Timeout(12.0, connect=5.0),
        verify=verify,
        follow_redirects=False,
    )


def _error(provider: str, status: int, payload: Any) -> CredentialVerificationError:
    error = payload.get("error", {}) if isinstance(payload, dict) else {}
    error = error if isinstance(error, dict) else {}
    code = str(error.get("code", ""))
    # Google can return HTTP 400 for an invalid key. Do not parse human messages.
    details = error.get("details")
    invalid_google_key = (
        provider == "gemini"
        and isinstance(details, list)
        and any(
            isinstance(item, dict)
            and item.get("reason") in {"API_KEY_INVALID", "API_KEY_EXPIRED"}
            for item in details
        )
    )
    if status == 401 or invalid_google_key:
        return CredentialVerificationError("invalid_key")
    if status == 402 or (provider == "glm" and code in {"1113", "1309", "1314"}):
        return CredentialVerificationError("insufficient_credit")
    if status == 403 or (provider == "glm" and code in {"1220", "1311", "1315"}):
        return CredentialVerificationError("access_denied")
    if provider == "glm" and code in {
        "1308",
        "1310",
        "1316",
        "1317",
        "1318",
        "1319",
        "1320",
        "1321",
    }:
        return CredentialVerificationError("quota_exceeded", retryable=True)
    if status == 429:
        return CredentialVerificationError("rate_limited", retryable=True)
    if status >= 500:
        return CredentialVerificationError("provider_unavailable", retryable=True)
    return CredentialVerificationError("verification_unavailable", retryable=True)


def _valid_response(provider: str, payload: Any) -> bool:
    if not isinstance(payload, dict) or "error" in payload:
        return False
    if provider not in {"glm", "voyage"}:
        rows = payload.get("models" if provider in {"gemini", "typesafe"} else "data")
        key = "name" if provider in {"gemini", "typesafe"} else "id"
        return (
            isinstance(rows, list)
            and bool(rows)
            and all(
                isinstance(row, dict)
                and isinstance(row.get(key), str)
                and bool(row[key])
                for row in rows
            )
        )
    if provider == "glm":
        choices = payload.get("choices")
        return (
            isinstance(choices, list)
            and bool(choices)
            and all(
                isinstance(choice, dict)
                and isinstance(choice.get("message"), dict)
                and choice.get("finish_reason") in {"stop", "length"}
                for choice in choices
            )
        )
    rows = payload.get("data")
    return (
        isinstance(rows, list)
        and len(rows) == 1
        and isinstance(rows[0], dict)
        and (isinstance(rows[0].get("embedding"), list) and bool(rows[0]["embedding"]))
    )


async def _start_probe_usage(
    provider: str, probe: Probe, owner_user_id: str
) -> ProviderUsageAttempt | None:
    if probe.body is None:
        return None
    return await start_provider_usage_attempt(
        provider=provider,
        provider_account_id=(
            settings.voyage_provider_account_id
            if provider == "voyage"
            else settings.glm_provider_account_id
        ),
        model=probe.body["model"],
        usage_kind="embedding" if provider == "voyage" else "inference",
        input_type="query" if provider == "voyage" else None,
        user_id=owner_user_id,
        scenario="other",
        run_id=None,
        session_id=None,
    )


async def _record_probe_usage(
    attempt: ProviderUsageAttempt, payload: dict[str, Any], duration_ms: int
) -> None:
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        raise CredentialVerificationError("verification_unavailable", retryable=True)
    cost = None
    if attempt.provider == "voyage":
        tokens = usage.get("total_tokens")
        if not isinstance(tokens, int) or tokens < 0:
            raise CredentialVerificationError(
                "verification_unavailable", retryable=True
            )
        usage = {"input_tokens": tokens, "total_tokens": tokens}
        cost = estimate_voyage_embedding_cost_usd_ticks(
            model=attempt.model, total_tokens=tokens
        )
    elif not all(
        isinstance(usage.get(name), int) and usage[name] >= 0
        for name in ("prompt_tokens", "completion_tokens")
    ):
        raise CredentialVerificationError("verification_unavailable", retryable=True)
    request_id = payload.get("id")
    await record_ai_usage(
        provider=attempt.provider,
        model=attempt.model,
        usage=usage,
        metadata={"user_id": attempt.user_id, "usage_scenario": "other"},
        duration_ms=duration_ms,
        cost_usd_ticks=cost,
        provider_request_id=(
            request_id
            if isinstance(request_id, str) and request_id
            else attempt.fallback_provider_request_id
        ),
        provider_account_id=attempt.provider_account_id,
        provider_occurred_at=attempt.request_started_at,
        provider_attempt=attempt,
        usage_kind=attempt.usage_kind,
        input_type=attempt.input_type,
        strict_credit_receipt=True,
    )


async def verify_provider_credential(
    provider: str, secret: str, *, owner_user_id: str
) -> None:
    """One request, no automatic retries or redirects, 15-second network deadline."""
    provider = normalize_user_managed_provider(provider)
    key = secret.strip()
    if (
        not key
        or not key.isascii()
        or any(ord(char) < 33 or ord(char) == 127 for char in key)
    ):
        raise CredentialVerificationError("invalid_key_format")
    probe = _probe(provider)
    headers = (
        {"x-goog-api-key": key}
        if provider == "gemini"
        else {"Authorization": f"Bearer {key}"}
    )
    attempt = None
    settled = False
    started_at = time.perf_counter()
    try:
        attempt = await _start_probe_usage(provider, probe, owner_user_id)
        async with asyncio.timeout(15), _client(provider) as client:
            response = await client.request(
                "POST" if probe.body is not None else "GET",
                probe.url,
                headers=headers,
                **({"json": probe.body} if probe.body is not None else {}),
            )
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if not response.is_success:
            raise _error(provider, response.status_code, payload)
        if not _valid_response(provider, payload):
            raise CredentialVerificationError(
                "verification_unavailable", retryable=True
            )
        if attempt is not None:
            await _record_probe_usage(
                attempt, payload, int((time.perf_counter() - started_at) * 1000)
            )
            settled = True
    except (TimeoutError, httpx.TimeoutException):
        raise CredentialVerificationError(
            "verification_timeout", retryable=True
        ) from None
    except httpx.RequestError:
        raise CredentialVerificationError("network_error", retryable=True) from None
    except (OSError, ValueError):
        # Includes invalid private CA configuration; never report this as a bad key.
        raise CredentialVerificationError(
            "verification_unavailable", retryable=True
        ) from None
    finally:
        if attempt is not None and not settled:
            await mark_provider_usage_attempt_uncertain(
                attempt,
                error_code="credential_verification_incomplete",
                error_message="Credential verification has no settled usage receipt.",
            )
