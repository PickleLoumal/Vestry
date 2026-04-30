"""Background dream consolidation loop (PR4).

Periodically wakes up, finds users that have curated memories, runs
``DreamRunner.gate_check`` for each, and on ``status="ok"`` invokes
``DreamRunner.run``. Mirrors the cadence + structure of
``_subscription_auto_post_loop`` in ``vestry.presentation.app`` so
operators only have to learn one background-task pattern.

Per-user failures are caught and logged — a single broken row never
takes the loop down. Cancellation is clean: the outer ``while True``
is wrapped in a ``try/except CancelledError`` so shutdown can drain it
the same way as the subscription loop.
"""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from vestry.config import Settings
from vestry.infrastructure.debug_agent_ndjson import append_debug_session_log
from vestry.infrastructure.rag.curated import CuratedMemoryService
from vestry.infrastructure.rag.dream import DreamRunner
from vestry.infrastructure.rag.memory import MemoryService
from vestry.logging import get_logger
from vestry.orchestrator.langgraph.providers.base import ProviderRegistry

logger = get_logger(__name__)


async def _list_active_users(memory: MemoryService) -> list[str]:
    """All distinct ``user_id``s that own at least one active curated
    memory. We iterate this set on every tick — the gate inside
    ``DreamRunner.gate_check`` cheaply filters out users who don't yet
    qualify (too soon, too few sessions). That keeps the scheduler
    O(active_users) rather than O(all_users).
    """
    async with memory._connection() as conn:  # noqa: SLF001 - intentional
        rows = await conn.fetch(
            """
            SELECT DISTINCT user_id
            FROM rag_memory_curated
            WHERE superseded_by IS NULL
            """,
        )
    return [str(r["user_id"]) for r in rows]


def build_dream_loop(
    *,
    memory: MemoryService,
    curated: CuratedMemoryService,
    provider_registry: ProviderRegistry,
    settings: Settings,
    user_lister: Callable[[MemoryService], Awaitable[list[str]]] | None = None,
    runner: DreamRunner | None = None,
) -> Callable[[], Awaitable[None]]:
    """Construct the loop coroutine factory.

    Returns a zero-arg async callable so callers can pass it straight
    into ``asyncio.create_task(build_dream_loop(...)())`` from a
    FastAPI ``startup_event``. A factory (rather than a bare coroutine)
    keeps the loop simple to test — pass a stub ``user_lister`` and an
    explicit ``runner`` substitute so the loop can be exercised without
    a real provider registry or curated DB.
    """

    runner = runner or DreamRunner(
        memory=memory,
        curated=curated,
        provider_registry=provider_registry,
        settings=settings,
    )
    lister = user_lister or _list_active_users

    async def _loop() -> None:
        interval = max(60, int(settings.dream_loop_interval_seconds))
        logger.info(
            "dream_loop_started",
            interval_seconds=interval,
            min_hours=settings.dream_min_hours,
            min_sessions=settings.dream_min_sessions,
        )
        try:
            while True:
                if not settings.dream_enabled:
                    await asyncio.sleep(interval)
                    continue

                try:
                    users = await lister(memory)
                    # region agent log
                    append_debug_session_log(
                        location="dream_loop:_loop:users_listed",
                        message="dream_auto_loop_users_listed",
                        data={"user_count": len(users)},
                        hypothesis_id="F",
                        run_id="dream-auto-loop",
                    )
                    # endregion
                except Exception as exc:  # noqa: BLE001 - keep loop alive
                    logger.warning(
                        "dream_loop_user_list_failed", error=str(exc)
                    )
                    users = []

                for user_id in users:
                    try:
                        gate = await runner.gate_check(user_id=user_id)
                        # region agent log
                        append_debug_session_log(
                            location="dream_loop:_loop:gate_checked",
                            message="dream_auto_loop_gate_checked",
                            data={
                                "user_id": user_id,
                                "gate_status": gate.status,
                                "sessions_since_last": gate.sessions_since_last,
                                "inventory_size": gate.inventory_size,
                                "profile_candidate_count": (
                                    gate.profile_candidate_count
                                ),
                            },
                            hypothesis_id="G",
                            run_id="dream-auto-loop",
                        )
                        # endregion
                        if gate.status != "ok":
                            logger.debug(
                                "dream_loop_skip_user",
                                user_id=user_id,
                                reason=gate.status,
                            )
                            continue
                        result = await runner.run(user_id=user_id)
                        logger.info(
                            "dream_loop_run_complete",
                            user_id=user_id,
                            status=result.status,
                            ops_applied=result.ops_applied,
                            ops_proposed=result.ops_proposed,
                            reason=result.reason,
                        )
                    except Exception as exc:  # noqa: BLE001 - per-user isolation
                        logger.warning(
                            "dream_loop_user_failed",
                            user_id=user_id,
                            error=str(exc),
                        )

                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            logger.info("dream_loop_cancelled")
            raise

    return _loop


__all__ = ["build_dream_loop"]
