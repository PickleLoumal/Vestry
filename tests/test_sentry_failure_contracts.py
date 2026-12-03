"""Failure contracts over real SDK envelopes, native HTTP causes and durable jobs."""

import asyncio
import importlib
import json
import logging
from contextlib import contextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
import sentry_sdk
import structlog
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.transport import Transport

from vestry.desktop.sentry import enrich_sentry_event
from vestry.logging import _wrap_for_formatter
from vestry.runtime.chat_turn_control import ChatReplaySnapshot


@contextmanager
def envelopes(monkeypatch, *modules):
    sent = []

    class Capture(Transport):
        def capture_envelope(self, envelope):
            sent.append(envelope)

    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: True
    )
    for name in modules:
        raw = logging.getLogger(name)
        raw.setLevel(logging.INFO)
        monkeypatch.setattr(
            name + ".logger",
            structlog.wrap_logger(raw, processors=[_wrap_for_formatter]),
        )
    with sentry_sdk.init(
        dsn="https://public@example.com/1",
        transport=Capture,
        default_integrations=False,
        integrations=[LoggingIntegration(sentry_logs_level=None)],
        before_send=enrich_sentry_event,
        send_client_reports=True,
        include_local_variables=False,
    ):
        yield sent
        sentry_sdk.flush()


def events(sent):
    return [
        item.payload.json
        for envelope in sent
        for item in envelope.items
        if item.headers["type"] == "event"
    ]


@pytest.mark.asyncio
async def test_ws_request_reports_its_original_exception_once_and_returns_safe_error(
    monkeypatch,
):
    from vestry.presentation.routers import agents
    from vestry.runtime.session_actor import SessionSubscriber

    failure = KeyError("original storage error")
    monkeypatch.setattr(agents, "_execute_ws_request", AsyncMock(side_effect=failure))
    subscriber = SessionSubscriber()
    request = SimpleNamespace(id="request-1", method="thread/turns/list")
    with envelopes(monkeypatch, "vestry.presentation.routers.agents") as sent:
        await agents._process_ws_request(
            None,
            subscriber,
            request,
            actor="owner",
            thread_id="session-1",
            workspace_service=None,
        )
    (event,) = events(sent)
    assert event["exception"]["values"][-1]["type"] == "KeyError"
    assert event["tags"]["session_id"] == "session-1"
    assert event["tags"]["request_id"] == "request-1"
    assert event["contexts"]["log"]["method"] == "thread/turns/list"
    assert subscriber.responses.get_nowait() == {
        "id": "request-1",
        "error": {
            "message": "Chat request failed",
            "code": -32603,
            "data": {"code": "INTERNAL_ERROR"},
        },
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure_type,retryable", [(ValueError, False), (ConnectionError, True)]
)
async def test_history_bootstrap_reports_only_the_permanent_original_failure(
    monkeypatch, failure_type, retryable
):
    from vestry.application.services.session_history import RuntimeSessionHistoryBackend
    from vestry.presentation.routers.agents import _bootstrap_ws_send_loop

    failure = failure_type("Cannot read turn sidecar")
    failure.add_note("interaction_id=turn-1")
    history = RuntimeSessionHistoryBackend(
        SimpleNamespace(retrieve_turn_sidecars=AsyncMock(side_effect=failure))
    )

    async def pages(**_kwargs):
        for page in ():
            yield page

    actor = SimpleNamespace(
        replay_snapshot=AsyncMock(
            return_value=ChatReplaySnapshot(
                through_sequence=0,
                visible_turn_ids=("turn-1",),
                active_turn_id=None,
            )
        ),
        fetch_replay_pages=pages,
    )
    socket = SimpleNamespace(send_json=AsyncMock(), close=AsyncMock())
    ready = asyncio.Event()
    with envelopes(
        monkeypatch,
        "vestry.application.services.session_history",
        "vestry.presentation.routers.agents",
    ) as sent:
        await _bootstrap_ws_send_loop(
            socket,
            actor,
            None,
            session_id="session-1",
            analysis_service=history,
            actor="owner",
            after_seq=0,
            subscribe_request_id="subscribe-1",
            ready=ready,
        )
    captured = events(sent)
    assert len(captured) == int(not retryable)
    if not retryable:
        event = captured[0]
        assert event["exception"]["values"][-1]["type"] == failure_type.__name__
        assert event["tags"]["session_id"] == "session-1"
        assert event["tags"]["request_id"] == "subscribe-1"
        assert "notes" not in event["exception"]["values"][-1]
        assert event["contexts"]["log"]["method"] == "vestry/subscribe"
    socket.send_json.assert_awaited_once_with(
        {
            "id": "subscribe-1",
            "error": {
                "code": -32603,
                "message": "Chat session bootstrap failed",
                "data": {
                    "code": "CHAT_BOOTSTRAP_FAILED",
                    "retryable": retryable,
                    "stage": "hydrate_sidecars",
                    "failure_type": failure_type.__name__,
                },
            },
        }
    )
    socket.close.assert_awaited_once_with(code=1011 if retryable else 4400)
    assert ready.is_set()


def test_embedded_psql_failure_reports_sqlstate_without_copying_statement_or_output(
    monkeypatch, tmp_path
):
    from vestry.desktop.embedded_pg import (
        EmbeddedPostgres,
        EmbeddedPostgresError,
        PostgresRuntime,
    )

    sql = "SELECT " + "'statement evidence'," * 40 + "'FINAL_SQL_CANARY'"
    native = SimpleNamespace(
        returncode=1,
        stdout="FULL_STDOUT",
        stderr="ERROR:  55006: pending trigger events\nLINE 2: FULL_STDERR",
    )
    monkeypatch.setattr(
        "vestry.desktop.embedded_pg.subprocess.run", lambda *_a, **_k: native
    )
    postgres = object.__new__(EmbeddedPostgres)
    postgres.bin_dir = tmp_path
    runtime = PostgresRuntime("127.0.0.1", 5434, "test", "", tmp_path, tmp_path, False)
    with pytest.raises(EmbeddedPostgresError) as caught:
        postgres._run_psql(runtime, "test", sql)
    assert caught.value.sqlstate == "55006"
    assert "pending trigger events" in str(caught.value)
    assert not {"sql", "stdout", "stderr"}.intersection(vars(caught.value))
    assert not any(
        value in str(caught.value)
        for value in ("FINAL_SQL_CANARY", "FULL_STDOUT", "FULL_STDERR")
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name", ["analysis_exec", "analysis_write"])
async def test_failed_command_keeps_execution_evidence_in_one_sdk_diagnostic(
    monkeypatch, tool_name
):
    from tests.orchestrator.test_tool_scheduler import _buffered_call
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
    from vestry.orchestrator.tool_scheduler import ToolSchedulerV2

    command = "python -c 'raise ValueError(\"invalid input\")'"
    stderr = {
        "text": "Traceback\n" + "error detail\n" * 2000 + "FINAL_STDERR",
        "omitted_bytes": 0,
    }

    async def handler(_arguments, *, call_id):
        assert call_id == "call-failed"
        return {
            "error": True,
            "error_code": "command_execution_failed",
            "summary": "Command failed; inspect its output and revise the command.",
            "command": command,
            "exit_code": 1,
            "execution_id": "execution-failed",
            "workdir": "/analysis/workspace",
            "shell": "/bin/zsh",
            "stderr": stderr,
            "stdout": {"text": "Before failure", "omitted_bytes": 0},
            "ledger_results": [{"description": "RESULT_ONLY_CANARY"}],
        }

    with envelopes(monkeypatch, "vestry.orchestrator.tool_scheduler") as sent:
        await ToolSchedulerV2(tool_runtime_state=ToolRuntimeState()).execute_turn(
            (
                _buffered_call(
                    index=0,
                    call_id="call-failed",
                    tool_name=tool_name,
                    handler=handler,
                    arguments={"session_id": 42},
                ),
            ),
            session_id="chat-failed",
        )
    captured = events(sent)
    assert len(captured) == 1
    attachments = [
        item
        for envelope in sent
        for item in envelope.items
        if item.headers["type"] == "attachment"
    ]
    assert attachments == []
    assert captured[0]["tags"]["call_id"] == "call-failed"
    assert not any(
        value in json.dumps(captured)
        for value in (command, "FINAL_STDERR", "RESULT_ONLY_CANARY")
    )


@pytest.mark.asyncio
async def test_snapshot_timeout_keeps_storage_stage_and_deadline_without_input(
    monkeypatch,
):
    from vestry.attribution.source_snapshot import (
        ToolResultSnapshot,
        persist_tool_result_snapshot_with_retry,
    )

    snapshot = ToolResultSnapshot.capture(
        interaction_id="run-snapshot",
        user_id="actor",
        session_id="session-snapshot",
        run_id="run-snapshot",
        call_id="call-snapshot",
        tool_name="ledger_transactions_query",
        arguments={"category_id": "category-canary"},
        payload={"transactions": [{"description": "FULL_ROW_CANARY"}]},
    )

    async def hung(_snapshot):
        await asyncio.Event().wait()

    with envelopes(monkeypatch, "vestry.attribution.source_snapshot") as sent:
        result = await persist_tool_result_snapshot_with_retry(
            snapshot,
            save_snapshot=hung,
            retry_delays=(),
            attempt_timeout_seconds=0.01,
        )
    assert result.status == "missing"
    event = events(sent)[0]
    diagnostic = event["contexts"]["log"]
    assert diagnostic["stage"] == "snapshot_persistence"
    assert diagnostic["attempt_timeout_seconds"] == 0.01
    assert "snapshot" not in diagnostic
    assert "category-canary" not in json.dumps(event)
    assert event["tags"]["stage"] == "snapshot_persistence"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 403, 429, 529, 500])
async def test_typesafe_status_and_identity_survive_without_raw_request_or_response(
    monkeypatch, status
):
    from vestry.infrastructure.clients.typesafe import (
        ChoiceQuestion,
        TypeSafeClient,
        TypeSafeError,
    )
    from vestry.runtime.provider_credentials import provider_credentials_scope

    body = {"error": {"message": "native reason", "body": "upstream-specific evidence"}}
    client = TypeSafeClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                status,
                json=body,
                headers={"X-Request-ID": "jev-request", "Retry-After": "5"},
            )
        )
    )
    with (
        envelopes(monkeypatch) as sent,
        provider_credentials_scope({"typesafe": "test"}),
    ):
        sentry_sdk.set_tag("provider", "deepseek")
        sentry_sdk.set_tag("model", "authoring-model")
        try:
            await client.evaluate(
                model="jev-1.13.0",
                state={"facts": ["original fact"]},
                questions={
                    "selection": ChoiceQuestion(
                        instructions="Select", criteria={"a": "fact", "b": "other"}
                    )
                },
            )
        except TypeSafeError as exc:
            assert isinstance(exc.__cause__, httpx.HTTPStatusError)
            sentry_sdk.capture_exception(exc)
        else:
            pytest.fail("Expected upstream failure")
    event = events(sent)[0]
    assert event["tags"]["provider"] == "typesafe"
    assert event["tags"]["model"] == "jev-1.13.0"
    assert event["tags"]["http_status"] == status
    assert event["tags"]["provider_request_id"] == "jev-request"
    assert "original fact" not in json.dumps(event)
    assert event["exception"]["values"][0]["stacktrace"]["frames"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider,class_name,model",
    [
        ("qwen", "QwenResponsesClient", "qwen3-max"),
        ("glm", "GLMResponsesClient", "glm-5.2"),
        ("gemini", "GeminiResponsesClient", "gemini-2.5-pro"),
        ("xai", "XAIResponsesClient", "grok-4"),
    ],
)
async def test_provider_stream_failures_report_identity_without_response_body(
    monkeypatch,
    provider,
    class_name,
    model,
):
    module = importlib.import_module(
        f"vestry.infrastructure.clients.{provider}_responses"
    )
    client = getattr(module, class_name)(
        api_key="test", base_url="https://example.com/v1"
    )
    if provider == "glm":
        monkeypatch.setattr(
            module, "mark_provider_usage_attempt_uncertain", AsyncMock()
        )
        monkeypatch.setattr(
            module,
            "start_provider_usage_attempt",
            AsyncMock(
                return_value=SimpleNamespace(
                    fallback_provider_request_id="diagnostic-test-attempt",
                    request_started_at=datetime(2026, 10, 6, tzinfo=UTC),
                )
            ),
        )
    body = {"error": {"message": "evidence" * 1000 + "FINAL_CANARY"}}
    async with httpx.AsyncClient(
        base_url="https://example.com/v1",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                429,
                stream=httpx.ByteStream(json.dumps(body).encode()),
                headers={"X-Request-ID": "request-native"},
            )
        ),
    ) as native:
        client._http = native
        with envelopes(monkeypatch) as sent:
            try:
                response = await client.create(
                    model=model,
                    input=[{"role": "user", "content": "input canary"}],
                    stream=True,
                )
                async for _ in response:
                    pass
            except httpx.HTTPStatusError as exc:
                assert exc.response.is_closed
                sentry_sdk.capture_exception(exc)
            else:
                pytest.fail("Expected native streamed HTTP failure")
    event = events(sent)[0]
    assert event["tags"]["provider_request_id"] == "request-native"
    assert event["tags"]["provider"] == provider
    assert "input canary" not in json.dumps(event)


def test_exception_group_survives_without_attaching_large_body(monkeypatch):
    child = ValueError("invalid JSON at byte 28")
    child.add_note("run_id=child-run path=life stage=authoring_validation")
    child.diagnostics = {
        "body": "evidence-" * 100000 + "FINAL_CANARY",
        "request_headers": {"Authorization": "Bearer " + "SESSION_" + "CANARY"},
    }
    with envelopes(monkeypatch) as sent:
        try:
            raise ExceptionGroup(
                "research failed", [child, TimeoutError("JEV timed out")]
            )
        except ExceptionGroup as exc:
            sentry_sdk.capture_exception(exc)
    event = events(sent)[0]
    items = [
        item
        for envelope in sent
        for item in envelope.items
        if item.headers["type"] == "attachment"
    ]
    assert not items
    assert {item["type"] for item in event["exception"]["values"]} == {
        "ExceptionGroup",
        "ValueError",
        "TimeoutError",
    }
    assert "FINAL_CANARY" not in json.dumps(event)
    assert "SESSION_CANARY" not in json.dumps(event)


@pytest.mark.asyncio
async def test_memory_invalid_json_retains_stream_assembly_and_durable_failure(
    monkeypatch, tmp_path
):
    import vestry.memories.service as module
    from vestry.infrastructure.clients.responses_types import (
        ResponseAssistantMessageDelta,
        ResponseAssistantMessageDone,
        ResponseCompleted,
    )
    from vestry.memories.config import MemoryConfig
    from vestry.memories.service import Memories

    actor = "10000000-0000-4000-8000-000000000001"
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_by_auth_user_id",
        AsyncMock(
            return_value=SimpleNamespace(
                auth_user_id=actor, username="alice", display_name="Alice Chen"
            )
        ),
    )
    monkeypatch.setattr(
        module, "load_actor_provider_credentials", AsyncMock(return_value={})
    )

    async def stream(**_kwargs):
        yield ResponseAssistantMessageDelta(
            item_id="m", output_index=0, text='{"broken":', phase="final_answer"
        )
        yield ResponseAssistantMessageDelta(
            item_id="m", output_index=0, text="INVALID}", phase="final_answer"
        )
        yield ResponseAssistantMessageDone(
            item_id="m",
            output_index=0,
            text='{"complete":"different"}',
            phase="final_answer",
        )
        yield ResponseCompleted(
            response_id="response-123", usage={}, terminal_status="completed"
        )

    service = Memories(
        root=tmp_path,
        runtime=SimpleNamespace(get_user_model_preferences=AsyncMock(return_value={})),
        control=None,
        providers=SimpleNamespace(resolve=lambda **_: SimpleNamespace(model_info=None)),
        config=MemoryConfig(),
        parent_policy="disabled",
    )
    monkeypatch.setattr(
        module,
        "resolve_provider_client",
        lambda *_, **__: (
            SimpleNamespace(create=AsyncMock(side_effect=lambda **_: stream())),
            SimpleNamespace(provider="deepseek", model="memory-model"),
        ),
    )
    monkeypatch.setattr(
        service,
        "history",
        lambda _: SimpleNamespace(
            export=AsyncMock(
                return_value=[
                    {
                        "type": "message",
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": "Remember this preference"}
                        ],
                    }
                ]
            )
        ),
    )
    store = service.store(actor)
    claim = store.claim_stage1("thread", "worker", 1, max_running_jobs=1)
    assert claim.status == "claimed"
    with envelopes(monkeypatch, "vestry.memories.service") as sent:
        await service._extract(
            actor,
            {
                "thread_id": "thread",
                "rollout_path": "source.jsonl",
                "cwd": "/",
                "git_branch": None,
                "source_updated_at": 1,
            },
            claim.ownership_token,
        )
    event = events(sent)[0]
    assert event["user"] == {"id": actor, "username": "alice", "name": "Alice Chen"}
    assert "diagnostics" not in event["contexts"]["log"]
    assert "INVALID}" not in json.dumps(event)
    assert event["tags"]["model"] == "memory-model"
    with store.transaction() as db:
        row = db.execute(
            "SELECT status, last_error FROM jobs WHERE job_key = ?", ("thread",)
        ).fetchone()
    assert row["status"] == "error"
    assert "Invalid JSON" in row["last_error"]


@pytest.mark.asyncio
async def test_suggestion_failed_research_preserves_run_error_and_child_identity(
    monkeypatch,
):
    from vestry.application.services.chat_suggestions import ChatSuggestionService
    from vestry.presentation.dependencies import providers
    from vestry.runtime import model_routing, provider_credentials
    from vestry.runtime.loop.models import RunError, TurnStatus

    binding = SimpleNamespace(provider="deepseek", model="research-model", mode=None)
    monkeypatch.setattr(model_routing, "resolve", lambda *_args, **_kwargs: binding)
    monkeypatch.setattr(
        model_routing,
        "resolve_provider_client",
        lambda *_args, **_kwargs: (object(), binding),
    )
    monkeypatch.setattr(
        provider_credentials,
        "load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )
    monkeypatch.setattr(
        providers,
        "get_analysis_workspace_service",
        lambda: SimpleNamespace(delete_session_data=AsyncMock()),
    )
    monkeypatch.setattr(providers, "get_provider_registry", lambda: object())
    result = SimpleNamespace(
        status=TurnStatus.FAILED,
        output=None,
        error=RunError(
            code="AGENT_FAILED",
            message="Provider rejected financial_health",
            details={"tool": "financial_health", "field": "source"},
        ),
    )
    monkeypatch.setattr(
        providers,
        "prepare_execution_runtime",
        AsyncMock(return_value=SimpleNamespace(invoke=AsyncMock(return_value=result))),
    )
    service = ChatSuggestionService(None, SimpleNamespace())
    with (
        envelopes(monkeypatch, "vestry.application.services.chat_suggestions") as sent,
        pytest.raises(RuntimeError, match="financial_health"),
    ):
        await service._research_path(
            "actor",
            {
                "date": "2026-10-03",
                "ledger_id": None,
                "preferences": {"prompt": "Find useful next actions", "sources": []},
            },
            None,
            "Asia/Hong_Kong",
            {},
            "life",
        )
    event = events(sent)[0]
    assert event["tags"]["run_id"]
    assert event["tags"]["stage"] == "research"
    assert "Provider rejected financial_health" not in json.dumps(event)
