"""
RAG models for conversation history, knowledge entries, and tiered memory.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, computed_field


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
    parent_interaction_id: str | None = Field(
        default=None,
        description="Previous visible interaction on the active branch path.",
    )
    branch_id: str | None = Field(
        default=None,
        description="Hidden branch identifier that owns this interaction.",
    )
    branch_origin_id: str | None = Field(
        default=None,
        description="Interaction where this branch diverged, if any.",
    )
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
    reasoning_text: str | None = Field(
        default=None,
        description="Accumulated model reasoning/thinking text for UI replay",
    )
    references: list[dict[str, Any]] | None = Field(
        default=None,
        description="DataReference list for citation provenance tracking",
    )
    formulas: dict[str, str] | None = Field(
        default=None,
        description="LaTeX formulas from Quant calculations",
    )
    parts: list[dict[str, Any]] | None = Field(
        default=None,
        description="Canonical flat analysis parts used for structured replay",
    )
    document: dict[str, Any] | list[dict[str, Any]] | None = Field(
        default=None,
        description="Legacy structured analysis artifact kept for lazy backfill",
    )
    facts: list[dict[str, Any]] | None = Field(
        default=None,
        description="Serialized FactRow payloads for structured replay",
    )
    verified_claims: list[dict[str, Any]] | None = Field(
        default=None,
        description="Serialized VerifiedClaim payloads for structured replay",
    )
    formula_fact_ids: dict[str, list[str]] | None = Field(
        default=None,
        description="Maps Quant formula keys to fact ids used in their derivation",
    )
    interaction_kind: str | None = Field(
        default=None,
        description="Explicit interaction category for replay and analytics",
    )
    interaction_metadata: dict[str, Any] | None = Field(
        default=None,
        description="Structured interaction metadata for replay and analytics",
    )
    approvals: list[dict[str, Any]] | None = Field(
        default=None,
        description="Serialized approval cards emitted during the interaction",
    )
    tool_permissions: list[dict[str, Any]] | None = Field(
        default=None,
        description="Serialized tool permission cards emitted during the interaction",
    )
    stream_version: str | None = Field(
        default=None,
        description="Stream or persistence contract version (e.g. ndjson_v1)",
    )
    markdown_compat: str | None = Field(
        default=None,
        description="Legacy markdown mirror kept for historical rows only",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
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
    similarity: float | None = Field(
        default=None,
        description="Similarity score when retrieved via semantic search (0-1)",
    )

    model_config = {"frozen": False}


# ---------------------------------------------------------------------------
# Tiered Memory Models
# ---------------------------------------------------------------------------


class SessionDigest(BaseModel):
    """
    LLM-compressed summary of a session's interactions.

    Stored in rag_memory_long for cross-session semantic retrieval
    with time-decay weighting.
    """

    id: str
    session_id: str
    summary: str = Field(description="LLM-generated 2-3 sentence digest")
    key_insights: list[str] = Field(
        default_factory=list, description="Actionable takeaways"
    )
    tools_used: list[str] = Field(
        default_factory=list, description="Aggregated tools across session"
    )
    entities_extracted: list[str] = Field(
        default_factory=list, description="Entity names mentioned"
    )
    emotional_tone: str | None = Field(
        default=None, description="concerned/exploratory/confident/neutral"
    )
    interaction_count: int = 0
    query_themes: list[str] = Field(
        default_factory=list, description="spending/investment/retirement etc."
    )
    importance_weight: float = Field(default=1.0, ge=0.0, le=5.0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    session_start: datetime | None = None
    session_end: datetime | None = None
    tool_runtime_state: dict[str, Any] | None = Field(
        default=None,
        description="Merged tool runtime state snapshot preserved across compaction",
    )
    weighted_score: float | None = Field(
        default=None,
        description="similarity * decay * importance",
    )

    model_config = {"frozen": False}


class MemoryEntity(BaseModel):
    """
    Structured entity extracted from pipeline results.

    Dual-Core aware: source_type tracks whether the value came from
    the deterministic ledger (confidence=1.0) or probabilistic inference.
    """

    id: str
    entity_name: str = Field(description="Canonical name e.g. 'net_worth', 'AAPL'")
    entity_type: str = Field(
        description="financial_metric/asset/goal/preference/market_data"
    )
    entity_value: str | None = Field(
        default=None, description="Display value e.g. 'HKD 1,500,000'"
    )
    entity_value_numeric: float | None = Field(
        default=None, description="Numeric for comparison"
    )
    source_type: str = Field(
        description="ledger|llm_inference|user_stated|market_data"
    )
    source_session_id: str | None = None
    source_interaction_id: str | None = None
    confidence: float = Field(
        default=0.5,
        description=(
            "Dual-Core: ledger=1.0, user_stated=0.9, "
            "market_data=0.7, llm_inference=0.3"
        ),
    )
    corroboration_count: int = Field(
        default=1, description="Incremented on multi-session confirm"
    )
    tags: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    first_seen_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    last_seen_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    superseded_by: str | None = Field(
        default=None, description="Points to new entity ID when value updates"
    )
    similarity: float | None = Field(
        default=None, description="Populated at retrieval time"
    )

    model_config = {"frozen": False}


class CuratedMemory(BaseModel):
    """Agent-curated memory row from ``rag_memory_curated``.

    Mirrors the fourth memory tier introduced in PR2. Unlike
    ``MemoryEntity`` (numeric facts) and ``SessionDigest`` (compressed
    sessions), curated memories are *narrative* — short title + markdown
    body — and intentionally written by the agent rather than extracted
    by deterministic pipeline code.
    """

    id: UUID = Field(description="Server-generated UUID primary key")
    user_id: str = Field(description="Owning user; single-tenant deployments use 'default'")
    memory_type: str = Field(
        description="One of MEMORY_TYPES: user_profile|feedback|financial_state|playbook"
    )
    title: str = Field(description="One-line summary used for LLM-driven manifest selection")
    body: str = Field(description="Full markdown body the agent wrote")
    source: str = Field(description="agent_inline|agent_extract|user_edit|consolidation")
    source_session_id: str | None = Field(
        default=None,
        description="Session that triggered the write; null after consolidation",
    )
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    superseded_by: UUID | None = Field(
        default=None,
        description="Points to the newer revision when this row has been replaced",
    )
    last_referenced_at: datetime | None = Field(
        default=None,
        description="Last time the retrieval layer surfaced this row",
    )
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_active(self) -> bool:
        """Active rows are the leaves of the supersedence chain."""
        return self.superseded_by is None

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
    session_digests: list[SessionDigest] = Field(
        default_factory=list,
        description="LLM-compressed digests from past sessions (tiered memory)",
    )
    known_entities: list[MemoryEntity] = Field(
        default_factory=list,
        description="Structured entities from pipeline results (tiered memory)",
    )
    curated_memories: list[CuratedMemory] = Field(
        default_factory=list,
        description=(
            "Agent-curated long-term memories (PR2 fourth tier). Surfaced "
            "before session interactions in to_prompt_context so they "
            "frame the current turn."
        ),
    )
    dream_profile_sections: list[dict[str, Any]] = Field(
        default_factory=list,
        description=(
            "Current independent Dream financial profile sections. This is "
            "separate from curated memories and excludes revisions/evidence."
        ),
    )

    @property
    def is_empty(self) -> bool:
        """Check if any context is available."""
        return (
            not self.session_interactions
            and not self.similar_interactions
            and not self.session_digests
            and not self.known_entities
            and not self.curated_memories
            and not self.dream_profile_sections
        )

    @property
    def total_interactions(self) -> int:
        """Total number of interactions in context."""
        return len(self.session_interactions) + len(self.similar_interactions)

    def to_prompt_context(
        self,
        max_session: int = 3,
        max_similar: int = 2,
        max_digests: int = 3,
        max_entities: int = 10,
        max_curated: int = 8,
    ) -> str:
        """
        Format memory context for LLM prompt injection.

        Args:
            max_session: Maximum session interactions to include
            max_similar: Maximum similar interactions to include
            max_digests: Maximum session digests to include
            max_entities: Maximum known entities to include
            max_curated: Maximum curated memories to include

        Returns:
            Formatted string for prompt injection
        """
        if self.is_empty:
            return "No conversation history available."

        lines: list[str] = []

        if self.curated_memories:
            lines.append("## Long-term memory about this user:")
            # Group by memory_type so the LLM sees the same shape it was
            # taught about in MEMORY_TAXONOMY_SECTION (one bucket per type).
            by_type: dict[str, list[CuratedMemory]] = {}
            for memory in self.curated_memories[:max_curated]:
                by_type.setdefault(memory.memory_type, []).append(memory)
            # Stable type ordering: pin user_profile first (long-lived),
            # feedback next (interaction style), then financial_state
            # (situational), then playbook (procedural), then anything
            # unknown last.
            type_order = (
                "user_profile",
                "feedback",
                "financial_state",
                "playbook",
            )
            ordered_types = [t for t in type_order if t in by_type] + [
                t for t in by_type if t not in type_order
            ]
            for memory_type in ordered_types:
                for memory in by_type[memory_type]:
                    lines.append(f"- [{memory_type}] {memory.title}")

        dream_sections = [
            section
            for section in sorted(
                self.dream_profile_sections,
                key=lambda item: int(item.get("order", 0)),
            )
            if str(section.get("content") or "").strip()
        ]
        if dream_sections:
            if lines:
                lines.append("")
            lines.append("## Dream Financial Profile:")
            lines.append(
                "For financial profile, payments, risk constraints, and goals, "
                "prefer this Dream profile over curated user_profile memories."
            )
            for section in dream_sections:
                title = str(section.get("title") or section.get("key") or "").strip()
                content = " ".join(str(section.get("content") or "").split())
                if title and content:
                    lines.append(f"- {title}: {content}")

        if self.session_interactions:
            if lines:
                lines.append("")
            lines.append("## Recent in this session:")
            for interaction in self.session_interactions[:max_session]:
                summary = interaction.response_summary
                if len(summary) > 200:
                    summary = summary[:197] + "..."
                lines.append(f"- Q: {interaction.query}")
                lines.append(f"  A: {summary}")
                if interaction.tools_used:
                    lines.append(f"  Tools: {', '.join(interaction.tools_used)}")

        if self.session_digests:
            lines.append("")
            lines.append("## Past session insights:")
            for digest in self.session_digests[:max_digests]:
                score_str = ""
                if digest.weighted_score is not None:
                    score_str = f" (relevance: {digest.weighted_score:.2f})"
                lines.append(f"- {digest.summary}{score_str}")
                if digest.key_insights:
                    for insight in digest.key_insights[:3]:
                        lines.append(f"  - {insight}")

        if self.known_entities:
            lines.append("")
            lines.append("## Known financial context:")
            for entity in self.known_entities[:max_entities]:
                value_str = f": {entity.entity_value}" if entity.entity_value else ""
                source_str = f" [{entity.source_type}]" if entity.source_type else ""
                lines.append(f"- {entity.entity_name}{value_str}{source_str}")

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
