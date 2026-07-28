"""Model-visible rollout items persisted in ``chat_run_events``.

These contracts mirror the Codex rollout distinction between UI events and
provider-visible history. They are intentionally message-oriented, not
user/assistant turn pairs, so replay can rebuild the exact prompt stream.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Annotated, Literal, TypeAlias

from pydantic import Field, TypeAdapter

from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.runtime.contracts import PreservedText, RuntimeModel

ModelMessageRole = Literal["system", "user", "assistant"]
ModelMessagePhase = Literal["commentary", "final_answer"]


class ModelResponseItem(RuntimeModel):
    """One model-visible message item in a session rollout."""

    type: Literal["message"] = "message"
    role: ModelMessageRole
    content: PreservedText = Field(min_length=1)
    run_id: str | None = Field(default=None, min_length=1)
    response_id: str | None = Field(default=None, min_length=1)
    phase: ModelMessagePhase | None = None
    item_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)


class ModelFunctionCallItem(RuntimeModel):
    """One canonical provider-visible function call."""

    type: Literal["function_call"] = "function_call"
    call_id: str = Field(min_length=1)
    wire_tool_name: str = Field(min_length=1)
    effective_tool_name: str = Field(min_length=1)
    tool_ref: str = Field(min_length=3)
    arguments: PreservedText = Field(min_length=1)
    run_id: str | None = Field(default=None, min_length=1)
    response_id: str | None = Field(default=None, min_length=1)
    item_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)


class ModelFunctionCallOutputItem(RuntimeModel):
    """One canonical provider-visible output paired to a function call."""

    type: Literal["function_call_output"] = "function_call_output"
    call_id: str = Field(min_length=1)
    output: PreservedText = Field(min_length=1)
    run_id: str | None = Field(default=None, min_length=1)
    response_id: str | None = Field(default=None, min_length=1)
    item_id: str | None = Field(default=None, min_length=1)
    output_index: int | None = Field(default=None, ge=0)
    provider_turn: int | None = Field(default=None, ge=0)


ModelRolloutItem: TypeAlias = Annotated[
    ModelResponseItem | ModelFunctionCallItem | ModelFunctionCallOutputItem,
    Field(discriminator="type"),
]
_ROLLOUT_ITEM_ADAPTER = TypeAdapter(ModelRolloutItem)


class ContextCheckpointItem(RuntimeModel):
    """A compaction checkpoint with full replacement history."""

    type: Literal["context_checkpoint"] = "context_checkpoint"
    message: PreservedText = Field(min_length=1)
    replacement_history: list[ModelRolloutItem]
    original_item_count: int = Field(ge=0)
    reason: str = Field(min_length=1)
    trigger: str = Field(min_length=1)
    created_for_run_id: str = Field(min_length=1)


class AttributionFrontierItem(RuntimeModel):
    """Private cross-turn Evidence frontier for one completed tool run."""

    type: Literal["attribution_frontier"] = "attribution_frontier"
    run_id: str = Field(min_length=1)
    snapshot: AttributionRunSnapshot


def response_item_from_message(
    *,
    role: ModelMessageRole,
    content: str,
    run_id: str | None = None,
    response_id: str | None = None,
    phase: ModelMessagePhase | None = None,
    item_id: str | None = None,
    output_index: int | None = None,
    provider_turn: int | None = None,
) -> ModelResponseItem:
    """Build a strict rollout message from provider-ready role content."""

    return ModelResponseItem(
        role=role,
        content=content,
        run_id=run_id,
        response_id=response_id,
        phase=phase,
        item_id=item_id,
        output_index=output_index,
        provider_turn=provider_turn,
    )


def response_item_from_function_call(
    *,
    call_id: str,
    wire_tool_name: str,
    effective_tool_name: str,
    tool_ref: str,
    arguments: str,
    run_id: str | None = None,
    response_id: str | None = None,
    item_id: str | None = None,
    output_index: int | None = None,
    provider_turn: int | None = None,
) -> ModelFunctionCallItem:
    """Build a lossless canonical function-call transcript item."""

    return ModelFunctionCallItem(
        call_id=call_id,
        wire_tool_name=wire_tool_name,
        effective_tool_name=effective_tool_name,
        tool_ref=tool_ref,
        arguments=arguments,
        run_id=run_id,
        response_id=response_id,
        item_id=item_id,
        output_index=output_index,
        provider_turn=provider_turn,
    )


def response_item_from_function_call_output(
    *,
    call_id: str,
    output: str,
    run_id: str | None = None,
    response_id: str | None = None,
    item_id: str | None = None,
    output_index: int | None = None,
    provider_turn: int | None = None,
) -> ModelFunctionCallOutputItem:
    """Build a canonical function-call-output transcript item."""

    return ModelFunctionCallOutputItem(
        call_id=call_id,
        output=output,
        run_id=run_id,
        response_id=response_id,
        item_id=item_id,
        output_index=output_index,
        provider_turn=provider_turn,
    )


def validate_response_item(value: object) -> ModelRolloutItem:
    """Validate one persisted transcript item through the discriminated union."""

    return _ROLLOUT_ITEM_ADAPTER.validate_python(value)


def messages_from_response_items(
    items: Iterable[ModelRolloutItem],
) -> list[dict[str, str]]:
    """Project only message items for legacy role/content consumers."""

    return [
        {"role": item.role, "content": item.content}
        for item in items
        if isinstance(item, ModelResponseItem)
    ]


def provider_input_from_response_items(
    items: Iterable[ModelRolloutItem],
) -> list[dict[str, object]]:
    """Project typed rollout items into the canonical Responses input shape."""

    provider_input: list[dict[str, object]] = []
    for item in items:
        if isinstance(item, ModelResponseItem):
            message: dict[str, object] = {
                "type": "message",
                "role": item.role,
                "content": item.content,
            }
            if item.phase is not None:
                message["phase"] = item.phase
            provider_input.append(message)
            continue
        if isinstance(item, ModelFunctionCallItem):
            provider_input.append(
                {
                    "type": "function_call",
                    "call_id": item.call_id,
                "name": item.wire_tool_name,
                    "arguments": item.arguments,
                }
            )
            continue
        provider_input.append(
            {
                "type": "function_call_output",
                "call_id": item.call_id,
                "output": item.output,
            }
        )
    return provider_input


__all__ = [
    "AttributionFrontierItem",
    "ContextCheckpointItem",
    "ModelFunctionCallItem",
    "ModelFunctionCallOutputItem",
    "ModelMessagePhase",
    "ModelMessageRole",
    "ModelResponseItem",
    "ModelRolloutItem",
    "messages_from_response_items",
    "provider_input_from_response_items",
    "response_item_from_function_call",
    "response_item_from_function_call_output",
    "response_item_from_message",
    "validate_response_item",
]
