"""Native OpenAI Responses transport with durable, actor-bound continuation.

API keys and ChatGPT OAuth use the public API with separate request policies.
The SDK owns SSE framing. Vestry owns retries, tool execution and publication.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import time
from collections.abc import AsyncGenerator, Iterable, Mapping
from contextlib import aclosing, asynccontextmanager, suppress
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any, Literal

import httpx
from openai import APIConnectionError, APIError, APIStatusError, AsyncOpenAI
from websockets.exceptions import ConnectionClosed, InvalidStatus

from vestry.config import settings
from vestry.infrastructure.ai_usage import normalized_usage_dict, record_ai_usage
from vestry.infrastructure.clients.inference_transport import (
    check_managed_response,
    inference_http_client,
    inference_unavailable_error,
    managed_identity,
    managed_inference,
    route_request,
)
from vestry.infrastructure.clients.provider_retry import ProviderRetryPolicy
from vestry.infrastructure.clients.responses_summary import ResponsesSummaryStream
from vestry.infrastructure.clients.responses_types import (
    native_message_phase,
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningUpdate,
    ResponseStreamEvent,
    ResponseToolCall,
    response_web_search_activity_from_item,
)
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.logging import get_logger
from vestry.runtime import chatgpt_auth
from vestry.runtime.json_types import copy_json_value
from vestry.runtime.provider_credentials import resolve_provider_api_key
from vestry.runtime.run_latency import run_id_from_metadata, run_latency_registry

logger = get_logger(__name__)


class OpenAIResponseError(RuntimeError):
    def __init__(
        self,
        code: str,
        *,
        provider: str = "openai",
        status_code: int | None = None,
        request_id: str | None = None,
        retryable: bool = False,
        retry_after_seconds: float | None = None,
    ) -> None:
        message = f"{provider}: {code}"
        if code in {
            "subscription_sharing_usage_limit_exceeded",
            "subscription_sharing_usage_unavailable",
        }:
            message += (
                ". Your ChatGPT plan usage is unavailable or has reached its limit. "
                "Review your plan and this app's limit at https://chatgpt.com/settings/usage"
            )
        super().__init__(message)
        self.code = code
        if managed_inference() and provider == "chatgpt":
            provider = "openai"
        self.provider = provider
        self.status_code = status_code
        self.request_id = request_id
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds


_NONRETRYABLE = {
    "unsupported_country_region_territory",
    "account_not_enabled",
    "model_not_enabled",
    "operation_not_enabled",
    "insufficient_quota",
    "billing_hard_limit_reached",
    "invalid_api_key",
    "invalid_request_error",
    "invalid_prompt",
    "data_residency_mismatch",
    "bio_policy",
    "misalignment_policy_violation",
    "invalid_image",
    "invalid_image_format",
    "invalid_base64_image",
    "invalid_image_url",
    "image_too_large",
    "image_too_small",
    "image_parse_error",
    "image_content_policy_violation",
    "invalid_image_mode",
    "image_file_too_large",
    "unsupported_image_media_type",
    "empty_image_file",
    "image_file_not_found",
    "context_length_exceeded",
    "model_not_found",
    "permission_denied",
    "subscription_sharing_usage_limit_exceeded",
    "subscription_sharing_usage_unavailable",
}
_TRANSIENT = {
    "rate_limit_exceeded",
    "request_limit_reached",
    "slow_down",
    "server_error",
    "server_is_overloaded",
    "vector_store_timeout",
    "failed_to_download_image",
}


def _error(
    payload: Any,
    *,
    provider: str,
    status: int | None = None,
    headers: Mapping[str, str] | None = None,
) -> OpenAIResponseError:
    detail = payload.get("error", payload) if isinstance(payload, Mapping) else payload
    code = (
        detail
        if isinstance(detail, str)
        else (
            detail.get("code") or detail.get("type")
            if isinstance(detail, Mapping)
            else None
        )
    )
    # Upstream error messages may contain prompts, URLs or credentials. Expose
    # only documented codes; keep request IDs for provider support correlation.
    code = (
        code
        if isinstance(code, str) and code in _NONRETRYABLE | _TRANSIENT
        else f"provider_error_{status or 'stream'}"
    )
    headers = headers or {}
    retry_after = None
    value = headers.get("retry-after")
    if value:
        try:
            retry_after = max(0, float(value))
        except ValueError:
            with suppress(ValueError, TypeError, OverflowError):
                retry_after = max(
                    0, parsedate_to_datetime(value).timestamp() - time.time()
                )
    return OpenAIResponseError(
        code,
        provider=provider,
        status_code=status,
        request_id=headers.get("x-request-id"),
        retry_after_seconds=retry_after,
        retryable=code not in _NONRETRYABLE
        and (code in _TRANSIENT or status in {408, 409, 429, 500, 502, 503, 504}),
    )


def _items(value: Any) -> list[dict[str, Any]]:
    value = copy_json_value(value)
    if isinstance(value, str):
        return [{"role": "user", "content": value}]
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError("Responses input must be text or an array of items")
    return value


def _text(item: Mapping[str, Any]) -> str:
    return "".join(
        part.get("text", "")
        if part.get("type") == "output_text"
        else part.get("refusal", "")
        for part in item.get("content", [])
        if isinstance(part, dict)
    )


def _tool_call(
    item: Mapping[str, Any], index: int, *, provider: str
) -> ResponseToolCall:
    name, call_id, arguments = (
        item.get("name"),
        item.get("call_id"),
        item.get("arguments"),
    )
    if (
        not isinstance(name, str)
        or not name
        or not isinstance(call_id, str)
        or not call_id
        or not isinstance(arguments, str)
        or item.get("namespace") not in (None, "vestry")
    ):
        raise OpenAIResponseError("invalid_tool_call", provider=provider)
    # Schema, advertised capability, approval and execution belong to the loop.
    return ResponseToolCall(call_id, name, arguments, item.get("id"), index)


_MAX_RESPONSE_BYTES = 32 * 1024 * 1024


@dataclass
class OpenAIResponsesTransport:
    """A chat owns one socket and its last completed response prefix."""

    connection: Any = None
    credential_key: tuple[str, str, str] | None = None
    last_request: dict[str, Any] | None = None
    response_id: str | None = None
    output: list[dict[str, Any]] | None = None
    http_only: bool = False

    async def close(self) -> None:
        connection, self.connection = self.connection, None
        self.last_request = None
        self.response_id = None
        self.output = None
        if connection is not None:
            await connection.close()

    def request(self, body: dict[str, Any]) -> dict[str, Any]:
        request = {key: value for key, value in body.items() if key != "stream"}
        previous = self.last_request
        if previous is not None and self.response_id is not None:
            properties = {
                key: value for key, value in request.items() if key != "input"
            }
            previous_properties = {
                key: value for key, value in previous.items() if key != "input"
            }
            baseline = [*previous["input"], *(self.output or ())]
            incoming = request["input"]
            if (
                properties == previous_properties
                and len(incoming) >= len(baseline)
                and all(
                    old == new for old, new in zip(baseline, incoming, strict=False)
                )
            ):
                request = {
                    **request,
                    "input": incoming[len(baseline) :],
                    "previous_response_id": self.response_id,
                }
        return {"type": "response.create", **request}


class OpenAIResponsesClient:
    def __init__(
        self,
        *,
        provider: Literal["openai", "chatgpt"] = "openai",
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: int | None = None,
        http_client: httpx.AsyncClient | None = None,
        websocket_enabled: bool = True,
    ) -> None:
        self.provider = provider
        self._explicit_api_key = api_key
        self._base_url = (
            chatgpt_auth.RESOURCE
            if provider == "chatgpt"
            else base_url or settings.openai_base_url
        ).rstrip("/")
        self._timeout = timeout or settings.openai_request_timeout
        self._http = http_client
        self._websocket_enabled = websocket_enabled
        self._websocket_session: OpenAIResponsesTransport | None = None

    @asynccontextmanager
    async def turn_session(self):
        """Give one model/tool loop exclusive transport state, sharing HTTP pooling."""
        from vestry.runtime.provider_transport import current_responses_transport

        client = copy.copy(self)
        client._http = self._get_http()
        resident = current_responses_transport()
        client._websocket_session = (
            resident or OpenAIResponsesTransport() if self._websocket_enabled else None
        )
        try:
            yield client
        finally:
            if resident is None and client._websocket_session is not None:
                await client._websocket_session.close()

    @property
    def enabled(self) -> bool:
        if self.provider == "chatgpt":
            if settings.runtime_mode != "local_app":
                return False
            try:
                return chatgpt_auth.scoped_profile() is not None
            except chatgpt_auth.ChatGPTAuthError:
                return False
        return bool(self._api_key())

    def _api_key(self) -> str | None:
        return resolve_provider_api_key(
            "openai",
            explicit=self._explicit_api_key,
            deployment_fallback=settings.openai_api_key,
        )

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None or self._http.is_closed:
            self._http = inference_http_client(
                "openai",
                timeout=httpx.Timeout(self._timeout, connect=15),
                follow_redirects=False,
            )
        return self._http

    async def close(self) -> None:
        if self._websocket_session is not None:
            await self._websocket_session.close()
        if self._http:
            await self._http.aclose()

    async def prewarm_transport(self) -> None:
        if self.enabled:
            response = await self._get_http().head(self._base_url, timeout=5)
            await response.aclose()

    async def _credential(self) -> tuple[str, str, tuple[str, str] | None]:
        if self.provider == "chatgpt":
            profile = chatgpt_auth.scoped_profile()
            if profile is None:
                raise chatgpt_auth.ChatGPTAuthError("account_not_connected")
            token = await chatgpt_auth.access_token(*profile)
            identity = hashlib.sha256(":".join(profile).encode()).hexdigest()
            return token, identity, profile
        key = self._api_key()
        if not key:
            raise inference_unavailable_error(
                OpenAIResponseError("api_key_not_configured")
            )
        owner = get_ledger_owner_user_id() or "deployment"
        identity = (
            managed_identity(self.provider)
            if managed_inference()
            else hashlib.sha256(f"{owner}:{key}".encode()).hexdigest()
        )
        return key, identity, None

    async def create(
        self,
        *,
        model: str,
        input: Any,
        tools: Iterable[dict[str, Any]] | None = None,
        stream: bool = False,
        previous_response_id: str | None = None,
        include: list[str] | None = None,
        reasoning: dict[str, Any] | None = None,
        instructions: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        text: dict[str, Any] | None = None,
        tool_choice: Any = None,
        parallel_tool_calls: bool | None = None,
        max_tool_calls: int | None = None,
        metadata: dict[str, str] | None = None,
        extra_body: dict[str, Any] | None = None,
        continuation_state: dict[str, Any] | None = None,
    ) -> Any:
        token, identity, profile = await self._credential()
        items = _items(input)
        if continuation_state is not None:
            state = continuation_state
            if (
                state.get("schema_version") != 1
                or state.get("provider") != self.provider
                or state.get("credential_identity") != identity
                or state.get("model") != model
                or (
                    previous_response_id
                    and state.get("response_id") != previous_response_id
                )
            ):
                raise OpenAIResponseError(
                    "continuation_identity_mismatch", provider=self.provider
                )
            items = [*_items(state.get("input")), *items]
            if instructions is None:
                instructions = state.get("instructions")
        elif previous_response_id:
            raise OpenAIResponseError(
                "continuation_state_required", provider=self.provider
            )

        options = dict((extra_body or {}).get("provider_options") or {})
        # Project supported wire fields. Product routing options such as `mode`
        # are local metadata, not a reason to reject a valid model request.
        reasoning = dict(reasoning or {})
        if "reasoning_effort" in options:
            reasoning["effort"] = options["reasoning_effort"]
        elif options.get("thinking") is False:
            reasoning["effort"] = "none"
        effort = reasoning.get("effort", "medium")
        if options.get("reasoning_mode"):
            reasoning["mode"] = options["reasoning_mode"]
        reasoning.setdefault("summary", "auto")
        # Tool projection belongs to the snapshot owner. Direct/background calls
        # use the same projection, making the wire contract identical.
        from vestry.runtime.provider_tool_projection import project_provider_tools

        declarations = project_provider_tools(
            self.provider, tools or ()
        ).mutable_declarations()
        body: dict[str, Any] = {
            "model": model,
            "input": items,
            "store": False,
            "stream": stream or self.provider == "chatgpt",
            "include": list(
                dict.fromkeys(
                    [
                        *(include or []),
                        "reasoning.encrypted_content",
                        *(
                            ["web_search_call.action.sources"]
                            if any(t.get("type") == "web_search" for t in declarations)
                            else []
                        ),
                    ]
                )
            ),
            "reasoning": reasoning,
        }
        if self.provider == "chatgpt":
            # These are semantically equivalent developer instructions; the
            # subscription route rejects explicit system message items.
            for item in items:
                if item.get("role") == "system":
                    item["role"] = "developer"
        if declarations:
            body["tools"] = declarations
        for name, value in {
            "instructions": instructions,
            "text": text,
            "tool_choice": tool_choice,
            "parallel_tool_calls": parallel_tool_calls,
        }.items():
            if value is not None:
                body[name] = value
        if options.get("verbosity"):
            body["text"] = {
                **(body.get("text") or {}),
                "verbosity": options["verbosity"],
            }
        if self.provider == "openai":
            # Runtime metadata stays with local accounting. Sending a second
            # copy of the query here makes valid input hit metadata size limits.
            for name, value in {
                "max_output_tokens": max_output_tokens,
                "max_tool_calls": max_tool_calls,
            }.items():
                if value is not None:
                    body[name] = value
            if temperature is not None and effort == "none":
                body["temperature"] = temperature
        elif isinstance(tool_choice, dict) and tool_choice.get("type") == "function":
            body["tool_choice"] = {**tool_choice, "namespace": "vestry"}
        if stream:
            # Streaming retries belong to ModelToolLoop, including tool safety.
            return self._consume(
                body,
                token=token,
                identity=identity,
                profile=profile,
                metadata=metadata,
                sink=[],
            )
        attempt = 1
        while True:
            sink: list[dict[str, Any]] = []
            observed = False
            try:
                async with aclosing(
                    self._consume(
                        body,
                        token=token,
                        identity=identity,
                        profile=profile,
                        metadata=metadata,
                        sink=sink,
                    )
                ) as events:
                    async for _event in events:
                        observed = True
                payload = sink[0]
                if payload.get("status") != "completed":
                    raise OpenAIResponseError(
                        "response_incomplete", provider=self.provider
                    )
                return payload
            except OpenAIResponseError as exc:
                delay = (
                    None
                    if observed
                    else ProviderRetryPolicy().delay_seconds(attempt, exc)
                )
                if delay is None:
                    raise
                logger.info(
                    "openai_non_stream_retry",
                    provider=self.provider,
                    attempt=attempt,
                    delay_seconds=delay,
                    error_code=exc.code,
                )
                await asyncio.sleep(delay)
                attempt += 1

    async def _raw_events(
        self, body: dict[str, Any], token: str, profile: tuple[str, str] | None
    ) -> AsyncGenerator[dict[str, Any], None]:
        session = self._websocket_session
        if session is not None and body["stream"]:
            async with aclosing(self._websocket_events(body, token, profile)) as events:
                async for event in events:
                    yield event
            if not session.http_only:
                return
        async with aclosing(self._http_events(body, token, profile)) as events:
            async for event in events:
                yield event

    async def _websocket_events(
        self, body: dict[str, Any], token: str, profile: tuple[str, str] | None
    ) -> AsyncGenerator[dict[str, Any], None]:
        session = self._websocket_session
        assert session is not None
        for auth_attempt in range(2):
            request = httpx.Request(
                "POST",
                f"{self._base_url}/responses",
                headers={"authorization": f"Bearer {token}"},
            )
            # The same actor-authenticated routing boundary serves HTTP and WS;
            # a managed socket never sends a local provider credential upstream.
            await route_request("openai", request)
            headers = {
                key: value
                for key, value in request.headers.items()
                if key not in {"host", "content-type", "content-length"}
            }
            headers["OpenAI-Beta"] = "responses_websockets=2026-02-06"
            base_url = str(request.url).removesuffix("/responses")
            credential_key = (
                self.provider,
                base_url,
                hashlib.sha256(headers["authorization"].encode()).hexdigest(),
            )
            if session.credential_key != credential_key:
                await session.close()
                session.credential_key = credential_key
                session.http_only = False
            if session.http_only:
                return
            terminal_received = False
            try:
                if session.connection is None:
                    sdk = AsyncOpenAI(
                        api_key=token,
                        base_url=self._base_url,
                        websocket_base_url=base_url,
                        organization="",
                        project="",
                        max_retries=0,
                        http_client=self._get_http(),
                    )
                    session.connection = await sdk.responses.connect(
                        extra_headers=headers,
                        max_retries=0,
                        websocket_connection_options={
                            "max_size": _MAX_RESPONSE_BYTES,
                            "open_timeout": min(self._timeout, 15),
                        },
                    ).enter()
                await session.connection.send(session.request(body))
                while True:
                    event = await session.connection.recv()
                    data = event.model_dump(mode="json", exclude_none=True)
                    kind = data.get("type")
                    if kind in {
                        "response.completed",
                        "response.incomplete",
                        "response.failed",
                    }:
                        terminal_received = True
                        response = data.get("response") or {}
                        if (
                            kind == "response.completed"
                            and response.get("status") == "completed"
                        ):
                            # Unlike Rust's Arc request, caller-facing Python
                            # continuation is mutable. This one ownership copy
                            # keeps the server baseline independent of later
                            # context edits, so prefix matching remains exact.
                            session.last_request = copy.deepcopy(
                                {
                                    key: value
                                    for key, value in body.items()
                                    if key != "stream"
                                }
                            )
                            session.response_id = response.get("id")
                            session.output = copy.deepcopy(response.get("output"))
                        else:
                            session.last_request = None
                            session.response_id = None
                            session.output = None
                    yield data
                    if terminal_received or kind == "error":
                        return
            except InvalidStatus as exc:
                status = exc.response.status_code
                if status == 426 or (status == 405 and managed_inference()):
                    # Codex's explicit unsupported-upgrade response selects HTTP
                    # for this route/credential, before inference is submitted.
                    # Existing managed gateway deployments return 405 for GET
                    # on the POST-only Responses route during rollout.
                    session.http_only = True
                    return
                try:
                    detail = json.loads(exc.response.body)
                except (ValueError, TypeError):
                    detail = {}
                await check_managed_response(
                    httpx.Response(status, request=request, json=detail)
                )
                if (
                    profile
                    and not managed_inference()
                    and auth_attempt == 0
                    and status == 401
                ):
                    token = await chatgpt_auth.access_token(
                        *profile, rejected_token=token
                    )
                    continue
                raise _error(
                    detail,
                    provider=self.provider,
                    status=status,
                    headers=exc.response.headers,
                ) from None
            except (ConnectionClosed, OSError):
                raise OpenAIResponseError(
                    "connection_interrupted", provider=self.provider, retryable=True
                ) from None
            finally:
                if not terminal_received:
                    await session.close()

    async def _http_events(
        self, body: dict[str, Any], token: str, profile: tuple[str, str] | None
    ) -> AsyncGenerator[dict[str, Any], None]:
        for auth_attempt in range(2):
            # One client per credential snapshot. The HTTP pool is shared, but
            # authorization headers are never mutated across actors.
            sdk = AsyncOpenAI(
                api_key=token,
                base_url=self._base_url,
                organization="",
                project="",
                max_retries=0,
                http_client=self._get_http(),
                default_headers={
                    "Authorization": f"Bearer {token}",
                    "OpenAI-Organization": "",
                    "OpenAI-Project": "",
                },
            )
            started = False
            try:
                response = await sdk.responses.create(
                    **body,
                    extra_headers={
                        "Accept": "text/event-stream"
                        if body["stream"]
                        else "application/json"
                    },
                )
                if body["stream"]:
                    async with response:
                        content_type = (
                            response.response.headers.get("content-type", "")
                            .split(";", 1)[0]
                            .strip()
                            .lower()
                        )
                        if content_type and content_type != "text/event-stream":
                            raise OpenAIResponseError(
                                "invalid_stream", provider=self.provider
                            )
                        async for event in response:
                            started = True
                            data = event.model_dump(mode="json", exclude_none=True)
                            yield data
                else:
                    data = response.model_dump(mode="json", exclude_none=True)
                    yield {
                        "type": f"response.{data.get('status', 'completed')}",
                        "response": data,
                    }
                return
            except APIStatusError as exc:
                logger.info(
                    "openai_request_rejected",
                    provider=self.provider,
                    transport_host=exc.request.url.host,
                    status=exc.status_code,
                    request_id=exc.response.headers.get("x-request-id"),
                    cloudflare_ray=exc.response.headers.get("cf-ray"),
                    cloudflare_placement=exc.response.headers.get("cf-placement"),
                )
                if (
                    profile
                    and auth_attempt == 0
                    and exc.status_code == 401
                    and not started
                ):
                    token = await chatgpt_auth.access_token(
                        *profile, rejected_token=token
                    )
                    continue
                raise _error(
                    exc.body,
                    provider=self.provider,
                    status=exc.status_code,
                    headers=exc.response.headers,
                ) from None
            except APIConnectionError:
                raise OpenAIResponseError(
                    "connection_interrupted", provider=self.provider, retryable=True
                ) from None
            except APIError as exc:
                raise _error(exc.body, provider=self.provider) from None

    async def _consume(
        self,
        body: dict[str, Any],
        *,
        token: str,
        identity: str,
        profile: tuple[str, str] | None,
        metadata: dict[str, str] | None,
        sink: list[dict[str, Any]],
    ) -> AsyncGenerator[ResponseStreamEvent, None]:
        started_at = time.perf_counter()
        messages: dict[str, dict[str, Any]] = {}
        done_messages: set[str] = set()
        done_searches: set[str] = set()
        emitted_calls: dict[str, ResponseToolCall] = {}
        summaries = ResponsesSummaryStream()
        run_id = run_id_from_metadata(metadata)
        first_event = True
        received_bytes = 0
        try:
            async with (
                asyncio.timeout(self._timeout),
                aclosing(self._raw_events(body, token, profile)) as source,
            ):
                async for event in source:
                    received_bytes += len(
                        json.dumps(event, ensure_ascii=False).encode("utf-8")
                    )
                    if received_bytes > _MAX_RESPONSE_BYTES:
                        raise OpenAIResponseError(
                            "response_too_large", provider=self.provider
                        )
                    if first_event and run_id:
                        run_latency_registry.mark(
                            run_id,
                            "first_provider_byte",
                            attributes={
                                "provider": self.provider,
                                "model": body["model"],
                                "provider_byte_source": (
                                    "sdk_websocket_event"
                                    if self._websocket_session is not None
                                    and not self._websocket_session.http_only
                                    else "sdk_sse_event"
                                ),
                            },
                        )
                    first_event = False
                    kind = event.get("type")
                    item = event.get("item") or {}
                    for summary_delta in summaries.event(event):
                        yield summary_delta
                    if (
                        kind == "response.output_item.added"
                        and item.get("type") == "message"
                    ):
                        item_id = item["id"]
                        messages[item_id] = {
                            **item,
                            "output_index": event.get("output_index", 0),
                        }
                        yield ResponseAssistantMessageStart(
                            item_id, native_message_phase(item.get("phase"), status=item.get("status")), event.get("output_index", 0)
                        )
                    elif kind in {
                        "response.output_text.delta",
                        "response.refusal.delta",
                    }:
                        item_id = event["item_id"]
                        message = messages.get(item_id, {})
                        yield ResponseAssistantMessageDelta(
                            item_id,
                            native_message_phase(message.get("phase"), status=message.get("status")),
                            event["delta"],
                            event.get("output_index", 0),
                        )
                    elif (
                        kind == "response.output_item.done"
                        and item.get("type") == "message"
                    ):
                        item_id = item["id"]
                        messages[item_id] = item
                        done_messages.add(item_id)
                        yield ResponseAssistantMessageDone(
                            item_id,
                            native_message_phase(item.get("phase"), status=item.get("status")),
                            _text(item),
                            event.get("output_index", 0),
                        )
                    elif (
                        kind == "response.output_item.done"
                        and item.get("type") == "function_call"
                    ):
                        call = _tool_call(
                            item, event.get("output_index", 0), provider=self.provider
                        )
                        if call.call_id in emitted_calls:
                            raise OpenAIResponseError(
                                "invalid_tool_call", provider=self.provider
                            )
                        emitted_calls[call.call_id] = call
                        yield call
                    elif (
                        kind
                        in {"response.output_item.added", "response.output_item.done"}
                        and item.get("type") == "web_search_call"
                    ):
                        activity = response_web_search_activity_from_item(
                            item,
                            status="completed"
                            if kind == "response.output_item.done"
                            else "started",
                            output_index=event.get("output_index"),
                        )
                        if activity:
                            if kind == "response.output_item.done":
                                done_searches.add(item["id"])
                            yield activity
                    elif kind == "error":
                        raise _error(
                            event,
                            provider=self.provider,
                            status=event.get("status"),
                            headers={"retry-after": str(event["retry_after"])}
                            if event.get("retry_after") is not None
                            else None,
                        )
                    elif kind in {
                        "response.completed",
                        "response.incomplete",
                        "response.failed",
                    }:
                        payload = event.get("response")
                        if not isinstance(payload, dict) or not isinstance(
                            payload.get("id"), str
                        ):
                            raise OpenAIResponseError(
                                "invalid_terminal_response", provider=self.provider
                            )
                        usage = payload.get("usage")
                        if usage is not None:
                            await record_ai_usage(
                                provider=self.provider,
                                model=body["model"],
                                usage=usage,
                                metadata=metadata,
                                provider_request_id=payload["id"],
                                provider_account_id=f"{self.provider}:{identity[:32]}",
                                reasoning_effort=body.get("reasoning", {}).get(
                                    "effort"
                                ),
                                duration_ms=int(
                                    (time.perf_counter() - started_at) * 1000
                                ),
                            )
                        if kind == "response.failed":
                            raise _error(
                                payload,
                                provider=self.provider,
                                headers={"x-request-id": payload["id"]},
                            )
                        output = payload.get("output")
                        if not isinstance(output, list) or any(
                            not isinstance(i, dict) for i in output
                        ):
                            raise OpenAIResponseError(
                                "invalid_response_output", provider=self.provider
                            )
                        completed = (
                            kind == "response.completed"
                            and payload.get("status") == "completed"
                        )
                        calls: list[ResponseToolCall] = []
                        seen_calls: set[str] = set()
                        for index, out in enumerate(output):
                            for summary_delta in summaries.item(out):
                                yield summary_delta
                            if out.get("type") == "function_call" and completed:
                                call = _tool_call(out, index, provider=self.provider)
                                call_id = call.call_id
                                if call_id in seen_calls or (
                                    call_id in emitted_calls
                                    and emitted_calls[call_id] != call
                                ):
                                    raise OpenAIResponseError(
                                        "invalid_tool_call", provider=self.provider
                                    )
                                seen_calls.add(call_id)
                                if call_id not in emitted_calls:
                                    calls.append(call)
                            elif out.get("type") in {
                                "custom_tool_call",
                                "computer_call",
                                "local_shell_call",
                                "shell_call",
                            }:
                                raise OpenAIResponseError(
                                    "unadvertised_tool_call", provider=self.provider
                                )
                        if completed and emitted_calls.keys() - seen_calls:
                            raise OpenAIResponseError(
                                "invalid_tool_call", provider=self.provider
                            )
                        # Complete items may already be running as approved reads;
                        # terminal validation still owns commitment of the batch.
                        for index, out in enumerate(output):
                            if (
                                out.get("type") == "message"
                                and out.get("id") not in done_messages
                            ):
                                if out.get("id") not in messages:
                                    yield ResponseAssistantMessageStart(
                                        out["id"], native_message_phase(out.get("phase"), status=out.get("status")), index
                                    )
                                yield ResponseAssistantMessageDone(
                                    out["id"], native_message_phase(out.get("phase"), status=out.get("status")), _text(out), index
                                )
                            elif (
                                out.get("type") == "web_search_call"
                                and out.get("id") not in done_searches
                            ):
                                activity = response_web_search_activity_from_item(
                                    out,
                                    status="completed" if completed else "failed",
                                    output_index=index,
                                )
                                if activity:
                                    yield activity
                        for call in calls:
                            yield call
                        normalized = normalized_usage_dict(usage)
                        yield ResponseReasoningUpdate(
                            normalized.get("reasoning_tokens", 0)
                        )
                        continuation = {
                            "schema_version": 1,
                            "provider": self.provider,
                            "credential_identity": identity,
                            "model": body["model"],
                            "response_id": payload["id"],
                            "instructions": body.get("instructions"),
                            # Input already belongs to this request. Transfer it
                            # into continuation; only raw output is also exposed
                            # in the collected response and needs isolation.
                            "input": [*body["input"], *copy.deepcopy(output)],
                        }
                        reason = (payload.get("incomplete_details") or {}).get("reason")
                        sink.append(payload)
                        yield ResponseCompleted(
                            response_id=payload["id"],
                            usage=normalized,
                            usage_reported=isinstance(usage, dict),
                            continuation_state=continuation,
                            finish_reason="length"
                            if reason == "max_output_tokens"
                            else reason,
                            terminal_status="completed" if completed else "incomplete",
                            provider_output=tuple(output),
                        )
                        return
            raise OpenAIResponseError(
                "stream_interrupted", provider=self.provider, retryable=True
            )
        except TimeoutError:
            raise OpenAIResponseError(
                "request_timeout", provider=self.provider, retryable=True
            ) from None
        except httpx.TransportError:
            raise OpenAIResponseError(
                "connection_interrupted", provider=self.provider, retryable=True
            ) from None
        except (KeyError, TypeError, ValueError):
            raise OpenAIResponseError(
                "invalid_provider_response", provider=self.provider
            ) from None
