"""DeepSeek Search / Fetch APIs with canonical evidence and request accounting."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

import httpx

from vestry.config import settings
from vestry.infrastructure.ai_usage import record_ai_usage, resolve_ai_usage_context
from vestry.infrastructure.clients.inference_transport import (
    inference_http_client,
    inference_unavailable_error,
)
from vestry.infrastructure.credit_costs import (
    mark_provider_usage_attempt_uncertain,
    start_provider_usage_attempt,
)
from vestry.runtime.provider_credentials import (
    MeteredProviderCredential,
    resolve_metered_provider_credential,
)


class DeepSeekWebSearchError(RuntimeError):
    """The provider did not satisfy the structured web-search contract."""

    retryable = False


def _text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    return normalized or None


def _source_name(url: str) -> str | None:
    hostname = urlparse(url).hostname
    if not hostname:
        return None
    return hostname.removeprefix("www.")


def parse_deepseek_web_search_response(
    payload: Mapping[str, Any],
    *,
    max_results: int,
) -> dict[str, Any]:
    """Normalize Search API records without synthesizing provider citations."""
    results = payload.get("results")
    if not isinstance(results, list):
        raise DeepSeekWebSearchError("DeepSeek search returned no results array")
    sources = []
    seen = set()
    skipped = False
    for item in results:
        if not isinstance(item, Mapping):
            skipped = True
            continue
        url, title = _text(item.get("url")), _text(item.get("title"))
        try:
            parsed_url = urlparse(url or "")
            valid_url = (
                parsed_url.scheme in {"http", "https"}
                and parsed_url.hostname
                and not parsed_url.username
                and not parsed_url.password
            )
        except ValueError:
            valid_url = False
        if not valid_url:
            skipped = True
            continue
        if url in seen:
            continue
        seen.add(url)
        sources.append(
            {
                "title": title or url,
                "url": url,
                "published_at": _text(item.get("date")),
                "source": _text(item.get("site_name")) or _source_name(url),
                "snippet": _text(item.get("snippet")),
                "summary": _text(item.get("summary")),
                "content": (_text(item.get("content")) or "")[:60_000] or None,
                "content_truncated": len(_text(item.get("content")) or "") > 60_000,
            }
        )
    if results and not sources:
        raise DeepSeekWebSearchError("DeepSeek search returned no usable source URLs")
    return {
        "sources": sources[:max_results],
        "truncated": skipped
        or len(sources) > max_results
        or any(source["content_truncated"] for source in sources[:max_results]),
    }


class DeepSeekWebSearchClient:
    """Execute web search through DeepSeek's official structured tool path."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        endpoint: str = "https://api.deepseek.com/v1/tools/search",
        fetch_endpoint: str = "https://api.deepseek.com/v1/tools/fetch",
        timeout: float = 120.0,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self._explicit_api_key = api_key
        self._endpoint = endpoint
        self._fetch_endpoint = fetch_endpoint
        self._timeout = timeout
        self._http = http

    def _credential(self) -> MeteredProviderCredential:
        credential = resolve_metered_provider_credential(
            "deepseek",
            explicit=self._explicit_api_key,
            deployment_fallback=settings.deepseek_api_key,
            provider_account_id=settings.deepseek_provider_account_id,
        )
        if credential is None:
            raise inference_unavailable_error(
                DeepSeekWebSearchError("DeepSeek API is not configured")
            )
        return credential

    async def search(self, query: str, *, max_results: int = 10) -> dict[str, Any]:
        normalized_query = query.strip()
        if not 1 <= len(normalized_query) <= 128:
            raise ValueError("web search query must contain 1 to 128 characters")
        if not 1 <= max_results <= 50:
            raise ValueError("max_results must be between 1 and 50")
        payload = await self._request(
            self._endpoint,
            "deepseek-web-search",
            {"query": normalized_query, "count": max_results, "need_content": True},
        )
        return {
            "query": normalized_query,
            **payload,
        }

    async def fetch(self, url: str) -> dict[str, Any]:
        from vestry.infrastructure.clients.web_fetch import _public_addresses, _url

        original = _url(url)
        await _public_addresses(original)
        payload = await self._request(
            self._fetch_endpoint,
            "deepseek-web-fetch",
            {"url": str(original)},
        )
        content = payload["content"]
        if not content.strip():
            raise DeepSeekWebSearchError(
                "The retrieval service returned no readable page text."
            )
        truncated = len(content) > 60_000
        return {
            "sources": [
                {
                    "url": str(original),
                    "title": _text(payload.get("title")) or original.host,
                    "content": content[:60_000],
                    "content_truncated": truncated,
                    "fetched_at": datetime.now(UTC).isoformat(),
                }
            ],
            "truncated": truncated,
        }

    async def _request(
        self,
        endpoint: str,
        model: str,
        body: dict[str, Any],
    ) -> Mapping[str, Any]:
        credential = self._credential()
        usage_context = resolve_ai_usage_context(None)
        attempt = await start_provider_usage_attempt(
            provider="deepseek",
            provider_account_id=credential.provider_account_id,
            model=model,
            usage_kind="inference",
            input_type=None,
            user_id=usage_context.user_id,
            scenario=usage_context.scenario or "other",
            run_id=usage_context.run_id,
            session_id=usage_context.session_id,
        )
        started_at = time.perf_counter()
        provider_request_id = attempt.fallback_provider_request_id
        headers = {"Authorization": f"Bearer {credential.api_key}"}
        owns_http = self._http is None
        http = self._http or inference_http_client(
            "deepseek",
            timeout=httpx.Timeout(self._timeout, connect=30.0),
            follow_redirects=False,
        )
        try:
            async with http.stream(
                "POST",
                endpoint,
                headers=headers,
                json=body,
                timeout=30.0 if model == "deepseek-web-fetch" else self._timeout,
            ) as response:
                provider_request_id = (
                    _text(response.headers.get("request-id"))
                    or _text(response.headers.get("x-request-id"))
                    or provider_request_id
                )
                response.raise_for_status()
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > 12_000_000:
                        raise DeepSeekWebSearchError("DeepSeek web response too large")
                try:
                    payload = json.loads(raw)
                except ValueError as exc:
                    raise DeepSeekWebSearchError(
                        "The retrieval service returned invalid JSON."
                    ) from exc
            if not isinstance(payload, Mapping):
                raise DeepSeekWebSearchError(
                    "DeepSeek web search returned a non-object response"
                )
            # Direct tools have no token usage. Successful non-empty results
            # are billed by request; malformed successes remain uncertain.
            if model == "deepseek-web-search":
                billable = bool(payload.get("results"))
                payload = parse_deepseek_web_search_response(
                    payload, max_results=body["count"]
                )
            else:
                if not isinstance(payload.get("content"), str):
                    raise DeepSeekWebSearchError("Invalid DeepSeek fetch content")
                billable = bool(payload["content"].strip())
            usage = {"billable_requests": int(billable)}
            await record_ai_usage(
                provider="deepseek",
                model=model,
                usage=usage,
                duration_ms=int((time.perf_counter() - started_at) * 1000),
                provider_request_id=provider_request_id,
                provider_account_id=credential.provider_account_id,
                provider_attempt=attempt,
                strict_credit_receipt=True,
            )
            return payload
        except BaseException as exc:
            await mark_provider_usage_attempt_uncertain(
                attempt,
                error_code=exc.__class__.__name__,
                error_message="DeepSeek web request failed",
                provider_request_id=provider_request_id,
            )
            raise
        finally:
            if owns_http:
                await http.aclose()


__all__ = [
    "DeepSeekWebSearchClient",
    "DeepSeekWebSearchError",
    "parse_deepseek_web_search_response",
]
