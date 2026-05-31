"""Model-visible rollout items persisted in ``chat_run_events``.

These contracts mirror the Codex rollout distinction between UI events and
provider-visible history. They are intentionally message-oriented, not
user/assistant turn pairs, so replay can rebuild the exact prompt stream.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from pydantic import Field

from vestry.runtime.contracts import PreservedText, RuntimeModel

ModelMessageRole = Literal["system", "user", "assistant"]


class ModelResponseItem(RuntimeModel):
    """One model-visible message item in a session rollout."""

    type: Literal["message"] = "message"
    role: ModelMessageRole
    content: PreservedText = Field(min_length=1)
    run_id: str | None = Field(default=None, min_length=1)
    response_id: str | None = Field(default=None, min_length=1)
    phase: str | None = Field(default=None, min_length=1)


class ContextCheckpointItem(RuntimeModel):
    """A compaction checkpoint with full replacement history."""

    type: Literal["context_checkpoint"] = "context_checkpoint"
    message: PreservedText = Field(min_length=1)
    replacement_history: list[ModelResponseItem]
    original_item_count: int = Field(ge=0)
    reason: str = Field(min_length=1)
    trigger: str = Field(min_length=1)
    created_for_run_id: str = Field(min_length=1)


def response_item_from_message(
    *,
    role: ModelMessageRole,
    content: str,
    run_id: str | None = None,
    response_id: str | None = None,
    phase: str | None = None,
) -> ModelResponseItem:
    """Build a strict rollout message from provider-ready role content."""

    return ModelResponseItem(
        role=role,
        content=content,
        run_id=run_id,
        response_id=response_id,
        phase=phase,
    )


def messages_from_response_items(
    items: Iterable[ModelResponseItem],
) -> list[dict[str, str]]:
    """Project rollout response items into Responses-loop role messages."""

    return [{"role": item.role, "content": item.content} for item in items]


__all__ = [
    "ContextCheckpointItem",
    "ModelMessageRole",
    "ModelResponseItem",
    "messages_from_response_items",
    "response_item_from_message",
]
