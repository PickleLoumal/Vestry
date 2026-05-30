from __future__ import annotations

import pytest
from pydantic import ValidationError

from vestry.runtime.transcript_items import (
    ContextCheckpointItem,
    ModelResponseItem,
    messages_from_response_items,
    response_item_from_message,
)


def test_response_item_from_message_builds_strict_model_message() -> None:
    item = response_item_from_message(
        role="user",
        content="那我最近有点财务焦虑怎么办",
        run_id="run-1",
    )

    assert item == ModelResponseItem(
        role="user",
        content="那我最近有点财务焦虑怎么办",
        run_id="run-1",
    )
    assert item.model_dump(mode="json", exclude_none=True) == {
        "type": "message",
        "role": "user",
        "content": "那我最近有点财务焦虑怎么办",
        "run_id": "run-1",
    }


def test_messages_from_response_items_projects_provider_messages() -> None:
    items = [
        response_item_from_message(role="user", content="u1", run_id="r1"),
        response_item_from_message(role="assistant", content="a1", run_id="r1"),
    ]

    assert messages_from_response_items(items) == [
        {"role": "user", "content": "u1"},
        {"role": "assistant", "content": "a1"},
    ]


def test_context_checkpoint_round_trips_replacement_history() -> None:
    replacement = [
        response_item_from_message(role="user", content="u2", run_id="r2"),
        response_item_from_message(
            role="assistant",
            content="summary",
            run_id="compact-r",
        ),
    ]

    checkpoint = ContextCheckpointItem(
        message="Summary of earlier conversation.",
        replacement_history=replacement,
        original_item_count=10,
        reason="token_budget",
        trigger="auto",
        created_for_run_id="run-compact",
    )

    dumped = checkpoint.model_dump(mode="json", exclude_none=True)
    assert dumped["type"] == "context_checkpoint"
    assert dumped["replacement_history"] == [
        {"type": "message", "role": "user", "content": "u2", "run_id": "r2"},
        {
            "type": "message",
            "role": "assistant",
            "content": "summary",
            "run_id": "compact-r",
        },
    ]
    assert ContextCheckpointItem.model_validate(dumped) == checkpoint


def test_response_items_reject_unknown_fields_and_roles() -> None:
    with pytest.raises(ValidationError):
        ModelResponseItem(role="developer", content="x")

    with pytest.raises(ValidationError):
        ModelResponseItem(role="user", content="x", unexpected=True)
