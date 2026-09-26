from tests.support.responses import assistant_message_events
# ruff: noqa: RUF001
"""Clarification repairs cross the same projection and resume seam as production."""

import json

import pytest

from tests.test_model_tool_loop import (
    _FakeResponsesClient,
    _runtime_tool_handler,
    _tool_snapshot,
)
from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseToolCall,
)
from vestry.orchestrator.ask_user_question import (
    ask_user_question_handler,
    normalize_ask_user_question_arguments,
)
from vestry.orchestrator.tool_policy import InMemoryToolPermissionStore
from vestry.orchestrator.tool_pool import build_vestry_loop_tool_pool_request
from vestry.orchestrator.tools.spec import (
    _ASK_USER_QUESTION_TOOL,
    _ask_user_question_tool_def,
)
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    RuntimeToolEnd,
    RuntimeToolPermissionRequest,
)


def question_args(text="这个账户的晚餐应该选哪个分类？"):
    return {
        "questions": [
            {
                "header": "分类",
                "question": text,
                "options": [
                    {"label": "社交", "description": "与朋友聚餐"},
                    {"label": "餐饮", "description": "个人用餐"},
                ],
            }
        ],
    }


@pytest.mark.parametrize(
    "text",
    [
        "这个账户的晚餐应该选哪个分类？",
        "Which category should I update?",
        "日期已确定，这个账户的交易应归哪个类别？",
        "账单写着‘何时付款？’，这笔消费选哪个分类？",
        (
            "These charges (105, 120, 300) share the account you specified; "
            "which statement should they reconcile to?"
        ),
    ],
)
def test_context_words_numbers_and_quoted_questions_are_not_decisions(text):
    out = normalize_ask_user_question_arguments(question_args(text))
    assert out["questions"][0]["question"] == text


@pytest.mark.asyncio
async def test_duplicate_option_repair_reaches_model_and_then_user_once():
    invalid = question_args("晚餐应该选哪个分类？")
    invalid["questions"][0]["options"][1]["label"] = "社交"
    client = _FakeResponsesClient(
        [
            [
                ResponseToolCall(
                    call_id="bad",
                    tool_name="ask_user_question",
                    arguments=json.dumps(invalid),
                ),
                ResponseCompleted(response_id="bad-response", usage={}),
            ],
            [
                ResponseToolCall(
                    call_id="fixed",
                    tool_name="ask_user_question",
                    arguments=json.dumps(question_args()),
                ),
                ResponseCompleted(response_id="fixed-response", usage={}),
            ],
            [
                *assistant_message_events("已收到分类选择。"),
                ResponseCompleted(response_id="answer", usage={}),
            ],
        ]
    )
    tool = _ask_user_question_tool_def(
        _ASK_USER_QUESTION_TOOL,
        handler=_runtime_tool_handler(ask_user_question_handler),
    )
    snapshot = _tool_snapshot(
        {tool.name: tool.handler},
        tool_defs=(tool,),
        request=build_vestry_loop_tool_pool_request(provider="glm", model="glm-5.2"),
    )
    permissions = InMemoryToolPermissionStore()
    events = []
    async for event in ModelToolLoop(
        client=client,
        tool_registry=snapshot,
        tool_permission_store=permissions,
    ).run(
        model="glm-5.2",
        input=[{"role": "user", "content": "晚餐的分类需要确认"}],
        metadata={
            "provider": "glm",
            "run_id": "repair",
            "session_id": "repair",
            "actor": "test",
            "original_query": "晚餐的分类需要确认",
        },
    ):
        events.append(event)
        if isinstance(event, RuntimeToolPermissionRequest):
            question_id = event.arguments["questions"][0]["question_id"]
            permissions.resolve(
                session_id="repair",
                actor="test",
                call_id=event.call_id,
                approved=True,
                answers={question_id: "社交"},
            )
    assert [
        e.call_id for e in events if isinstance(e, RuntimeToolPermissionRequest)
    ] == ["fixed"]
    error = json.loads(client.create_calls[1]["input"][0]["output"])
    assert error["retryable"] is True
    assert error["recovery"]["code"] == "duplicate_option_label"
    assert error["recovery"]["validation_path"] == "$.questions[0].options[1].label"
    assert "unavailable" not in error.values()
    bad = next(
        e for e in events if isinstance(e, RuntimeToolEnd) and e.call_id == "bad"
    )
    assert bad.outcome.handler_executed is False
    assert client.create_calls[2]["tool_choice"] != "none"
    answer = json.loads(client.create_calls[2]["input"][0]["output"])
    assert answer["answers"] == {question_args()["questions"][0]["question"]: "社交"}


@pytest.mark.asyncio
async def test_rewording_the_same_invalid_field_is_bounded_without_false_completion():
    streams = []
    for index, text in enumerate(
        ("晚餐选哪个分类？", "晚餐归什么类别？", "这笔聚餐是什么类别？")
    ):
        args = question_args(text)
        args["questions"][0]["options"][1]["label"] = "社交"
        streams.append(
            [
                ResponseToolCall(
                    call_id=f"invalid-{index}",
                    tool_name="ask_user_question",
                    arguments=json.dumps(args),
                ),
                ResponseCompleted(response_id=f"response-{index}", usage={}),
            ]
        )
    streams.append(
        [
            *assistant_message_events("记好了。"),
            ResponseCompleted(response_id="false-finish", usage={}),
        ]
    )
    client = _FakeResponsesClient(streams)
    tool = _ask_user_question_tool_def(
        _ASK_USER_QUESTION_TOOL,
        handler=_runtime_tool_handler(ask_user_question_handler),
    )
    snapshot = _tool_snapshot(
        {tool.name: tool.handler},
        tool_defs=(tool,),
        request=build_vestry_loop_tool_pool_request(provider="glm", model="glm-5.2"),
    )
    checkpoints = []

    async def checkpoint(state):
        checkpoints.append(state)

    with pytest.raises(RuntimeError, match="repeated invalid tool requests"):
        async for _ in ModelToolLoop(client=client, tool_registry=snapshot).run(
            model="glm-5.2",
            input=[{"role": "user", "content": "请记账"}],
            frontier_checkpoint_sink=checkpoint,
        ):
            pass
    assert len(client.create_calls) == 3
    assert all(call["tool_choice"] != "none" for call in client.create_calls)
    assert checkpoints[-1].next_input[0]["call_id"] == "invalid-2"


@pytest.mark.parametrize(
    ("field", "value", "path"),
    [
        ("header", 12, "$.questions[0].header"),
        ("question", "", "$.questions[0].question"),
        ("multiSelect", "false", "$.questions[0].multiSelect"),
        ("options", [], "$.questions[0].options"),
    ],
)
def test_structural_question_errors_identify_the_field_to_repair(field, value, path):
    from vestry.orchestrator.ask_user_question import ClarificationInputError

    args = question_args()
    args["questions"][0][field] = value
    with pytest.raises(ClarificationInputError) as caught:
        normalize_ask_user_question_arguments(args)
    assert caught.value.recovery["validation_path"] == path
    assert caught.value.recovery["instruction"]


def test_question_batch_size_is_bounded_before_permission():
    from vestry.orchestrator.ask_user_question import ClarificationInputError

    questions = [question_args(f"第{i}笔分类？")["questions"][0] for i in range(5)]
    with pytest.raises(ClarificationInputError) as caught:
        normalize_ask_user_question_arguments({"questions": questions})
    assert caught.value.recovery["validation_path"] == "$.questions"
    assert "1 and 4" in caught.value.recovery["instruction"]
