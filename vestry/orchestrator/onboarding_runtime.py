"""Request-scoped onboarding context for the chat runtime.

The onboarding application service owns validation and persistence.  This module
only projects that owner-scoped state into a chat turn so the model can work on
the reversible draft for the current step.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, Protocol

from vestry.orchestrator.ask_user_question import ASK_USER_QUESTION_TOOL_NAME
from vestry.orchestrator.tool_contract import (
    ToolDef,
    ToolDisplaySpec,
    ToolPermissionSpec,
    ToolResultSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import PermissionDecision

if TYPE_CHECKING:
    from vestry.runtime.turn_context import RuntimeTurnContext


ONBOARDING_STATE_READ_TOOL_NAME = "onboarding_state_read"
ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME = (
    "onboarding_profile_goals_draft_update"
)
ONBOARDING_ACCOUNTS_DRAFT_UPDATE_TOOL_NAME = "onboarding_accounts_draft_update"
ONBOARDING_CATEGORIES_DRAFT_UPDATE_TOOL_NAME = "onboarding_categories_draft_update"
ONBOARDING_BUDGET_DRAFT_UPDATE_TOOL_NAME = "onboarding_budget_draft_update"
ONBOARDING_STAGE_CONFIRM_TOOL_NAME = "onboarding_stage_confirm"

_DRAFT_TOOL_BY_STEP = {
    "profile_goals": ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME,
    "accounts": ONBOARDING_ACCOUNTS_DRAFT_UPDATE_TOOL_NAME,
    "categories": ONBOARDING_CATEGORIES_DRAFT_UPDATE_TOOL_NAME,
    "budget": ONBOARDING_BUDGET_DRAFT_UPDATE_TOOL_NAME,
}
_ACTIVE_STATUSES = frozenset({"not_started", "in_progress"})
_PROFILE_PREFERENCE_KEYS = (
    "language",
    "tone",
    "explanation_depth",
    "risk_posture",
    "notes",
)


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


OnboardingFacadeFactory = Callable[[], OnboardingRuntimeFacade]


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
    if not active or current_step not in _DRAFT_TOOL_BY_STEP:
        return ()
    return (
        ASK_USER_QUESTION_TOOL_NAME,
        ONBOARDING_STATE_READ_TOOL_NAME,
        _DRAFT_TOOL_BY_STEP[current_step],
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
    """Allow unknown draft fields so whole-draft replacement preserves them."""

    return _object_schema(
        properties,
        required=required,
        additional_properties=True,
    )


def _goal_metric_schema(*, guardrail: bool = False) -> dict[str, Any]:
    properties: dict[str, Any] = {
        "metric_id": {"type": "string"},
        "operator": {"type": "string", "enum": ["gte", "lte", "eq"]},
        "target_value": {"type": "number"},
        "unit": {"type": "string"},
        "label": {"type": "string"},
    }
    if guardrail:
        properties["enabled"] = {"type": "boolean"}
    return _draft_object_schema(
        properties,
        required=("metric_id", "operator", "target_value"),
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
                        "enum": ["critical", "standard", "aspirational"],
                    },
                    "primary_metric": _goal_metric_schema(),
                    "guardrails": {
                        "type": "array",
                        "items": _goal_metric_schema(guardrail=True),
                    },
                    "target_date": {
                        "type": "string",
                        "pattern": r"^\d{4}-\d{2}-\d{2}$",
                        "description": "Required ISO target date (YYYY-MM-DD).",
                    },
                    "rationale": {"type": "string"},
                },
                required=(
                    "draft_id",
                    "title",
                    "priority",
                    "primary_metric",
                    "target_date",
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
                        "enum": ["asset", "liability"],
                    },
                    "subtype": {
                        "type": "string",
                        "enum": [
                            "checking",
                            "savings",
                            "cash",
                            "credit_card",
                            "loan",
                            "line_of_credit",
                        ],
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
                            "grace_period_days": {
                                "type": "integer",
                                "minimum": 0,
                                "maximum": 90,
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
        "categories": {
            "type": "array",
            "items": _draft_object_schema(
                {
                    "draft_id": {"type": "string"},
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
        }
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
    "profile_goals": _PROFILE_GOALS_DRAFT_SCHEMA,
    "accounts": _ACCOUNTS_DRAFT_SCHEMA,
    "categories": _CATEGORIES_DRAFT_SCHEMA,
    "budget": _BUDGET_DRAFT_SCHEMA,
}


def _draft_update_input_schema(step: str) -> dict[str, Any]:
    return _object_schema(
        {
            "draft": _DRAFT_SCHEMA_BY_STEP[step],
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
            is_read_only=lambda _request: read_only,
            is_concurrent_safe=lambda _request: read_only,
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
                    f"Replace the reversible {step} onboarding draft using the "
                    "latest expected_version. Preserve all existing draft fields "
                    "and rows that the user did not ask to change. Never confirm "
                    "the stage or write formal goals, memory, accounts, categories, "
                    "or budgets."
                ),
                input_schema=_draft_update_input_schema(step),
                handler=_update,
                read_only=False,
                summary_label="writing to your profile",
            )
        )

    async def _confirm(arguments: dict[str, Any]) -> dict[str, Any]:
        return await confirm_onboarding_stage_for_runtime(
            arguments=arguments,
            facade_factory=facade_factory,
        )

    defs.append(
        ToolDef(
            name=ONBOARDING_STAGE_CONFIRM_TOOL_NAME,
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
                    "summary": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": 600,
                        "description": (
                            "A concise user-facing summary of what will be confirmed "
                            "before moving to the next onboarding stage."
                        ),
                    },
                },
                required=("step", "expected_version", "summary"),
            ),
            handler=_confirm,
            description_builder=(
                "Present the completed current onboarding draft as an in-chat "
                "confirmation card. Run only after every required field for the "
                "current stage is present. Approval commits the draft and advances "
                "the server-owned onboarding state to the next stage."
            ),
            semantics=ToolSemanticsSpec(
                is_enabled=_onboarding_tool_enabled(ONBOARDING_STAGE_CONFIRM_TOOL_NAME),
                is_read_only=lambda _request: False,
                is_concurrent_safe=lambda _request: False,
                requires_user_interaction=True,
            ),
            permissions=ToolPermissionSpec(),
            results=ToolResultSpec(never_persist=True),
            display=ToolDisplaySpec(
                user_facing_name="onboarding confirmation",
                group="onboarding",
                collapse_kind="default",
                result_kind="approval",
                search_hint="Confirm this onboarding stage and continue",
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

    facade, _payload, user_id = await _active_runtime_state(
        facade_factory=facade_factory,
        expected_step=step,
    )
    updated = await facade.replace_stage_draft(
        owner_user_id=user_id,
        step=step,
        draft=dict(draft),
        expected_version=expected_version,
    )
    return _state_payload(updated)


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
    if current_step not in _DRAFT_TOOL_BY_STEP:
        raise PermissionError("Onboarding has no actionable current step")
    if expected_step is not None and current_step != expected_step:
        raise PermissionError(
            f"Cannot use {expected_step} while the current step is {current_step}"
        )
    return facade, payload, user_id


async def prepare_onboarding_turn_context(
    turn_context: RuntimeTurnContext,
    *,
    facade_factory: OnboardingFacadeFactory = build_onboarding_runtime_facade,
) -> RuntimeTurnContext:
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
        and current_step in _DRAFT_TOOL_BY_STEP
        and server_session_match
    )
    extra_metadata["onboarding_state"] = payload
    extra_metadata["onboarding_active"] = active
    extra_metadata["onboarding_enabled_tool_names"] = list(
        _enabled_tool_names(active=active, current_step=current_step)
    )
    return replace(
        turn_context,
        current_route="/onboarding",
        extra_metadata=extra_metadata,
    )


def fail_closed_onboarding_turn_context(
    turn_context: RuntimeTurnContext,
    *,
    reason: str = "state_unavailable",
) -> RuntimeTurnContext:
    """Classify an unverified turn as onboarding so no write tools can escape."""

    from dataclasses import replace

    extra_metadata = dict(turn_context.extra_metadata)
    extra_metadata.pop("onboarding_state", None)
    extra_metadata["onboarding_active"] = False
    extra_metadata["onboarding_enabled_tool_names"] = []
    extra_metadata["onboarding_context_error"] = reason
    return replace(
        turn_context,
        current_route="/onboarding",
        extra_metadata=extra_metadata,
    )


def render_onboarding_system_prompt(
    turn_context: RuntimeTurnContext,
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
    if not active or draft_tool is None:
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
        "profile_goals": {
            "about_me": (
                "Extract about_me.preferred_name from the user's natural-language "
                "introduction. Age, gender, and occupation are optional. If no "
                "preferred_name was supplied, ask only how to address the user. "
                "After saving a preferred name, proactively begin style with the "
                "risk trade-off question in the same assistant response."
            ),
            "style": (
                "Keep the selected language and the default balanced tone and standard "
                "explanation depth unless the user explicitly asks to change them. "
                "For risk posture, you MUST call AskQuestion instead of writing a "
                "numbered list in assistant prose. Ask one localized three-option "
                "question. The visible option labels must contain only these scenarios "
                "translated into the selected locale: (1) prefer keeping money safe "
                "and avoiding losses, even if it means lower returns; (2) accept some "
                "market ups and downs for moderate growth over time; (3) maximize "
                "long-term growth and accept significant balance fluctuations. Never "
                "show the internal words conservative, balanced, or growth in the "
                "question, option labels, descriptions, or follow-up response. Map the "
                "three options internally, in order, to conservative, balanced, and "
                "growth. After saving the answer, proactively begin the first goal in "
                "the same assistant response."
            ),
            "goals": (
                "Build one goal completely before offering another, with no more than "
                "three. Every goal needs a title, numeric target, currency unit, and "
                "ISO target "
                "date. The first is critical and later goals are standard unless the "
                "user says otherwise. Never invent an amount or date. Once the first "
                "goal is complete, ask whether the user wants to add a second goal; "
                "repeat once for an optional third goal."
            ),
            "profile_ready": (
                "The profile portion is complete. Briefly say so and remain available "
                "for conversational corrections. Do not confirm the stage or advance "
                "into accounts in this development slice."
            ),
        }.get(profile_focus, "Collect the next missing profile field."),
        "accounts": (
            "Confirm reporting currency, then translate natural-language account "
            "descriptions into editable account rows with type, currency, opening "
            "balance, net-worth inclusion, and any applicable card details."
        ),
        "categories": (
            "Maintain the complete editable income/expense category tree. Use "
            "draft_id and parent_draft_id, preserve untouched rows, and apply the "
            "user's conversational add, rename, or delete request to the draft only."
        ),
        "budget": (
            "Collect monthly net income, fixed expenses, savings intent, and budget "
            "total; use confirmed category IDs for allocations and keep category and "
            "tag allocations within the total."
        ),
    }[current_step]
    return (
        "## AI onboarding runtime (authoritative)\n\n"
        f"Status: {status}. Current step: {current_step}. "
        f"Profile focus: {profile_focus}.\n"
        "Stage order: profile_goals → accounts → categories → budget.\n\n"
        "Profile focus order: about_me → style → goals → profile_ready.\n\n"
        "### Hard rules\n\n"
        f"- Reply in the selected onboarding locale `{selected_locale}`.\n"
        "- Treat ChatInput as the user's natural-language onboarding answer. Use an "
        "ordinary assistant message by default. Ask only the next material question. "
        "AskQuestion is optional only for a genuinely bounded choice; it must not "
        "replace open conversation or proactive assistant messages.\n"
        "- Never call Skill during onboarding.\n"
        "- Draft tools may only prepare reversible state. Never use another formal "
        "write/proposal tool during onboarding.\n"
        f"- Call `{ONBOARDING_STATE_READ_TOOL_NAME}` before changing the draft. Then "
        f"call only `{draft_tool}` with the latest expected_version and the complete "
        "replacement draft. Preserve every field and row the user did not ask to "
        "change.\n"
        "- If the user's answer is incomplete or ambiguous, update only facts they "
        "actually supplied or ask a focused follow-up; never guess financial "
        "values.\n"
        "- Do not call the stage confirmation tool. This slice only builds a "
        "reversible profile draft. It must not write formal profile, memory, goal, or "
        "ledger data.\n\n"
        "### Current-step guidance\n\n"
        f"{stage_guidance}\n\n"
        "### Server snapshot (authoritative)\n\n"
        f"```json\n{snapshot}\n```"
    )


def render_onboarding_profile_preferences_prompt(
    turn_context: RuntimeTurnContext,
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
    "ONBOARDING_BUDGET_DRAFT_UPDATE_TOOL_NAME",
    "ONBOARDING_CATEGORIES_DRAFT_UPDATE_TOOL_NAME",
    "ONBOARDING_PROFILE_GOALS_DRAFT_UPDATE_TOOL_NAME",
    "ONBOARDING_STAGE_CONFIRM_TOOL_NAME",
    "ONBOARDING_STATE_READ_TOOL_NAME",
    "OnboardingFacadeFactory",
    "OnboardingRuntimeFacade",
    "build_onboarding_runtime_facade",
    "confirm_onboarding_stage_for_runtime",
    "fail_closed_onboarding_turn_context",
    "is_onboarding_route",
    "make_onboarding_tool_defs",
    "prepare_onboarding_turn_context",
    "read_onboarding_state_for_runtime",
    "render_onboarding_profile_preferences_prompt",
    "render_onboarding_system_prompt",
    "replace_onboarding_draft_for_runtime",
]
