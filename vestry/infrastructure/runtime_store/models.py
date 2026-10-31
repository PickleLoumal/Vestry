"""Persisted, attributed conversation turns."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.attribution.contracts import (
    AnswerDocument,
    AttributedAnswer,
    AttributionGraphSnapshot,
)


class Interaction(BaseModel):
    """
    Single query-response pair stored in rag_conversations table.

    Represents one turn of conversation with associated metadata
    for both session-based retrieval and semantic search.
    """

    interaction_id: str = Field(description="Unique identifier for this interaction")
    session_id: str = Field(description="Session identifier for grouping conversations")
    query: str = Field(description="The user's original query")
    response_summary: str = Field(
        description=(
            "Plain-text projection for search and session-title context; equals "
            "document.plain_text when an attributed answer exists, otherwise "
            "run status text. "
            "Answer rendering uses document and attribution."
        )
    )
    tools_used: list[str] = Field(
        default_factory=list,
        description="List of tool names used in this interaction",
    )
    output_schema: str | None = Field(
        default=None,
        description="Output schema type if applicable (legacy routing)",
    )
    thinking_steps: list[dict[str, Any]] | None = Field(
        default=None,
        description="Serialized LogChunk list for thinking chain restoration",
    )
    thinking_start_ms: int | None = Field(
        default=None,
        description="Unix timestamp in milliseconds when thinking started",
    )
    reasoning_text: str | None = Field(
        default=None,
        description="Accumulated model reasoning/thinking text for UI replay",
    )
    document: AnswerDocument | None = Field(
        default=None,
        description="Canonical typed answer document",
    )
    attribution: AttributionGraphSnapshot | None = Field(
        default=None,
        description="Canonical claim-evidence attribution graph",
    )
    stored_attribution_hash: str | None = Field(
        default=None,
        exclude=True,
        repr=False,
        description="Original stored graph identity, before schema projection",
    )
    interaction_kind: str | None = Field(
        default=None,
        description="Explicit interaction category for replay and analytics",
    )
    interaction_metadata: dict[str, Any] | None = Field(
        default=None,
        description="Structured interaction metadata for replay and analytics",
    )
    tool_permissions: list[dict[str, Any]] | None = Field(
        default=None,
        description="Serialized tool permission cards emitted during the interaction",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        description="Timestamp when the interaction was created (timezone-aware UTC)",
    )
    success: bool = Field(
        default=True,
        description="Whether the interaction completed successfully",
    )
    feedback_vote: int | None = Field(
        default=None,
        description=(
            "User feedback for this assistant turn: 1=thumbs up, -1=thumbs down."
        ),
    )
    model_config = ConfigDict(extra="forbid", frozen=False)

    @model_validator(mode="after")
    def validate_attributed_answer(self) -> Interaction:
        if (self.document is None) != (self.attribution is None):
            raise ValueError("document and attribution must be stored together")

        is_chat_turn = self.interaction_kind in {None, "", "chat_turn"}
        if self.success and is_chat_turn and self.document is None:
            raise ValueError("a successful chat turn requires an attributed answer")

        if self.document is not None and self.attribution is not None:
            AttributedAnswer.from_validated_parts(
                document=self.document,
                attribution=self.attribution,
            )
            # Search text is a projection only. Source identity remains owned
            # exclusively by the canonical attribution graph.
            self.response_summary = self.document.plain_text
        return self
