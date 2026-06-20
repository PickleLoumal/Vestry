import pytest
from pydantic import ValidationError

from vestry.presentation.schemas.agents import ChatStreamRequest
from vestry.presentation.schemas.ws import UserTurnOpModel


@pytest.mark.parametrize("model", [UserTurnOpModel, ChatStreamRequest])
def test_chat_query_accepts_twenty_thousand_characters(model) -> None:
    kwargs = {"query": "x" * 20_000}
    if model is UserTurnOpModel:
        kwargs["op"] = "user_turn"

    model(**kwargs)


@pytest.mark.parametrize("model", [UserTurnOpModel, ChatStreamRequest])
def test_chat_query_rejects_more_than_twenty_thousand_characters(model) -> None:
    kwargs = {"query": "x" * 20_001}
    if model is UserTurnOpModel:
        kwargs["op"] = "user_turn"

    with pytest.raises(ValidationError):
        model(**kwargs)


def test_ws_user_turn_accepts_glm_provider_options() -> None:
    op = UserTurnOpModel(
        op="user_turn",
        query="hello",
        provider="glm",
        provider_model="glm-5.2",
        provider_options={"thinking": True, "reasoning_effort": "max"},
    )

    assert op.provider == "glm"
    assert op.provider_options == {"thinking": True, "reasoning_effort": "max"}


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
                "subtype": None,
                "currency_code": "CNY",
                "card_network": None,
                "card_last4": None,
            },
            {
                "type": "account",
                "id": "acct-jd",
                "label_snapshot": "京东白条",
                "account_type": "liability",
                "subtype": "credit_card",
                "currency_code": "CNY",
                "card_network": "generic",
                "card_last4": "1234",
            },
        ],
    }
    if model is UserTurnOpModel:
        kwargs["op"] = "user_turn"

    request = model(**kwargs)

    assert [mention.label_snapshot for mention in request.mentions] == [
        "工商银行",
        "京东白条",
    ]
    assert request.mentions[1].card_last4 == "1234"


def test_sse_chat_request_does_not_accept_glm_provider() -> None:
    with pytest.raises(ValidationError):
        ChatStreamRequest(query="hello", provider="glm")
