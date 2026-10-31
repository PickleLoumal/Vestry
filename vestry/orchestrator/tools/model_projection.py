"""Bounded, reference-preserving model views for finance tools."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from vestry.application.services.ledger_transaction_query_contract import (
    transaction_query_covers_match_set,
)
from vestry.attribution.references import model_evidence_cell
from vestry.domain.goals import GOAL_FACTOR_CATALOG

_MAX_EXECUTION_CATEGORIES = 64
_MAX_EXECUTION_TAGS = 24
_MAX_DIAGNOSTIC_CATEGORIES = 24


def _materialized_evidence(output: dict[str, Any]) -> list[dict[str, Any]]:
    evidence = output.get("evidence")
    if not isinstance(evidence, list):
        return []
    return [entry for entry in evidence if isinstance(entry, dict)]


def _cell(entry: dict[str, Any]) -> dict[str, str] | None:
    handle = entry.get("handle")
    item = entry.get("item")
    if not isinstance(handle, dict) or not isinstance(item, dict):
        return None
    reference = str(entry.get("model_ref") or "").strip()
    value = str(handle.get("display_value") or item.get("display_value") or "").strip()
    if not reference or not value:
        return None
    return model_evidence_cell(reference, item)


def _item(entry: dict[str, Any]) -> dict[str, Any]:
    item = entry.get("item")
    return item if isinstance(item, dict) else {}


def _quantity(entry: dict[str, Any]) -> dict[str, Any]:
    quantity = _item(entry).get("quantity")
    return quantity if isinstance(quantity, dict) else {}


def _metadata(entry: dict[str, Any]) -> dict[str, Any]:
    metadata = _item(entry).get("metadata")
    return metadata if isinstance(metadata, dict) else {}


def _measure(entry: dict[str, Any]) -> str:
    quantity = _quantity(entry)
    metadata = _metadata(entry)
    semantic_key = quantity.get("semantic_key") or {}
    measure = str(
        metadata.get("metric_type")
        or semantic_key.get("metric_id")
        or quantity.get("measure")
        or ""
    ).strip()
    if measure:
        return measure
    locator = str(_item(entry).get("locator") or "").rstrip("/")
    return locator.rsplit("/", 1)[-1].rsplit(".", 1)[-1]


def _entity_scope(entry: dict[str, Any]) -> str:
    return str(
        _quantity(entry).get("entity_scope")
        or _metadata(entry).get("entity_scope")
        or ""
    ).strip()


def _metric_index(
    evidence: Iterable[dict[str, Any]],
) -> dict[tuple[str, str], dict[str, str]]:
    indexed: dict[tuple[str, str], dict[str, str]] = {}
    for entry in evidence:
        cell = _cell(entry)
        measure = _measure(entry)
        if cell is None or not measure:
            continue
        indexed[(_entity_scope(entry), measure)] = cell
    return indexed


def _locator_index(
    evidence: Iterable[dict[str, Any]],
) -> dict[str, dict[str, str]]:
    indexed: dict[str, dict[str, str]] = {}
    for entry in evidence:
        cell = _cell(entry)
        locator = str(_item(entry).get("locator") or "").strip()
        if cell is not None and locator:
            indexed[locator] = cell
    return indexed


def _authoring_record_index(
    evidence: Iterable[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[int, str]]:
    records: dict[str, dict[str, Any]] = {}
    record_key_by_item_position: dict[int, str] = {}
    invalid_record_keys: set[str] = set()
    for entry in evidence:
        item = _item(entry)
        metadata = _metadata(entry)
        raw_record = metadata.get("authoring_record")
        locator = str(item.get("locator") or "").strip()
        if not isinstance(raw_record, dict):
            continue
        schema_id = str(raw_record.get("schema_id") or "").strip()
        record_id = str(raw_record.get("record_id") or "").strip()
        if not schema_id or not record_id:
            continue
        record_key = f"{schema_id}\x1f{record_id}"
        parts = locator.split(".")
        if len(parts) >= 3 and parts[0] == "items" and parts[1].isdigit():
            record_key_by_item_position[int(parts[1])] = record_key
        field_id = str(raw_record.get("field_id") or "").strip()
        field_label = str(raw_record.get("field_label") or "").strip()
        field_order = raw_record.get("field_order")
        field_reference = str(entry.get("model_ref") or "").strip()
        value = str(item.get("display_value") or "").strip()
        required_field_ids = raw_record.get("required_field_ids")
        if (
            not field_id
            or not field_label
            or not field_reference
            or not isinstance(field_order, int)
            or isinstance(field_order, bool)
            or not value
            or not isinstance(required_field_ids, list)
            or not required_field_ids
            or any(
                not isinstance(required_field_id, str) or not required_field_id.strip()
                for required_field_id in required_field_ids
            )
        ):
            continue
        normalized_required_field_ids = tuple(
            required_field_id.strip() for required_field_id in required_field_ids
        )
        record = records.setdefault(
            record_key,
            {
                "schema_id": schema_id,
                "record_id": record_id,
                "fields": [],
                "_required_field_ids": normalized_required_field_ids,
            },
        )
        if record["_required_field_ids"] != normalized_required_field_ids:
            invalid_record_keys.add(record_key)
        field = {
            **model_evidence_cell(field_reference, item),
            "field_id": field_id,
            "label": field_label,
            "_order": field_order,
        }
        record["fields"].append(field)
    for record_key, record in tuple(records.items()):
        fields = record["fields"]
        fields.sort(key=lambda field: field["_order"])
        field_ids = tuple(field["field_id"] for field in fields)
        if (
            record_key in invalid_record_keys
            or len(set(field_ids)) != len(field_ids)
            or field_ids != record["_required_field_ids"]
        ):
            records.pop(record_key)
            record_key_by_item_position = {
                position: key
                for position, key in record_key_by_item_position.items()
                if key != record_key
            }
            continue
        record["fields"] = [
            {key: value for key, value in field.items() if key != "_order"}
            for field in fields
        ]
        record.pop("_required_field_ids")
    return records, record_key_by_item_position


def _selected_metrics(
    index: dict[tuple[str, str], dict[str, str]],
    *,
    entity_scope: str,
    names: dict[str, str],
) -> dict[str, dict[str, str]]:
    selected: dict[str, dict[str, str]] = {}
    for source_name, model_name in names.items():
        cell = index.get((entity_scope, source_name))
        if cell is not None:
            selected[model_name] = cell
    return selected


def _base_projection(output: dict[str, Any]) -> dict[str, Any]:
    return {
        "tool_name": output.get("tool_name"),
        "summary_text": output.get("summary_text") or "",
        "availability": output.get("availability"),
    }


_MACRO_STATE_FIELDS = ("source", "retrieved_at", "source_issues")


def _project_financial_evidence_entry(
    entry: dict[str, Any],
) -> dict[str, Any] | None:
    cell = _cell(entry)
    if cell is None:
        return None
    item = _item(entry)
    quantity = _quantity(entry)
    metadata = _metadata(entry)
    projected = {
        **cell,
        "label": item.get("label"),
        "kind": item.get("kind"),
        "field": item.get("locator"),
        "temporal_scope": quantity.get("temporal_scope"),
        "entity_scope": quantity.get("entity_scope") or metadata.get("entity_scope"),
        "measure": quantity.get("measure"),
        "aggregation": quantity.get("aggregation"),
        "scenario_id": quantity.get("scenario_id"),
    }
    return {key: value for key, value in projected.items() if value is not None}


def project_macro_indicators_for_model(output: Any) -> Any:
    """Project macro observations while keeping quantities reference-owned."""

    if not isinstance(output, dict):
        return output

    query_scope = output.get("query_scope")
    scope = (
        {
            key: query_scope.get(key)
            for key in (
                "ledger_id",
                "entity_scope",
                "tool_name",
                "as_of",
                "timezone",
                "reporting_currency",
                "start_date",
                "end_date",
                "category_range",
                "respect_ei_exclusion",
                "scope_fingerprint",
            )
            if query_scope.get(key) is not None
        }
        if isinstance(query_scope, dict)
        else None
    )
    health = output.get("health")
    health_projection = (
        {
            key: health.get(key)
            for key in (
                "status",
                "available_sources",
                "failed_sources",
                "missing_data_types",
                "stale_data_warning",
                "user_action_required",
            )
            if health.get(key) is not None
        }
        if isinstance(health, dict)
        else None
    )
    projection = {
        **_base_projection(output),
        "claim_constraints": output.get("claim_constraints") or [],
        "scope": scope,
        "health": health_projection,
        "state": {field: output.get(field) for field in _MACRO_STATE_FIELDS},
        "evidence": [
            projected
            for entry in _materialized_evidence(output)
            if (projected := _project_financial_evidence_entry(entry)) is not None
        ],
    }

    observations = output.get("observations")
    projection["observation_identity"] = [
        {
            key: observation.get(key)
            for key in (
                "metric_id",
                "unit",
                "entity_id",
                "observation_date",
                "provider",
                "source_key",
            )
        }
        for observation in observations or []
        if isinstance(observation, dict)
    ]
    return projection


def project_bookkeeping_defaults_for_model(output: Any) -> Any:
    """Expose actionable defaults while keeping the proof frontier out of context."""

    if not isinstance(output, dict):
        return output
    locators = _locator_index(_materialized_evidence(output))
    top_account = output.get("top_account")
    projected_account = None
    if isinstance(top_account, dict):
        projected_account = {
            "id": top_account.get("id"),
            "name": top_account.get("name"),
            "confidence": output.get("top_account_confidence"),
            "evidence": {
                key: value
                for key, value in {
                    "name": locators.get("top_account.name"),
                    "match_count": locators.get("top_account.count"),
                }.items()
                if value is not None
            },
        }
    top_category = output.get("top_category")
    projected_category = None
    if isinstance(top_category, dict):
        category_label_locator = next(
            (
                locator
                for locator in (
                    "top_category.path",
                    "top_category.name",
                    "top_category.id",
                )
                if locator in locators
            ),
            None,
        )
        projected_category = {
            "id": top_category.get("id"),
            "name": top_category.get("name"),
            "path": top_category.get("path"),
            "confidence": output.get("top_category_confidence"),
            "evidence": {
                key: value
                for key, value in {
                    "label": (
                        locators.get(category_label_locator)
                        if category_label_locator is not None
                        else None
                    ),
                    "match_count": locators.get("top_category.count"),
                }.items()
                if value is not None
            },
        }
    recent_matches = [
        {
            "transaction_id": item.get("transaction_id"),
            "description": item.get("description"),
            "date": item.get("date"),
            "source_account_id": item.get("source_account_id"),
            "source_account": item.get("source_account"),
            "category_id": item.get("category_id"),
            "category_path": item.get("category_path"),
            "amount": locators.get(f"recent_matches.{index}.amount"),
            "matched_terms": item.get("matched_terms") or [],
        }
        for index, item in enumerate(output.get("recent_matches") or [])
        if isinstance(item, dict)
    ]
    return {
        "tool_name": output.get("tool_name"),
        "summary": output.get("summary"),
        "confidence": output.get("confidence"),
        "match_basis": output.get("match_basis"),
        "match_count": locators.get("match_count"),
        "top_account": projected_account,
        "top_category": projected_category,
        "suggested_tags": output.get("suggested_tags") or [],
        "suggested_title": output.get("suggested_title"),
        "title_confidence": output.get("title_confidence"),
        "recent_matches": recent_matches,
        "matched_terms": output.get("matched_terms") or [],
        "candidate_source": output.get("candidate_source"),
        "tag_confidence": output.get("tag_confidence"),
    }


def _goal_factor_projection(
    *,
    factor: dict[str, Any],
    factor_locator: str,
    assessment: dict[str, Any] | None,
    assessment_locator: str | None,
    evidence_by_locator: dict[str, dict[str, str]],
) -> dict[str, Any]:
    observation = (
        assessment.get("observation") if isinstance(assessment, dict) else None
    )
    observation = observation if isinstance(observation, dict) else {}
    definition = GOAL_FACTOR_CATALOG.get(str(factor.get("metric_key") or ""))
    projected: dict[str, Any] = {
        "factor_rule_id": factor.get("id"),
        "identity_key": factor.get("identity_key"),
        "metric_key": factor.get("metric_key"),
        "enabled": factor.get("enabled", True),
        "label": factor.get("label"),
        "description": definition.description if definition else None,
        "window": factor.get("window"),
        "presentation_role": factor.get("presentation_role"),
        "health_effect": factor.get("health_effect"),
        "direction": factor.get("direction"),
        "health": (
            evidence_by_locator.get(f"{assessment_locator}.health")
            if assessment_locator
            else None
        ),
        "availability": (
            evidence_by_locator.get(f"{assessment_locator}.observation.availability")
            if assessment_locator
            else None
        ),
        "unavailable_reason": (
            evidence_by_locator.get(
                f"{assessment_locator}.observation.unavailable_reason"
            )
            if assessment_locator
            else None
        ),
        "is_partial": observation.get("is_partial"),
        "period_state": observation.get("period_state"),
        "value_kind": observation.get("value_kind"),
        "special_state": observation.get("special_state"),
        "window_start": observation.get("window_start"),
        "window_end": observation.get("window_end"),
    }
    references = {
        "healthy_boundary": evidence_by_locator.get(
            f"{factor_locator}.healthy_boundary"
        ),
        "critical_boundary": evidence_by_locator.get(
            f"{factor_locator}.critical_boundary"
        ),
    }
    if assessment_locator:
        references.update(
            {
                "actual": evidence_by_locator.get(
                    f"{assessment_locator}.observation.canonical_value"
                ),
                "special_state": evidence_by_locator.get(
                    f"{assessment_locator}.observation.special_state"
                ),
                "signed_gap_to_healthy": evidence_by_locator.get(
                    f"{assessment_locator}.signed_gap"
                ),
                "shortfall_to_healthy": evidence_by_locator.get(
                    f"{assessment_locator}.shortfall_to_healthy"
                ),
                "normalized_margin": evidence_by_locator.get(
                    f"{assessment_locator}.normalized_margin"
                ),
            }
        )
    projected["evidence"] = {
        name: cell for name, cell in references.items() if cell is not None
    }
    derivation = observation.get("derivation")
    if assessment_locator and isinstance(derivation, dict):
        # Preserve the producer's operation with its operands. A duration alone
        # cannot distinguish expense coverage from net-burn runway.
        projected["derivation"] = {
            "operation": derivation.get("operation"),
            "expression": derivation.get("expression"),
            "inputs": {
                name: evidence_by_locator.get(
                    f"{assessment_locator}.observation.derivation.inputs.{name}"
                )
                for name in derivation.get("inputs") or {}
            },
        }
    return projected


def _goal_projection(
    *,
    goal: dict[str, Any],
    goal_locator: str,
    evidence_by_locator: dict[str, dict[str, str]],
) -> dict[str, Any]:
    definition = goal.get("definition")
    definition = definition if isinstance(definition, dict) else {}
    assessment = goal.get("assessment")
    assessment = assessment if isinstance(assessment, dict) else {}
    assessment_rows = assessment.get("factors")
    assessment_rows = assessment_rows if isinstance(assessment_rows, list) else []
    assessed = {
        str(item.get("factor_rule_id")): (index, item)
        for index, item in enumerate(assessment_rows)
        if isinstance(item, dict)
    }
    factors: list[dict[str, Any]] = []
    for factor_index, factor in enumerate(definition.get("factors") or []):
        if not isinstance(factor, dict):
            continue
        assessment_match = assessed.get(str(factor.get("id") or ""))
        factors.append(
            _goal_factor_projection(
                factor=factor,
                factor_locator=f"{goal_locator}.definition.factors.{factor_index}",
                assessment=assessment_match[1] if assessment_match else None,
                assessment_locator=(
                    f"{goal_locator}.assessment.factors.{assessment_match[0]}"
                    if assessment_match
                    else None
                ),
                evidence_by_locator=evidence_by_locator,
            )
        )
        factors[-1]["is_weakest"] = str(factor.get("id")) == str(
            assessment.get("weakest_factor_rule_id")
        )
    funding_plan = definition.get("funding_plan")
    funding_plan_projection = None
    if isinstance(funding_plan, dict):
        funding_plan_projection = {
            "currency": funding_plan.get("currency"),
            "target": evidence_by_locator.get(
                f"{goal_locator}.definition.funding_plan.target_amount"
            ),
        }
    funding = goal.get("funding")
    funding_projection = None
    if isinstance(funding, dict):
        account = funding.get("funding_account")
        account = account if isinstance(account, dict) else {}
        funding_projection = {
            "funding_mode": evidence_by_locator.get(
                f"{goal_locator}.funding.funding_mode"
            ),
            "status": evidence_by_locator.get(f"{goal_locator}.funding.status"),
            "availability": evidence_by_locator.get(
                f"{goal_locator}.funding.availability"
            ),
            "as_of": funding.get("as_of"),
            "evaluator_version": funding.get("evaluator_version"),
            "include_account_balance": evidence_by_locator.get(
                f"{goal_locator}.funding.include_account_balance"
            ),
            "account_id": evidence_by_locator.get(
                f"{goal_locator}.funding.funding_account.id"
            ),
            "account_name": evidence_by_locator.get(
                f"{goal_locator}.funding.funding_account.name"
            ),
            "currency": evidence_by_locator.get(
                f"{goal_locator}.funding.funding_account.currency_code"
            ),
            "is_virtual": evidence_by_locator.get(
                f"{goal_locator}.funding.funding_account.is_virtual"
            ),
            "evidence": {
                name: cell
                for name, cell in {
                    "target": evidence_by_locator.get(
                        f"{goal_locator}.definition.funding_plan.target_amount"
                    ),
                    "current": evidence_by_locator.get(
                        f"{goal_locator}.funding.current_amount"
                    ),
                    "attributed_contributions": evidence_by_locator.get(
                        f"{goal_locator}.funding.attributed_amount"
                    ),
                    "account_total_balance": evidence_by_locator.get(
                        f"{goal_locator}.funding.funding_account.current_balance"
                    ),
                }.items()
                if cell is not None
            },
        }
    return {
        "goal_id": goal.get("id"),
        "title": evidence_by_locator.get(
            f"{goal_locator}.definition.title", definition.get("title")
        ),
        "purpose": evidence_by_locator.get(
            f"{goal_locator}.definition.purpose", definition.get("purpose")
        ),
        "priority": evidence_by_locator.get(
            f"{goal_locator}.definition.priority", definition.get("priority")
        ),
        "effective_from": evidence_by_locator.get(
            f"{goal_locator}.definition.effective_from",
            definition.get("effective_from"),
        ),
        "definition_revision_id": definition.get("id"),
        "lifecycle_state": evidence_by_locator.get(
            f"{goal_locator}.lifecycle_state", goal.get("lifecycle_state")
        ),
        "allowed_lifecycle_targets": goal.get("allowed_lifecycle_targets"),
        "health": evidence_by_locator.get(f"{goal_locator}.assessment.health"),
        "completeness": evidence_by_locator.get(
            f"{goal_locator}.assessment.completeness"
        ),
        "assessment_availability": evidence_by_locator.get(
            f"{goal_locator}.assessment.availability"
        ),
        "data_as_of": assessment.get("data_as_of"),
        "assessed_at": assessment.get("assessed_at"),
        "evaluator_version": assessment.get("evaluator_version"),
        "weakest_factor_rule_id": evidence_by_locator.get(
            f"{goal_locator}.assessment.weakest_factor_rule_id"
        ),
        "factors": factors,
        "funding_plan": funding_plan_projection,
        "funding": funding_projection,
    }


def _goal_health_input_projection(
    *,
    point: dict[str, Any],
    point_locator: str,
    factor_rule_id: Any,
    evidence_by_locator: dict[str, dict[str, str]],
) -> dict[str, Any] | None:
    """Return categorical identity for a weakest factor without numeric detail."""

    expected_rule_id = str(factor_rule_id or "").strip()
    if not expected_rule_id:
        return None
    for input_index, health_input in enumerate(point.get("health_inputs") or []):
        if not isinstance(health_input, dict):
            continue
        if str(health_input.get("factor_rule_id") or "") != expected_rule_id:
            continue
        input_locator = f"{point_locator}.health_inputs.{input_index}"
        return {
            "factor_rule_id": evidence_by_locator.get(
                f"{input_locator}.factor_rule_id"
            ),
            "metric_key": evidence_by_locator.get(f"{input_locator}.metric_key"),
            "health": evidence_by_locator.get(f"{input_locator}.health"),
            "availability": evidence_by_locator.get(f"{input_locator}.availability"),
        }
    return None


def project_goal_result_for_model(output: Any) -> Any:
    """Retain Goal state semantics while exposing quantities only by evidence ref."""

    if not isinstance(output, dict):
        return output
    projected = _base_projection(output)
    freshness = output.get("freshness")
    if isinstance(freshness, dict):
        projected["freshness"] = {
            key: freshness.get(key)
            for key in ("status", "as_of", "captured_at", "evaluator_version")
        }
    query_scope = output.get("query_scope")
    if isinstance(query_scope, dict):
        projected["query_scope"] = {
            key: query_scope.get(key)
            for key in (
                "goal_id",
                "goal_ids",
                "as_of",
                "start_date",
                "end_date",
                "timezone",
                "arguments",
            )
            if query_scope.get(key) is not None
        }
    evidence_by_locator = _locator_index(_materialized_evidence(output))
    tool_name = str(output.get("tool_name") or "")
    if tool_name == "goal_factor_catalog_read":
        projected["catalog_version"] = output.get("catalog_version")
        projected["factors"] = [
            {
                key: factor.get(key)
                for key in (
                    "key",
                    "label",
                    "unit_kind",
                    "direction",
                    "supported_scopes",
                    "supported_windows",
                    "description",
                    "measure",
                    "aggregation",
                    "historical_resolver",
                    "partial_period_policy",
                    "evaluator_version",
                )
                if factor.get(key) is not None
            }
            for factor in output.get("factors") or []
            if isinstance(factor, dict)
        ]
        return projected
    if tool_name == "goal_portfolio_read":
        projected["total"] = evidence_by_locator.get("total")
        projected["health_goal_total"] = evidence_by_locator.get("health_goal_total")
        projected["health_counts"] = {
            state: evidence_by_locator.get(f"health_counts.{state}")
            for state in ("healthy", "at_risk", "critical", "unknown")
        }
        projected["goals"] = [
            _goal_projection(
                goal=goal,
                goal_locator=f"goals.{index}",
                evidence_by_locator=evidence_by_locator,
            )
            for index, goal in enumerate(output.get("goals") or [])
            if isinstance(goal, dict)
        ]
        return projected
    if tool_name == "goal_health_series_read":
        series_projection: list[dict[str, Any]] = []
        requested_keys = (
            (query_scope.get("arguments") or {}).get("factor_keys")
            if isinstance(query_scope, dict)
            and isinstance(query_scope.get("arguments"), dict)
            else None
        )
        requested_keys = (
            [str(key) for key in requested_keys]
            if isinstance(requested_keys, list) and requested_keys
            else None
        )
        health_rank = {"healthy": 0, "unknown": 1, "at_risk": 2, "critical": 3}
        for series_index, series_item in enumerate(output.get("series") or []):
            if not isinstance(series_item, dict):
                continue
            raw_points = [
                point
                for point in series_item.get("points") or []
                if isinstance(point, dict)
            ]
            factor_identities: list[tuple[str, str]] = []
            seen_identities: set[str] = set()
            for point in raw_points:
                for factor in point.get("factor_rules") or []:
                    if not isinstance(factor, dict):
                        continue
                    metric_key = str(factor.get("metric_key") or "")
                    identity_key = str(factor.get("identity_key") or "")
                    if (
                        not identity_key
                        or identity_key in seen_identities
                        or (
                            requested_keys is not None
                            and metric_key not in requested_keys
                        )
                    ):
                        continue
                    seen_identities.add(identity_key)
                    factor_identities.append((identity_key, metric_key))

            health_runs: list[dict[str, Any]] = []
            factor_summaries = {
                identity_key: {
                    "identity_key": identity_key,
                    "metric_key": metric_key,
                    "start": None,
                    "latest": None,
                    "worst": None,
                    "threshold_revision_steps": [],
                    "_threshold_signature": None,
                    "_worst_health_rank": None,
                }
                for identity_key, metric_key in factor_identities
            }
            for point_index, point in enumerate(series_item.get("points") or []):
                if not isinstance(point, dict):
                    continue
                point_locator = f"series.{series_index}.points.{point_index}"
                point_health = str(point.get("health") or "unknown")
                point_health_evidence = evidence_by_locator.get(
                    f"{point_locator}.health"
                )
                point_completeness = str(point.get("completeness") or "unknown")
                point_completeness_evidence = evidence_by_locator.get(
                    f"{point_locator}.completeness"
                )
                point_availability = str(point.get("availability") or "unavailable")
                point_availability_evidence = evidence_by_locator.get(
                    f"{point_locator}.availability"
                )
                point_weakest_rule_id = str(point.get("weakest_factor_rule_id") or "")
                point_weakest_rule_evidence = evidence_by_locator.get(
                    f"{point_locator}.weakest_factor_rule_id"
                )
                point_weakest_factor = _goal_health_input_projection(
                    point=point,
                    point_locator=point_locator,
                    factor_rule_id=point_weakest_rule_id,
                    evidence_by_locator=evidence_by_locator,
                )
                point_state_signature = (
                    point_health,
                    point_completeness,
                    point_availability,
                    point_weakest_rule_id,
                )
                if (
                    health_runs
                    and health_runs[-1]["_state_signature"] == point_state_signature
                ):
                    health_runs[-1]["period_end"] = point.get("period_end")
                    health_runs[-1]["health"] = point_health_evidence
                    health_runs[-1]["completeness"] = point_completeness_evidence
                    health_runs[-1]["availability"] = point_availability_evidence
                    health_runs[-1]["weakest_factor_rule_id"] = (
                        point_weakest_rule_evidence
                    )
                    health_runs[-1]["weakest_factor"] = point_weakest_factor
                else:
                    health_runs.append(
                        {
                            "health": point_health_evidence,
                            "completeness": point_completeness_evidence,
                            "availability": point_availability_evidence,
                            "weakest_factor_rule_id": point_weakest_rule_evidence,
                            "weakest_factor": point_weakest_factor,
                            "_state_signature": point_state_signature,
                            "period_start": point.get("period_start"),
                            "period_end": point.get("period_end"),
                        }
                    )
                assessment_rows = point.get("factors")
                assessment_rows = (
                    assessment_rows if isinstance(assessment_rows, list) else []
                )
                assessed = {
                    str(item.get("factor_rule_id")): (index, item)
                    for index, item in enumerate(assessment_rows)
                    if isinstance(item, dict)
                }
                rules_by_identity = {
                    str(factor.get("identity_key") or ""): (factor_index, factor)
                    for factor_index, factor in enumerate(
                        point.get("factor_rules") or []
                    )
                    if isinstance(factor, dict)
                }
                for identity_key, summary in factor_summaries.items():
                    rule_match = rules_by_identity.get(identity_key)
                    if rule_match is None:
                        continue
                    factor_index, factor = rule_match
                    assessment_match = assessed.get(str(factor.get("id") or ""))
                    assessment = assessment_match[1] if assessment_match else None
                    assessment_locator = (
                        f"series.{series_index}.points.{point_index}."
                        f"factors.{assessment_match[0]}"
                        if assessment_match
                        else None
                    )
                    projected_factor = _goal_factor_projection(
                        factor=factor,
                        factor_locator=(
                            f"series.{series_index}.points.{point_index}."
                            f"factor_rules.{factor_index}"
                        ),
                        assessment=assessment,
                        assessment_locator=assessment_locator,
                        evidence_by_locator=evidence_by_locator,
                    )
                    factor_point = {
                        "period_end": point.get("period_end"),
                        "definition_revision_id": point.get("definition_revision_id"),
                        "identity_key": projected_factor.get("identity_key"),
                        "factor_rule_id": projected_factor.get("factor_rule_id"),
                        "enabled": projected_factor.get("enabled"),
                        "health": projected_factor.get("health"),
                        "availability": projected_factor.get("availability"),
                        "unavailable_reason": projected_factor.get(
                            "unavailable_reason"
                        ),
                        "period_state": projected_factor.get("period_state"),
                        "value_kind": projected_factor.get("value_kind"),
                        "special_state": projected_factor.get("special_state"),
                        "evidence": projected_factor.get("evidence"),
                    }
                    if assessment is not None:
                        if summary["start"] is None:
                            summary["start"] = factor_point
                        summary["latest"] = factor_point
                        assessment_health = str(assessment.get("health") or "unknown")
                        assessment_rank = health_rank.get(assessment_health, 1)
                        if (
                            summary["_worst_health_rank"] is None
                            or assessment_rank > summary["_worst_health_rank"]
                        ):
                            summary["worst"] = factor_point
                            summary["_worst_health_rank"] = assessment_rank

                    threshold_signature = (
                        bool(factor.get("enabled", True)),
                        factor.get("direction"),
                        str(factor.get("healthy_boundary")),
                        str(factor.get("critical_boundary")),
                        str(factor.get("window")),
                        factor.get("health_effect"),
                        factor.get("presentation_role"),
                    )
                    if threshold_signature != summary["_threshold_signature"]:
                        summary["_threshold_signature"] = threshold_signature
                        evidence = projected_factor.get("evidence") or {}
                        summary["threshold_revision_steps"].append(
                            {
                                "effective_period": evidence_by_locator.get(
                                    f"series.{series_index}.points."
                                    f"{point_index}.definition_effective_from"
                                ),
                                "definition_revision_id": point.get(
                                    "definition_revision_id"
                                ),
                                "factor_rule_id": factor.get("id"),
                                "enabled": bool(factor.get("enabled", True)),
                                "direction": factor.get("direction"),
                                "healthy_boundary": evidence.get("healthy_boundary"),
                                "critical_boundary": evidence.get("critical_boundary"),
                            }
                        )
            compact_factors: list[dict[str, Any]] = []
            for summary in factor_summaries.values():
                summary.pop("_threshold_signature", None)
                summary.pop("_worst_health_rank", None)
                compact_factors.append(summary)
            for run in health_runs:
                run.pop("_state_signature", None)
            last_point = raw_points[-1] if raw_points else None
            current_weakest_factor = (
                _goal_health_input_projection(
                    point=last_point,
                    point_locator=(
                        f"series.{series_index}.points.{len(raw_points) - 1}"
                    ),
                    factor_rule_id=series_item.get("weakest_factor_rule_id"),
                    evidence_by_locator=evidence_by_locator,
                )
                if last_point is not None
                else None
            )
            series_projection.append(
                {
                    "goal_id": series_item.get("goal_id"),
                    "title": series_item.get("title"),
                    "priority": series_item.get("priority"),
                    "lifecycle_state": series_item.get("lifecycle_state"),
                    "current_or_last": {
                        "health": evidence_by_locator.get(
                            f"series.{series_index}.current_or_last_health"
                        ),
                        "weakest_factor_rule_id": evidence_by_locator.get(
                            f"series.{series_index}.weakest_factor_rule_id"
                        ),
                        "weakest_factor": current_weakest_factor,
                    },
                    "history_summary": {
                        "grain": series_item.get("grain") or output.get("grain"),
                        "point_count": evidence_by_locator.get(
                            f"series.{series_index}.point_count"
                        ),
                        "period_start": (
                            raw_points[0].get("period_start") if raw_points else None
                        ),
                        "period_end": (
                            raw_points[-1].get("period_end") if raw_points else None
                        ),
                        "health_runs": health_runs,
                        "requested_factor_keys": requested_keys,
                        "factors": compact_factors,
                    },
                }
            )
        projected["series"] = series_projection
        return projected

    raw_goals = output.get("goals")
    if isinstance(raw_goals, list):
        projected["goals"] = [
            _goal_projection(
                goal=goal,
                goal_locator=f"goals.{index}",
                evidence_by_locator=evidence_by_locator,
            )
            for index, goal in enumerate(raw_goals)
            if isinstance(goal, dict)
        ]
        return projected
    goal = output.get("goal")
    projected["found"] = bool(output.get("found"))
    projected["goal"] = (
        _goal_projection(
            goal=goal,
            goal_locator="goal",
            evidence_by_locator=evidence_by_locator,
        )
        if isinstance(goal, dict)
        else None
    )
    return projected


def project_budget_plan_for_model(output: Any) -> Any:
    """Project an authored plan once per scope, with refs on metric cells."""

    if not isinstance(output, dict):
        return output
    projected = _base_projection(output)
    projected["scope"] = {
        "month": output.get("month"),
        "as_of": (output.get("query_scope") or {}).get("as_of")
        if isinstance(output.get("query_scope"), dict)
        else None,
        "currency": output.get("currency"),
        "source_type": output.get("source_type"),
        "effective_month": output.get("effective_month"),
        "source_revision": output.get("source_revision"),
        "scope_fingerprint": output.get("scope_fingerprint"),
    }
    if output.get("availability") != "available":
        projected["unavailable_reason"] = output.get("unavailable_reason")
        return projected

    index = _metric_index(_materialized_evidence(output))
    projected["totals"] = _selected_metrics(
        index,
        entity_scope="budget_plan",
        names={
            "total_amount": "budget",
            "allocated_amount": "category_allocated",
            "tag_allocated_amount": "tag_allocated",
            "unallocated_amount": "unallocated",
        },
    )
    categories: list[dict[str, Any]] = []
    for item in output.get("categories") or []:
        if not isinstance(item, dict):
            continue
        category_id = str(item.get("category_id") or "").strip()
        categories.append(
            {
                "category_id": category_id,
                "name": index.get(
                    (f"category:{category_id}", "category_name"),
                    item.get("category_name"),
                ),
                "metrics": _selected_metrics(
                    index,
                    entity_scope=f"category:{category_id}",
                    names={"allocated_amount": "budget"},
                ),
            }
        )
    projected["categories"] = categories

    tags: list[dict[str, Any]] = []
    for item in output.get("tags") or []:
        if not isinstance(item, dict):
            continue
        tag = str(item.get("tag") or "").strip()
        entity_scope = next(
            (
                scope
                for scope, measure in index
                if measure == "allocated_amount"
                and scope.startswith("budget_tag:")
                and scope.removeprefix("budget_tag:").casefold() == tag.casefold()
            ),
            f"budget_tag:{tag}",
        )
        tags.append(
            {
                "tag": index.get((entity_scope, "tag"), tag),
                "metrics": _selected_metrics(
                    index,
                    entity_scope=entity_scope,
                    names={"allocated_amount": "budget"},
                ),
            }
        )
    projected["tags"] = tags
    return projected


_EXECUTION_CORE = {
    "allocated_amount": "budget",
    "spent": "spent",
    "remaining": "remaining",
    "utilization_pct": "utilization",
}
_EXECUTION_DETAIL = {
    "period_daily_budget_amount": "planned_daily_budget",
    "daily_budget_amount": "remaining_daily_budget",
    "allocation_pct": "allocation_share",
    "overspend_amount": "overspend_amount",
    "overspend_pct": "overspend_pct",
}


def _execution_status(item: dict[str, Any]) -> str:
    forecast = item.get("forecast") or {}
    pace = forecast.get("pace") or {}
    return pace.get("health") or "unknown"


def _project_execution_scopes(
    *,
    values: Any,
    index: dict[tuple[str, str], dict[str, str]],
    kind: str,
    focus: set[str],
) -> list[dict[str, Any]]:
    if not isinstance(values, list):
        return []
    spend_rank = sorted(
        (
            (float(item.get("spent") or 0), position)
            for position, item in enumerate(values)
            if isinstance(item, dict)
        ),
        reverse=True,
    )
    top_positions = {position for _amount, position in spend_rank[:3]}
    projected: list[dict[str, Any]] = []
    for position, item in enumerate(values):
        if not isinstance(item, dict):
            continue
        if kind == "category":
            scope_id = str(item.get("category_id") or "").strip()
            entity_scope = f"category:{scope_id}"
            identity = {
                "category_id": scope_id,
                "name": index.get(
                    (entity_scope, "category_name"), item.get("category_name")
                ),
            }
            is_focused = (
                scope_id.casefold() in focus
                or str(item.get("category_name") or "").strip().casefold() in focus
            )
        else:
            scope_id = str(item.get("tag") or "").strip()
            entity_scope = next(
                (
                    scope
                    for scope, measure in index
                    if measure == "allocated_amount"
                    and scope.startswith("budget_tag:")
                    and scope.removeprefix("budget_tag:").casefold()
                    == scope_id.casefold()
                ),
                f"budget_tag:{scope_id}",
            )
            identity = {"tag": index.get((entity_scope, "tag"), scope_id)}
            is_focused = scope_id.casefold() in focus
        status = _execution_status(item)
        reasons = []
        if status in {"watch", "at_risk", "critical", "exhausted"}:
            reasons.append(status)
        if position in top_positions:
            reasons.append("top_spend")
        if is_focused:
            reasons.append("requested_focus")
        names = dict(_EXECUTION_CORE)
        if reasons:
            names.update(_EXECUTION_DETAIL)
        projected.append(
            {
                **identity,
                "status": status,
                "attention_reasons": reasons,
                "metrics": _selected_metrics(
                    index,
                    entity_scope=entity_scope,
                    names=names,
                ),
            }
        )
    return projected


def _bound_execution_scopes(
    rows: list[dict[str, Any]], *, limit: int, identity_keys: tuple[str, ...]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if len(rows) <= limit:
        return rows, []
    ranked = sorted(
        enumerate(rows),
        key=lambda pair: (bool(pair[1].get("attention_reasons")), -pair[0]),
        reverse=True,
    )
    kept_positions = {position for position, _row in ranked[:limit]}
    kept = [row for position, row in enumerate(rows) if position in kept_positions]
    index = [
        {key: row.get(key) for key in identity_keys if row.get(key) is not None}
        for position, row in enumerate(rows)
        if position not in kept_positions
    ]
    return kept, index


def project_budget_execution_for_model(output: Any) -> Any:
    """Project execution facts and the same server health used by product surfaces."""

    if not isinstance(output, dict):
        return output
    projected = _base_projection(output)
    projected["scope"] = {
        "month": output.get("month"),
        "as_of": output.get("as_of_date"),
        "currency": output.get("currency"),
        "source_revision": output.get("source_revision"),
        "scope_fingerprint": output.get("scope_fingerprint"),
    }
    if output.get("availability") != "available":
        projected["unavailable_reason"] = output.get("unavailable_reason")
        return projected

    projected["health"] = (output.get("pace") or {}).get("health", "unknown")
    index = _metric_index(_materialized_evidence(output))
    raw_focus = output.get("projection_focus")
    raw_focus = raw_focus if isinstance(raw_focus, dict) else {}
    category_focus = {
        str(value).strip().casefold()
        for key in ("category_ids", "category_names")
        for value in raw_focus.get(key) or []
        if str(value).strip()
    }
    tag_focus = {
        str(value).strip().casefold()
        for value in raw_focus.get("tags") or []
        if str(value).strip()
    }
    projected["totals"] = _selected_metrics(
        index,
        entity_scope="budget_plan",
        names={
            **_EXECUTION_CORE,
            "total_amount": "budget",
            "period_daily_budget_amount": "planned_daily_budget",
            "daily_budget_amount": "remaining_daily_budget",
            "period_day_count": "period_days",
            "elapsed_day_count": "elapsed_days",
            "remaining_day_count": "remaining_days",
        },
    )
    category_rows = _project_execution_scopes(
        values=output.get("categories"),
        index=index,
        kind="category",
        focus=category_focus,
    )
    tag_rows = _project_execution_scopes(
        values=output.get("tags"), index=index, kind="tag", focus=tag_focus
    )
    projected["categories"], category_index = _bound_execution_scopes(
        category_rows,
        limit=_MAX_EXECUTION_CATEGORIES,
        identity_keys=("category_id", "name"),
    )
    projected["tags"], tag_index = _bound_execution_scopes(
        tag_rows,
        limit=_MAX_EXECUTION_TAGS,
        identity_keys=("tag",),
    )
    if category_index:
        projected["category_scope_index"] = category_index
    if tag_index:
        projected["tag_scope_index"] = tag_index
    return projected


def _project_bound_fields(value: Any, path: str, locators: dict[str, Any]) -> Any:
    if path in locators:
        return locators[path]
    if isinstance(value, dict):
        return {
            key: _project_bound_fields(child, f"{path}.{key}", locators)
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [
            _project_bound_fields(child, f"{path}.{idx}", locators)
            for idx, child in enumerate(value)
        ]
    return value


def project_subscriptions_for_model(output: Any) -> Any:
    """Group each recurring charge ref with its subscription cadence."""

    if not isinstance(output, dict):
        return output
    evidence = _materialized_evidence(output)
    index = _metric_index(evidence)
    locators = _locator_index(evidence)

    subscriptions: list[dict[str, Any]] = []
    for position, item in enumerate(output.get("subscriptions") or []):
        if not isinstance(item, dict):
            continue
        subscription_id = str(item.get("id") or "").strip()
        subscriptions.append(
            {
                # Both search and summary use the same charge evidence. Keep
                # producer-owned state and schedule beside it: absence from a
                # simplified amount view must not imply an active commitment.
                **{
                    key: _project_bound_fields(
                        value, f"subscriptions.{position}.{key}", locators
                    )
                    for key, value in item.items()
                    if key
                    not in {
                        "id",
                        "amount",
                        "currency",
                        "frequency",
                        # These exact keys already occur in occurrence_bindings,
                        # alongside the posted transaction identity.
                        "posted_occurrence_keys",
                    }
                },
                "subscription_id": subscription_id,
                "frequency": locators.get(
                    f"subscriptions.{position}.frequency",
                    locators.get(
                        f"subscriptions.{position}.schedule.frequency",
                        item.get("frequency")
                        or (item.get("schedule") or {}).get("frequency"),
                    ),
                ),
                "current_charge": index.get(
                    (
                        f"subscription:{subscription_id}",
                        "subscription_recurring_charge",
                    )
                ),
            }
        )

    duplicate_groups: list[dict[str, Any]] = []
    for group in output.get("duplicate_groups") or []:
        if not isinstance(group, dict):
            continue
        duplicate_groups.append(
            {
                "group_id": group.get("group_id"),
                "reason": group.get("reason"),
                "subscription_ids": [
                    item.get("id")
                    for item in group.get("subscriptions") or []
                    if isinstance(item, dict)
                ],
            }
        )
    return {
        "tool_name": output.get("tool_name"),
        "summary_text": (
            output.get("summary_text")
            or "Recurring subscription records were retrieved from the ledger."
        ),
        "availability": "available",
        "scope": output.get("query_scope")
        or {
            "active_only": output.get("active_only"),
            "as_of": output.get("as_of"),
            "query": output.get("query"),
        },
        "count": locators.get("count"),
        "state_counts": {
            state: locators[f"state_counts.{state}"]
            for state in output.get("state_counts", {})
        },
        "frequency_currency_totals": [
            _project_bound_fields(
                group, f"frequency_currency_totals.{position}", locators
            )
            for position, group in enumerate(
                output.get("frequency_currency_totals") or []
            )
        ],
        "subscriptions": subscriptions,
        "duplicate_groups": duplicate_groups,
    }


def project_transactions_query_for_model(output: Any) -> Any:
    """Keep every producer-owned transaction field addressable in normal prose."""

    if not isinstance(output, dict):
        return output
    match_set_complete = transaction_query_covers_match_set(output)
    materialized_evidence = _materialized_evidence(output)
    locators = _locator_index(materialized_evidence)
    records, record_key_by_position = _authoring_record_index(materialized_evidence)

    # Keep full provenance in the captured result. These fields repeat the
    # row identity, flags and schema meaning already present in this view.
    def compact_cell(cell):
        return {
            key: value
            for key, value in cell.items()
            if key
            in {
                "ref",
                "value",
                "value_marker",
                "citation_marker",
                "field_id",
                "label",
                "datatype",
                "field_label",
                "unit",
                "currency",
                "dimension",
                "per_unit",
                "measure",
                "aggregation",
                "scenario_id",
            }
        }

    locators = {key: compact_cell(cell) for key, cell in locators.items()}
    records = {
        key: {
            "fields": [
                {
                    name: value
                    for name, value in compact_cell(cell).items()
                    if name not in {"label", "field_label"}
                }
                for cell in record["fields"]
            ]
        }
        for key, record in records.items()
    }
    query_scope = output.get("query_scope")
    query_scope = query_scope if isinstance(query_scope, dict) else {}
    projected = {
        "tool_name": output.get("tool_name"),
        "summary_text": output.get("summary_text")
        or "Ledger transactions were queried.",
        "availability": output.get("availability"),
        "scope": {
            "as_of": query_scope.get("as_of"),
            "start_date": query_scope.get("start_date"),
            "end_date": query_scope.get("end_date"),
            "transaction_types": query_scope.get("transaction_types"),
            "text_query": query_scope.get("text_query"),
            "text_match": query_scope.get("text_match"),
            "sort_by": query_scope.get("sort_by"),
            "sort_direction": query_scope.get("sort_direction"),
            "query_fingerprint": query_scope.get("query_fingerprint"),
            "scope_fingerprint": output.get("scope_fingerprint"),
            "source_revision": output.get("source_revision"),
        },
        "filters": {
            "account_ids_any": query_scope.get("account_ids_any"),
            "category_ids_any": query_scope.get("category_ids_any"),
            "tags_any": query_scope.get("tags_any"),
            "currencies_any": query_scope.get("currencies_any"),
            "currencies_exclude": query_scope.get("currencies_exclude"),
            "amount_min": query_scope.get("amount_min"),
            "amount_max": query_scope.get("amount_max"),
            "exclude_from_ei": query_scope.get("exclude_from_ei"),
            "exclude_from_budget": query_scope.get("exclude_from_budget"),
        },
        "query_adjustments": output.get("query_adjustments") or [],
        "matched_count": locators.get("matched_count"),
        "activity_dates": {
            "dates": [
                locators.get(f"distinct_transaction_dates.{position}")
                for position, _date in enumerate(
                    output.get("distinct_transaction_dates") or []
                )
                if locators.get(f"distinct_transaction_dates.{position}") is not None
            ],
            "count": locators.get("distinct_transaction_date_count"),
        },
        "period_totals": [
            {
                "period": total.get("period"),
                "currency": total.get("currency"),
                "amount": locators.get(f"returned_period_totals.{position}.amount"),
                **(
                    {
                        "reporting_amount": locators.get(
                            f"returned_period_totals.{position}.reporting_amount.amount"
                        )
                    }
                    if total.get("reporting_amount") is not None
                    and total["currency"] != total["reporting_amount"]["currency"]
                    else {}
                ),
                "count": locators.get(f"returned_period_totals.{position}.count"),
                "completeness": (
                    "complete_match_set" if match_set_complete else "returned_page_only"
                ),
            }
            for position, total in enumerate(output.get("returned_period_totals") or [])
            if isinstance(total, dict)
        ],
        "date_totals": [
            {
                "transaction_date": total.get("transaction_date"),
                "currency": total.get("currency"),
                "amount": locators.get(f"returned_date_totals.{position}.amount"),
                **(
                    {
                        "reporting_amount": locators.get(
                            f"returned_date_totals.{position}.reporting_amount.amount"
                        )
                    }
                    if total.get("reporting_amount") is not None
                    and total["currency"] != total["reporting_amount"]["currency"]
                    else {}
                ),
                "count": locators.get(f"returned_date_totals.{position}.count"),
                "completeness": (
                    "complete_match_set" if match_set_complete else "returned_page_only"
                ),
            }
            for position, total in enumerate(output.get("returned_date_totals") or [])
            if isinstance(total, dict)
        ],
        "pagination": {
            "cursor_offset": query_scope["cursor_offset"],
            "returned_count": locators.get("returned_count"),
            "has_more": output.get("has_more"),
            "next_cursor": output.get("next_cursor"),
            "continuation_tool": "ledger_transactions_query",
        },
        "items": [
            {
                "transaction_id": item.get("transaction_id"),
                "journal_entry_id": item.get("journal_entry_id"),
                "entry_kind": item.get("entry_kind"),
                "transaction_type": item.get("transaction_type"),
                "exclude_from_ei": item.get("exclude_from_ei"),
                "exclude_from_budget": item.get("exclude_from_budget"),
                "subscription_id": item.get("subscription_id"),
                "subscription_name": item.get("subscription_name"),
                "installment_kind": item.get("installment_kind"),
                "installment_plan_id": item.get("installment_plan_id"),
                "installment_source_plan_ids": item.get(
                    "installment_source_plan_ids", []
                ),
                "installment_payment_number": locators.get(
                    f"items.{position}.installment_payment_number"
                ),
                "installment_payments_total": locators.get(
                    f"items.{position}.installment_payments_total"
                ),
                "record": records.get(record_key_by_position.get(position, "")),
                "currency": item.get("currency"),
                **(
                    {
                        "reporting_amount": locators.get(
                            f"items.{position}.reporting_amount.amount"
                        )
                    }
                    if item.get("reporting_amount") is not None
                    and item["currency"] != item["reporting_amount"]["currency"]
                    else {}
                ),
                "category": item.get("category"),
                "category_id": item.get("category_id"),
                "account_id": item.get("account_id"),
                "account_name": locators.get(f"items.{position}.account_name"),
                "card_network": item.get("card_network"),
                "card_last4": item.get("card_last4"),
                **(
                    {}
                    if position in record_key_by_position
                    else {
                        "description": locators.get(f"items.{position}.description"),
                        "transaction_date": locators.get(
                            f"items.{position}.transaction_date"
                        ),
                        "amount": locators.get(f"items.{position}.amount"),
                    }
                ),
            }
            for position, item in enumerate(output.get("items") or [])
            if isinstance(item, dict)
        ],
    }
    if not output.get("include_items", True):
        projected.pop("items")

    # Omitted optional metadata means absent, not false: retain explicit exclusion
    # flags and every requested record/value while dropping empty envelopes.
    def populated(value):
        if isinstance(value, dict):
            return {
                key: populated(child)
                for key, child in value.items()
                if child is not None and child != [] and child != {}
            }
        if isinstance(value, list):
            return [populated(child) for child in value]
        return value

    return populated(projected)


def project_merchant_spending_summary_for_model(output: Any) -> Any:
    """Expose canonical merchant aggregates through attributable value cells."""

    if not isinstance(output, dict):
        return output
    locators = _locator_index(_materialized_evidence(output))
    raw_merchants = [
        item for item in output.get("merchants") or [] if isinstance(item, dict)
    ]

    def project_item(
        item: dict[str, Any],
        *,
        locator_root: str,
    ) -> dict[str, Any]:
        return {
            "rank": locators.get(f"{locator_root}.rank"),
            "merchant_key": item.get("merchant_key"),
            "merchant": locators.get(f"{locator_root}.merchant", item.get("merchant")),
            "currency": item.get("currency"),
            "total_amount": locators.get(f"{locator_root}.total_amount"),
            "transaction_count": locators.get(f"{locator_root}.transaction_count"),
            "average_amount": locators.get(f"{locator_root}.average_amount"),
            "minimum_amount": locators.get(f"{locator_root}.minimum_amount"),
            "maximum_amount": locators.get(f"{locator_root}.maximum_amount"),
            "first_transaction_date": locators.get(
                f"{locator_root}.first_transaction_date"
            ),
            "last_transaction_date": locators.get(
                f"{locator_root}.last_transaction_date"
            ),
            "is_repeated": locators.get(
                f"{locator_root}.is_repeated", item.get("is_repeated")
            ),
        }

    merchants = []
    for position, item in enumerate(raw_merchants):
        merchants.append(
            project_item(
                item,
                locator_root=f"merchants.{position}",
            )
        )
    return {
        "tool_name": output.get("tool_name"),
        "summary_text": output.get("summary_text")
        or "Merchant spending was aggregated on the server.",
        "availability": output.get("availability"),
        "scope": output.get("query_scope"),
        "matched_transaction_count": locators.get("matched_transaction_count"),
        "merchant_count": locators.get("merchant_count"),
        "returned_merchant_count": locators.get("returned_merchant_count"),
        "has_more": output.get("has_more"),
        "next_cursor": output.get("next_cursor"),
        "excluded_unidentified_count": locators.get("excluded_unidentified_count"),
        "currency_totals": [
            {
                "currency": item.get("currency"),
                "amount": locators.get(f"currency_totals.{position}.amount"),
                "count": locators.get(f"currency_totals.{position}.count"),
            }
            for position, item in enumerate(output.get("currency_totals") or [])
            if isinstance(item, dict)
        ],
        "merchants": merchants,
    }


def project_categories_read_for_model(output: Any) -> Any:
    """Keep category IDs for actions and source refs for category facts."""
    if not isinstance(output, dict):
        return output
    locators = _locator_index(_materialized_evidence(output))
    return {
        **{
            key: value
            for key, value in output.items()
            if key not in {"items", "evidence"}
        },
        "total": locators.get("total", output.get("total")),
        "items": [
            {
                key: locators.get(f"items.{index}.{key}", value)
                for key, value in item.items()
            }
            for index, item in enumerate(output.get("items") or [])
        ],
    }


def _account_financial_view(
    account: dict[str, Any], locators: dict[str, Any], *, prefix: str
) -> dict[str, Any]:
    """Preserve account balances alongside the separate statement payment state."""
    view = {
        "current_balance": locators.get(f"{prefix}.current_balance"),
        "unposted_installment_commitments": locators.get(
            f"{prefix}.installment_outstanding_amount"
        ),
    }
    if account.get("type") == "credit_card":
        view.update(
            {
                "statement_payment_status": locators.get(
                    f"{prefix}.statement_payment_status"
                ),
                "statement_lookup": {
                    "tool": "ledger_card_statement_read",
                    "arguments": {"account_id": account.get("id")},
                },
            }
        )
    return view


def project_account_snapshot_for_model(output: Any) -> Any:
    """Keep account identity beside the existing balance evidence ref."""

    if not isinstance(output, dict):
        return output
    account = output.get("account")
    account = account if isinstance(account, dict) else {}
    locators = _locator_index(_materialized_evidence(output))
    return {
        "tool_name": output.get("tool_name"),
        "summary_text": output.get("summary_text")
        or "The selected account snapshot was retrieved.",
        "availability": output.get("availability"),
        "query_scope": output.get("query_scope"),
        "account": {
            "id": account.get("id"),
            "name": locators.get("account.name", account.get("name")),
            "type": locators.get("account.type", account.get("type")),
            "account_role": locators.get(
                "account.account_role", account.get("account_role")
            ),
            "currency_code": locators.get(
                "account.currency_code", account.get("currency_code")
            ),
            "include_net_worth": locators.get(
                "account.include_net_worth", account.get("include_net_worth")
            ),
            "card_network": locators.get(
                "account.card_network", account.get("card_network")
            ),
            "last_activity_date": locators.get(
                "account.last_activity_date", account.get("last_activity_date")
            ),
            **_account_financial_view(account, locators, prefix="account"),
        },
        "activity_lookup": {
            "tool": "ledger_transactions_query",
            "account_ids_any": [account.get("id")] if account.get("id") else [],
            "instruction": (
                "Use ledger_transactions_query with this account ID for transaction "
                "history; this snapshot is the balance-and-metadata read."
            ),
        },
    }


def project_accounts_read_for_model(output: Any) -> Any:
    """Account inventory; the statement read owns billing and payment detail."""

    if not isinstance(output, dict):
        return output
    locators = _locator_index(_materialized_evidence(output))
    accounts: list[dict[str, Any]] = []
    for position, account in enumerate(output.get("accounts") or []):
        if not isinstance(account, dict):
            continue
        accounts.append(
            {
                "account_id": account.get("id"),
                "name": locators.get(f"accounts.{position}.name", account.get("name")),
                "type": locators.get(f"accounts.{position}.type", account.get("type")),
                "currency": locators.get(
                    f"accounts.{position}.currency_code", account.get("currency_code")
                ),
                "account_role": locators.get(
                    f"accounts.{position}.account_role", account.get("account_role")
                ),
                "liquidity_class": locators.get(
                    f"accounts.{position}.liquidity_class",
                    account.get("liquidity_class"),
                ),
                "debt_class": locators.get(
                    f"accounts.{position}.debt_class", account.get("debt_class")
                ),
                "include_net_worth": locators.get(
                    f"accounts.{position}.include_net_worth",
                    account.get("include_net_worth"),
                ),
                "is_system": locators.get(
                    f"accounts.{position}.is_system", account.get("is_system")
                ),
                "system_purpose": locators.get(
                    f"accounts.{position}.system_purpose", account.get("system_purpose")
                ),
                "managed_by_goal_id": account.get("managed_by_goal_id"),
                "card_network": locators.get(
                    f"accounts.{position}.card_network", account.get("card_network")
                ),
                "card_last4": locators.get(
                    f"accounts.{position}.card_last4", account.get("card_last4")
                ),
                "last_activity_date": locators.get(
                    f"accounts.{position}.last_activity_date",
                    account.get("last_activity_date"),
                ),
                "opening_balance_as_of": locators.get(
                    f"accounts.{position}.opening_balance_as_of",
                    account.get("opening_balance_as_of"),
                ),
                **_account_financial_view(
                    account, locators, prefix=f"accounts.{position}"
                ),
            }
        )
    return {
        "tool_name": output.get("tool_name"),
        "summary_text": output.get("summary_text") or "Ledger accounts were retrieved.",
        "count": locators.get("count"),
        "accounts": accounts,
        "query_scope": output.get("query_scope"),
    }


def _card_spending_progress_view(
    statement: dict[str, Any], locators: dict[str, Any], prefix: str
) -> Any:
    progress = statement.get("spending_progress")
    if not isinstance(progress, dict):
        return None
    return {
        field: locators.get(f"{prefix}.spending_progress.{field}")
        for field in (
            "credit_limit",
            "projected_due_date_amount",
            "daily_average_amount",
            "as_of_date",
            "exhaustion_date",
        )
    } | {"series_locator": f"{prefix}.spending_progress"}


def project_card_statement_for_model(output: Any) -> Any:
    """Only assistant-visible cycle records reach the evidence projection."""
    if not isinstance(output, dict):
        return output
    locators = _locator_index(_materialized_evidence(output))
    return {
        "tool_name": output.get("tool_name"),
        "summary_text": output.get("summary_text")
        or "Credit-card statements available to Chat retrieved.",
        "card_count": locators.get("count"),
        "visible_statement_count": locators.get("visible_statement_count"),
        "cards": [
            {
                **{
                    key: locators.get(f"cards.{i}.{key}", value)
                    for key, value in card.items()
                    if key
                    not in {
                        "statements",
                        "statement_payment_status",
                        "visible_statement_count",
                    }
                },
                "visible_statement_count": locators.get(
                    f"cards.{i}.visible_statement_count"
                ),
                "statement_payment_status": locators.get(
                    f"cards.{i}.statement_payment_status"
                ),
                "statements": [
                    {
                        **{
                            key: locators.get(f"cards.{i}.statements.{j}.{key}", value)
                            for key, value in statement.items()
                            if key not in {"manually_closed", "spending_progress"}
                        },
                        "spending_progress": _card_spending_progress_view(
                            statement, locators, f"cards.{i}.statements.{j}"
                        ),
                    }
                    for j, statement in enumerate(card["statements"])
                ],
            }
            for i, card in enumerate(output.get("cards") or [])
        ],
    }


def project_credit_card_payment_options_for_model(output: Any) -> Any:
    """Project payment identities while keeping every financial amount ref-owned."""

    if not isinstance(output, dict):
        return output
    locators = _locator_index(_materialized_evidence(output))
    cards: list[dict[str, Any]] = []
    for card_position, card in enumerate(output.get("cards") or []):
        if not isinstance(card, dict):
            continue
        statements: list[dict[str, Any]] = []
        for statement_position, statement in enumerate(
            card.get("payable_statements") or []
        ):
            if not isinstance(statement, dict):
                continue
            prefix = f"cards.{card_position}.payable_statements.{statement_position}"
            statements.append(
                {
                    key: locators.get(f"{prefix}.{key}", statement.get(key))
                    for key in (
                        "statement_id",
                        "closing_date",
                        "due_date",
                        "cycle_state",
                        "obligation_state",
                        "payment_attribution_basis",
                        "is_confirmed",
                        "reminder_state",
                        "reminder_reason",
                        "recommendation_allowed",
                        "payment_eligible",
                        "payment_snapshot_fingerprint",
                    )
                }
                | {
                    "statement_balance": locators.get(f"{prefix}.statement_balance"),
                    "remaining_due": locators.get(f"{prefix}.remaining_due"),
                    "minimum_payment_due": locators.get(
                        f"{prefix}.minimum_payment_due"
                    ),
                    "paid_amount": locators.get(f"{prefix}.paid_amount"),
                    "cash_paid_amount": locators.get(f"{prefix}.cash_paid_amount"),
                }
            )
        cards.append(
            {
                "account_id": card.get("account_id"),
                **{
                    field: locators.get(
                        f"cards.{card_position}.{field}", card.get(field)
                    )
                    for field in (
                        "account_name",
                        "card_network",
                        "card_last4",
                        "currency",
                    )
                },
                "default_funding_account_id": card.get("default_funding_account_id"),
                "payable_statements": statements,
            }
        )
    funding_accounts = []
    for position, account in enumerate(output.get("funding_accounts") or []):
        if not isinstance(account, dict):
            continue
        funding_accounts.append(
            {
                "account_id": account.get("account_id"),
                **{
                    field: locators.get(
                        f"funding_accounts.{position}.{field}", account.get(field)
                    )
                    for field in ("account_name", "currency", "liquidity_class")
                },
                "managed_by_goal_id": account.get("managed_by_goal_id"),
                "current_balance": locators.get(
                    f"funding_accounts.{position}.current_balance"
                ),
            }
        )
    return {
        "tool_name": output.get("tool_name"),
        "summary_text": output.get("summary_text")
        or "Credit-card payment options were retrieved.",
        "as_of": output.get("as_of"),
        "timezone": output.get("timezone"),
        "availability": output.get("availability"),
        "query_scope": output.get("query_scope"),
        "scope_fingerprint": output.get("scope_fingerprint"),
        "card_count": locators.get("card_count"),
        "funding_account_count": locators.get("funding_account_count"),
        "cards": cards,
        "funding_accounts": funding_accounts,
    }


def project_installments_for_model(output: Any) -> Any:
    """Keep full plan inventory; schedules remain in the captured source result."""
    if not isinstance(output, dict):
        return output
    locators = _locator_index(_materialized_evidence(output))
    progress_fields = {
        "status": "schedule_status",
        "remaining_amount": "remaining_schedule_amount",
        "next_due_date": "next_scheduled_date",
    }
    return {
        "tool_name": output.get("tool_name"),
        "scope": output.get("query_scope"),
        "active_only": output.get("active_only"),
        "total": locators.get("total"),
        "status_counts": {
            status: locators[f"status_counts.{status}"]
            for status in output.get("status_counts", {})
        },
        "items": [
            {
                progress_fields.get(key, key): _project_bound_fields(
                    value, f"items.{index}.{key}", locators
                )
                for key, value in plan.items()
                if key
                not in {
                    "schedule",
                    "amount_basis",
                    "amount",
                    "fee_basis",
                    "fee_amount",
                    "contract_version",
                    "edit_revision",
                    "paid_amount",
                    "installments_paid",
                }
                and value is not None
            }
            for index, plan in enumerate(output.get("items") or [])
        ],
    }


def project_upcoming_payments_for_model(output: Any) -> Any:
    """Project obligations and attributable roll-ups with ref-owned amounts."""

    if not isinstance(output, dict):
        return output
    locators = _locator_index(_materialized_evidence(output))
    projected = {
        "tool_name": output.get("tool_name"),
        "availability": output.get("availability"),
        "scope": output.get("query_scope"),
        "known_occurrence_count": locators.get("count"),
        "obligations": [
            {
                "source_type": item.get("source_type"),
                "source_id": item.get("source_id"),
                "occurrence_key": item.get("occurrence_key"),
                "_source_position": position,
                "name": item.get("name"),
                "account_type": item.get("account_type"),
                "payment_effect": item.get("payment_effect"),
                (
                    "scheduled_charge_date"
                    if item.get("payment_effect") == "debt_charge"
                    else "due_date"
                ): item.get("due_date"),
                "projected_statement_date": item.get("projected_statement_date"),
                "projected_payment_due_date": item.get("projected_payment_due_date"),
                "status": item.get("status"),
                "currency": item.get("currency"),
                "account_id": item.get("account_id"),
                "account_name": item.get("account_name"),
                "amount": locators.get(f"obligations.{position}.amount"),
                "detail": {
                    key: locators.get(
                        f"obligations.{position}.detail_snapshot.{key}", value
                    )
                    for key, value in (item.get("detail_snapshot") or {}).items()
                    if item.get("source_type") != "installment"
                    or key
                    in {
                        "payment_number",
                        "source_transaction_id",
                        "auto_post",
                        "category_id",
                        "category_name",
                        "category_path",
                        "tags",
                        "exclude_from_budget",
                        "exclude_from_ei",
                        "frequency",
                    }
                },
            }
            for position, item in enumerate(output.get("obligations") or [])
            if isinstance(item, dict)
        ],
        "source_currency_totals": [
            {
                "source_type": item.get("source_type"),
                "payment_effect": item.get("payment_effect"),
                "currency": item.get("currency"),
                "count": locators.get(f"source_currency_totals.{position}.count"),
                "amount": locators.get(f"source_currency_totals.{position}.amount"),
            }
            for position, item in enumerate(output.get("source_currency_totals") or [])
            if isinstance(item, dict)
        ],
    }
    groups = {
        "cash_payment": "cash_payments",
        "debt_charge": "scheduled_debt_charges",
        "unknown": "unclassified_obligations",
    }
    for field in ("obligations", "source_currency_totals"):
        for item in projected.pop(field):
            group = groups[item.pop("payment_effect") or "unknown"]
            projected.setdefault(
                group, {"obligations": [], "source_currency_totals": []}
            )[field].append(item)
    # One source description per unchanged plan; each occurrence keeps its own
    # amount reference and dates. Revisions with different detail stay separate.
    for group_name in groups.values():
        if group_name not in projected:
            continue
        buckets: dict[str, dict[str, Any]] = {}
        for item in projected[group_name]["obligations"]:
            occurrence = {
                key: item.pop(key)
                for key in (
                    "_source_position",
                    "occurrence_key",
                    "amount",
                    "status",
                    "due_date",
                    "scheduled_charge_date",
                    "projected_statement_date",
                    "projected_payment_due_date",
                )
                if key in item
            }
            if "payment_number" in item["detail"]:
                occurrence["payment_number"] = item["detail"].pop("payment_number")
            identity = json.dumps(item, sort_keys=True)
            bucket = buckets.setdefault(identity, {**item, "occurrences": []})
            bucket["occurrences"].append(occurrence)
        for bucket in buckets.values():
            first_position = bucket["occurrences"][0]["_source_position"]
            for key in ("name", "account_name"):
                bucket[key] = locators.get(
                    f"obligations.{first_position}.{key}", bucket.get(key)
                )
            for occurrence in bucket["occurrences"]:
                position = occurrence.pop("_source_position")
                for key in (
                    "status",
                    "due_date",
                    "scheduled_charge_date",
                    "projected_statement_date",
                    "projected_payment_due_date",
                ):
                    if key in occurrence:
                        source_field = (
                            "due_date" if key == "scheduled_charge_date" else key
                        )
                        occurrence[key] = locators.get(
                            f"obligations.{position}.{source_field}", occurrence[key]
                        )
            # Normalize repeated cell context once per unchanged source plan.
            # Every occurrence retains its own ref, value and varying scope;
            # shared attributes can reconstruct the original cells losslessly.
            occurrences = bucket["occurrences"]
            if len(occurrences) > 1:
                shared: dict[str, dict[str, Any]] = {}
                for field in occurrences[0]:
                    cells = [occurrence.get(field) for occurrence in occurrences]
                    if not all(isinstance(cell, dict) for cell in cells):
                        continue
                    common = {
                        key: value
                        for key, value in cells[0].items()
                        if key
                        not in {"ref", "value", "value_marker", "citation_marker"}
                        and all(
                            cell.get(key) == value and key in cell for cell in cells[1:]
                        )
                    }
                    if common:
                        shared[field] = common
                        for occurrence, cell in zip(occurrences, cells, strict=True):
                            occurrence[field] = {
                                key: value
                                for key, value in cell.items()
                                if key not in common
                            }
                if shared:
                    bucket["shared_occurrence_field_attributes"] = shared
        projected[group_name]["obligations"] = list(buckets.values())
    return projected


__all__ = [
    "project_account_snapshot_for_model",
    "project_accounts_read_for_model",
    "project_bookkeeping_defaults_for_model",
    "project_budget_execution_for_model",
    "project_budget_plan_for_model",
    "project_card_statement_for_model",
    "project_categories_read_for_model",
    "project_goal_result_for_model",
    "project_installments_for_model",
    "project_macro_indicators_for_model",
    "project_subscriptions_for_model",
    "project_transactions_query_for_model",
    "project_upcoming_payments_for_model",
]
