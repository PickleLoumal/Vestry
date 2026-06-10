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
