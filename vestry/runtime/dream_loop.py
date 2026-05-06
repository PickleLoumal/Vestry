"""Background dream consolidation loop (PR4).

Periodically wakes up, finds users that have curated memories, runs
``DreamRunner.gate_check`` for each, and on ``status="ok"`` executes
the persisted Dream job path with ``trigger="loop"``. Mirrors the cadence + structure of
``_subscription_auto_post_loop`` in ``vestry.presentation.app`` so
operators only have to learn one background-task pattern.

Per-user failures are caught and logged — a single broken row never
takes the loop down. Cancellation is clean: the outer ``while True``
is wrapped in a ``try/except CancelledError`` so shutdown can drain it
the same way as the subscription loop.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from vestry.config import Settings
from vestry.infrastructure.rag.curated import CuratedMemoryService
from vestry.infrastructure.rag.dream import DreamRunner
from vestry.infrastructure.rag.memory import MemoryService
from vestry.logging import get_logger
from vestry.orchestrator.langgraph.providers.base import ProviderRegistry
from vestry.runtime.dream_jobs import DreamJobService

logger = get_logger(__name__)


async def _list_active_users(memory: MemoryService) -> list[str]:
    """All distinct ``user_id``s with Dream input ready to inspect.

    The loop must include both already-curated users and users that only
    have unconsolidated transaction/session profile signals. The latter is
    the first-run path for ledger-driven Dream: a user can record enough
    transactions to form a profile candidate before any curated memory row
    exists. ``DreamRunner.gate_check`` cheaply filters users who still do not
    qualify (too soon, too few sessions, or no thresholded candidates).
    """
    async with memory._connection() as conn:
        rows = await conn.fetch(
            """
            SELECT user_id
            FROM rag_memory_curated
            WHERE superseded_by IS NULL
            UNION
            SELECT user_id
            FROM rag_profile_signals
            WHERE consolidated_at IS NULL
            ORDER BY user_id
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
    job_service: DreamJobService | None = None,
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
    jobs = job_service or DreamJobService(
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
                except Exception as exc:
                    logger.warning(
                        "dream_loop_user_list_failed", error=str(exc)
                    )
                    users = []

                for user_id in users:
                    try:
                        gate = await runner.gate_check(user_id=user_id)
                        if gate.status != "ok":
                            logger.debug(
                                "dream_loop_skip_user",
                                user_id=user_id,
                                reason=gate.status,
                            )
                            continue
                        result = await jobs.execute_run(
                            user_id=user_id,
                            force=False,
                            trigger="loop",
                        )
                        logger.info(
                            "dream_loop_run_complete",
                            user_id=user_id,
                            run_id=str(result.id),
                            status=result.status,
                            ops_applied=result.ops_applied,
                            ops_proposed=result.ops_proposed,
                            reason=result.error or result.gate_detail,
                        )
                    except Exception as exc:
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
