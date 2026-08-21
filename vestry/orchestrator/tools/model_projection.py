"""Bounded, reference-preserving model views for finance tools."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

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
    cell = {
        "ref": reference,
        "value": value,
    }
    if isinstance(item.get("quantity"), dict):
        cell["formula_ref"] = reference
        cell["value_marker"] = f"[value:{reference}]"
    elif isinstance(item.get("literal"), dict):
        cell["citation_marker"] = f"[cite:{reference}]"
    return cell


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
    measure = str(metadata.get("metric_type") or quantity.get("measure") or "").strip()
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
            "field_id": field_id,
            "label": field_label,
            "ref": field_reference,
            "value": value,
            "_order": field_order,
        }
        if item.get("quantity") is not None:
            field["formula_ref"] = field_reference
            field["value_marker"] = f"[value:{field_reference}]"
        elif item.get("literal") is not None:
            field["citation_marker"] = f"[cite:{field_reference}]"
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


_NORMALIZED_FINANCIAL_STATE_FIELDS: dict[str, tuple[str, ...]] = {
    "cashflow_project_runway": (
        "base_scenario_state",
        "optimistic_scenario_state",
        "pessimistic_scenario_state",
        "status",
        "recommendation",
        "input_source",
        "baseline_source",
    ),
    "risk_analyze_drawdown": (
        "scenario_id",
        "scenario_start_date",
        "scenario_end_date",
        "recovered",
        "calculation_method",
        "source_issues",
        "input_source",
    ),
    "valuation_prepay_vs_invest": (
        "recommendation",
        "calculation_method",
        "assumption_source",
    ),
    "market_macro_indicators": (
        "source",
        "retrieved_at",
        "source_issues",
    ),
    "scoring_burn_stats": (
        "volatility",
        "input_source",
    ),
}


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
        "entity_scope": quantity.get("entity_scope")
        or metadata.get("entity_scope"),
        "measure": quantity.get("measure"),
        "aggregation": quantity.get("aggregation"),
        "scenario_id": quantity.get("scenario_id"),
    }
    return {key: value for key, value in projected.items() if value is not None}


def project_normalized_financial_result_for_model(output: Any) -> Any:
    """Project one normalized finance envelope without discarding its semantics.

    Quantities stay inside reference-owned evidence cells. The state section only
    carries qualitative decisions, provenance and scenario identity, so there is
    one model-facing contract for all normalized finance families instead of five
    tool-specific wrappers.
    """

    if not isinstance(output, dict):
        return output
    tool_name = str(output.get("tool_name") or "").strip()
    state_fields = _NORMALIZED_FINANCIAL_STATE_FIELDS.get(tool_name)
    if state_fields is None:
        return _base_projection(output)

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
                "exclude_from_ei",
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
        "state": {field: output.get(field) for field in state_fields},
        "evidence": [
            projected
            for entry in _materialized_evidence(output)
            if (projected := _project_financial_evidence_entry(entry)) is not None
        ],
    }

    if tool_name == "market_macro_indicators":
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
    elif tool_name == "scoring_burn_stats":
        observations = output.get("observations")
        projection["observation_periods"] = [
            observation.get("period")
            for observation in observations or []
            if isinstance(observation, dict) and observation.get("period") is not None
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
    projected: dict[str, Any] = {
        "factor_rule_id": factor.get("id"),
        "identity_key": factor.get("identity_key"),
        "metric_key": factor.get("metric_key"),
        "enabled": factor.get("enabled", True),
        "label": factor.get("label"),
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
            evidence_by_locator.get(
                f"{assessment_locator}.observation.availability"
            )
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
                "health": evidence_by_locator.get(
                    f"{assessment_locator}.health"
                ),
                "availability": evidence_by_locator.get(
                    f"{assessment_locator}.observation.availability"
                ),
                "unavailable_reason": evidence_by_locator.get(
                    f"{assessment_locator}.observation.unavailable_reason"
                ),
                "actual": evidence_by_locator.get(
                    f"{assessment_locator}.observation.canonical_value"
                ),
                "special_state": evidence_by_locator.get(
                    f"{assessment_locator}.observation.special_state"
                ),
                "signed_gap": evidence_by_locator.get(
                    f"{assessment_locator}.signed_gap"
                ),
                "normalized_margin": evidence_by_locator.get(
                    f"{assessment_locator}.normalized_margin"
                ),
            }
        )
    projected["evidence"] = {
        name: cell for name, cell in references.items() if cell is not None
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
            "status": evidence_by_locator.get(
                f"{goal_locator}.funding.status"
            ),
            "availability": evidence_by_locator.get(
                f"{goal_locator}.funding.availability"
            ),
            "as_of": funding.get("as_of"),
            "evaluator_version": funding.get("evaluator_version"),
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
                }.items()
                if cell is not None
            },
        }
    return {
        "goal_id": goal.get("id"),
        "title": definition.get("title"),
        "purpose": definition.get("purpose"),
        "priority": definition.get("priority"),
        "effective_from": definition.get("effective_from"),
        "definition_revision_id": definition.get("id"),
        "lifecycle_state": goal.get("lifecycle_state"),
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


def _goal_portfolio_projection(
    *,
    goal: dict[str, Any],
    goal_locator: str,
    evidence_by_locator: dict[str, dict[str, str]],
) -> dict[str, Any]:
    """Compact portfolio row; full revision detail belongs to definition read."""

    definition = (
        goal.get("definition") if isinstance(goal.get("definition"), dict) else {}
    )
    assessment = (
        goal.get("assessment") if isinstance(goal.get("assessment"), dict) else {}
    )
    factors = [
        factor
        for factor in definition.get("factors") or []
        if isinstance(factor, dict) and bool(factor.get("enabled", True))
    ]
    assessment_rows = [
        factor
        for factor in assessment.get("factors") or []
        if isinstance(factor, dict)
    ]
    assessment_index = {
        str(factor.get("factor_rule_id") or ""): (index, factor)
        for index, factor in enumerate(assessment_rows)
    }
    primary_rule_id = next(
        (
            str(factor.get("id") or "")
            for factor in factors
            if factor.get("presentation_role") == "primary"
        ),
        "",
    )
    weakest_rule_id = str(assessment.get("weakest_factor_rule_id") or "")
    selected_rule_ids = tuple(
        dict.fromkeys(
            rule_id
            for rule_id in (primary_rule_id, weakest_rule_id)
            if rule_id
        )
    )
    compact_factors: list[dict[str, Any]] = []
    for factor in factors:
        factor_rule_id = str(factor.get("id") or "")
        if factor_rule_id not in selected_rule_ids:
            continue
        assessment_match = assessment_index.get(factor_rule_id)
        assessment_locator = (
            f"{goal_locator}.assessment.factors.{assessment_match[0]}"
            if assessment_match is not None
            else None
        )
        compact_factors.append(
            {
                "factor_rule_id": factor_rule_id,
                "metric_key": factor.get("metric_key"),
                "role": (
                    "primary_and_weakest"
                    if factor_rule_id == primary_rule_id == weakest_rule_id
                    else (
                        "primary"
                        if factor_rule_id == primary_rule_id
                        else "weakest"
                    )
                ),
                "health": (
                    evidence_by_locator.get(f"{assessment_locator}.health")
                    if assessment_locator is not None
                    else None
                ),
                "availability": (
                    evidence_by_locator.get(
                        f"{assessment_locator}.observation.availability"
                    )
                    if assessment_locator is not None
                    else None
                ),
            }
        )

    funding_plan = (
        definition.get("funding_plan")
        if isinstance(definition.get("funding_plan"), dict)
        else None
    )
    funding = goal.get("funding") if isinstance(goal.get("funding"), dict) else None
    funding_projection = None
    if funding_plan is not None:
        funding_projection = {
            "currency": funding_plan.get("currency"),
            "target_amount": evidence_by_locator.get(
                f"{goal_locator}.definition.funding_plan.target_amount"
            ),
            "current_amount": (
                evidence_by_locator.get(f"{goal_locator}.funding.current_amount")
                if funding is not None
                else None
            ),
            "status": (
                evidence_by_locator.get(f"{goal_locator}.funding.status")
                if funding is not None
                else None
            ),
        }
    return {
        "goal_id": goal.get("id"),
        "definition_revision_id": definition.get("id"),
        "title": definition.get("title"),
        "priority": definition.get("priority"),
        "lifecycle_state": goal.get("lifecycle_state"),
        "allowed_lifecycle_targets": goal.get("allowed_lifecycle_targets"),
        "factor_monitoring": bool(factors),
        "enabled_factor_keys": [factor.get("metric_key") for factor in factors],
        "health": evidence_by_locator.get(f"{goal_locator}.assessment.health"),
        "completeness": evidence_by_locator.get(
            f"{goal_locator}.assessment.completeness"
        ),
        "availability": evidence_by_locator.get(
            f"{goal_locator}.assessment.availability"
        ),
        "primary_and_weakest_factors": compact_factors,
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
            "availability": evidence_by_locator.get(
                f"{input_locator}.availability"
            ),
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
        projected["health_goal_total"] = evidence_by_locator.get(
            "health_goal_total"
        )
        projected["health_counts"] = {
            state: evidence_by_locator.get(f"health_counts.{state}")
            for state in ("healthy", "at_risk", "critical", "unknown")
        }
        projected["goals"] = [
            _goal_portfolio_projection(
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
                point_availability = str(
                    point.get("availability") or "unavailable"
                )
                point_availability_evidence = evidence_by_locator.get(
                    f"{point_locator}.availability"
                )
                point_weakest_rule_id = str(
                    point.get("weakest_factor_rule_id") or ""
                )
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
                    and health_runs[-1]["_state_signature"]
                    == point_state_signature
                ):
                    health_runs[-1]["period_end"] = point.get("period_end")
                    health_runs[-1]["health"] = point_health_evidence
                    health_runs[-1]["completeness"] = (
                        point_completeness_evidence
                    )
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
                        "definition_revision_id": point.get(
                            "definition_revision_id"
                        ),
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
                        assessment_health = str(
                            assessment.get("health") or "unknown"
                        )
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
                                "healthy_boundary": evidence.get(
                                    "healthy_boundary"
                                ),
                                "critical_boundary": evidence.get(
                                    "critical_boundary"
                                ),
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


def _formula_envelope_errors(output: dict[str, Any]) -> list[dict[str, Any]]:
    """Surface schema/runtime envelopes that never produced a `results` list."""

    if output.get("error") is not True:
        return []
    error: dict[str, Any] = {}
    error_code = (
        output.get("error_code")
        or output.get("code")
        or output.get("error_type")
    )
    if error_code not in (None, ""):
        error["error_code"] = str(error_code)
    message = (
        output.get("error_message")
        or output.get("summary")
        or output.get("summary_text")
    )
    if isinstance(message, str) and message.strip():
        error["error"] = message.strip()
    for key in ("validation_path", "validation_keyword", "tool_ref", "kind"):
        value = output.get(key)
        if value not in (None, ""):
            error[key] = value
    if not error:
        error["error"] = (
            "Formula evaluation failed before publishing results; "
            "revise arguments using the declared schema and retry."
        )
        error["error_code"] = "formula_envelope_failed"
    return [error]


def project_formula_for_model(output: Any) -> Any:
    """Expose formula references plus explicit, claim-blocking failures."""

    if not isinstance(output, dict):
        return output
    evidence: list[dict[str, str]] = []
    for entry in _materialized_evidence(output):
        cell = _cell(entry)
        item = _item(entry)
        if cell is None:
            continue
        evidence.append(
            {
                "ref": cell["ref"],
                "label": str(item.get("label") or "").strip(),
                "value": cell["value"],
                "field": str(item.get("locator") or "").strip(),
            }
        )

    errors: list[dict[str, Any]] = []
    results = output.get("results")
    if isinstance(results, list):
        for result in results:
            if not isinstance(result, dict) or result.get("ok") is not False:
                continue
            errors.append(
                {
                    key: result[key]
                    for key in (
                        "label",
                        "error_code",
                        "error",
                        "invalid_inputs",
                    )
                    if result.get(key) not in (None, "", [])
                }
            )
    elif not evidence:
        # Schema / invocation / validate_output failures arrive as error
        # envelopes without `results`. Keep the actionable reason visible.
        errors.extend(_formula_envelope_errors(output))

    if evidence and errors:
        status = "partial"
    elif evidence:
        status = "success"
    else:
        status = "failed"
    if status == "failed" and errors:
        first_error = str(errors[0].get("error") or "").strip()
        summary_text = (
            first_error
            if first_error
            else "Formula evaluation failed; no computed evidence was published."
        )
    else:
        summary_text = {
            "success": "Formula evaluation succeeded.",
            "partial": (
                "Formula batch completed with successful and failed calculations."
            ),
            "failed": "Formula evaluation failed; no computed evidence was published.",
        }[status]
    retryable = output.get("retryable")
    failed_control = (
        {
            "error": True,
            "retryable": retryable,
            "error_code": output.get("error_code"),
        }
        if status == "failed" and output.get("error") is True
        else {}
    )
    if status == "failed" and retryable is False:
        recovery_usage = (
            "This failure is non-retryable for the supplied evidence. Do not retry "
            "this calculation; use different evidence or state that the calculation "
            "is unavailable."
        )
    elif status == "failed" and retryable is True:
        recovery_usage = (
            "On failure, read errors before retrying; repair only the identified schema, "
            "reference, or unit issue, and then retry once."
        )
    elif status == "failed":
        recovery_usage = (
            "This failure has no valid retry contract. Do not retry this calculation; "
            "state that it is unavailable."
        )
    else:
        recovery_usage = "Use only successful returned values."
    return {
        **_base_projection(output),
        **failed_control,
        "summary_text": summary_text,
        "status": status,
        "evidence": evidence,
        "errors": errors,
        "usage": (
            "Each successful value includes its run-local evidence ref; select "
            "that ref directly. The ref, this tool's internal name, formula "
            "variables, and evaluator details are private authoring metadata: "
            "never repeat or explain them in the final answer. Describe a useful "
            "method only in domain language. Treat every listed error as a failed "
            "calculation and never claim it succeeded. "
            f"{recovery_usage} Never invent the sum in prose."
        ),
    }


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
                "name": item.get("category_name"),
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
                "tag": tag,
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
    allocated = float(item.get("allocated_amount") or 0)
    spent = float(item.get("spent") or 0)
    remaining = float(item.get("remaining") or 0)
    utilization = float(item.get("utilization_pct") or 0)
    if allocated <= 0 < spent:
        return "unbudgeted_spend"
    if remaining < 0 or utilization > 100:
        return "overspent"
    if utilization >= 90:
        return "near_exhausted"
    return "on_track"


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
            identity = {"category_id": scope_id, "name": item.get("category_name")}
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
            identity = {"tag": scope_id}
            is_focused = scope_id.casefold() in focus
        status = _execution_status(item)
        reasons = []
        if status != "on_track":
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
    """Keep a complete cross-section while expanding only attention scopes."""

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
    pace = output.get("pace") if isinstance(output.get("pace"), dict) else {}
    projected["pace"] = {
        "status": pace.get("status"),
        "eta_status": pace.get("eta_status"),
        "eta_basis": pace.get("eta_basis"),
        "metrics": _selected_metrics(
            index,
            entity_scope="budget_plan",
            names={
                "expected_amount": "expected_spend_to_date",
                "expected_pct": "expected_utilization",
                "actual_pct": "actual_utilization",
                "delta_pct": "pace_variance",
                "reserve_amount": "pace_reserve",
                "deficit_amount": "pace_deficit",
                "projected_month_end_amount": "projected_month_end_spend",
                "projected_overspend_amount": "projected_overspend",
                "historical_risk_pct": "exhaustion_risk",
                "eta_date": "eta_date",
            },
        ),
    }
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


def project_budget_diagnostics_for_model(output: Any) -> Any:
    """Group historical distribution refs by category and omit samples by default."""

    if not isinstance(output, dict):
        return output
    projected = _base_projection(output)
    query_scope = output.get("query_scope")
    query_scope = query_scope if isinstance(query_scope, dict) else {}
    diagnostics = output.get("budget_diagnostics")
    diagnostics = diagnostics if isinstance(diagnostics, dict) else {}
    projected["scope"] = {
        "as_of": query_scope.get("as_of"),
        "period": diagnostics.get("period"),
        "currency": diagnostics.get("currency") or output.get("reporting_currency"),
        "scope_fingerprint": output.get("scope_fingerprint"),
    }
    if output.get("availability") not in {"available", "partial"}:
        return projected

    evidence = _materialized_evidence(output)
    index = _metric_index(evidence)
    projected["cash_flow"] = _selected_metrics(
        index,
        entity_scope="budget_diagnostics",
        names={
            "budget_average_income": "average_income",
            "budget_average_expense": "average_expense",
            "budget_average_net": "average_net",
        },
    )
    detail = str((query_scope.get("arguments") or {}).get("detail") or "summary")
    categories: list[dict[str, Any]] = []
    raw_categories = diagnostics.get("categories") or []
    raw_categories = raw_categories if isinstance(raw_categories, list) else []
    for position, item in enumerate(raw_categories[:_MAX_DIAGNOSTIC_CATEGORIES]):
        if not isinstance(item, dict):
            continue
        category_id = str(item.get("category_id") or "").strip()
        entity_scope = (
            f"category:{category_id}" if category_id else f"diagnostic:{position}"
        )
        metrics = _selected_metrics(
            index,
            entity_scope=entity_scope,
            names={
                "budget_category_average": "average",
                "budget_category_p75": "p75",
                "budget_category_p90": "p90",
                "budget_category_p95": "p95",
                "budget_category_reserve_hint": "reserve_hint",
            },
        )
        category = {
            "category_id": category_id or None,
            "name": item.get("category"),
            "classification": index.get(
                (entity_scope, "budget_category_classification")
            ),
            "classification_basis": item.get("classification_basis"),
            "requires_user_confirmation": item.get("requires_user_confirmation"),
            "metrics": metrics,
        }
        if detail == "monthly":
            monthly: dict[str, dict[str, str]] = {}
            for entry in evidence:
                if _entity_scope(entry) != entity_scope:
                    continue
                if _measure(entry) != "budget_category_monthly":
                    continue
                month = str(_quantity(entry).get("temporal_scope") or "").strip()
                cell = _cell(entry)
                if month and cell is not None:
                    monthly[month] = cell
            category["monthly"] = monthly
        categories.append(category)
    projected["categories"] = categories
    if len(raw_categories) > _MAX_DIAGNOSTIC_CATEGORIES:
        projected["category_scope_index"] = [
            {
                "category_id": item.get("category_id"),
                "name": item.get("category"),
            }
            for item in raw_categories[_MAX_DIAGNOSTIC_CATEGORIES:]
            if isinstance(item, dict)
        ]
    return projected


def project_subscriptions_for_model(output: Any) -> Any:
    """Group each recurring charge ref with its subscription cadence."""

    if not isinstance(output, dict):
        return output
    evidence = _materialized_evidence(output)
    index = _metric_index(evidence)
    locators = _locator_index(evidence)
    subscriptions: list[dict[str, Any]] = []
    for item in output.get("subscriptions") or []:
        if not isinstance(item, dict):
            continue
        subscription_id = str(item.get("id") or "").strip()
        subscriptions.append(
            {
                "subscription_id": subscription_id,
                "name": item.get("name"),
                "frequency": item.get("frequency"),
                "source_url": item.get("source_url"),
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
        "scope": {"active_only": output.get("active_only")},
        "count": locators.get("count"),
        "subscriptions": subscriptions,
        "frequency_currency_totals": [
            {
                "frequency": total.get("frequency"),
                "currency": total.get("currency"),
                "count": locators.get(f"frequency_currency_totals.{position}.count"),
                "amount": locators.get(f"frequency_currency_totals.{position}.amount"),
            }
            for position, total in enumerate(
                output.get("frequency_currency_totals") or []
            )
            if isinstance(total, dict)
        ],
        "duplicate_groups": duplicate_groups,
    }


def project_transactions_query_for_model(output: Any) -> Any:
    """Keep every producer-owned transaction field addressable in normal prose."""

    if not isinstance(output, dict):
        return output
    materialized_evidence = _materialized_evidence(output)
    locators = _locator_index(materialized_evidence)
    records, record_key_by_position = _authoring_record_index(materialized_evidence)
    query_scope = output.get("query_scope")
    query_scope = query_scope if isinstance(query_scope, dict) else {}
    return {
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
            "amount_min": query_scope.get("amount_min"),
            "amount_max": query_scope.get("amount_max"),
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
            "semantics": (
                "These are distinct calendar dates containing matched transactions, "
                "not proven meetings. Do not convert them into a meeting count unless "
                "the user supplies that assumption."
            ),
        },
        "period_totals": [
            {
                "period": total.get("period"),
                "currency": total.get("currency"),
                "amount": locators.get(f"returned_period_totals.{position}.amount"),
                "count": locators.get(f"returned_period_totals.{position}.count"),
                "completeness": (
                    "complete_match_set"
                    if output.get("has_more") is False
                    else "returned_page_only"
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
                "count": locators.get(f"returned_date_totals.{position}.count"),
                "completeness": (
                    "complete_match_set"
                    if output.get("has_more") is False
                    else "returned_page_only"
                ),
            }
            for position, total in enumerate(output.get("returned_date_totals") or [])
            if isinstance(total, dict)
        ],
        "pagination": {
            "has_more": output.get("has_more"),
            "next_cursor": output.get("next_cursor"),
            "continuation_tool": "ledger_transactions_query",
            "instruction": (
                "When has_more is true, call ledger_transactions_query again with "
                "this exact next_cursor and the same filters. Evidence refs are not "
                "tool-result pagination references."
            ),
        },
        "record_authoring": {
            "rules": [
                (
                    "Each item is one producer-owned record. Keep one item per "
                    "Markdown table row; do not merge multiple items into one row."
                ),
                (
                    "For every quantitative field, copy value_marker verbatim. "
                    "Never copy its numeric value and unit into the answer."
                ),
                (
                    "For a grouped calendar-date row, use the matching date_totals "
                    "amount value_marker only when completeness is "
                    "complete_match_set. Otherwise paginate first. Never add or "
                    "round item amounts in prose."
                ),
                (
                    "Use a real Markdown table, never a fenced code block. "
                    "formula_ref is for typed calculation-tool arguments."
                ),
            ],
        },
        "items": [
            {
                "transaction_id": item.get("transaction_id"),
                "journal_entry_id": item.get("journal_entry_id"),
                "entry_kind": item.get("entry_kind"),
                "transaction_type": item.get("transaction_type"),
                "record": records.get(record_key_by_position.get(position, "")),
                "currency": item.get("currency"),
                "category": item.get("category"),
                "category_id": item.get("category_id"),
                "account_id": item.get("account_id"),
                "account_name": item.get("account_name"),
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


def project_merchant_spending_summary_for_model(output: Any) -> Any:
    """Expose server-owned merchant rankings through attributable value cells."""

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
            "merchant": item.get("merchant"),
            "currency": item.get("currency"),
            "total_amount": locators.get(f"{locator_root}.total_amount"),
            "transaction_count": locators.get(
                f"{locator_root}.transaction_count"
            ),
            "average_amount": locators.get(f"{locator_root}.average_amount"),
            "minimum_amount": locators.get(f"{locator_root}.minimum_amount"),
            "maximum_amount": locators.get(f"{locator_root}.maximum_amount"),
            "first_transaction_date": locators.get(
                f"{locator_root}.first_transaction_date"
            ),
            "last_transaction_date": locators.get(
                f"{locator_root}.last_transaction_date"
            ),
            "is_repeated": item.get("is_repeated"),
            "is_small_repeated": item.get("is_small_repeated"),
            "reduction_rank": locators.get(f"{locator_root}.reduction_rank"),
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
        "excluded_unidentified_count": locators.get(
            "excluded_unidentified_count"
        ),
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
        "account": {
            "id": account.get("id"),
            "name": account.get("name"),
            "type": account.get("type"),
            "account_role": account.get("account_role"),
            "currency_code": account.get("currency_code"),
            "include_net_worth": account.get("include_net_worth"),
            "card_network": account.get("card_network"),
            "last_activity_date": account.get("last_activity_date"),
            "current_balance": locators.get("account.current_balance"),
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
    """Project account identity with ref-owned balances and repayments."""

    if not isinstance(output, dict):
        return output
    locators = _locator_index(_materialized_evidence(output))
    accounts: list[dict[str, Any]] = []
    for position, account in enumerate(output.get("accounts") or []):
        if not isinstance(account, dict):
            continue
        repayment = account.get("repayment_summary")
        repayment_meta = repayment if isinstance(repayment, dict) else {}
        accounts.append(
            {
                "account_id": account.get("id"),
                "name": account.get("name"),
                "type": account.get("type"),
                "currency": account.get("currency_code"),
                "account_role": account.get("account_role"),
                "include_net_worth": account.get("include_net_worth"),
                "is_system": account.get("is_system"),
                "system_purpose": account.get("system_purpose"),
                "managed_by_goal_id": account.get("managed_by_goal_id"),
                "card_network": account.get("card_network"),
                "card_last4": account.get("card_last4"),
                "last_activity_date": account.get("last_activity_date"),
                "current_balance": locators.get(f"accounts.{position}.current_balance"),
                "repayment": (
                    {
                        "due_date": repayment_meta.get("due_date"),
                        "status": repayment_meta.get("status"),
                        "source": repayment_meta.get("source"),
                        "amount_kind": repayment_meta.get("amount_kind"),
                        "recommendation_allowed": repayment_meta.get(
                            "recommendation_allowed"
                        ),
                        "amount_due": locators.get(
                            f"accounts.{position}.repayment_summary.amount_due"
                        ),
                    }
                    if repayment_meta
                    else None
                ),
            }
        )
    return {
        "tool_name": output.get("tool_name"),
        "summary_text": output.get("summary_text") or "Ledger accounts were retrieved.",
        "count": locators.get("count"),
        "accounts": accounts,
    }


def project_card_statement_for_model(output: Any) -> Any:
    """Project statement identity and status without exposing bare money fields."""

    if not isinstance(output, dict):
        return output
    locators = _locator_index(_materialized_evidence(output))
    cards: list[dict[str, Any]] = []
    for position, card in enumerate(output.get("cards") or []):
        if not isinstance(card, dict):
            continue
        forecast = card.get("forecast")
        forecast_meta = forecast if isinstance(forecast, dict) else {}
        pending = card.get("pending_statement")
        pending_meta = pending if isinstance(pending, dict) else {}
        cards.append(
            {
                "account_id": card.get("account_id"),
                "account_name": card.get("account_name"),
                "card_network": card.get("card_network"),
                "card_last4": card.get("card_last4"),
                "currency": card.get("currency"),
                "forecast": {
                    "cycle_start": forecast_meta.get("cycle_start"),
                    "cycle_end": forecast_meta.get("cycle_end"),
                    "due_date": forecast_meta.get("due_date"),
                    "source": forecast_meta.get("source"),
                    "statement_amount": locators.get(
                        f"cards.{position}.forecast.statement_amount"
                    ),
                    "new_charges": locators.get(
                        f"cards.{position}.forecast.new_charges"
                    ),
                },
                "pending_statement": (
                    {
                        "statement_id": pending_meta.get("id"),
                        "due_date": pending_meta.get("due_date"),
                        "closing_date": pending_meta.get("closing_date"),
                        "status": pending_meta.get("status"),
                        "source": pending_meta.get("source"),
                        "remaining_due": locators.get(
                            f"cards.{position}.pending_statement.remaining_due"
                        ),
                    }
                    if pending_meta
                    else None
                ),
            }
        )
    return {
        "tool_name": output.get("tool_name"),
        "summary_text": (
            output.get("summary_text") or "Credit-card statement data was retrieved."
        ),
        "count": locators.get("count"),
        "cards": cards,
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
                    key: statement.get(key)
                    for key in (
                        "statement_id",
                        "closing_date",
                        "due_date",
                        "cycle_state",
                        "obligation_state",
                        "payment_attribution_basis",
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
                    "effective_paid_amount": locators.get(
                        f"{prefix}.effective_paid_amount"
                    ),
                }
            )
        cards.append(
            {
                "account_id": card.get("account_id"),
                "account_name": card.get("account_name"),
                "card_network": card.get("card_network"),
                "card_last4": card.get("card_last4"),
                "currency": card.get("currency"),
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
                "account_name": account.get("account_name"),
                "currency": account.get("currency"),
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


def project_upcoming_payments_for_model(output: Any) -> Any:
    """Project obligations and attributable roll-ups with ref-owned amounts."""

    if not isinstance(output, dict):
        return output
    locators = _locator_index(_materialized_evidence(output))
    return {
        "tool_name": output.get("tool_name"),
        "summary_text": output.get("summary_text")
        or "Upcoming payments were retrieved.",
        "availability": output.get("availability"),
        "scope": output.get("query_scope"),
        "count": locators.get("count"),
        "obligations": [
            {
                "source_type": item.get("source_type"),
                "source_id": item.get("source_id"),
                "occurrence_key": item.get("occurrence_key"),
                "name": item.get("name"),
                "due_date": item.get("due_date"),
                "status": item.get("status"),
                "currency": item.get("currency"),
                "account_id": item.get("account_id"),
                "account_name": item.get("account_name"),
                "amount": locators.get(f"obligations.{position}.amount"),
                "detail": {
                    key: value
                    for key, value in (
                        item.get("detail_snapshot")
                        if isinstance(item.get("detail_snapshot"), dict)
                        else {}
                    ).items()
                    if key
                    in {
                        "frequency",
                        "source_status",
                        "category_id",
                        "category_name",
                        "category_path",
                        "tags",
                        "auto_post",
                        "schedule",
                        "source_url",
                        "active",
                        "statement_id",
                        "closing_date",
                        "amount_kind",
                    }
                },
            }
            for position, item in enumerate(output.get("obligations") or [])
            if isinstance(item, dict)
        ],
        "summary": [
            {
                "source_type": item.get("source_type"),
                "currency": item.get("currency"),
                "count": locators.get(f"summary.{position}.count"),
                "amount": locators.get(f"summary.{position}.amount"),
            }
            for position, item in enumerate(output.get("summary") or [])
            if isinstance(item, dict)
        ],
    }


__all__ = [
    "project_account_snapshot_for_model",
    "project_accounts_read_for_model",
    "project_bookkeeping_defaults_for_model",
    "project_budget_diagnostics_for_model",
    "project_budget_execution_for_model",
    "project_budget_plan_for_model",
    "project_card_statement_for_model",
    "project_formula_for_model",
    "project_goal_result_for_model",
    "project_normalized_financial_result_for_model",
    "project_subscriptions_for_model",
    "project_transactions_query_for_model",
    "project_upcoming_payments_for_model",
]
