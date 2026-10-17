"""Tool JSON schemas (Responses API) and ``ToolDef`` builders.

Schema literals plus the per-shape ``*_tool_def`` constructors. Depends only on
``evidence`` (for evidence specs / display names); never imports handlers or registry.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from vestry.agents.quant.models import (
    DEFAULT_DEEP_SCAN_WINDOW,
    VALID_DEEP_SCAN_WINDOWS,
)
from vestry.application.services.bookkeeping_defaults_contract import (
    bookkeeping_defaults_materialized_output_schema,
    bookkeeping_defaults_output_schema,
    validate_bookkeeping_defaults_materialized_result,
    validate_bookkeeping_defaults_result,
)
from vestry.application.services.budget_history import (
    budget_history_materialized_output_schema,
    budget_history_output_schema,
    validate_budget_history_materialized_result,
    validate_budget_history_result,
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
    goal_tool_materialized_output_schema,
    goal_tool_output_schema,
    validate_goal_materialized_tool_result,
    validate_goal_tool_result,
)
from vestry.application.services.ledger_read_contract import (
    ledger_read_tool_materialized_output_schema,
    ledger_read_tool_output_schema,
    validate_ledger_read_materialized_tool_result,
    validate_ledger_read_tool_result,
)
from vestry.application.services.ledger_transaction_query_contract import (
    ledger_transaction_query_materialized_output_schema,
    ledger_transaction_query_output_schema,
    validate_ledger_transaction_query_materialized_result,
    validate_ledger_transaction_query_result,
)
from vestry.application.services.proposal_models import (
    grouped_proposal_tool_output_schema,
    validate_grouped_proposal_tool_result,
)
from vestry.application.services.quant_tool_contract import (
    NORMALIZED_QUANT_TOOL_NAMES,
    quant_tool_materialized_output_schema,
    quant_tool_output_schema,
    validate_quant_materialized_tool_result,
    validate_quant_tool_result,
)
from vestry.market.contracts import (
    NORMALIZED_MARKET_TOOL_NAMES,
    market_tool_materialized_output_schema,
    market_tool_output_schema,
    validate_market_materialized_tool_result,
    validate_market_tool_result,
)
from vestry.orchestrator.ask_user_question import ASK_USER_QUESTION_TOOL_NAME
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolCapabilityKind,
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolPermissionSpec,
    ToolResultSpec,
    ToolRuntimeSpec,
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
    project_budget_execution_for_model,
    project_budget_plan_for_model,
    project_card_statement_for_model,
    project_categories_read_for_model,
    project_credit_card_payment_options_for_model,
    project_goal_result_for_model,
    project_installments_for_model,
    project_macro_indicators_for_model,
    project_merchant_spending_summary_for_model,
    project_subscriptions_for_model,
    project_transactions_query_for_model,
    project_upcoming_payments_for_model,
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
        "bookkeeping, budget goals/tiers, goals, installment fields, "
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
                "description": "Skill id from the runtime discovery list.",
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
            "budget_history_read plus analysis_exec for historical fit. "
            "Allocations are amounts for the selected calendar month. Repeating "
            "this allocation in future months is a scenario, not a saved plan."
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
            "as-of date. Returns authored budget, current spend, remaining amount, "
            "utilization, calendar day counts, straight-line daily allowances, and a "
            "complete category/tag cross-section. Overspent, near-exhausted and top-spend "
            "scopes also include allocation share and current overspend detail. It does "
            "not publish forecasts, ETA, historical fit, percentiles, risk, volatility, "
            "or reserve estimates; read budget_history_read and calculate those with "
            "analysis_exec. This tool never mutates the plan."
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
    _function_tool(
        name="budget_history_read",
        description=(
            "Read frozen complete-month category spending history for sandbox analysis. "
            "Returns canonical monthly amounts and scopes only; calculate percentiles, "
            "volatility, reserves, and scenarios with analysis_exec."
        ),
        parameters={
            "type": "object",
            "properties": {
                "months": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 36,
                    "default": 12,
                    "description": "Recent complete calendar months, excluding the current partial month.",
                },
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": "Required user-local YYYY-MM-DD analysis cut-off.",
                },
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
]


_LEDGER_READ_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="ledger_categories_read",
        description="Read the complete, fresh category tree with stable IDs, parent IDs, paths, income/expense types and archive state. No truncation. Use IDs from this read before proposing category changes; archived categories cannot receive new transactions.",
        parameters={
            "type": "object",
            "properties": {"include_archived": {"type": "boolean", "default": False}},
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="ledger_transactions_query",
        description=(
            "Search ledger transactions by date, description, account, category, tags, "
            "currency or amount. Omit limit or pass null to read every match in one call; "
            "a positive limit explicitly requests pagination without a maximum. "
            "Summaries are the default; include_items=true adds records. period_totals/date_totals "
            "describe the returned set, with completeness explicitly reported. next_cursor "
            "continues the same query when more records are needed. Amount filters "
            "and amount sorting use one original currency. include_reporting_amount "
            "adds transaction-date FX values in the ledger reporting currency. "
            "exclude_from_ei=false selects records included in income/expense reports; "
            "exclude_from_budget=false selects records included in budgets. Omitted "
            "exclusion filters include all records. Subscription links, installment "
            "identity and exclusion flags remain attached to each record."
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
                        "Description matching: normalized equality, substring, or "
                        "fuzzy similarity."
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
                "exclude_from_ei": {
                    "type": "boolean",
                    "description": (
                        "Exact transaction exclusion flag filter: false selects records "
                        "included in income/expense totals; true selects excluded "
                        "records only. Omit to include both. Use false to reconcile Quant."
                    ),
                },
                "exclude_from_budget": {
                    "type": "boolean",
                    "description": (
                        "Exact transaction exclusion flag filter: false selects records "
                        "included in budget totals; true selects excluded records only. "
                        "Omit to include both."
                    ),
                },
                "currencies_any": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "pattern": "^[A-Za-z]{3}$",
                    },
                    "uniqueItems": True,
                    "description": (
                        "Match any listed transaction currency. Omit for all currencies; "
                        "currencies_exclude then removes listed currencies."
                    ),
                },
                "currencies_exclude": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "pattern": "^[A-Za-z]{3}$",
                    },
                    "uniqueItems": True,
                    "description": (
                        "Exclude these original transaction currencies. To read all "
                        'non-HKD records, set ["HKD"] and omit currencies_any; '
                        "do not enumerate other currencies."
                    ),
                },
                "include_reporting_amount": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include transaction-date valuation in the ledger reporting currency.",
                },
                "include_items": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include transaction rows in the model result. False returns summaries and pagination; source rows remain available to calculations.",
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
                    "type": ["integer", "null"],
                    "minimum": 1,
                    "default": None,
                    "description": "Omit or null returns all matches. A positive value requests a page of that size; there is no maximum.",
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
            "server. Returns raw merchant totals, counts, observed charge range, date "
            "range, and spend ordering separately per currency. Use these canonical "
            "aggregates as analysis_exec inputs for any threshold, prioritization, or "
            "spending-cut analysis. Do not issue one ledger_transactions_query call per "
            "merchant or add rows in model reasoning. Cross-currency amounts are never "
            "combined."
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
            "Read-only account inventory, current balances and statement payment status. "
            "Credit-card current_balance includes unposted installment commitments; "
            "statement_lookup resolves individual bills and payment choices. "
            "liquidity_class is the stored asset "
            "classification; unclassified does not establish accessible cash. A goal "
            "binding does not by itself restrict the whole account balance. "
            "For obligations due within a date window, use ledger_upcoming_payments_read "
            "with horizon_days and source_types."
        ),
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
    ),
    _function_tool(
        name="ledger_installments_read",
        description=(
            "Read all installment contracts and their persisted schedule progress; "
            "active_only defaults to false. Includes completed, cancelled and "
            "needs-repair plans, remaining principal, fees, amount and period count. "
            "progress_basis identifies posted entries or reported history. "
            "schedule_status describes this schedule, not cash "
            "settlement. A completed card installment schedule does not prove "
            "that its card bills have been paid. next_scheduled_date is the account "
            "charge date, not the card repayment date. "
            "Concurrent remaining installment counts are not elapsed months. "
            "Fee/principal ratios cover each plan's own tenor, not comparable "
            "annual borrowing costs. Early-settlement terms are not in this read. "
            "For card-funded plans: remaining_schedule_amount is unposted debt. "
            "It is already included in the total account balance. It is excluded "
            "from finalized statement remaining due. Adding it to that statement "
            "forms debt across different due dates, not duplicate debt and not "
            "cash due now. Adding it again to the total account balance doubles it. "
            "Inventory totals need no upcoming-payment window. The saved result "
            "contains each full schedule and recorded progress amounts/periods "
            "for historical reconciliation and custom calculations."
        ),
        parameters={
            "type": "object",
            "properties": {"active_only": {"type": "boolean", "default": False}},
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="ledger_subscriptions_read",
        description=(
            "Read subscription records, recurring charges with their cadence and "
            "evidence refs, and possible duplicate groups. active and auto_post "
            "control the Vestry schedule only; pausing it does not cancel a "
            "merchant contract or stop the merchant charging. Planned charges "
            "are not proof of cancellation terms or future annual offers. "
            "For renewal dates use ledger_upcoming_payments_read."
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
            "Read credit-card statements available to Chat as of today. "
            "User-handled (manually closed) statements and fully excluded open-cycle plans are omitted before evidence generation. Includes cash_paid_amount, settlement paid_amount, "
            "remaining_due, cycle boundaries, reminder state and per-statement carry_forward_disabled. "
            "All amounts come from the canonical statement projection. An open cycle is a forecast. "
            "is_current identifies the latest issued statement; payment_eligible is true only for "
            "that current issued, unpaid, assistant-visible bill. Older bills and the next open "
            "cycle remain readable, but are not payment entries. Passing a due date alone does "
            "not advance the current statement. spending_progress contains canonical daily "
            "charges, cash payments by posting date, statement balances and a current-rate "
            "projection. Daily balances can be null before ledger coverage; projected spending "
            "is not a finalized bill or amount due. Payment window spans closing to due date. "
            "The saved result retains full daily series; the model view summarizes them. "
            "is_confirmed=false means ledger-derived, not a bank-confirmed bill. "
            "Closing-day activity belongs to the cycle ending that day; the following cycle "
            "starts after that boundary. Do not sum overlapping carried balances. "
            "Disabling carry forward resets later derived statements and their daily balances; "
            "it preserves the source bill, bank-confirmed amounts and account debt. "
            "Repayment of excluded debt cannot also settle a new bill. Restore recomputes the carry; "
            "Manual close acknowledges a statement as handled; reopen makes it available to Chat again. Full closed history is available in the account page. Use propose_credit_card_statement_control for explicit user-requested controls."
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
            "Select a recorded statement and asset funding account for "
            "propose_credit_card_payment. Omit account_id for all cards. "
            "These are payment choices, not additive cash obligations. Only the current issued "
            "statement with positive remaining due is payable. Historical bills and the next "
            "open cycle are read-only here. User-handled and paid current bills are omitted; "
            "never fall back to an older bill. The due date passing alone does not select a new bill. "
            "remaining_due deducts applied payments but does not remove carry "
            "overlap between statements. For payment-window totals, use "
            "ledger_upcoming_payments_read, which removes that overlap. "
            "paid_amount includes credits and balance corrections; "
            "cash_paid_amount is post-closing cash paid in card currency and "
            "is the amount that counts toward minimum_payment_due. "
            "is_confirmed distinguishes issuer confirmation from derived ledger "
            "bills."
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
                    "description": "Optional card account id; omit for all cards.",
                },
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="ledger_upcoming_payments_read",
        description=(
            "Read-only query over canonical upcoming obligations projected from "
            "installments, subscriptions, and actionable finalized credit-card "
            "statements. Each source has dated occurrences; unchanged plan details "
            "appear once. Installment detail includes category and budget/income "
            "exclusion flags. It preserves each "
            "source and occurrence identity, and returns attributable totals by source "
            "type and currency for the returned known obligations. When availability "
            "is partial, totals exclude the listed missing sources; they are not the "
            "complete liability. A zero count with missing sources means no known rows, "
            "not confirmation that nothing is due. The date for installments and "
            "subscriptions is their scheduled account charge; when account_type "
            "is credit_card, it is a debt addition on the charge date. "
            "projected_statement_date and projected_payment_due_date use the "
            "card's billing calendar, assuming that charge posts on schedule. "
            "cash_payments and "
            "scheduled_debt_charges are separate event types, not one cash-flow total. "
            "Open-cycle forecasts, settled statements, and statements "
            "explicitly reminder-suppressed by manual close "
            "are excluded. Never infer an overdue recommendation for an excluded "
            "statement. Query horizon_days for the requested payment window (up to a year), "
            "including cash coverage and repayment planning. Defaults to overdue plus "
            "the next 7 days. Filter source_types to the obligations requested; subscriptions "
            "are separate from credit-card and installment debt."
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
                        "Select the obligation sources requested. Card and installment "
                        "debt uses ['card_statement','installment']; include subscription "
                        "for subscription or all-obligation questions."
                    ),
                },
            },
            "required": ["as_of", "source_types"],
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
            "Read the financial health scan that produces zero-income coverage and "
            "net-burn runway, using the prior complete calendar months (default six), "
            "excluding the current month. Includes balance sheet, burn rate, "
            "savings rate, and expense/income patterning. "
            "Derives cash-flow behavior from recorded activity—not a substitute for "
            "custom scenario analysis. Use analysis_exec with evidence-backed inputs "
            "for temporary projections, stress cases, and comparisons."
        ),
        parameters={
            "type": "object",
            "properties": {
                "cash_flow_months": {
                    "type": "string",
                    "enum": [str(window) for window in VALID_DEEP_SCAN_WINDOWS],
                    "default": str(DEFAULT_DEEP_SCAN_WINDOW),
                    "description": "Number of prior complete calendar months; the current month is excluded.",
                },
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": (
                        "Data cutoff date, YYYY-MM-DD, requested by the user. "
                        "This is not the execution date. Use the current local date "
                        "only if the request has no explicit cutoff."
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
            "Canonical point-in-time ledger balances in reporting currency: net worth, "
            "assets, liabilities, ledger-classified liquid assets and classified cash. "
            "Ledger liquidity includes unclassified accounts; it does not establish "
            "withdrawable funds. One observation cannot establish growth."
        ),
        parameters={
            "type": "object",
            "properties": {
                "include_breakdown": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "Include account IDs, balances and explicit financial classes. "
                        "Do not infer liquidity from names or types."
                    ),
                },
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": (
                        "Data cutoff date, YYYY-MM-DD, requested by the user. "
                        "This is not the execution date. Use the current local date "
                        "only if the request has no explicit cutoff."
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
            "Read spending totals, category breakdowns and comparisons. For a "
            "category comparison, use compare_to in one call instead of separately "
            "reading both periods and reconstructing the category join. With compare_to and "
            "group_by=category, returns ranked category amounts, rates, and period shares "
            "for equal-length windows. For a single month starting on day 1, "
            "compare_to=calendar_month returns the prior aligned calendar period, "
            "a trailing aligned monthly average, and both changes for each category. "
            "Use group_by day/week/month for spend trends; "
            "category for ranking. "
            "Do not use this for merchant/item-specific transaction questions like "
            "'麦当劳呢', 'how many times did I eat pizza', or 'list recent expenses'; "
            "use ledger_transactions_query with text_query instead."
        ),
        parameters={
            "type": "object",
            "properties": {
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": (
                        "Data cutoff date, YYYY-MM-DD, requested by the user. "
                        "This is not the execution date. Use the current local date "
                        "only if the request has no explicit cutoff."
                    ),
                },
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
                        "calendar_month for a window starting on day 1 and ending "
                        "in that same month, compared with aligned prior months. "
                        "calendar_month does not accept multi-month or year-to-date windows. "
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
                "min_amount": {
                    "type": "number",
                    "description": (
                        "Inclusive minimum per posted flow after conversion to the "
                        "ledger reporting currency, before grouping. Applies to both "
                        "current and comparison periods. Omit for no lower bound."
                    ),
                },
                "max_amount": {
                    "type": "number",
                    "description": (
                        "Inclusive maximum per posted flow in the ledger reporting "
                        "currency, before grouping. Applies to both current and "
                        "comparison periods. Omit for no upper bound."
                    ),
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
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_get_income",
        description=(
            "Income aggregation from the ledger by source/category for a chosen window, "
            "with ranked top contributors. Same period tokens as quant_get_expenses. "
            "For monthly income, expense and net totals together, use quant_get_cashflow."
        ),
        parameters={
            "type": "object",
            "properties": {
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": (
                        "Data cutoff date, YYYY-MM-DD, requested by the user. "
                        "This is not the execution date. Use the current local date "
                        "only if the request has no explicit cutoff."
                    ),
                },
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
                "min_amount": {
                    "type": "number",
                    "description": (
                        "Inclusive minimum per posted flow after conversion to the "
                        "ledger reporting currency, before grouping. Applies to both "
                        "current and comparison periods. Omit for no lower bound."
                    ),
                },
                "max_amount": {
                    "type": "number",
                    "description": (
                        "Inclusive maximum per posted flow in the ledger reporting "
                        "currency, before grouping. Applies to both current and "
                        "comparison periods. Omit for no upper bound."
                    ),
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
                    "minimum": 0,
                    "maximum": 50,
                    "default": 10,
                    "description": (
                        "Maximum ranked income sources. Use 0 for all sources. "
                        "Ignored for pure time-series group_by."
                    ),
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
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_get_cashflow",
        description=(
            "Read monthly income, expense and net cash flow together in one call, "
            "including each month's evidence and the window totals. Use this for "
            "month-by-month comparisons instead of separate income/expense reads. "
            "Also returns the user's confirmed onboarding monthly income, spending "
            "and surplus estimates, separately from recorded transactions. "
            "Select mode=complete_months to match the DeepScan window; trailing_months "
            "includes the current month through as_of. "
            "For an exact interval, supply start_date and end_date together; "
            "these replace mode/months and preserve partial first and last months. "
            "Use income/expense breakdown tools only when source/category detail is needed."
        ),
        parameters={
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["trailing_months", "complete_months"],
                    "default": "trailing_months",
                    "description": "Trailing includes the current month; complete excludes it.",
                },
                "months": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 36,
                    "default": 6,
                    "description": "Number of recent calendar months to include (most recent first in series).",
                },
                "start_date": {
                    "type": "string",
                    "format": "date",
                    "description": "Inclusive interval start, YYYY-MM-DD. Supply with end_date.",
                },
                "end_date": {
                    "type": "string",
                    "format": "date",
                    "description": "Inclusive interval end, YYYY-MM-DD, no later than as_of.",
                },
                "as_of": {
                    "type": "string",
                    "format": "date",
                    "description": (
                        "Data cutoff date, YYYY-MM-DD, requested by the user. "
                        "This is not the execution date. Use the current local date "
                        "only if the request has no explicit cutoff."
                    ),
                },
            },
            "required": ["as_of"],
            "additionalProperties": False,
        },
    ),
    _function_tool(
        name="quant_account_snapshot",
        description=(
            "Single-account balance, metadata and statement payment status. "
            "Credit-card current_balance includes unposted installment commitments. "
            "Individual bills are read through ledger_card_statement_read. Returns account "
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
]


_MARKET_TOOLS: list[dict[str, Any]] = [
    _function_tool(
        name="market_quote_history",
        description=(
            "Canonical market-price read for a latest quote, recent price trend, or "
            "both. Fetches one or more tickers once and returns "
            "citable quote and period-summary evidence plus chart series. Use one widest "
            "requested period; do not also call market_macro_indicators unless the user "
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
        name="market_fx_rates",
        description=(
            "Retrieve the latest provider observation for one explicit currency pair. "
            "rate is quote_currency units per one base_currency unit. Includes the "
            "quote date and retrieval time; it is not a historical settlement rate. "
            "An unsuccessful attempt does not establish continuing provider downtime."
        ),
        parameters={
            "type": "object",
            "properties": {
                "base_currency": {
                    "type": "string",
                    "pattern": "^[A-Za-z]{3}$",
                    "description": "Currency to convert from (one unit).",
                },
                "quote_currency": {
                    "type": "string",
                    "pattern": "^[A-Za-z]{3}$",
                    "description": "Currency to convert to.",
                },
            },
            "required": ["base_currency", "quote_currency"],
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
]


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------


_CUSTOM_GROUP_CAPABILITY: dict[str, ToolCapabilityKind] = {
    "skills": "skill",
    "budget": "read",
    "quant": "analysis",
    "market": "analysis",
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
        "budget_history_read",
        "quant_account_snapshot",
        "goal_portfolio_read",
        "goal_definition_read",
        "goal_factor_catalog_read",
        "goal_health_series_read",
        "market_quote_history",
        "market_fx_rates",
        "market_macro_indicators",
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
        _MARKET_TOOLS,
    )
    for tool in tool_group
)


def _quant_output_validator(name: str):
    def validate(payload: Any) -> dict[str, Any]:
        return validate_quant_tool_result(name, payload)

    return validate


def _quant_materialized_output_validator(name: str):
    def validate(payload: Any) -> dict[str, Any]:
        return validate_quant_materialized_tool_result(name, payload)

    return validate


def _market_output_validator(name: str):
    def validate(payload: Any) -> dict[str, Any]:
        return validate_market_tool_result(name, payload)

    return validate


def _market_materialized_output_validator(name: str):
    def validate(payload: Any) -> dict[str, Any]:
        return validate_market_materialized_tool_result(name, payload)

    return validate


def _goal_materialized_output_validator(name: str):
    def validate(payload: Any) -> dict[str, Any]:
        return validate_goal_materialized_tool_result(name, payload)

    return validate


def _results_spec_for(name: str) -> ToolResultSpec:
    if name in _GOAL_READ_TOOL_NAMES:
        return ToolResultSpec(
            output_schema=goal_tool_output_schema(name),
            validate_output=lambda payload: validate_goal_tool_result(name, payload),
            materialized_output_schema=goal_tool_materialized_output_schema(name),
            validate_materialized_output=_goal_materialized_output_validator(name),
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
            materialized_output_schema = budget_execution_materialized_output_schema()
            validate_materialized_output = (
                validate_budget_execution_materialized_tool_output
            )
            model_projector = project_budget_execution_for_model
        elif name == "budget_history_read":
            output_schema = budget_history_output_schema()
            validate_output = validate_budget_history_result
            materialized_output_schema = budget_history_materialized_output_schema()
            validate_materialized_output = validate_budget_history_materialized_result
            model_projector = None
        elif name in NORMALIZED_MARKET_TOOL_NAMES:
            output_schema = market_tool_output_schema(name)
            validate_output = _market_output_validator(name)
            materialized_output_schema = market_tool_materialized_output_schema(name)
            validate_materialized_output = _market_materialized_output_validator(name)
            model_projector = (
                project_macro_indicators_for_model
                if name == "market_macro_indicators"
                else None
            )
        elif name in NORMALIZED_QUANT_TOOL_NAMES:
            output_schema = quant_tool_output_schema(name)
            validate_output = _quant_output_validator(name)
            materialized_output_schema = quant_tool_materialized_output_schema(name)
            validate_materialized_output = _quant_materialized_output_validator(name)
            model_projector = {
                "quant_account_snapshot": project_account_snapshot_for_model,
            }.get(name)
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
            fetch_tool_name="tool_result_fetch",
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
                "market_fx_rates": "3",
                "market_macro_indicators": "2",
                "market_quote_history": "2",
                "goal_portfolio_read": "4",
                "goal_definition_read": "4",
                "goal_health_series_read": "4",
                "quant_get_balance": "6",
                "quant_get_cashflow": "8",
                "quant_get_expenses": "9",
                "quant_get_income": "8",
                "quant_deep_scan": "10",
                "quant_account_snapshot": "4",
                "budget_get_plan": "8",
                "budget_analyze_execution": "4",
            }.get(name, "2" if group in {"budget", "quant"} else "1"),
            open_input_schema_paths=(),
        ),
        display=ToolDisplaySpec(
            user_facing_name=_tool_display_name(name),
            group=group,
            capability_kind=capability_kind,
            result_surface="work",
            search_hint=description,
            result_kind="text",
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
        semantics=ToolSemanticsSpec(),
        permissions=ToolPermissionSpec(
            check_permissions=lambda _ctx: PermissionDecision.allow(),
        ),
        results=ToolResultSpec(
            output_schema=bookkeeping_defaults_output_schema(),
            validate_output=validate_bookkeeping_defaults_result,
            materialized_output_schema=(
                bookkeeping_defaults_materialized_output_schema()
            ),
            validate_materialized_output=(
                validate_bookkeeping_defaults_materialized_result
            ),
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
            contract_version="3",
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
                if returned_count < matched_count:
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
        "ledger_categories_read": project_categories_read_for_model,
        "ledger_accounts_read": project_accounts_read_for_model,
        "ledger_merchant_spending_summary": (
            project_merchant_spending_summary_for_model
        ),
        "ledger_subscriptions_read": project_subscriptions_for_model,
        "ledger_installments_read": project_installments_for_model,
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
        semantics=ToolSemanticsSpec(),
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
            materialized_output_schema=(
                ledger_transaction_query_materialized_output_schema()
                if name == "ledger_transactions_query"
                else ledger_read_tool_materialized_output_schema(name)
            ),
            validate_materialized_output=(
                validate_ledger_transaction_query_materialized_result
                if name == "ledger_transactions_query"
                else lambda payload: validate_ledger_read_materialized_tool_result(
                    name,
                    payload,
                )
            ),
            never_persist=True,
            model_view="full" if name == "ledger_categories_read" else "evidence_only",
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
                "10"
                if name == "ledger_transactions_query"
                else "7"
                if name == "ledger_upcoming_payments_read"
                else "7"
                if name == "ledger_credit_card_payment_options_read"
                else "5"
                if name == "ledger_installments_read"
                else "8"
                if name == "ledger_card_statement_read"
                else "5"
                if name == "ledger_accounts_read"
                else "4"
                if name == "ledger_subscriptions_read"
                else "2"
                if name
                in {
                    "ledger_merchant_spending_summary",
                    "ledger_subscriptions_read",
                    "ledger_accounts_read",
                }
                else "1"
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
        return "Question could not be shown"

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
        runtime=ToolRuntimeSpec(execution_mode=ExecutionMode.EXTERNAL_WRITE),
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
                "propose_account_change": "4",
                "propose_category_change": "4",
                "propose_credit_card_payment": "6",
                "propose_credit_card_statement_control": "3",
                "propose_goal_definition_change": "3",
                "propose_goal_lifecycle_transition": "3",
                "propose_goal_funding_binding_change": "4",
                "propose_goal_funds_transfer": "3",
                "propose_goal_archive": "3",
                "propose_installment": "6",
                "propose_subscription_change": "7",
                "propose_transaction": "5",
                "propose_transactions": "7",
            }.get(name, "2"),
            permission_class="write",
            open_input_schema_paths=(),
            resource_claims=_write_claim(
                "ledger",
                "ledger_id",
                "account_id",
                "proposal_group_id",
            ),
        ),
        evidence=_evidence_spec_for_tool(name),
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
        semantics=ToolSemanticsSpec(),
        permissions=ToolPermissionSpec(
            check_permissions=lambda _ctx: PermissionDecision.allow(),
        ),
        results=ToolResultSpec(
            output_schema=(
                ledger_read_tool_output_schema(name)
                if name == "subscription_search"
                else None
            ),
            validate_output=(
                lambda payload: validate_ledger_read_tool_result(name, payload)
            )
            if name == "subscription_search"
            else None,
            materialized_output_schema=(
                ledger_read_tool_materialized_output_schema(name)
                if name == "subscription_search"
                else None
            ),
            validate_materialized_output=(
                lambda payload: validate_ledger_read_materialized_tool_result(
                    name, payload
                )
            )
            if name == "subscription_search"
            else None,
            never_persist=True,
            model_view=(
                "evidence_only"
                if name in {"budget_get_plan", "subscription_search"}
                else "full"
            ),
            model_projector=(
                project_subscriptions_for_model
                if name == "subscription_search"
                else None
            ),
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
        catalog=ToolCatalogSpec(
            contract_version="3" if name == "subscription_search" else "1"
        ),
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
                        "(must include @version, e.g. budget_history_read@1). "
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
