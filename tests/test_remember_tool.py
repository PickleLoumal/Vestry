"""PR3 — agent-facing ``remember`` tool handler.

Pure-Python tests for the closure built by ``make_remember_handler``. We
mock ``CuratedMemoryService`` so the suite has no Postgres dependency:
the *integration* between the handler and the real curated table is
already covered by ``tests/test_curated_memory_service.py`` — what
matters here is that the handler:

- returns a structured ``{"ok": False, "error": ...}`` envelope rather
  than re-raising into the synthesis loop (the LLM has to *see* the
  failure to react)
- resolves identity from ``vestry.orchestrator.runtime_context``
  (ContextVars), not from tool arguments
- hard-codes ``source="agent_inline"`` so PR4's dream consolidation
  knows this row was deliberately authored by the agent
- routes to ``write`` vs. ``supersede`` purely on whether
  ``supersedes_id`` was supplied
- fires ``on_write`` exactly once on success (used by chat-service to
  flip the per-turn ``remember_called`` mutual-exclusion flag)
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from vestry.infrastructure.rag.models import CuratedMemory
from vestry.orchestrator.runtime_context import set_runtime_identity
from vestry.orchestrator.tools_remember import (
    REMEMBER_TOOL_NAME,
    REMEMBER_TOOL_SCHEMA,
    make_remember_handler,
    render_remember_tool_description,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _curated_row(
    *,
    user_id: str = "u-test",
    memory_type: str = "user_profile",
    title: str = "Saved title",
    body: str = "Saved body",
    source: str = "agent_inline",
    memory_id: UUID | None = None,
) -> CuratedMemory:
    return CuratedMemory(
        id=memory_id or uuid4(),
        user_id=user_id,
        memory_type=memory_type,
        title=title,
        body=body,
        source=source,
        source_session_id=None,
        confidence=0.9,
        superseded_by=None,
        last_referenced_at=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def _curated_mock(
    *,
    write_returns: CuratedMemory | None = None,
    write_raises: BaseException | None = None,
    supersede_returns: CuratedMemory | None = None,
    supersede_raises: BaseException | None = None,
) -> MagicMock:
    """A MagicMock with awaitable ``write`` / ``supersede`` methods.

    Avoids importing ``CuratedMemoryService`` to keep the fake light;
    the handler only ever calls these two coroutines on it.
    """
    mock = MagicMock()
    mock.write = AsyncMock(
        return_value=write_returns,
        side_effect=write_raises,
    )
    mock.supersede = AsyncMock(
        return_value=supersede_returns,
        side_effect=supersede_raises,
    )
    return mock


# ---------------------------------------------------------------------------
# Tool descriptor
# ---------------------------------------------------------------------------


def test_tool_name_and_schema_shape() -> None:
    """The schema is the LLM's only contract — its surface must stay
    stable. Catching accidental key/required regressions early avoids
    silently breaking older models that cache tool descriptors."""
    assert REMEMBER_TOOL_NAME == "remember"
    assert REMEMBER_TOOL_SCHEMA["type"] == "object"
    assert REMEMBER_TOOL_SCHEMA["additionalProperties"] is False
    props = REMEMBER_TOOL_SCHEMA["properties"]
    assert set(props.keys()) == {
        "memory_type",
        "title",
        "body",
        "supersedes_id",
        "confidence",
    }
    assert REMEMBER_TOOL_SCHEMA["required"] == ["memory_type", "title", "body"]
    body_description = props["body"]["description"]
    assert "Markdown body" in body_description
    assert "'**Why:** ...'" in body_description
    assert "'**How to apply:** ...'" in body_description
    # user_id / session_id / source MUST NOT be model-supplied — they are
    # resolved server-side via ContextVars.
    assert "user_id" not in props
    assert "session_id" not in props
    assert "source" not in props


def test_render_description_inlines_taxonomy_and_what_not_to_save() -> None:
    desc = render_remember_tool_description(
        taxonomy_nudge="NUDGE_X",
        what_not_to_save="DO_NOT_SAVE_Y",
    )
    assert "NUDGE_X" in desc
    assert "DO_NOT_SAVE_Y" in desc
    assert desc.startswith("Save a long-term curated memory")


# ---------------------------------------------------------------------------
# Identity resolution
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_handler_errors_when_no_runtime_user_id() -> None:
    curated = _curated_mock()
    handler = make_remember_handler(
        curated,
        user_id_resolver=lambda: None,
        session_id_resolver=lambda: None,
    )

    result = await handler(
        {"memory_type": "user_profile", "title": "x", "body": "y"}
    )

    assert result["ok"] is False
    assert result["error"] == "no_runtime_identity"
    curated.write.assert_not_awaited()
    curated.supersede.assert_not_awaited()


@pytest.mark.asyncio
async def test_handler_picks_up_identity_from_contextvars() -> None:
    """Real chat-service path: identity sits on the ContextVars and the
    handler reads it without the model getting to forge it."""
    written = _curated_row(user_id="u-from-cv")
    curated = _curated_mock(write_returns=written)
    handler = make_remember_handler(curated)

    with set_runtime_identity(user_id="u-from-cv", session_id="sess-1"):
        result = await handler(
            {
                "memory_type": "user_profile",
                "title": "title-from-llm",
                "body": "body-from-llm",
            }
        )

    assert result["ok"] is True
    curated.write.assert_awaited_once()
    kwargs = curated.write.await_args.kwargs
    assert kwargs["user_id"] == "u-from-cv"
    assert kwargs["source_session_id"] == "sess-1"
    # Hard-coded — the LLM cannot influence which source bucket the row
    # lands in (PR4 dream guardrails depend on this).
    assert kwargs["source"] == "agent_inline"


# ---------------------------------------------------------------------------
# Validation envelope
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_handler_rejects_unknown_memory_type_without_calling_curated() -> None:
    curated = _curated_mock()
    handler = make_remember_handler(
        curated, user_id_resolver=lambda: "u-1", session_id_resolver=lambda: None
    )

    result = await handler(
        {"memory_type": "not_a_real_type", "title": "t", "body": "b"}
    )

    assert result["ok"] is False
    assert result["error"] == "invalid_memory_type"
    curated.write.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "args, expected_error",
    [
        ({"memory_type": "user_profile", "title": "  ", "body": "b"}, "invalid_title"),
        ({"memory_type": "user_profile", "title": "t", "body": ""}, "invalid_body"),
        ({"memory_type": "user_profile", "title": "t" * 130, "body": "b"}, "title_too_long"),
        (
            {"memory_type": "user_profile", "title": "t", "body": "b" * 2100},
            "body_too_long",
        ),
        (
            {"memory_type": "user_profile", "title": "t", "body": "b", "confidence": 1.5},
            "invalid_confidence",
        ),
        (
            {"memory_type": "user_profile", "title": "t", "body": "b", "confidence": "nope"},
            "invalid_confidence",
        ),
    ],
)
async def test_handler_rejects_bad_args_with_structured_envelope(
    args: dict, expected_error: str
) -> None:
    curated = _curated_mock()
    handler = make_remember_handler(
        curated, user_id_resolver=lambda: "u-1", session_id_resolver=lambda: None
    )

    result = await handler(args)

    assert result["ok"] is False
    assert result["error"] == expected_error
    curated.write.assert_not_awaited()


@pytest.mark.asyncio
async def test_handler_rejects_invalid_supersedes_uuid() -> None:
    curated = _curated_mock()
    handler = make_remember_handler(
        curated, user_id_resolver=lambda: "u-1", session_id_resolver=lambda: None
    )

    result = await handler(
        {
            "memory_type": "user_profile",
            "title": "t",
            "body": "b",
            "supersedes_id": "not-a-uuid",
        }
    )

    assert result["ok"] is False
    assert result["error"] == "invalid_supersedes_id"
    curated.write.assert_not_awaited()
    curated.supersede.assert_not_awaited()


# ---------------------------------------------------------------------------
# Routing: create vs. supersede
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_path_returns_op_create_and_calls_write() -> None:
    written = _curated_row(memory_type="financial_state", title="Saved", body="Body")
    curated = _curated_mock(write_returns=written)
    handler = make_remember_handler(
        curated,
        user_id_resolver=lambda: "u-1",
        session_id_resolver=lambda: "sess-A",
    )

    result = await handler(
        {
            "memory_type": "financial_state",
            "title": "  Saved  ",
            "body": "  Body  ",
            "confidence": 0.42,
        }
    )

    assert result == {
        "ok": True,
        "op": "create",
        "memory_id": str(written.id),
        "memory_type": "financial_state",
        "title": "Saved",
        "message": f"Saved curated financial_state memory ({written.id}).",
    }
    curated.supersede.assert_not_awaited()
    curated.write.assert_awaited_once()
    kwargs = curated.write.await_args.kwargs
    # Whitespace stripped before persist.
    assert kwargs["title"] == "Saved"
    assert kwargs["body"] == "Body"
    assert kwargs["confidence"] == pytest.approx(0.42)


@pytest.mark.asyncio
async def test_supersede_path_routes_through_supersede_with_old_id() -> None:
    old_id = uuid4()
    new = _curated_row(memory_type="user_profile", memory_id=uuid4())
    curated = _curated_mock(supersede_returns=new)
    handler = make_remember_handler(
        curated,
        user_id_resolver=lambda: "u-1",
        session_id_resolver=lambda: "sess-A",
    )

    result = await handler(
        {
            "memory_type": "user_profile",
            "title": "New title",
            "body": "New body",
            "supersedes_id": str(old_id),
        }
    )

    assert result["ok"] is True
    assert result["op"] == "supersede"
    assert result["memory_id"] == str(new.id)
    curated.write.assert_not_awaited()
    curated.supersede.assert_awaited_once()
    kwargs = curated.supersede.await_args.kwargs
    assert kwargs["old_id"] == old_id
    assert kwargs["source"] == "agent_inline"


@pytest.mark.asyncio
async def test_supersede_unknown_target_returns_structured_error() -> None:
    curated = _curated_mock(supersede_raises=LookupError("missing row"))
    handler = make_remember_handler(
        curated, user_id_resolver=lambda: "u-1", session_id_resolver=lambda: None
    )

    result = await handler(
        {
            "memory_type": "user_profile",
            "title": "t",
            "body": "b",
            "supersedes_id": str(uuid4()),
        }
    )

    assert result["ok"] is False
    assert result["error"] == "supersede_target_missing"
    assert "missing row" in result["message"]


@pytest.mark.asyncio
async def test_unexpected_write_exception_returns_envelope_not_raises() -> None:
    """The synthesis loop must not see an exception — the LLM has to
    receive the failure as a tool result so it can react / retry."""
    curated = _curated_mock(write_raises=RuntimeError("db gone"))
    handler = make_remember_handler(
        curated, user_id_resolver=lambda: "u-1", session_id_resolver=lambda: None
    )

    result = await handler(
        {"memory_type": "playbook", "title": "t", "body": "b"}
    )

    assert result["ok"] is False
    assert result["error"] == "write_failed"
    assert "db gone" in result["message"]


# ---------------------------------------------------------------------------
# on_write callback
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_on_write_fires_with_new_memory_id_after_create() -> None:
    written = _curated_row()
    curated = _curated_mock(write_returns=written)
    seen: list[UUID] = []

    handler = make_remember_handler(
        curated,
        on_write=seen.append,
        user_id_resolver=lambda: "u-1",
        session_id_resolver=lambda: None,
    )

    result = await handler(
        {"memory_type": "user_profile", "title": "t", "body": "b"}
    )

    assert result["ok"] is True
    assert seen == [written.id]


@pytest.mark.asyncio
async def test_on_write_callback_failure_does_not_corrupt_response() -> None:
    """A bad on_write must be isolated — the write already succeeded so
    we still hand the LLM the success envelope; the callback's job is
    just bookkeeping for the chat service."""
    written = _curated_row()
    curated = _curated_mock(write_returns=written)

    def _broken(_id: UUID) -> None:
        raise RuntimeError("callback boom")

    handler = make_remember_handler(
        curated,
        on_write=_broken,
        user_id_resolver=lambda: "u-1",
        session_id_resolver=lambda: None,
    )

    result = await handler(
        {"memory_type": "user_profile", "title": "t", "body": "b"}
    )
    assert result["ok"] is True
    assert result["op"] == "create"


@pytest.mark.asyncio
async def test_on_write_does_not_fire_on_validation_failure() -> None:
    curated = _curated_mock()
    seen: list[UUID] = []
    handler = make_remember_handler(
        curated,
        on_write=seen.append,
        user_id_resolver=lambda: "u-1",
        session_id_resolver=lambda: None,
    )

    result = await handler(
        {"memory_type": "garbage", "title": "t", "body": "b"}
    )

    assert result["ok"] is False
    assert seen == []
