"""Turn admission schedules Memory V2 maintenance, independently of the answer.

The retired post-turn extractor assembled a synthetic transcript and inspected
inline ``remember`` events. Memory V2 instead reads durable history in its own
worker. These tests exercise the current coordinator/service boundary; source
export and publication contracts live in tests/memories/.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from tests.test_turn_coordinator_stream import (
    _completed_outcome,
    _failed_outcome,
    _FakeLoop,
)
from vestry.memories.config import MemoryConfig
from vestry.memories.service import Memories
from vestry.orchestrator.runtime_context import (
    get_runtime_session_id,
    get_runtime_user_id,
    set_runtime_identity,
)
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.turn_coordinator import TurnCoordinator


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setattr(
        "vestry.runtime.turn_coordinator.load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )


def coordinator(memories=None, *, build=_completed_outcome, memory_service=None):
    return TurnCoordinator(
        loop=_FakeLoop(build),
        model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        memories=memories,
        memory_service=memory_service,
    )


async def run_turn(service, **kwargs):
    options = {
        "query": "Remember that I prefer concise answers.",
        "session_id": "thread",
        "provider": "xai",
        "provider_model": "grok-test",
        "actor": "actor",
        "_actor_timezone": "Asia/Hong_Kong",
    }
    options.update(kwargs)
    return [event async for event in service.stream(**options)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "user_id,owner", [(None, "actor"), ("data-owner", "data-owner")]
)
async def test_turn_admission_starts_memory_for_data_owner_before_model(user_id, owner):
    memories = SimpleNamespace(start=Mock())

    def build(request, emitter):
        memories.start.assert_called_once_with(
            owner, "thread", ephemeral=False, is_root=True
        )
        assert get_runtime_user_id() == owner
        assert get_runtime_session_id() == "thread"
        return _completed_outcome(request, emitter)

    events = await run_turn(coordinator(memories, build=build), user_id=user_id)
    assert events[-1].event == "run_completed"
    # Completion does not schedule a second post-turn extraction job.
    assert memories.start.call_count == 1
    assert get_runtime_user_id() is None
    assert get_runtime_session_id() is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "metadata,ephemeral,is_root",
    [
        ({}, False, True),
        ({"ephemeral": True}, True, True),
        ({"automation_id": "automation"}, False, False),
    ],
)
async def test_coordinator_passes_memory_eligibility_to_service(
    metadata, ephemeral, is_root
):
    memories = SimpleNamespace(start=Mock())
    events = await run_turn(coordinator(memories), _runtime_metadata=metadata)
    assert events[-1].event == "run_completed"
    memories.start.assert_called_once_with(
        "actor", "thread", ephemeral=ephemeral, is_root=is_root
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("continuation", ["sequence", "intent"])
async def test_continuation_does_not_restart_memory_maintenance(continuation):
    memories = SimpleNamespace(start=Mock())
    options = {"_sequence_start": 7}
    if continuation == "intent":
        context = TurnContextSnapshot.from_chat_stream(
            run_id="run",
            query="resume",
            provider="xai",
            provider_model="grok-test",
            session_id="thread",
            actor="actor",
            user_id="actor",
            timezone="Asia/Hong_Kong",
        )
        options = {
            "_intent_resume": {"tool_runtime_state": {}},
            "_runtime_metadata": context.to_resume_snapshot(),
        }
    events = await run_turn(coordinator(memories), **options)
    assert events[-1].event == "run_completed"
    memories.start.assert_not_called()


@pytest.mark.asyncio
async def test_missing_memory_service_does_not_prevent_completion():
    events = await run_turn(coordinator())
    assert events[-1].event == "run_completed"


@pytest.mark.asyncio
async def test_model_failure_does_not_schedule_post_turn_extraction():
    memories = SimpleNamespace(start=Mock())
    events = await run_turn(
        coordinator(
            memories,
            build=lambda request, emitter: _failed_outcome(
                request, emitter, message="failed"
            ),
        )
    )
    assert events[-1].event == "run_failed"
    memories.start.assert_called_once_with(
        "actor", "thread", ephemeral=False, is_root=True
    )


@pytest.mark.asyncio
async def test_registration_failure_does_not_skip_memory_or_foreground_turn():
    memories = SimpleNamespace(start=Mock())
    runtime = SimpleNamespace(
        register_session=AsyncMock(
            side_effect=RuntimeError("registration unavailable")
        ),
        retrieve_session_tool_runtime_states=AsyncMock(return_value=[]),
        store_interaction_history=AsyncMock(),
    )
    events = await run_turn(coordinator(memories, memory_service=runtime))
    runtime.register_session.assert_awaited_once_with("thread", user_id="actor")
    memories.start.assert_called_once()
    runtime.store_interaction_history.assert_awaited_once()
    assert events[-1].event == "run_completed"


@pytest.fixture
def memories(tmp_path, monkeypatch):
    service = Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )
    monkeypatch.setattr(service, "files", lambda _: SimpleNamespace(root=tmp_path))
    monkeypatch.setattr(
        "vestry.memories.service.wiki.preferences",
        lambda _: SimpleNamespace(learn_from_conversations=True),
    )
    return service


@pytest.mark.asyncio
async def test_memory_worker_does_not_delay_completion_and_coalesces_same_owner(
    memories, monkeypatch
):
    entered, release = asyncio.Event(), asyncio.Event()

    async def startup(owner, thread):
        assert (owner, thread) == ("actor", "thread")
        entered.set()
        await release.wait()

    worker = AsyncMock(side_effect=startup)
    monkeypatch.setattr(memories, "run_startup", worker)
    service = coordinator(memories)
    try:
        first = await asyncio.wait_for(run_turn(service), 2)
        await asyncio.wait_for(entered.wait(), 2)
        task = memories._tasks[("actor", "maintenance")]
        second = await asyncio.wait_for(
            run_turn(service, session_id="another-thread"), 2
        )
        assert first[-1].event == second[-1].event == "run_completed"
        assert not task.done()
        assert memories._tasks[("actor", "maintenance")] is task
        worker.assert_awaited_once_with("actor", "thread")
    finally:
        release.set()
        await asyncio.gather(*memories._tasks.values())
    assert memories._tasks == {}
    # Once finished, a future admission may schedule fresh maintenance.
    memories.start("actor", "thread")
    await asyncio.gather(*memories._tasks.values())
    assert worker.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason", ["ephemeral", "automation", "disabled", "offline", "preference"]
)
async def test_memory_service_owns_maintenance_eligibility(
    memories, monkeypatch, reason
):
    worker = AsyncMock()
    monkeypatch.setattr(memories, "run_startup", worker)
    if reason == "disabled":
        memories.config = MemoryConfig(generate_memories=False)
    elif reason == "offline":
        memories._online_user_ids = lambda: ()
    elif reason == "preference":
        monkeypatch.setattr(
            "vestry.memories.service.wiki.preferences",
            lambda _: SimpleNamespace(learn_from_conversations=False),
        )
    events = await run_turn(
        coordinator(memories),
        _runtime_metadata={
            "ephemeral": reason == "ephemeral",
            "automation_id": "automation" if reason == "automation" else None,
        },
    )
    assert events[-1].event == "run_completed"
    assert memories._tasks == {}
    worker.assert_not_called()


@pytest.mark.asyncio
async def test_memory_history_failure_is_background_only(memories, monkeypatch):
    history = SimpleNamespace(
        enabled_threads=AsyncMock(side_effect=RuntimeError("history unavailable"))
    )
    monkeypatch.setattr(memories, "history", lambda _: history)
    monkeypatch.setattr(memories, "store", lambda _: Mock())
    # Keep the real run_startup exception boundary and real task registration.
    events = await run_turn(coordinator(memories))
    await asyncio.gather(*memories._tasks.values())
    history.enabled_threads.assert_awaited_once()
    assert events[-1].event == "run_completed"
    assert memories._tasks == {}


def test_set_runtime_identity_resets_on_exit_even_after_exception() -> None:
    """A turn failure inside the coordinator's scope must not
    leak identity into the next request. We exercise that contract
    directly here so the coordinator wrapper inherits the guarantee
    for free."""
    assert get_runtime_user_id() is None
    assert get_runtime_session_id() is None

    with (
        pytest.raises(RuntimeError),
        set_runtime_identity(user_id="u-x", session_id="s-x"),
    ):
        assert get_runtime_user_id() == "u-x"
        assert get_runtime_session_id() == "s-x"
        raise RuntimeError("simulated turn failure")

    # Both vars must have been reset, not just user_id.
    assert get_runtime_user_id() is None
    assert get_runtime_session_id() is None
