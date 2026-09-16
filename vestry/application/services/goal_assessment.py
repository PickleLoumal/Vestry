"""Canonical Goal observation, assessment, and monthly history producer."""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Sequence
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from vestry.attribution.scope import scope_fingerprint
from vestry.domain.goals import (
    GOAL_ASSESSMENT_EVALUATOR_VERSION,
    GOAL_FACTOR_CATALOG,
    GOAL_HEALTH_SERIES_MAX_GOALS,
    GOAL_HEALTH_SERIES_MAX_MONTHS,
    aggregate_goal_health,
    assess_factor,
    factor_rule_identity,
    validate_factor_rule,
)
from vestry.ledger.business_date import ledger_business_date, resolve_ledger_timezone
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.fx import MissingFxRatesError
from vestry.ledger.repositories.goal import LedgerGoalRepository

_SOURCE_PRODUCER_VERSION = "ledger-goal-observation@3"


def _month_start(value: date) -> date:
    return value.replace(day=1)


def _month_end(value: date) -> date:
    return value.replace(day=monthrange(value.year, value.month)[1])


def _shift_months(value: date, months: int) -> date:
    total = value.year * 12 + value.month - 1 + months
    return date(total // 12, total % 12 + 1, 1)


def _month_span(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month + 1


def _monthly_buckets(start: date, end: date) -> tuple[tuple[date, date], ...]:
    buckets: list[tuple[date, date]] = []
    cursor = start
    while cursor <= end:
        bucket_end = min(_month_end(cursor), end)
        buckets.append((cursor, bucket_end))
        cursor = bucket_end + timedelta(days=1)
    return tuple(buckets)


def _as_decimal(value: Any) -> Decimal:
    return Decimal(str(value))


def validate_goal_health_series_query(
    *,
    goal_ids: Sequence[str],
    factor_keys: Sequence[str] | None,
    start_date: date,
    end_date: date,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Validate and normalize the one public Goal history query contract."""

    normalized_goal_ids = tuple(
        str(item).strip() for item in goal_ids if str(item).strip()
    )
    if not normalized_goal_ids:
        raise ValueError("goal_ids must contain at least one Goal")
    if len(normalized_goal_ids) > GOAL_HEALTH_SERIES_MAX_GOALS:
        raise ValueError(
            f"Goal health series supports at most {GOAL_HEALTH_SERIES_MAX_GOALS} Goals"
        )
    if len(set(normalized_goal_ids)) != len(normalized_goal_ids):
        raise ValueError("goal_ids must be unique")
    if end_date < start_date:
        raise ValueError("end_date must be on or after start_date")
    if end_date > ledger_business_date():
        raise ValueError("end_date cannot be after the ledger business date")
    if _month_span(start_date, end_date) > GOAL_HEALTH_SERIES_MAX_MONTHS:
        raise ValueError(
            "Goal health series supports at most "
            f"{GOAL_HEALTH_SERIES_MAX_MONTHS} months"
        )
    normalized_factor_keys = tuple(
        dict.fromkeys(
            str(item).strip() for item in (factor_keys or ()) if str(item).strip()
        )
    )
    unknown = sorted(set(normalized_factor_keys) - set(GOAL_FACTOR_CATALOG))
    if unknown:
        raise ValueError(f"Unknown Goal factor keys: {', '.join(unknown)}")
    return normalized_goal_ids, normalized_factor_keys


def validate_goal_metric_series_query(
    *,
    factor_rule_ids: Sequence[str] | None,
    start_date: date,
    end_date: date,
) -> tuple[str, ...]:
    """Validate the bounded metric-history query used by Goal analytics."""

    if end_date < start_date:
        raise ValueError("end_date must be on or after start_date")
    if end_date > ledger_business_date():
        raise ValueError("end_date cannot be after the ledger business date")
    if _month_span(start_date, end_date) > GOAL_HEALTH_SERIES_MAX_MONTHS:
        raise ValueError(
            "Goal metric series supports at most "
            f"{GOAL_HEALTH_SERIES_MAX_MONTHS} months"
        )
    normalized = tuple(
        str(item).strip() for item in (factor_rule_ids or ()) if str(item).strip()
    )
    if len(set(normalized)) != len(normalized):
        raise ValueError("factor_rule_ids must be unique")
    return normalized


class GoalAssessmentService:
    """Own Goal observations, closed snapshots, and bounded monthly projections."""

    def __init__(
        self,
        *,
        goal_repository: LedgerGoalRepository | None = None,
        analytics_repository: LedgerAnalyticsRepository | None = None,
    ) -> None:
        self._goals = goal_repository or LedgerGoalRepository()
        self._analytics = analytics_repository or LedgerAnalyticsRepository()
        self._position_cache: dict[date, dict[str, Any]] = {}
        self._flow_cache: dict[tuple[date, date], dict[str, Any]] = {}
        self._reporting_currency_cache: str | None = None
        self._batch_basis: dict[str, Any] | None = None
        self._observation_cache: dict[tuple[Any, ...], dict[str, Any]] = {}

    def _reset_read_context(self) -> None:
        self._position_cache.clear()
        self._flow_cache.clear()
        self._reporting_currency_cache = None
        self._batch_basis = None
        self._observation_cache.clear()

    async def portfolio(
        self,
        *,
        lifecycle_states: tuple[str, ...] = ("active", "paused"),
    ) -> dict[str, Any]:
        self._reset_read_context()
        as_of = ledger_business_date()
        captured_at = datetime.now(timezone.utc)
        goals = await self._goals.list(lifecycle_states=lifecycle_states)
        assessed = [
            await self._with_assessment(
                goal,
                as_of=as_of,
                captured_at=captured_at,
            )
            for goal in goals
        ]
        counts = dict.fromkeys(
            ("healthy", "at_risk", "critical", "unknown"),
            0,
        )
        health_goals = [goal for goal in assessed if goal.get("assessment") is not None]
        for goal in health_goals:
            counts[str(goal["assessment"]["health"])] += 1
        return {
            "goals": assessed,
            "total": len(assessed),
            "health_goal_total": len(health_goals),
            "health_counts": counts,
            "as_of": as_of,
            "freshness": self._freshness(
                as_of=as_of,
                captured_at=captured_at,
            ),
        }

    async def definition(self, goal_id: str) -> dict[str, Any] | None:
        self._reset_read_context()
        goal = await self._goals.get_by_id(goal_id)
        if goal is None:
            return None
        return await self._with_assessment(
            goal,
            as_of=ledger_business_date(),
            captured_at=datetime.now(timezone.utc),
        )

    async def health_series_batch(
        self,
        goal_ids: Sequence[str],
        *,
        factor_keys: Sequence[str] | None,
        start_date: date,
        end_date: date,
        include_partial: bool,
    ) -> dict[str, Any]:
        self._reset_read_context()
        normalized_goal_ids, normalized_factor_keys = validate_goal_health_series_query(
            goal_ids=goal_ids,
            factor_keys=factor_keys,
            start_date=start_date,
            end_date=end_date,
        )
        business_date = ledger_business_date()
        current_month_start = _month_start(business_date)
        closed_end = min(end_date, current_month_start - timedelta(days=1))
        closed_period_ends: list[date] = []
        cursor = _month_end(start_date)
        while cursor <= closed_end:
            closed_period_ends.append(cursor)
            cursor = _month_end(cursor + timedelta(days=1))
        batch_inputs = await self._goals.load_health_series_batch(
            goal_ids=normalized_goal_ids,
            period_ends=tuple(closed_period_ends),
            evaluator_version=GOAL_ASSESSMENT_EVALUATOR_VERSION,
        )
        goals = list(batch_inputs["goals"])
        revisions_by_goal = dict(batch_inputs["revisions_by_goal"])
        snapshot_index = {
            self._snapshot_key(
                goal_id=str(item["goal_id"]),
                point=dict(item["point"]),
            ): dict(item["point"])
            for item in batch_inputs["snapshots"]
        }
        pending_snapshots: list[dict[str, Any]] = []

        basis_requirements = self._series_basis_requirements(
            goals=goals,
            revisions_by_goal=revisions_by_goal,
            closed_period_ends=tuple(closed_period_ends),
            partial_period_end=(
                end_date
                if include_partial and end_date >= current_month_start
                else None
            ),
        )
        self._batch_basis = await self._analytics.get_goal_assessment_basis(
            **basis_requirements
        )
        self._reporting_currency_cache = str(
            self._batch_basis["reporting_currency"]
        ).upper()

        ledger_ids = {str(goal.get("ledger_id") or "") for goal in goals}
        if len(ledger_ids) != 1 or "" in ledger_ids:
            raise RuntimeError("Goal series requires one explicit ledger scope")
        ledger_scope = dict(batch_inputs["ledger"])
        query_scope = {
            "scope_kind": "goal_health_series_batch",
            "ledger_id": next(iter(ledger_ids)),
            "timezone": resolve_ledger_timezone().key,
            "reporting_currency": str(ledger_scope["reporting_currency"]),
            "goal_ids": list(normalized_goal_ids),
            "factor_keys": list(normalized_factor_keys),
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "as_of": end_date.isoformat(),
            "include_partial": include_partial,
            "grain": "month",
            "evaluator_version": GOAL_ASSESSMENT_EVALUATOR_VERSION,
        }
        query_fingerprint = scope_fingerprint(query_scope)
        series = [
            await self._goal_series(
                goal,
                revisions=revisions_by_goal[str(goal["id"])],
                start_date=start_date,
                end_date=end_date,
                include_partial=include_partial,
                snapshot_index=snapshot_index,
                pending_snapshots=pending_snapshots,
            )
            for goal in goals
        ]
        if pending_snapshots:
            persisted = await self._goals.save_assessment_snapshots_batch(
                pending_snapshots
            )
            persisted_index = {
                self._snapshot_key(
                    goal_id=str(item["goal_id"]),
                    point=dict(item["point"]),
                ): dict(item["point"])
                for item in persisted
            }
            for pending in pending_snapshots:
                point = pending["point"]
                key = self._snapshot_key(
                    goal_id=str(pending["goal_id"]),
                    point=point,
                )
                stored = persisted_index.get(key)
                if stored is None:
                    raise RuntimeError("Goal assessment snapshot identity was lost")
                point.clear()
                point.update(stored)
        for item in series:
            item["points"] = [
                self._filter_point(point, factor_keys=normalized_factor_keys)
                for point in item["points"]
            ]
        captured_at = datetime.now(timezone.utc)
        return {
            "series": series,
            "grain": "month",
            "scope_payload": query_scope,
            "scope_fingerprint": query_fingerprint,
            "as_of": end_date,
            "freshness": self._freshness(
                as_of=end_date,
                captured_at=captured_at,
            ),
        }

    async def metric_series(
        self,
        goal_id: str,
        *,
        factor_rule_ids: Sequence[str] | None,
        start_date: date,
        end_date: date,
        include_partial: bool,
    ) -> dict[str, Any]:
        """Return current Goal metrics over a period, independent of Goal age.

        Health history is revision-relative. Analytics instead answers how the
        currently selected metrics moved over the requested ledger period, so
        the current factor definitions are evaluated at every bounded month.
        """

        self._reset_read_context()
        normalized_factor_ids = validate_goal_metric_series_query(
            factor_rule_ids=factor_rule_ids,
            start_date=start_date,
            end_date=end_date,
        )
        goal = await self._goals.get_by_id(str(goal_id).strip())
        if goal is None:
            raise KeyError(str(goal_id).strip())

        enabled_factors = [
            factor
            for factor in goal["definition"]["factors"]
            if factor.get("enabled", True)
        ]
        factors_by_id = {str(factor["id"]): factor for factor in enabled_factors}
        if normalized_factor_ids:
            missing = [
                factor_id
                for factor_id in normalized_factor_ids
                if factor_id not in factors_by_id
            ]
            if missing:
                raise ValueError(
                    f"Unknown enabled Goal factor rules: {', '.join(missing)}"
                )
            selected_factors = [
                factors_by_id[factor_id] for factor_id in normalized_factor_ids
            ]
        else:
            selected_factors = enabled_factors

        business_date = ledger_business_date()
        current_month_start = _month_start(business_date)
        closed_end = min(end_date, current_month_start - timedelta(days=1))
        periods: list[tuple[date, str]] = []
        cursor = _month_end(start_date)
        while cursor <= closed_end:
            periods.append((cursor, "closed"))
            cursor = _month_end(cursor + timedelta(days=1))
        if include_partial and end_date >= current_month_start:
            periods.append((end_date, "current_partial"))

        position_dates: set[date] = set()
        flow_starts: list[date] = []
        flow_ends: list[date] = []
        for period_end, _period_state in periods:
            for factor in selected_factors:
                metric_key = str(factor["metric_key"])
                if metric_key in {
                    "net_worth",
                    "liquid_assets",
                    "liquidity_coverage_months",
                    "survival_runway_months",
                }:
                    position_dates.add(period_end)
                if metric_key in {"net_worth", "liquid_assets"}:
                    continue
                window = factor["window"]
                if window["kind"] == "calendar_month":
                    flow_start = _month_start(period_end)
                else:
                    flow_start = _shift_months(
                        _month_start(period_end),
                        -(int(window["months"]) - 1),
                    )
                flow_starts.append(flow_start)
                flow_ends.append(period_end)

        flow_start_date = min(flow_starts) if flow_starts else None
        flow_end_date = max(flow_ends) if flow_ends else None
        self._batch_basis = await self._analytics.get_goal_assessment_basis(
            position_dates=tuple(sorted(position_dates)),
            flow_start_date=flow_start_date,
            flow_end_date=flow_end_date,
            flow_buckets=(
                _monthly_buckets(flow_start_date, flow_end_date)
                if flow_start_date is not None and flow_end_date is not None
                else ()
            ),
        )
        self._reporting_currency_cache = str(
            self._batch_basis["reporting_currency"]
        ).upper()

        ledger_id = str(goal.get("ledger_id") or "")
        if not ledger_id:
            raise RuntimeError("Goal metric series requires an explicit ledger scope")
        query_scope = {
            "scope_kind": "goal_metric_series",
            "ledger_id": ledger_id,
            "timezone": resolve_ledger_timezone().key,
            "reporting_currency": self._reporting_currency_cache,
            "goal_id": str(goal["id"]),
            "factor_rule_ids": [str(factor["id"]) for factor in selected_factors],
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "as_of": end_date.isoformat(),
            "include_partial": include_partial,
            "grain": "month",
            "evaluator_version": GOAL_ASSESSMENT_EVALUATOR_VERSION,
        }
        series: list[dict[str, Any]] = []
        for factor in selected_factors:
            points = []
            for period_end, period_state in periods:
                observation = await self._observe(
                    factor,
                    ledger_id=ledger_id,
                    as_of=period_end,
                    period_state=period_state,
                )
                points.append(
                    {
                        "period_end": period_end,
                        "period_state": period_state,
                        "observation": observation,
                    }
                )
            series.append(
                {
                    "factor_rule_id": str(factor["id"]),
                    "metric_key": str(factor["metric_key"]),
                    "label": str(factor["label"]),
                    "unit": str(factor["unit"]),
                    "points": points,
                }
            )

        captured_at = datetime.now(timezone.utc)
        return {
            "goal_id": str(goal["id"]),
            "title": str(goal["definition"]["title"]),
            "series": series,
            "grain": "month",
            "scope_payload": query_scope,
            "scope_fingerprint": scope_fingerprint(query_scope),
            "as_of": end_date,
            "freshness": self._freshness(as_of=end_date, captured_at=captured_at),
        }

    def _series_basis_requirements(
        self,
        *,
        goals: list[dict[str, Any]],
        revisions_by_goal: dict[str, list[dict[str, Any]]],
        closed_period_ends: tuple[date, ...],
        partial_period_end: date | None,
    ) -> dict[str, Any]:
        position_dates: set[date] = set()
        flow_starts: list[date] = []
        flow_ends: list[date] = []
        period_ends = (
            *closed_period_ends,
            *((partial_period_end,) if partial_period_end else ()),
        )
        for goal in goals:
            revisions = revisions_by_goal[str(goal["id"])]
            for period_end in period_ends:
                revision = self._effective_revision(revisions, as_of=period_end)
                if revision is None:
                    continue
                for factor in revision["factors"]:
                    if not factor.get("enabled", True):
                        continue
                    metric_key = str(factor["metric_key"])
                    if metric_key in {
                        "net_worth",
                        "liquid_assets",
                        "liquidity_coverage_months",
                        "survival_runway_months",
                    }:
                        position_dates.add(period_end)
                    if metric_key not in {"net_worth", "liquid_assets"}:
                        window = factor["window"]
                        if window["kind"] == "calendar_month":
                            flow_start = _month_start(period_end)
                        else:
                            flow_start = _shift_months(
                                _month_start(period_end),
                                -(int(window["months"]) - 1),
                            )
                        flow_starts.append(flow_start)
                        flow_ends.append(period_end)
        flow_start_date = min(flow_starts) if flow_starts else None
        flow_end_date = max(flow_ends) if flow_ends else None
        return {
            "position_dates": tuple(sorted(position_dates)),
            "flow_start_date": flow_start_date,
            "flow_end_date": flow_end_date,
            "flow_buckets": (
                _monthly_buckets(flow_start_date, flow_end_date)
                if flow_start_date is not None and flow_end_date is not None
                else ()
            ),
        }

    async def _goal_series(
        self,
        goal: dict[str, Any],
        *,
        revisions: list[dict[str, Any]],
        start_date: date,
        end_date: date,
        include_partial: bool,
        snapshot_index: dict[tuple[Any, ...], dict[str, Any]],
        pending_snapshots: list[dict[str, Any]],
    ) -> dict[str, Any]:
        points: list[dict[str, Any]] = []
        business_date = ledger_business_date()
        current_month_start = _month_start(business_date)
        closed_end = min(end_date, current_month_start - timedelta(days=1))
        cursor = _month_end(start_date)
        while cursor <= closed_end:
            revision = self._effective_revision(revisions, as_of=cursor)
            if revision is not None:
                points.append(
                    await self._closed_point(
                        goal_id=str(goal["id"]),
                        ledger_id=str(goal["ledger_id"]),
                        revision=revision,
                        as_of=cursor,
                        snapshot_index=snapshot_index,
                        pending_snapshots=pending_snapshots,
                    )
                )
            cursor = _month_end(cursor + timedelta(days=1))

        if include_partial and end_date >= current_month_start:
            revision = self._effective_revision(revisions, as_of=end_date)
            if revision is not None:
                points.append(
                    await self._assessment(
                        {
                            "id": str(goal["id"]),
                            "ledger_id": str(goal["ledger_id"]),
                            "definition": revision,
                        },
                        as_of=end_date,
                        period_state="current_partial",
                        captured_at=datetime.now(timezone.utc),
                    )
                )

        last = points[-1] if points else None
        return {
            "goal_id": str(goal["id"]),
            "title": str(goal["definition"]["title"]),
            "lifecycle_state": str(goal["lifecycle_state"]),
            "priority": str(goal["definition"]["priority"]),
            "current_or_last_health": last["health"] if last else None,
            "weakest_factor_rule_id": (
                last["weakest_factor_rule_id"] if last else None
            ),
            "point_count": len(points),
            "points": points,
        }

    async def _closed_point(
        self,
        *,
        goal_id: str,
        ledger_id: str,
        revision: dict[str, Any],
        as_of: date,
        snapshot_index: dict[tuple[Any, ...], dict[str, Any]],
        pending_snapshots: list[dict[str, Any]],
    ) -> dict[str, Any]:
        goal = {
            "id": goal_id,
            "ledger_id": ledger_id,
            "definition": revision,
        }
        identity = await self._prepare_assessment_identity(
            goal,
            as_of=as_of,
            period_state="closed",
        )
        key = (
            goal_id,
            str(revision["id"]),
            as_of,
            GOAL_ASSESSMENT_EVALUATOR_VERSION,
            identity["scope_fingerprint"],
            identity["source_revision"],
        )
        existing = snapshot_index.get(key)
        if existing is not None:
            return existing
        calculated = await self._assessment(
            goal,
            as_of=as_of,
            period_state="closed",
            captured_at=datetime.now(timezone.utc),
            prepared_identity=identity,
        )
        pending_snapshots.append(
            {
                "goal_id": goal_id,
                "definition_revision_id": str(revision["id"]),
                "point": calculated,
            }
        )
        return calculated

    @staticmethod
    def _snapshot_key(
        *,
        goal_id: str,
        point: dict[str, Any],
    ) -> tuple[Any, ...]:
        return (
            goal_id,
            str(point["definition_revision_id"]),
            point["period_end"],
            str(point["evaluator_version"]),
            str(point["scope_fingerprint"]),
            str(point["source_revision"]),
        )

    @staticmethod
    def _filter_point(
        point: dict[str, Any],
        *,
        factor_keys: tuple[str, ...],
    ) -> dict[str, Any]:
        if not factor_keys:
            return point
        selected = set(factor_keys)
        return {
            **point,
            "factor_rules": [
                factor
                for factor in point["factor_rules"]
                if factor["metric_key"] in selected
            ],
            "factors": [
                factor
                for factor in point["factors"]
                if factor["metric_key"] in selected
            ],
        }

    @staticmethod
    def _effective_revision(
        revisions: list[dict[str, Any]],
        *,
        as_of: date,
    ) -> dict[str, Any] | None:
        eligible = [
            revision for revision in revisions if revision["effective_from"] <= as_of
        ]
        return eligible[-1] if eligible else None

    async def preview_definition(self, definition: dict[str, Any]) -> dict[str, Any]:
        self._reset_read_context()
        as_of = ledger_business_date()
        position = await self._position(as_of)
        currency = str(position["reporting_currency"])
        factors: list[dict[str, Any]] = []
        for index, raw in enumerate(definition.get("factors") or []):
            rule = dict(raw)
            catalog = validate_factor_rule(rule)
            factors.append(
                {
                    "id": f"preview:{index}",
                    "identity_key": factor_rule_identity(rule),
                    **rule,
                    "label": catalog.label,
                    "unit": (
                        currency
                        if catalog.unit_kind == "reporting_currency"
                        else catalog.unit_kind
                    ),
                    "position": index,
                }
            )
        point = await self._assessment(
            {
                "id": "preview",
                "ledger_id": str(position.get("ledger_id") or "preview"),
                "definition": {**definition, "id": "preview", "factors": factors},
            },
            as_of=as_of,
            period_state="current_partial",
            captured_at=datetime.now(timezone.utc),
        )
        return {
            "assessed_at": point["captured_at"],
            "data_as_of": point["period_end"],
            "evaluator_version": point["evaluator_version"],
            "availability": point["availability"],
            "scope_payload": point["scope_payload"],
            "scope_fingerprint": point["scope_fingerprint"],
            "health": point["health"],
            "completeness": point["completeness"],
            "weakest_factor_rule_id": point["weakest_factor_rule_id"],
            "health_inputs": point["health_inputs"],
            "factors": point["factors"],
        }

    async def _with_assessment(
        self,
        goal: dict[str, Any],
        *,
        as_of: date,
        captured_at: datetime,
    ) -> dict[str, Any]:
        result = dict(goal)
        enabled_factors = [
            factor
            for factor in goal["definition"]["factors"]
            if factor.get("enabled", True)
        ]
        if not enabled_factors:
            result["assessment"] = None
            result.pop("ledger_id", None)
            return result
        point = await self._assessment(
            goal,
            as_of=as_of,
            period_state="current_partial",
            captured_at=captured_at,
        )
        result["assessment"] = {
            "assessed_at": point["captured_at"],
            "data_as_of": point["period_end"],
            "evaluator_version": point["evaluator_version"],
            "availability": point["availability"],
            "scope_payload": point["scope_payload"],
            "scope_fingerprint": point["scope_fingerprint"],
            "health": point["health"],
            "completeness": point["completeness"],
            "weakest_factor_rule_id": point["weakest_factor_rule_id"],
            "health_inputs": point["health_inputs"],
            "factors": point["factors"],
        }
        result.pop("ledger_id", None)
        return result

    async def _assessment(
        self,
        goal: dict[str, Any],
        *,
        as_of: date,
        period_state: str,
        captured_at: datetime,
        prepared_identity: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        enabled_factors = [
            factor
            for factor in goal["definition"]["factors"]
            if factor.get("enabled", True)
        ]
        identity = prepared_identity or await self._prepare_assessment_identity(
            goal,
            as_of=as_of,
            period_state=period_state,
        )
        assessment_scope = identity["scope_payload"]
        assessment_fingerprint = identity["scope_fingerprint"]
        prepared_observations = identity["observations"]
        factor_assessments: list[dict[str, Any]] = []
        aggregate_inputs: list[tuple[str, str]] = []
        health_inputs: list[dict[str, Any]] = []
        for factor in enabled_factors:
            observation = prepared_observations[str(factor["id"])]
            health, gap = assess_factor(
                value=observation["canonical_value"],
                direction=factor["direction"],
                healthy_boundary=_as_decimal(factor["healthy_boundary"]),
                critical_boundary=_as_decimal(factor["critical_boundary"]),
                special_state=observation["special_state"],
            )
            aggregate_inputs.append((health, factor["health_effect"]))
            health_inputs.append(
                {
                    "factor_rule_id": str(factor["id"]),
                    "metric_key": str(factor["metric_key"]),
                    "health": health,
                    "health_effect": str(factor["health_effect"]),
                    "availability": str(observation["availability"]),
                    "is_partial": bool(observation["is_partial"]),
                    "source_record_key": str(observation["source_record_key"]),
                    "source_revision": str(observation["source_revision"]),
                }
            )
            boundary_span = abs(
                _as_decimal(factor["healthy_boundary"])
                - _as_decimal(factor["critical_boundary"])
            )
            factor_assessments.append(
                {
                    "factor_rule_id": factor["id"],
                    "metric_key": factor["metric_key"],
                    "label": factor["label"],
                    "health": health,
                    "signed_gap": gap,
                    "normalized_margin": (
                        gap / boundary_span
                        if gap is not None and boundary_span > 0
                        else None
                    ),
                    "observation": observation,
                }
            )
        health, completeness, weakest_index = aggregate_goal_health(aggregate_inputs)
        if completeness == "complete" and any(
            factor["health_effect"] == "required"
            and (
                assessment["observation"]["is_partial"]
                or assessment["observation"]["availability"] == "partial"
            )
            for factor, assessment in zip(
                enabled_factors,
                factor_assessments,
                strict=True,
            )
        ):
            completeness = "partial"
        weakest_rule_id = (
            factor_assessments[weakest_index]["factor_rule_id"]
            if weakest_index is not None
            else None
        )
        starts = [item["observation"]["window_start"] for item in factor_assessments]
        availabilities = [
            item["observation"]["availability"] for item in factor_assessments
        ]
        if not availabilities or all(item == "unavailable" for item in availabilities):
            availability = "unavailable"
        elif any(item != "available" for item in availabilities):
            availability = "partial"
        else:
            availability = "available"
        return {
            "snapshot_id": None,
            "origin": "live",
            "period_start": min(starts) if starts else as_of,
            "period_end": as_of,
            "period_state": period_state,
            "definition_revision_id": goal["definition"]["id"],
            "definition_effective_from": goal["definition"]["effective_from"],
            "evaluator_version": GOAL_ASSESSMENT_EVALUATOR_VERSION,
            "availability": availability,
            "scope_payload": assessment_scope,
            "scope_fingerprint": assessment_fingerprint,
            "source_revision": identity["source_revision"],
            "captured_at": captured_at,
            "health": health,
            "completeness": completeness,
            "weakest_factor_rule_id": weakest_rule_id,
            "health_inputs": health_inputs,
            "factor_rules": enabled_factors,
            "factors": factor_assessments,
        }

    async def _prepare_assessment_identity(
        self,
        goal: dict[str, Any],
        *,
        as_of: date,
        period_state: str,
    ) -> dict[str, Any]:
        enabled_factors = [
            factor
            for factor in goal["definition"]["factors"]
            if factor.get("enabled", True)
        ]
        assessment_scope = self._assessment_scope(
            goal_id=str(goal["id"]),
            ledger_id=str(goal["ledger_id"]),
            revision=goal["definition"],
            factors=enabled_factors,
            as_of=as_of,
            period_state=period_state,
        )
        observations = {
            str(factor["id"]): await self._observe(
                factor,
                ledger_id=str(goal["ledger_id"]),
                as_of=as_of,
                period_state=period_state,
            )
            for factor in enabled_factors
        }
        source_identity = [
            {
                "factor_rule_id": str(factor["id"]),
                "source_record_key": observations[str(factor["id"])][
                    "source_record_key"
                ],
                "source_revision": observations[str(factor["id"])]["source_revision"],
            }
            for factor in enabled_factors
        ]
        return {
            "scope_payload": assessment_scope,
            "scope_fingerprint": scope_fingerprint(assessment_scope),
            "source_revision": (
                f"{GOAL_ASSESSMENT_EVALUATOR_VERSION}:"
                f"{scope_fingerprint({'sources': source_identity})[:32]}"
            ),
            "observations": observations,
        }

    @staticmethod
    def _assessment_scope(
        *,
        goal_id: str,
        ledger_id: str,
        revision: dict[str, Any],
        factors: list[dict[str, Any]],
        as_of: date,
        period_state: str,
    ) -> dict[str, Any]:
        return {
            "scope_kind": "goal_assessment",
            "ledger_id": ledger_id,
            "goal_id": goal_id,
            "definition_revision_id": str(revision["id"]),
            "period_end": as_of.isoformat(),
            "period_state": period_state,
            "evaluator_version": GOAL_ASSESSMENT_EVALUATOR_VERSION,
            "factor_rules": [
                {
                    "factor_rule_id": str(factor["id"]),
                    "identity_key": str(
                        factor.get("identity_key") or factor_rule_identity(factor)
                    ),
                    "unit": str(factor["unit"]),
                    "healthy_boundary": str(factor["healthy_boundary"]),
                    "critical_boundary": str(factor["critical_boundary"]),
                    "direction": str(factor["direction"]),
                    "health_effect": str(factor["health_effect"]),
                }
                for factor in factors
            ],
        }

    async def _observe(
        self,
        factor: dict[str, Any],
        *,
        ledger_id: str,
        as_of: date,
        period_state: str,
    ) -> dict[str, Any]:
        catalog = validate_factor_rule(factor)
        metric_key = factor["metric_key"]
        window = factor["window"]
        kind = window["kind"]
        reporting_currency = await self._reporting_currency()
        observation_unit = (
            reporting_currency
            if catalog.unit_kind == "reporting_currency"
            else catalog.unit_kind
        )
        cache_key = (
            ledger_id,
            metric_key,
            scope_fingerprint(factor["scope"]),
            scope_fingerprint(window),
            as_of,
            period_state,
            reporting_currency,
            GOAL_ASSESSMENT_EVALUATOR_VERSION,
        )
        cached = self._observation_cache.get(cache_key)
        if cached is not None:
            return self._observation_for_factor(
                cached,
                factor=factor,
                reporting_currency=reporting_currency,
                unit_kind=catalog.unit_kind,
            )
        if kind == "current_position":
            start = as_of
        elif kind == "calendar_month":
            start = _month_start(as_of)
        else:
            start = _shift_months(
                _month_start(as_of),
                -(int(window["months"]) - 1),
            )

        is_partial = period_state == "current_partial" and kind != "current_position"
        special_state: str | None = None
        unavailable_reason: str | None = None
        unavailable_details: dict[str, Any] | None = None
        derivation: dict[str, Any] | None = None
        position_basis: dict[str, Any] | None = None
        if metric_key in {"net_worth", "liquid_assets"}:
            locator = (
                "net_worth"
                if metric_key == "net_worth"
                else "financial_structure.liquid_assets"
            )
            try:
                position = await self._position(as_of)
            except MissingFxRatesError as exc:
                value = None
                unavailable_reason = "missing_fx_rates"
                unavailable_details = {
                    "missing_fx_rates": list(exc.missing_fx_rates),
                    "basis_locator": locator,
                }
                source_basis = {
                    "as_of": as_of.isoformat(),
                    "missing_fx_rates": list(exc.missing_fx_rates),
                    "basis_locator": locator,
                }
            else:
                financial_structure = position.get("financial_structure")
                raw_value = (
                    position.get("net_worth")
                    if metric_key == "net_worth"
                    else (
                        financial_structure.get("liquid_assets")
                        if isinstance(financial_structure, dict)
                        else None
                    )
                )
                if raw_value is None:
                    value = None
                    unavailable_reason = "position_basis_unavailable"
                    unavailable_details = {
                        "missing_fx_rates": [],
                        "basis_locator": locator,
                    }
                else:
                    value = _as_decimal(raw_value)
                source_basis = {
                    "as_of": as_of.isoformat(),
                    "reporting_currency": str(
                        position.get("reporting_currency") or reporting_currency
                    ),
                    "net_worth": (
                        str(position["net_worth"])
                        if position.get("net_worth") is not None
                        else None
                    ),
                    "liquid_assets": (
                        str(financial_structure["liquid_assets"])
                        if isinstance(financial_structure, dict)
                        and financial_structure.get("liquid_assets") is not None
                        else None
                    ),
                }
            value_kind = "as_of_position"
            source_record_key = f"ledger:{ledger_id}:position:{as_of.isoformat()}"
        else:
            buckets = _monthly_buckets(start, as_of)
            try:
                flow = await self._flow(start, as_of, buckets)
            except MissingFxRatesError as exc:
                flow = {
                    "reporting_currency": reporting_currency,
                    "buckets": [],
                }
                unavailable_reason = "missing_fx_rates"
                unavailable_details = {
                    "missing_fx_rates": list(exc.missing_fx_rates),
                    "basis_locator": "cashflow",
                }
            raw_buckets = list(flow.get("buckets") or [])
            if not raw_buckets:
                value = None
                if unavailable_reason is None:
                    unavailable_reason = "cashflow_buckets_unavailable"
                    unavailable_details = {
                        "missing_fx_rates": [],
                        "basis_locator": "cashflow.buckets",
                    }
                projected_income_total = Decimal("0")
                projected_expense_total = Decimal("0")
                observed_income_total = Decimal("0")
                observed_expense_total = Decimal("0")
                month_count = Decimal("0")
            else:
                projected: list[tuple[Decimal, Decimal]] = []
                observed: list[tuple[Decimal, Decimal]] = []
                for bucket in raw_buckets:
                    bucket_start = date.fromisoformat(str(bucket["start_date"]))
                    bucket_end = date.fromisoformat(str(bucket["end_date"]))
                    income = _as_decimal(bucket["income"])
                    expense = _as_decimal(bucket["expense"])
                    observed.append((income, expense))
                    observed_days = Decimal((bucket_end - bucket_start).days + 1)
                    calendar_days = Decimal(
                        monthrange(bucket_start.year, bucket_start.month)[1]
                    )
                    scale = (
                        calendar_days / observed_days
                        if bucket_end < _month_end(bucket_start)
                        else Decimal("1")
                    )
                    projected.append((income * scale, expense * scale))
                month_count = Decimal(len(raw_buckets))
                observed_income_total = sum(
                    (item[0] for item in observed),
                    start=Decimal("0"),
                )
                observed_expense_total = sum(
                    (item[1] for item in observed),
                    start=Decimal("0"),
                )
                projected_income_total = sum(
                    (item[0] for item in projected),
                    start=Decimal("0"),
                )
                projected_expense_total = sum(
                    (item[1] for item in projected),
                    start=Decimal("0"),
                )
                assessed_income = projected_income_total / month_count
                assessed_expense = projected_expense_total / month_count
                liquid_assets: Decimal | None = None
                if metric_key in {
                    "liquidity_coverage_months",
                    "survival_runway_months",
                }:
                    try:
                        position = await self._position(as_of)
                    except MissingFxRatesError as exc:
                        unavailable_reason = "missing_fx_rates"
                        unavailable_details = {
                            "missing_fx_rates": list(exc.missing_fx_rates),
                            "basis_locator": "financial_structure.liquid_assets",
                        }
                        position_basis = {
                            "as_of": as_of.isoformat(),
                            "missing_fx_rates": list(exc.missing_fx_rates),
                            "basis_locator": "financial_structure.liquid_assets",
                        }
                    else:
                        financial_structure = position.get("financial_structure")
                        raw_liquid_assets = (
                            financial_structure.get("liquid_assets")
                            if isinstance(financial_structure, dict)
                            else None
                        )
                        if raw_liquid_assets is None:
                            unavailable_reason = "position_basis_unavailable"
                            unavailable_details = {
                                "missing_fx_rates": [],
                                "basis_locator": ("financial_structure.liquid_assets"),
                            }
                            position_basis = {
                                "as_of": as_of.isoformat(),
                                "reporting_currency": str(
                                    position.get("reporting_currency")
                                    or reporting_currency
                                ),
                                "liquid_assets": None,
                            }
                        else:
                            liquid_assets = _as_decimal(raw_liquid_assets)
                            position_basis = {
                                "as_of": as_of.isoformat(),
                                "reporting_currency": str(
                                    position.get("reporting_currency")
                                    or reporting_currency
                                ),
                                "liquid_assets": str(liquid_assets),
                            }
                if unavailable_reason is None:
                    value, special_state, unavailable_reason = self._flow_metric_values(
                        metric_key=metric_key,
                        assessed_income=assessed_income,
                        assessed_expense=assessed_expense,
                        liquid_assets=liquid_assets,
                    )
                    if unavailable_reason is not None:
                        unavailable_details = {
                            "missing_fx_rates": [],
                            "basis_locator": (
                                "cashflow.income"
                                if unavailable_reason == "non_positive_income"
                                else "cashflow.expense"
                            ),
                        }
                else:
                    value = None
            locator = metric_key
            value_kind = (
                "current_period_run_rate" if is_partial else "closed_period_actual"
            )
            inputs = {
                "observed_income_total": observed_income_total,
                "observed_expense_total": observed_expense_total,
                "assessed_income_total": projected_income_total,
                "assessed_expense_total": projected_expense_total,
                "month_count": month_count,
            }
            if (
                position_basis is not None
                and position_basis.get("liquid_assets") is not None
            ):
                inputs["liquid_assets"] = _as_decimal(position_basis["liquid_assets"])
            derivation = {
                "operation": catalog.aggregation,
                "expression": self._metric_expression(metric_key),
                "inputs": inputs,
                "evaluator_version": GOAL_ASSESSMENT_EVALUATOR_VERSION,
            }
            source_basis = {
                "start": start.isoformat(),
                "end": as_of.isoformat(),
                "reporting_currency": str(flow.get("reporting_currency") or ""),
                "buckets": [
                    {
                        "start_date": str(bucket["start_date"]),
                        "end_date": str(bucket["end_date"]),
                        "income": str(bucket["income"]),
                        "expense": str(bucket["expense"]),
                    }
                    for bucket in raw_buckets
                ],
            }
            if unavailable_details is not None:
                source_basis["unavailable_details"] = unavailable_details
            if position_basis is not None:
                source_basis["position"] = position_basis
                source_record_key = (
                    f"ledger:{ledger_id}:position-and-cashflow:"
                    f"{start.isoformat()}:{as_of.isoformat()}"
                )
            else:
                source_record_key = (
                    f"ledger:{ledger_id}:cashflow:"
                    f"{start.isoformat()}:{as_of.isoformat()}"
                )

        # Keep the hashed producer scope identical to its typed API shape.
        # Pydantic materializes the optional ``months`` member as null for
        # position/current-month windows; omitting it here would leave the
        # original fingerprint attached to a different serialized object.
        scope_window = {
            "kind": window["kind"],
            "months": window.get("months"),
        }
        scope_payload = {
            "scope_kind": "goal_factor_observation",
            "ledger_id": ledger_id,
            "metric_key": metric_key,
            "unit": observation_unit,
            "reporting_currency": reporting_currency,
            "scope": factor["scope"],
            "window": scope_window,
            "window_start": start.isoformat(),
            "window_end": as_of.isoformat(),
            "period_state": period_state,
            "evaluator_version": GOAL_ASSESSMENT_EVALUATOR_VERSION,
        }
        availability = (
            "unavailable" if value is None and special_state is None else "available"
        )
        calculated_at = datetime.now(timezone.utc)
        observation = {
            "metric_key": metric_key,
            "window_start": start,
            "window_end": as_of,
            "canonical_value": value,
            "value_kind": value_kind,
            "special_state": special_state,
            "period_state": period_state,
            "unit": observation_unit,
            "measure": catalog.measure,
            "aggregation": catalog.aggregation,
            "availability": availability,
            "is_partial": is_partial,
            "unavailable_reason": unavailable_reason,
            "unavailable_details": unavailable_details,
            "source_kind": "ledger",
            "source_record_key": source_record_key,
            "source_revision": (
                f"{_SOURCE_PRODUCER_VERSION}:{scope_fingerprint(source_basis)[:32]}"
            ),
            "source_locator": locator,
            "scope_payload": scope_payload,
            "scope_fingerprint": scope_fingerprint(scope_payload),
            "evaluator_version": GOAL_ASSESSMENT_EVALUATOR_VERSION,
            "calculated_at": calculated_at,
            "captured_at": calculated_at,
            "derivation": derivation,
        }
        self._observation_cache[cache_key] = deepcopy(observation)
        return self._observation_for_factor(
            observation,
            factor=factor,
            reporting_currency=reporting_currency,
            unit_kind=catalog.unit_kind,
        )

    @staticmethod
    def _observation_for_factor(
        observation: dict[str, Any],
        *,
        factor: dict[str, Any],
        reporting_currency: str,
        unit_kind: str,
    ) -> dict[str, Any]:
        """Bind a producer observation to a rule without recomputing the metric."""

        result = deepcopy(observation)
        if (
            unit_kind == "reporting_currency"
            and str(factor["unit"]).upper() != reporting_currency
        ):
            result.update(
                {
                    "canonical_value": None,
                    "special_state": None,
                    "availability": "unavailable",
                    "unavailable_reason": "reporting_currency_mismatch",
                    "unavailable_details": {
                        "missing_fx_rates": [],
                        "basis_locator": "ledger.reporting_currency",
                        "expected_currency": str(factor["unit"]).upper(),
                        "actual_currency": reporting_currency,
                    },
                    "derivation": None,
                }
            )
        return result

    @staticmethod
    def _flow_metric_values(
        *,
        metric_key: str,
        assessed_income: Decimal,
        assessed_expense: Decimal,
        liquid_assets: Decimal | None,
    ) -> tuple[Decimal | None, str | None, str | None]:
        if metric_key == "monthly_income":
            return assessed_income, None, None
        if metric_key == "monthly_expense":
            return assessed_expense, None, None
        if metric_key == "monthly_net_cash_flow":
            return (
                assessed_income - assessed_expense,
                None,
                None,
            )
        if metric_key == "savings_rate_percent":
            if assessed_income <= 0:
                return None, None, "non_positive_income"
            return (
                (assessed_income - assessed_expense) / assessed_income * Decimal("100"),
                None,
                None,
            )
        if liquid_assets is None:
            raise RuntimeError(f"{metric_key} requires a liquid-assets position")
        if metric_key == "liquidity_coverage_months":
            if assessed_expense <= 0:
                return None, None, "non_positive_expense_basis"
            return liquid_assets / assessed_expense, None, None
        if metric_key == "survival_runway_months":
            assessed_burn = assessed_expense - assessed_income
            if assessed_burn <= 0:
                return None, "not_depleting", None
            return liquid_assets / assessed_burn, None, None
        raise ValueError(f"Unsupported Goal factor: {metric_key}")

    @staticmethod
    def _metric_expression(metric_key: str) -> str:
        # Preserve _flow_metric_values' average-then-subtract operation order.
        # Algebraically canceling month_count changes finite-precision Decimal
        # rounding, so the simplified expression cannot prove the stored value.
        expressions = {
            "monthly_income": "assessed_income_total / month_count",
            "monthly_expense": "assessed_expense_total / month_count",
            "monthly_net_cash_flow": (
                "assessed_income_total / month_count - "
                "assessed_expense_total / month_count"
            ),
            "savings_rate_percent": (
                "((assessed_income_total / month_count - "
                "assessed_expense_total / month_count) / "
                "(assessed_income_total / month_count)) * 100"
            ),
            "liquidity_coverage_months": (
                "liquid_assets / (assessed_expense_total / month_count)"
            ),
            "survival_runway_months": (
                "liquid_assets / (assessed_expense_total / month_count - "
                "assessed_income_total / month_count)"
            ),
        }
        return expressions[metric_key]

    @staticmethod
    def _freshness(
        *,
        as_of: date,
        captured_at: datetime,
    ) -> dict[str, Any]:
        return {
            "status": "fresh",
            "as_of": as_of,
            "captured_at": captured_at,
            "evaluator_version": GOAL_ASSESSMENT_EVALUATOR_VERSION,
        }

    async def _position(self, as_of: date) -> dict[str, Any]:
        if self._batch_basis is not None:
            position = dict(self._batch_basis.get("positions") or {}).get(as_of)
            if position is not None:
                return position
        if as_of not in self._position_cache:
            self._position_cache[as_of] = await self._analytics.get_net_worth(
                as_of=as_of,
                exact=True,
            )
        return self._position_cache[as_of]

    async def _flow(
        self,
        start: date,
        end: date,
        buckets: tuple[tuple[date, date], ...],
    ) -> dict[str, Any]:
        key = (start, end)
        if self._batch_basis is not None:
            basis_flow = self._batch_basis.get("flow")
            if isinstance(basis_flow, dict):
                by_range = {
                    (
                        date.fromisoformat(str(item["start_date"])),
                        date.fromisoformat(str(item["end_date"])),
                    ): item
                    for item in basis_flow.get("buckets") or []
                }
                selected = [by_range.get(bucket) for bucket in buckets]
                if all(item is not None for item in selected):
                    return {
                        "reporting_currency": basis_flow["reporting_currency"],
                        "buckets": selected,
                    }
        if key not in self._flow_cache:
            self._flow_cache[key] = await self._analytics.get_cashflow_period(
                start_date=start,
                end_date=end,
                buckets=buckets,
            )
        return self._flow_cache[key]

    async def _reporting_currency(self) -> str:
        if self._batch_basis is not None:
            return str(self._batch_basis["reporting_currency"]).upper()
        if self._reporting_currency_cache is None:
            self._reporting_currency_cache = str(
                await self._analytics.get_reporting_currency()
            ).upper()
        return self._reporting_currency_cache
