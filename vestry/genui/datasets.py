"""Prepare chart data from canonical observations; Jev decides what to show."""

from __future__ import annotations

import calendar
import hashlib
import re
from collections import defaultdict
from collections.abc import Mapping
from datetime import date
from decimal import Decimal

from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.canonical_json import canonical_json_bytes
from vestry.genui.contracts import ChartDataset, ChartPoint
from vestry.runtime.json_types import thaw_json_value


def chart_candidates(snapshot: AttributionRunSnapshot) -> dict[str, ChartDataset]:
    groups: dict[tuple[str, ...], list[ChartPoint]] = defaultdict(list)
    titles: dict[tuple[str, ...], str] = {}
    for item in snapshot.evidence:
        q = item.quantity
        if q is None or q.semantic_role != "observation":
            continue
        semantic = q.semantic_key
        metric = semantic.metric_id if semantic else q.measure
        if not metric:
            continue
        entity = (semantic.entity_id if semantic else None) or q.entity_scope or ""
        period = (semantic.period_id if semantic else None) or q.temporal_scope or ""
        # A time series may arrive as one monthly query or separate period queries.
        # Keep ledger, currency, category filters, as-of date and all other query
        # semantics; only the requested period is allowed to vary along its axis.
        scope = item.metadata.get("scope_payload")
        query_identity = item.origin_call_id
        if isinstance(scope, Mapping) and scope.get("ledger_id"):
            comparable = thaw_json_value(scope)
            for key in ("start_date", "end_date"):
                comparable.pop(key, None)
            arguments = comparable.get("arguments")
            if isinstance(arguments, dict):
                for key in ("start_date", "end_date"):
                    arguments.pop(key, None)
            query_identity = hashlib.sha256(
                canonical_json_bytes(comparable)
            ).hexdigest()
        common = (
            item.origin_run_id,
            query_identity,
            metric,
            q.canonical_unit,
            q.per_unit or "",
            q.aggregation or "",
            q.scenario_id or "",
        )
        value = format(q.decimal_value, "f")
        entity_label = str(
            item.metadata.get("category") or item.metadata.get("account_name") or entity
        )
        metric_label = metric.replace("_", " ")
        if re.fullmatch(
            r"\d{4}-\d{2}(?:-\d{2})?(?:(?:/|_to_)\d{4}-\d{2}-\d{2})?", period
        ):
            # A three-month total and a monthly observation are not comparable
            # points in one trend, even when their metric/query scope matches.
            bounds = re.split(r"/|_to_", period)
            grain = "months:1" if len(period) == 7 else "days:1"
            if len(bounds) == 2:
                start, end = (date.fromisoformat(bound) for bound in bounds)
                if (
                    start.day == 1
                    and end.day == calendar.monthrange(end.year, end.month)[1]
                ):
                    months = (end.year - start.year) * 12 + end.month - start.month + 1
                    grain = f"months:{months}"
                else:
                    grain = f"days:{(end - start).days + 1}"
            key = ("time", *common, entity, grain)
            groups[key].append(
                ChartPoint(label=period, value=value, evidence_id=item.evidence_id)
            )
            titles[key] = (
                f"{metric_label}{' · ' + entity_label if entity_label else ''}"
            )
        if entity and period:
            key = ("category", *common, period)
            groups[key].append(
                ChartPoint(
                    label=entity_label, value=value, evidence_id=item.evidence_id
                )
            )
            titles[key] = f"{metric_label} · {period}"
    candidates: dict[str, ChartDataset] = {}
    for key, points in sorted(groups.items()):
        # Duplicate observations are never summed or picked by arrival order.
        if len(points) < 2 or len({p.label for p in points}) != len(points):
            continue
        if key[0] == "category" and (
            any(Decimal(p.value) < 0 for p in points)
            or sum(Decimal(p.value) for p in points) <= 0
        ):
            continue
        dataset_id = (
            "data_" + hashlib.sha256(canonical_json_bytes(key)).hexdigest()[:20]
        )
        candidates[dataset_id] = ChartDataset(
            title=titles[key],
            unit=key[4],
            axis=key[0],
            points=tuple(sorted(points, key=lambda p: p.label)),
        )
    return candidates
