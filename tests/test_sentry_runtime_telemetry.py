"""Real SDK envelopes for concurrent runtime/tool correlation; no network."""

import asyncio
import json
import logging
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import sentry_sdk
import structlog
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.transport import Transport

from tests.orchestrator.test_tool_scheduler import _buffered_call
from tests.test_vestry_loop_engine import _loop
from vestry.desktop.sentry import enrich_sentry_event, structure_sentry_breadcrumb
from vestry.infrastructure.sentry_telemetry import (
    authorize_sentry_log,
    runtime_trace_id,
    sample_runtime_trace,
)
from vestry.logging import _wrap_for_formatter
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.orchestrator.tool_scheduler import ToolSchedulerV2
from vestry.runtime.loop.models import TurnRequest

PAYLOAD = "PRIVATE_" + "PROMPT_CANARY"
SECRET = "PRIVATE_" + "KEY_CANARY"


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_runtime_tool_issues_logs_and_spans_keep_concurrent_identity(
    monkeypatch, enabled
):
    profiles = AsyncMock(
        side_effect=lambda actor: SimpleNamespace(
            auth_user_id=actor,
            username=f"beta-{actor[-1]}",
            display_name=f"User {actor[-1]}",
        )
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_by_auth_user_id",
        profiles,
    )
    envelopes = []

    class MemoryTransport(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: enabled
    )
    for module in ["vestry.orchestrator.tool_scheduler", "vestry.runtime.loop.engine"]:
        logger = logging.getLogger(module)
        logger.setLevel(logging.INFO)
        monkeypatch.setattr(
            module + ".logger",
            structlog.wrap_logger(logger, processors=[_wrap_for_formatter]),
        )

    async def run(number):
        run_id = f"00000000-0000-4000-8000-{number:012d}"
        loop, agent = _loop(run_id)

        async def tools_then_answer(context):
            async def handler(_arguments, *, call_id):
                await asyncio.sleep(0)
                if call_id.endswith("bad"):
                    raise ValueError(f"Missing column; api_key={SECRET}")
                return {"summary": "ok", "body": PAYLOAD}

            await ToolSchedulerV2(tool_runtime_state=ToolRuntimeState()).execute_turn(
                tuple(
                    _buffered_call(
                        index=i,
                        call_id=f"{number}-{suffix}",
                        tool_name="query_ledger",
                        handler=handler,
                        arguments={"prompt": PAYLOAD},
                    )
                    for i, suffix in enumerate(["bad", "good"])
                ),
                session_id=f"session-{number}",
            )
            return await agent(context)

        loop._services = replace(loop._services, agent=tools_then_answer)
        outcome = await loop.invoke(
            TurnRequest(
                run_id=run_id,
                session_id=f"session-{number}",
                query="你好!",
                provider="glm",
                metadata={"user_id": f"10000000-0000-4000-8000-{number:012d}"},
            )
        )
        assert outcome.status.value == "completed"

    with sentry_sdk.init(
        dsn="https://public@example.com/1",
        transport=MemoryTransport,
        release="vestry@test",
        default_integrations=False,
        integrations=[
            LoggingIntegration(event_level=logging.WARNING, sentry_logs_level=None)
        ],
        enable_logs=True,
        traces_sampler=sample_runtime_trace,
        before_send=enrich_sentry_event,
        before_send_transaction=enrich_sentry_event,
        before_breadcrumb=structure_sentry_breadcrumb,
        before_send_log=authorize_sentry_log,
        include_local_variables=False,
        send_client_reports=False,
    ):
        sentry_sdk.set_user({"id": "stale-account", "username": "Wrong user"})
        await asyncio.gather(run(1), run(2))
        sentry_sdk.flush()
    items = [
        (item.headers["type"], item.payload.json)
        for envelope in envelopes
        for item in envelope.items
    ]
    if not enabled:
        profiles.assert_not_awaited()
        assert not items
        return
    serialized = json.dumps(items, default=str)
    assert SECRET in serialized
    # Failed invocations retain inputs; successful bodies stay in proof stores.
    assert PAYLOAD in serialized
    assert "argument_keys" in serialized
    assert "result_keys" in serialized
    events = [payload for kind, payload in items if kind == "event"]
    transactions = [payload for kind, payload in items if kind == "transaction"]
    logs = [
        entry for kind, payload in items if kind == "log" for entry in payload["items"]
    ]
    # Gen-AI spans may use the SDK's v2 span envelope instead of transaction.spans.
    spans = [
        span for transaction in transactions for span in transaction.get("spans", [])
    ]
    spans += [
        span for kind, payload in items if kind == "span" for span in payload["items"]
    ]
    assert profiles.await_count == 2
    assert len(events) == len(transactions) == 2
    for number in [1, 2]:
        event = next(
            item for item in events if item["tags"]["call_id"] == f"{number}-bad"
        )
        trace_id = runtime_trace_id(f"00000000-0000-4000-8000-{number:012d}")
        assert event["contexts"]["trace"]["trace_id"] == trace_id
        assert event["user"] == {
            "id": f"10000000-0000-4000-8000-{number:012d}",
            "username": f"beta-{number}",
            "name": f"User {number}",
        }
        assert event["contexts"]["log"]["arguments"] == {"prompt": PAYLOAD}
        assert event["tags"]["session_id"] == f"session-{number}"
        assert event["release"] == "vestry@test"
        assert event["contexts"]["log"]["code.function.name"].endswith("handler")
        assert event["contexts"]["log"]["code.file.path"].endswith(
            "test_sentry_runtime_telemetry.py"
        )
        assert any(
            span.get("span_id") == event["contexts"]["trace"]["span_id"]
            for span in spans
        )
        related = [log for log in logs if log["trace_id"] == trace_id]
        assert related
        # Failed calls live in the original error event above. Successful
        # activity remains available as Logs, without copying the errors.
        assert not any(
            log["attributes"].get("call_id", {}).get("value") == f"{number}-bad"
            for log in related
        )
        assert any(
            log["attributes"].get("call_id", {}).get("value") == f"{number}-good"
            for log in related
        )
        assert not any(
            log["attributes"].get("call_id", {}).get("value") == f"{3 - number}-bad"
            for log in related
        )


def test_sampling_and_revocation():
    from unittest.mock import patch

    with patch(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled",
        return_value=True,
    ):
        assert (
            sample_runtime_trace({"transaction_context": {"op": "gen_ai.invoke_agent"}})
            == 1
        )
        assert sample_runtime_trace({"transaction_context": {"op": "http.server"}}) == 0
    with patch(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled",
        return_value=False,
    ):
        assert authorize_sentry_log({"body": "error", "attributes": {}}, {}) is None
        assert enrich_sentry_event({"type": "transaction", "spans": []}, {}) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("isolate_failure", [False, True])
async def test_sentry_log_failure_cannot_abort_tool_execution(
    monkeypatch, caplog, isolate_failure
):
    from vestry.infrastructure.sentry_telemetry import (
        emit_diagnostic_log,
        sentry_logger,
    )

    def broken_log(*_args, **_kwargs):
        raise AttributeError("synthetic SDK logger failure")

    def unprotected_bridge(logger, method, event):
        emit_diagnostic_log(method, event)
        return structlog.stdlib.ProcessorFormatter.wrap_for_formatter(
            logger, method, event
        )

    logger = logging.getLogger("vestry.orchestrator.tool_scheduler")
    monkeypatch.setattr(
        "vestry.orchestrator.tool_scheduler.logger",
        structlog.wrap_logger(
            logger,
            processors=[_wrap_for_formatter if isolate_failure else unprotected_bridge],
        ),
    )
    monkeypatch.setattr(sentry_logger, "info", broken_log)
    invoked = []

    async def handler(arguments, *, call_id):
        assert call_id == "survive"
        invoked.append(arguments)
        return {"summary": "ok"}

    with sentry_sdk.init(dsn=None, enable_logs=True), caplog.at_level(logging.INFO):
        operation = ToolSchedulerV2(tool_runtime_state=ToolRuntimeState()).execute_turn(
            (
                _buffered_call(
                    index=0,
                    call_id="survive",
                    tool_name="query_ledger",
                    handler=handler,
                    arguments={},
                ),
            ),
            session_id="session-sdk-failure",
        )
        if not isolate_failure:
            with pytest.raises(AttributeError, match="synthetic SDK logger failure"):
                await operation
            return
        await operation
    assert invoked == [{}]
    assert any(
        "synthetic SDK logger failure" in str(record.msg) for record in caplog.records
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "revoke,retry_first", [(False, False), (True, False), (False, True)]
)
async def test_native_search_failure_and_provider_usage_real_sdk(
    monkeypatch, revoke, retry_first
):
    import httpx

    from tests.support.responses import assistant_message_events
    from tests.test_model_tool_loop import _FakeResponsesClient, _tool_snapshot
    from vestry.infrastructure.clients.responses_types import (
        ResponseCompleted,
        ResponseWebSearchActivity,
    )
    from vestry.infrastructure.sentry_telemetry import runtime_trace
    from vestry.runtime.loop.model_loop import (
        ModelToolLoop,
        ProviderRetryPolicy,
        RuntimeCompleted,
    )

    envelopes = []
    enabled = True

    class MemoryTransport(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: enabled
    )
    logger = logging.getLogger("vestry.runtime.loop.model_loop")
    logger.setLevel(logging.INFO)
    monkeypatch.setattr(
        "vestry.runtime.loop.model_loop.logger",
        structlog.wrap_logger(logger, processors=[_wrap_for_formatter]),
    )

    class RetryClient(_FakeResponsesClient):
        failed = False

        async def create(self, **kwargs):
            if retry_first and not self.failed:
                self.failed = True
                raise httpx.ConnectError("synthetic provider connection failure")
            return await super().create(**kwargs)

    client = RetryClient(
        streams=[
            [
                ResponseWebSearchActivity(
                    item_id="search-1", status="started", output_index=0
                ),
                ResponseWebSearchActivity(
                    item_id="search-1",
                    status="failed",
                    output_index=0,
                    error="provider search unavailable",
                ),
                *assistant_message_events(
                    "Search unavailable.", phase="final_answer", output_index=1
                ),
                ResponseCompleted(
                    response_id="resp-search",
                    usage={
                        "input_tokens": 100,
                        "output_tokens": 20,
                        "cached_input_tokens": 60,
                        "reasoning_tokens": 5,
                    },
                    usage_reported=True,
                ),
            ]
        ]
    )
    with sentry_sdk.init(
        dsn="https://public@example.com/1",
        transport=MemoryTransport,
        default_integrations=False,
        integrations=[
            LoggingIntegration(event_level=logging.WARNING, sentry_logs_level=None)
        ],
        enable_logs=True,
        traces_sampler=sample_runtime_trace,
        before_send=enrich_sentry_event,
        before_send_transaction=enrich_sentry_event,
        before_send_log=authorize_sentry_log,
        send_client_reports=False,
    ):
        async with runtime_trace(
            TurnRequest(
                run_id="run-search",
                session_id="session-search",
                query="test",
                provider="glm",
            )
        ):
            events = [
                event
                async for event in ModelToolLoop(
                    client=client,
                    provider_retry_policy=ProviderRetryPolicy(
                        max_attempts=2,
                        base_delay_seconds=0,
                        max_delay_seconds=0,
                    ),
                    tool_registry=_tool_snapshot({}, include_native_web_search=True),
                ).run(
                    model="test-model",
                    input=[{"role": "user", "content": "test"}],
                    metadata={"run_id": "run-search"},
                )
            ]
            assert any(isinstance(event, RuntimeCompleted) for event in events)
            enabled = not revoke
        sentry_sdk.flush()
    items = [
        (item.headers["type"], item.payload.json)
        for envelope in envelopes
        for item in envelope.items
    ]
    # Revoke before root completion: neither transaction nor any gen_ai child leaves.
    if revoke:
        assert not [kind for kind, _ in items if kind in {"transaction", "span"}]
        return
    spans = [
        span
        for kind, payload in items
        if kind == "transaction"
        for span in payload.get("spans", [])
    ]
    spans += [
        span for kind, payload in items if kind == "span" for span in payload["items"]
    ]

    def attributes(span):
        if "data" in span:
            return span["data"]
        return {
            key: value["value"] for key, value in span.get("attributes", {}).items()
        }

    provider = next(
        span
        for span in spans
        if attributes(span).get("gen_ai.response.id") == "resp-search"
    )
    search = next(
        span
        for span in spans
        if attributes(span).get("gen_ai.tool.name") == "web_search"
    )
    assert attributes(provider)["gen_ai.usage.input_tokens"] == 100
    assert attributes(provider)["gen_ai.usage.output_tokens"] == 20
    assert attributes(provider)["gen_ai.usage.cache_read.input_tokens"] == 60
    assert attributes(provider)["gen_ai.usage.reasoning.output_tokens"] == 5
    assert attributes(provider)["gen_ai.conversation.id"] == "session-search"
    assert attributes(search)["error.type"] == "native_web_search_failed"
    assert provider["parent_span_id"] == search["parent_span_id"]
    errors = [payload for kind, payload in items if kind == "event"]
    event = next(
        event for event in errors if event.get("tags", {}).get("call_id") == "search-1"
    )
    assert event["contexts"]["trace"]["span_id"] == search["span_id"]
    assert event["tags"]["tool_name"] == "web_search"
    if retry_first:
        failed_attempt = next(
            span
            for span in spans
            if attributes(span).get("error.type") == "ConnectError"
        )
        assert attributes(failed_attempt)["retry_attempt"] == 1
        assert attributes(provider)["retry_attempt"] == 2
        assert not any(
            event
            for event in errors
            if event.get("tags", {}).get("log_event") == "responses_provider_retry"
        )
        # Recovered attempts remain traceable without opening a failure issue.
        retry_breadcrumbs = [
            crumb
            for event in errors
            for crumb in event.get("breadcrumbs", {}).get("values", [])
            if "responses_provider_retry" in str(crumb)
        ]
        assert retry_breadcrumbs
        assert all(crumb["level"] == "info" for crumb in retry_breadcrumbs)


@pytest.mark.asyncio
@pytest.mark.parametrize("exhausted", [False, True])
async def test_provider_retry_issue_belongs_to_terminal_run_owner(
    monkeypatch, exhausted
):
    from tests.support.responses import assistant_message_events
    from vestry.infrastructure.clients.openai_responses import OpenAIResponseError
    from vestry.infrastructure.clients.responses_types import ResponseCompleted
    from vestry.runtime.loop.model_loop import ModelToolLoop, ProviderRetryPolicy

    envelopes = []

    class MemoryTransport(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: True
    )
    for module in ("vestry.runtime.loop.model_loop", "vestry.runtime.loop.engine"):
        logger = logging.getLogger(module)
        logger.setLevel(logging.INFO)
        monkeypatch.setattr(
            module + ".logger",
            structlog.wrap_logger(logger, processors=[_wrap_for_formatter]),
        )

    class Client:
        attempts = 0

        async def create(self, **_kwargs):
            self.attempts += 1
            fail = exhausted or self.attempts == 1

            async def stream():
                if fail:
                    raise OpenAIResponseError(
                        "stream_interrupted", provider="openai", retryable=True
                    )
                for event in assistant_message_events("Recovered."):
                    yield event
                yield ResponseCompleted(response_id="recovered", usage={})

            return stream()

    client = Client()
    run, agent = _loop("retry-terminal-owner")

    async def sample_then_answer(context):
        async for _event in ModelToolLoop(
            client=client,
            provider_retry_policy=ProviderRetryPolicy(
                max_attempts=2, base_delay_seconds=0, max_delay_seconds=0
            ),
        ).run(
            model="synthetic",
            input=[{"role": "user", "content": "Hello"}],
            metadata={"run_id": context.request.run_id, "provider": "openai"},
        ):
            pass
        return await agent(context)

    run._services = replace(run._services, agent=sample_then_answer)
    with sentry_sdk.init(
        dsn="https://public@example.com/1",
        transport=MemoryTransport,
        default_integrations=False,
        integrations=[
            LoggingIntegration(event_level=logging.WARNING, sentry_logs_level=None)
        ],
        traces_sampler=sample_runtime_trace,
        before_send=enrich_sentry_event,
        before_send_transaction=enrich_sentry_event,
        include_local_variables=False,
        send_client_reports=False,
    ):
        outcome = await run.invoke(
            TurnRequest(
                run_id="retry-terminal-owner",
                session_id="session-1",
                query="Hello",
                provider="glm",
            )
        )
        sentry_sdk.flush()

    items = [
        (item.headers["type"], item.payload.json)
        for envelope in envelopes
        for item in envelope.items
    ]
    errors = [payload for kind, payload in items if kind == "event"]
    assert client.attempts == 2
    assert outcome.status.value == ("failed" if exhausted else "completed")
    assert len(errors) == int(exhausted)
    if exhausted:
        assert errors[0]["tags"]["log_event"] == "vestry_loop_failed"
        assert errors[0]["level"] == "error"
        assert errors[0]["exception"]["values"][-1]["type"] == "OpenAIResponseError"
        assert any(
            "responses_provider_retry" in str(crumb)
            for crumb in errors[0]["breadcrumbs"]["values"]
        )
    spans = [
        span
        for kind, payload in items
        if kind == "transaction"
        for span in payload.get("spans", [])
    ]
    spans += [
        span for kind, payload in items if kind == "span" for span in payload["items"]
    ]

    def attributes(span):
        return span.get("data") or {
            key: value["value"] for key, value in span.get("attributes", {}).items()
        }

    attempts = [span for span in spans if "retry_attempt" in attributes(span)]
    assert len(attempts) == 2
    assert attributes(attempts[0])["error.type"] == "OpenAIResponseError"


@pytest.mark.asyncio
async def test_diagnostic_identity_is_operation_scoped_and_reuses_nested_snapshot(
    monkeypatch,
):
    from vestry.infrastructure.sentry_telemetry import (
        diagnostic_user_scope,
        resolve_diagnostic_user,
    )

    actor = "10000000-0000-4000-8000-000000000001"
    profile = SimpleNamespace(
        auth_user_id=actor, username="alice", display_name="Alice"
    )
    lookup = AsyncMock(return_value=profile)
    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: True
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_by_auth_user_id",
        lookup,
    )
    first = await resolve_diagnostic_user(actor)
    assert first == {"id": actor, "username": "alice", "name": "Alice"}
    with diagnostic_user_scope(first):
        assert await resolve_diagnostic_user(actor) == first
        assert lookup.await_count == 1
        with diagnostic_user_scope(None):
            assert await resolve_diagnostic_user("Bearer secret") is None
        with pytest.raises(asyncio.CancelledError), diagnostic_user_scope(None):
            raise asyncio.CancelledError
        assert await resolve_diagnostic_user(actor) == first
        # Long-lived workers can inherit a scope, but each job refreshes it.
        profile.display_name = "Updated during parent operation"
        refreshed = await resolve_diagnostic_user(actor, refresh=True)
        assert refreshed["name"] == "Updated during parent operation"
    # Profile changes are visible on the next operation, with no global cache.
    profile.display_name = "Alice renamed"
    assert (await resolve_diagnostic_user(actor))["name"] == "Alice renamed"
    assert lookup.await_count == 3
    lookup.side_effect = OSError("database unavailable")
    assert await resolve_diagnostic_user(actor) == {"id": actor}
    lookup.reset_mock()
    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: False
    )
    assert await resolve_diagnostic_user(actor) == {"id": actor}
    lookup.assert_not_awaited()
