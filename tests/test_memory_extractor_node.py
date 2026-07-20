"""PR3 — ``MemoryExtractorNodeService`` post-turn extractor.

The extractor is the second of the two write paths into curated
memory; the first is the inline ``remember`` tool. These tests pin the
behaviours that make the two paths *safely coexist*:

- ``skip_reason="agent_already_remembered"`` short-circuits but still
  advances the cursor — without that, the next turn would re-extract
  the same transcript on top of the agent's inline write.
- The throttle counter must not run away: every eligible call advances
  the cursor regardless of whether the LLM is actually invoked.
- A coalesce slot collapses overlapping turns into a single trailing
  pass so a chatty user doesn't issue N parallel LLM calls.
- LLM failure modes (invalid JSON, bare ``no_op``, structurally bad
  ops) must never raise — the chat-service task scheduling us has
  already sent the user their reply.
- ``create``/``supersede`` ops apply through the curated service with
  the right ``source="agent_extract"`` tag (PR4 dream uses this to
  decide deletion guardrails).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from vestry.config import Settings
from vestry.infrastructure.rag.models import CuratedMemory
from vestry.orchestrator.langgraph.memory_extractor import (
    ExtractorResult,
    MemoryExtractorNodeService,
)
from vestry.runtime.model_routing import (
    ModelSlot,
    SlotOverride,
    UserModelPreferences,
    preferences_scope,
)


def _extractor_prefs(*, enabled: bool) -> UserModelPreferences:
    return UserModelPreferences(
        overrides={
            ModelSlot.MEMORY_EXTRACTOR: SlotOverride(
                provider="xai",
                model="grok-4-1-fast-reasoning",
                enabled=enabled,
            )
        }
    )


@pytest.fixture(autouse=True)
def _enable_memory_extractor_slot():
    """Enablement comes from the memory_extractor model slot (settings page)."""
    with preferences_scope(_extractor_prefs(enabled=True)):
        yield


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _settings(
    *,
    enabled: bool = True,
    throttle: int = 1,
    model: str | None = "test-model",
) -> Settings:
    """Build a real Settings with curated/extract knobs flipped on.

    We instantiate ``Settings`` directly rather than reading from env so
    individual tests can flex one knob without leaking through
    ``get_settings()`` cache.
    """
    return Settings(
        extract_memories_enabled=enabled,
        extract_memories_throttle_turns=throttle,
        extract_memories_model=model,
    )


def _curated_row(
    *,
    user_id: str = "u-x",
    memory_type: str = "user_profile",
    title: str = "T",
    body: str = "B",
    memory_id: UUID | None = None,
) -> CuratedMemory:
    return CuratedMemory(
        id=memory_id or uuid4(),
        user_id=user_id,
        memory_type=memory_type,
        title=title,
        body=body,
        source="agent_extract",
        source_session_id=None,
        confidence=0.6,
        superseded_by=None,
        last_referenced_at=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def _curated_mock(
    *,
    list_returns: list[CuratedMemory] | None = None,
    write_returns: CuratedMemory | None = None,
    write_raises: BaseException | None = None,
    supersede_returns: CuratedMemory | None = None,
    supersede_raises: BaseException | None = None,
) -> MagicMock:
    mock = MagicMock()
    mock.list_for_user = AsyncMock(return_value=list_returns or [])
    mock.write = AsyncMock(
        return_value=write_returns,
        side_effect=write_raises,
    )
    mock.supersede = AsyncMock(
        return_value=supersede_returns,
        side_effect=supersede_raises,
    )
    return mock


def _xai_response(text: str) -> dict[str, Any]:
    return {
        "output": [
            {
                "type": "message",
                "content": [{"type": "output_text", "text": text}],
            }
        ]
    }


def _provider_registry(*, response_text: str, enabled: bool = True) -> MagicMock:
    """A registry that resolves to an xAI-style client returning ``response_text``."""
    client = MagicMock()
    client.enabled = enabled
    client.create = AsyncMock(return_value=_xai_response(response_text))

    resolved = MagicMock()
    resolved.client = client

    registry = MagicMock()
    registry.resolve = MagicMock(return_value=resolved)
    return registry


def _make(
    *,
    settings: Settings | None = None,
    curated: MagicMock | None = None,
    response_text: str = '{"ops": []}',
    enabled_client: bool = True,
) -> tuple[MemoryExtractorNodeService, MagicMock, MagicMock]:
    settings = settings or _settings()
    curated = curated or _curated_mock()
    registry = _provider_registry(
        response_text=response_text, enabled=enabled_client
    )
    svc = MemoryExtractorNodeService(
        curated=curated,
        provider_registry=registry,
        settings=settings,
    )
    return svc, curated, registry


def _msgs(n: int = 2) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i in range(n):
        out.append({"role": "user", "content": f"q{i}"})
        out.append({"role": "assistant", "content": f"a{i}"})
    return out


# ---------------------------------------------------------------------------
# Skip / mutual-exclusion paths
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_skip_reason_short_circuits_but_advances_cursor() -> None:
    """The agent already wrote inline — we MUST NOT re-extract from the
    same transcript on the next turn, so the cursor advances even
    though the LLM is never called."""
    svc, curated, registry = _make()

    msgs = _msgs(3)
    result = await svc.run(
        user_id="u-1",
        session_id="sess-A",
        messages_since_cursor=msgs,
        skip_reason="agent_already_remembered",
    )

    assert result.status == "skipped"
    assert result.reason == "agent_already_remembered"
    assert result.cursor_advanced is True
    registry.resolve.assert_not_called()
    curated.write.assert_not_awaited()

    state = svc._states["u-1"]  # noqa: SLF001 - whitebox cursor check
    assert state.cursor_message_count == len(msgs)


@pytest.mark.asyncio
async def test_disabled_slot_skips_with_cursor_advance() -> None:
    svc, _curated, registry = _make(settings=_settings(enabled=False))
    with preferences_scope(_extractor_prefs(enabled=False)):
        result = await svc.run(
            user_id="u-1",
            session_id=None,
            messages_since_cursor=_msgs(),
        )
    assert result.status == "skipped"
    assert result.reason == "feature_off"
    assert result.cursor_advanced is True
    registry.resolve.assert_not_called()


@pytest.mark.asyncio
async def test_empty_transcript_is_no_op() -> None:
    svc, _curated, registry = _make()
    result = await svc.run(
        user_id="u-1",
        session_id=None,
        messages_since_cursor=[],
    )
    assert result.status == "no_op"
    registry.resolve.assert_not_called()


@pytest.mark.asyncio
async def test_missing_user_id_returns_error() -> None:
    svc, _curated, _registry = _make()
    result = await svc.run(
        user_id="", session_id=None, messages_since_cursor=_msgs()
    )
    assert result.status == "error"
    assert result.reason == "missing_user_id"


# ---------------------------------------------------------------------------
# Throttle
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_throttle_skips_first_n_minus_one_then_runs_on_nth() -> None:
    """N=3 -> calls 1 and 2 are skipped (counter advances), call 3 fires
    the LLM and resets the counter."""
    svc, curated, registry = _make(
        settings=_settings(throttle=3),
        response_text='{"ops": []}',
    )

    for i in (1, 2):
        result = await svc.run(
            user_id="u-1", session_id=None, messages_since_cursor=_msgs()
        )
        assert result.status == "skipped"
        assert result.reason == f"throttled:{i}/3"
        assert result.cursor_advanced is True

    result = await svc.run(
        user_id="u-1", session_id=None, messages_since_cursor=_msgs()
    )
    assert result.status == "no_op"
    registry.resolve.assert_called_once()


# ---------------------------------------------------------------------------
# LLM parsing tolerance
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_invalid_json_returns_no_op_does_not_raise() -> None:
    svc, _curated, _reg = _make(response_text="not json at all")
    result = await svc.run(
        user_id="u-1", session_id=None, messages_since_cursor=_msgs()
    )
    assert result.status == "no_op"
    assert result.ops_applied == 0


@pytest.mark.asyncio
async def test_no_op_response_filtered_to_no_op() -> None:
    svc, curated, _reg = _make(
        response_text=json.dumps({"ops": [{"op": "no_op"}]}),
    )
    result = await svc.run(
        user_id="u-1", session_id=None, messages_since_cursor=_msgs()
    )
    assert result.status == "no_op"
    curated.write.assert_not_awaited()


@pytest.mark.asyncio
async def test_disabled_xai_client_recorded_as_error_not_raised() -> None:
    svc, _curated, _reg = _make(
        response_text='{"ops": []}', enabled_client=False
    )
    result = await svc.run(
        user_id="u-1", session_id=None, messages_since_cursor=_msgs()
    )
    assert result.status == "error"
    assert result.error and "provider is disabled" in result.error


# ---------------------------------------------------------------------------
# Apply ops
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_op_applies_via_curated_write_with_agent_extract_source() -> None:
    new = _curated_row(memory_type="user_profile", title="t", body="b")
    curated = _curated_mock(write_returns=new)

    svc, _, _ = _make(
        curated=curated,
        response_text=json.dumps(
            {
                "ops": [
                    {
                        "op": "create",
                        "memory_type": "user_profile",
                        "title": "  t  ",
                        "body": "  b  ",
                        "confidence": 0.7,
                    }
                ]
            }
        ),
    )

    result = await svc.run(
        user_id="u-9",
        session_id="sess-X",
        messages_since_cursor=_msgs(),
    )

    assert result.status == "applied"
    assert result.ops_applied == 1
    assert result.written_ids == (new.id,)
    curated.write.assert_awaited_once()
    kwargs = curated.write.await_args.kwargs
    assert kwargs["user_id"] == "u-9"
    assert kwargs["source"] == "agent_extract"
    assert kwargs["source_session_id"] == "sess-X"
    assert kwargs["title"] == "t"
    assert kwargs["body"] == "b"


@pytest.mark.asyncio
async def test_create_op_with_unknown_memory_type_dropped_silently() -> None:
    """Schema is closed but the LLM sometimes hallucinates new types —
    the per-op guard prevents one bad op from crashing the batch."""
    curated = _curated_mock(write_returns=None)
    svc, _, _ = _make(
        curated=curated,
        response_text=json.dumps(
            {
                "ops": [
                    {
                        "op": "create",
                        "memory_type": "tax_advice",  # not in MEMORY_TYPES
                        "title": "t",
                        "body": "b",
                    }
                ]
            }
        ),
    )

    result = await svc.run(
        user_id="u-1", session_id=None, messages_since_cursor=_msgs()
    )
    assert result.status == "no_op"
    assert result.ops_proposed == 1
    assert result.ops_applied == 0
    curated.write.assert_not_awaited()


@pytest.mark.asyncio
async def test_supersede_op_routes_through_supersede_with_uuid() -> None:
    new = _curated_row(memory_type="financial_state")
    curated = _curated_mock(supersede_returns=new)
    old_id = uuid4()

    svc, _, _ = _make(
        curated=curated,
        response_text=json.dumps(
            {
                "ops": [
                    {
                        "op": "supersede",
                        "supersedes_id": str(old_id),
                        "memory_type": "financial_state",
                        "title": "new title",
                        "body": "new body",
                        "confidence": 0.9,
                    }
                ]
            }
        ),
    )

    result = await svc.run(
        user_id="u-1", session_id="sess-A", messages_since_cursor=_msgs()
    )
    assert result.status == "applied"
    assert result.ops_applied == 1
    curated.supersede.assert_awaited_once()
    kwargs = curated.supersede.await_args.kwargs
    assert kwargs["old_id"] == old_id
    assert kwargs["source"] == "agent_extract"


@pytest.mark.asyncio
async def test_supersede_with_invalid_uuid_dropped() -> None:
    curated = _curated_mock()
    svc, _, _ = _make(
        curated=curated,
        response_text=json.dumps(
            {
                "ops": [
                    {
                        "op": "supersede",
                        "supersedes_id": "not-a-uuid",
                        "title": "t",
                        "body": "b",
                    }
                ]
            }
        ),
    )

    result = await svc.run(
        user_id="u-1", session_id=None, messages_since_cursor=_msgs()
    )
    assert result.status == "no_op"
    curated.supersede.assert_not_awaited()


@pytest.mark.asyncio
async def test_supersede_target_missing_isolated_per_op() -> None:
    """One bad op (target deleted concurrently) must not poison the
    rest of the batch — the runner logs and moves on."""
    new = _curated_row(memory_type="user_profile")
    curated = _curated_mock(
        supersede_raises=LookupError("missing"),
        write_returns=new,
    )
    svc, _, _ = _make(
        curated=curated,
        response_text=json.dumps(
            {
                "ops": [
                    {
                        "op": "supersede",
                        "supersedes_id": str(uuid4()),
                        "title": "t",
                        "body": "b",
                    },
                    {
                        "op": "create",
                        "memory_type": "user_profile",
                        "title": "t2",
                        "body": "b2",
                    },
                ]
            }
        ),
    )
    result = await svc.run(
        user_id="u-1", session_id=None, messages_since_cursor=_msgs()
    )
    assert result.status == "applied"
    assert result.ops_proposed == 2
    assert result.ops_applied == 1
    assert result.written_ids == (new.id,)
