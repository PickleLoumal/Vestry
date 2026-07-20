"""Persistence adapter for out-of-band attribution evaluation results."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from vestry.attribution.evaluation import ShadowEvaluationResult
from vestry.attribution.observability import (
    AttributionEvaluationAggregate,
    AttributionEvaluationPage,
    AttributionEvaluationRecord,
)


class _EvaluationMemory(Protocol):
    async def save_attribution_evaluation(
        self, result: ShadowEvaluationResult
    ) -> None: ...

    async def get_attribution_evaluation_for_run(
        self,
        *,
        run_id: str,
        user_id: str | None = None,
    ) -> AttributionEvaluationRecord | None: ...

    async def list_attribution_evaluations(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        evaluator_version: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AttributionEvaluationPage: ...

    async def aggregate_attribution_evaluations(
        self,
        *,
        user_id: str | None = None,
        session_id: str | None = None,
        evaluator_version: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> AttributionEvaluationAggregate: ...


class RagAttributionEvaluationStore:
    def __init__(self, *, memory_service: _EvaluationMemory) -> None:
        self._memory_service = memory_service

    async def save(self, result: ShadowEvaluationResult) -> None:
        await self._memory_service.save_attribution_evaluation(result)

    async def get_for_run(
        self,
        *,
        run_id: str,
        user_id: str,
    ) -> AttributionEvaluationRecord | None:
        return await self._memory_service.get_attribution_evaluation_for_run(
            run_id=run_id,
            user_id=user_id,
        )

    async def list(
        self,
        *,
        user_id: str,
        session_id: str | None = None,
        evaluator_version: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AttributionEvaluationPage:
        return await self._memory_service.list_attribution_evaluations(
            user_id=user_id,
            session_id=session_id,
            evaluator_version=evaluator_version,
            since=since,
            until=until,
            limit=limit,
            offset=offset,
        )

    async def aggregate(
        self,
        *,
        user_id: str,
        session_id: str | None = None,
        evaluator_version: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> AttributionEvaluationAggregate:
        return await self._memory_service.aggregate_attribution_evaluations(
            user_id=user_id,
            session_id=session_id,
            evaluator_version=evaluator_version,
            since=since,
            until=until,
        )


__all__ = ["RagAttributionEvaluationStore"]
