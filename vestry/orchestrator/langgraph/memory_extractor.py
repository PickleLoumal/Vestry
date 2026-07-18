"""Post-turn memory extractor — fork-after-stream agent (PR3).

Fires after the chat service finishes streaming a reply. Reads the
just-finished turn + the user's existing curated-memory manifest, asks
a small LLM to propose 0..N curated-memory ops, validates the schema,
and applies via ``CuratedMemoryService.write`` / ``.supersede``.

Mutual exclusion with the inline ``remember`` tool:
- The chat service inspects the streamed tool-call event names. If
  the agent called ``remember`` this turn, ``run(...)`` is invoked
  with ``skip_reason="agent_already_remembered"`` and the extractor
  short-circuits — the cursor still advances so the same messages
  are never reconsidered (mirrors CC's ``hasMemoryWritesSince`` path).

Throttle + coalesce:
- ``turns_since_last_extraction`` counter on the runner — only the
  Nth eligible turn actually invokes the LLM. N defaults to 1.
- A class-level ``asyncio.Lock`` plus a ``pending_context`` slot lets
  overlapping ``run(...)`` invocations collapse: while one extraction
  is in flight, only the latest pending context is preserved; on the
  trailing pass it sees the merged turn instead of running N times.

Failure isolation:
- The extractor is best-effort. Invalid JSON, schema violations, or
  apply exceptions are logged and returned as ``status="error"`` —
  none of them re-raise into the chat-service task that scheduled it.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from vestry.config import Settings
from vestry.infrastructure.rag.curated import CuratedMemoryService
from vestry.infrastructure.rag.models import CuratedMemory
from vestry.logging import get_logger
from vestry.orchestrator.langgraph.providers.base import ProviderRegistry
from vestry.orchestrator.prompts.memory_extract import (
    EXTRACTOR_OP_SCHEMA,
    EXTRACTOR_SYSTEM_PROMPT,
    build_extractor_user_prompt,
)
from vestry.orchestrator.prompts.memory_taxonomy import MEMORY_TYPES

logger = get_logger(__name__)

_AGENT_EXTRACT_SOURCE = "agent_extract"
_DEFAULT_EXTRACT_MAX_OUTPUT_TOKENS = 1500
_DEFAULT_EXTRACT_TEMPERATURE = 0.0
_MANIFEST_LIMIT = 50
_MANIFEST_BODY_EXCERPT_CHARS = 160


@dataclass(frozen=True, slots=True)
class ExtractorResult:
    """Public return type for ``MemoryExtractorNodeService.run``."""

    status: str  # "applied" | "skipped" | "error" | "no_op"
    reason: str | None = None
    ops_applied: int = 0
    ops_proposed: int = 0
    cursor_advanced: bool = False
    error: str | None = None
    written_ids: tuple[UUID, ...] = ()


@dataclass(slots=True)
class _PerUserState:
    """Per-user counters + coalesce slot.

    The runner is a process-wide singleton so we keep one slot per
    user rather than per-instance — collisions across users would
    otherwise drop legitimate extractions on the floor.
    """

    turns_since_last_extraction: int = 0
    cursor_message_count: int = 0
    coalesce_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    pending_context: dict[str, Any] | None = None


class MemoryExtractorNodeService:
    """Post-turn memory extractor.

    Despite the name, this is **not** wired into the LangGraph itself.
    The chat service schedules ``run(...)`` as an
    ``asyncio.create_task`` after the user-facing reply has finished
    streaming, so a slow extractor never blocks the user and a crashing
    extractor never destabilizes graph state.
    """

    def __init__(
        self,
        *,
        curated: CuratedMemoryService,
        provider_registry: ProviderRegistry,
        settings: Settings,
        model: str | None = None,
    ) -> None:
        self._curated = curated
        self._provider_registry = provider_registry
        self._settings = settings
        # Legacy override for tests; production resolves ModelSlot.MEMORY_EXTRACTOR.
        self._model_override = model
        self._states: dict[str, _PerUserState] = {}
        self._states_lock = asyncio.Lock()

    @property
    def model(self) -> str:
        from vestry.runtime.model_routing import ModelSlot, resolve

        if self._model_override:
            return self._model_override
        return resolve(ModelSlot.MEMORY_EXTRACTOR).model

    async def _state_for(self, user_id: str) -> _PerUserState:
        async with self._states_lock:
            state = self._states.get(user_id)
            if state is None:
                state = _PerUserState()
                self._states[user_id] = state
            return state

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    async def run(
        self,
        *,
        user_id: str,
        session_id: str | None,
        messages_since_cursor: list[dict[str, Any]],
        skip_reason: str | None = None,
    ) -> ExtractorResult:
        """Run an extraction pass for one turn.

        ``messages_since_cursor`` is the per-turn transcript prepared
        by the chat service: a list of ``{"role": "user"|"assistant",
        "content": str}`` dicts (tool calls already collapsed to
        textual summaries). Empty list -> no_op.
        """
        if not user_id:
            return ExtractorResult(status="error", reason="missing_user_id")

        state = await self._state_for(user_id)

        # ------------------------------------------------------------------
        # Skip path — explicit skip_reason wins. The cursor still advances
        # so the same messages are never reconsidered (CC mutual-exclusion).
        # ------------------------------------------------------------------
        if skip_reason is not None:
            advanced = self._advance_cursor(state, messages_since_cursor)
            return ExtractorResult(
                status="skipped",
                reason=skip_reason,
                cursor_advanced=advanced,
            )

        from vestry.runtime.model_routing import ModelSlot, resolve

        if not resolve(ModelSlot.MEMORY_EXTRACTOR).enabled:
            advanced = self._advance_cursor(state, messages_since_cursor)
            return ExtractorResult(
                status="skipped", reason="feature_off", cursor_advanced=advanced
            )

        if not messages_since_cursor:
            return ExtractorResult(status="no_op", reason="empty_transcript")

        # ------------------------------------------------------------------
        # Throttle — only every Nth eligible turn actually fires the LLM.
        # The cursor advances every call so we never re-extract the same
        # transcript on the next eligible turn.
        # ------------------------------------------------------------------
        state.turns_since_last_extraction += 1
        n = max(1, int(self._settings.extract_memories_throttle_turns))
        if state.turns_since_last_extraction < n:
            advanced = self._advance_cursor(state, messages_since_cursor)
            return ExtractorResult(
                status="skipped",
                reason=f"throttled:{state.turns_since_last_extraction}/{n}",
                cursor_advanced=advanced,
            )

        # Reset throttle counter; we're going to actually run.
        state.turns_since_last_extraction = 0

        # ------------------------------------------------------------------
        # Coalesce — if a pass is already in flight for this user, stash
        # the latest context and let the in-flight call's trailing pass
        # pick it up. Mirrors CC `pendingContext` (lines 553–567).
        # ------------------------------------------------------------------
        if state.coalesce_lock.locked():
            state.pending_context = {
                "user_id": user_id,
                "session_id": session_id,
                "messages": list(messages_since_cursor),
            }
            return ExtractorResult(
                status="skipped",
                reason="coalesced",
                cursor_advanced=False,
            )

        async with state.coalesce_lock:
            advanced = self._advance_cursor(state, messages_since_cursor)
            result = await self._run_one_pass(
                user_id=user_id,
                session_id=session_id,
                messages=messages_since_cursor,
            )
            result = ExtractorResult(
                status=result.status,
                reason=result.reason,
                ops_applied=result.ops_applied,
                ops_proposed=result.ops_proposed,
                cursor_advanced=advanced,
                error=result.error,
                written_ids=result.written_ids,
            )

            # Trailing pass: if anything queued up while we were running,
            # process it (single trailing pass — additional intervening
            # calls have already collapsed into pending_context).
            pending = state.pending_context
            if pending is not None:
                state.pending_context = None
                trailing_advanced = self._advance_cursor(state, pending["messages"])
                trailing = await self._run_one_pass(
                    user_id=pending["user_id"],
                    session_id=pending.get("session_id"),
                    messages=pending["messages"],
                )
                logger.info(
                    "memory_extractor_trailing_pass",
                    user_id=user_id,
                    status=trailing.status,
                    ops_applied=trailing.ops_applied,
                    cursor_advanced=trailing_advanced,
                )

            return result

    # ------------------------------------------------------------------
    # One-pass implementation (no throttle / coalesce concerns here)
    # ------------------------------------------------------------------

    async def _run_one_pass(
        self,
        *,
        user_id: str,
        session_id: str | None,
        messages: list[dict[str, Any]],
    ) -> ExtractorResult:
        try:
            manifest = await self._render_manifest(user_id=user_id)
            transcript = self._render_transcript(messages)
            ops = await self._invoke_llm(
                user_id=user_id,
                manifest=manifest,
                transcript=transcript,
            )
        except Exception as exc:  # noqa: BLE001 - extractor is best-effort
            logger.warning(
                "memory_extractor_llm_failed",
                user_id=user_id,
                error=str(exc),
            )
            return ExtractorResult(status="error", error=str(exc))

        if not ops:
            return ExtractorResult(status="no_op", ops_proposed=0, ops_applied=0)

        applied: list[UUID] = []
        for op in ops:
            try:
                memory = await self._apply_op(
                    user_id=user_id,
                    session_id=session_id,
                    op=op,
                )
            except Exception as exc:  # noqa: BLE001 - per-op isolation
                logger.warning(
                    "memory_extractor_apply_failed",
                    user_id=user_id,
                    error=str(exc),
                    op=op,
                )
                continue
            if memory is not None:
                applied.append(memory.id)

        if not applied:
            return ExtractorResult(
                status="no_op", ops_proposed=len(ops), ops_applied=0
            )

        return ExtractorResult(
            status="applied",
            ops_proposed=len(ops),
            ops_applied=len(applied),
            written_ids=tuple(applied),
        )

    # ------------------------------------------------------------------
    # Cursor + manifest + transcript helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _advance_cursor(state: _PerUserState, messages: list[dict[str, Any]]) -> bool:
        if not messages:
            return False
        state.cursor_message_count += len(messages)
        return True

    async def _render_manifest(self, *, user_id: str) -> str:
        memories = await self._curated.list_for_user(
            user_id=user_id, limit=_MANIFEST_LIMIT
        )
        if not memories:
            return ""
        lines: list[str] = []
        for m in memories:
            excerpt = (m.body or "").strip().replace("\n", " ")
            if len(excerpt) > _MANIFEST_BODY_EXCERPT_CHARS:
                excerpt = excerpt[:_MANIFEST_BODY_EXCERPT_CHARS - 1] + "…"
            lines.append(f"- [{m.memory_type}] ({m.id}) {m.title} — {excerpt}")
        return "\n".join(lines)

    @staticmethod
    def _render_transcript(messages: list[dict[str, Any]]) -> str:
        lines: list[str] = []
        for msg in messages:
            role = str(msg.get("role", "user"))
            content = msg.get("content")
            if isinstance(content, list):
                # Collapse content lists (multimodal/tool framing) by joining
                # text-bearing parts; the extractor never needs raw bytes.
                parts = [
                    str(part.get("text", part))
                    for part in content
                    if isinstance(part, dict)
                ]
                text = "\n".join(p for p in parts if p)
            else:
                text = str(content or "")
            text = text.strip()
            if not text:
                continue
            lines.append(f"[{role}] {text}")
        return "\n\n".join(lines)

    # ------------------------------------------------------------------
    # LLM invocation + parsing
    # ------------------------------------------------------------------

    async def _invoke_llm(
        self,
        *,
        user_id: str,
        manifest: str,
        transcript: str,
    ) -> list[dict[str, Any]]:
        from vestry.runtime.model_routing import ModelSlot, resolve_provider_client

        client, binding = resolve_provider_client(
            ModelSlot.MEMORY_EXTRACTOR,
            provider_registry=self._provider_registry,
        )
        if not getattr(client, "enabled", False):
            raise RuntimeError(
                f"{binding.provider} provider is disabled; memory extractor cannot run"
            )

        user_prompt = build_extractor_user_prompt(
            user_id=user_id, manifest=manifest, turn_transcript=transcript
        )
        response = await client.create(
            model=self.model,
            input=[
                {"role": "system", "content": EXTRACTOR_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            stream=False,
            temperature=_DEFAULT_EXTRACT_TEMPERATURE,
            max_output_tokens=_DEFAULT_EXTRACT_MAX_OUTPUT_TOKENS,
            text={"format": {"type": "json_schema", **EXTRACTOR_OP_SCHEMA}},
            metadata={
                "usage_scenario": "memory_extractor",
                "user_id": user_id,
            },
        )

        text = self._extract_response_text(response)
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            logger.warning(
                "memory_extractor_invalid_json",
                user_id=user_id,
                error=str(exc),
                text_excerpt=text[:200],
            )
            return []
        if not isinstance(parsed, dict):
            return []
        ops = parsed.get("ops")
        if not isinstance(ops, list):
            return []

        # Filter no_ops and structurally-invalid entries on the way out so
        # _apply_op can stay simple.
        clean: list[dict[str, Any]] = []
        for op in ops:
            if not isinstance(op, dict):
                continue
            kind = op.get("op")
            if kind == "no_op":
                continue
            clean.append(op)
        return clean

    @staticmethod
    def _extract_response_text(response: Any) -> str:
        from vestry.infrastructure.clients.xai_responses import extract_response_text

        text = extract_response_text(response)
        if text:
            return text
        if isinstance(response, dict):
            output_text = response.get("output_text")
            if isinstance(output_text, str):
                return output_text
        return ""

    # ------------------------------------------------------------------
    # Op application
    # ------------------------------------------------------------------

    async def _apply_op(
        self,
        *,
        user_id: str,
        session_id: str | None,
        op: dict[str, Any],
    ) -> CuratedMemory | None:
        kind = op.get("op")
        title = op.get("title")
        body = op.get("body")
        memory_type = op.get("memory_type")
        confidence = op.get("confidence", 0.6)
        if kind == "create":
            if memory_type not in MEMORY_TYPES:
                logger.info(
                    "memory_extractor_dropping_invalid_create",
                    reason="unknown_memory_type",
                    memory_type=memory_type,
                )
                return None
            if not isinstance(title, str) or not title.strip():
                return None
            if not isinstance(body, str) or not body.strip():
                return None
            return await self._curated.write(
                user_id=user_id,
                memory_type=str(memory_type),
                title=title.strip(),
                body=body.strip(),
                source=_AGENT_EXTRACT_SOURCE,
                source_session_id=session_id,
                confidence=float(confidence),
            )
        if kind == "supersede":
            supersedes_id_raw = op.get("supersedes_id")
            try:
                old_id = UUID(str(supersedes_id_raw))
            except (TypeError, ValueError):
                logger.info(
                    "memory_extractor_dropping_invalid_supersede",
                    reason="invalid_uuid",
                    supersedes_id=supersedes_id_raw,
                )
                return None
            if not isinstance(title, str) or not title.strip():
                return None
            if not isinstance(body, str) or not body.strip():
                return None
            try:
                return await self._curated.supersede(
                    user_id=user_id,
                    old_id=old_id,
                    new_title=title.strip(),
                    new_body=body.strip(),
                    source=_AGENT_EXTRACT_SOURCE,
                    confidence=float(confidence),
                )
            except LookupError:
                logger.info(
                    "memory_extractor_dropping_invalid_supersede",
                    reason="target_missing",
                    supersedes_id=str(old_id),
                )
                return None
        return None


__all__ = [
    "ExtractorResult",
    "MemoryExtractorNodeService",
]
