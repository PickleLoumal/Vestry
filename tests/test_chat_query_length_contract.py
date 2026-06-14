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
        provider_model="glm-5.1",
        provider_options={"thinking": True},
    )

    assert op.provider == "glm"
    assert op.provider_options == {"thinking": True}


def test_sse_chat_request_does_not_accept_glm_provider() -> None:
    with pytest.raises(ValidationError):
        ChatStreamRequest(query="hello", provider="glm")
