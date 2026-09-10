"""Tool JSON schemas (Responses API) and ``ToolDef`` builders.

Schema literals plus the per-shape ``*_tool_def`` constructors. Depends only on
``evidence`` (for evidence specs / display names); never imports handlers or registry.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from vestry.application.services.bookkeeping_defaults_contract import (
    bookkeeping_defaults_output_schema,
    validate_bookkeeping_defaults_result,
)
from vestry.application.services.budget_plan import (
    budget_execution_materialized_output_schema,
    budget_execution_output_schema,
    budget_plan_materialized_output_schema,
    budget_plan_output_schema,
    validate_budget_execution_materialized_tool_output,
    validate_budget_execution_tool_output,
    validate_budget_materialized_tool_output,
    validate_budget_tool_output,
)
from vestry.application.services.goal_tool_contract import (
    goal_tool_input_schema,
    goal_tool_output_schema,
    validate_goal_tool_result,
)
from vestry.application.services.ledger_read_contract import (
    ledger_read_tool_output_schema,
    validate_ledger_read_tool_result,
)
from vestry.application.services.ledger_transaction_query_contract import (
    ledger_transaction_query_output_schema,
    validate_ledger_transaction_query_result,
)
from vestry.application.services.proposal_models import (
    grouped_proposal_tool_output_schema,
    validate_grouped_proposal_tool_result,
)
from vestry.application.services.quant_tool_contract import (
    NORMALIZED_QUANT_TOOL_NAMES,
    quant_tool_output_schema,
    validate_quant_tool_result,
)
from vestry.domain.financial_scenarios import HISTORICAL_DRAWDOWN_SCENARIOS
from vestry.orchestrator.ask_user_question import ASK_USER_QUESTION_TOOL_NAME
from vestry.orchestrator.models import (
    SCOUT_MAX_TARGET_TICKERS,
    SCOUT_MAX_TICKER_LENGTH,
)
from vestry.orchestrator.tool_contract import (
    NativeToolAdapter,
    ResourceClaim,
    ToolCapabilityKind,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolPermissionSpec,
    ToolResultSpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.orchestrator.tools.evidence import (
    _evidence_spec_for_tool,
    _tool_display_name,
)
from vestry.orchestrator.tools.model_projection import (
    project_account_snapshot_for_model,
    project_accounts_read_for_model,
    project_bookkeeping_defaults_for_model,
    project_budget_diagnostics_for_model,
    project_budget_execution_for_model,
    project_budget_plan_for_model,
    project_card_statement_for_model,
    project_credit_card_payment_options_for_model,
    project_formula_for_model,
    project_goal_result_for_model,
    project_merchant_spending_summary_for_model,
    project_normalized_financial_result_for_model,
    project_subscriptions_for_model,
    project_transactions_query_for_model,
    project_upcoming_payments_for_model,
)
from vestry.orchestrator.tools_remember import (
    REMEMBER_TOOL_NAME,
    REMEMBER_TOOL_SCHEMA,
    render_remember_tool_description,
)
from vestry.runtime.skills.constants import SKILL_TOOL_NAME

ToolHandler = Callable[..., Awaitable[Any]]


def _write_claim(resource_type: str, *argument_keys: str):
    def _resolve(arguments: dict[str, Any]) -> tuple[ResourceClaim, ...]:
        resource_id = next(
            (
                str(arguments[key])
                for key in argument_keys
                if arguments.get(key) is not None and str(arguments[key]).strip()
            ),
            "*",
        )
        return (ResourceClaim(resource_type, resource_id, "write"),)

    return _resolve


def _function_tool(
    *,
    name: str,
    description: str,
    parameters: dict[str, Any],
) -> dict[str, Any]:
    return {
        "type": "function",
        "name": name,
        "description": description,
        "parameters": parameters,
        "strict": False,
    }


_ASK_USER_QUESTION_TOOL: dict[str, Any] = _function_tool(
    name=ASK_USER_QUESTION_TOOL_NAME,
    description=(
        "Ask the user one or more multiple-choice questions and wait for their picks "
        "before continuing. This is the shared finite-choice clarification gate for "
        "bookkeeping, budget goals/tiers, goals, travel assumptions, installment fields, "
        "subscription matches, and similar blocking decisions — use it instead of asking "
        "in a plain-text chat reply when a skill or protocol requires a tool-only choice. "
        "Each `question` must ask exactly one atomic decision. Do not combine account + "
        "category (or any two decision dimensions) in one question. Do not enumerate "
        "multiple independent spends or amount lists inside one question text; use "
        "separate questions, or a true pairwise A-vs-B comparison only. Contextual "
        "reference numbers (e.g. income vs current budget) are allowed when the decision "
        "itself is singular. Do not add an 'Other' option in `options`; the UI offers "
        "custom input. End each `question` with a question mark. Put the recommended "
        "choice first and append (Recommended) to its label when applicable."
    ),
    parameters={
        "type": "object",
        "additionalProperties": False,
        "required": ["questions"],
        "properties": {
            "questions": {
                "type": "array",
                "minItems": 1,
                "maxItems": 4,
                "description": (
                    "Questions to present (1-4). Question strings must be unique. "
                    "Each question must ask exactly one decision only; split account, "
                    "category, amount, date, goal, tier, or similar ambiguities into "
                    "separate questions. Never bundle enumerated spends or amount lists "
                    "into one question text."
                ),
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["question", "header", "options"],
                    "properties": {
                        "question": {
                            "type": "string",
                            "description": (
                                "Full question text; used as key for answers. Ask exactly "
                                "one thing per question. Never combine account + category "
                                "or any other two decisions in the same question. Do not "
                                "list multiple independent spends/amounts unless it is a "
                                "pairwise A-vs-B choice; contextual dual numbers are fine."
                            ),
                        },
                        "header": {
                            "type": "string",
                            "description": (
                                "Short chip label (e.g. Account, Category, Goal, Tier)."
                            ),
                        },
                        "multiSelect": {
                            "type": "boolean",
                            "default": False,
                            "description": (
                                "Allow multiple options; answers are comma-separated labels."
                            ),
                        },
                        "options": {
                            "type": "array",
                            "minItems": 2,
                            "maxItems": 4,
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["label", "description"],
                                "properties": {
                                    "label": {
                                        "type": "string",
                                        "description": "Short label on the button (1-5 words).",
                                    },
                                    "description": {
                                        "type": "string",
                                        "description": "Longer hint for the choice.",
                                    },
                                    "preview": {
                                        "type": "string",
                                        "description": (
                                            "Optional preview content for the option."
                                        ),
                                    },
                                },
                            },
                        },
                    },
                },
            },
            "answers": {
                "type": "object",
                "additionalProperties": {"type": "string"},
                "description": "Filled by the app after the user selects; omit on the initial call.",
            },
            "annotations": {
                "type": "object",
                "additionalProperties": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "preview": {"type": "string"},
                        "notes": {"type": "string"},
                    },
                },
                "description": "Optional per-question user annotations keyed by question text.",
            },
            "metadata": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "source": {
                        "type": "string",
                        "description": "Optional analytics source identifier.",
                    }
                },
                "description": "Optional metadata for tracking and analytics.",
            },
        },
    },
)


_SKILL_TOOL: dict[str, Any] = _function_tool(
    name=SKILL_TOOL_NAME,
    description=(
        "Load a Vestry runtime Skill protocol by id, then read its companion Markdown "
        "resources on demand through the same tool. Call this before applying a "
        "skill-specific workflow; instructions arrive in tool results, not in the "
        "system discovery list."
    ),
    parameters={
        "type": "object",
        "additionalProperties": False,
        "required": ["skill"],
        "properties": {
            "skill": {
                "type": "string",
                "description": "Skill id from the discovery list (e.g. travel-budget).",
            },
            "args": {
                "type": "string",
                "description": "Optional opaque args for the skill (often empty).",
            },
            "resource": {
                "type": "string",
                "description": (
                    "Optional relative companion Markdown path advertised by the "
                    "initial Skill result. Load the skill entry point first."
                ),
            },
        },
    },
)


_BUDGET_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="budget_get_plan",
        description=(
            "Read the canonical authored monthly budget definition at a stated as-of "
            "date. Returns source identity plus complete category and budget-tag "
            "allocations, but no spend, utilization, pace, forecast, or historical "
            "statistics. Use this before approval-gated replacement proposals; use "
            "budget_analyze_execution for current-month performance and "
            "quant_get_budget_diagnostics for historical fit."
        ),
        parameters={
            "type": "object",
            "properties": {
                "month": {
                    "type": "string",
                    "description": "Target month in YYYY-MM format.",
                },
                "as_of": {
                    "type": "string",
                    "description": (
                        "Required inclusive user-local cut-off date in YYYY-MM-DD."
                    ),
                },
            },
            "required": ["month", "as_of"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="budget_analyze_execution",
        description=(
            "Analyze one effective monthly budget against ledger spending at an explicit "
            "as-of date. Returns overall pace, forecast and remaining-day metrics plus "
            "a complete category/tag cross-section. Every scope includes budget, spent, "
            "remaining and utilization; overspent, near-exhausted and top-spend scopes "
            "also include daily allowances, allocation share and overspend detail. This "
            "tool does not infer next-month targets or mutate the plan."
        ),
        parameters={
            "type": "object",
            "properties": {
                "month": {
                    "type": "string",
                    "description": "Target month in YYYY-MM format.",
                },
                "as_of": {
                    "type": "string",
                    "description": (
                        "Required inclusive user-local cut-off date in YYYY-MM-DD."
                    ),
                },
                "focus_category_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 12,
                    "description": (
                        "Optional exact category IDs whose daily and allocation detail "
                        "must be included even when they are not risk scopes."
                    ),
                },
                "focus_categories": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 12,
                    "description": (
                        "Optional exact root-category names from the request or a prior "
                        "plan read whose detailed execution metrics are needed."
                    ),
                },
                "focus_tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 12,
                    "description": (
                        "Optional budget tags whose detailed execution metrics are needed."
                    ),
                },
            },
            "required": ["month", "as_of"],
            "additionalProperties": False,
        },
    ),
]


_LEDGER_READ_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="ledger_transactions_query",
        description=(
            "The sole read-only tool for transaction-level ledger lookup. Use it to "
            "search descriptions (including people or merchants), filter exact ledger "
            "fields, sort rows, and paginate across categories. Do not pre-filter by "
            "category when the user asks about a person or free-text description. "
            "When pagination.has_more is true, call this same tool again with the exact "
            "pagination.next_cursor and unchanged filters; tool_result_fetch does not "
            "accept evidence refs and is not a transaction pagination mechanism. "
            "For cross-currency queries, keep sort_by='transaction_date'; amount "
            "sorting or filtering requires exactly one currencies_any value. "
            "This tool returns source transactions and match counts only; use "
            "its evidence-backed period_totals for monthly sums/counts when the "
            "match set is complete, quant_get_expenses for category aggregation, "
            "and quant_eval_formula for any remaining arithmetic. Never tally or "
            "sum returned rows in model reasoning. It also returns an evidence-backed "
            "count of distinct calendar dates containing matches. Those are transaction "
            "activity dates—not verified meetings—and must not be reported as a meeting "
            "count unless the user explicitly supplies that assumption."
        ),
        parameters={
            "type": "object",
            "properties": {
                "as_of": {
                    "type": "string",
                    "description": (
                        "Required inclusive user-local cut-off date in YYYY-MM-DD."
                    ),
                },
                "start_date": {
                    "type": "string",
                    "description": "Optional inclusive YYYY-MM-DD range start.",
                },
                "end_date": {
                    "type": "string",
                    "description": (
                        "Optional inclusive YYYY-MM-DD range end; defaults to as_of."
                    ),
                },
                "transaction_types": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "enum": ["expense", "income", "transfer", "investment"],
                    },
                    "minItems": 1,
                    "uniqueItems": True,
                    "description": (
                        "Optional transaction kinds. Omit to search every kind; pass "
                        "['expense'] for spending-only questions."
                    ),
                },
                "text_query": {
                    "type": "string",
                    "description": (
                        "Optional transaction-description query, including a person, "
                        "merchant, activity, or free-text note."
                    ),
                },
                "text_match": {
                    "type": "string",
                    "enum": ["exact", "contains", "fuzzy"],
                    "default": "contains",
                    "description": (
                        "Description matching semantics. Prefer contains for names and "
                        "exact tokens; use fuzzy only for uncertain wording."
                    ),
                },
                "account_ids_any": {
                    "type": "array",
                    "items": {"type": "string"},
                    "uniqueItems": True,
                    "description": "Match either side of any listed account ID.",
                },
                "category_ids_any": {
                    "type": "array",
                    "items": {"type": "string"},
                    "uniqueItems": True,
                    "description": "Match any exact canonical category ID.",
                },
                "tags_any": {
                    "type": "array",
                    "items": {"type": "string"},
                    "uniqueItems": True,
                    "description": "Match any listed canonical business tag.",
                },
                "currencies_any": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "pattern": "^[A-Za-z]{3}$",
                    },
                    "uniqueItems": True,
                    "description": "Match any listed transaction currency.",
                },
                "amount_min": {
                    "type": "number",
                    "description": (
                        "Optional inclusive amount floor. Requires exactly one "
                        "currencies_any value."
                    ),
                },
                "amount_max": {
                    "type": "number",
                    "description": (
                        "Optional inclusive amount ceiling. Requires exactly one "
                        "currencies_any value."
                    ),
                },
                "sort_by": {
                    "type": "string",
                    "enum": [
                        "transaction_date",
                        "amount",
                        "description",
                        "relevance",
                    ],
                    "default": "transaction_date",
                    "description": (
                        "Sort field. amount requires exactly one currencies_any value; "
                        "relevance requires text_query and text_match='fuzzy'."
                    ),
                },
                "sort_direction": {
                    "type": "string",
                    "enum": ["asc", "desc"],
                    "default": "desc",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 50,
                },
                "cursor": {
                    "type": "string",
                    "description": (
                        "Opaque keyset cursor returned by the preceding call. If the "
                        "matching ledger frontier changes, restart from the first page."
                    ),
                },
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="ledger_merchant_spending_summary",
        description=(
            "Aggregate the complete expense frontier by canonical merchant on the "
            "server. Returns merchant totals and ranks separately per currency, plus "
            "a reduction rank on repeated small-charge rows when explicit "
            "per-currency thresholds are supplied. Use this for merchant spending "
            "rankings, repeated small charges, and spending-cut prioritization. Do "
            "not issue one ledger_transactions_query call per merchant or add rows "
            "in model reasoning. Cross-currency amounts are never combined."
        ),
        parameters={
            "type": "object",
            "properties": {
                "as_of": {
                    "type": "string",
                    "description": (
                        "Required fixed ledger business date for this run in "
                        "YYYY-MM-DD."
                    ),
                },
                "start_date": {
                    "type": "string",
                    "description": "Required inclusive YYYY-MM-DD range start.",
                },
                "end_date": {
                    "type": "string",
                    "description": (
                        "Optional inclusive YYYY-MM-DD range end; defaults to as_of."
                    ),
                },
                "account_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "uniqueItems": True,
                },
                "category_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "uniqueItems": True,
                },
                "currencies": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "pattern": "^[A-Za-z]{3}$",
                    },
                    "uniqueItems": True,
                },
                "small_charge_max_by_currency": {
                    "type": "object",
                    "description": (
                        "Optional ISO-currency to maximum small-charge amount map. "
                        "Only repeated merchant groups whose every charge is at or "
                        "below that currency's threshold are reduction candidates."
                    ),
                    "additionalProperties": {
                        "type": "number",
                        "minimum": 0,
                    },
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 20,
                    "description": (
                        "Page size for the single cross-currency merchant sequence."
                    ),
                },
                "cursor": {
                    "type": "string",
                    "description": (
                        "Opaque cursor returned by the preceding call. Continue with "
                        "this exact cursor and unchanged filters; restart if the "
                        "ledger frontier changed."
                    ),
                },
            },
            "required": ["as_of", "start_date"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="ledger_accounts_read",
        description=(
            "Read-only: list the user's ledger accounts and credit-card repayment "
            "summaries. A profile_forecast is an open-cycle forecast, never an amount "
            "currently due or overdue; only an actionable pending_statement may support "
            "repayment advice. Use this for 'what accounts do I have' and 'when is my "
            "next card repayment'. Do not use quant_account_snapshot unless the user "
            "asks about one specific mentioned account."
        ),
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
    ),
    _function_tool(
        name="ledger_subscriptions_read",
        description=(
            "Read-only: list recurring subscriptions and conservative duplicate "
            "groups. Use this for 'what subscriptions do I have' and 'which "
            "subscriptions are duplicated' instead of subscription_search unless the "
            "user is preparing a subscription edit. Each current recurring charge is "
            "returned beside its cadence and evidence ref. The ledger amount is not "
            "an external annual-plan quote: an exact annual offer requires its own "
            "evidence-producing source before quant_eval_formula may use it."
        ),
        parameters={
            "type": "object",
            "properties": {
                "active_only": {"type": "boolean", "default": True},
                "as_of": {"type": "string"},
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="ledger_card_statement_read",
        description=(
            "Read-only: preview next credit-card statement amounts. The main result "
            "is the open-cycle forecast (next_statement_amount/new charges/cycle dates); "
            "actionable finalized statements may be included separately. Statements "
            "that are settled or explicitly reminder-suppressed by manual close or "
            "disabled carry-forward are omitted from that actionable field. Use this "
            "for 'how much is my next card bill'."
        ),
        parameters={
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "Optional card account id.",
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="ledger_credit_card_payment_options_read",
        description=(
            "Read-only intake for paying a credit-card statement through chat. "
            "Returns exact payable statement IDs and eligible asset funding "
            "account IDs. Finalized unpaid statements and the accruing open cycle are "
            "both payable; an open-cycle entry (cycle_state='open', "
            "obligation_state='forecast') supports mid-cycle prepayment of any amount. "
            "Reminder "
            "suppression remains visible but does not erase a finalized unpaid obligation. "
            "Call this before propose_credit_card_payment; do not guess IDs, currencies, "
            "remaining balances, or funding accounts."
        ),
        parameters={
            "type": "object",
            "properties": {
                "as_of": {
                    "type": "string",
                    "description": "Required ledger business date in YYYY-MM-DD.",
                },
                "account_id": {
                    "type": "string",
                    "description": "Required credit-card account id.",
                },
            },
            "required": ["as_of", "account_id"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="ledger_upcoming_payments_read",
        description=(
            "Read-only query over canonical upcoming obligations projected from "
            "installments, subscriptions, and actionable finalized credit-card "
            "statements. It filters and sorts source-owned records, preserves each "
            "source and occurrence identity, and returns attributable totals by source "
            "type and currency. Open-cycle forecasts, settled statements, and statements "
            "explicitly reminder-suppressed by manual close or disabled carry-forward "
            "are excluded. Never infer an overdue recommendation for an excluded "
            "statement. Defaults to overdue plus the next 7 days. Use this for 'what "
            "payments are due in the next 7 days'."
        ),
        parameters={
            "type": "object",
            "properties": {
                "as_of": {
                    "type": "string",
                    "description": (
                        "Required fixed ledger business date for this run in "
                        "YYYY-MM-DD. Reuse the same value across the whole task."
                    ),
                },
                "horizon_days": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 365,
                    "default": 7,
                },
                "include_overdue": {"type": "boolean", "default": True},
                "source_types": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "enum": [
                            "subscription",
                            "installment",
                            "card_statement",
                        ],
                    },
                    "description": (
                        "Optional source filter. Omit to query all canonical "
                        "obligation sources."
                    ),
                },
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
]


_GOAL_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="goal_portfolio_read",
        description=(
            "Read the authoritative Goal portfolio with lifecycle state, current immutable "
            "definition revision, factor boundaries, derived health/completeness, and real "
            "funding status. The default portfolio includes active and paused Goals while "
            "excluding draft and archived Goals. Use this before discussing or changing "
            "the user's Goals."
        ),
        parameters=goal_tool_input_schema("goal_portfolio_read"),
    ),
    _function_tool(
        name="goal_definition_read",
        description=(
            "Read one Goal's current immutable definition, factors, lifecycle, health, "
            "and optional account-backed funding binding."
        ),
        parameters=goal_tool_input_schema("goal_definition_read"),
    ),
    _function_tool(
        name="goal_factor_catalog_read",
        description=(
            "Read the closed catalog of supported Goal factors, their fixed direction, "
            "unit kind, and valid observation windows. Call this before authoring factors."
        ),
        parameters=goal_tool_input_schema("goal_factor_catalog_read"),
    ),
    _function_tool(
        name="goal_health_series_read",
        description=(
            "Read bounded monthly health histories for one or more Goals in one canonical "
            "batch. Each series retains Goal identity/state, revisioned boundaries, exact "
            "factor observations, availability, and current or last health. Values come "
            "from materialized closed periods plus the explicitly partial current period."
        ),
        parameters=goal_tool_input_schema("goal_health_series_read"),
    ),
]


_QUANT_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="quant_deep_scan",
        description=(
            "Ledger-driven financial health scan: burn rate, runway, savings rate, "
            "expense/income patterning, and an income/expense shock stress case. "
            "Derives cash-flow behavior from recorded activity—not a substitute for "
            "point-in-time net worth. For net worth, assets, liabilities, and liquid "
            "balances, call quant_get_balance."
        ),
        parameters={
            "type": "object",
            "properties": {
                "cash_flow_months": {
                    "type": "string",
                    "enum": ["3", "6", "12"],
                    "default": "3",
                    "description": "Look-back window (months) for cash-flow and trend inputs.",
                },
                "shock_profile": {
                    "type": "string",
                    "enum": ["mild", "standard", "severe"],
                    "description": (
                        "Optional preset that sets default shock magnitudes when "
                        "shock_income_drop_pct / shock_expense_increase_pct are omitted."
                    ),
                },
                "shock_income_drop_pct": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": (
                        "Fractional income reduction in the shock case (0-1; e.g. 0.2 = 20%). "
                        "Values greater than 1 are treated as percent and divided by 100."
                    ),
                },
                "shock_expense_increase_pct": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": (
                        "Fractional expense increase in the shock case (0-1; e.g. 0.15 = 15%). "
                        "Values greater than 1 are treated as percent and divided by 100."
                    ),
                },
                "fx_rates": {
                    "type": "object",
                    "additionalProperties": {"type": "number"},
                    "description": (
                        "Optional FX conversion map for multi-currency context during the scan "
                        "(currency code or pair key → rate vs ledger reporting currency)."
                    ),
                },
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": (
                        "Required user-local YYYY-MM-DD analysis date. It anchors "
                        "cash flow, balances, MTD comparisons, resilience, and scope."
                    ),
                },
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_get_balance",
        description=(
            "Point-in-time net worth, total assets, total liabilities, and liquid assets "
            "from the PostgreSQL ledger, in the ledger reporting currency. Use this—not "
            "quant_deep_scan—as the canonical source for balance-sheet figures. This is "
            "one current observation and cannot by itself prove net-worth growth."
        ),
        parameters={
            "type": "object",
            "properties": {
                "include_breakdown": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Include per-account asset/liability breakdown. Aggregate "
                        "financial structure is returned whenever available."
                    ),
                },
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": (
                        "Required user-local YYYY-MM-DD position date. It is passed "
                        "to the ledger query and persisted in query_scope for replay."
                    ),
                },
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_get_expenses",
        description=(
            "Expense aggregation from the ledger: totals, category (or time-bucket) "
            "breakdown, and optional period-over-period comparison. With compare_to and "
            "group_by=category, returns ranked category amounts, rates, and period shares "
            "for equal-length windows. compare_to=calendar_month additionally returns "
            "the prior aligned calendar period, a trailing aligned monthly average, and "
            "both changes for each category in one result. Use group_by day/week/month for spend trends; "
            "category for ranking. "
            "Do not use this for merchant/item-specific transaction questions like "
            "'麦当劳呢', 'how many times did I eat pizza', or 'list recent expenses'; "
            "use ledger_transactions_query with text_query instead."
        ),
        parameters={
            "type": "object",
            "properties": {
                "period": {
                    "type": "string",
                    "default": "last_month",
                    "description": (
                        "Relative window when start_date/end_date are omitted: last_month, "
                        "this_month, ytd, last_<N>_months, "
                        "last_<N>_complete_months (for example last_6_months or "
                        "last_3_complete_months), last_year, or all_time."
                    ),
                },
                "start_date": {
                    "type": "string",
                    "description": "Inclusive range start (YYYY-MM-DD); overrides relative period when paired.",
                },
                "end_date": {
                    "type": "string",
                    "description": "Inclusive range end (YYYY-MM-DD).",
                },
                "compare_to": {
                    "type": "string",
                    "description": (
                        "Comparison baseline: prev_period for the immediately preceding "
                        "equal-length window, yoy for the prior-year same window, or "
                        "calendar_month for the previous aligned calendar month plus a "
                        "trailing aligned monthly average. "
                        "Requires a bounded relative period or both start_date and "
                        "end_date. Omit to disable comparison."
                    ),
                },
                "trailing_months": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 12,
                    "default": 3,
                    "description": (
                        "Number of aligned prior calendar months included in the "
                        "trailing average when compare_to=calendar_month."
                    ),
                },
                "categories": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Include only these category names or root category paths "
                        "(case-insensitive)."
                    ),
                },
                "exclude_categories": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Exclude these category names (case-insensitive).",
                },
                "group_by": {
                    "type": "string",
                    "default": "category",
                    "description": "category | day | week | month. Time buckets populate trend; category returns top_n ranks.",
                },
                "sort_by": {
                    "type": "string",
                    "default": "amount",
                    "description": "amount (descending) or name (alphabetical).",
                },
                "top_n": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 50,
                    "default": 10,
                    "description": (
                        "Cap for ranked categories. Use 0 to return all categories. "
                        "Ignored for pure time-series group_by."
                    ),
                },
                "category_match": {
                    "type": "string",
                    "enum": ["exact", "root"],
                    "default": "exact",
                    "description": (
                        "exact matches a full category path; root includes descendants "
                        "when categories contains a root category path."
                    ),
                },
                "category_view": {
                    "type": "string",
                    "enum": ["root", "leaf", "full_path"],
                    "description": (
                        "Output category grain, independent from category_match: "
                        "root rolls descendants into their root; leaf keeps stable "
                        "leaf identities; full_path keeps the complete path. When "
                        "omitted, root matching uses root view and exact matching uses "
                        "full_path."
                    ),
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_get_income",
        description=(
            "Income aggregation from the ledger by source/category for a chosen window, "
            "with ranked top contributors. Same period tokens as quant_get_expenses."
        ),
        parameters={
            "type": "object",
            "properties": {
                "period": {
                    "type": "string",
                    "default": "last_month",
                    "description": (
                        "Relative window: last_month, this_month, ytd, "
                        "last_<N>_months, last_<N>_complete_months, last_year, "
                        "or all_time (matching quant_get_expenses)."
                    ),
                },
                "start_date": {
                    "type": "string",
                    "description": "Inclusive range start (YYYY-MM-DD); use with end_date.",
                },
                "end_date": {
                    "type": "string",
                    "description": "Inclusive range end (YYYY-MM-DD).",
                },
                "compare_to": {
                    "type": "string",
                    "description": (
                        "Comparison baseline: prev_period for the immediately preceding "
                        "equal-length window, or yoy for the prior-year same window. "
                        "Requires a bounded relative period or both start_date and "
                        "end_date. Omit to disable comparison."
                    ),
                },
                "categories": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Include only these income category names or paths.",
                },
                "exclude_categories": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Exclude these income category names or paths.",
                },
                "group_by": {
                    "type": "string",
                    "default": "category",
                    "description": "category | day | week | month.",
                },
                "sort_by": {
                    "type": "string",
                    "default": "amount",
                    "description": "amount (descending) or name (alphabetical).",
                },
                "top_n": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 50,
                    "default": 10,
                    "description": "Maximum number of income sources to return, by amount.",
                },
                "category_match": {
                    "type": "string",
                    "enum": ["exact", "root"],
                    "default": "exact",
                    "description": "exact matches a full path; root includes descendants.",
                },
                "category_view": {
                    "type": "string",
                    "enum": ["root", "leaf", "full_path"],
                    "description": (
                        "Output category grain, independent from the include/exclude "
                        "range. When omitted, root matching uses root view and exact "
                        "matching uses full_path."
                    ),
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_get_cashflow",
        description=(
            "Consecutive monthly income, expense, and net series from the ledger for "
            "burn trend, savings cadence, and runway-style intuition."
        ),
        parameters={
            "type": "object",
            "properties": {
                "months": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 36,
                    "default": 6,
                    "description": "Number of recent calendar months to include (most recent first in series).",
                },
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": (
                        "Required user-local YYYY-MM-DD analysis cut-off. It anchors "
                        "both the ledger window and persisted query_scope."
                    ),
                },
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_get_budget_diagnostics",
        description=(
            "Analyze historical budget fit over recent complete months ending before "
            "an explicit as-of date. Returns root-category distributions, volatility, "
            "sparsity, fixed candidates, cash-flow summary, savings rate, and liquidity "
            "coverage. This is diagnostic evidence, not the canonical current plan and "
            "not a mutation tool; use budget_get_plan for authored allocations and "
            "budget_analyze_execution for current-month performance."
        ),
        parameters={
            "type": "object",
            "properties": {
                "months": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 12,
                    "default": 3,
                    "description": (
                        "Number of recent complete calendar months to diagnose. "
                        "Default 3; excludes the current partial month."
                    ),
                },
                "as_of": {
                    "type": "string",
                    "description": "User-local YYYY-MM-DD analysis cut-off.",
                },
                "detail": {
                    "type": "string",
                    "enum": ["summary", "monthly"],
                    "default": "summary",
                    "description": (
                        "summary groups decision statistics per category; monthly also "
                        "projects each complete-month sample with its evidence ref."
                    ),
                },
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_simulate_spending",
        description=(
            "What-if for a one-off expense: converts to ledger currency if needed, "
            "then estimates runway impact and affordability against current burn/context. "
            "Does not post a transaction."
        ),
        parameters={
            "type": "object",
            "properties": {
                "expense_amount": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "description": "Purchase amount in expense_currency.",
                },
                "expense_currency": {
                    "type": "string",
                    "pattern": "^[A-Z]{3}$",
                    "description": (
                        "Optional ISO currency code for expense_amount. When omitted, "
                        "the Settings reporting currency is used."
                    ),
                },
                "fx_rate": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "description": (
                        "Multiply amount by this to reach ledger reporting currency. "
                        "Required when expense_currency differs from the ledger "
                        "reporting currency; omitted same-currency expenses use 1.0."
                    ),
                },
                "safety_margin_pct": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "default": 0.05,
                    "description": "Extra buffer fraction (e.g. 0.05 = 5%) applied in affordability logic.",
                },
            },
            "required": ["expense_amount"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_analyze_drawdown",
        description=(
            "Historical crisis drawdown (peak-to-trough loss, worst month, liquidity impact) "
            "using the risk engine: net worth and liquid assets load from the ledger, and "
            "portfolio weights are inferred from the ledger snapshot—no holdings argument. "
            "Prefer risk_analyze_drawdown when you have explicit {ticker: weight} allocations "
            "to analyze; use this for a fast, ledger-default stress path."
        ),
        parameters={
            "type": "object",
            "properties": {
                "scenario": {
                    "type": "string",
                    "enum": list(HISTORICAL_DRAWDOWN_SCENARIOS),
                    "default": "2020_covid",
                    "description": "Built-in crisis scenario identifier (e.g. 2020_covid, 2008_gfc).",
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_account_snapshot",
        description=(
            "Single-account balance and metadata snapshot: current balance, account "
            "type/currency, and last activity date. Use this when the user asks about a "
            "specific @mentioned account's balance/assets/holdings. For that account's "
            "transaction history, call ledger_transactions_query with account_ids_any. "
            "If exactly one account was @mentioned, omit account_id and the runtime will "
            "use that account."
        ),
        parameters={
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": (
                        "Ledger account UUID. Optional when the user selected exactly one "
                        "@account mention in the chat composer."
                    ),
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_eval_formula",
        description=(
            "Calculator / safe arithmetic tool for derived numbers (daily averages, ratios, "
            "remaining÷days, percent-of-total, multi-transaction sums). Every financial "
            "input must be passed in extra_context as "
            '{ "evidence_ref": "vN" } using that value\'s current-turn ref. The runtime '
            "resolves formula_value exactly. Percent inputs are percent-scale: 20% is 20; "
            "divide by a ratio_to_percentage conversion before applying it as a ratio. "
            "An absent per_unit means a total, not a monthly rate; normalize totals "
            "with a typed calendar horizon before combining them with rates. "
            "Do not repeat display values or put "
            "unit/currency on input objects — set unit and "
            "currency on the formula row. The calculator never reads the ledger itself. "
            "Semantic constants must use a replayable typed provenance. "
            "Batch every derived number intended for the final answer into as few calls as "
            "possible, and publish only returned results. "
            "Use the months_per_year unit conversion for annual/monthly arithmetic; do "
            "not construct 12 from repeated literal 1 values. "
            "Inputs, scopes, and declared outputs are dimension-checked; "
            "an invalid formula returns a local formula error and publishes no evidence, while "
            "other formulas in the same batch can still succeed. Use this instead of "
            "mental math whenever the user needs a specific computed figure. "
            "Discovering or loading this tool only exposes "
            "its schema; it does not execute a calculation. A calculation succeeded only "
            "when this tool call returns status success/partial with an evidence ref. On "
            "failure, use row diagnostics to correct expressions or obtain missing evidence; "
            "do not repeat unchanged calls. Successful siblings remain usable. "
            "When retryable=false the tool is unavailable for this turn; do not call it "
            "again or invent the result in prose."
            " The tool name, evidence refs, formula variables, and evaluator details are "
            "private authoring metadata and must never appear in the final answer; explain "
            "a useful method only in domain language."
        ),
        parameters={
            "type": "object",
            "properties": {
                "formulas": {
                    "type": "array",
                    "description": "One or more independent expressions evaluated in the same context.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "label": {
                                "type": "string",
                                "description": "Optional display name for the result row.",
                            },
                            "formula": {
                                "type": "string",
                                "description": (
                                    "Expression using + - * / parentheses and named variables "
                                    "from context (e.g. liquid_assets / net_worth)."
                                ),
                            },
                            "unit": {
                                "type": "string",
                                "enum": [
                                    "scalar",
                                    "currency",
                                    "percentage",
                                    "ratio",
                                    "month",
                                    "day",
                                    "count",
                                ],
                                "default": "scalar",
                                "description": (
                                    "Canonical result unit. Use currency for amounts, "
                                    "percentage for percent values, month for durations, "
                                    "or scalar when dimensionless."
                                ),
                            },
                            "currency": {
                                "type": "string",
                                "description": (
                                    "Required three-letter ISO currency when unit=currency."
                                ),
                            },
                            "per_unit": {
                                "type": "string",
                                "enum": ["day", "month", "year"],
                                "description": (
                                    "Optional denominator for rate outputs, for example day "
                                    "for a currency-per-day daily average."
                                ),
                            },
                            "scope_relation": {
                                "type": "string",
                                "enum": ["same_scope", "comparison"],
                                "default": "same_scope",
                                "description": (
                                    "Declare comparison only when formula inputs "
                                    "intentionally come from different analysis scopes."
                                ),
                            },
                        },
                        "required": ["formula"],
                        "additionalProperties": False,
                    },
                },
                "extra_context": {
                    "type": "object",
                    "additionalProperties": {
                        "oneOf": [
                            {
                                "type": "object",
                                "properties": {
                                    "evidence_ref": {
                                        "type": "string",
                                        "pattern": "^v[1-9][0-9]*$",
                                        "description": (
                                            "Current-turn short ref such as v27. "
                                            "Never pass values, opaque aliases, call "
                                            "ids, or stale ordinals."
                                        ),
                                    }
                                },
                                "required": ["evidence_ref"],
                                "additionalProperties": False,
                            },
                            {
                                "type": "object",
                                "properties": {
                                    "value": {"type": "number"},
                                    "dimension": {"type": "string", "enum": ["day"]},
                                    "provenance": {
                                        "type": "string",
                                        "enum": ["analysis_horizon"],
                                    },
                                    "start_date": {"type": "string"},
                                    "end_date": {"type": "string"},
                                    "day_count": {
                                        "type": "string",
                                        "enum": ["inclusive", "exclusive_start"],
                                    },
                                },
                                "required": [
                                    "value",
                                    "dimension",
                                    "provenance",
                                    "start_date",
                                    "end_date",
                                    "day_count",
                                ],
                                "additionalProperties": False,
                            },
                            {
                                "type": "object",
                                "properties": {
                                    "value": {"type": "number"},
                                    "dimension": {"type": "string", "enum": ["month"]},
                                    "provenance": {
                                        "type": "string",
                                        "enum": ["analysis_horizon"],
                                    },
                                    "start_date": {"type": "string"},
                                    "end_date": {"type": "string"},
                                    "month_count": {
                                        "type": "string",
                                        "enum": ["complete_calendar_months"],
                                    },
                                },
                                "required": [
                                    "value",
                                    "dimension",
                                    "provenance",
                                    "start_date",
                                    "end_date",
                                    "month_count",
                                ],
                                "additionalProperties": False,
                            },
                            {
                                "type": "object",
                                "properties": {
                                    "value": {"type": "number"},
                                    "dimension": {
                                        "type": "string",
                                        "enum": ["scalar", "month"],
                                    },
                                    "provenance": {
                                        "type": "string",
                                        "enum": ["unit_conversion"],
                                    },
                                    "conversion": {
                                        "type": "string",
                                        "enum": [
                                            "ratio_to_percentage",
                                            "months_per_year",
                                            "months_per_quarter",
                                        ],
                                    },
                                },
                                "required": ["value", "provenance", "conversion"],
                                "additionalProperties": False,
                            },
                        ],
                    },
                    "description": (
                        "Named inputs. Each financial quantity object contains only "
                        "evidence_ref; the runtime resolves its canonical value. "
                        "Do not attach unit, currency, label, or display text here — those "
                        "belong on the formula row. Financial quantities require evidence_ref. "
                        "A remaining day count instead requires dimension=day, "
                        "provenance=analysis_horizon, start_date, end_date, and day_count; "
                        "a complete calendar-month count requires dimension=month, the "
                        "same provenance and dates, and "
                        "month_count=complete_calendar_months; "
                        "ratio-to-percent conversion uses provenance=unit_conversion, "
                        "conversion=ratio_to_percentage, and value=100; dimension defaults "
                        "deterministically to scalar and a conflicting explicit dimension is "
                        "rejected. Annual/monthly conversion uses value=12, "
                        "provenance=unit_conversion, conversion=months_per_year; "
                        "quarterly/monthly conversion uses value=3, "
                        "provenance=unit_conversion, conversion=months_per_quarter; dimension "
                        "defaults deterministically to month. Bare formula literals other "
                        "than 0 and 1 are rejected."
                    ),
                },
            },
            "required": ["formulas"],
            "additionalProperties": False,
        },
    ),
]


_CASHFLOW_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="cashflow_project_runway",
        description=(
            "Deterministic runway projection with base and sensitivity-band paths. "
            "Omit numeric inputs to pull liquid assets, income, "
            "and expenses from the ledger; pass overrides only when the user gives "
            "explicit figures."
        ),
        parameters={
            "type": "object",
            "properties": {
                "liquid_assets": {
                    "type": "number",
                    "minimum": 0,
                    "description": (
                        "Override: current liquid assets in the Settings reporting currency."
                    ),
                },
                "monthly_income": {
                    "type": "number",
                    "minimum": 0,
                    "description": (
                        "Override: average monthly income in the Settings reporting "
                        "currency."
                    ),
                },
                "monthly_expense": {
                    "type": "number",
                    "minimum": 0,
                    "description": (
                        "Override: average monthly expense in the Settings reporting "
                        "currency."
                    ),
                },
                "monthly_burn": {
                    "type": "number",
                    "minimum": 0,
                    "description": (
                        "Optional monthly net-outflow override in the Settings reporting "
                        "currency."
                    ),
                },
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": "Required ledger business date (YYYY-MM-DD) for replayable scope identity.",
                },
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="cashflow_simulate_life_event",
        description=(
            "Stress-test runway after a discrete life event (job_loss, medical, relocation, "
            "baby, sabbatical, …): event-specific deltas combine with ledger-resolved "
            "starting balances when overrides are not supplied."
        ),
        parameters={
            "type": "object",
            "properties": {
                "event_type": {
                    "type": "string",
                    "description": "Event type: job_loss, medical, relocation, baby, sabbatical, etc.",
                },
                "liquid_assets": {"type": "number"},
                "monthly_income": {"type": "number"},
                "monthly_expense": {"type": "number"},
                "event_params": {
                    "type": "object",
                    "description": "Event-specific parameters (e.g. cost, duration).",
                },
            },
            "required": ["event_type"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="cashflow_bankruptcy_prob",
        description=(
            "Monte Carlo estimate of running out of liquid assets within the horizon under "
            "stochastic cashflow assumptions. Inputs default from the ledger when omitted. "
            "Illustrative model output—not a credit rating, legal insolvency forecast, or "
            "investment advice."
        ),
        parameters={
            "type": "object",
            "properties": {
                "liquid_assets": {
                    "type": "number",
                    "description": "Override starting liquid assets.",
                },
                "monthly_income": {
                    "type": "number",
                    "description": "Override mean or path driver for income.",
                },
                "monthly_expense": {
                    "type": "number",
                    "description": "Override expense level used in simulation.",
                },
                "num_simulations": {
                    "type": "integer",
                    "default": 10000,
                    "description": "Monte Carlo sample size (higher = smoother estimate, more CPU).",
                },
                "months": {
                    "type": "integer",
                    "default": 120,
                    "description": "Projection horizon in months.",
                },
            },
            "additionalProperties": False,
        },
    ),
]


_RISK_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="risk_portfolio_analysis",
        description=(
            "Portfolio risk analytics from historical returns: CVaR, VaR, Sharpe, "
            "volatility, and max drawdown. Pass holdings as {ticker: weight} fractions "
            "(non-negative, sum ~1). Return series are fetched from market data when "
            "historical_returns is omitted."
        ),
        parameters={
            "type": "object",
            "properties": {
                "holdings": {
                    "type": "object",
                    "additionalProperties": {"type": "number"},
                    "description": (
                        "Portfolio weights as allocation fractions (non-negative, typically sum to 1.0), "
                        'e.g. {"SPY": 0.6, "AGG": 0.4}.'
                    ),
                },
                "historical_returns": {
                    "type": "object",
                    "description": "Optional pre-built return matrix keyed like internal risk helpers; omit for auto-fetch.",
                },
            },
            "required": ["holdings"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="risk_optimize_allocation",
        description=(
            "Rebalance suggestion via Riskfolio-Lib from current weights and history: "
            "risk_parity (equal risk contribution), min_variance, or max_sharpe. Supply "
            "historical_returns only if you already fetched it; otherwise the engine loads data."
        ),
        parameters={
            "type": "object",
            "properties": {
                "holdings": {
                    "type": "object",
                    "additionalProperties": {"type": "number"},
                    "description": "Starting weights as fractions (≥0, typically sum to ~1).",
                },
                "historical_returns": {
                    "type": "object",
                    "description": "Optional returns payload; omit to fetch by ticker from market data.",
                },
                "objective": {
                    "type": "string",
                    "enum": ["risk_parity", "min_variance", "max_sharpe"],
                    "default": "risk_parity",
                    "description": "Optimization objective (Riskfolio-Lib).",
                },
            },
            "required": ["holdings"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="risk_stress_test",
        description=(
            "Apply a named historical shock template (e.g. 2020_covid, 2008_gfc, 2022_rates) "
            "to the given weight vector and return scenario-specific loss estimates."
        ),
        parameters={
            "type": "object",
            "properties": {
                "holdings": {
                    "type": "object",
                    "additionalProperties": {"type": "number"},
                    "description": "Portfolio weights as fractions (non-negative; typical sum ~1).",
                },
                "scenario": {
                    "type": "string",
                    "description": "Scenario id aligned with the risk template catalog (e.g. 2020_covid, 2008_gfc).",
                },
            },
            "required": ["holdings", "scenario"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="risk_analyze_drawdown",
        description=(
            "Full historical drawdown study with explicit holdings: peak-to-trough loss, "
            "worst month, liquidity impact, recovery hints. Requires portfolio_holdings "
            "{ticker: weight}; net worth and liquid assets default from the ledger. "
            "Contrast quant_analyze_drawdown, which infers weights from the ledger only "
            "and takes no holdings argument."
        ),
        parameters={
            "type": "object",
            "properties": {
                "portfolio_holdings": {
                    "type": "object",
                    "minProperties": 1,
                    "propertyNames": {
                        "type": "string",
                        "pattern": "^[A-Z0-9][A-Z0-9.\\-=^_]{0,19}$",
                    },
                    "additionalProperties": {"type": "number", "minimum": 0},
                    "description": "Required allocation fractions per tradable symbol in the scenario set.",
                },
                "current_net_worth": {
                    "type": "number",
                    "minimum": 0,
                    "description": (
                        "Optional current net-worth base in the Settings reporting "
                        "currency; otherwise loaded from the ledger."
                    ),
                },
                "current_liquid_assets": {
                    "type": "number",
                    "minimum": 0,
                    "description": (
                        "Optional liquid-assets base in the Settings reporting currency; "
                        "otherwise derived from the ledger liquidity breakdown."
                    ),
                },
                "scenario": {
                    "type": "string",
                    "enum": list(HISTORICAL_DRAWDOWN_SCENARIOS),
                    "default": "2020_covid",
                    "description": "Historical stress id (same naming as quant_analyze_drawdown).",
                },
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": "Required ledger business date (YYYY-MM-DD) for replayable scope identity.",
                },
            },
            "required": ["portfolio_holdings", "as_of"],
            "additionalProperties": False,
        },
    ),
]


_VALUATION_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="valuation_debt_score",
        description=(
            "Mortgage + other debt service quality: DSCR-style coverage, 0-100 debt score, "
            "and amortization detail via numpy-financial conventions. Monthly income defaults "
            "from the ledger when not passed. mortgage_rate is annual percent APR, not decimal."
        ),
        parameters={
            "type": "object",
            "properties": {
                "mortgage_principal": {
                    "type": "number",
                    "description": "Loan principal in account currency.",
                },
                "mortgage_rate": {
                    "type": "number",
                    "description": "Annual note rate in percent (e.g. 3.5 means 3.5% APR), matching numpy-financial pmt().",
                },
                "mortgage_term_years": {
                    "type": "integer",
                    "description": "Loan term in years.",
                },
                "other_debt_monthly": {
                    "type": "number",
                    "default": 0,
                    "description": "Other monthly debt payments.",
                },
                "monthly_income": {
                    "type": "number",
                    "description": "Override: auto-resolves from ledger.",
                },
            },
            "required": ["mortgage_principal", "mortgage_rate", "mortgage_term_years"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="valuation_prepay_vs_invest",
        description=(
            "Compare allocating a lump sum to mortgage prepayment versus investing it at "
            "an assumed return (numpy-financial NPV-style framing). mortgage_rate: annual "
            "percent (same as valuation_debt_score). expected_return: annual return as "
            "decimal (0.08 = 8%). horizon fixed in whole years."
        ),
        parameters={
            "type": "object",
            "properties": {
                "prepay_amount": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "description": "Lump sum in the Settings reporting currency.",
                },
                "mortgage_rate": {
                    "type": "number",
                    "minimum": 0,
                    "description": "Annual mortgage rate in percent (e.g. 4.0 for 4% APR).",
                },
                "expected_return": {
                    "type": "number",
                    "exclusiveMinimum": -1,
                    "description": "Expected annual investment return as decimal (0.07 = 7% per year).",
                },
                "years": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Horizon in whole years.",
                },
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": "Required ledger business date (YYYY-MM-DD) for replayable scope identity.",
                },
            },
            "required": [
                "prepay_amount",
                "mortgage_rate",
                "expected_return",
                "years",
                "as_of",
            ],
            "additionalProperties": False,
        },
    ),
]


_MARKET_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="market_quote_history",
        description=(
            "Preferred tool for user-facing market questions that need a latest quote, "
            "recent price trend, or both. Fetches one or more tickers once and returns "
            "citable quote and period-summary evidence plus chart series. Use one widest "
            "requested period; do not also call market_snapshot, "
            "market_historical_returns, or market_macro_indicators unless the user "
            "explicitly asks for separate macroeconomic context."
        ),
        parameters={
            "type": "object",
            "properties": {
                "tickers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": 'Provider symbols (e.g. ["BTC-USD", "AAPL"]).',
                },
                "period": {
                    "type": "string",
                    "default": "3mo",
                    "description": "One lookback window: 1mo, 3mo, 6mo, 1y, 2y, 5y, or 10y.",
                },
            },
            "required": ["tickers"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="market_snapshot",
        description=(
            "Latest delayed quote only for one or more tickers. For any request that also "
            "mentions history, performance, trend, highs/lows, or a chart, use "
            "market_quote_history instead and do not call this tool separately."
        ),
        parameters={
            "type": "object",
            "properties": {
                "tickers": {
                    "type": "array",
                    "maxItems": SCOUT_MAX_TARGET_TICKERS,
                    "items": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": SCOUT_MAX_TICKER_LENGTH,
                    },
                    "description": (
                        'Ticker symbols (e.g. ["TSLA", "NVDA"]); '
                        f"up to {SCOUT_MAX_TARGET_TICKERS} symbols per call."
                    ),
                },
            },
            "required": ["tickers"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="market_fx_rates",
        description=(
            "FX cross-rates anchored to base_currency (the Settings reporting currency "
            "when omitted): each key reports a "
            "pair rate and the reciprocal for convenience. Use for conversion context in "
            "queries and tools."
        ),
        parameters={
            "type": "object",
            "properties": {
                "base_currency": {
                    "type": "string",
                    "description": (
                        "Optional ISO currency treated as '1 unit' in the returned table. "
                        "Defaults to the Settings reporting currency."
                    ),
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="market_macro_indicators",
        description=(
            "Macroeconomic context bundle (inflation, risk-free proxy, GDP growth). Call "
            "only when the user explicitly asks about macro conditions or their effect; "
            "never use it merely to answer a quote or price-history question."
        ),
        parameters={
            "type": "object",
            "properties": {
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": (
                        "Required current ledger business date (YYYY-MM-DD). This tool "
                        "does not serve historical macro observations; provider retrieval "
                        "time is returned separately."
                    ),
                },
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="market_historical_returns",
        description=(
            "Portfolio-risk input returning daily price returns. Risk tools call this "
            "automatically. For user-facing price history, trend, or chart questions use "
            "market_quote_history instead."
        ),
        parameters={
            "type": "object",
            "properties": {
                "tickers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Symbols consistent with the market data provider (e.g. SPY, AAPL).",
                },
                "period": {
                    "type": "string",
                    "default": "5y",
                    "description": "Lookback token: 1y, 2y, 5y, 10y, max (provider-dependent).",
                },
            },
            "required": ["tickers"],
            "additionalProperties": False,
        },
    ),
]


_SCORING_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="scoring_anomaly_detection",
        description=(
            "Flag outlier months in expense levels using z-scores vs the series mean. "
            "When values is omitted, monthly expense totals load from the ledger for "
            "the last months window."
        ),
        parameters={
            "type": "object",
            "properties": {
                "values": {
                    "type": "array",
                    "items": {"type": "number"},
                    "description": "Optional explicit series (e.g. monthly spend); omit to use ledger expenses.",
                },
                "z_threshold": {
                    "type": "number",
                    "default": 2.5,
                    "description": "Standard-deviation multiple beyond which a point is flagged (typical 2-3).",
                },
                "labels": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional parallel labels (e.g. YYYY-MM) for output rows; auto from ledger if omitted.",
                },
                "months": {
                    "type": "integer",
                    "default": 12,
                    "description": "Ledger lookback length when values is not provided.",
                },
            },
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="scoring_burn_stats",
        description=(
            "Calculate burn mean, median, standard deviation, median absolute "
            "deviation, and volatility from a bounded complete-month ledger window."
        ),
        parameters={
            "type": "object",
            "properties": {
                "months": {
                    "type": "integer",
                    "default": 12,
                    "minimum": 1,
                    "maximum": 60,
                    "description": "Number of complete ledger months to analyze.",
                },
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": "Required ledger business date (YYYY-MM-DD) for replayable scope identity.",
                },
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
]


_TRAVEL_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="travel_budget_builder",
        description=(
            "Build category-level travel budget scenarios from researched or user-provided "
            "cost assumptions. Includes fixed transport, lodging, daily variable spend, "
            "activities, hidden costs, contingency, and remaining-to-pay."
        ),
        parameters={
            "type": "object",
            "properties": {
                "currency": {
                    "type": "string",
                    "description": "Output currency; the handler enforces the Settings reporting currency.",
                },
                "scenarios": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "scenario_name": {"type": "string"},
                            "currency": {"type": "string"},
                            "fixed_transport": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "nightly_lodging": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "nights": {"type": "integer", "default": 0, "minimum": 0},
                            "rooms": {"type": "integer", "default": 1, "minimum": 1},
                            "lodging_taxes_and_fees": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "daily_food_per_person": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "daily_local_transport_per_person": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "duration_days": {
                                "type": "integer",
                                "default": 0,
                                "minimum": 0,
                            },
                            "party_size": {
                                "type": "integer",
                                "default": 1,
                                "minimum": 1,
                            },
                            "payer_share": {
                                "type": "number",
                                "default": 1,
                                "minimum": 0,
                                "maximum": 1,
                            },
                            "activities": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "pre_trip_costs": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "hidden_costs": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "contingency_pct": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                            "prepaid_amount": {
                                "type": "number",
                                "default": 0,
                                "minimum": 0,
                            },
                        },
                        "required": ["scenario_name", "currency"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["scenarios"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="travel_scenario_compare",
        description=(
            "Compare lean/base/comfort/splurge trip scenarios against recovery and "
            "liquidity thresholds, then recommend the largest scenario inside thresholds."
        ),
        parameters={
            "type": "object",
            "properties": {
                "scenarios": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "trip_total": {"type": "number", "minimum": 0},
                            "recovery_months": {"type": "integer", "minimum": 0},
                        },
                        "required": ["name", "trip_total"],
                        "additionalProperties": False,
                    },
                },
                "max_recovery_months": {"type": "integer", "minimum": 0},
                "max_spend_to_liquid_assets_ratio": {
                    "type": "number",
                    "minimum": 0,
                },
                "liquid_assets": {"type": "number", "minimum": 0},
            },
            "required": ["scenarios"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="travel_budget_affordability_table",
        description=(
            "Build a deterministic inline table artifact for travel affordability. "
            "Pass only fixed scenario totals and short per-row verdict text; the backend "
            "fills remaining-to-pay, post-trip assets, spend ratio, recovery months, "
            "and threshold status. The result includes `answer_token`; include that "
            "token exactly once in the final answer where the GenUI table belongs, "
            "on its own line as a standalone paragraph, and do not recreate the "
            "rows as a Markdown table."
        ),
        parameters={
            "type": "object",
            "properties": {
                "currency": {
                    "type": "string",
                    "description": "Output currency; the handler enforces the Settings reporting currency.",
                },
                "destination": {"type": "string"},
                "liquid_assets": {"type": "number", "minimum": 0},
                "prepaid_amount": {"type": "number", "default": 0, "minimum": 0},
                "monthly_recovery_capacity": {"type": "number", "minimum": 0},
                "max_recovery_months": {"type": "integer", "minimum": 0},
                "max_spend_to_liquid_assets_ratio": {
                    "type": "number",
                    "minimum": 0,
                },
                "scenarios": {
                    "type": "array",
                    "description": (
                        "Exactly four rows: user_budget, minimum, economy, comfortable."
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "scenario_id": {
                                "type": "string",
                                "enum": [
                                    "user_budget",
                                    "minimum",
                                    "economy",
                                    "comfortable",
                                ],
                            },
                            "label": {"type": "string"},
                            "trip_total": {"type": "number", "minimum": 0},
                            "source": {"type": "string"},
                            "verdict": {
                                "type": "string",
                                "description": "Short row verdict only; no long explanation.",
                            },
                        },
                        "required": ["scenario_id", "trip_total"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["scenarios", "liquid_assets"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="travel_recovery_plan",
        description=(
            "Calculate post-trip cash buffer recovery months and optional travel debt "
            "payoff months from income, expenses, minimum debt payments, APR, and "
            "available recovery capacity."
        ),
        parameters={
            "type": "object",
            "properties": {
                "currency": {
                    "type": "string",
                    "description": "Output currency; the handler enforces the Settings reporting currency.",
                },
                "trip_spend": {"type": "number", "minimum": 0},
                "post_trip_liquid_assets": {"type": "number", "minimum": 0},
                "target_cash_buffer": {"type": "number", "minimum": 0},
                "monthly_income": {"type": "number", "minimum": 0},
                "monthly_expense": {"type": "number", "minimum": 0},
                "minimum_debt_payments": {
                    "type": "number",
                    "default": 0,
                    "minimum": 0,
                },
                "travel_debt_principal": {
                    "type": "number",
                    "default": 0,
                    "minimum": 0,
                },
                "travel_debt_apr": {
                    "type": "number",
                    "description": "Annual percentage rate as decimal or percent (0.24 or 24 for 24%).",
                    "minimum": 0,
                },
                "extra_debt_payment_capacity": {"type": "number", "minimum": 0},
            },
            "required": [
                "trip_spend",
                "post_trip_liquid_assets",
                "target_cash_buffer",
                "monthly_income",
                "monthly_expense",
            ],
            "additionalProperties": False,
        },
    ),
]


# ---------------------------------------------------------------------------
# create_all_tools
# ---------------------------------------------------------------------------


_INLINE_ARTIFACT_TOOL_NAMES = frozenset({"travel_budget_affordability_table"})

_CUSTOM_GROUP_CAPABILITY: dict[str, ToolCapabilityKind] = {
    "skills": "skill",
    "budget": "read",
    "quant": "analysis",
    "cashflow": "analysis",
    "risk": "analysis",
    "valuation": "analysis",
    "market": "analysis",
    "scoring": "analysis",
    "travel": "analysis",
    "goals": "read",
}

# These tools are returned by the ledger proposal factory for implementation
# cohesion, but they do not create proposals. Keeping the distinction here makes
# the registry branch on an authored contract instead of a name prefix or the
# Python list that happened to contain the schema.
_PROPOSAL_LOOKUP_CAPABILITIES: dict[str, ToolCapabilityKind] = {
    "subscription_search": "search",
}

_EVIDENCE_ONLY_TOOL_NAMES = frozenset(
    {
        "budget_get_plan",
        "budget_analyze_execution",
        "quant_deep_scan",
        "quant_get_balance",
        "quant_get_expenses",
        "quant_get_income",
        "quant_get_cashflow",
        "quant_get_budget_diagnostics",
        "quant_simulate_spending",
        "quant_analyze_drawdown",
        "quant_account_snapshot",
        "quant_eval_formula",
        "goal_portfolio_read",
        "goal_definition_read",
        "goal_factor_catalog_read",
        "goal_health_series_read",
        "market_snapshot",
        "market_quote_history",
        "market_fx_rates",
        "market_macro_indicators",
        "market_historical_returns",
        "cashflow_project_runway",
        "risk_analyze_drawdown",
        "valuation_prepay_vs_invest",
        "scoring_burn_stats",
    }
)
_GOAL_READ_TOOL_NAMES = frozenset(
    {
        "goal_portfolio_read",
        "goal_definition_read",
        "goal_factor_catalog_read",
        "goal_health_series_read",
    }
)
_NO_PERSIST_FINANCIAL_TOOL_NAMES = frozenset(
    str(tool["name"])
    for tool_group in (
        _BUDGET_TOOLS,
        _QUANT_TOOLS,
        _CASHFLOW_TOOLS,
        _RISK_TOOLS,
        _VALUATION_TOOLS,
        _MARKET_TOOLS,
        _SCORING_TOOLS,
    )
    for tool in tool_group
)


def _quant_output_validator(name: str):
    def validate(payload: Any) -> dict[str, Any]:
        return validate_quant_tool_result(name, payload)

    return validate


def _results_spec_for(name: str) -> ToolResultSpec:
    if name in _INLINE_ARTIFACT_TOOL_NAMES:
        return ToolResultSpec(never_persist=True)
    if name in _GOAL_READ_TOOL_NAMES:
        return ToolResultSpec(
            output_schema=goal_tool_output_schema(name),
            validate_output=lambda payload: validate_goal_tool_result(name, payload),
            model_view="evidence_only",
            model_projector=project_goal_result_for_model,
        )
    if name in _NO_PERSIST_FINANCIAL_TOOL_NAMES:
        if name == "budget_get_plan":
            output_schema = budget_plan_output_schema()
            validate_output = validate_budget_tool_output
            materialized_output_schema = budget_plan_materialized_output_schema()
            validate_materialized_output = validate_budget_materialized_tool_output
            model_projector = project_budget_plan_for_model
        elif name == "budget_analyze_execution":
            output_schema = budget_execution_output_schema()
            validate_output = validate_budget_execution_tool_output
            materialized_output_schema = (
                budget_execution_materialized_output_schema()
            )
            validate_materialized_output = (
                validate_budget_execution_materialized_tool_output
            )
            model_projector = project_budget_execution_for_model
        elif name in NORMALIZED_QUANT_TOOL_NAMES:
            output_schema = quant_tool_output_schema(name)
            validate_output = _quant_output_validator(name)
            materialized_output_schema = None
            validate_materialized_output = None
            model_projector = {
                "quant_get_budget_diagnostics": project_budget_diagnostics_for_model,
                "quant_account_snapshot": project_account_snapshot_for_model,
                "quant_eval_formula": project_formula_for_model,
            }.get(name)
            if name in {
                "cashflow_project_runway",
                "risk_analyze_drawdown",
                "valuation_prepay_vs_invest",
                "market_macro_indicators",
                "scoring_burn_stats",
            }:
                model_projector = project_normalized_financial_result_for_model
        else:
            output_schema = None
            validate_output = None
            materialized_output_schema = None
            validate_materialized_output = None
            model_projector = None
        return ToolResultSpec(
            output_schema=output_schema,
            validate_output=validate_output,
            materialized_output_schema=materialized_output_schema,
            validate_materialized_output=validate_materialized_output,
            model_view=(
                "evidence_only" if name in _EVIDENCE_ONLY_TOOL_NAMES else "full"
            ),
            model_projector=model_projector,
            never_persist=True,
            fetch_tool_name=(
                None if name == "quant_eval_formula" else "tool_result_fetch"
            ),
        )
    if name in _EVIDENCE_ONLY_TOOL_NAMES:
        return ToolResultSpec(model_view="evidence_only")
    return ToolResultSpec()


def _custom_tool_def(
    tool_schema: dict[str, Any],
    *,
    handler: ToolHandler,
    group: str,
) -> ToolDef:
    name = str(tool_schema["name"])
    description = str(tool_schema.get("description") or "")
    try:
        capability_kind = _CUSTOM_GROUP_CAPABILITY[group]
    except KeyError as exc:
        raise ValueError(
            f"custom tool group {group!r} has no capability contract"
        ) from exc
    return ToolDef(
        name=name,
        input_schema=dict(tool_schema.get("parameters") or {}),
        handler=handler,
        description_builder=description,
        catalog=ToolCatalogSpec(
            contract_version={
                "bookkeeping_suggest_defaults": "2",
                "cashflow_project_runway": "2",
                "risk_analyze_drawdown": "2",
                "valuation_prepay_vs_invest": "2",
                "market_macro_indicators": "2",
                "scoring_burn_stats": "2",
                "quant_eval_formula": "4",
                "quant_get_expenses": "2",
                "goal_health_series_read": "2",
            }.get(name, "1"),
            open_input_schema_paths={
                "cashflow_simulate_life_event": (
                    "$.properties.event_params",
                ),
                "risk_portfolio_analysis": (
                    "$.properties.historical_returns",
                ),
                "risk_optimize_allocation": (
                    "$.properties.historical_returns",
                ),
                "propose_installment": (
                    "$.properties.conversion_context",
                ),
            }.get(name, ()),
        ),
        display=ToolDisplaySpec(
            user_facing_name=_tool_display_name(name),
            group=group,
            capability_kind=capability_kind,
            result_surface=(
                "answer_body" if name in _INLINE_ARTIFACT_TOOL_NAMES else "work"
            ),
            search_hint=description,
            result_kind="table" if name in _INLINE_ARTIFACT_TOOL_NAMES else "text",
        ),
        evidence=_evidence_spec_for_tool(name),
        results=_results_spec_for(name),
    )


def _bookkeeping_suggest_tool_def(
    tool_schema: dict[str, Any],
    *,
    handler: ToolHandler,
) -> ToolDef:
    def _activity_description(_context: dict[str, Any]) -> str:
        return "Checking recent transaction patterns"

    def _result_summary(context: dict[str, Any]) -> str:
        output = context.get("output")
        if not isinstance(output, dict):
            return "Reviewed recent transaction patterns"
        top_account = output.get("top_account")
        top_category = output.get("top_category")
        match_count = output.get("match_count")
        confidence = str(output.get("confidence") or "").strip().lower()
        match_basis = str(output.get("match_basis") or "").strip().lower()
        if isinstance(top_account, dict) or isinstance(top_category, dict):
            account_name = (
                str(top_account.get("name") or "").strip()
                if isinstance(top_account, dict)
                else ""
            )
            category_label = ""
            if isinstance(top_category, dict):
                category_label = str(
                    top_category.get("path") or top_category.get("name") or ""
                ).strip()
            if match_basis == "amount_only_fallback":
                if account_name:
                    return f"Found same-amount history on {account_name}; category needs confirmation"
                if category_label:
                    return f"Found same-amount {category_label} history; confirm the category"
            if confidence == "high" and account_name:
                return f"Found a strong recent match on {account_name}"
            if confidence == "high" and category_label:
                return f"Found a strong recent {category_label} match"
            if account_name:
                return f"Found a possible recent match on {account_name}"
            if category_label:
                return f"Found a possible recent {category_label} match"
        if isinstance(match_count, int) and match_count > 0:
            return f"Found {match_count} recent transaction matches"
        return "No recent transaction match found"

    name = str(tool_schema["name"])
    description = str(tool_schema.get("description") or "")
    return ToolDef(
        name=name,
        input_schema=dict(tool_schema.get("parameters") or {}),
        handler=handler,
        description_builder=description,
        semantics=ToolSemanticsSpec(
        ),
        permissions=ToolPermissionSpec(
            check_permissions=lambda _ctx: PermissionDecision.allow(),
        ),
        results=ToolResultSpec(
            output_schema=bookkeeping_defaults_output_schema(),
            validate_output=validate_bookkeeping_defaults_result,
            never_persist=True,
            model_view="full",
            model_projector=project_bookkeeping_defaults_for_model,
        ),
        display=ToolDisplaySpec(
            user_facing_name="Transaction Match",
            group="proposal",
            capability_kind="analysis",
            search_hint=description,
            result_kind="table",
            activity_description=_activity_description,
            tool_use_summary=_activity_description,
            result_summary=_result_summary,
        ),
        evidence=_evidence_spec_for_tool(name),
        catalog=ToolCatalogSpec(
            namespace="proposal",
            contract_version="2",
            permission_class="read",
        ),
    )


def _ledger_read_tool_def(
    tool_schema: dict[str, Any],
    *,
    handler: ToolHandler,
) -> ToolDef:
    name = str(tool_schema["name"])
    description = str(tool_schema.get("description") or "")

    def _activity_description(_context: dict[str, Any]) -> str:
        return _tool_display_name(name)

    def _result_summary(context: dict[str, Any]) -> str:
        output = context.get("output")
        if isinstance(output, dict):
            matched_count = output.get("matched_count")
            returned_count = output.get("returned_count")
            if isinstance(matched_count, int) and isinstance(returned_count, int):
                if output.get("has_more") is True:
                    return (
                        f"{_tool_display_name(name)} returned {returned_count} "
                        f"of {matched_count} matching rows"
                    )
                return (
                    f"{_tool_display_name(name)} returned {returned_count} "
                    "matching rows"
                )
            count = output.get("count") or output.get("total")
            if isinstance(count, int):
                return f"{_tool_display_name(name)} returned {count} rows"
        return f"{_tool_display_name(name)} completed"

    model_projectors = {
        "ledger_transactions_query": project_transactions_query_for_model,
        "ledger_accounts_read": project_accounts_read_for_model,
        "ledger_merchant_spending_summary": (
            project_merchant_spending_summary_for_model
        ),
        "ledger_subscriptions_read": project_subscriptions_for_model,
        "ledger_card_statement_read": project_card_statement_for_model,
        "ledger_credit_card_payment_options_read": (
            project_credit_card_payment_options_for_model
        ),
        "ledger_upcoming_payments_read": project_upcoming_payments_for_model,
    }

    return ToolDef(
        name=name,
        input_schema=dict(tool_schema.get("parameters") or {}),
        handler=handler,
        description_builder=description,
        semantics=ToolSemanticsSpec(
        ),
        permissions=ToolPermissionSpec(
            check_permissions=lambda _ctx: PermissionDecision.allow(),
        ),
        results=ToolResultSpec(
            output_schema=(
                ledger_transaction_query_output_schema()
                if name == "ledger_transactions_query"
                else ledger_read_tool_output_schema(name)
            ),
            validate_output=(
                validate_ledger_transaction_query_result
                if name == "ledger_transactions_query"
                else lambda payload: validate_ledger_read_tool_result(name, payload)
            ),
            never_persist=True,
            model_view="evidence_only",
            model_projector=model_projectors.get(name),
        ),
        display=ToolDisplaySpec(
            user_facing_name=_tool_display_name(name),
            group="ledger",
            capability_kind="read",
            collapse_kind="read",
            search_hint=description,
            result_kind="text",
            activity_description=_activity_description,
            tool_use_summary=_activity_description,
            result_summary=_result_summary,
        ),
        evidence=_evidence_spec_for_tool(name),
        catalog=ToolCatalogSpec(
            namespace="ledger",
            contract_version=(
                "3" if name == "ledger_credit_card_payment_options_read" else "1"
            ),
            permission_class="read",
        ),
    )


def _ask_user_question_tool_def(
    tool_schema: dict[str, Any],
    *,
    handler: ToolHandler,
) -> ToolDef:
    name = str(tool_schema["name"])
    description = str(tool_schema.get("description") or "")

    def _activity_description(_context: dict[str, Any]) -> str:
        return "Waiting for your selection"

    def _result_summary(context: dict[str, Any]) -> str:
        output = context.get("output")
        if isinstance(output, dict) and isinstance(output.get("summary"), str):
            text = output["summary"].strip()
            if text:
                return text
        return "User answered the clarification prompt"

    def _error_summary(_context: dict[str, Any]) -> str:
        return "Double checking question"

    return ToolDef(
        name=name,
        input_schema=dict(tool_schema.get("parameters") or {}),
        handler=handler,
        description_builder=description,
        semantics=ToolSemanticsSpec(
            requires_user_interaction=True,
        ),
        permissions=ToolPermissionSpec(),
        results=ToolResultSpec(never_persist=True),
        display=ToolDisplaySpec(
            user_facing_name="Clarification",
            group="chat",
            capability_kind="action",
            interaction_kind="question",
            result_surface="interaction",
            search_hint=description,
            result_kind="table",
            activity_description=_activity_description,
            tool_use_summary=_activity_description,
            result_summary=_result_summary,
            error_summary=_error_summary,
        ),
        evidence=_evidence_spec_for_tool(name),
    )


def _remember_tool_def(
    *,
    handler: ToolHandler,
) -> ToolDef:
    """Build the ``remember`` ToolDef — kept inline so the description and
    semantics live next to the other custom-tool builders.

    The tool is catalogued as ``direct`` so the LLM can decide to curate a
    memory in any turn (it does not depend on prior context retrieval),
    and ``is_read_only=False`` because each call writes a new row into
    ``rag_memory_curated``.
    """
    description = render_remember_tool_description()

    def _activity_description(_context: dict[str, Any]) -> str:
        return "Updating Memory"

    def _result_summary(context: dict[str, Any]) -> str:
        output = context.get("output")
        if isinstance(output, dict):
            title = output.get("title")
            if output.get("ok") and isinstance(title, str) and title.strip():
                return f"Saved {title.strip()}"
            if output.get("ok") and isinstance(output.get("message"), str):
                return output["message"]
            if not output.get("ok") and isinstance(output.get("message"), str):
                return f"Memory not saved — {output['message']}"
        return "Updating Memory"

    return ToolDef(
        name=REMEMBER_TOOL_NAME,
        input_schema=dict(REMEMBER_TOOL_SCHEMA),
        handler=handler,
        description_builder=description,
        semantics=ToolSemanticsSpec(
            requires_user_interaction=False,
        ),
        permissions=ToolPermissionSpec(),
        results=ToolResultSpec(
            persist_above_chars=None,
            never_persist=False,
        ),
        display=ToolDisplaySpec(
            user_facing_name="Remember",
            group="memory",
            capability_kind="action",
            search_hint=description[:240],
            result_kind="text",
            activity_description=_activity_description,
            tool_use_summary=_activity_description,
            result_summary=_result_summary,
        ),
        evidence=_evidence_spec_for_tool(REMEMBER_TOOL_NAME),
        catalog=ToolCatalogSpec(
            namespace="memory",
            contract_version="2",
            permission_class="write",
            resource_claims=_write_claim("curated_memory", "memory_type"),
        ),
    )


def _proposal_tool_def(
    tool_schema: dict[str, Any],
    *,
    handler: ToolHandler,
) -> ToolDef:
    name = str(tool_schema["name"])
    description = str(tool_schema.get("description") or "")
    return ToolDef(
        name=name,
        input_schema=dict(tool_schema.get("parameters") or {}),
        handler=handler,
        description_builder=description,
        semantics=ToolSemanticsSpec(
            requires_user_interaction=False,
        ),
        permissions=ToolPermissionSpec(check_permissions=lambda _ctx: "allow"),
        results=ToolResultSpec(
            output_schema=grouped_proposal_tool_output_schema(),
            validate_output=validate_grouped_proposal_tool_result,
            never_persist=True,
            model_view="interaction_ref",
        ),
        display=ToolDisplaySpec(
            user_facing_name=_tool_display_name(name),
            group="proposal",
            capability_kind="action",
            interaction_kind="proposal",
            result_surface="answer_body",
            search_hint=description,
            result_kind="approval",
        ),
        catalog=ToolCatalogSpec(
            namespace="ledger",
            contract_version={
                "propose_credit_card_payment": "3",
                "propose_goal_definition_change": "2",
                "propose_goal_lifecycle_transition": "2",
                "propose_goal_funding_binding_change": "2",
                "propose_goal_funds_transfer": "2",
                "propose_goal_archive": "2",
                "propose_installment": "2",
                "propose_subscription_change": "5",
                "propose_transaction": "2",
                "propose_transactions": "2",
            }.get(name, "1"),
            permission_class="write",
            open_input_schema_paths=(
                ("$.properties.conversion_context",)
                if name == "propose_installment"
                else ()
            ),
            resource_claims=_write_claim(
                "ledger",
                "ledger_id",
                "account_id",
                "proposal_group_id",
            ),
        ),
    )


def _proposal_lookup_tool_def(
    tool_schema: dict[str, Any],
    *,
    handler: ToolHandler,
    capability_kind: ToolCapabilityKind,
) -> ToolDef:
    """Build a read/search tool co-located with the ledger proposal handlers."""

    name = str(tool_schema["name"])
    description = str(tool_schema.get("description") or "")
    return ToolDef(
        name=name,
        input_schema=dict(tool_schema.get("parameters") or {}),
        handler=handler,
        description_builder=description,
        semantics=ToolSemanticsSpec(
        ),
        permissions=ToolPermissionSpec(
            check_permissions=lambda _ctx: PermissionDecision.allow(),
        ),
        results=ToolResultSpec(
            never_persist=True,
            model_view="evidence_only" if name == "budget_get_plan" else "full",
        ),
        display=ToolDisplaySpec(
            user_facing_name=_tool_display_name(name),
            group="proposal_lookup",
            capability_kind=capability_kind,
            collapse_kind="read" if capability_kind == "read" else "search",
            search_hint=description,
            result_kind="text",
        ),
        evidence=_evidence_spec_for_tool(name),
    )


def _tool_search_def(
    *,
    handler: ToolHandler,
) -> ToolDef:
    return ToolDef(
        name="tool_search",
        input_schema={
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "BM25 query over capability names, aliases, descriptions, namespaces, and parameter names.",
                },
                "namespace": {
                    "type": "string",
                    "description": "Optional exact namespace filter.",
                },
                "exact": {
                    "type": "string",
                    "description": "Optional exact tool_ref, canonical name, or alias lookup.",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 20,
                    "default": 5,
                    "description": "Maximum number of capability matches to return.",
                },
                "offset": {
                    "type": "integer",
                    "minimum": 0,
                    "default": 0,
                    "description": "Catalog browse/search pagination offset.",
                },
            },
            "additionalProperties": False,
        },
        handler=handler,
        description_builder=(
            "Search the versioned capability catalog. Every returned result is immediately callable with use_tool and includes its complete input schema."
        ),
        results=ToolResultSpec(
            persist_above_chars=None,
            never_persist=True,
        ),
        display=ToolDisplaySpec(
            user_facing_name="Tool Search",
            group="runtime",
            capability_kind="search",
            collapse_kind="search",
        ),
    )


def _use_tool_def() -> ToolDef:
    return ToolDef(
        name="use_tool",
        input_schema={
            "type": "object",
            "properties": {
                "tool_ref": {
                    "type": "string",
                    "description": (
                        "Exact versioned tool_ref returned by tool_search "
                        "(must include @version, e.g. quant_simulate_spending@1). "
                        "Do not pass a bare logical tool name."
                    ),
                },
                "arguments": {
                    "type": "object",
                    "additionalProperties": True,
                    "description": (
                        "A nested JSON object conforming exactly to the searched "
                        "capability input_schema. Never JSON-encode this object as a string."
                    ),
                },
            },
            "required": ["tool_ref", "arguments"],
            "additionalProperties": False,
        },
        # Invocation resolution consumes this protocol before scheduling. It is
        # intentionally not a handler and therefore cannot create a nested
        # lifecycle or duplicate post-processing.
        handler=None,
        description_builder=(
            "Call a searchable capability previously returned by tool_search. "
            "Pass its exact tool_ref and schema-valid arguments as a nested object, "
            "never as a JSON string."
        ),
        catalog=ToolCatalogSpec(
            namespace="runtime",
            exposure="direct",
            permission_class="dynamic",
            open_input_schema_paths=("$.properties.arguments",),
        ),
        display=ToolDisplaySpec(
            user_facing_name="Use capability",
            group="runtime",
            capability_kind="command",
            transparent_wrapper=True,
        ),
    )


async def _tool_result_fetch_unavailable(
    arguments: dict[str, Any],
) -> dict[str, Any]:
    return {
        "error": True,
        "summary": (
            "Tool result fetch is only available inside a live runtime session."
        ),
        "arguments": arguments,
    }


def _tool_result_fetch_def() -> ToolDef:
    return ToolDef(
        name="tool_result_fetch",
        input_schema={
            "type": "object",
            "properties": {
                "reference_id": {
                    "type": "string",
                    "pattern": "^tr_[A-Za-z0-9_-]+$",
                    "description": (
                        "Reference id from a prior tool_result_reference payload. "
                        "It always starts with tr_. Never pass a vN evidence ref; "
                        "paginate a source tool with its cursor instead."
                    ),
                },
                "view": {
                    "type": "string",
                    "enum": ["preview", "full", "path"],
                    "default": "preview",
                    "description": "Return the preview, full value, or persisted file path.",
                },
                "select_path": {
                    "type": "string",
                    "description": (
                        "Optional dotted path selector for narrowing a nested object "
                        "inside the full payload. For arrays, use a known zero-based "
                        "integer index only; if the index is uncertain, fetch preview "
                        "or full instead of guessing a path. If a selected path returns "
                        "path_unavailable, use the reported valid range or available keys "
                        "instead of retrying adjacent indexes."
                    ),
                },
            },
            "required": ["reference_id"],
            "additionalProperties": False,
        },
        handler=_tool_result_fetch_unavailable,
        description_builder="Fetch a persisted tool result reference.",
        results=ToolResultSpec(
            persist_above_chars=None,
            never_persist=True,
            fetch_tool_name=None,
        ),
        display=ToolDisplaySpec(
            user_facing_name="Tool Result Fetch",
            group="runtime",
            capability_kind="read",
            result_kind="artifact_ref",
        ),
    )


def _native_tool_defs() -> tuple[ToolDef, ...]:
    return (
        ToolDef(
            name="code_interpreter",
            input_schema={},
            handler=NativeToolAdapter(name="code_interpreter"),
            description_builder="Run sandboxed code for analysis tasks.",
            catalog=ToolCatalogSpec(
                namespace="provider",
                permission_class="write",
            ),
            display=ToolDisplaySpec(
                user_facing_name="Code Interpreter",
                group="native",
                capability_kind="command",
            ),
        ),
    )
