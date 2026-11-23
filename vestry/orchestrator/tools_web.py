"""Provider-neutral web discovery and page reads with canonical source evidence."""

from __future__ import annotations

import asyncio
import socket
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field

from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.infrastructure.clients.deepseek_web_search import DeepSeekWebSearchError
from vestry.infrastructure.clients.web_fetch import WebFetchError
from vestry.orchestrator.tool_contract import (
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolEvidenceSpec,
    ToolResultSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_outcome import ToolOutcome
from vestry.runtime.online_session import OnlineSessionRequired

WEB_SEARCH_TOOL_NAME = "web_search"


class WebSearchSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    url: str = Field(min_length=1)
    published_at: str | None = None
    fetched_at: str | None = None
    source: str | None = None
    snippet: str | None = None
    summary: str | None = None
    content: str | None = None
    content_truncated: bool = False


class WebSearchResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(default=None, min_length=1)
    sources: list[WebSearchSource]
    truncated: bool = False


class WebSearchClient(Protocol):
    async def search(self, query: str, *, max_results: int = 10) -> dict[str, Any]: ...

    async def fetch(self, url: str) -> dict[str, Any]: ...


def _validate_web_search_result(value: object) -> dict[str, Any]:
    return WebSearchResult.model_validate(value).model_dump(mode="json")


def _web_search_evidence(payload: dict[str, Any]) -> list[EvidenceObservation]:
    query = str(payload.get("query") or "").strip()
    observations: list[EvidenceObservation] = []
    for index, raw_source in enumerate(payload["sources"]):
        title = raw_source["title"]
        url = raw_source["url"]
        locator_field = next(
            (key for key in ("content", "summary", "snippet") if raw_source.get(key)),
            "title",
        )
        observations.append(
            EvidenceObservation(
                source="web",
                kind="observation",
                label=title,
                display_value=raw_source[locator_field],
                locator=f"sources.{index}.{locator_field}",
                url=url,
                scope=query or None,
                confidence=1.0,
                metadata={
                    "source_title": title,
                    "fetched_at": raw_source.get("fetched_at"),
                    "publisher": raw_source.get("source"),
                    "published_at": raw_source.get("published_at"),
                    "truncated": raw_source.get("content_truncated", False),
                    "trust": "external_untrusted",
                },
            )
        )
    return observations


def _web_failure(exc: Exception, code: str, reason: str) -> ToolOutcome:
    return ToolOutcome.handler_failed(
        tool_name=WEB_SEARCH_TOOL_NAME,
        error_type=type(exc).__name__,
        error_code=code,
        summary=reason,
        diagnostic_exception=exc,
    )


def make_web_search_tool_def(client: WebSearchClient) -> ToolDef:
    async def handler(arguments: dict[str, Any]) -> dict[str, Any] | ToolOutcome:
        try:
            if "url" in arguments:
                async with asyncio.timeout(35):
                    return await client.fetch(arguments["url"])
            return await client.search(arguments["query"])
        except WebFetchError as exc:
            return _web_failure(
                exc,
                str(exc).lower(),
                "Choose a public HTTP(S) page without embedded credentials.",
            )
        except socket.gaierror as exc:
            return _web_failure(
                exc, "web_dns_failed", "The page hostname could not be resolved."
            )
        except (TimeoutError, httpx.TimeoutException) as exc:
            return _web_failure(exc, "web_timeout", "The web request timed out.")
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status == 429:
                return _web_failure(
                    exc, "web_rate_limited", "The retrieval service is rate-limited."
                )
            if status in {401, 402, 403}:
                return _web_failure(
                    exc, "web_service_access", "The retrieval service denied access."
                )
            return _web_failure(
                exc,
                "web_service_error",
                "The retrieval service could not fulfill the request.",
            )
        except httpx.RequestError as exc:
            return _web_failure(
                exc,
                "web_connection_failed",
                "Could not connect to the retrieval service.",
            )
        except OnlineSessionRequired as exc:
            return _web_failure(exc, "online_session_required", str(exc))
        except DeepSeekWebSearchError as exc:
            return _web_failure(exc, "web_retrieval_error", str(exc))

    return ToolDef(
        name=WEB_SEARCH_TOOL_NAME,
        input_schema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 128,
                    "description": (
                        "One web query; supports site:, lang:, "
                        "after: and before: filters."
                    ),
                },
                "url": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 8192,
                    "description": "Exact public HTTP(S) page to open.",
                },
            },
            "oneOf": [{"required": ["query"]}, {"required": ["url"]}],
            "additionalProperties": False,
        },
        handler=handler,
        description_builder=(
            "Supply either query to find sources with available text, or url to "
            "open one public page. Use the returned evidence directly when it "
            "supports the answer. Open a page for a supplied link or a specific "
            "fact missing from the search results."
        ),
        semantics=ToolSemanticsSpec(
            is_open_world=lambda _request: True,
            deadline_seconds=120.0,
        ),
        results=ToolResultSpec(
            output_schema=WebSearchResult.model_json_schema(),
            validate_output=_validate_web_search_result,
            never_persist=True,
            model_view="evidence_only",
        ),
        display=ToolDisplaySpec(
            user_facing_name="Web Search",
            group="web",
            capability_kind="search",
            collapse_kind="search",
            result_kind="table",
        ),
        evidence=ToolEvidenceSpec(
            extractors=(_web_search_evidence,),
            source_override="web",
            default_summary="Searching the web",
            requires_evidence=True,
            is_empty_result=lambda payload: not bool(payload.get("sources")),
        ),
        catalog=ToolCatalogSpec(
            namespace="web",
            contract_version="5",
            permission_class="read",
        ),
    )
