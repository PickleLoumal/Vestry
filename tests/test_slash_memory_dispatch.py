"""Slash command dispatchers for ``/memory`` and ``/forget``."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from vestry.cli.slash_memory import cmd_forget, cmd_memory
from vestry.infrastructure.rag.models import CuratedMemory


def _row(
    *,
    user_id: str = "u-1",
    memory_type: str = "user_profile",
    title: str = "Title",
    memory_id: UUID | None = None,
    confidence: float = 0.9,
) -> CuratedMemory:
    return CuratedMemory(
        id=memory_id or uuid4(),
        user_id=user_id,
        memory_type=memory_type,
        title=title,
        body="Body",
        source="agent_inline",
        source_session_id=None,
        confidence=confidence,
        superseded_by=None,
        last_referenced_at=None,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def _curated(
    memories: list[CuratedMemory],
    *,
    delete_returns: bool = True,
) -> MagicMock:
    mock = MagicMock()
    mock.list_for_user = AsyncMock(return_value=memories)
    mock.delete = AsyncMock(return_value=delete_returns)
    return mock


@pytest.mark.asyncio
async def test_memory_groups_by_type_and_renders_id_prefix() -> None:
    profile = _row(memory_type="user_profile", title="Founder")
    playbook = _row(memory_type="playbook", title="Runway check")
    curated = _curated([profile, playbook])

    result = await cmd_memory(user_id="u-1", curated=curated)

    assert result.status == "ok"
    assert "# user_profile" in result.message
    assert "# playbook" in result.message
    assert str(profile.id)[:8] in result.message


@pytest.mark.asyncio
async def test_memory_returns_noop_when_no_curated_rows() -> None:
    result = await cmd_memory(user_id="u-1", curated=_curated([]))
    assert result.status == "noop"
    assert "no curated memories" in result.message


@pytest.mark.asyncio
async def test_memory_unknown_type_filter_returns_error_envelope() -> None:
    curated = _curated([])
    result = await cmd_memory(user_id="u-1", curated=curated, args="bogus_type")
    assert result.status == "error"
    assert "unknown memory_type" in result.message
    curated.list_for_user.assert_not_awaited()


@pytest.mark.asyncio
async def test_memory_type_filter_passes_through_to_service() -> None:
    curated = _curated([_row(memory_type="feedback", title="prefers terse")])
    await cmd_memory(user_id="u-1", curated=curated, args="feedback")
    assert curated.list_for_user.await_args.kwargs["memory_type"] == "feedback"


@pytest.mark.asyncio
async def test_forget_requires_id_argument() -> None:
    result = await cmd_forget(user_id="u-1", curated=_curated([]), args="")
    assert result.status == "error"
    assert "usage" in result.message.lower()


@pytest.mark.asyncio
async def test_forget_resolves_unique_uuid_prefix_then_deletes() -> None:
    target = _row(memory_type="playbook", title="Bi-weekly check")
    curated = _curated([target, _row(memory_type="feedback")])

    result = await cmd_forget(
        user_id="u-1",
        curated=curated,
        args=str(target.id)[:6],
    )

    assert result.status == "ok"
    assert curated.delete.await_args.kwargs["memory_id"] == target.id


@pytest.mark.asyncio
async def test_forget_ambiguous_prefix_refuses_to_delete() -> None:
    a = _row(memory_id=UUID("00000000-0000-0000-0000-000000000001"))
    b = _row(memory_id=UUID("00000000-0000-0000-0000-000000000002"))
    curated = _curated([a, b])

    result = await cmd_forget(user_id="u-1", curated=curated, args="00000000")

    assert result.status == "error"
    assert "ambiguous" in result.message
    curated.delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_forget_user_profile_refused_without_force() -> None:
    target = _row(memory_type="user_profile")
    curated = _curated([target])

    result = await cmd_forget(user_id="u-1", curated=curated, args=str(target.id))

    assert result.status == "warn"
    assert "--force" in result.message
    curated.delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_forget_user_profile_proceeds_with_force_flag() -> None:
    target = _row(memory_type="user_profile")
    curated = _curated([target])

    result = await cmd_forget(
        user_id="u-1",
        curated=curated,
        args=f"{target.id} --force",
    )

    assert result.status == "ok"
    curated.delete.assert_awaited_once()


@pytest.mark.asyncio
async def test_forget_reports_warn_when_delete_returns_false() -> None:
    target = _row(memory_type="feedback")
    result = await cmd_forget(
        user_id="u-1",
        curated=_curated([target], delete_returns=False),
        args=str(target.id),
    )
    assert result.status == "warn"
    assert "no row removed" in result.message
