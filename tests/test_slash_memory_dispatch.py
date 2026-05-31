"""PR4 — slash command dispatchers (``/memory``, ``/forget``, ``/dream``).

Pure dispatcher tests using a fake CuratedMemoryService and a fake
DreamRunner — the database / LLM behaviour is owned elsewhere; here
we just pin the parsing + routing contract that both UI surfaces
(prompt-toolkit REPL + Textual TUI) depend on:

- ``/memory`` groups by type and accepts an optional type filter;
  unknown types fail loud rather than silently empty
- ``/forget`` resolves a UUID prefix when unique, refuses
  ``user_profile`` without ``--force``, and surfaces the underlying
  curated-service ``delete`` boolean as warn vs. ok
- ``/dream`` renders ``DreamResult`` outcomes (applied / no_op /
  skipped / error) into colour-tagged ``SlashCommandResult`` envelopes
  so the calling UI never has to reach into runner internals
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from vestry.cli.slash_memory import cmd_dream, cmd_forget, cmd_memory
from vestry.infrastructure.rag.models import CuratedMemory
from vestry.presentation.schemas.admin import DreamRunSummary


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


# ---------------------------------------------------------------------------
# /memory
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_memory_groups_by_type_and_renders_id_prefix() -> None:
    profile = _row(memory_type="user_profile", title="Founder")
    playbook = _row(memory_type="playbook", title="Runway check")
    curated = _curated([profile, playbook])

    result = await cmd_memory(user_id="u-1", curated=curated)

    assert result.status == "ok"
    # Headers per type when populated, in MEMORY_TYPES order.
    assert "# user_profile" in result.message
    assert "# playbook" in result.message
    # First 8 chars of UUID with ellipsis lead each row.
    assert str(profile.id)[:8] in result.message


@pytest.mark.asyncio
async def test_memory_returns_noop_when_no_curated_rows() -> None:
    curated = _curated([])
    result = await cmd_memory(user_id="u-1", curated=curated)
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
    kwargs = curated.list_for_user.await_args.kwargs
    assert kwargs["memory_type"] == "feedback"


# ---------------------------------------------------------------------------
# /forget
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_forget_requires_id_argument() -> None:
    curated = _curated([])
    result = await cmd_forget(user_id="u-1", curated=curated, args="")
    assert result.status == "error"
    assert "usage" in result.message.lower()


@pytest.mark.asyncio
async def test_forget_resolves_unique_uuid_prefix_then_deletes() -> None:
    target = _row(memory_type="playbook", title="Bi-weekly check")
    curated = _curated([target, _row(memory_type="feedback")])
    prefix = str(target.id)[:6]

    result = await cmd_forget(user_id="u-1", curated=curated, args=prefix)

    assert result.status == "ok"
    assert "deleted" in result.message
    curated.delete.assert_awaited_once()
    assert curated.delete.await_args.kwargs["memory_id"] == target.id


@pytest.mark.asyncio
async def test_forget_ambiguous_prefix_refuses_to_delete() -> None:
    """Two rows share the prefix '0' — ``/forget 0`` could nuke either,
    so it must refuse rather than guess."""
    a = _row(memory_id=UUID("00000000-0000-0000-0000-000000000001"))
    b = _row(memory_id=UUID("00000000-0000-0000-0000-000000000002"))
    curated = _curated([a, b])

    result = await cmd_forget(user_id="u-1", curated=curated, args="00000000")

    assert result.status == "error"
    assert "ambiguous" in result.message
    curated.delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_forget_unknown_prefix_returns_error() -> None:
    curated = _curated([_row()])
    result = await cmd_forget(user_id="u-1", curated=curated, args="ffffff")
    assert result.status == "error"
    assert "no memory matches" in result.message
    curated.delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_forget_user_profile_refused_without_force() -> None:
    target = _row(memory_type="user_profile")
    curated = _curated([target])

    result = await cmd_forget(
        user_id="u-1", curated=curated, args=str(target.id)
    )

    assert result.status == "warn"
    assert "user_profile" in result.message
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
    curated = _curated([target], delete_returns=False)

    result = await cmd_forget(user_id="u-1", curated=curated, args=str(target.id))
    assert result.status == "warn"
    assert "no row removed" in result.message


# ---------------------------------------------------------------------------
# /dream
# ---------------------------------------------------------------------------


def _dream_run(
    *,
    run_id: UUID | None = None,
    user_id: str = "u-1",
    trigger: str = "cli",
    force: bool = False,
    status: str = "applied",
    ops_proposed: int = 0,
    ops_applied: int = 0,
    superseded: int = 0,
    rewritten: int = 0,
    deleted: int = 0,
    gate_detail: str | None = None,
    error: str | None = None,
) -> DreamRunSummary:
    now = datetime.now(timezone.utc)
    return DreamRunSummary(
        id=run_id or uuid4(),
        user_id=user_id,
        trigger=trigger,
        force=force,
        retry_of_run_id=None,
        status=status,
        current_phase="complete",
        ops_proposed=ops_proposed,
        ops_applied=ops_applied,
        deleted_ids=[uuid4() for _ in range(deleted)],
        superseded_ids=[uuid4() for _ in range(superseded)],
        rewritten_ids=[uuid4() for _ in range(rewritten)],
        gate_detail=gate_detail,
        error=error,
        created_at=now,
        updated_at=now,
    )


def _job_service(run: DreamRunSummary) -> MagicMock:
    service = MagicMock()
    service.execute_run = AsyncMock(return_value=run)
    return service


@pytest.mark.asyncio
async def test_dream_applied_status_includes_op_counters_and_run_id() -> None:
    run = _dream_run(
        status="applied",
        ops_proposed=4,
        ops_applied=3,
        superseded=1,
        rewritten=2,
    )
    service = _job_service(run)
    result = await cmd_dream(
        user_id="u-1", curated=MagicMock(), job_service=service
    )
    assert result.status == "ok"
    assert f"run={str(run.id)[:8]}" in result.message
    assert "applied 3/4" in result.message
    assert "superseded=1" in result.message
    assert "rewritten=2" in result.message
    assert service.execute_run.await_args.kwargs["trigger"] == "cli"


@pytest.mark.asyncio
async def test_dream_no_op_status_renders_as_noop() -> None:
    service = _job_service(_dream_run(status="no_op", ops_proposed=0))
    result = await cmd_dream(user_id="u-1", curated=MagicMock(), job_service=service)
    assert result.status == "noop"
    assert "no edits proposed" in result.message
    assert "run=" in result.message


@pytest.mark.asyncio
async def test_dream_skipped_surfaces_reason_as_warn() -> None:
    service = _job_service(_dream_run(status="skipped", gate_detail="too_soon"))
    result = await cmd_dream(user_id="u-1", curated=MagicMock(), job_service=service)
    assert result.status == "warn"
    assert "too_soon" in result.message


@pytest.mark.asyncio
async def test_dream_force_flag_propagates_to_job_service() -> None:
    service = _job_service(_dream_run(status="no_op", ops_proposed=0))
    await cmd_dream(
        user_id="u-1", curated=MagicMock(), job_service=service, args="--force"
    )
    assert service.execute_run.await_args.kwargs["force"] is True
    assert service.execute_run.await_args.kwargs["trigger"] == "cli"


@pytest.mark.asyncio
async def test_dream_runtime_exception_returns_error_envelope() -> None:
    service = MagicMock()
    service.execute_run = AsyncMock(side_effect=RuntimeError("network gone"))
    result = await cmd_dream(user_id="u-1", curated=MagicMock(), job_service=service)
    assert result.status == "error"
    assert "network gone" in result.message


@pytest.mark.asyncio
async def test_dream_missing_dependencies_returns_error_when_no_runner() -> None:
    """If the caller forgot to supply a runner *and* the deps needed
    to construct one, we surface a clear configuration error rather
    than crash."""
    result = await cmd_dream(user_id="u-1", curated=MagicMock())
    assert result.status == "error"
    assert "not configured" in result.message
