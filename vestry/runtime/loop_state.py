"""Canonical durable state for one provider/tool loop.

This module is dependency-neutral so persistence, execution, and permission
resume all validate the same wire contract before using it.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, field_validator

from vestry.runtime.contracts import RuntimeModel

LOOP_STATE_SCHEMA_VERSION = 9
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


class ResponsesLoopState(RuntimeModel):
    """The only accepted persisted provider-loop state schema."""

    schema_version: Literal[9]
    emitted_source_urls: tuple[str, ...]
    accumulated_usage: dict[str, int]
    executed_tool_call_count: int = Field(ge=0)
    turn_index: int = Field(ge=0)
    onboarding_text_only_closeout: bool
    proposal_text_only_closeout: bool
    compaction_count: int = Field(ge=0)
    first_compaction_window_id: str | None = Field(default=None, min_length=1)
    current_compaction_window_id: str | None = Field(default=None, min_length=1)
    compaction_initial_input: tuple[dict[str, Any], ...]
    compaction_prefill: CompactionPrefill | None
    resolved_max_tool_calls: int | None = Field(ge=0)
    response_items: tuple[dict[str, Any], ...]
    last_frontier_fingerprint: str | None
    repeated_frontier_count: int = Field(ge=0)
    catalog_seen_evidence_ids: tuple[str, ...]
    catalog_delivered_risk_evidence_ids: tuple[str, ...]

    @field_validator(
        "emitted_source_urls",
        "compaction_initial_input",
        "response_items",
        "catalog_seen_evidence_ids",
        "catalog_delivered_risk_evidence_ids",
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
            "emitted_source_urls": (),
            "accumulated_usage": dict.fromkeys(LOOP_USAGE_KEYS, 0),
            "executed_tool_call_count": 0,
            "turn_index": 0,
            "onboarding_text_only_closeout": False,
            "proposal_text_only_closeout": False,
            "compaction_count": 0,
            "first_compaction_window_id": None,
            "current_compaction_window_id": None,
            "compaction_initial_input": (),
            "compaction_prefill": None,
            "resolved_max_tool_calls": None,
            "response_items": (),
            "last_frontier_fingerprint": None,
            "repeated_frontier_count": 0,
            "catalog_seen_evidence_ids": (),
            "catalog_delivered_risk_evidence_ids": (),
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
        payload = self.to_payload()
        payload.update(changes)
        return type(self).model_validate(payload)


__all__ = [
    "LOOP_STATE_SCHEMA_VERSION",
    "LOOP_USAGE_KEYS",
    "CompactionPrefill",
    "ResponsesLoopState",
]
