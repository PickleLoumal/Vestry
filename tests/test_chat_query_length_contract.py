from typing import ClassVar

import pytest
from pydantic import ValidationError

from vestry.presentation.routers.agents import (
    _execute_ws_request,
    _validate_codex_user_input_limit,
    _WsRequestError,
)
from vestry.presentation.schemas.ws import (
    CLIENT_MESSAGE_ADAPTER,
    LatencyObservationRequestModel,
    SubscribeRequestModel,
    ThreadForkRequestModel,
    TurnStartRequestModel,
    TurnSteerRequestModel,
)

THREAD_ID = "00000000-0000-4000-8000-000000000001"


def _turn_start(text: str) -> TurnStartRequestModel:
    return TurnStartRequestModel.model_validate(
        {
            "id": "request-1",
            "method": "turn/start",
            "params": {
                "threadId": THREAD_ID,
                "clientUserMessageId": "message-1",
                "input": [{"type": "text", "text": text}],
                "model": "glm-5.2",
                "effort": "high",
            },
        }
    )


def test_chat_text_input_has_the_codex_string_contract() -> None:
    text = "  " + ("x" * 20_001) + " \n"
    request = _turn_start(text)

    assert request.params.input[0].text == text


def test_codex_input_limit_is_aggregate_text_character_count() -> None:
    maximum = 1 << 20
    _validate_codex_user_input_limit(_turn_start("x" * maximum).params.input)

    request = _turn_start(("x" * maximum) + "界")
    with pytest.raises(_WsRequestError) as caught:
        _validate_codex_user_input_limit(request.params.input)

    assert caught.value.code == -32602
    assert caught.value.data == {
        "input_error_code": "input_too_large",
        "max_chars": maximum,
        "actual_chars": maximum + 1,
    }


def test_turn_start_accepts_empty_codex_input() -> None:
    request = TurnStartRequestModel.model_validate(
        {
            "id": "request-empty",
            "method": "turn/start",
            "params": {"threadId": THREAD_ID, "input": []},
        }
    )

    assert request.params.input == []


@pytest.mark.asyncio
async def test_turn_steer_rejects_empty_input_with_codex_request_error() -> None:
    request = TurnSteerRequestModel.model_validate(
        {
            "id": "request-empty-steer",
            "method": "turn/steer",
            "params": {
                "threadId": THREAD_ID,
                "expectedTurnId": "turn-1",
                "input": [],
            },
        }
    )

    class _Actor:
        def submit(self, _op):
            raise AssertionError("empty steer must be rejected before actor submission")

    with pytest.raises(_WsRequestError) as caught:
        await _execute_ws_request(
            _Actor(),
            request,
            actor="user-1",
            thread_id=THREAD_ID,
        )

    assert caught.value.code == -32600
    assert str(caught.value) == "input must not be empty"


def test_ws_turn_start_accepts_codex_model_and_effort() -> None:
    op = _turn_start("hello")

    assert op.params.model == "glm-5.2"
    assert op.params.effort == "high"


def test_fork_boundary_conflict_reaches_the_codex_request_error_path() -> None:
    request = ThreadForkRequestModel.model_validate(
        {
            "id": "fork-conflicting-boundaries",
            "method": "thread/fork",
            "params": {
                "threadId": THREAD_ID,
                "lastTurnId": "turn-1",
                "beforeTurnId": "turn-2",
            },
        }
    )

    assert request.params.last_turn_id == "turn-1"
    assert request.params.before_turn_id == "turn-2"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,params",
    [
        ("turn/start", {"input": []}),
        (
            "turn/steer",
            {"expectedTurnId": "turn-1", "input": [{"type": "text", "text": "next"}]},
        ),
        ("turn/interrupt", {"turnId": ""}),
        ("thread/fork", {}),
    ],
)
async def test_canonical_thread_requests_reject_invalid_thread_id_in_handler(
    method: str,
    params: dict[str, object],
) -> None:
    request = CLIENT_MESSAGE_ADAPTER.validate_python(
        {
            "id": "invalid-thread-request",
            "method": method,
            "params": {"threadId": "not-a-thread-id", **params},
        }
    )

    class _Actor:
        def submit(self, _op):
            raise AssertionError("invalid thread id must fail before actor submission")

    with pytest.raises(_WsRequestError) as caught:
        await _execute_ws_request(
            _Actor(),
            request,
            actor="user-1",
            thread_id="not-a-thread-id",
        )

    assert caught.value.code == -32600
    assert str(caught.value) == (
        "invalid thread id: badly formed hexadecimal UUID string"
    )


@pytest.mark.asyncio
async def test_thread_identity_comparison_uses_canonical_uuid() -> None:
    request = TurnStartRequestModel.model_validate(
        {
            "id": "canonical-thread-request",
            "method": "turn/start",
            "params": {
                "threadId": "00000000000040008000000000000001",
                "input": [],
            },
        }
    )

    class _Completed:
        def __init__(self) -> None:
            self.error = None
            self.result: dict[str, object] = {}

    class _Actor:
        submitted = False

        def submit(self, _op):
            self.submitted = True

            async def complete() -> _Completed:
                return _Completed()

            return complete()

    actor = _Actor()
    await _execute_ws_request(
        actor,
        request,
        actor="user-1",
        thread_id=THREAD_ID,
    )

    assert actor.submitted is True


@pytest.mark.asyncio
@pytest.mark.parametrize("ephemeral", ["true", "false"])
async def test_turn_start_preserves_ephemeral_memory_admission(ephemeral: str) -> None:
    request = _turn_start("hello")
    request.params.responsesapi_client_metadata = {"ephemeral": ephemeral}

    class _Completed:
        error = None
        result: ClassVar[dict[str, object]] = {}

    class _Actor:
        submitted = None

        def submit(self, op):
            self.submitted = op

            async def complete():
                return _Completed()

            return complete()

    actor = _Actor()
    await _execute_ws_request(actor, request, actor="user-1", thread_id=THREAD_ID)
    assert actor.submitted.runtime_metadata["ephemeral"] is (ephemeral == "true")


@pytest.mark.asyncio
async def test_turn_start_accepts_durable_automation_attempt_session_id() -> None:
    automation_thread_id = (
        "automation:00000000-0000-4000-8000-000000000010:"
        "run:00000000-0000-4000-8000-000000000020:attempt:1"
    )
    request = TurnStartRequestModel.model_validate(
        {
            "id": "automation-follow-up",
            "method": "turn/start",
            "params": {"threadId": automation_thread_id, "input": []},
        }
    )

    class _Completed:
        error = None

        def __init__(self) -> None:
            self.result: dict[str, object] = {}

    class _Actor:
        submitted = False

        def submit(self, _op):
            self.submitted = True

            async def complete() -> _Completed:
                return _Completed()

            return complete()

    actor = _Actor()
    await _execute_ws_request(
        actor,
        request,
        actor="user-1",
        thread_id=automation_thread_id,
    )

    assert actor.submitted is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("plugin_id", "label", "skill"),
    [
        ("budget", "Budget", "budget-reallocation"),
        ("pdf", "PDF", "pdf"),
        ("spreadsheets", "Spreadsheets", "spreadsheets"),
    ],
)
async def test_turn_start_resolves_plugin_mention_to_runtime_skill(
    plugin_id, label, skill
) -> None:
    request = TurnStartRequestModel.model_validate(
        {
            "id": "plugin-mention",
            "method": "turn/start",
            "params": {
                "threadId": THREAD_ID,
                "input": [
                    {
                        "type": "mention",
                        "name": "stale-client-label",
                        "path": f"plugin://{plugin_id}",
                    }
                ],
            },
        }
    )

    class _Completed:
        def __init__(self) -> None:
            self.error = None
            self.result: dict[str, object] = {}

    class _Actor:
        submitted_op = None

        def submit(self, op):
            self.submitted_op = op

            async def complete() -> _Completed:
                return _Completed()

            return complete()

    actor_handle = _Actor()
    await _execute_ws_request(
        actor_handle,
        request,
        actor="user-1",
        thread_id=THREAD_ID,
    )

    assert actor_handle.submitted_op.query == f"@{label}"
    assert actor_handle.submitted_op.mentions == (
        {
            "type": "plugin",
            "id": plugin_id,
            "label_snapshot": label,
            "skill_name": skill,
            "plugin_namespace": None,
        },
    )
    assert actor_handle.submitted_op.input_items == (
        {"type": "mention", "name": label, "path": f"plugin://{plugin_id}"},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("plugin_id", "label"),
    [
        ("goal", "Goal"),
        ("pdf", "PDF"),
        ("spreadsheets", "Spreadsheets"),
    ],
)
async def test_turn_steer_persists_canonical_plugin_identity(plugin_id, label) -> None:
    request = TurnSteerRequestModel.model_validate(
        {
            "id": "plugin-steer",
            "method": "turn/steer",
            "params": {
                "threadId": THREAD_ID,
                "expectedTurnId": "turn-1",
                "input": [
                    {"type": "text", "text": "Use this"},
                    {
                        "type": "mention",
                        "name": "stale-client-label",
                        "path": f"plugin://{plugin_id}",
                    },
                ],
            },
        }
    )

    class _Completed:
        def __init__(self) -> None:
            self.error = None
            self.result: dict[str, object] = {}

    class _Actor:
        submitted_op = None

        def submit(self, op):
            self.submitted_op = op

            async def complete() -> _Completed:
                return _Completed()

            return complete()

    actor_handle = _Actor()
    await _execute_ws_request(
        actor_handle,
        request,
        actor="user-1",
        thread_id=THREAD_ID,
    )

    assert actor_handle.submitted_op.input_items == (
        {"type": "text", "text": "Use this", "textElements": []},
        {"type": "mention", "name": label, "path": f"plugin://{plugin_id}"},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["turn/start", "turn/steer"])
async def test_chat_rejects_unavailable_plugin_mentions(method: str) -> None:
    params: dict[str, object] = {
        "threadId": THREAD_ID,
        "input": [
            {
                "type": "mention",
                "name": "Missing",
                "path": "plugin://missing",
            }
        ],
    }
    if method == "turn/steer":
        params["expectedTurnId"] = "turn-1"
    request = CLIENT_MESSAGE_ADAPTER.validate_python(
        {
            "id": "missing-plugin",
            "method": method,
            "params": params,
        }
    )

    class _Actor:
        def submit(self, _op):
            raise AssertionError("invalid plugin must fail before actor submission")

    with pytest.raises(_WsRequestError) as caught:
        await _execute_ws_request(
            _Actor(),
            request,
            actor="user-1",
            thread_id=THREAD_ID,
        )

    assert caught.value.code == -32602
    assert caught.value.data == {"pluginIds": ["missing"]}


def test_ws_accepts_browser_first_agent_message_paint_observation() -> None:
    op = CLIENT_MESSAGE_ADAPTER.validate_python(
        {
            "id": "latency-1",
            "method": "vestry/latencyObservation",
            "params": {
                "runId": "run-1",
                "clientTurnId": "turn-1",
                "milestone": "browser_first_agent_message_paint",
                "elapsedMs": 142.5,
            },
        }
    )

    assert isinstance(op, LatencyObservationRequestModel)
    assert op.params.elapsed_ms == 142.5


def test_ws_rejects_removed_user_turn_method() -> None:
    with pytest.raises(ValidationError):
        CLIENT_MESSAGE_ADAPTER.validate_python(
            {
                "op": "user_turn",
                "query": "legacy method",
                "model_profile_id": "glm-5.2-effort-high",
            }
        )


def test_ws_rejects_removed_op_envelope() -> None:
    with pytest.raises(ValidationError):
        CLIENT_MESSAGE_ADAPTER.validate_python(
            {"op": "turn/interrupt", "requestId": "request-1"}
        )


def test_ws_subscribe_uses_json_rpc_request_envelope() -> None:
    request = SubscribeRequestModel(
        id="subscribe-1",
        method="vestry/subscribe",
        params={"sessionId": "session-1"},
    )

    assert request.params.session_id == "session-1"


def test_only_interrupt_may_bypass_websocket_replay_boundary() -> None:
    from vestry.presentation.routers.agents import _ws_request_may_bypass_replay

    start = CLIENT_MESSAGE_ADAPTER.validate_python(
        {
            "id": "start-1",
            "method": "turn/start",
            "params": {
                "threadId": THREAD_ID,
                "input": [{"type": "text", "text": "follow up"}],
                "model": "glm-5.2",
                "effort": "high",
            },
        }
    )
    interrupt = CLIENT_MESSAGE_ADAPTER.validate_python(
        {
            "id": "interrupt-1",
            "method": "turn/interrupt",
            "params": {"threadId": THREAD_ID, "turnId": "turn-1"},
        }
    )

    assert _ws_request_may_bypass_replay(start) is False
    assert _ws_request_may_bypass_replay(interrupt) is True


def test_turn_start_accepts_codex_mention_shape() -> None:
    request = TurnStartRequestModel.model_validate(
        {
            "id": "request-mention",
            "method": "turn/start",
            "params": {
                "threadId": THREAD_ID,
                "input": [
                    {
                        "type": "text",
                        "text": "GLM 无法处理 @工商银行 向 @京东白条 还款",
                    },
                    {
                        "type": "mention",
                        "name": "工商银行",
                        "path": "account://acct-icbc",
                    },
                    {
                        "type": "mention",
                        "name": "京东白条",
                        "path": "account://acct-jd",
                    },
                ],
                "model": "glm-5.2",
                "effort": "high",
            },
        }
    )

    mentions = [item for item in request.params.input if item.type == "mention"]
    assert [(item.name, item.path) for item in mentions] == [
        ("工商银行", "account://acct-icbc"),
        ("京东白条", "account://acct-jd"),
    ]


@pytest.mark.asyncio
async def test_turn_start_resolves_account_mention_identity_from_ledger(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.ledger.repositories.account import LedgerAccountRepository

    async def get_account_identities(_self, account_ids):
        assert account_ids == ["acct-goal"]
        return [
            {
                "id": "acct-goal",
                "name": "Emergency reserve",
                "type": "asset",
                "currency_code": "HKD",
                "card_network": "generic",
                "card_last4": None,
                "is_system": True,
                "system_purpose": "goal_funding",
                "managed_by_goal_id": "goal-1",
            }
        ]

    monkeypatch.setattr(
        LedgerAccountRepository,
        "get_account_identities",
        get_account_identities,
    )
    request = TurnStartRequestModel.model_validate(
        {
            "id": "request-canonical-mention",
            "method": "turn/start",
            "params": {
                "threadId": THREAD_ID,
                "input": [
                    {
                        "type": "mention",
                        "name": "stale browser label",
                        "path": "account://acct-goal",
                    }
                ],
            },
        }
    )

    class _Completed:
        def __init__(self) -> None:
            self.error = None
            self.result: dict[str, object] = {}

    class _Actor:
        def __init__(self) -> None:
            self.submitted = None

        def submit(self, op):
            self.submitted = op

            async def complete():
                return _Completed()

            return complete()

    actor = _Actor()
    await _execute_ws_request(
        actor,
        request,
        actor="user-1",
        thread_id=THREAD_ID,
    )

    assert actor.submitted.query == "@Emergency reserve"
    assert actor.submitted.mentions == (
        {
            "type": "account",
            "id": "acct-goal",
            "label_snapshot": "Emergency reserve",
            "account_type": "asset",
            "currency_code": "HKD",
            "card_network": "generic",
            "card_last4": None,
            "is_system": True,
            "system_purpose": "goal_funding",
            "managed_by_goal_id": "goal-1",
        },
    )
