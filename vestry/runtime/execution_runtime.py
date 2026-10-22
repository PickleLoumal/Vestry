"""One process-owned preparation task for the validated execution runtime.

Read services don't acquire this dependency. Execution waits for the same task,
including its failure; cancellation of one caller never cancels preparation.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any


class ExecutionRuntime:
    def __init__(self, build: Callable[[], Any]) -> None:
        self._build = build
        self._task: asyncio.Task[Any] | None = None
        self._closing = False

    @property
    def ready(self) -> bool:
        return bool(
            self._task
            and self._task.done()
            and not self._task.cancelled()
            and self._task.exception() is None
        )

    async def prepare(self) -> Any:
        if self._closing:
            raise RuntimeError("Execution runtime is shutting down")
        if self._task is None:
            self._task = asyncio.create_task(
                asyncio.to_thread(self._build), name="execution-runtime-build"
            )
        return await asyncio.shield(self._task)

    def get_ready(self) -> Any:
        if not self._task or not self._task.done():
            raise RuntimeError("Execution runtime has not completed preparation")
        return self._task.result()

    async def close(self) -> None:
        self._closing = True
        if self._task is None:
            return
        try:
            runtime = await asyncio.shield(self._task)
        except Exception:
            # Failed construction has no successfully published runtime to close.
            return
        await runtime.close()
