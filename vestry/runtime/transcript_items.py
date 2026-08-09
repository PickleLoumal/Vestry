"""Model-visible rollout items persisted in ``chat_run_events``.

These contracts mirror the Codex rollout distinction between UI events and
provider-visible history. They are intentionally message-oriented, not
user/assistant turn pairs, so replay can rebuild the exact prompt stream.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Annotated, Literal, TypeAlias

from pydantic import Field, TypeAdapter

from vestry.attribution.contracts import (
    AnswerBlock,
    AnswerDocument,
    ArtifactRefBlock,
    AttributionRunSnapshot,
    BlockquoteBlock,
    ListBlock,
    ProposalRefBlock,
)
from vestry.runtime.contracts import PreservedText, RuntimeModel

ModelMessageRole = Literal["system", "user", "assistant"]
ModelMessagePhase = Literal["commentary", "final_answer"]
_CODEX_INTERNAL_CONTEXT_START = "<codex_internal_context"
_CODEX_INTERNAL_CONTEXT_SOURCE_START = ' source="'
_CODEX_INTERNAL_CONTEXT_SOURCE_END = '">'
_CODEX_INTERNAL_CONTEXT_END = "</codex_internal_context>"


class ModelResponseItem(RuntimeModel):
    """One model-visible message item in a session rollout."""

    type: Literal["message"] = "message"
    role: ModelMessageRole
    content: PreservedText = Field(min_length=1)
    run_id: str | None = Field(default=None, min_length=1)
    client_user_message_id: str | None = Field(default=None, min_length=1)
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
    client_user_message_id: str | None = None,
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
        client_user_message_id=client_user_message_id,
        response_id=response_id,
        phase=phase,
        item_id=item_id,
        output_index=output_index,
        provider_turn=provider_turn,
    )


def contextual_user_message(
    *,
    source: str,
    content: str,
) -> dict[str, str]:
    """Build one provider-compatible runtime context fragment.

    Codex serializes runtime-owned context through canonical tagged user
    fragments, then classifies those fragments before treating a message as a
    real user turn. Vestry uses the same boundary so runtime messages never
    participate in intent selection.
    """

    if not _is_valid_internal_context_source(source):
        raise ValueError(
            "contextual user-message source must match [a-z][a-z0-9_]*"
        )
    return {
        "role": "user",
        "content": (
            f'<codex_internal_context source="{source}">\n'
            f"{content}\n"
            f"{_CODEX_INTERNAL_CONTEXT_END}"
        ),
    }


def _is_valid_internal_context_source(source: str) -> bool:
    if not source or not ("a" <= source[0] <= "z"):
        return False
    return all(
        ("a" <= char <= "z") or ("0" <= char <= "9") or char == "_"
        for char in source[1:]
    )


def is_contextual_user_message(item: Mapping[str, object]) -> bool:
    """Return whether a provider user-role item is runtime-owned context."""

    if item.get("role") != "user":
        return False
    content = item.get("content")
    if not isinstance(content, str):
        return False
    normalized = content.strip()
    if not normalized.startswith(_CODEX_INTERNAL_CONTEXT_START):
        return False
    rest = normalized[len(_CODEX_INTERNAL_CONTEXT_START) :]
    if not rest.startswith(_CODEX_INTERNAL_CONTEXT_SOURCE_START):
        return False
    source_and_body = rest[len(_CODEX_INTERNAL_CONTEXT_SOURCE_START) :]
    source, separator, body_and_close = source_and_body.partition(
        _CODEX_INTERNAL_CONTEXT_SOURCE_END
    )
    return bool(
        separator
        and _is_valid_internal_context_source(source)
        and body_and_close.endswith(_CODEX_INTERNAL_CONTEXT_END)
    )


def _structured_answer_refs(
    blocks: tuple[AnswerBlock, ...],
) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = []
    for block in blocks:
        if isinstance(block, ProposalRefBlock):
            refs.append({"type": "proposal_ref", "group_id": block.group_id})
        elif isinstance(block, ArtifactRefBlock):
            refs.append({"type": "artifact_ref", "artifact_id": block.artifact_id})
        elif isinstance(block, ListBlock):
            for item in block.items:
                refs.extend(_structured_answer_refs(item.blocks))
        elif isinstance(block, BlockquoteBlock):
            refs.extend(_structured_answer_refs(block.blocks))
    return refs


def model_visible_answer_text(document: AnswerDocument) -> str:
    """Project a user-visible answer into durable provider history text.

    Text answers retain their verified ``plain_text`` unchanged. A structured-only
    answer still needs an assistant message envelope so the preceding user message
    remains model-visible on the next turn. Only server-owned reference identifiers
    are projected; presentation payloads remain outside provider history.
    """

    plain_text = document.plain_text.strip()
    if plain_text:
        return plain_text
    refs = _structured_answer_refs(document.blocks)
    if not refs:
        return ""
    payload = json.dumps(
        {"blocks": refs},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"Vestry structured result: {payload}"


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
    "contextual_user_message",
    "is_contextual_user_message",
    "model_visible_answer_text",
    "provider_input_from_response_items",
    "response_item_from_function_call",
    "response_item_from_function_call_output",
    "response_item_from_message",
    "validate_response_item",
]
