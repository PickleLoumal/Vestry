"""Request-scoped onboarding context for the chat runtime.

The onboarding application service owns validation and persistence.  This module
only projects that owner-scoped state into a chat turn so the model can work on
the reversible draft for the current step.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from copy import deepcopy
from hashlib import sha256
from typing import TYPE_CHECKING, Any, Protocol

from pydantic import TypeAdapter

from vestry.application.services.subscription_schedule_contract import (
    subscription_schedule_tool_schema,
)
from vestry.ledger.tag_query import CANONICAL_LEDGER_TAGS
from vestry.onboarding.errors import InvalidStageDraftError
from vestry.orchestrator.ask_user_question import ASK_USER_QUESTION_TOOL_NAME
from vestry.orchestrator.tool_contract import (
    ResourceClaim,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolPermissionSpec,
    ToolResultSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.presentation.schemas.goals import GoalDecimal

if TYPE_CHECKING:
    from vestry.runtime.loop.context import TurnContextSnapshot


ONBOARDING_STATE_READ_TOOL_NAME = "onboarding_state_read"
ONBOARDING_BASELINE_DRAFT_UPDATE_TOOL_NAME = "onboarding_baseline_draft_update"
ONBOARDING_PROFILE_DRAFT_UPDATE_TOOL_NAME = "onboarding_profile_draft_update"
ONBOARDING_ACCOUNTS_DRAFT_UPDATE_TOOL_NAME = "onboarding_accounts_draft_update"
ONBOARDING_CATEGORIES_DRAFT_UPDATE_TOOL_NAME = "onboarding_categories_draft_update"
ONBOARDING_BUDGET_DRAFT_UPDATE_TOOL_NAME = "onboarding_budget_draft_update"
ONBOARDING_STAGE_REVIEW_TOOL_NAME = "onboarding_stage_review"
ONBOARDING_COMPLETE_TOOL_NAME = "onboarding_complete"
# Legacy exports remain import-safe while new sessions never enable them.
ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME = (
    "onboarding_profile_goals_draft_update"
)
ONBOARDING_STAGE_CONFIRM_TOOL_NAME = "onboarding_stage_confirm"

_DRAFT_TOOL_BY_STEP = {
    "baseline": ONBOARDING_BASELINE_DRAFT_UPDATE_TOOL_NAME,
    "profile": ONBOARDING_PROFILE_DRAFT_UPDATE_TOOL_NAME,
    "accounts": ONBOARDING_ACCOUNTS_DRAFT_UPDATE_TOOL_NAME,
    "categories": ONBOARDING_CATEGORIES_DRAFT_UPDATE_TOOL_NAME,
    "budget": ONBOARDING_BUDGET_DRAFT_UPDATE_TOOL_NAME,
}
_ACTIONABLE_STEPS = frozenset((*_DRAFT_TOOL_BY_STEP, "review"))
_ACTIVE_STATUSES = frozenset({"not_started", "in_progress"})
_ALL_STAGE_STEPS = (*_DRAFT_TOOL_BY_STEP, "review")
_PROFILE_PREFERENCE_KEYS = (
    "language",
    "tone",
    "explanation_depth",
    "risk_posture",
    "notes",
)
_GOAL_DECIMAL_WIRE_SCHEMA = TypeAdapter(GoalDecimal).json_schema()


class OnboardingRuntimeFacade(Protocol):
    async def get_state(self, owner_user_id: str) -> object: ...

    async def replace_stage_draft(
        self,
        owner_user_id: str,
        step: str,
        draft: Mapping[str, Any],
        expected_version: int,
    ) -> object: ...

    async def confirm(
        self,
        owner_user_id: str,
        step: str,
        expected_version: int,
    ) -> object: ...

    async def review_stage(
        self,
        owner_user_id: str,
        step: str,
        expected_version: int,
    ) -> object: ...

    async def complete(
        self,
        owner_user_id: str,
        stage_versions: Mapping[str, int],
    ) -> object: ...


OnboardingFacadeFactory = Callable[[], OnboardingRuntimeFacade]


def _onboarding_provider_options(binding: Any) -> dict[str, Any]:
    """Project the slot binding's effective mode into the turn context."""

    from vestry.runtime.model_routing.clients import provider_options_for_binding

    return provider_options_for_binding(binding) or {}


def build_onboarding_runtime_facade() -> OnboardingRuntimeFacade:
    """Resolve the application facade lazily to keep orchestrator imports acyclic."""

    from vestry.onboarding.service import build_onboarding_service

    return build_onboarding_service()


def _state_payload(state: object) -> dict[str, Any]:
    if isinstance(state, Mapping):
        return {str(key): value for key, value in state.items()}
    to_dict = getattr(state, "to_dict", None)
    if callable(to_dict):
        payload = to_dict()
        if isinstance(payload, Mapping):
            return {str(key): value for key, value in payload.items()}
    model_dump = getattr(state, "model_dump", None)
    if callable(model_dump):
        payload = model_dump(mode="json")
        if isinstance(payload, Mapping):
            return {str(key): value for key, value in payload.items()}
    raise TypeError("Onboarding facade returned an unsupported state payload")


def _confirmed_profile_preferences(payload: Mapping[str, Any]) -> dict[str, Any]:
    if payload.get("status") != "completed":
        return {}
    steps = payload.get("steps")
    if not isinstance(steps, list):
        return {}
    for stage in steps:
        if not isinstance(stage, Mapping):
            continue
        if stage.get("step") != "profile_goals" or stage.get("status") != "confirmed":
            continue
        draft = stage.get("draft")
        preferences = draft.get("preferences") if isinstance(draft, Mapping) else None
        if not isinstance(preferences, Mapping):
            return {}
        return {
            key: value
            for key in _PROFILE_PREFERENCE_KEYS
            if (value := preferences.get(key)) is not None
        }
    return {}


def _normalized_route(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    route = value.strip()
    if len(route) > 1:
        route = route.rstrip("/")
    return route or None


def is_onboarding_route(value: str | None) -> bool:
    return _normalized_route(value) == "/onboarding"


def _enabled_tool_names(*, active: bool, current_step: str | None) -> tuple[str, ...]:
    if not active or current_step not in _ACTIONABLE_STEPS:
        return ()
    if current_step == "review":
        return (
            ASK_USER_QUESTION_TOOL_NAME,
            ONBOARDING_STATE_READ_TOOL_NAME,
            ONBOARDING_COMPLETE_TOOL_NAME,
        )
    return (
        ASK_USER_QUESTION_TOOL_NAME,
        ONBOARDING_STATE_READ_TOOL_NAME,
        _DRAFT_TOOL_BY_STEP[current_step],
        ONBOARDING_STAGE_REVIEW_TOOL_NAME,
    )


def _onboarding_tool_enabled(name: str) -> Callable[[object], bool]:
    def _is_enabled(request: object) -> bool:
        mode = getattr(request, "mode", None)
        enabled_names = getattr(request, "enabled_tool_names", frozenset())
        return mode == "chat" and name in enabled_names

    return _is_enabled


def _object_schema(
    properties: Mapping[str, Any],
    *,
    required: tuple[str, ...] = (),
    additional_properties: bool = False,
) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": dict(properties),
        "additionalProperties": additional_properties,
    }
    if required:
        schema["required"] = list(required)
    return schema


def _draft_object_schema(
    properties: Mapping[str, Any],
    *,
    required: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Allow forward-compatible top-level fields in a reversible draft patch."""

    return _object_schema(
        properties,
        required=required,
        additional_properties=True,
    )


def _goal_factor_schema() -> dict[str, Any]:
    return _draft_object_schema(
        {
            "metric_key": {
                "type": "string",
                "enum": [
                    "net_worth",
                    "liquid_assets",
                    "monthly_income",
                    "monthly_expense",
                    "monthly_net_cash_flow",
                    "savings_rate_percent",
                    "liquidity_coverage_months",
                    "survival_runway_months",
                ],
            },
            "scope": _object_schema(
                {"type": {"type": "string", "enum": ["ledger"]}},
                required=("type",),
            ),
            "window": _object_schema(
                {
                    "kind": {
                        "type": "string",
                        "enum": [
                            "current_position",
                            "calendar_month",
                            "trailing_months",
                        ],
                    },
                    "months": {"type": "integer", "minimum": 1, "maximum": 24},
                },
                required=("kind",),
            ),
            "presentation_role": {
                "type": "string",
                "enum": ["primary", "supporting"],
            },
            "health_effect": {
                "type": "string",
                "enum": ["required", "informational"],
            },
            "direction": {"type": "string", "enum": ["at_least", "at_most"]},
            "healthy_boundary": dict(_GOAL_DECIMAL_WIRE_SCHEMA),
            "critical_boundary": dict(_GOAL_DECIMAL_WIRE_SCHEMA),
        },
        required=(
            "metric_key",
            "scope",
            "window",
            "presentation_role",
            "health_effect",
            "direction",
            "healthy_boundary",
            "critical_boundary",
        ),
    )


_PROFILE_GOALS_DRAFT_SCHEMA = _draft_object_schema(
    {
        "about_me": _draft_object_schema(
            {
                "preferred_name": {"type": "string", "minLength": 1, "maxLength": 120},
                "age": {"type": "integer", "minimum": 1, "maximum": 120},
                "gender": {"type": "string", "maxLength": 64},
                "occupation": {"type": "string", "maxLength": 120},
            }
        ),
        "preferences": _draft_object_schema(
            {
                "language": {
                    "type": "string",
                    "minLength": 2,
                    "maxLength": 32,
                    "pattern": r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$",
                },
                "tone": {
                    "type": "string",
                    "enum": ["concise", "balanced", "coach"],
                },
                "explanation_depth": {
                    "type": "string",
                    "enum": ["brief", "standard", "deep"],
                },
                "risk_posture": {
                    "type": "string",
                    "enum": ["conservative", "balanced", "growth"],
                },
                "notes": {"type": "string"},
            }
        ),
        "goals": {
            "type": "array",
            "maxItems": 3,
            "items": _draft_object_schema(
                {
                    "draft_id": {"type": "string"},
                    "title": {"type": "string"},
                    "priority": {
                        "type": "string",
                        "enum": ["none", "urgent", "high", "medium", "low"],
                    },
                    "factors": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 6,
                        "items": _goal_factor_schema(),
                    },
                    "effective_from": {
                        "type": "string",
                        "pattern": r"^\d{4}-\d{2}-\d{2}$",
                        "description": (
                            "ISO date when this Goal definition takes effect."
                        ),
                    },
                    "rationale": {"type": "string"},
                },
                required=(
                    "draft_id",
                    "title",
                    "priority",
                    "factors",
                    "effective_from",
                ),
            ),
        },
    }
)

_ACCOUNTS_DRAFT_SCHEMA = _draft_object_schema(
    {
        "reporting_currency": {
            "type": "string",
            "minLength": 3,
            "maxLength": 3,
            "pattern": r"^[A-Za-z]{3}$",
            "description": "Three-letter reporting currency such as HKD or USD.",
        },
        "accounts": {
            "type": "array",
            "items": _draft_object_schema(
                {
                    "draft_id": {"type": "string"},
                    "name": {"type": "string"},
                    "account_type": {
                        "type": "string",
                        "enum": ["asset", "liability", "credit_card"],
                    },
                    "currency_code": {
                        "type": "string",
                        "minLength": 3,
                        "maxLength": 3,
                        "pattern": r"^[A-Za-z]{3}$",
                    },
                    "opening_balance": {"type": "number"},
                    "include_net_worth": {"type": "boolean"},
                    "notes": {"type": "string"},
                    "card_network": {
                        "type": "string",
                        "enum": ["generic", "visa", "mastercard", "unionpay"],
                    },
                    "card_last4": {
                        "type": "string",
                        "pattern": r"^\d{4}$",
                    },
                    "credit_card": _draft_object_schema(
                        {
                            "issuer": {"type": "string", "maxLength": 255},
                            "credit_limit": {"type": "number", "minimum": 0},
                            "statement_day": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 31,
                            },
                            "payment_due_day": {
                                "type": "integer",
                                "minimum": 1,
                                "maximum": 31,
                            },
                            "autopay_mode": {
                                "type": "string",
                                "enum": [
                                    "off",
                                    "minimum_due",
                                    "statement_balance",
                                    "full_balance",
                                ],
                            },
                            "minimum_payment_rule": {
                                "type": "string",
                                "enum": ["issuer_default", "fixed_amount"],
                            },
                            "minimum_payment_fixed_amount": {
                                "type": "number",
                                "minimum": 0,
                            },
                            "default_funding_account_id": {"type": "string"},
                        }
                    ),
                },
                required=(
                    "draft_id",
                    "name",
                    "account_type",
                    "currency_code",
                    "opening_balance",
                    "include_net_worth",
                ),
            ),
        },
    }
)

_CATEGORIES_DRAFT_SCHEMA = _draft_object_schema(
    {
        "hierarchy_mode": {"type": "string", "enum": ["single", "multi"]},
        "categories": {
            "type": "array",
            "items": _object_schema(
                {
                    "draft_id": {"type": "string"},
                    "semantic_id": {"type": "string"},
                    "name": {"type": "string"},
                    "category_type": {
                        "type": "string",
                        "enum": ["income", "expense"],
                    },
                    "parent_draft_id": {"type": "string"},
                    "notes": {"type": "string"},
                    "icon_key": {"type": "string"},
                },
                required=("draft_id", "name", "category_type"),
            ),
        },
    }
)

_BUDGET_DRAFT_SCHEMA = _draft_object_schema(
    {
        "month": {
            "type": "string",
            "pattern": r"^\d{4}-(0[1-9]|1[0-2])$",
            "description": "Budget start month in YYYY-MM format.",
        },
        "scope": {"type": "string", "enum": ["from_month"]},
        "currency": {
            "type": "string",
            "minLength": 3,
            "maxLength": 3,
            "pattern": r"^[A-Za-z]{3}$",
        },
        "net_monthly_income": {"type": "number", "minimum": 0},
        "fixed_monthly_expenses": {"type": "number", "minimum": 0},
        "savings_target_amount": {"type": "number", "minimum": 0},
        "total_amount": {"type": "number", "minimum": 0},
        "allocations": {
            "type": "array",
            "items": _draft_object_schema(
                {
                    "category_id": {"type": "string"},
                    "amount": {"type": "number", "minimum": 0},
                },
                required=("category_id", "amount"),
            ),
        },
        "tag_allocations": {
            "type": "array",
            "items": _draft_object_schema(
                {
                    "tag": {
                        "type": "string",
                        "enum": [
                            "Fixed Expenses",
                            "Daily Expenses",
                            "Unexpected Expenses",
                        ],
                    },
                    "amount": {"type": "number", "minimum": 0},
                },
                required=("tag", "amount"),
            ),
        },
        "notes": {"type": "string"},
    }
)

_DRAFT_SCHEMA_BY_STEP = {
    "baseline": _draft_object_schema(
        {
            "reporting_currency": {"type": "string"},
            "preferred_name": {"type": "string"},
            "average_monthly_take_home_income": {"type": "number"},
            "average_monthly_all_in_expenses": {"type": "number"},
            "income_stability": {
                "type": "string",
                "enum": ["stable", "somewhat_variable", "highly_variable"],
            },
            "expense_tag_percentages": _object_schema(
                {
                    "Fixed Expenses": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 100,
                        "description": "Canonical key for fixed/固定支出 share.",
                    },
                    "Daily Expenses": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 100,
                        "description": "Canonical key for daily/日常开支 share.",
                    },
                    "Unexpected Expenses": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 100,
                        "description": "Canonical key for unexpected/意外支出 share.",
                    },
                },
                required=CANONICAL_LEDGER_TAGS,
            ),
        }
    ),
    "profile": _draft_object_schema(
        {
            "age_band": {
                "type": "string",
                "enum": [
                    "under_25",
                    "25_34",
                    "35_44",
                    "45_54",
                    "55_64",
                    "65_plus",
                ],
                "description": "Use the canonical value for the user's age band.",
            },
            "employment_status": {
                "type": "string",
                "enum": [
                    "employed",
                    "self_employed",
                    "freelance_contract",
                    "student",
                    "not_working",
                    "retired",
                ],
                "description": (
                    "Use the canonical value matching the user's selected status."
                ),
            },
            "risk_posture": {
                "type": "string",
                "enum": ["conservative", "balanced", "growth"],
            },
            "primary_financial_goal": {"type": "string"},
            "recommendation_inputs_version": {
                "type": "integer",
                "minimum": 1,
                "maximum": 1,
            },
            "household_responsibilities": {
                "type": "array",
                "items": {
                    "type": "string",
                    "enum": [
                        "dependent_children",
                        "adult_dependents",
                        "recurring_family_support",
                        "pets",
                    ],
                },
            },
            "housing_status": {
                "type": "string",
                "enum": [
                    "no_direct_cost",
                    "rent",
                    "own_with_mortgage",
                    "own_outright",
                    "other_shared",
                ],
            },
            "off_ledger_assets": {
                "type": "array",
                "items": {
                    "type": "string",
                    "enum": [
                        "investment_portfolio",
                        "income_property",
                        "business_ownership",
                        "retirement_pension",
                    ],
                },
            },
        }
    ),
    "accounts": _draft_object_schema(
        {
            "cash_accounts": {
                "type": "array",
                "items": _object_schema(
                    {
                        "draft_id": {"type": "string", "minLength": 1},
                        "name": {"type": "string", "minLength": 1},
                        "currency_code": {
                            "type": "string",
                            "pattern": r"^[A-Za-z]{3}$",
                        },
                        "balance": {
                            "type": "number",
                            "description": (
                                "Exact balance in this account's currency; preserve "
                                "the currency's ISO 4217 minor-unit precision."
                            ),
                        },
                    },
                    required=(
                        "draft_id",
                        "name",
                        "currency_code",
                        "balance",
                    ),
                ),
            },
            "has_credit_cards": {"type": "boolean"},
            "credit_cards": {
                "type": "array",
                "items": _object_schema(
                    {
                        "draft_id": {"type": "string", "minLength": 1},
                        "name": {"type": "string", "minLength": 1},
                        "card_network": {
                            "type": "string",
                            "enum": ["visa", "mastercard", "unionpay", "generic"],
                            "description": (
                                "Required user-supplied network. Use generic only "
                                "when the user explicitly selects Other; never infer."
                            ),
                        },
                        "card_last4": {
                            "type": "string",
                            "pattern": r"^\d{4}$",
                            "description": "Required; never invent a placeholder.",
                        },
                        "currency_code": {
                            "type": "string",
                            "pattern": r"^[A-Za-z]{3}$",
                        },
                        "bank_total_exposure": {
                            "type": "number",
                            "minimum": 0,
                            "description": (
                                "Positive outstanding exposure even if the bank UI "
                                "shows the liability with a minus sign."
                            ),
                        },
                        "credit_limit": {"type": "number", "exclusiveMinimum": 0},
                        "statement_day": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 31,
                        },
                        "payment_due_day": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 31,
                            "description": (
                                "Day of month. Each due date is the next configured "
                                "calendar day strictly after statement close; there "
                                "is no universal minimum-day gap."
                            ),
                        },
                        "default_funding_cash_account_draft_id": {"type": "string"},
                    },
                    required=(
                        "draft_id",
                        "name",
                        "card_network",
                        "card_last4",
                        "currency_code",
                        "bank_total_exposure",
                        "credit_limit",
                        "statement_day",
                        "payment_due_day",
                    ),
                ),
            },
            "installments": {
                "type": "array",
                "items": _object_schema(
                    {
                        "draft_id": {"type": "string", "minLength": 1},
                        "credit_card_draft_id": {"type": "string", "minLength": 1},
                        "name": {"type": "string", "minLength": 1},
                        "amount_basis": {
                            "type": "string",
                            "enum": [
                                "repayment_total",
                                "repayment_per_period",
                                "principal_total",
                                "principal_per_period",
                            ],
                        },
                        "amount": {
                            "type": "number",
                            "exclusiveMinimum": 0,
                            "description": "Amount interpreted only by amount_basis.",
                        },
                        "fee_basis": {
                            "type": "string",
                            "enum": ["none", "total", "per_period"],
                        },
                        "fee_amount": {
                            "type": "number",
                            "minimum": 0,
                            "description": "Omit only when fee_basis is none.",
                        },
                        "installments_total": {
                            "type": "integer",
                            "enum": [3, 6, 12, 24],
                        },
                        "installments_paid": {"type": "integer", "minimum": 0},
                        "start_date": {
                            "type": "string",
                            "pattern": r"^\d{4}-\d{2}-\d{2}$",
                        },
                        "next_due_date": {
                            "type": "string",
                            "pattern": r"^\d{4}-\d{2}-\d{2}$",
                        },
                    },
                    required=(
                        "draft_id",
                        "credit_card_draft_id",
                        "name",
                        "amount_basis",
                        "amount",
                        "fee_basis",
                        "installments_total",
                        "installments_paid",
                        "start_date",
                        "next_due_date",
                    ),
                ),
            },
            "has_subscriptions": {"type": "boolean"},
            "subscriptions": {
                "type": "array",
                "items": _object_schema(
                    {
                        "draft_id": {"type": "string", "minLength": 1},
                        "name": {"type": "string", "minLength": 1},
                        "amount": {"type": "number", "exclusiveMinimum": 0},
                        "currency": {
                            "type": "string",
                            "pattern": r"^[A-Za-z]{3}$",
                        },
                        "schedule": subscription_schedule_tool_schema(),
                        "account_draft_id": {"type": "string", "minLength": 1},
                        "source_url": {"type": "string", "maxLength": 2000},
                        "auto_post": {"type": "boolean"},
                    },
                    required=(
                        "draft_id",
                        "name",
                        "amount",
                        "currency",
                        "schedule",
                        "account_draft_id",
                    ),
                ),
            },
        }
    ),
    "categories": _CATEGORIES_DRAFT_SCHEMA,
    "budget": _draft_object_schema(
        {
            "month": {"type": "string"},
            "currency": {"type": "string"},
            "planned_monthly_savings": {"type": "number"},
            "ordinary_expense_budget": {"type": "number"},
            "category_allocations": {
                "type": "array",
                "items": _object_schema(
                    {
                        "category_draft_id": {"type": "string", "minLength": 1},
                        "amount": {"type": "number", "minimum": 0},
                    },
                    required=("category_draft_id", "amount"),
                ),
            },
            "tag_allocations": {
                "type": "array",
                "items": _object_schema(
                    {
                        "tag": {
                            "type": "string",
                            "enum": list(CANONICAL_LEDGER_TAGS),
                        },
                        "amount": {"type": "number", "minimum": 0},
                    },
                    required=("tag", "amount"),
                ),
            },
            "negative_cash_flow_confirmed": {"type": "boolean"},
        }
    ),
}


def _canonical_expense_tag_key(raw_key: object) -> str:
    quote_characters = "'\"`\u201c\u201d\u2018\u2019"
    cleaned = str(raw_key).strip().strip(quote_characters)
    if cleaned not in CANONICAL_LEDGER_TAGS:
        raise ValueError(
            "expense_tag_percentages keys must be Fixed Expenses, "
            "Daily Expenses, or Unexpected Expenses"
        )
    return cleaned


def _stable_draft_id(prefix: str, name: object) -> str | None:
    if not isinstance(name, str) or not name.strip():
        return None
    digest = sha256(name.strip().casefold().encode("utf-8")).hexdigest()[:12]
    return f"{prefix}-{digest}"


def _rename_aliases(
    row: Mapping[str, Any], aliases: Mapping[str, str]
) -> dict[str, Any]:
    normalized = dict(row)
    for alias, canonical in aliases.items():
        if canonical not in normalized and alias in normalized:
            normalized[canonical] = normalized[alias]
        normalized.pop(alias, None)
    return normalized


def _normalize_profile_draft(draft: Mapping[str, Any]) -> dict[str, Any]:
    normalized = dict(draft)
    age_aliases = {
        "<25": "under_25",
        "under 25": "under_25",
        "under_25": "under_25",
        "25\u201334": "25_34",
        "25-34": "25_34",
        "35\u201344": "35_44",
        "35-44": "35_44",
        "45\u201354": "45_54",
        "45-54": "45_54",
        "55\u201364": "55_64",
        "55-64": "55_64",
        "65+": "65_plus",
    }
    employment_aliases = {
        "employed": "employed",
        "self-employed": "self_employed",
        "self employed": "self_employed",
        "freelance/contract": "freelance_contract",
        "freelance": "freelance_contract",
        "student": "student",
        "not working": "not_working",
        "unemployed": "not_working",
        "retired": "retired",
    }
    raw_age = normalized.get("age_band")
    if isinstance(raw_age, str):
        normalized["age_band"] = age_aliases.get(
            raw_age.strip().casefold(), raw_age.strip()
        )
    raw_employment = normalized.get("employment_status")
    if isinstance(raw_employment, str):
        normalized["employment_status"] = employment_aliases.get(
            raw_employment.strip().casefold(), raw_employment.strip()
        )
    list_aliases = {
        "household_responsibilities": {
            "children": "dependent_children",
            "dependent children": "dependent_children",
            "adult dependents": "adult_dependents",
            "adult care": "adult_dependents",
            "family support": "recurring_family_support",
            "recurring family support": "recurring_family_support",
            "pets": "pets",
        },
        "off_ledger_assets": {
            "investments": "investment_portfolio",
            "investment portfolio": "investment_portfolio",
            "rental property": "income_property",
            "income property": "income_property",
            "business": "business_ownership",
            "business ownership": "business_ownership",
            "pension": "retirement_pension",
            "retirement pension": "retirement_pension",
        },
    }
    for field, aliases in list_aliases.items():
        raw_values = normalized.get(field)
        if not isinstance(raw_values, list):
            continue
        values: list[Any] = []
        for raw_value in raw_values:
            value = (
                aliases.get(raw_value.strip().casefold(), raw_value.strip())
                if isinstance(raw_value, str)
                else raw_value
            )
            if value not in values:
                values.append(value)
        normalized[field] = values
    raw_housing = normalized.get("housing_status")
    if isinstance(raw_housing, str):
        housing_aliases = {
            "no direct cost": "no_direct_cost",
            "rent free": "no_direct_cost",
            "rent": "rent",
            "renting": "rent",
            "own with mortgage": "own_with_mortgage",
            "mortgage": "own_with_mortgage",
            "own outright": "own_outright",
            "other shared": "other_shared",
            "shared": "other_shared",
        }
        normalized["housing_status"] = housing_aliases.get(
            raw_housing.strip().casefold(), raw_housing.strip()
        )
    return normalized


def _normalize_account_rows(draft: Mapping[str, Any]) -> dict[str, Any]:
    normalized = dict(draft)
    raw_cash_accounts = normalized.get("cash_accounts")
    if isinstance(raw_cash_accounts, list):
        cash_accounts: list[Any] = []
        for raw_row in raw_cash_accounts:
            if not isinstance(raw_row, Mapping):
                cash_accounts.append(raw_row)
                continue
            row = _rename_aliases(
                raw_row,
                {
                    "currency": "currency_code",
                    "as_of_date": "balance_as_of",
                    "opening_balance": "balance",
                },
            )
            row.setdefault("draft_id", _stable_draft_id("cash", row.get("name")))
            if row.get("draft_id") is None:
                row.pop("draft_id", None)
            if isinstance(row.get("currency_code"), str):
                row["currency_code"] = row["currency_code"].upper()
            cash_accounts.append(row)
        normalized["cash_accounts"] = cash_accounts

    raw_cards = normalized.get("credit_cards")
    if isinstance(raw_cards, list):
        credit_cards: list[Any] = []
        for raw_row in raw_cards:
            if not isinstance(raw_row, Mapping):
                credit_cards.append(raw_row)
                continue
            row = _rename_aliases(
                raw_row,
                {
                    "network": "card_network",
                    "last_four": "card_last4",
                    "currency": "currency_code",
                    "balance": "bank_total_exposure",
                    "limit": "credit_limit",
                    "due_day": "payment_due_day",
                },
            )
            row.setdefault("draft_id", _stable_draft_id("card", row.get("name")))
            if row.get("draft_id") is None:
                row.pop("draft_id", None)
            if isinstance(row.get("currency_code"), str):
                row["currency_code"] = row["currency_code"].upper()
            if isinstance(row.get("card_network"), str):
                network = row["card_network"].strip().casefold()
                row["card_network"] = {
                    "master card": "mastercard",
                    "union pay": "unionpay",
                    "unipay": "unionpay",
                    "other": "generic",
                }.get(network, network)
            exposure = row.get("bank_total_exposure")
            if isinstance(exposure, int | float) and not isinstance(exposure, bool):
                row["bank_total_exposure"] = abs(exposure)
            behavior = row.get("repayment_behavior")
            if isinstance(behavior, str):
                behavior_aliases = {
                    "full_payment": "full",
                    "fully_paid": "full",
                    "fully paid": "full",
                    "minimum_payment": "minimum",
                    "minimum paid": "minimum",
                }
                row["repayment_behavior"] = behavior_aliases.get(
                    behavior.strip().casefold(), behavior.strip().casefold()
                )
            credit_cards.append(row)
        normalized["credit_cards"] = credit_cards
        normalized.setdefault("has_credit_cards", bool(credit_cards))

    raw_installments = normalized.get("installments")
    if isinstance(raw_installments, list):
        installments: list[Any] = []
        for raw_row in raw_installments:
            if not isinstance(raw_row, Mapping):
                installments.append(raw_row)
                continue
            row = _rename_aliases(
                raw_row,
                {
                    "card_draft_id": "credit_card_draft_id",
                    "total_terms": "installments_total",
                    "paid_terms": "installments_paid",
                    "first_payment_due_date": "start_date",
                    "first_due_date": "start_date",
                    "due_date": "next_due_date",
                },
            )
            if row.get("amount_basis") is None:
                if row.get("original_total_repayment_amount") is not None:
                    row["amount_basis"] = "repayment_total"
                    row["amount"] = row["original_total_repayment_amount"]
                elif row.get("total_amount") is not None:
                    row["amount_basis"] = "repayment_total"
                    row["amount"] = row["total_amount"]
                elif row.get("principal_amount") is not None:
                    row["amount_basis"] = "principal_total"
                    row["amount"] = row["principal_amount"]
                elif row.get("original_amount") is not None:
                    row["amount_basis"] = "principal_total"
                    row["amount"] = row["original_amount"]
            if row.get("fee_basis") is None:
                if row.get("fee_per_period") is not None:
                    row["fee_basis"] = "per_period"
                    row["fee_amount"] = row["fee_per_period"]
                elif row.get("fee_total") is not None:
                    row["fee_basis"] = "total"
                    row["fee_amount"] = row["fee_total"]
                elif row.get("fees") is not None:
                    row["fee_basis"] = "total"
                    row["fee_amount"] = row["fees"]
                else:
                    row["fee_basis"] = "none"
            row.setdefault("draft_id", _stable_draft_id("installment", row.get("name")))
            if row.get("draft_id") is None:
                row.pop("draft_id", None)
            installments.append(row)
        normalized["installments"] = installments

    raw_subscriptions = normalized.get("subscriptions")
    if isinstance(raw_subscriptions, list):
        subscriptions: list[Any] = []
        for raw_row in raw_subscriptions:
            if not isinstance(raw_row, Mapping):
                subscriptions.append(raw_row)
                continue
            row = _rename_aliases(
                raw_row,
                {
                    "price": "amount",
                    "currency_code": "currency",
                    "account_id": "account_draft_id",
                },
            )
            row.setdefault(
                "draft_id", _stable_draft_id("subscription", row.get("name"))
            )
            if row.get("draft_id") is None:
                row.pop("draft_id", None)
            if isinstance(row.get("currency"), str):
                row["currency"] = row["currency"].upper()
            subscriptions.append(row)
        normalized["subscriptions"] = subscriptions
        normalized.setdefault("has_subscriptions", bool(subscriptions))
    return normalized


def _normalize_budget_draft(draft: Mapping[str, Any]) -> dict[str, Any]:
    normalized = dict(draft)
    raw_category_allocations = normalized.get("category_allocations")
    if isinstance(raw_category_allocations, list):
        allocations: list[Any] = []
        for raw_row in raw_category_allocations:
            if not isinstance(raw_row, Mapping):
                allocations.append(raw_row)
                continue
            allocations.append(
                _rename_aliases(
                    raw_row,
                    {
                        "draft_id": "category_draft_id",
                        "category_id": "category_draft_id",
                    },
                )
            )
        normalized["category_allocations"] = allocations
    return normalized


def _normalize_runtime_draft(step: str, draft: Mapping[str, Any]) -> dict[str, Any]:
    normalized = dict(draft)
    if step == "profile":
        normalized = _normalize_profile_draft(normalized)
    elif step == "accounts":
        normalized = _normalize_account_rows(normalized)
    elif step == "budget":
        normalized = _normalize_budget_draft(normalized)
    if step == "baseline":
        raw_percentages = normalized.get("expense_tag_percentages")
        if isinstance(raw_percentages, Mapping):
            percentages: dict[str, Any] = {}
            for raw_key, value in raw_percentages.items():
                canonical = _canonical_expense_tag_key(raw_key)
                if canonical in percentages and percentages[canonical] != value:
                    raise ValueError(
                        "expense_tag_percentages contains conflicting aliases for "
                        f"{canonical}"
                    )
                percentages[canonical] = value
            normalized["expense_tag_percentages"] = percentages
    if step == "budget":
        raw_allocations = normalized.get("tag_allocations")
        if isinstance(raw_allocations, list):
            allocations: list[Any] = []
            for raw_row in raw_allocations:
                if not isinstance(raw_row, Mapping) or "tag" not in raw_row:
                    allocations.append(raw_row)
                    continue
                row = dict(raw_row)
                row["tag"] = _canonical_expense_tag_key(row["tag"])
                allocations.append(row)
            normalized["tag_allocations"] = allocations
    return normalized


def _stage_draft_from_payload(payload: Mapping[str, Any], step: str) -> dict[str, Any]:
    stages = payload.get("steps")
    if not isinstance(stages, list):
        return {}
    for stage in stages:
        if not isinstance(stage, Mapping) or stage.get("step") != step:
            continue
        draft = stage.get("draft")
        return dict(draft) if isinstance(draft, Mapping) else {}
    return {}


def _merge_runtime_draft(
    *,
    step: str,
    current: Mapping[str, Any],
    patch: Mapping[str, Any],
) -> dict[str, Any]:
    merged = {**current, **patch}
    if step == "baseline":
        old_percentages = current.get("expense_tag_percentages")
        new_percentages = patch.get("expense_tag_percentages")
        if isinstance(old_percentages, Mapping) and isinstance(
            new_percentages, Mapping
        ):
            merged["expense_tag_percentages"] = {
                **old_percentages,
                **new_percentages,
            }
    return merged


def _json_safe_validation_detail(detail: Mapping[str, Any]) -> dict[str, Any]:
    normalized = dict(detail)
    errors = normalized.get("errors")
    if isinstance(errors, list):
        normalized["errors"] = [
            {
                **error,
                "loc": list(error.get("loc") or ()),
            }
            if isinstance(error, Mapping)
            else error
            for error in errors
        ]
    return normalized


def _review_readiness(step: str, draft: dict[str, Any]) -> dict[str, Any]:
    from vestry.onboarding.drafts import validate_stage_draft
    from vestry.onboarding.models import OnboardingStep

    try:
        validate_stage_draft(OnboardingStep(step), draft)
    except InvalidStageDraftError as exc:
        detail = _json_safe_validation_detail(exc.to_detail())
        return {"ready": False, "errors": list(detail.get("errors") or [])}
    return {"ready": True, "errors": []}


def _draft_update_input_schema(step: str) -> dict[str, Any]:
    draft_schema = deepcopy(_DRAFT_SCHEMA_BY_STEP[step])
    return _object_schema(
        {
            "draft": draft_schema,
            "expected_version": {
                "type": "integer",
                "minimum": 0,
                "description": (
                    "Version from onboarding_state_read. The whole current-stage "
                    "draft is replaced atomically. Preserve existing fields and rows."
                ),
            },
        },
        required=("draft", "expected_version"),
    )


def _tool_def(
    *,
    name: str,
    description: str,
    input_schema: dict[str, Any],
    handler: Callable[..., Any],
    read_only: bool,
    summary_label: str,
) -> ToolDef:
    return ToolDef(
        name=name,
        input_schema=input_schema,
        handler=handler,
        description_builder=description,
        semantics=ToolSemanticsSpec(
            is_enabled=_onboarding_tool_enabled(name),
        ),
        catalog=ToolCatalogSpec(
            namespace="onboarding",
            permission_class="read" if read_only else "write",
            open_input_schema_paths=(
                ("$.properties.draft",)
                if name.endswith("_draft_update")
                else ()
            ),
            resource_claims=()
            if read_only
            else (ResourceClaim("onboarding_profile", "*", "write"),),
        ),
        # Draft writes are reversible and intentionally bypass the normal
        # formal-ledger permission card. Only the dedicated confirmation tool may
        # land the draft in goals/memory/ledger data.
        permissions=ToolPermissionSpec(
            check_permissions=lambda _context: PermissionDecision.allow()
        ),
        results=ToolResultSpec(never_persist=True),
        display=ToolDisplaySpec(
            user_facing_name="onboarding setup",
            group="onboarding",
            capability_kind="read" if read_only else "action",
            collapse_kind="read" if read_only else "default",
            result_kind="table",
            search_hint=description,
            activity_description=lambda _context: summary_label,
            tool_use_summary=lambda _context: summary_label,
            result_summary=lambda _context: summary_label,
        ),
    )


def make_onboarding_tool_defs(
    *,
    facade_factory: OnboardingFacadeFactory = build_onboarding_runtime_facade,
) -> tuple[ToolDef, ...]:
    """Return route-scoped state/draft tools for the shared chat registry."""

    async def _read(_arguments: dict[str, Any]) -> dict[str, Any]:
        return await read_onboarding_state_for_runtime(facade_factory=facade_factory)

    defs: list[ToolDef] = [
        _tool_def(
            name=ONBOARDING_STATE_READ_TOOL_NAME,
            description=(
                "Read the server-owned onboarding state, current step, current "
                "draft, and version. Use before replacing a draft. This never "
                "confirms or creates formal financial data."
            ),
            input_schema=_object_schema({}),
            handler=_read,
            read_only=True,
            summary_label="understanding your answer",
        )
    ]
    for step, name in _DRAFT_TOOL_BY_STEP.items():

        async def _update(
            arguments: dict[str, Any],
            *,
            _step: str = step,
        ) -> dict[str, Any]:
            return await replace_onboarding_draft_for_runtime(
                step=_step,
                arguments=arguments,
                facade_factory=facade_factory,
            )

        defs.append(
            _tool_def(
                name=name,
                description=(
                    f"Merge supplied fields into the reversible {step} onboarding "
                    "draft using the latest expected_version. Omitted fields and "
                    "rows are preserved. Never confirm "
                    "the stage or write formal goals, memory, accounts, categories, "
                    "or budgets."
                ),
                input_schema=_draft_update_input_schema(step),
                handler=_update,
                read_only=False,
                summary_label="writing to your profile",
            )
        )

    async def _review(arguments: dict[str, Any]) -> dict[str, Any]:
        return await review_onboarding_stage_for_runtime(
            arguments=arguments,
            facade_factory=facade_factory,
        )

    defs.append(
        ToolDef(
            name=ONBOARDING_STAGE_REVIEW_TOOL_NAME,
            input_schema=_object_schema(
                {
                    "step": {
                        "type": "string",
                        "enum": list(_DRAFT_TOOL_BY_STEP),
                        "description": "The current server-owned onboarding step.",
                    },
                    "expected_version": {
                        "type": "integer",
                        "minimum": 0,
                        "description": (
                            "Latest version returned by onboarding_state_read."
                        ),
                    },
                    "user_confirmed_next": {
                        "type": "boolean",
                        "description": (
                            "For accounts and categories, true only after the user "
                            "explicitly chooses to move to the next stage."
                        ),
                    },
                },
                required=("step", "expected_version"),
            ),
            handler=_review,
            description_builder=(
                "Strictly validate the current reversible draft and advance to the "
                "next onboarding stage. This never writes formal financial objects."
            ),
            semantics=ToolSemanticsSpec(
                is_enabled=_onboarding_tool_enabled(ONBOARDING_STAGE_REVIEW_TOOL_NAME),
            ),
            catalog=ToolCatalogSpec(
                namespace="onboarding",
                permission_class="write",
                resource_claims=(ResourceClaim("onboarding_profile", "*", "write"),),
            ),
            permissions=ToolPermissionSpec(
                check_permissions=lambda _context: PermissionDecision.allow()
            ),
            results=ToolResultSpec(never_persist=True),
            display=ToolDisplaySpec(
                user_facing_name="onboarding review",
                group="onboarding",
                capability_kind="action",
                collapse_kind="default",
                result_kind="table",
                search_hint="Validate this onboarding stage and continue",
            ),
        )
    )

    async def _complete(arguments: dict[str, Any]) -> dict[str, Any]:
        return await complete_onboarding_for_runtime(
            arguments=arguments,
            facade_factory=facade_factory,
        )

    defs.append(
        ToolDef(
            name=ONBOARDING_COMPLETE_TOOL_NAME,
            input_schema=_object_schema(
                {
                    "summary": {"type": "string", "minLength": 1, "maxLength": 1000},
                },
                required=("summary",),
            ),
            handler=_complete,
            description_builder=(
                "Present the final onboarding review for one explicit user approval, "
                "then idempotently apply all formal objects and return the first "
                "financial check-up snapshot."
            ),
            semantics=ToolSemanticsSpec(
                is_enabled=_onboarding_tool_enabled(ONBOARDING_COMPLETE_TOOL_NAME),
            ),
            catalog=ToolCatalogSpec(
                namespace="onboarding",
                permission_class="write",
                resource_claims=(
                    ResourceClaim("onboarding_profile", "*", "write"),
                    ResourceClaim("ledger", "*", "write"),
                ),
            ),
            permissions=ToolPermissionSpec(
                check_permissions=lambda _context: PermissionDecision.allow()
            ),
            results=ToolResultSpec(never_persist=True),
            display=ToolDisplaySpec(
                user_facing_name="complete financial setup",
                group="onboarding",
                capability_kind="action",
                collapse_kind="default",
                result_kind="table",
                search_hint="Confirm the full onboarding review",
            ),
        )
    )
    return tuple(defs)


async def read_onboarding_state_for_runtime(
    *,
    facade_factory: OnboardingFacadeFactory = build_onboarding_runtime_facade,
) -> dict[str, Any]:
    _facade, payload, _user_id = await _active_runtime_state(
        facade_factory=facade_factory
    )
    return payload


async def replace_onboarding_draft_for_runtime(
    *,
    step: str,
    arguments: Mapping[str, Any],
    facade_factory: OnboardingFacadeFactory = build_onboarding_runtime_facade,
) -> dict[str, Any]:
    if step not in _DRAFT_TOOL_BY_STEP:
        raise ValueError(f"Unsupported onboarding step: {step}")
    draft = arguments.get("draft")
    if not isinstance(draft, Mapping):
        raise ValueError("draft must be an object")
    expected_version = arguments.get("expected_version")
    if isinstance(expected_version, bool) or not isinstance(expected_version, int):
        raise ValueError("expected_version must be an integer")
    if expected_version < 0:
        raise ValueError("expected_version must be non-negative")

    facade, payload, user_id = await _active_runtime_state(
        facade_factory=facade_factory,
        expected_step=step,
    )
    current_draft = _stage_draft_from_payload(payload, step)
    normalized_patch = _normalize_runtime_draft(step, draft)
    merged_draft = _merge_runtime_draft(
        step=step,
        current=current_draft,
        patch=normalized_patch,
    )
    updated = await facade.replace_stage_draft(
        owner_user_id=user_id,
        step=step,
        draft=merged_draft,
        expected_version=expected_version,
    )
    result = _state_payload(updated)
    result["review_readiness"] = _review_readiness(step, merged_draft)
    return result


async def confirm_onboarding_stage_for_runtime(
    *,
    arguments: Mapping[str, Any],
    facade_factory: OnboardingFacadeFactory = build_onboarding_runtime_facade,
) -> dict[str, Any]:
    step = arguments.get("step")
    if not isinstance(step, str) or step not in _DRAFT_TOOL_BY_STEP:
        raise ValueError("step must be a supported onboarding step")
    expected_version = arguments.get("expected_version")
    if isinstance(expected_version, bool) or not isinstance(expected_version, int):
        raise ValueError("expected_version must be an integer")
    if expected_version < 0:
        raise ValueError("expected_version must be non-negative")

    facade, _payload, user_id = await _active_runtime_state(
        facade_factory=facade_factory,
        expected_step=step,
    )
    confirmation = await facade.confirm(
        owner_user_id=user_id,
        step=step,
        expected_version=expected_version,
    )
    confirmed_step = getattr(confirmation, "confirmed_step", step)
    confirmed_step_value = getattr(confirmed_step, "value", confirmed_step)
    return {
        "kind": "onboarding_stage_confirmation",
        "confirmed_step": str(confirmed_step_value),
        "created_entity_ids": list(getattr(confirmation, "created_entity_ids", ())),
        "idempotent_retry": bool(getattr(confirmation, "idempotent_retry", False)),
        "state": _state_payload(confirmation.state),
    }


async def review_onboarding_stage_for_runtime(
    *,
    arguments: Mapping[str, Any],
    facade_factory: OnboardingFacadeFactory = build_onboarding_runtime_facade,
) -> dict[str, Any]:
    step = arguments.get("step")
    if not isinstance(step, str) or step not in _DRAFT_TOOL_BY_STEP:
        raise ValueError("step must be a supported onboarding step")
    expected_version = arguments.get("expected_version")
    if isinstance(expected_version, bool) or not isinstance(expected_version, int):
        raise ValueError("expected_version must be an integer")
    if (
        step in {"accounts", "categories"}
        and arguments.get("user_confirmed_next") is not True
    ):
        raise ValueError(
            "user_confirmed_next must be true after the user explicitly chooses next"
        )
    facade, _payload, user_id = await _active_runtime_state(
        facade_factory=facade_factory,
        expected_step=step,
    )
    try:
        result = await facade.review_stage(
            owner_user_id=user_id,
            step=step,
            expected_version=expected_version,
        )
    except InvalidStageDraftError as exc:
        return {
            "kind": "onboarding_stage_review_validation",
            "reviewed": False,
            "reviewed_step": step,
            "validation": _json_safe_validation_detail(exc.to_detail()),
            "state": _payload,
            "instruction": (
                "Do not retry review yet. Ask for or correct only the listed fields."
            ),
        }
    reviewed_step = getattr(result, "reviewed_step", step)
    return {
        "kind": "onboarding_stage_review",
        "reviewed_step": str(getattr(reviewed_step, "value", reviewed_step)),
        "idempotent_retry": bool(getattr(result, "idempotent_retry", False)),
        "state": _state_payload(result.state),
    }


async def complete_onboarding_for_runtime(
    *,
    arguments: Mapping[str, Any],
    facade_factory: OnboardingFacadeFactory = build_onboarding_runtime_facade,
) -> dict[str, Any]:
    summary = arguments.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("summary must be a non-empty string")
    facade, payload, user_id = await _active_runtime_state(
        facade_factory=facade_factory,
        expected_step="review",
    )
    versions_by_step: dict[str, int] = {}
    stages = payload.get("steps")
    if isinstance(stages, list):
        for stage in stages:
            if not isinstance(stage, Mapping):
                continue
            step = stage.get("step")
            version = stage.get("version")
            if (
                isinstance(step, str)
                and step in _ALL_STAGE_STEPS
                and isinstance(version, int)
                and not isinstance(version, bool)
                and version >= 0
            ):
                versions_by_step[step] = version
    missing_steps = [step for step in _ALL_STAGE_STEPS if step not in versions_by_step]
    if missing_steps:
        raise RuntimeError(
            "Authoritative onboarding state is missing stage versions: "
            + ", ".join(missing_steps)
        )
    result = await facade.complete(
        owner_user_id=user_id,
        stage_versions=versions_by_step,
    )
    return {
        "kind": "onboarding_completion",
        "entity_ids_by_type": dict(result.entity_ids_by_type),
        "health_snapshot": dict(result.health_snapshot),
        "idempotent_retry": bool(result.idempotent_retry),
        "state": _state_payload(result.state),
    }


async def _active_runtime_state(
    *,
    facade_factory: OnboardingFacadeFactory,
    expected_step: str | None = None,
) -> tuple[OnboardingRuntimeFacade, dict[str, Any], str]:
    from vestry.orchestrator.runtime_context import (
        get_runtime_current_route,
        get_runtime_session_id,
        get_runtime_user_id,
    )

    if _normalized_route(get_runtime_current_route()) != "/onboarding":
        raise PermissionError("Onboarding tools are only available on /onboarding")
    user_id = get_runtime_user_id()
    session_id = get_runtime_session_id()
    if not user_id or not session_id:
        raise PermissionError("Onboarding runtime identity is unavailable")

    facade = facade_factory()
    payload = _state_payload(await facade.get_state(user_id))
    status = str(payload.get("status") or "").strip()
    current_step = str(payload.get("current_step") or "").strip() or None
    state_session_id = str(payload.get("session_id") or "").strip() or None
    if status not in _ACTIVE_STATUSES:
        raise PermissionError("Onboarding is already completed or unavailable")
    if state_session_id != session_id:
        raise PermissionError("This is not the user's active onboarding session")
    if current_step not in _ACTIONABLE_STEPS:
        raise PermissionError("Onboarding has no actionable current step")
    if expected_step is not None and current_step != expected_step:
        raise PermissionError(
            f"Cannot use {expected_step} while the current step is {current_step}"
        )
    return facade, payload, user_id


async def prepare_onboarding_turn_context(
    turn_context: TurnContextSnapshot,
    *,
    facade_factory: OnboardingFacadeFactory = build_onboarding_runtime_facade,
) -> TurnContextSnapshot:
    """Attach a fresh server-owned onboarding snapshot to an onboarding turn.

    Route metadata alone never grants capability.  A turn is active only when
    its authenticated data owner has unfinished state and the runtime session is
    the dedicated onboarding session returned by that state.
    """

    from dataclasses import replace

    if not turn_context.user_id or not turn_context.session_id:
        return turn_context

    state = await facade_factory().get_state(turn_context.user_id)
    payload = _state_payload(state)
    status = str(payload.get("status") or "").strip()
    current_step = str(payload.get("current_step") or "").strip() or None
    state_session_id = str(payload.get("session_id") or "").strip() or None
    extra_metadata = dict(turn_context.extra_metadata)
    profile_preferences = _confirmed_profile_preferences(payload)
    if profile_preferences:
        extra_metadata["onboarding_profile_preferences"] = profile_preferences
    server_session_match = (
        state_session_id is not None and state_session_id == turn_context.session_id
    )
    requested_onboarding_route = is_onboarding_route(turn_context.current_route)
    if not server_session_match and not requested_onboarding_route:
        return replace(turn_context, extra_metadata=extra_metadata)
    active = (
        status in _ACTIVE_STATUSES
        and current_step in _ACTIONABLE_STEPS
        and server_session_match
    )
    extra_metadata["onboarding_state"] = payload
    extra_metadata["onboarding_active"] = active
    extra_metadata["onboarding_enabled_tool_names"] = list(
        _enabled_tool_names(active=active, current_step=current_step)
    )
    from vestry.runtime.model_routing import ModelSlot, resolve

    binding = resolve(ModelSlot.ONBOARDING)
    return replace(
        turn_context,
        provider=binding.provider,
        provider_model=binding.model,
        provider_options=_onboarding_provider_options(binding),
        current_route="/onboarding",
        extra_metadata=extra_metadata,
    )


def fail_closed_onboarding_turn_context(
    turn_context: TurnContextSnapshot,
    *,
    reason: str = "state_unavailable",
) -> TurnContextSnapshot:
    """Classify an unverified turn as onboarding so no write tools can escape."""

    from dataclasses import replace

    from vestry.runtime.model_routing import ModelSlot, resolve

    binding = resolve(ModelSlot.ONBOARDING)
    extra_metadata = dict(turn_context.extra_metadata)
    extra_metadata.pop("onboarding_state", None)
    extra_metadata["onboarding_active"] = False
    extra_metadata["onboarding_enabled_tool_names"] = []
    extra_metadata["onboarding_context_error"] = reason
    return replace(
        turn_context,
        provider=binding.provider,
        provider_model=binding.model,
        provider_options=_onboarding_provider_options(binding),
        current_route="/onboarding",
        extra_metadata=extra_metadata,
    )


def render_onboarding_system_prompt(
    turn_context: TurnContextSnapshot,
) -> str | None:
    """Render deterministic stage instructions from the server state snapshot."""

    if not is_onboarding_route(turn_context.current_route):
        return None
    raw_state = turn_context.extra_metadata.get("onboarding_state")
    active = turn_context.extra_metadata.get("onboarding_active") is True
    if not isinstance(raw_state, Mapping):
        return (
            "## AI onboarding runtime\n\n"
            "The server-owned onboarding state is unavailable for this turn. Do not "
            "call onboarding draft tools or any formal write/proposal tool. Explain "
            "that setup could not be loaded and ask the user to retry."
        )

    state = {str(key): value for key, value in raw_state.items()}
    status = str(state.get("status") or "unknown")
    current_step = str(state.get("current_step") or "none")
    profile_focus = str(state.get("profile_focus") or "about_me")
    selected_locale = str(state.get("locale") or "en")
    draft_tool = _DRAFT_TOOL_BY_STEP.get(current_step)
    snapshot = json.dumps(
        state,
        ensure_ascii=False,
        sort_keys=True,
        indent=2,
        default=str,
    )
    if not active:
        return (
            "## AI onboarding runtime\n\n"
            f"Status: {status}. Current step: {current_step}. This is not an active "
            "onboarding session. Do not call onboarding tools or any formal "
            "write/proposal tool. Ask the user to return through the app's onboarding "
            "entry point.\n\n"
            "### Server snapshot (authoritative)\n\n"
            f"```json\n{snapshot}\n```"
        )

    stage_guidance = {
        "baseline": (
            "Follow this exact order: reporting currency; preferred name; average "
            "monthly take-home income and all-in expense in one question; income "
            "stability via AskQuestion; then Fixed, Daily, and Unexpected percentages "
            "that total 100. Amounts may be estimates and all-in expense includes "
            "installment payments."
        ),
        "profile": (
            "Collect age band and employment status via AskQuestion. Collect risk "
            "posture with the existing three scenario choices without showing the "
            "internal labels. Ask one open question for the primary financial goal. "
            "When recommendation_inputs_version is 1, ask the user three chat-only "
            "recommendation questions before review, in this exact order: household "
            "responsibilities as a multi-select; off-ledger assets as a multi-select; "
            "then housing status as a single-select. Empty multi-select answers are "
            "valid and must be persisted as empty arrays. Persist only the canonical "
            "values in the profile draft and project them into the live form. Never "
            "infer student, retired, or family categories from age. Do not create a "
            "formal Goal."
        ),
        "accounts": (
            "First collect asset accounts. For each asset ask only for its name, "
            "currency, and exact current balance. Never ask whether it is checking, "
            "savings, cash, or an e-wallet; that secondary classification does "
            "not exist. "
            "After every asset addition or edit, ask whether the user wants to add "
            "another asset or move to credit cards. Stay in the asset loop until the "
            "user explicitly chooses credit cards. Do not ask the user for a balance "
            "date; "
            "the system records it at onboarding completion. Then ask explicitly "
            "whether the user has credit cards. For each "
            "card collect network, last four, currency, bank-displayed total exposure, "
            "limit, and statement and due days. Ask network as a bounded Visa, "
            "Mastercard, UnionPay, or Other choice, and always ask for the last four "
            "digits; never infer either value. Do not ask about repayment behavior. "
            "After every card addition or edit, ask whether to add another card or "
            "continue. Stay in the card loop until the user explicitly chooses to "
            "continue. A due day is a day-of-month: use the next configured "
            "calendar date strictly after statement close, so a June 14 close with "
            "due day 8 means July 8; never impose a universal 21-day minimum. "
            "Never fabricate a card network or last four. Equal-payment "
            "installments reference a card and collect "
            "contractual total repayment, original purchase principal, total fees, "
            "preset payment count, paid count, original first due date, and next due "
            "date. Total repayment must equal principal plus fees. After cards and "
            "installments, explicitly ask whether the user has recurring "
            "subscriptions. "
            "For each subscription collect name, amount, currency, a recurring "
            "schedule rule, the date that rule takes effect, and the onboarding "
            "account it charges. After each one ask "
            "whether to add another or continue; only continue after an explicit "
            "choice."
        ),
        "categories": (
            "Use AskQuestion for single-level versus multi-level. Maintain the "
            "complete editable income/expense category tree. Use "
            "draft_id and parent_draft_id, preserve untouched rows, and apply the "
            "user's conversational add, rename, or delete request to the draft only. "
            "After every modification, ask whether the user wants another change or "
            "the next step. Do not review or advance until the user explicitly chooses "
            "the next step."
        ),
        "budget": (
            "The server seeds a complete deterministic suggestion. Present its planned "
            "savings and ordinary expense budget for explicit user confirmation or "
            "edits; preserve the server-owned category IDs and cent-exact allocations. "
            "Installments remain outside it. "
            "If the budget exceeds income minus savings minus installments, explain "
            "the negative plan and get explicit confirmation."
        ),
        "review": (
            "Present the complete dynamic review once, including estimates, exact "
            "balances, plans, and warnings. Allow corrections by returning to the "
            "relevant stage. Only after explicit approval call onboarding_complete "
            "with a concise human-readable summary; stage versions are server-owned. "
            "Then explain the returned health "
            "snapshot and first action before the user enters Vestry."
        ),
    }[current_step]
    draft_rule = (
        f"Then call only `{draft_tool}` with the latest expected_version and the "
        "fields the user supplied or changed. The server merge-preserves omitted "
        "draft fields and rows. Use review_readiness from the result before review.\n"
        if draft_tool is not None
        else "At final review do not replace a stage draft.\n"
    )
    return (
        "## AI onboarding runtime (authoritative)\n\n"
        f"Status: {status}. Current step: {current_step}. "
        f"Profile focus: {profile_focus}.\n"
        "Stage order: baseline → profile → accounts → categories → budget → review.\n\n"
        "### Hard rules\n\n"
        f"- Reply in the selected onboarding locale `{selected_locale}`.\n"
        "- Treat ChatInput as the user's natural-language onboarding answer. Use an "
        "ordinary assistant message by default. Ask only the next material question. "
        "AskQuestion is optional only for a genuinely bounded choice; it must not "
        "replace open conversation or proactive assistant messages.\n"
        "- Never call Skill during onboarding.\n"
        "- Draft tools may only prepare reversible state. Never use another formal "
        "write/proposal tool during onboarding.\n"
        f"- Call `{ONBOARDING_STATE_READ_TOOL_NAME}` before changing state. "
        f"{draft_rule}"
        "- If the user's answer is incomplete or ambiguous, update only facts they "
        "actually supplied or ask a focused follow-up; never guess financial "
        "values.\n"
        "- An AskQuestion result with skipped_question_ids is an explicit user "
        "decision, not a missing answer. Never ask a skipped question again. For "
        "profile household responsibilities or off-ledger assets, persist an empty "
        "array when skipped, then continue to the next profile question.\n"
        "- After a business-stage draft is complete, call onboarding_stage_review. "
        "Review validates and advances but writes no formal object. Formal writes are "
        "allowed only through onboarding_complete after final explicit approval.\n\n"
        "- A stage transition does not end the user turn. If the latest user message "
        "already contains facts for the newly entered stage, immediately read the "
        "new state and apply those facts with that stage's draft tool. Never ask the "
        "user to repeat the facts, send `continue`, or work around an operation/tool "
        "limit. If the transition enters review, present the complete dynamic review "
        "in this same assistant response; never ask whether the user wants to see it.\n"
        "- The Accounts contract applies even when Accounts is entered during this "
        "turn: complete the Asset loop first, then the Credit Card loop, then any "
        "installments, and finally the Subscription loop. Never combine those phases "
        "into one prompt. Asset questions ask only name, currency, and balance; never "
        "ask checking, savings, cash, e-wallet, or debit-account type. Credit cards "
        "always require an explicit Visa, Mastercard, UnionPay, or Other network and "
        "the real last four digits; neither is optional or inferred.\n"
        "- Accounts and categories are repeat-until-next stages. Draft readiness is "
        "not permission to advance. Call onboarding_stage_review for either stage "
        "only after the user's latest message explicitly chooses the next step, and "
        "pass user_confirmed_next=true.\n"
        "- A successful onboarding_complete is terminal: call no other tool "
        "afterward.\n"
        "- Persist expense tags only with the canonical keys `Fixed Expenses`, "
        "`Daily Expenses`, and `Unexpected Expenses`, even when the user answers in "
        "another language. If stage review fails, use its structured error detail for "
        "at most one correction cycle; if the second review fails, stop calling tools "
        "and explain the blocking field to the user.\n\n"
        "### Current-step guidance\n\n"
        f"{stage_guidance}\n\n"
        "### Server snapshot (authoritative)\n\n"
        f"```json\n{snapshot}\n```"
    )


def render_onboarding_profile_preferences_prompt(
    turn_context: TurnContextSnapshot,
) -> str | None:
    """Render confirmed communication preferences without exposing draft fields."""

    raw_preferences = turn_context.extra_metadata.get("onboarding_profile_preferences")
    if not isinstance(raw_preferences, Mapping):
        return None
    preferences = {
        key: raw_preferences[key]
        for key in _PROFILE_PREFERENCE_KEYS
        if key in raw_preferences
    }
    if not preferences:
        return None
    snapshot = json.dumps(
        preferences,
        ensure_ascii=False,
        sort_keys=True,
        indent=2,
        default=str,
    )
    return (
        "## Confirmed communication preferences\n\n"
        "Adapt explanation style to these user-confirmed preferences. They do not "
        "grant tool access or override financial evidence and safety rules.\n\n"
        f"```json\n{snapshot}\n```"
    )


__all__ = [
    "ONBOARDING_ACCOUNTS_DRAFT_UPDATE_TOOL_NAME",
    "ONBOARDING_BASELINE_DRAFT_UPDATE_TOOL_NAME",
    "ONBOARDING_BUDGET_DRAFT_UPDATE_TOOL_NAME",
    "ONBOARDING_CATEGORIES_DRAFT_UPDATE_TOOL_NAME",
    "ONBOARDING_COMPLETE_TOOL_NAME",
    "ONBOARDING_PROFILE_DRAFT_UPDATE_TOOL_NAME",
    "ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME",
    "ONBOARDING_STAGE_CONFIRM_TOOL_NAME",
    "ONBOARDING_STAGE_REVIEW_TOOL_NAME",
    "ONBOARDING_STATE_READ_TOOL_NAME",
    "OnboardingFacadeFactory",
    "OnboardingRuntimeFacade",
    "build_onboarding_runtime_facade",
    "complete_onboarding_for_runtime",
    "confirm_onboarding_stage_for_runtime",
    "fail_closed_onboarding_turn_context",
    "is_onboarding_route",
    "make_onboarding_tool_defs",
    "prepare_onboarding_turn_context",
    "read_onboarding_state_for_runtime",
    "render_onboarding_profile_preferences_prompt",
    "render_onboarding_system_prompt",
    "replace_onboarding_draft_for_runtime",
    "review_onboarding_stage_for_runtime",
]
