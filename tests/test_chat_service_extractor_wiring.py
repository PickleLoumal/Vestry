"""PR3 — wiring between ``LangGraphChatService`` and the post-turn
``MemoryExtractorNodeService``.

We deliberately exercise the chat-service helpers directly rather than
spinning up the full LangGraph stream — that keeps the suite fast and
tightly scoped to what PR3 actually changed:

- ``_remember_called_in_events`` must trip when *either* the
  ``ToolCallEvent`` or the ``ToolResultEvent`` for the inline
  ``remember`` tool is in the turn's event tape (mutual exclusion
  signal for the extractor)
- ``_collect_turn_messages`` always seeds the transcript with the
  user's original query and reads the canonical ``AnswerDocumentEvent``
  (the extractor sees the validated final reply)
- ``_maybe_schedule_memory_extraction`` is a no-op when no extractor
  is wired, dispatches to ``extractor.run`` with
  ``skip_reason="agent_already_remembered"`` when the inline
  ``remember`` tool fired, and otherwise calls ``run`` with no skip
  reason
- ``set_runtime_identity`` propagates user_id / session_id to readers
  inside the ``with`` block and resets them on exit so identity
  cannot leak between concurrent requests sharing an asyncio task
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from vestry.attribution.contracts import AnswerDocument, AttributionGraphSnapshot
from vestry.orchestrator.runtime_context import (
    get_runtime_session_id,
    get_runtime_user_id,
    set_runtime_identity,
)
from vestry.runtime.chat_service import LangGraphChatService
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    ToolCallEvent,
    ToolResultEvent,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _service(
    *,
    extractor: Any | None = None,
    background_tasks: set[asyncio.Task[Any]] | None = None,
) -> LangGraphChatService:
    """A LangGraphChatService stripped down to just what the wiring tests need.

    The runtime / memory / tool dependencies are passed as MagicMocks
    because none of the helpers under test touch them.
    """
    return LangGraphChatService(
        runtime_service=MagicMock(),
        memory_service=None,
        tool_permission_store=None,
        tool_result_store=None,
        tool_registry_factory=None,
        provider_resolver=None,
        memory_extractor=extractor,
        background_tasks=background_tasks,
    )


def _tool_event(
    name: str, *, kind: str = "call", run_id: str = "r-1", seq: int = 0
) -> Any:
    """Build a ``ToolCallEvent`` or ``ToolResultEvent`` for the wiring tests."""
    if kind == "call":
        return ToolCallEvent(
            run_id=run_id,
            sequence=seq,
            call_id="call-x",
            tool_name=name,
        )
    return ToolResultEvent(
        run_id=run_id,
        sequence=seq,
        call_id="call-x",
        tool_name=name,
        status="success",
        output={"ok": True},
    )


def _answer_document(
    text: str,
    *,
    run_id: str = "r-1",
    seq: int = 0,
) -> AnswerDocumentEvent:
    document = AnswerDocument.create(
        document_id=f"doc-{run_id}",
        revision=1,
        visibility="user",
        blocks=(),
        plain_text=text,
    )
    attribution = AttributionGraphSnapshot.create(
        graph_id=f"graph-{run_id}",
        run_id=run_id,
        session_id="session-1",
        document_id=document.document_id,
        revision=document.revision,
        sources=(),
        evidence=(),
        evidence_spans=(),
        claims=(),
        answer_spans=(),
        edges=(),
        assessments=(),
        formulas=(),
        issues=(),
        metrics=(),
    )
    return AnswerDocumentEvent(
        run_id=run_id,
        sequence=seq,
        document=document,
        attribution=attribution,
    )


# ---------------------------------------------------------------------------
# _remember_called_in_events
# ---------------------------------------------------------------------------


def test_remember_called_returns_false_for_unrelated_tool() -> None:
    svc = _service()
    events = [_tool_event("scout", kind="call", seq=1)]
    assert svc._remember_called_in_events(events) is False


def test_remember_called_true_when_tool_call_event_fires() -> None:
    svc = _service()
    events = [
        _tool_event("scout", kind="call", seq=1),
        _tool_event("remember", kind="call", seq=2),
    ]
    assert svc._remember_called_in_events(events) is True


def test_remember_called_true_when_only_tool_result_event_present() -> None:
    """If the call event was suppressed but the result envelope made
    it through, the inline write still happened."""
    svc = _service()
    events = [_tool_event("remember", kind="result", seq=1)]
    assert svc._remember_called_in_events(events) is True


# ---------------------------------------------------------------------------
# _collect_turn_messages
# ---------------------------------------------------------------------------


def test_collect_turn_messages_seeds_with_user_query_only_when_no_assistant() -> None:
    svc = _service()
    msgs = svc._collect_turn_messages([], query="hello")
    assert msgs == [{"role": "user", "content": "hello"}]


def test_collect_turn_messages_uses_validated_answer_document() -> None:
    svc = _service()
    events = [_answer_document("Hello, world", seq=1)]
    msgs = svc._collect_turn_messages(events, query="q")
    assert msgs == [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "Hello, world"},
    ]


def test_collect_turn_messages_inlines_tool_call_markers() -> None:
    svc = _service()
    events = [
        _tool_event("scout", kind="call", seq=2),
        _answer_document("First then more", seq=3),
    ]
    msgs = svc._collect_turn_messages(events, query="q")
    assert msgs[0] == {"role": "user", "content": "q"}
    # Tool calls collapse to ``[tool: name]`` markers — the extractor
    # sees what happened without paging through raw arg JSON.
    assert "[tool: scout]" in msgs[1]["content"]
    assert msgs[1]["content"].endswith("First then more")


# ---------------------------------------------------------------------------
# _maybe_schedule_memory_extraction
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_schedule_no_op_when_extractor_missing() -> None:
    svc = _service(extractor=None)
    # Should not raise even with no extractor.
    svc._maybe_schedule_memory_extraction(
        user_id="u-1", session_id="s-1", query="q", events=[]
    )


@pytest.mark.asyncio
async def test_schedule_calls_extractor_run_when_enabled() -> None:
    extractor = MagicMock()
    extractor.run = AsyncMock(
        return_value=MagicMock(
            status="no_op",
            reason=None,
            ops_applied=0,
            ops_proposed=0,
        )
    )
    background: set[asyncio.Task[Any]] = set()

    svc = _service(extractor=extractor, background_tasks=background)
    svc._maybe_schedule_memory_extraction(
        user_id="u-1", session_id="s-1", query="q", events=[]
    )

    assert background, "extractor task must be tracked for shutdown drain"
    task = next(iter(background))
    await task

    extractor.run.assert_awaited_once()
    kwargs = extractor.run.await_args.kwargs
    assert kwargs["user_id"] == "u-1"
    assert kwargs["session_id"] == "s-1"
    assert kwargs["skip_reason"] is None


@pytest.mark.asyncio
async def test_schedule_passes_skip_reason_when_remember_called() -> None:
    extractor = MagicMock()
    extractor.run = AsyncMock(
        return_value=MagicMock(
            status="skipped",
            reason="agent_already_remembered",
            ops_applied=0,
            ops_proposed=0,
        )
    )
    background: set[asyncio.Task[Any]] = set()
    svc = _service(extractor=extractor, background_tasks=background)

    events = [_tool_event("remember", kind="call", seq=1)]
    svc._maybe_schedule_memory_extraction(
        user_id="u-1", session_id="s-1", query="q", events=events
    )

    task = next(iter(background))
    await task
    extractor.run.assert_awaited_once()
    assert extractor.run.await_args.kwargs["skip_reason"] == "agent_already_remembered"


@pytest.mark.asyncio
async def test_schedule_swallows_extractor_failure_and_logs() -> None:
    """Background extractor failures must NOT propagate — the user has
    already received their reply by the time we get here."""
    extractor = MagicMock()
    extractor.run = AsyncMock(side_effect=RuntimeError("kaboom"))
    background: set[asyncio.Task[Any]] = set()
    svc = _service(extractor=extractor, background_tasks=background)

    svc._maybe_schedule_memory_extraction(
        user_id="u-1", session_id="s-1", query="q", events=[]
    )
    task = next(iter(background))
    # The wrapper catches the exception itself, so the task ends cleanly.
    await task
    assert task.done()
    assert task.exception() is None


@pytest.mark.asyncio
async def test_schedule_skips_when_user_id_blank() -> None:
    extractor = MagicMock()
    extractor.run = AsyncMock(return_value=None)
    svc = _service(extractor=extractor)

    svc._maybe_schedule_memory_extraction(
        user_id="", session_id="s-1", query="q", events=[]
    )
    extractor.run.assert_not_awaited()


# ---------------------------------------------------------------------------
# ContextVar lifetime around set_runtime_identity
# ---------------------------------------------------------------------------


def test_set_runtime_identity_resets_on_exit_even_after_exception() -> None:
    """A node failure inside the chat-service ``with`` block must not
    leak identity into the next request. We exercise that contract
    directly here so the chat-service wrapper inherits the guarantee
    for free."""
    assert get_runtime_user_id() is None
    assert get_runtime_session_id() is None

    with (
        pytest.raises(RuntimeError),
        set_runtime_identity(user_id="u-x", session_id="s-x"),
    ):
        assert get_runtime_user_id() == "u-x"
        assert get_runtime_session_id() == "s-x"
        raise RuntimeError("simulated graph failure")

    # Both vars must have been reset, not just user_id.
    assert get_runtime_user_id() is None
    assert get_runtime_session_id() is None
