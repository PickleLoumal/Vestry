"""Typed Chat boundary shared by normalized Quant tools."""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.attribution.scope import canonical_scope_payload, scope_fingerprint


def _assert_finite_numbers(value: Any, *, path: str = "result") -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{path} contains a non-finite number")
    if isinstance(value, Decimal) and not value.is_finite():
        raise ValueError(f"{path} contains a non-finite decimal")
    if isinstance(value, dict):
        for key, item in value.items():
            _assert_finite_numbers(item, path=f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_finite_numbers(item, path=f"{path}.{index}")


class QuantToolQueryScope(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    ledger_id: str = Field(min_length=1)
    entity_scope: str = Field(pattern=r"^ledger:.+")
    tool_name: str = Field(min_length=1)
    as_of: str = Field(min_length=1)
    timezone: str = Field(min_length=1)
    reporting_currency: str = Field(pattern=r"^[A-Z]{3}$")
    start_date: str | None = None
    end_date: str | None = None
    category_range: QuantCategoryRange | None = None
    exclude_from_ei: bool | None = None
    arguments: dict[str, Any]
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_fingerprint(self) -> QuantToolQueryScope:
        if self.entity_scope != f"ledger:{self.ledger_id}":
            raise ValueError("quant query scope ledger identity mismatch")
        parsed_as_of = date.fromisoformat(self.as_of)
        parsed_start = date.fromisoformat(self.start_date) if self.start_date else None
        parsed_end = date.fromisoformat(self.end_date) if self.end_date else None
        if (
            parsed_start is not None
            and parsed_end is not None
            and parsed_start > parsed_end
        ):
            raise ValueError("quant query scope window is inverted")
        if parsed_end is not None and parsed_end > parsed_as_of:
            raise ValueError("quant query scope end_date exceeds as_of")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("quant query scope timezone is invalid") from exc
        expected = scope_fingerprint(self.model_dump(exclude={"scope_fingerprint"}))
        if self.scope_fingerprint != expected:
            raise ValueError("quant query scope fingerprint mismatch")
        return self


class QuantCategoryRange(BaseModel):
    """Canonical category inclusion range, independent from output grouping."""

    model_config = ConfigDict(strict=True, extra="forbid")

    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)
    match: Literal["exact", "root"]
    view: Literal["root", "leaf", "full_path"]

    @model_validator(mode="after")
    def validate_labels(self) -> QuantCategoryRange:
        for field_name in ("include", "exclude"):
            values = getattr(self, field_name)
            if any(not value.strip() for value in values):
                raise ValueError("quant category range labels must be non-empty")
            if len({value.casefold() for value in values}) != len(values):
                raise ValueError("quant category range labels must be unique")
        return self


class QuantToolResultEnvelope(BaseModel):
    """Common invariants; domain payloads remain owned by their producers."""

    model_config = ConfigDict(strict=True, extra="allow")

    availability: Literal["available", "partial", "empty", "unavailable"]
    query_scope: QuantToolQueryScope
    scope_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    summary_text: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_scope_identity(self) -> QuantToolResultEnvelope:
        if self.scope_fingerprint != self.query_scope.scope_fingerprint:
            raise ValueError("quant result scope fingerprint mismatch")
        return self


_EXPECTED_RESULT_KEYS: dict[str, tuple[str, ...]] = {
    "quant_deep_scan": ("report",),
    "quant_get_balance": ("balance",),
    "quant_get_expenses": ("expense_breakdown",),
    "quant_get_income": ("income_breakdown",),
    "quant_get_cashflow": ("cash_flow",),
    "quant_get_budget_diagnostics": ("budget_diagnostics",),
    "quant_simulate_spending": ("report",),
    "quant_analyze_drawdown": ("scenario_id",),
    "quant_get_accounts": ("categories",),
    "quant_account_snapshot": ("account",),
    "quant_get_goals": ("goals",),
    "quant_eval_formula": ("results",),
}
_EXPECTED_RESULT_TYPES: dict[str, type] = {
    "report": dict,
    "balance": dict,
    "expense_breakdown": dict,
    "income_breakdown": dict,
    "cash_flow": list,
    "budget_diagnostics": dict,
    "categories": list,
    "account": dict,
    "goals": list,
    "results": list,
    "scenario_id": str,
}


def validate_quant_tool_result(
    tool_name: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    _assert_finite_numbers(payload)
    validated = QuantToolResultEnvelope.model_validate(payload)
    if validated.query_scope.tool_name != tool_name:
        raise ValueError("quant result tool identity mismatch")
    expected = _EXPECTED_RESULT_KEYS.get(tool_name, ())
    if expected and not any(key in payload for key in expected):
        raise ValueError(
            f"{tool_name} result requires one of: {', '.join(expected)}"
        )
    for key in expected:
        if key not in payload:
            continue
        expected_type = _EXPECTED_RESULT_TYPES[key]
        if not isinstance(payload[key], expected_type):
            raise TypeError(
                f"{tool_name} result field {key!r} must be "
                f"{expected_type.__name__}"
            )
    health = payload.get("health")
    if isinstance(health, dict):
        raw_status = health.get("status")
        status = str(getattr(raw_status, "value", raw_status) or "").strip().lower()
        expected_availability = {
            "partial": "partial",
            "empty": "empty",
            "unavailable": "unavailable",
        }.get(status, "available")
        if validated.availability != expected_availability:
            raise ValueError("quant result availability differs from data health")
    envelope_keys = {
        "availability",
        "query_scope",
        "scope_fingerprint",
        "summary_text",
        "evidence",
        "tool_name",
    }
    if tool_name in _EXPECTED_RESULT_KEYS and not (set(payload) - envelope_keys):
        raise ValueError(f"{tool_name} result contains no domain payload")
    return validated.model_dump(mode="json")


def quant_tool_output_schema(tool_name: str | None = None) -> dict[str, Any]:
    schema = QuantToolResultEnvelope.model_json_schema()
    expected = _EXPECTED_RESULT_KEYS.get(str(tool_name or ""), ())
    if not expected:
        return schema
    properties = schema.setdefault("properties", {})
    json_types = {
        dict: "object",
        list: "array",
        str: "string",
    }
    required = schema.setdefault("required", [])
    for key in expected:
        properties[key] = {"type": json_types[_EXPECTED_RESULT_TYPES[key]]}
        if key not in required:
            required.append(key)
    return schema


def make_quant_query_scope(
    *,
    ledger_id: str,
    tool_name: str,
    as_of: str,
    timezone: str,
    reporting_currency: str,
    arguments: dict[str, Any],
    start_date: str | None = None,
    end_date: str | None = None,
    category_range: dict[str, Any] | None = None,
    exclude_from_ei: bool | None = None,
) -> dict[str, Any]:
    payload = canonical_scope_payload(
        {
            "ledger_id": ledger_id,
            "entity_scope": f"ledger:{ledger_id}",
            "tool_name": tool_name,
            "as_of": as_of,
            "timezone": timezone,
            "reporting_currency": reporting_currency.upper(),
            "start_date": start_date,
            "end_date": end_date,
            "category_range": category_range,
            "exclude_from_ei": exclude_from_ei,
            "arguments": arguments,
        }
    )
    payload["scope_fingerprint"] = scope_fingerprint(payload)
    return QuantToolQueryScope.model_validate(payload).model_dump(mode="json")


__all__ = [
    "QuantCategoryRange",
    "QuantToolQueryScope",
    "QuantToolResultEnvelope",
    "make_quant_query_scope",
    "quant_tool_output_schema",
    "validate_quant_tool_result",
]
