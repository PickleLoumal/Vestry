"""The ``remember`` tool — agent-driven curated-memory writes (PR3).

Lives in its own module so the already-1700-line ``tools.py`` does not
have to grow. Exposes:

- ``REMEMBER_TOOL_SCHEMA``  - the JSON schema the LLM sees
- ``render_remember_tool_description`` - pure helper for testability
- ``make_remember_handler`` - closure factory binding the tool to a
  concrete ``CuratedMemoryService`` and a runtime identity resolver
- ``REMEMBER_TOOL_NAME`` - the name string registered in the tool pool

Behavioural contract (same shape as Claude Code's bundled `remember`
skill, adapted for Vestry's 4 memory types):

- The handler **never** raises into the synthesis loop — every error
  becomes ``{"ok": False, "error": "..."}`` so the model sees the
  failure and can either fix the args or abandon the write. The
  existing tool dispatch happily passes that envelope back to the LLM.
- Identity (``user_id`` / ``session_id``) is read from the
  ``vestry.orchestrator.runtime_context`` ContextVars, NOT from tool
  arguments — the LLM cannot forge a write to a different user.
- ``source`` is hard-coded to ``"agent_inline"`` so PR4's dream
  consolidation can distinguish agent-curated from auto-extracted
  rows (they get different deletion guardrails).
- ``on_write`` callback is fired after a successful create / supersede.
  The chat service uses this to set the per-turn
  ``remember_called`` flag for mutual exclusion with the post-stream
  ``MemoryExtractorNode`` (CC's ``hasMemoryWritesSince`` analog).
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable
from uuid import UUID

from vestry.infrastructure.rag.curated import CuratedMemoryService
from vestry.logging import get_logger
from vestry.orchestrator.prompts.memory_taxonomy import (
    MEMORY_TYPES,
    REMEMBER_TOOL_USAGE_NUDGE,
    WHAT_NOT_TO_SAVE_SECTION,
)
from vestry.orchestrator.runtime_context import (
    get_runtime_session_id,
    get_runtime_user_id,
)

logger = get_logger(__name__)

REMEMBER_TOOL_NAME = "remember"
_AGENT_INLINE_SOURCE = "agent_inline"
_DEFAULT_CONFIDENCE = 0.9
_TITLE_MAX = 120
_BODY_MAX = 2000


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------
#
# Mirrors the kwargs of ``CuratedMemoryService.write`` / ``.supersede``.
# Kept intentionally small — every additional field is one more thing the
# LLM can hallucinate. ``user_id`` / ``session_id`` / ``source`` are NOT
# present: they are resolved server-side.

REMEMBER_TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "memory_type": {
            "type": "string",
            "enum": list(MEMORY_TYPES),
            "description": (
                "Which curated-memory bucket this fact belongs to. See the "
                "memory taxonomy in the system prompt for definitions."
            ),
        },
        "title": {
            "type": "string",
            "maxLength": _TITLE_MAX,
            "description": (
                "One-line selector (≤120 chars). LLM-driven manifest "
                "pickers use this; aim for something a future you would "
                "scan and immediately understand."
            ),
        },
        "body": {
            "type": "string",
            "maxLength": _BODY_MAX,
            "description": (
                "Markdown body with separate paragraphs: durable fact, "
                "'**Why:** ...', then '**How to apply:** ...'. ≤2000 "
                "chars. Do NOT paste live numbers, [ref:...] tokens, "
                "or transient state."
            ),
        },
        "supersedes_id": {
            "type": "string",
            "nullable": True,
            "description": (
                "uuid of an existing curated memory this replaces. When "
                "set, the call rewrites the entry instead of creating a "
                "near-duplicate. Memory_type of the new row is inherited "
                "from the old row."
            ),
            "default": None,
        },
        "confidence": {
            "type": "number",
            "minimum": 0,
            "maximum": 1,
            "default": _DEFAULT_CONFIDENCE,
            "description": (
                "Self-rated confidence in this memory (0..1). Default 0.9 "
                "for the agent-inline path because the agent is deciding "
                "explicitly; lower it when you are saving a tentative or "
                "second-hand fact."
            ),
        },
    },
    "required": ["memory_type", "title", "body"],
}


def render_remember_tool_description(
    *,
    taxonomy_nudge: str = REMEMBER_TOOL_USAGE_NUDGE,
    what_not_to_save: str = WHAT_NOT_TO_SAVE_SECTION,
) -> str:
    """Build the tool description shown to the LLM at the call site.

    Inlines a short excerpt of the taxonomy nudge + the what-NOT-to-save
    rules so the agent sees the rules right where it picks the
    arguments. Pure function so tests can assert on the exact string.
    """
    return (
        "Save a long-term curated memory about this user. "
        "Use this when the user states a stable fact, preference, "
        "constraint, recurring obligation, or when you (with the user) "
        "settle on a repeatable workflow.\n\n"
        f"{taxonomy_nudge.strip()}\n\n"
        f"{what_not_to_save.strip()}"
    )


# ---------------------------------------------------------------------------
# Handler factory
# ---------------------------------------------------------------------------


def make_remember_handler(
    curated: CuratedMemoryService,
    *,
    on_write: Callable[[UUID], None] | None = None,
    user_id_resolver: Callable[[], str | None] = get_runtime_user_id,
    session_id_resolver: Callable[[], str | None] = get_runtime_session_id,
) -> Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]:
    """Build a ``ToolHandler`` closure bound to ``curated``.

    Parameters
    ----------
    curated:
        The ``CuratedMemoryService`` to write through.
    on_write:
        Optional callback fired with the new memory's id after a
        successful create / supersede. Used by the chat service to flip
        the per-turn ``remember_called`` flag.
    user_id_resolver / session_id_resolver:
        Default to the ContextVar readers in ``runtime_context``;
        overridable in tests so handlers can be exercised without
        installing a runtime scope.

    Returns
    -------
    An async callable matching ``ToolHandler`` from ``tool_contract``.
    """

    async def _handler(arguments: dict[str, Any]) -> dict[str, Any]:
        user_id = user_id_resolver()
        if not user_id:
            return _err(
                "no_runtime_identity",
                "remember tool was called outside a chat-service scope; "
                "user_id is unknown. The write was not applied.",
            )

        session_id = session_id_resolver()

        # --- argument coercion (defensive — schema already validated by LLM,
        # but the handler is the only thing standing between bad args and
        # an inconsistent row, so verify again).
        memory_type = arguments.get("memory_type")
        title = arguments.get("title")
        body = arguments.get("body")
        supersedes_id_raw = arguments.get("supersedes_id")
        confidence = arguments.get("confidence", _DEFAULT_CONFIDENCE)

        validation = _validate_args(
            memory_type=memory_type,
            title=title,
            body=body,
            confidence=confidence,
        )
        if validation is not None:
            return validation

        supersedes_id: UUID | None = None
        if supersedes_id_raw is not None and supersedes_id_raw != "":
            try:
                supersedes_id = UUID(str(supersedes_id_raw))
            except (TypeError, ValueError):
                return _err(
                    "invalid_supersedes_id",
                    f"supersedes_id={supersedes_id_raw!r} is not a valid uuid",
                )

        try:
            if supersedes_id is None:
                memory = await curated.write(
                    user_id=user_id,
                    memory_type=str(memory_type),
                    title=str(title).strip(),
                    body=str(body).strip(),
                    source=_AGENT_INLINE_SOURCE,
                    source_session_id=session_id,
                    confidence=float(confidence),
                )
                op = "create"
            else:
                memory = await curated.supersede(
                    user_id=user_id,
                    old_id=supersedes_id,
                    new_title=str(title).strip(),
                    new_body=str(body).strip(),
                    source=_AGENT_INLINE_SOURCE,
                    confidence=float(confidence),
                )
                op = "supersede"
        except LookupError as exc:
            return _err("supersede_target_missing", str(exc))
        except Exception as exc:  # noqa: BLE001 - tool boundary
            logger.warning(
                "remember_tool_write_failed",
                error=str(exc),
                memory_type=memory_type,
                user_id=user_id,
            )
            return _err("write_failed", str(exc))

        if on_write is not None:
            try:
                on_write(memory.id)
            except Exception as exc:  # noqa: BLE001 - callback isolation
                logger.warning("remember_tool_on_write_callback_failed", error=str(exc))

        message = _format_dispatch_message(op=op, memory_id=memory.id, memory_type=memory.memory_type)
        return {
            "ok": True,
            "op": op,
            "memory_id": str(memory.id),
            "memory_type": memory.memory_type,
            "title": memory.title,
            "message": message,
        }

    return _handler


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _validate_args(
    *,
    memory_type: Any,
    title: Any,
    body: Any,
    confidence: Any,
) -> dict[str, Any] | None:
    if not isinstance(memory_type, str) or memory_type not in MEMORY_TYPES:
        return _err(
            "invalid_memory_type",
            f"memory_type must be one of {list(MEMORY_TYPES)}; got {memory_type!r}",
        )
    if not isinstance(title, str) or not title.strip():
        return _err("invalid_title", "title must be a non-empty string")
    if len(title) > _TITLE_MAX:
        return _err(
            "title_too_long",
            f"title length {len(title)} exceeds {_TITLE_MAX}",
        )
    if not isinstance(body, str) or not body.strip():
        return _err("invalid_body", "body must be a non-empty string")
    if len(body) > _BODY_MAX:
        return _err(
            "body_too_long",
            f"body length {len(body)} exceeds {_BODY_MAX}",
        )
    try:
        c = float(confidence)
    except (TypeError, ValueError):
        return _err("invalid_confidence", f"confidence must be numeric; got {confidence!r}")
    if not (0.0 <= c <= 1.0):
        return _err("invalid_confidence", f"confidence must be in [0,1]; got {c}")
    return None


def _err(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error": code, "message": message}


def _format_dispatch_message(*, op: str, memory_id: UUID, memory_type: str) -> str:
    if op == "create":
        return f"Saved curated {memory_type} memory ({memory_id})."
    return f"Superseded curated {memory_type} memory; new id {memory_id}."


__all__ = [
    "REMEMBER_TOOL_NAME",
    "REMEMBER_TOOL_SCHEMA",
    "make_remember_handler",
    "render_remember_tool_description",
]
