"""Canonical durable state for one provider/tool loop.

This module is dependency-neutral so persistence, execution, and permission
resume all validate the same wire contract before using it.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_serializer, field_validator, model_validator

from vestry.attribution.anchors import MARKER_RE, REFERENCE_LINK_RE, value_anchor
from vestry.attribution.contracts import SuggestedAction
from vestry.runtime.contracts import RuntimeModel
from vestry.runtime.transcript_items import ModelRolloutItem

LOOP_STATE_SCHEMA_VERSION = 17
LOOP_USAGE_KEYS = (
    "input_tokens",
    "cached_input_tokens",
    "output_tokens",
    "reasoning_tokens",
)


class CompactionPrefill(RuntimeModel):
    """Token baseline for one Codex-style auto-compaction window."""

    source: Literal["estimated", "server_observed"]
    input_tokens: int = Field(ge=0)


class QuantityBinding(RuntimeModel):
    """One fixed occurrence. The editor selects its source or abstains."""

    reference: str = Field(min_length=1)
    start: int = Field(ge=0)
    end: int = Field(gt=0)

    def render(self, original: str, choice: str) -> str:
        if choice != self.reference:
            return original
        token = value_anchor(self.reference, original[self.start : self.end])
        return original[: self.start] + token + original[self.end :]


class CitationRevision(RuntimeModel):
    draft: str
    ranges: tuple[tuple[int, int], ...]
    suggested_actions: tuple[SuggestedAction, ...] = ()
    bindings: dict[str, QuantityBinding] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    # Keep older checkpoints intact when no typed choice exists.
    binding_only: tuple[str, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )

    @field_validator("ranges", mode="before")
    @classmethod
    def restore_ranges(cls, value):
        return tuple(tuple(pair) for pair in value)

    @field_validator("suggested_actions", "binding_only", mode="before")
    @classmethod
    def restore_actions(cls, value):
        return tuple(value)

    @model_validator(mode="after")
    def validate_ranges(self):
        previous = 0
        for start, end in self.ranges:
            if not previous <= start < end <= len(self.draft):
                raise ValueError("Invalid citation edit range")
            previous = end
        claims = self.claims
        for name, binding in self.bindings.items():
            if name not in claims or not binding.start < binding.end <= len(
                claims[name]
            ):
                raise ValueError("Invalid quantity binding range")
        return self

    @property
    def claims(self) -> dict[str, str]:
        return {
            f"claim_{i}": self.draft[start:end]
            for i, (start, end) in enumerate(self.ranges, 1)
        }

    def response_format(self) -> dict:
        names = list(self.claims)
        return {
            "format": {
                "type": "json_schema",
                "name": "citation_edits",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {
                        name: {
                            "type": "string",
                            "enum": [self.bindings[name].reference, ""],
                        }
                        if name in self.bindings
                        else {"type": "string"}
                        for name in names
                    },
                    "required": names,
                    "additionalProperties": False,
                },
            }
        }

    def apply(self, edits: object) -> str:
        if not isinstance(edits, dict) or edits.keys() != self.claims.keys():
            return self.draft
        if not all(isinstance(text, str) for text in edits.values()):
            return self.draft
        parts = []
        previous = 0
        for key, (start, end) in zip(self.claims, self.ranges, strict=True):
            replacement = edits[key]
            original = self.draft[start:end]
            if binding := self.bindings.get(key):
                replacement = binding.render(original, replacement)
            elif key in self.binding_only:
                replacement = original
            # Each target belongs to one inline container. A citation edit cannot
            # create another paragraph, an embedded table or a sibling cell.
            if replacement != self.draft[start:end] and (
                any(char in replacement for char in ("\n", "\r", "\u2028", "\u2029"))
                or "|" in replacement
                or any(
                    link["link_kind"].lower() == "result"
                    for link in REFERENCE_LINK_RE.finditer(replacement)
                )
                or any(
                    marker["kind"].lower() in {"artifact", "proposal"}
                    for marker in MARKER_RE.finditer(replacement)
                )
            ):
                replacement = self.draft[start:end]
            parts.extend((self.draft[previous:start], replacement))
            previous = end
        revised = "".join((*parts, self.draft[previous:]))
        return revised if revised.strip() else self.draft


class ResponsesLoopState(RuntimeModel):
    """The only accepted persisted provider-loop state schema."""

    schema_version: Literal[17]
    accumulated_usage: dict[str, int]
    executed_tool_call_count: int = Field(ge=0)
    turn_index: int = Field(ge=0)
    compaction_count: int = Field(ge=0)
    first_compaction_window_id: str | None = Field(default=None, min_length=1)
    current_compaction_window_id: str | None = Field(default=None, min_length=1)
    compaction_initial_input: tuple[dict[str, Any], ...]
    compaction_prefill: CompactionPrefill | None
    resolved_max_tool_calls: int | None = Field(ge=0)
    response_items: tuple[ModelRolloutItem, ...]
    empty_response_count: int = Field(ge=0)
    published_fields: tuple[str, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    request_evidence_offset: int = Field(default=0, ge=0, exclude_if=lambda v: not v)
    rejected_call_signatures: tuple[str, ...] = ()
    citation_revision: CitationRevision | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    citation_revision_count: int = Field(
        default=0,
        ge=0,
        exclude_if=lambda value: not value,
    )
    visible_evidence_ids: tuple[str, ...]
    # Canonical input consumption is independent of lossy model compaction.
    # Missing in older checkpoints means unknown, never an assumed zero.
    consumed_input_ordinal: int | None = Field(default=None, ge=0)

    @model_validator(mode="before")
    @classmethod
    def _upgrade_input_consumption_contract(cls, value: object) -> object:
        if isinstance(value, dict) and isinstance(value.get("citation_revision_requested"), bool):
            value = dict(value)
            requested = value.pop("citation_revision_requested")
            value.setdefault("citation_revision_count", int(requested))
        if isinstance(value, dict) and value.get("schema_version") == 16:
            # Storage validates the original payload hash before model decoding.
            # Preserve unknown consumption; never infer zero from a missing field.
            return {
                **value,
                "schema_version": 17,
                "consumed_input_ordinal": None,
            }
        return value

    @field_serializer("response_items")
    def _serialize_response_items(
        self, items: tuple[ModelRolloutItem, ...]
    ) -> list[dict[str, Any]]:
        return [item.model_dump(mode="json", exclude_none=True) for item in items]

    @field_validator(
        "compaction_initial_input",
        "response_items",
        "visible_evidence_ids",
        "rejected_call_signatures",
        "published_fields",
        mode="before",
    )
    @classmethod
    def _restore_json_tuple(cls, value: object) -> object:
        return tuple(value) if isinstance(value, list) else value

    @field_validator("accumulated_usage")
    @classmethod
    def _validate_accumulated_usage(cls, value: dict[str, int]) -> dict[str, int]:
        if set(value) != set(LOOP_USAGE_KEYS) or any(
            isinstance(tokens, bool) or tokens < 0 for tokens in value.values()
        ):
            raise ValueError("Loop state token usage is invalid")
        return value

    @classmethod
    def create(cls, **changes: object) -> ResponsesLoopState:
        """Create a complete current-schema state for a fresh or test frontier."""

        payload: dict[str, object] = {
            "schema_version": LOOP_STATE_SCHEMA_VERSION,
            "accumulated_usage": dict.fromkeys(LOOP_USAGE_KEYS, 0),
            "executed_tool_call_count": 0,
            "turn_index": 0,
            "compaction_count": 0,
            "first_compaction_window_id": None,
            "current_compaction_window_id": None,
            "compaction_initial_input": (),
            "compaction_prefill": None,
            "resolved_max_tool_calls": None,
            "response_items": (),
            "empty_response_count": 0,
            "visible_evidence_ids": (),
            "consumed_input_ordinal": 0,
        }
        payload.update(changes)
        return cls.model_validate(payload)

    @classmethod
    def from_payload(cls, payload: object) -> ResponsesLoopState | None:
        if payload is None:
            return None
        return cls.model_validate(payload)

    def to_payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    def updated(self, **changes: object) -> ResponsesLoopState:
        # Keep typed history shared; JSON encoding belongs to persistence/wire
        # boundaries. Validate changed fields without round-tripping the history.
        payload = dict(self)
        payload.update(changes)
        return type(self).model_validate(payload)


__all__ = [
    "LOOP_STATE_SCHEMA_VERSION",
    "LOOP_USAGE_KEYS",
    "CompactionPrefill",
    "ResponsesLoopState",
]
