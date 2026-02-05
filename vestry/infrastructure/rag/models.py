"""
RAG models for conversation history and knowledge entries.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    pass


class KnowledgeEntry(BaseModel):
    """
    Structured knowledge chunk stored in rag_knowledge.
    """

    id: str = Field(description="Unique identifier for this knowledge entry")
    category: str = Field(description="Knowledge domain (e.g., 'cfo', 'tax')")
    source: str = Field(description="Origin of knowledge (e.g., 'charlie', 'user')")
    title: str = Field(description="Display title for the knowledge entry")
    content: str = Field(description="Full markdown content for retrieval")
    tags: list[str] = Field(default_factory=list, description="Searchable tags")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional metadata")
    created_at: datetime | None = Field(default=None, description="Creation timestamp")
    updated_at: datetime | None = Field(default=None, description="Last update timestamp")
    similarity: float | None = Field(
        default=None,
        description="Similarity score when retrieved via semantic search (0-1)",
    )

    model_config = {"frozen": False}


class Interaction(BaseModel):
    """
    Single query-response pair stored in rag_conversations table.

    Represents one turn of conversation with associated metadata
    for both session-based retrieval and semantic search.
    """

    interaction_id: str = Field(description="Unique identifier for this interaction")
    session_id: str = Field(description="Session identifier for grouping conversations")
    query: str = Field(description="The user's original query")
    response_summary: str = Field(description="Summarized response for context")
    tools_used: list[str] = Field(
        default_factory=list,
        description="List of tool names used in this interaction",
    )
    output_schema: str | None = Field(
        default=None,
        description="Output schema type if applicable (legacy routing)",
    )
    markdown: str | None = Field(
        default=None,
        description="Full markdown response for UI restoration",
    )
    source_urls: list[str] = Field(
        default_factory=list,
        description="Source URLs associated with the response",
    )
    thinking_steps: list[dict[str, Any]] | None = Field(
        default=None,
        description="Serialized LogChunk list for thinking chain restoration",
    )
    thinking_start_ms: int | None = Field(
        default=None,
        description="Unix timestamp in milliseconds when thinking started",
    )
    references: list[dict[str, Any]] | None = Field(
        default=None,
        description="DataReference list for citation provenance tracking",
    )
    formulas: dict[str, str] | None = Field(
        default=None,
        description="LaTeX formulas from Quant calculations",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="Timestamp when the interaction was created (timezone-aware UTC)",
    )
    success: bool = Field(
        default=True,
        description="Whether the interaction completed successfully",
    )
    similarity: float | None = Field(
        default=None,
        description="Similarity score when retrieved via semantic search (0-1)",
    )

    model_config = {"frozen": False}


class MemoryContext(BaseModel):
    """
    Context retrieved from memory for the current query.

    Combines two retrieval strategies:
    1. Session-based: Recent interactions from the same session (exact match)
    2. Semantic: Similar interactions across all sessions (vector similarity)

    This context is injected into the LLM prompt to enable:
    - Follow-up question handling
    - Avoiding redundant tool calls
    - Referencing previous analysis
    """

    session_interactions: list[Interaction] = Field(
        default_factory=list,
        description="Recent interactions from the current session",
    )
    similar_interactions: list[Interaction] = Field(
        default_factory=list,
        description="Semantically similar interactions from any session",
    )

    @property
    def is_empty(self) -> bool:
        """Check if any context is available."""
        return not self.session_interactions and not self.similar_interactions

    @property
    def total_interactions(self) -> int:
        """Total number of interactions in context."""
        return len(self.session_interactions) + len(self.similar_interactions)

    def to_prompt_context(self, max_session: int = 3, max_similar: int = 2) -> str:
        """
        Format memory context for LLM prompt injection.

        Args:
            max_session: Maximum session interactions to include
            max_similar: Maximum similar interactions to include

        Returns:
            Formatted string for prompt injection
        """
        if self.is_empty:
            return "No conversation history available."

        lines: list[str] = []

        if self.session_interactions:
            lines.append("## Recent in this session:")
            for interaction in self.session_interactions[:max_session]:
                # Truncate response summary for context brevity
                summary = interaction.response_summary
                if len(summary) > 200:
                    summary = summary[:197] + "..."
                lines.append(f"- Q: {interaction.query}")
                lines.append(f"  A: {summary}")
                if interaction.tools_used:
                    lines.append(f"  Tools: {', '.join(interaction.tools_used)}")

        if self.similar_interactions:
            lines.append("")
            lines.append("## Similar past queries:")
            for interaction in self.similar_interactions[:max_similar]:
                tools_str = ", ".join(interaction.tools_used) if interaction.tools_used else "none"
                similarity_str = ""
                if interaction.similarity is not None:
                    similarity_str = f" (similarity: {interaction.similarity:.2f})"
                lines.append(f"- Q: {interaction.query}{similarity_str}")
                lines.append(f"  Tools used: {tools_str}")

        return "\n".join(lines)

    def get_recent_tools(self) -> list[str]:
        """
        Get list of tools used in recent session interactions.

        Useful for avoiding redundant tool calls.
        """
        tools: set[str] = set()
        for interaction in self.session_interactions:
            tools.update(interaction.tools_used)
        return list(tools)

    def has_recent_tool_usage(self, tool_name: str, within_last: int = 3) -> bool:
        """
        Check if a tool was used recently in the session.

        Args:
            tool_name: Name of the tool to check
            within_last: Number of recent interactions to check

        Returns:
            True if the tool was used recently
        """
        for interaction in self.session_interactions[:within_last]:
            if tool_name in interaction.tools_used:
                return True
        return False
