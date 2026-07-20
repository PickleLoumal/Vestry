"""
Session Digest Service — LLM-driven session compression.

Automatically compresses session interactions into structured digests
when the interaction count exceeds a threshold.

Flow:
  1. Check if session has >= threshold interactions in rag_memory_short
  2. Fetch all interactions for the session
  3. LLM generates structured JSON digest (summary, insights, themes, entities, tone)
  4. Store digest to rag_memory_long
  5. Mark short-term interactions as digested (expires_at = NOW())
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from vestry.infrastructure.rag.models import SessionDigest
from vestry.logging import get_logger

if TYPE_CHECKING:
    from vestry.infrastructure.rag.memory import MemoryService

logger = get_logger(__name__)


def _chat_turn_interactions(interactions: list) -> list:
    return [
        interaction
        for interaction in interactions
        if getattr(interaction, "interaction_kind", None) in {None, "", "chat_turn"}
    ]


def _tool_runtime_state_from_interactions(interactions: list) -> dict[str, object] | None:
    from vestry.orchestrator.tool_runtime_state import merge_tool_runtime_state_payloads

    raw_states: list[dict[str, object] | None] = []

    for interaction in reversed(interactions):
        interaction_metadata = getattr(interaction, "interaction_metadata", None)
        if not isinstance(interaction_metadata, dict):
            raw_states.append(None)
            continue
        raw_state = interaction_metadata.get("tool_runtime_state")
        raw_states.append(raw_state if isinstance(raw_state, dict) else None)

    return merge_tool_runtime_state_payloads(raw_states)

_DIGEST_SYSTEM_PROMPT = """\
You are a financial conversation analyst. Compress a session \
of user-advisor interactions into a structured JSON digest. \
Be concise but preserve actionable information.

IMPORTANT rules:
- Distinguish data sources: "ledger" (from database), "user_stated" (user said it),
  "llm_inference" (advisor reasoned), "market_data" (from market feeds)
- Use canonical entity names: net_worth, burn_rate, savings_rate, survival_runway,
  total_assets, total_liabilities (NOT free-form text)
- Only extract entities that were explicitly discussed or calculated in the session
- emotional_tone must be one of: concerned, exploratory, confident, neutral
- query_themes from: spending, investment, retirement, budgeting, debt, tax,
  insurance, real_estate, crypto, market_research, simulation, general

Respond with ONLY valid JSON (no markdown fences):
{
  "summary": "2-3 sentence digest of the session",
  "key_insights": ["insight1", "insight2"],
  "query_themes": ["theme1", "theme2"],
  "entities_extracted": ["entity_name1", "entity_name2"],
  "emotional_tone": "neutral",
  "importance_weight": 1.0
}
"""


class SessionDigestService:
    """
    Compresses session interactions into long-term digests via LLM.

    Args:
        memory_service: The MemoryService instance for reading/writing.
        threshold: Minimum interactions before auto-digest triggers.
    """

    def __init__(
        self,
        memory_service: MemoryService,
        threshold: int = 5,
    ) -> None:
        self._memory = memory_service
        self._threshold = threshold

    async def maybe_digest_session(
        self,
        session_id: str,
        force: bool = False,
    ) -> SessionDigest | None:
        """
        Auto-digest a session if it meets the interaction threshold.

        Args:
            session_id: The session to potentially digest.
            force: Skip threshold check and digest immediately.

        Returns:
            The generated SessionDigest, or None if threshold not met.
        """
        try:
            count = await self._memory.count_short_interactions(session_id)

            if not force and count < self._threshold:
                return None

            # Fetch all interactions for this session
            all_interactions = await self._memory.retrieve_session_from_short(
                session_id, limit=50, include_non_chat_turns=True
            )
            interactions = _chat_turn_interactions(all_interactions)
            if not force and len(interactions) < self._threshold:
                return None
            if not interactions:
                return None

            # Generate digest via LLM
            digest = await self._generate_digest(
                session_id,
                interactions,
                state_interactions=all_interactions,
            )

            # Store to long-term memory
            await self._memory.store_digest(digest)

            # Mark short-term interactions as ready for cleanup
            await self._memory.mark_short_as_digested(session_id)

            logger.info(
                "session_digested",
                session_id=session_id,
                interaction_count=len(interactions),
                digest_id=digest.id,
            )

            return digest

        except Exception as e:
            logger.warning(
                "session_digest_failed",
                session_id=session_id,
                error=str(e),
            )
            return None

    async def _generate_digest(
        self,
        session_id: str,
        interactions: list,
        *,
        state_interactions: list | None = None,
    ) -> SessionDigest:
        """Generate a structured digest from session interactions via LLM."""
        # Build conversation transcript for LLM
        lines = []
        all_tools: set[str] = set()
        earliest: datetime | None = None
        latest: datetime | None = None

        for ix in reversed(interactions):  # chronological order
            lines.append(f"Q: {ix.query}")
            summary = ix.response_summary
            if len(summary) > 300:
                summary = summary[:297] + "..."
            lines.append(f"A: {summary}")
            if ix.tools_used:
                tools_str = ", ".join(ix.tools_used)
                lines.append(f"Tools: {tools_str}")
                all_tools.update(ix.tools_used)
            lines.append("")

            if earliest is None or ix.created_at < earliest:
                earliest = ix.created_at
            if latest is None or ix.created_at > latest:
                latest = ix.created_at

        transcript = "\n".join(lines)

        user_prompt = (
            f"Session with {len(interactions)} interactions.\n\n"
            f"Transcript:\n{transcript}"
        )

        # Call LLM for structured digest
        raw = await self._call_llm_for_digest(user_prompt)

        # Parse JSON response (with fault tolerance)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            # Try to extract JSON from markdown fences
            if "```" in raw:
                json_block = raw.split("```")[1]
                if json_block.startswith("json"):
                    json_block = json_block[4:]
                data = json.loads(json_block.strip())
            else:
                # Fallback: create minimal digest
                data = {
                    "summary": f"Session with {len(interactions)} interactions.",
                    "key_insights": [],
                    "query_themes": ["general"],
                    "entities_extracted": [],
                    "emotional_tone": "neutral",
                    "importance_weight": 1.0,
                }

        now = datetime.now(timezone.utc)
        tool_runtime_state = _tool_runtime_state_from_interactions(
            state_interactions if state_interactions is not None else interactions
        )
        return SessionDigest(
            id=str(uuid.uuid4()),
            session_id=session_id,
            summary=data.get("summary", ""),
            key_insights=data.get("key_insights", []),
            tools_used=sorted(all_tools),
            entities_extracted=data.get("entities_extracted", []),
            emotional_tone=data.get("emotional_tone", "neutral"),
            interaction_count=len(interactions),
            query_themes=data.get("query_themes", []),
            importance_weight=float(data.get("importance_weight", 1.0)),
            created_at=now,
            session_start=earliest,
            session_end=latest,
            tool_runtime_state=tool_runtime_state,
        )

    async def _call_llm_for_digest(self, user_prompt: str) -> str:
        """Call the LLM to generate a structured digest."""
        from vestry.config import settings
        from vestry.infrastructure.clients.llm import AsyncLLMClient

        llm = AsyncLLMClient(provider=settings.llm_provider)
        try:
            from vestry.infrastructure.ai_usage import ai_usage_scope

            with ai_usage_scope(scenario="memory_extractor"):
                return await llm.chat(
                    messages=[
                        {"role": "system", "content": _DIGEST_SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                    max_tokens=800,
                    temperature=0.1,
                    json_mode=True,
                )
        finally:
            await llm.close()
