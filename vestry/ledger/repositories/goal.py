"""Repository for quantified financial goals."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    GoalEvaluationSnapshotModel,
    GoalModel,
    PiggyBankModel,
)
from vestry.ledger.repositories.base import LedgerRepositoryBase

_GOAL_EDITABLE_FIELDS = {
    "title",
    "status",
    "priority",
    "scope_type",
    "scope_ref_id",
    "scope_value",
    "primary_metric",
    "guardrails",
    "target_date",
    "linked_piggy_bank_id",
    "metadata",
}

_PRIORITY_ORDER = {
    "critical": 0,
    "standard": 1,
    "aspirational": 2,
}


class LedgerGoalRepository(LedgerRepositoryBase):
    """Persistent Goal repository."""

    @staticmethod
    def _to_date_or_none(value: Any) -> date | None:
        if value is None or value == "":
            return None
        if isinstance(value, date):
            return value
        return date.fromisoformat(str(value))

    @staticmethod
    def _json_list(value: Any) -> list[dict[str, Any]]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("guardrails must be a list")
        return [dict(item) for item in value if isinstance(item, dict)]

    @staticmethod
    def _to_dict(
        row: GoalModel,
        *,
        latest_snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        target_date = row.target_date.isoformat() if row.target_date else None
        return {
            "id": str(row.id),
            "title": row.title,
            "template_id": row.template_id,
            "status": row.status,
            "priority": row.priority,
            "scope_type": row.scope_type,
            "scope_ref_id": row.scope_ref_id,
            "scope_value": row.scope_value,
            "primary_metric": dict(row.primary_metric or {})
            if row.primary_metric is not None
            else None,
            "guardrails": list(row.guardrails or []),
            "target_date": target_date,
            "linked_piggy_bank_id": str(row.linked_piggy_bank_id)
            if row.linked_piggy_bank_id
            else None,
            "metadata": dict(row.metadata_json or {}),
            "latest_snapshot": latest_snapshot,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    @staticmethod
    def _snapshot_to_dict(row: GoalEvaluationSnapshotModel) -> dict[str, Any]:
        health_score = row.health_score
        if isinstance(health_score, Decimal):
            health_score = float(health_score)
        return {
            "id": str(row.id),
            "goal_id": str(row.goal_id),
            "ledger_id": str(row.ledger_id),
            "evaluated_at": row.evaluated_at,
            "primary_metric_value": dict(row.primary_metric_value or {}),
            "guardrail_values": list(row.guardrail_values or []),
            "health_score": health_score,
            "status": row.status,
            "blockers": list(row.blockers or []),
            "quant_meta": dict(row.quant_meta or {}),
            "created_at": row.created_at,
        }

    @staticmethod
    def _validate_patch_keys(patch: dict[str, Any]) -> None:
        unknown = sorted(set(patch) - _GOAL_EDITABLE_FIELDS)
        if unknown:
            raise ValueError(f"Unsupported goal fields: {', '.join(unknown)}")

    def _apply_patch(self, row: GoalModel, patch: dict[str, Any]) -> None:
        self._validate_patch_keys(patch)
        for key, value in patch.items():
            if key == "target_date":
                row.target_date = self._to_date_or_none(value)
            elif key == "linked_piggy_bank_id":
                row.linked_piggy_bank_id = self._coerce_uuid(value)
            elif key == "guardrails":
                row.guardrails = self._json_list(value)
            elif key == "metadata":
                row.metadata_json = dict(value or {})
            elif key == "primary_metric":
                row.primary_metric = dict(value) if value is not None else None
            else:
                setattr(row, key, value)

    async def list(self, *, active_only: bool = False) -> list[dict[str, Any]]:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            stmt = select(GoalModel).where(GoalModel.ledger_id == ledger_id)
            if active_only:
                stmt = stmt.where(GoalModel.status == "active")
            rows = (await session.execute(stmt)).scalars().all()
            latest = await self._latest_snapshots_by_goal_id(
                session,
                [row.id for row in rows],
            )
            return sorted(
                (
                    self._to_dict(row, latest_snapshot=latest.get(str(row.id)))
                    for row in rows
                ),
                key=lambda item: (
                    _PRIORITY_ORDER.get(str(item["priority"]), 99),
                    str(item["title"]).lower(),
                ),
            )

    async def get_by_id(self, goal_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(GoalModel, self._coerce_uuid(goal_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            latest = await self._latest_snapshots_by_goal_id(session, [row.id])
            return self._to_dict(row, latest_snapshot=latest.get(str(row.id)))

    async def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._validate_patch_keys(
            {k: v for k, v in payload.items() if k != "template_id"}
        )
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            linked_piggy_bank_id = await self._resolve_linked_piggy_bank_id(
                session=session,
                ledger_id=ledger_id,
                piggy_bank_id=payload.get("linked_piggy_bank_id"),
            )
            row = GoalModel(
                ledger_id=ledger_id,
                title=str(payload["title"]),
                template_id=str(payload["template_id"]),
                status=str(payload.get("status") or "draft"),
                priority=str(payload.get("priority") or "standard"),
                scope_type=str(payload.get("scope_type") or "ledger"),
                scope_ref_id=payload.get("scope_ref_id"),
                scope_value=payload.get("scope_value"),
                primary_metric=(
                    dict(payload["primary_metric"])
                    if payload.get("primary_metric") is not None
                    else None
                ),
                guardrails=self._json_list(payload.get("guardrails")),
                target_date=self._to_date_or_none(payload.get("target_date")),
                linked_piggy_bank_id=linked_piggy_bank_id,
                metadata_json=dict(payload.get("metadata") or {}),
            )
            session.add(row)
            await session.flush()
            return self._to_dict(row)

    async def update(
        self,
        goal_id: str,
        patch: dict[str, Any],
    ) -> dict[str, Any] | None:
        self._validate_patch_keys(patch)
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = await session.get(GoalModel, self._coerce_uuid(goal_id))
            if row is None or row.ledger_id != ledger_id:
                return None
            if "linked_piggy_bank_id" in patch:
                patch = dict(patch)
                patch["linked_piggy_bank_id"] = (
                    await self._resolve_linked_piggy_bank_id(
                        session=session,
                        ledger_id=ledger_id,
                        piggy_bank_id=patch.get("linked_piggy_bank_id"),
                    )
                )
            self._apply_patch(row, patch)
            await session.flush()
            await session.refresh(row)
            return self._to_dict(row)

    async def _resolve_linked_piggy_bank_id(
        self,
        *,
        session,
        ledger_id,
        piggy_bank_id: Any,
    ):
        piggy_bank_uuid = self._coerce_uuid(piggy_bank_id)
        if piggy_bank_uuid is None:
            return None
        piggy_bank = await session.get(PiggyBankModel, piggy_bank_uuid)
        if piggy_bank is None or piggy_bank.ledger_id != ledger_id:
            raise ValueError("Piggy bank not found in ledger")
        return piggy_bank_uuid

    async def create_evaluation_snapshot(
        self,
        goal_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            goal = await session.get(GoalModel, self._coerce_uuid(goal_id))
            if goal is None or goal.ledger_id != ledger_id:
                return None
            row = GoalEvaluationSnapshotModel(
                goal_id=goal.id,
                ledger_id=ledger_id,
                primary_metric_value=dict(payload.get("primary_metric_value") or {}),
                guardrail_values=self._json_list(payload.get("guardrail_values")),
                health_score=payload.get("health_score"),
                status=str(payload.get("status") or "unknown"),
                blockers=self._json_list(payload.get("blockers")),
                quant_meta=dict(payload.get("quant_meta") or {}),
            )
            session.add(row)
            await session.flush()
            return self._snapshot_to_dict(row)

    async def _latest_snapshots_by_goal_id(
        self,
        session: Any,
        goal_ids: list[Any],
    ) -> dict[str, dict[str, Any]]:
        if not goal_ids:
            return {}
        stmt = (
            select(GoalEvaluationSnapshotModel)
            .where(GoalEvaluationSnapshotModel.goal_id.in_(goal_ids))
            .order_by(GoalEvaluationSnapshotModel.evaluated_at.desc())
        )
        snapshots = (await session.execute(stmt)).scalars().all()
        latest: dict[str, dict[str, Any]] = {}
        for snapshot in snapshots:
            goal_id = str(snapshot.goal_id)
            if goal_id not in latest:
                latest[goal_id] = self._snapshot_to_dict(snapshot)
        return latest
