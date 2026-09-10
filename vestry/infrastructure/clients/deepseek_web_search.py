"""DeepSeek's official server-side web-search transport.

DeepSeek's Responses API exposes search activity, but does not return the
underlying result records.  The official DeepSeek harness uses the Anthropic-
compatible Messages endpoint for that contract and reads
``web_search_tool_result`` blocks.  This client deliberately implements only
that structured boundary; prose is never scraped into synthetic citations.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlparse

import httpx

from vestry.config import settings
from vestry.infrastructure.ai_usage import record_ai_usage, resolve_ai_usage_context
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
    """Project official result blocks into Vestry's provider-neutral shape."""

    content = payload.get("content")
    if not isinstance(content, Sequence) or isinstance(content, str | bytes):
        raise DeepSeekWebSearchError("DeepSeek web search returned no content blocks")

    result_blocks: list[Mapping[str, Any]] = []
    snippets_by_url: dict[str, list[str]] = {}
    answer_parts: list[str] = []
    for block in content:
        if not isinstance(block, Mapping):
            continue
        block_type = block.get("type")
        if block_type == "web_search_tool_result":
            results = block.get("content")
            if isinstance(results, Sequence) and not isinstance(results, str | bytes):
                result_blocks.extend(
                    item
                    for item in results
                    if isinstance(item, Mapping)
                    and item.get("type") == "web_search_result"
                )
        elif block_type == "text":
            if text := _text(block.get("text")):
                answer_parts.append(text)
            citations = block.get("citations")
            if isinstance(citations, Sequence) and not isinstance(
                citations, str | bytes
            ):
                for citation in citations:
                    if not isinstance(citation, Mapping):
                        continue
                    url = _text(citation.get("url"))
                    cited_text = _text(citation.get("cited_text"))
                    if url and cited_text:
                        snippets = snippets_by_url.setdefault(url, [])
                        if cited_text not in snippets:
                            snippets.append(cited_text)

    if not result_blocks:
        raise DeepSeekWebSearchError(
            "DeepSeek web search returned no web_search_tool_result records"
        )

    sources: list[dict[str, str | None]] = []
    seen_urls: set[str] = set()
    for item in result_blocks:
        url = _text(item.get("url"))
        title = _text(item.get("title"))
        if not url or not title or url in seen_urls:
            continue
        seen_urls.add(url)
        sources.append(
            {
                "title": title,
                "url": url,
                "published_at": _text(item.get("page_age")),
                "source": _source_name(url),
                "snippet": "\n\n".join(snippets_by_url.get(url, ())) or None,
            }
        )

    if not sources:
        raise DeepSeekWebSearchError(
            "DeepSeek web search result records contained no usable sources"
        )

    return {
        "content": "\n\n".join(answer_parts) or None,
        "sources": sources[:max_results],
        "truncated": len(sources) > max_results,
    }


class DeepSeekWebSearchClient:
    """Execute web search through DeepSeek's official structured tool path."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        endpoint: str = "https://api.deepseek.com/anthropic/v1/messages",
        model: str | None = None,
        timeout: float = 120.0,
        max_uses: int = 5,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self._explicit_api_key = api_key
        self._endpoint = endpoint
        self._model = model or settings.deepseek_model
        self._timeout = timeout
        self._max_uses = max_uses
        self._http = http

    def _credential(self) -> MeteredProviderCredential:
        credential = resolve_metered_provider_credential(
            "deepseek",
            explicit=self._explicit_api_key,
            deployment_fallback=settings.deepseek_api_key,
            provider_account_id=settings.deepseek_provider_account_id,
        )
        if credential is None:
            raise DeepSeekWebSearchError("DeepSeek API is not configured")
        return credential

    async def search(self, query: str, *, max_results: int = 10) -> dict[str, Any]:
        normalized_query = query.strip()
        if not normalized_query:
            raise ValueError("web search query must not be blank")
        if not 1 <= max_results <= 20:
            raise ValueError("max_results must be between 1 and 20")

        credential = self._credential()
        usage_context = resolve_ai_usage_context(None)
        attempt = await start_provider_usage_attempt(
            provider="deepseek",
            provider_account_id=credential.provider_account_id,
            model=self._model,
            usage_kind="inference",
            input_type=None,
            user_id=usage_context.user_id,
            scenario=usage_context.scenario or "other",
            run_id=usage_context.run_id,
            session_id=usage_context.session_id,
        )
        started_at = time.perf_counter()
        provider_request_id = attempt.fallback_provider_request_id
        body = {
            "model": self._model,
            "max_tokens": 2_000,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "Perform a web search for the query: "
                                f"{normalized_query}"
                            ),
                        }
                    ],
                }
            ],
            "tools": [
                {
                    "type": "web_search_20250305",
                    "name": "web_search",
                    "max_uses": self._max_uses,
                }
            ],
        }
        headers = {
            "x-api-key": credential.api_key,
            "Authorization": f"Bearer {credential.api_key}",
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        owns_http = self._http is None
        http = self._http or httpx.AsyncClient(
            timeout=httpx.Timeout(self._timeout, connect=30.0),
            follow_redirects=False,
        )
        try:
            response = await http.post(self._endpoint, headers=headers, json=body)
            provider_request_id = (
                _text(response.headers.get("request-id"))
                or _text(response.headers.get("x-request-id"))
                or provider_request_id
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, Mapping):
                raise DeepSeekWebSearchError(
                    "DeepSeek web search returned a non-object response"
                )
            result = parse_deepseek_web_search_response(
                payload,
                max_results=max_results,
            )
            raw_usage = payload.get("usage")
            usage = dict(raw_usage) if isinstance(raw_usage, Mapping) else {}
            if "cache_read_input_tokens" in usage:
                usage["cached_input_tokens"] = usage["cache_read_input_tokens"]
            await record_ai_usage(
                provider="deepseek",
                model=self._model,
                usage=usage,
                duration_ms=int((time.perf_counter() - started_at) * 1000),
                provider_request_id=provider_request_id,
                provider_account_id=credential.provider_account_id,
                provider_attempt=attempt,
                strict_credit_receipt=True,
            )
            return {"query": normalized_query, **result}
        except BaseException as exc:
            await mark_provider_usage_attempt_uncertain(
                attempt,
                error_code=exc.__class__.__name__,
                error_message=str(exc),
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
