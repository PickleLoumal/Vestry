import pytest
from pydantic import ValidationError

from vestry.presentation.schemas.agents import ChatStreamRequest
from vestry.presentation.schemas.ws import (
    CLIENT_OP_ADAPTER,
    LatencyObservationOpModel,
    SubscribeOp,
    UserTurnOpModel,
)


@pytest.mark.parametrize("model", [UserTurnOpModel, ChatStreamRequest])
def test_chat_query_accepts_twenty_thousand_characters(model) -> None:
    kwargs = {"query": "x" * 20_000}
    if model is UserTurnOpModel:
        kwargs["op"] = "user_turn"
        kwargs["model_profile_id"] = "glm-5.2-effort-high"

    model(**kwargs)


@pytest.mark.parametrize("model", [UserTurnOpModel, ChatStreamRequest])
def test_chat_query_rejects_more_than_twenty_thousand_characters(model) -> None:
    kwargs = {"query": "x" * 20_001}
    if model is UserTurnOpModel:
        kwargs["op"] = "user_turn"
        kwargs["model_profile_id"] = "glm-5.2-effort-high"

    with pytest.raises(ValidationError):
        model(**kwargs)


def test_ws_user_turn_accepts_canonical_model_profile() -> None:
    op = UserTurnOpModel(
        op="user_turn",
        query="hello",
        model_profile_id="glm-5.2-effort-max",
    )

    assert op.model_profile_id == "glm-5.2-effort-max"


def test_ws_accepts_browser_first_preview_paint_observation() -> None:
    op = CLIENT_OP_ADAPTER.validate_python(
        {
            "op": "latency_observation",
            "run_id": "run-1",
            "client_turn_id": "turn-1",
            "milestone": "browser_first_preview_paint",
            "elapsed_ms": 142.5,
        }
    )

    assert isinstance(op, LatencyObservationOpModel)
    assert op.elapsed_ms == 142.5


def test_ws_rejects_direct_item_approval_op() -> None:
    with pytest.raises(ValidationError):
        CLIENT_OP_ADAPTER.validate_python(
            {
                "op": "approve",
                "proposal_id": "single-proposal-is-not-a-resource",
            }
        )


def test_ws_subscribe_negotiates_work_activity_without_breaking_old_clients() -> None:
    legacy = SubscribeOp(op="subscribe", session_id="session-1")
    capable = SubscribeOp(
        op="subscribe",
        session_id="session-1",
        capabilities=("work_activity", "future_optional_event"),
    )

    assert legacy.capabilities == ()
    assert capable.capabilities == ("work_activity", "future_optional_event")


@pytest.mark.parametrize("model", [UserTurnOpModel, ChatStreamRequest])
def test_chat_mentions_accept_frontend_account_card_snapshot_fields(model) -> None:
    kwargs = {
        "query": "GLM 无法处理@工商银行 向 @京东白条 还款",
        "mentions": [
            {
                "type": "account",
                "id": "acct-icbc",
                "label_snapshot": "工商银行",
                "account_type": "asset",
                "currency_code": "CNY",
                "card_network": None,
                "card_last4": None,
            },
            {
                "type": "account",
                "id": "acct-jd",
                "label_snapshot": "京东白条",
                "account_type": "liability",
                "currency_code": "CNY",
                "card_network": "generic",
                "card_last4": "1234",
            },
        ],
    }
    if model is UserTurnOpModel:
        kwargs["op"] = "user_turn"
        kwargs["model_profile_id"] = "glm-5.2-effort-high"

    request = model(**kwargs)

    assert [mention.label_snapshot for mention in request.mentions] == [
        "工商银行",
        "京东白条",
    ]
    assert request.mentions[1].card_last4 == "1234"


def test_sse_chat_request_does_not_accept_glm_provider() -> None:
    with pytest.raises(ValidationError):
        ChatStreamRequest(query="hello", provider="glm")
