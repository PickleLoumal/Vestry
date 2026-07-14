"""
Proposal-based ledger write tools for the unified Responses agent.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

import structlog

from vestry.application.services.bookkeeping_defaults import BookkeepingDefaultsService
from vestry.application.services.installment_policy import validate_installment_tenor
from vestry.application.services.installments import (
    InstallmentSettlementCommand,
    InstallmentSettlementService,
    advance_due_date,
)
from vestry.application.services.proposal_models import grouped_tool_result
from vestry.application.services.proposals import (
    ProposalRevisionContent,
    ProposalService,
)
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.application.services.subscription_icons import resolve_subscription_icon
from vestry.application.services.transaction_write import TransactionWriteService
from vestry.config import settings
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, CategoryModel, PiggyBankModel
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.piggy_bank import LedgerPiggyBankRepository
from vestry.ledger.repositories.proposal_store import PostgresProposalStore
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.tag_query import (
    extract_business_tag_from_stored,
    normalize_transaction_tags_for_write,
)
from vestry.presentation.schemas.goals import (
    GoalCreateRequest,
    GoalResponse,
    GoalUpdateRequest,
)

logger = structlog.get_logger(__name__)

ProposalToolHandler = Callable[..., Awaitable[dict[str, Any]]]


@dataclass(frozen=True, slots=True)
class ProposalRuntimeContext:
    session_id: str
    actor: str


_proposal_runtime_context: ContextVar[ProposalRuntimeContext | None] = ContextVar(
    "proposal_runtime_context",
    default=None,
)


@contextmanager
def proposal_runtime_context(
    *,
    session_id: str,
    actor: str,
):
    token = _proposal_runtime_context.set(
        ProposalRuntimeContext(session_id=session_id, actor=actor)
    )
    try:
        yield
    finally:
        _proposal_runtime_context.reset(token)


def _current_runtime_context() -> ProposalRuntimeContext:
    context = _proposal_runtime_context.get()
    if context is None:
        raise ValueError("Proposal tool context is unavailable")
    return context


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


async def _assert_account_exists(account_id: str) -> None:
    try:
        account_uuid = TransactionWriteService()._coerce_uuid(account_id)
    except ValueError:
        raise ValueError(
            f"Account not found: {account_id!r} is not a known account name or id. "
            "Use subscription_search or an account lookup to obtain a valid account_id."
        ) from None
    async with session_scope() as session:
        row = await session.get(AccountModel, account_uuid)
        if row is None:
            raise ValueError("Account not found")


async def _assert_category_exists(category_id: str) -> None:
    try:
        category_uuid = TransactionWriteService()._coerce_uuid(category_id)
    except ValueError:
        raise ValueError(
            f"Category not found: {category_id!r} is not a known category name or id. "
            "Resolve the category to a valid category_id before proposing the change."
        ) from None
    async with session_scope() as session:
        row = await session.get(CategoryModel, category_uuid)
        if row is None:
            raise ValueError("Category not found")


async def _assert_piggy_bank_exists(piggy_bank_id: str) -> None:
    async with session_scope() as session:
        row = await session.get(
            PiggyBankModel, TransactionWriteService()._coerce_uuid(piggy_bank_id)
        )
        if row is None:
            raise ValueError("Piggy bank not found")


def _normalized_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.strip().casefold().split())


def _normalized_category_text(value: object) -> str:
    normalized = _normalized_text(value)
    return re.sub(r"\s*[/\uFF0F>\-]+\s*", "/", normalized)


def _is_uuid_reference(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        return TransactionWriteService()._coerce_uuid(value) is not None
    except ValueError:
        return False


def _match_account_reference(
    reference: str,
    accounts: list[dict[str, Any]],
) -> dict[str, Any] | None:
    normalized_reference = _normalized_text(reference)
    if not normalized_reference:
        return None

    exact_matches = [
        account
        for account in accounts
        if normalized_reference == _normalized_text(account.get("id"))
        or normalized_reference == _normalized_text(account.get("name"))
    ]
    if exact_matches:
        return exact_matches[0]

    fuzzy_matches = [
        account
        for account in accounts
        if normalized_reference in _normalized_text(account.get("name"))
        or _normalized_text(account.get("name")) in normalized_reference
    ]
    return fuzzy_matches[0] if len(fuzzy_matches) == 1 else None


def _match_category_reference(
    reference: str,
    categories: list[dict[str, Any]],
    *,
    transaction_type: str | None,
) -> dict[str, Any] | None:
    normalized_reference = _normalized_category_text(reference)
    if not normalized_reference:
        return None

    candidates = [
        category
        for category in categories
        if transaction_type not in {"expense", "income"}
        or str(category.get("type") or "") == transaction_type
    ]

    exact_path_matches = [
        category
        for category in candidates
        if normalized_reference == _normalized_category_text(category.get("full_path"))
    ]
    if exact_path_matches:
        return exact_path_matches[0]

    exact_name_matches = [
        category
        for category in candidates
        if normalized_reference == _normalized_text(category.get("name"))
    ]
    if len(exact_name_matches) == 1:
        return exact_name_matches[0]

    return None


def _account_display_name(account_id: str, accounts: list[dict[str, Any]]) -> str:
    aid = str(account_id).strip()
    if not aid:
        return ""
    for row in accounts:
        if str(row.get("id")) == aid:
            name = row.get("name")
            return str(name).strip() if name else aid
    return aid


def _category_display_name(category_id: str, categories: list[dict[str, Any]]) -> str:
    cid = str(category_id).strip()
    if not cid:
        return ""
    for row in categories:
        if str(row.get("id")) == cid:
            path = row.get("full_path")
            if path:
                return str(path).strip()
            name = row.get("name")
            return str(name).strip() if name else cid
    return cid


def _transaction_type_display(txn_type: str | None) -> str:
    t = (txn_type or "").strip().lower()
    if t == "expense":
        return "Expense"
    if t == "income":
        return "Income"
    if t == "transfer":
        return "Transfer"
    return t.title() if t else "—"


def _format_tags_line(tags: object) -> str:
    if not isinstance(tags, list):
        return ""
    parts = [str(x).strip() for x in tags if str(x).strip()]
    return ", ".join(parts)


def _normalize_required_installment_tags(raw_tags: object) -> list[str]:
    if isinstance(raw_tags, str):
        raw = [part.strip() for part in raw_tags.split(",") if part.strip()]
    elif isinstance(raw_tags, list):
        raw = [str(part).strip() for part in raw_tags if str(part).strip()]
    else:
        raw = []
    tags = normalize_transaction_tags_for_write(raw)
    if extract_business_tag_from_stored(tags) is None:
        raise ValueError("installment tags must include one budget tag")
    return tags


def _build_transaction_display_details(
    resolved: dict[str, Any],
    *,
    accounts: list[dict[str, Any]],
    categories: list[dict[str, Any]],
) -> dict[str, Any]:
    """Human-readable row metadata for chat proposal tables (revision.details)."""
    txn_type = str(resolved.get("type") or "").strip().lower()
    source_id = str(resolved.get("source_account_id") or "").strip()
    dest_id = str(resolved.get("destination_account_id") or "").strip()
    category_id = str(resolved.get("category_id") or "").strip()

    src_name = _account_display_name(source_id, accounts) if source_id else ""
    dst_name = _account_display_name(dest_id, accounts) if dest_id else ""

    if txn_type == "transfer":
        if source_id and dest_id:
            accounts_line = f"{src_name or source_id} → {dst_name or dest_id}"
        elif source_id:
            accounts_line = src_name or source_id
        elif dest_id:
            accounts_line = dst_name or dest_id
        else:
            accounts_line = "—"
    else:
        parts: list[str] = []
        if source_id or src_name:
            parts.append(f"From: {src_name or source_id}")
        if dest_id or dst_name:
            parts.append(f"To: {dst_name or dest_id}")
        accounts_line = " · ".join(parts) if parts else "—"

    category_line = "—"
    if category_id:
        cat = _category_display_name(category_id, categories)
        category_line = cat if cat else category_id

    tags_line = _format_tags_line(resolved.get("tags"))
    date_raw = resolved.get("date") or resolved.get("transaction_date")
    date_line = str(date_raw).strip() if date_raw else ""

    return {
        "description": str(resolved.get("description") or ""),
        "currency": str(resolved.get("currency") or "HKD"),
        "type_display": _transaction_type_display(txn_type),
        "source_account_display": src_name or source_id,
        "destination_account_display": dst_name or dest_id,
        "accounts_display": accounts_line,
        "category_display": category_line,
        "tags_display": tags_line,
        "posting_date_display": date_line,
        "original_amount": resolved.get("amount"),
        "original_currency": str(resolved.get("currency") or "HKD"),
        "settled_amount": resolved.get("settled_amount"),
        "settled_currency": resolved.get("settled_currency"),
    }


def _normalize_cross_currency_transfer_settlement(
    resolved: dict[str, Any],
    *,
    accounts: list[dict[str, Any]],
) -> dict[str, Any]:
    if str(resolved.get("type") or "").strip().lower() != "transfer":
        return resolved

    source_id = str(resolved.get("source_account_id") or "").strip()
    destination_id = str(resolved.get("destination_account_id") or "").strip()
    if not source_id or not destination_id:
        return resolved

    accounts_by_id = {str(row.get("id") or ""): row for row in accounts}
    source = accounts_by_id.get(source_id)
    destination = accounts_by_id.get(destination_id)
    if source is None or destination is None:
        return resolved

    source_currency = (
        str(source.get("currency_code") or source.get("currency") or "").strip().upper()
    )
    destination_currency = (
        str(destination.get("currency_code") or destination.get("currency") or "")
        .strip()
        .upper()
    )
    if not source_currency or not destination_currency:
        return resolved
    if source_currency == destination_currency:
        return resolved

    if resolved.get("settled_amount") is None:
        raise ValueError(
            "Cross-currency transfer requires the actual amount received in the "
            "destination account. Call ask_user_question before proposing it."
        )
    if float(resolved["settled_amount"]) <= 0:
        raise ValueError("settled_amount must be positive")

    settled_currency = (
        str(resolved.get("settled_currency") or destination_currency).strip().upper()
    )
    if settled_currency != destination_currency:
        raise ValueError("settled_currency must match the destination account currency")

    normalized = dict(resolved)
    normalized["currency"] = source_currency
    normalized["settled_currency"] = destination_currency
    return normalized


async def _resolve_transaction_references(
    arguments: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    resolved_arguments = dict(arguments)
    repo = LedgerTransactionRepository()
    accounts = await repo.get_all_accounts()
    categories = await repo.get_categories()
    transaction_type = str(arguments.get("type") or "").strip().lower() or None

    source_account_reference = str(arguments.get("source_account_id") or "").strip()
    if source_account_reference and not _is_uuid_reference(source_account_reference):
        matched_account = _match_account_reference(source_account_reference, accounts)
        if matched_account is not None and matched_account.get("id"):
            resolved_arguments["source_account_id"] = str(matched_account["id"])

    destination_account_reference = str(
        arguments.get("destination_account_id") or ""
    ).strip()
    if destination_account_reference and not _is_uuid_reference(
        destination_account_reference
    ):
        matched_destination_account = _match_account_reference(
            destination_account_reference,
            accounts,
        )
        if matched_destination_account is not None and matched_destination_account.get(
            "id"
        ):
            resolved_arguments["destination_account_id"] = str(
                matched_destination_account["id"]
            )

    category_reference = str(arguments.get("category_id") or "").strip()
    if (
        category_reference
        and transaction_type != "transfer"
        and not _is_uuid_reference(category_reference)
    ):
        matched_category = _match_category_reference(
            category_reference,
            categories,
            transaction_type=transaction_type,
        )
        if matched_category is not None and matched_category.get("id"):
            resolved_arguments["category_id"] = str(matched_category["id"])

    return resolved_arguments, accounts, categories


async def _resolve_installment_references(
    arguments: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    resolved_arguments = dict(arguments)
    repo = LedgerTransactionRepository()
    accounts: list[dict[str, Any]] = []
    categories: list[dict[str, Any]] = []

    async def _load_reference_rows() -> tuple[
        list[dict[str, Any]], list[dict[str, Any]]
    ]:
        nonlocal accounts, categories
        if not accounts:
            accounts = await repo.get_all_accounts()
        if not categories:
            categories = await repo.get_categories()
        return accounts, categories

    account_reference = str(arguments.get("account_id") or "").strip()
    if account_reference and not _is_uuid_reference(account_reference):
        accounts, categories = await _load_reference_rows()
        matched_account = _match_account_reference(account_reference, accounts)
        if matched_account is not None and matched_account.get("id"):
            resolved_arguments["account_id"] = str(matched_account["id"])

    category_reference = str(arguments.get("category_id") or "").strip()
    if category_reference and not _is_uuid_reference(category_reference):
        accounts, categories = await _load_reference_rows()
        matched_category = _match_category_reference(
            category_reference,
            categories,
            transaction_type="expense",
        )
        if matched_category is not None and matched_category.get("id"):
            resolved_arguments["category_id"] = str(matched_category["id"])

    return resolved_arguments, accounts, categories


async def _resolve_subscription_references(
    arguments: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Resolve account/category name references on a subscription payload or patch.

    Subscriptions are expenses, so category references are matched against expense
    categories. UUID references are left untouched. Unresolved names are also left
    untouched so downstream validation raises a clear "not found" error rather than
    a raw UUID-parse failure.

    Returns the resolved arguments plus any account/category rows that were loaded
    (lazily) so callers can build human-readable display names without re-querying.
    """

    resolved_arguments = dict(arguments)
    repo = LedgerTransactionRepository()
    accounts: list[dict[str, Any]] = []
    categories: list[dict[str, Any]] = []

    account_reference = str(arguments.get("account_id") or "").strip()
    if account_reference and not _is_uuid_reference(account_reference):
        accounts = await repo.get_all_accounts()
        matched_account = _match_account_reference(account_reference, accounts)
        if matched_account is not None and matched_account.get("id"):
            resolved_arguments["account_id"] = str(matched_account["id"])

    category_reference = str(arguments.get("category_id") or "").strip()
    if category_reference and not _is_uuid_reference(category_reference):
        categories = await repo.get_categories()
        matched_category = _match_category_reference(
            category_reference,
            categories,
            transaction_type="expense",
        )
        if matched_category is not None and matched_category.get("id"):
            resolved_arguments["category_id"] = str(matched_category["id"])

    return resolved_arguments, accounts, categories


def _proposal_output(record, *, summary: str) -> dict[str, Any]:
    payload = record.model_dump(mode="json")
    return {
        "summary": summary,
        "proposal": payload,
    }


TRANSACTION_EDITABLE_FIELDS: tuple[str, ...] = (
    "description",
    "amount",
    "currency",
    "settled_amount",
    "settled_currency",
    "category_id",
    "source_account_id",
    "destination_account_id",
    "date",
    "transaction_date",
    "type",
    "tags",
)

SUBSCRIPTION_EDITABLE_FIELDS: tuple[str, ...] = (
    "name",
    "source_url",
    "amount",
    "currency",
    "frequency",
    "billing_anchor_date",
    "category_id",
    "account_id",
    "tags",
    "auto_post",
    "active",
)
SUBSCRIPTION_FREQUENCIES: tuple[str, ...] = (
    "weekly",
    "monthly",
    "quarterly",
    "yearly",
)
SUBSCRIPTION_SOURCE_URL_MAX_LENGTH = 2000
SUBSCRIPTION_MIN_TOKEN_MATCH_LENGTH = 4
SUBSCRIPTION_MIN_FUZZY_MATCH_LENGTH = 6
# CJK / non-latin scripts pack meaning into far fewer characters than latin, so the
# latin length thresholds above would never trigger; allow short substring matches.
SUBSCRIPTION_MIN_CJK_MATCH_LENGTH = 2
SUBSCRIPTION_FUZZY_RATIO = 0.82
_SUBSCRIPTION_CJK_PATTERN = re.compile(
    r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff66-\uff9f]"
)

PROPOSAL_EDITABLE_FIELDS: dict[str, tuple[str, ...]] = {
    "create_transaction": TRANSACTION_EDITABLE_FIELDS,
    "save_budget_plan": ("scope",),
    "create_subscription": SUBSCRIPTION_EDITABLE_FIELDS,
    "update_subscription": ("patch",),
    "create_installment": (
        "name",
        "total_amount",
        "currency",
        "frequency",
        "installments_total",
        "installment_amount",
        "start_date",
        "next_due_date",
        "account_id",
        "category_id",
        "tags",
        "original_amount",
        "fee_total",
        "fee_per_period",
        "source_transaction_id",
        "auto_post",
        "exclude_from_budget",
        "exclude_from_ei",
        "notes",
    ),
    "settle_installment": (
        "name",
        "total_amount",
        "currency",
        "frequency",
        "installments_total",
        "installment_amount",
        "fee_total",
        "fee_per_period",
        "settle_date",
        "first_due_date",
        "first_payment_date",
        "account_id",
        "category_id",
        "source_transaction_id",
        "conversion_context",
        "auto_post",
        "exclude_from_budget",
        "exclude_from_ei",
        "notes",
    ),
    "savings_transfer": (
        "piggy_bank_id",
        "amount",
        "direction",
        "from_account_id",
        "to_account_id",
    ),
    "create_goal": (
        "title",
        "template_id",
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
    ),
    "update_goal": ("goal_id", "patch"),
}


def _budget_plan_amount(value: object, *, field: str) -> float:
    try:
        amount = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a number") from exc
    if amount < 0:
        raise ValueError(f"{field} must be non-negative")
    return round(amount, 2)


def _normalize_budget_plan_allocations(
    raw: object,
    *,
    key_field: str,
    label: str,
) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"{label} must be an array")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in raw:
        if not isinstance(row, dict):
            raise ValueError(f"{label} entries must be objects")
        key = str(row.get(key_field) or "").strip()
        if not key:
            raise ValueError(f"{label} {key_field} is required")
        if key in seen:
            raise ValueError(f"{label} contains duplicate {key_field}: {key}")
        seen.add(key)
        out.append(
            {
                key_field: key,
                "amount": _budget_plan_amount(
                    row.get("amount"), field=f"{label}.amount"
                ),
            }
        )
    return out


def _normalize_budget_plan_snapshot(payload: dict[str, Any]) -> dict[str, Any]:
    month = str(payload.get("month") or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        raise ValueError("month must use YYYY-MM")
    date.fromisoformat(f"{month}-01")
    total_amount = _budget_plan_amount(
        payload.get("total_amount"), field="total_amount"
    )
    currency = str(payload.get("currency") or "HKD").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("currency must be a 3-letter code")

    allocations = _normalize_budget_plan_allocations(
        payload.get("allocations"),
        key_field="category_id",
        label="allocations",
    )
    tag_allocations = _normalize_budget_plan_allocations(
        payload.get("tag_allocations"),
        key_field="tag",
        label="tag_allocations",
    )
    category_total = sum(float(row["amount"]) for row in allocations)
    if category_total > total_amount:
        raise ValueError("category allocations cannot exceed total_amount")
    tag_total = sum(float(row["amount"]) for row in tag_allocations)
    if tag_total > total_amount:
        raise ValueError("tag allocations cannot exceed total_amount")

    normalized: dict[str, Any] = {
        "month": month,
        "title": str(payload.get("title") or "Budget plan").strip() or "Budget plan",
        "rationale": str(payload.get("rationale") or "").strip(),
        "total_amount": total_amount,
        "currency": currency,
        "allocations": allocations,
        "tag_allocations": tag_allocations,
    }
    return normalized


def _budget_plan_baseline_from_plan(plan: dict[str, Any]) -> dict[str, Any]:
    categories = (
        plan.get("categories") if isinstance(plan.get("categories"), list) else []
    )
    tags = plan.get("tags") if isinstance(plan.get("tags"), list) else []
    return {
        "total_amount": _budget_plan_amount(
            plan.get("total_amount", 0),
            field="current_plan.total_amount",
        ),
        "currency": str(plan.get("currency") or "HKD"),
        "allocations": [
            {
                "category_id": str(row.get("category_id") or ""),
                "amount": _budget_plan_amount(
                    row.get("allocated_amount", 0),
                    field="current_plan.categories.allocated_amount",
                ),
            }
            for row in categories
            if isinstance(row, dict) and str(row.get("category_id") or "").strip()
        ],
        "tag_allocations": [
            {
                "tag": str(row.get("tag") or ""),
                "amount": _budget_plan_amount(
                    row.get("allocated_amount", 0),
                    field="current_plan.tags.allocated_amount",
                ),
            }
            for row in tags
            if isinstance(row, dict) and str(row.get("tag") or "").strip()
        ],
    }


def _merge_budget_plan_snapshot_with_baseline(
    snapshot: dict[str, Any],
    baseline: dict[str, Any],
) -> dict[str, Any]:
    merged = dict(snapshot)

    baseline_allocations = [
        row
        for row in baseline.get("allocations") or []
        if isinstance(row, dict) and str(row.get("category_id") or "").strip()
    ]
    scenario_allocations = {
        str(row.get("category_id") or "").strip(): row
        for row in snapshot.get("allocations") or []
        if isinstance(row, dict) and str(row.get("category_id") or "").strip()
    }
    baseline_category_ids = {
        str(row.get("category_id") or "").strip() for row in baseline_allocations
    }
    merged["allocations"] = [
        scenario_allocations.get(str(row.get("category_id") or "").strip(), row)
        for row in baseline_allocations
    ] + [
        row
        for key, row in scenario_allocations.items()
        if key and key not in baseline_category_ids
    ]

    baseline_tag_allocations = [
        row
        for row in baseline.get("tag_allocations") or []
        if isinstance(row, dict) and str(row.get("tag") or "").strip()
    ]
    scenario_tag_allocations = {
        str(row.get("tag") or "").strip(): row
        for row in snapshot.get("tag_allocations") or []
        if isinstance(row, dict) and str(row.get("tag") or "").strip()
    }
    baseline_tags = {
        str(row.get("tag") or "").strip() for row in baseline_tag_allocations
    }
    merged["tag_allocations"] = [
        scenario_tag_allocations.get(str(row.get("tag") or "").strip(), row)
        for row in baseline_tag_allocations
    ] + [
        row
        for key, row in scenario_tag_allocations.items()
        if key and key not in baseline_tags
    ]

    return _normalize_budget_plan_snapshot(merged)


def _budget_plan_display_content(
    payload: dict[str, Any],
    *,
    baseline: dict[str, Any] | None = None,
    recent_averages: dict[str, Any] | None = None,
    recent_stats: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    total_amount = float(payload.get("total_amount") or 0)
    category_allocations = list(payload.get("allocations") or [])
    tag_allocations = list(payload.get("tag_allocations") or [])
    baseline = baseline or {}
    previous_category_allocations = list(baseline.get("allocations") or [])
    previous_tag_allocations = list(baseline.get("tag_allocations") or [])
    recent_averages = recent_averages or {}
    recent_stats = recent_stats or {}
    category_total = sum(
        float(row.get("amount") or 0)
        for row in category_allocations
        if isinstance(row, dict)
    )
    tag_total = sum(
        float(row.get("amount") or 0)
        for row in tag_allocations
        if isinstance(row, dict)
    )
    details = {
        "month": str(payload.get("month") or ""),
        "currency": str(payload.get("currency") or "HKD"),
        "rationale": str(payload.get("rationale") or ""),
        "total_amount": round(total_amount, 2),
        "category_allocated_amount": round(category_total, 2),
        "tag_allocated_amount": round(tag_total, 2),
        "category_buffer": round(total_amount - category_total, 2),
        "tag_buffer": round(total_amount - tag_total, 2),
        "allocation_count": len(category_allocations),
        "tag_allocation_count": len(tag_allocations),
        "previous_total_amount": baseline.get("total_amount"),
        "previous_category_allocations": previous_category_allocations,
        "previous_tag_allocations": previous_tag_allocations,
        "three_month_average_months": list(recent_averages.get("months") or []),
        "category_three_month_average_allocations": list(
            recent_averages.get("category_allocations") or []
        ),
        "tag_three_month_average_allocations": list(
            recent_averages.get("tag_allocations") or []
        ),
        "allocation_stats_months": list(recent_stats.get("months") or []),
        "category_allocation_stats": list(
            recent_stats.get("category_allocations") or []
        ),
        "tag_allocation_stats": list(recent_stats.get("tag_allocations") or []),
    }
    impact = {
        "total_amount": round(total_amount, 2),
        "category_allocated_amount": round(category_total, 2),
        "tag_allocated_amount": round(tag_total, 2),
    }
    return details, impact


async def _transaction_revision_content(
    payload: dict[str, Any],
    previous_revision,
) -> ProposalRevisionContent:
    repo = LedgerTransactionRepository()
    accounts = await repo.get_all_accounts()
    categories = await repo.get_categories()
    details = _build_transaction_display_details(
        payload,
        accounts=accounts,
        categories=categories,
    )
    summary = str(
        payload.get("description") or previous_revision.summary or "Transaction"
    ).strip()
    return ProposalRevisionContent(
        summary=summary or "Transaction",
        details=details,
        impact_snapshot=dict(previous_revision.impact_snapshot),
    )


async def _budget_plan_revision_content(
    payload: dict[str, Any],
    previous_revision,
) -> ProposalRevisionContent:
    title = str(
        payload.get("title") or previous_revision.summary or "Budget plan"
    ).strip()
    previous_details = dict(getattr(previous_revision, "details", {}) or {})
    baseline = {
        "total_amount": previous_details.get("previous_total_amount"),
        "allocations": previous_details.get("previous_category_allocations") or [],
        "tag_allocations": previous_details.get("previous_tag_allocations") or [],
    }
    recent_averages = {
        "months": previous_details.get("three_month_average_months") or [],
        "category_allocations": previous_details.get(
            "category_three_month_average_allocations"
        )
        or [],
        "tag_allocations": previous_details.get("tag_three_month_average_allocations")
        or [],
    }
    recent_stats = {
        "months": previous_details.get("allocation_stats_months") or [],
        "category_allocations": previous_details.get("category_allocation_stats") or [],
        "tag_allocations": previous_details.get("tag_allocation_stats") or [],
    }
    details, impact = _budget_plan_display_content(
        payload,
        baseline=baseline,
        recent_averages=recent_averages,
        recent_stats=recent_stats,
    )
    return ProposalRevisionContent(
        summary=title or "Budget plan",
        details=details,
        impact_snapshot=impact,
    )


async def _subscription_revision_content(
    payload: dict[str, Any],
    previous_revision,
) -> ProposalRevisionContent:
    summary = str(
        payload.get("name") or previous_revision.summary or "Subscription"
    ).strip()
    return ProposalRevisionContent(
        summary=summary or "Subscription",
        details={
            "name": str(payload.get("name") or ""),
            "currency": str(payload.get("currency") or "HKD"),
            "frequency": str(payload.get("frequency") or "monthly"),
            "billing_anchor_date": str(payload.get("billing_anchor_date") or ""),
            "account_id": str(payload.get("account_id") or ""),
            "category_id": str(payload.get("category_id") or ""),
            "source_url": payload.get("source_url"),
        },
        impact_snapshot={"monthly_commitment": payload.get("amount")},
    )


async def _subscription_update_revision_content(
    payload: dict[str, Any],
    previous_revision,
) -> ProposalRevisionContent:
    previous_details = dict(getattr(previous_revision, "details", {}) or {})
    current = (
        dict(previous_details.get("current_subscription") or {})
        if isinstance(previous_details.get("current_subscription"), dict)
        else {}
    )
    previous_before = (
        dict(previous_details.get("before") or {})
        if isinstance(previous_details.get("before"), dict)
        else {}
    )
    patch = dict(payload.get("patch") or {})
    changed_keys = tuple(patch.keys())
    before = {
        key: _subscription_json_safe_value(previous_before.get(key, current.get(key)))
        for key in changed_keys
    }
    after = {key: _subscription_json_safe_value(patch.get(key)) for key in changed_keys}
    subscription_id = str(payload.get("subscription_id") or "").strip()
    details = dict(previous_details)
    details.update(
        {
            "subscription_id": subscription_id,
            "current_subscription": _subscription_json_safe_value(current),
            "before": before,
            "after": after,
        }
    )
    return ProposalRevisionContent(
        summary=str(
            previous_revision.summary or f"Update subscription {subscription_id}"
        ).strip()
        or f"Update subscription {subscription_id}",
        details=details,
        impact_snapshot=dict(getattr(previous_revision, "impact_snapshot", {}) or {}),
    )


async def _installment_revision_content(
    payload: dict[str, Any],
    previous_revision,
) -> ProposalRevisionContent:
    summary = str(
        payload.get("name") or previous_revision.summary or "Installment"
    ).strip()
    repo = LedgerTransactionRepository()
    accounts = await repo.get_all_accounts()
    categories = await repo.get_categories()
    account_id = str(payload.get("account_id") or "")
    category_id = str(payload.get("category_id") or "")
    return ProposalRevisionContent(
        summary=summary or "Installment",
        details={
            "name": str(payload.get("name") or ""),
            "currency": str(payload.get("currency") or "HKD"),
            "frequency": str(payload.get("frequency") or "monthly"),
            "start_date": str(payload.get("start_date") or ""),
            "next_due_date": str(payload.get("next_due_date") or ""),
            "account_id": account_id,
            "account_display": _account_display_name(account_id, accounts),
            "category_id": category_id,
            "category_display": _category_display_name(category_id, categories),
            "tags_display": _format_tags_line(payload.get("tags")),
        },
        impact_snapshot={"total_amount": payload.get("total_amount")},
    )


async def _installment_settlement_revision_content(
    payload: dict[str, Any],
    previous_revision,
) -> ProposalRevisionContent:
    summary = str(
        payload.get("name") or previous_revision.summary or "Installment conversion"
    ).strip()
    conversion_context = payload.get("conversion_context") or {}
    repo = LedgerTransactionRepository()
    accounts = await repo.get_all_accounts()
    categories = await repo.get_categories()
    account_id = str(payload.get("account_id") or "")
    category_id = str(payload.get("category_id") or "")
    return ProposalRevisionContent(
        summary=summary or "Installment conversion",
        details={
            "name": str(payload.get("name") or ""),
            "currency": str(payload.get("currency") or "HKD"),
            "frequency": str(payload.get("frequency") or "monthly"),
            "settle_date": str(payload.get("settle_date") or ""),
            "first_due_date": str(payload.get("first_due_date") or ""),
            "first_payment_date": str(payload.get("first_payment_date") or ""),
            "account_id": account_id,
            "account_display": _account_display_name(account_id, accounts),
            "category_id": category_id,
            "category_display": _category_display_name(category_id, categories),
            "conversion_context": dict(conversion_context)
            if isinstance(conversion_context, dict)
            else {},
        },
        impact_snapshot={"total_amount": payload.get("total_amount")},
    )


async def _savings_transfer_revision_content(
    payload: dict[str, Any],
    previous_revision,
) -> ProposalRevisionContent:
    direction = str(payload.get("direction") or "add")
    summary = f"{direction} savings transfer".strip() or previous_revision.summary
    return ProposalRevisionContent(
        summary=summary or "Savings transfer",
        details={
            "piggy_bank_id": str(payload.get("piggy_bank_id") or ""),
            "direction": direction,
            "from_account_id": str(payload.get("from_account_id") or ""),
            "to_account_id": str(payload.get("to_account_id") or ""),
        },
        impact_snapshot={
            "direction": direction,
            "amount": payload.get("amount"),
        },
    )


_GOAL_OPERATOR_SYMBOL = {
    "gte": ">=",
    "lte": "<=",
    "eq": "=",
}


def _goal_metric_target_display(metric: object) -> str:
    if not isinstance(metric, dict):
        return ""
    metric_id = str(metric.get("metric_id") or "").strip()
    operator = _GOAL_OPERATOR_SYMBOL.get(str(metric.get("operator") or "gte"), ">=")
    target_value = metric.get("target_value")
    if isinstance(target_value, float) and target_value.is_integer():
        target_value = int(target_value)
    unit = str(metric.get("unit") or "").strip()
    text = f"{metric_id} {operator} {target_value}".strip()
    if unit:
        text += f" {unit}"
    return text


def _goal_display_details(payload: dict[str, Any]) -> dict[str, Any]:
    patch = payload.get("patch")
    source = patch if isinstance(patch, dict) else payload
    guardrails = [
        _goal_metric_target_display(item)
        for item in source.get("guardrails") or []
        if isinstance(item, dict)
    ]
    return {
        "title": str(source.get("title") or ""),
        "status": str(source.get("status") or ""),
        "priority": str(source.get("priority") or ""),
        "scope_type": str(source.get("scope_type") or ""),
        "scope_ref_id": source.get("scope_ref_id"),
        "scope_value": source.get("scope_value"),
        "primary_metric": _goal_metric_target_display(source.get("primary_metric")),
        "guardrails": guardrails,
        "target_date": source.get("target_date"),
        "goal_id": payload.get("goal_id"),
    }


async def _goal_metric_snapshot(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Freeze current-vs-target metric values at the moment the proposal is built.

    Runs a deepscan + ``GoalEvaluator`` so the proposal card can annotate each metric
    (primary + guardrails) with its current value and progress against target. This is a
    deterministic snapshot of "where the user stands today", consistent with the dual-core
    contract that numbers come from the ledger, not the LLM.

    Degrades to ``None`` on any failure (missing FX rates, empty ledger, evaluator error) —
    snapshot enrichment must never block goal proposal creation.
    """
    patch = payload.get("patch")
    source = patch if isinstance(patch, dict) else payload
    primary = source.get("primary_metric")
    guardrails = source.get("guardrails") or []
    if not isinstance(primary, dict) and not guardrails:
        return None
    try:
        from vestry.agents.quant.agent import QuantAgent
        from vestry.application.services.goal_evaluator import GoalEvaluator

        report = await QuantAgent().perform_deep_scan()
        evaluation = GoalEvaluator().evaluate(source, report)
    except Exception as exc:  # noqa: BLE001 — snapshot is best-effort, never fatal
        logger.warning("goal_metric_snapshot_failed", error=str(exc))
        return None

    primary_value = evaluation.primary_metric_value or None
    return {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "primary_metric": primary_value if primary_value else None,
        "guardrails": evaluation.guardrail_values,
    }


async def _goal_details_with_snapshot(payload: dict[str, Any]) -> dict[str, Any]:
    """``_goal_display_details`` plus a best-effort current-value snapshot."""
    details = _goal_display_details(payload)
    snapshot = await _goal_metric_snapshot(payload)
    if snapshot is not None:
        details["metric_snapshot"] = snapshot
    return details


async def _goal_revision_content(
    payload: dict[str, Any],
    previous_revision,
) -> ProposalRevisionContent:
    details = await _goal_details_with_snapshot(payload)
    summary = str(
        details.get("title") or previous_revision.summary or "Goal change"
    ).strip()
    return ProposalRevisionContent(
        summary=summary or "Goal change",
        details=details,
        impact_snapshot={
            "primary_metric": details.get("primary_metric"),
            "status": details.get("status"),
            "priority": details.get("priority"),
        },
    )


async def _normalize_transaction_payload(payload: dict[str, Any]) -> dict[str, Any]:
    resolved_arguments, accounts, _categories = await _resolve_transaction_references(
        payload
    )
    resolved_arguments = _normalize_cross_currency_transfer_settlement(
        resolved_arguments,
        accounts=accounts,
    )
    if float(resolved_arguments.get("amount", 0)) <= 0:
        raise ValueError("amount must be positive")
    account_id = str(resolved_arguments.get("source_account_id") or "")
    if not account_id:
        raise ValueError("source_account_id is required")
    await _assert_account_exists(account_id)
    if resolved_arguments.get("destination_account_id"):
        await _assert_account_exists(str(resolved_arguments["destination_account_id"]))
    if resolved_arguments.get("category_id"):
        await _assert_category_exists(str(resolved_arguments["category_id"]))
    date.fromisoformat(
        str(
            resolved_arguments.get("date") or resolved_arguments.get("transaction_date")
        )
    )
    return dict(resolved_arguments)


async def _normalize_budget_plan_payload(payload: dict[str, Any]) -> dict[str, Any]:
    normalized = _normalize_budget_plan_snapshot(payload)
    scope = str(payload.get("scope") or "").strip()
    if scope not in {"this_month", "from_month"}:
        raise ValueError("scope is required before approving a budget plan")
    normalized["scope"] = scope
    return normalized


async def _normalize_subscription_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not str(payload.get("name") or "").strip():
        raise ValueError("name is required")
    if float(payload.get("amount", 0)) <= 0:
        raise ValueError("amount must be positive")
    if not str(payload.get("currency") or "").strip():
        raise ValueError("currency is required")
    if not str(payload.get("frequency") or "").strip():
        raise ValueError("frequency is required")
    if not str(payload.get("account_id") or "").strip():
        raise ValueError("account_id is required")
    await _assert_account_exists(str(payload.get("account_id") or ""))
    if not str(payload.get("category_id") or "").strip():
        raise ValueError("category_id is required")
    await _assert_category_exists(str(payload["category_id"]))
    if "next_billing_date" in payload:
        raise ValueError(
            "legacy billing date field is no longer accepted; use billing_anchor_date"
        )
    if not payload.get("billing_anchor_date"):
        raise ValueError("billing_anchor_date is required")
    date.fromisoformat(str(payload["billing_anchor_date"]))
    if "tags" not in payload:
        raise ValueError("tags is required")
    if not isinstance(payload.get("tags"), list):
        raise ValueError("tags must be an array")
    if "auto_post" not in payload:
        raise ValueError("auto_post is required")
    if "active" not in payload:
        raise ValueError("active is required")
    normalized = dict(payload)
    if "source_url" in normalized:
        normalized["source_url"] = _normalize_subscription_source_url(
            normalized["source_url"]
        )
    return normalized


async def _normalize_update_subscription_payload(
    payload: dict[str, Any],
) -> dict[str, Any]:
    subscription_id = str(payload.get("subscription_id") or "").strip()
    if not subscription_id:
        raise ValueError("subscription_id is required")
    patch = _validate_subscription_update_patch(payload.get("patch"))
    await _validate_subscription_update_patch_references(patch)
    return {
        "subscription_id": subscription_id,
        "patch": patch,
    }


def _normalize_subscription_source_url(value: Any) -> str | None:
    if value is not None and not isinstance(value, str):
        raise ValueError("source_url must be a string or null")
    source_url = value.strip() if isinstance(value, str) else None
    if not source_url:
        return None
    if len(source_url) > SUBSCRIPTION_SOURCE_URL_MAX_LENGTH:
        raise ValueError("source_url must be at most 2000 characters")
    return source_url


def _validate_subscription_update_patch(raw_patch: Any) -> dict[str, Any]:
    if not isinstance(raw_patch, dict):
        raise ValueError("patch is required")
    patch = dict(raw_patch)
    if not patch:
        raise ValueError("patch must be non-empty")
    if "active" in patch:
        raise ValueError("active changes must use pause/resume")
    unknown = sorted(key for key in patch if key not in SUBSCRIPTION_EDITABLE_FIELDS)
    if unknown:
        raise ValueError(f"Unsupported update fields: {', '.join(unknown)}")
    if "name" in patch:
        name = str(patch.get("name") or "").strip()
        if not name:
            raise ValueError("name is required")
        patch["name"] = name
    if "source_url" in patch:
        patch["source_url"] = _normalize_subscription_source_url(patch["source_url"])
    if "currency" in patch:
        currency = str(patch.get("currency") or "").strip().upper()
        if not currency:
            raise ValueError("currency is required")
        patch["currency"] = currency
    if "frequency" in patch:
        frequency = str(patch.get("frequency") or "").strip().lower()
        if frequency not in SUBSCRIPTION_FREQUENCIES:
            raise ValueError(
                "frequency must be one of weekly, monthly, quarterly, yearly"
            )
        patch["frequency"] = frequency
    if "amount" in patch:
        if patch["amount"] is None:
            raise ValueError("amount must be positive")
        amount = Decimal(str(patch["amount"]))
        if amount <= 0:
            raise ValueError("amount must be positive")
        patch["amount"] = float(amount)
    if "billing_anchor_date" in patch:
        if patch["billing_anchor_date"] is None:
            raise ValueError("billing_anchor_date is required")
        anchor_date = (
            patch["billing_anchor_date"]
            if isinstance(patch["billing_anchor_date"], date)
            else date.fromisoformat(str(patch["billing_anchor_date"]))
        )
        patch["billing_anchor_date"] = anchor_date.isoformat()
    if "account_id" in patch:
        account_id = str(patch.get("account_id") or "").strip()
        if not account_id:
            raise ValueError("account_id cannot be empty")
        patch["account_id"] = account_id
    if "category_id" in patch:
        category_id = str(patch.get("category_id") or "").strip()
        if not category_id:
            raise ValueError("category_id cannot be empty")
        patch["category_id"] = category_id
    if "tags" in patch:
        if not isinstance(patch.get("tags"), list):
            raise ValueError("tags must be an array")
        patch["tags"] = list(patch.get("tags") or [])
    for field in ("auto_post",):
        if field in patch and not isinstance(patch[field], bool):
            raise ValueError(f"{field} must be a boolean")
    return patch


def _subscription_json_safe_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, list):
        return [_subscription_json_safe_value(item) for item in value]
    if isinstance(value, dict):
        return {
            str(key): _subscription_json_safe_value(item) for key, item in value.items()
        }
    return value


def _normalized_subscription_search_text(value: Any) -> str:
    normalized = str(value or "").strip().casefold()
    normalized = re.sub(r"^https?://", "", normalized)
    return re.sub(r"^www\.", "", normalized)


def _subscription_search_tokens(value: str) -> list[str]:
    return re.findall(r"[^\W_]+", value, re.UNICODE)


def _subscription_text_matches_query(value: Any, query: str) -> bool:
    normalized_value = _normalized_subscription_search_text(value)
    if not query:
        return True
    normalized_query = _normalized_subscription_search_text(query)

    compact_query = re.sub(r"[\W_]+", "", normalized_query, flags=re.UNICODE)
    compact_value = re.sub(r"[\W_]+", "", normalized_value, flags=re.UNICODE)
    if not compact_query or not compact_value:
        return False

    if compact_query == compact_value:
        return True

    # CJK and other non-latin scripts: a 2-3 character name is already highly
    # specific, so the latin token/fuzzy thresholds below are too strict. Fall back
    # to a short bidirectional substring match (e.g. "网飞" matches "网飞会员").
    query_has_cjk = bool(_SUBSCRIPTION_CJK_PATTERN.search(compact_query))
    value_has_cjk = bool(_SUBSCRIPTION_CJK_PATTERN.search(compact_value))
    if (
        (query_has_cjk or value_has_cjk)
        and len(compact_query) >= SUBSCRIPTION_MIN_CJK_MATCH_LENGTH
        and (compact_query in compact_value or compact_value in compact_query)
    ):
        return True

    query_tokens = _subscription_search_tokens(normalized_query)
    value_tokens = _subscription_search_tokens(normalized_value)
    meaningful_query_tokens = [
        token
        for token in query_tokens
        if len(token) >= SUBSCRIPTION_MIN_TOKEN_MATCH_LENGTH
    ]
    if meaningful_query_tokens and all(
        any(
            query_token == value_token or value_token.startswith(query_token)
            for value_token in value_tokens
        )
        for query_token in meaningful_query_tokens
    ):
        return True

    if len(compact_query) >= SUBSCRIPTION_MIN_TOKEN_MATCH_LENGTH and (
        normalized_query in normalized_value or compact_query in compact_value
    ):
        return True
    if len(compact_query) < SUBSCRIPTION_MIN_FUZZY_MATCH_LENGTH:
        return False
    if query_tokens and value_tokens:
        first_query_token = query_tokens[0]
        first_value_token = value_tokens[0]
        if (
            len(first_query_token) >= SUBSCRIPTION_MIN_FUZZY_MATCH_LENGTH
            and SequenceMatcher(None, first_query_token, first_value_token).ratio()
            < SUBSCRIPTION_FUZZY_RATIO
        ):
            return False
    return (
        SequenceMatcher(None, compact_query, compact_value).ratio()
        >= SUBSCRIPTION_FUZZY_RATIO
    )


async def _validate_subscription_update_patch_references(
    patch: dict[str, Any],
) -> None:
    if "account_id" in patch:
        await _assert_account_exists(str(patch.get("account_id") or ""))
    if "category_id" in patch and patch.get("category_id") is not None:
        await _assert_category_exists(str(patch["category_id"]))


async def _normalize_installment_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if float(payload.get("total_amount", 0)) <= 0:
        raise ValueError("total_amount must be positive")
    if not str(payload.get("currency") or "").strip():
        raise ValueError("currency is required")
    if not str(payload.get("frequency") or "").strip():
        raise ValueError("frequency is required")
    validate_installment_tenor(int(payload["installments_total"]))
    await _assert_account_exists(str(payload.get("account_id") or ""))
    if not str(payload.get("category_id") or "").strip():
        raise ValueError("category_id is required")
    await _assert_category_exists(str(payload["category_id"]))
    date.fromisoformat(str(payload["start_date"]))
    normalized = dict(payload)
    normalized["tags"] = _normalize_required_installment_tags(payload.get("tags"))
    if not normalized.get("next_due_date"):
        normalized["next_due_date"] = advance_due_date(
            date.fromisoformat(str(normalized["start_date"])),
            str(normalized.get("frequency") or "monthly"),
        ).isoformat()
    else:
        date.fromisoformat(str(normalized["next_due_date"]))
    return normalized


async def _normalize_settle_installment_payload(
    payload: dict[str, Any],
) -> dict[str, Any]:
    command = InstallmentSettlementCommand.from_mapping(payload)
    await _assert_account_exists(command.account_id)
    if command.category_id:
        await _assert_category_exists(command.category_id)
    return {
        "name": command.name,
        "total_amount": float(command.total_amount),
        "original_amount": float(command.original_amount)
        if command.original_amount is not None
        else None,
        "currency": command.currency,
        "frequency": command.frequency,
        "installments_total": command.installments_total,
        "installment_amount": float(command.installment_amount),
        "fee_total": float(command.fee_total)
        if command.fee_total is not None
        else None,
        "fee_per_period": float(command.fee_per_period)
        if command.fee_per_period is not None
        else None,
        "settle_date": command.settle_date.isoformat(),
        "first_due_date": command.first_due_date.isoformat(),
        "first_payment_date": (
            command.first_payment_date.isoformat()
            if command.first_payment_date is not None
            else None
        ),
        "account_id": command.account_id,
        "category_id": command.category_id,
        "source_transaction_id": command.source_transaction_id,
        "conversion_context": (
            command.conversion_context.to_dict()
            if command.conversion_context is not None
            else None
        ),
        "auto_post": command.auto_post,
        "exclude_from_budget": command.exclude_from_budget,
        "exclude_from_ei": command.exclude_from_ei,
        "notes": command.notes,
    }


async def _normalize_savings_transfer_payload(
    payload: dict[str, Any],
) -> dict[str, Any]:
    if float(payload.get("amount", 0)) <= 0:
        raise ValueError("amount must be positive")
    if not str(payload.get("from_account_id") or "").strip():
        raise ValueError("from_account_id is required")
    if not str(payload.get("to_account_id") or "").strip():
        raise ValueError("to_account_id is required")
    await _assert_piggy_bank_exists(str(payload.get("piggy_bank_id") or ""))
    await _assert_account_exists(str(payload.get("from_account_id") or ""))
    await _assert_account_exists(str(payload.get("to_account_id") or ""))
    return dict(payload)


async def _normalize_create_goal_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return GoalCreateRequest.model_validate(payload).model_dump(mode="json")


async def _normalize_update_goal_payload(payload: dict[str, Any]) -> dict[str, Any]:
    goal_id = str(payload.get("goal_id") or "").strip()
    if not goal_id:
        raise ValueError("goal_id is required")
    patch = payload.get("patch")
    if not isinstance(patch, dict) or not patch:
        raise ValueError("patch must be a non-empty object")
    return {
        "goal_id": goal_id,
        "patch": GoalUpdateRequest.model_validate(patch).to_patch(),
    }


def create_default_proposal_service() -> ProposalService:
    async def _create_transaction(payload: dict[str, Any]) -> dict[str, Any]:
        service = TransactionWriteService()
        return await service.create_transaction(dict(payload))

    async def _save_budget_plan(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerBudgetRepository()
        return await repo.save_plan(
            scope=str(payload["scope"]),
            month=str(payload["month"]),
            total_amount=float(payload["total_amount"]),
            currency=str(payload.get("currency") or "HKD"),
            allocations=list(payload.get("allocations") or []),
            tag_allocations=list(payload.get("tag_allocations") or []),
        )

    async def _create_subscription(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerSubscriptionRepository()
        source_url = (
            str(payload["source_url"])
            if payload.get("source_url") is not None
            else None
        )
        icon_identity = await resolve_subscription_icon(
            str(payload["name"]), source_url
        )
        return await repo.create(
            name=str(payload["name"]),
            source_url=source_url,
            icon_source=icon_identity.icon_source,
            icon_key=icon_identity.icon_key,
            icon_url=icon_identity.icon_url,
            amount=Decimal(str(payload["amount"])),
            currency=str(payload.get("currency") or "HKD"),
            frequency=str(payload.get("frequency") or "monthly"),
            billing_anchor_date=date.fromisoformat(str(payload["billing_anchor_date"])),
            category_id=(
                str(payload["category_id"])
                if payload.get("category_id") is not None
                else None
            ),
            account_id=str(payload["account_id"]),
            tags=list(payload.get("tags") or []),
            auto_post=bool(payload.get("auto_post", False)),
            active=bool(payload.get("active", True)),
        )

    async def _subscription_update_patch(payload: dict[str, Any]) -> dict[str, Any]:
        patch = _validate_subscription_update_patch(payload.get("patch"))
        await _validate_subscription_update_patch_references(patch)
        if "amount" in patch:
            patch["amount"] = Decimal(str(patch["amount"]))
        if "billing_anchor_date" in patch:
            patch["billing_anchor_date"] = date.fromisoformat(
                str(patch["billing_anchor_date"])
            )
        return patch

    async def _update_subscription(payload: dict[str, Any]) -> dict[str, Any]:
        subscription_id = str(payload["subscription_id"])
        repo = LedgerSubscriptionRepository()
        patch = await _subscription_update_patch(payload)
        if "name" in patch or "source_url" in patch:
            existing = await repo.get_by_id(subscription_id)
            if existing is None:
                raise ValueError("Subscription not found")
            icon_identity = await resolve_subscription_icon(
                str(patch.get("name") or existing["name"]),
                (
                    str(patch["source_url"])
                    if patch.get("source_url") is not None
                    else patch.get("source_url", existing.get("source_url"))
                ),
            )
            patch.update(
                {
                    "icon_source": icon_identity.icon_source,
                    "icon_key": icon_identity.icon_key,
                    "icon_url": icon_identity.icon_url,
                }
            )
        result = await repo.update(subscription_id, **patch)
        if result is None:
            raise ValueError("Subscription not found")
        return result

    async def _pause_subscription(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerSubscriptionRepository()
        subscription_id = str(payload["subscription_id"])
        result = await repo.update(subscription_id, active=False)
        if result is None:
            raise ValueError("Subscription not found")
        return result

    async def _resume_subscription(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerSubscriptionRepository()
        subscription_id = str(payload["subscription_id"])
        result = await repo.update(subscription_id, active=True)
        if result is None:
            raise ValueError("Subscription not found")
        return result

    async def _delete_subscription(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerSubscriptionRepository()
        subscription_id = str(payload["subscription_id"])
        deleted = await repo.delete(subscription_id)
        if not deleted:
            raise ValueError("Subscription not found")
        return {"success": True}

    async def _create_installment(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerInstallmentRepository()
        return await repo.create(
            name=str(payload["name"]),
            total_amount=Decimal(str(payload["total_amount"])),
            currency=str(payload.get("currency") or "HKD"),
            frequency=str(payload.get("frequency") or "monthly"),
            installments_total=int(payload["installments_total"]),
            installment_amount=Decimal(str(payload["installment_amount"])),
            start_date=date.fromisoformat(str(payload["start_date"])),
            next_due_date=(
                date.fromisoformat(str(payload["next_due_date"]))
                if payload.get("next_due_date") is not None
                else None
            ),
            account_id=str(payload["account_id"]),
            category_id=(
                str(payload["category_id"])
                if payload.get("category_id") is not None
                else None
            ),
            original_amount=(
                Decimal(str(payload["original_amount"]))
                if payload.get("original_amount") is not None
                else None
            ),
            fee_total=(
                Decimal(str(payload["fee_total"]))
                if payload.get("fee_total") is not None
                else None
            ),
            fee_per_period=(
                Decimal(str(payload["fee_per_period"]))
                if payload.get("fee_per_period") is not None
                else None
            ),
            source_transaction_id=(
                str(payload["source_transaction_id"])
                if payload.get("source_transaction_id") is not None
                else None
            ),
            tags=list(payload.get("tags") or []),
            auto_post=bool(payload.get("auto_post", False)),
            exclude_from_budget=bool(payload.get("exclude_from_budget", False)),
            exclude_from_ei=bool(payload.get("exclude_from_ei", False)),
            notes=str(payload["notes"]) if payload.get("notes") is not None else None,
        )

    async def _settle_installment(payload: dict[str, Any]) -> dict[str, Any]:
        service = InstallmentSettlementService()
        return await service.settle(InstallmentSettlementCommand.from_mapping(payload))

    async def _savings_transfer(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerPiggyBankRepository()
        direction = str(payload.get("direction") or "add").lower()
        from_id = str(payload.get("from_account_id") or "").strip()
        to_id = str(payload.get("to_account_id") or "").strip()
        if not from_id or not to_id:
            raise ValueError("from_account_id and to_account_id are required")
        if direction == "remove":
            result = await repo.remove_money(
                piggy_bank_id=str(payload["piggy_bank_id"]),
                amount=Decimal(str(payload["amount"])),
                from_account_id=from_id,
                to_account_id=to_id,
            )
        else:
            result = await repo.add_money(
                piggy_bank_id=str(payload["piggy_bank_id"]),
                amount=Decimal(str(payload["amount"])),
                from_account_id=from_id,
                to_account_id=to_id,
            )
        if result is None:
            raise ValueError("Piggy bank transfer failed")
        return result.model_dump(mode="json")

    async def _create_goal(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerGoalRepository()
        row = await repo.create(await _normalize_create_goal_payload(payload))
        return GoalResponse.model_validate(row).model_dump(mode="json")

    async def _update_goal(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerGoalRepository()
        normalized = await _normalize_update_goal_payload(payload)
        result = await repo.update(
            str(normalized["goal_id"]),
            dict(normalized["patch"]),
        )
        if result is None:
            raise ValueError("Goal not found")
        return GoalResponse.model_validate(result).model_dump(mode="json")

    store = (
        InMemoryProposalStore()
        if settings.proposal_store_backend == "memory"
        else PostgresProposalStore()
    )
    return ProposalService(
        store=store,
        executors={
            "create_transaction": _create_transaction,
            "save_budget_plan": _save_budget_plan,
            "create_subscription": _create_subscription,
            "update_subscription": _update_subscription,
            "pause_subscription": _pause_subscription,
            "resume_subscription": _resume_subscription,
            "delete_subscription": _delete_subscription,
            "create_installment": _create_installment,
            "settle_installment": _settle_installment,
            "savings_transfer": _savings_transfer,
            "create_goal": _create_goal,
            "update_goal": _update_goal,
        },
        revision_builders={
            "create_transaction": _transaction_revision_content,
            "save_budget_plan": _budget_plan_revision_content,
            "create_subscription": _subscription_revision_content,
            "update_subscription": _subscription_update_revision_content,
            "create_installment": _installment_revision_content,
            "settle_installment": _installment_settlement_revision_content,
            "savings_transfer": _savings_transfer_revision_content,
            "create_goal": _goal_revision_content,
            "update_goal": _goal_revision_content,
        },
        payload_normalizers={
            "create_transaction": _normalize_transaction_payload,
            "save_budget_plan": _normalize_budget_plan_payload,
            "create_subscription": _normalize_subscription_payload,
            "update_subscription": _normalize_update_subscription_payload,
            "create_installment": _normalize_installment_payload,
            "settle_installment": _normalize_settle_installment_payload,
            "savings_transfer": _normalize_savings_transfer_payload,
            "create_goal": _normalize_create_goal_payload,
            "update_goal": _normalize_update_goal_payload,
        },
        editable_fields=PROPOSAL_EDITABLE_FIELDS,
    )


_PROPOSAL_GROUP_MEMO_MAX_LEN = 4000


def _proposal_group_memo_from_arguments(arguments: dict[str, Any]) -> str:
    """Group-level memo persisted as proposal `summary`; empty hides Memo in the client."""
    raw = arguments.get("memo")
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    if len(text) > _PROPOSAL_GROUP_MEMO_MAX_LEN:
        return text[:_PROPOSAL_GROUP_MEMO_MAX_LEN]
    return text


def create_ledger_proposal_tools(
    proposal_service: ProposalService,
) -> tuple[list[dict[str, Any]], dict[str, ProposalToolHandler]]:
    tools = [
        _function_tool(
            name="bookkeeping_suggest_defaults",
            description=(
                "Read-only: infer likely source account, category, and tags from the last ~200 "
                "ledger rows that resemble the user's bookkeeping text. Call this before "
                "`propose_transaction` when the user did not name a payment account or category. "
                "Do not use this to answer historical ledger questions such as 'what did I "
                "spend this week' or 'list my recent expenses'; use `ledger_recent_spending_read` "
                "for those read-only queries. "
                "Use returned `top_account.id` / `top_category.id` in the proposal when "
                "confidence is high or medium. Does not write to the ledger. "
                "If the user lists several spends in one message (e.g. comma-separated clauses with "
                "different amounts), call this **once per line**: pass only that segment as `query` "
                "and that line's numeric `amount`—not the entire message—so category signals stay "
                "accurate per row."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": (
                            "Raw user message for this booking, e.g. \u8bb0\u8d26:\u665a\u991358\u9ea6\u5f53\u52b3 "
                            "(include amounts and merchant text as written)."
                        ),
                    },
                    "amount": {
                        "type": "number",
                        "description": "Optional. Parsed amount to narrow matches when present.",
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional tag hints to narrow matches.",
                    },
                    "type": {
                        "type": "string",
                        "enum": ["expense", "income", "transfer"],
                        "description": "Transaction kind filter; default is no filter beyond history.",
                    },
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_transactions",
            description=(
                "Prepare one or more transaction write proposals in a single batch. "
                "Requires one user approval gate to commit all rows atomically. "
                "For a transfer whose account currencies differ, settled_amount is the actual "
                "amount received in the destination account and settled_currency is that account's "
                "currency. If the user did not provide it, call ask_user_question first; do not "
                "silently substitute a market estimate. "
                "After success, do not narrate each row in the assistant message—the UI shows the table. "
                "Put the returned answer_token exactly once at the semantic position where the card belongs, "
                "and keep any relative wording consistent with that position."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "memo": {
                        "type": "string",
                        "description": (
                            "1-3 short English sentences for the proposal card Memo (CFO-style): "
                            "what this batch does, assumptions, budget-tag rationale, or what to verify. "
                            "Do not repeat the line-item table; the UI shows rows separately."
                        ),
                    },
                    "items": {
                        "type": "array",
                        "minItems": 1,
                        "items": {
                            "type": "object",
                            "properties": {
                                "type": {
                                    "type": "string",
                                    "enum": ["expense", "income", "transfer"],
                                },
                                "amount": {"type": "number"},
                                "currency": {"type": "string", "default": "HKD"},
                                "settled_amount": {
                                    "type": "number",
                                    "description": (
                                        "Actual amount received by the destination account. "
                                        "Required only for cross-currency transfers."
                                    ),
                                },
                                "settled_currency": {
                                    "type": "string",
                                    "description": "Destination account currency for settled_amount.",
                                },
                                "description": {"type": "string"},
                                "date": {"type": "string"},
                                "source_account_id": {"type": "string"},
                                "destination_account_id": {"type": "string"},
                                "category_id": {"type": "string"},
                                "tags": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": (
                                        "Required for expense or income rows. Include exactly one budget tag: "
                                        "Fixed Expenses, Daily Expenses, or Unexpected Expenses "
                                        "(aliases: fixed, daily, exceptional; legacy Chinese labels accepted). "
                                        "Extra strings are allowed as free-form labels."
                                    ),
                                },
                            },
                            "required": [
                                "type",
                                "amount",
                                "description",
                                "date",
                                "source_account_id",
                            ],
                            "additionalProperties": True,
                        },
                    },
                },
                "required": ["items"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_transaction",
            description=(
                "Prepare a transaction write proposal that requires explicit user approval before execution. "
                "For a transfer whose source and destination account currencies differ, settled_amount "
                "must be the actual amount received in the destination account and settled_currency must "
                "be the destination account currency. If it is missing, call ask_user_question first. "
                "After success, do not repeat row details in prose—one short line directing the user to the proposal UI is enough."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "type": {
                        "type": "string",
                        "enum": ["expense", "income", "transfer"],
                    },
                    "amount": {"type": "number"},
                    "currency": {"type": "string", "default": "HKD"},
                    "settled_amount": {
                        "type": "number",
                        "description": (
                            "Actual amount received by the destination account. "
                            "Required only for cross-currency transfers."
                        ),
                    },
                    "settled_currency": {
                        "type": "string",
                        "description": "Destination account currency for settled_amount.",
                    },
                    "description": {"type": "string"},
                    "date": {"type": "string"},
                    "source_account_id": {
                        "type": "string",
                        "description": (
                            "Canonical source account id, or the exact ledger account name "
                            "shown in the bookkeeping schema."
                        ),
                    },
                    "destination_account_id": {
                        "type": "string",
                        "description": (
                            "Canonical destination account id, or the exact ledger account name "
                            "shown in the bookkeeping schema."
                        ),
                    },
                    "category_id": {
                        "type": "string",
                        "description": (
                            "Canonical category id, or the exact ledger category path/name "
                            "shown in the bookkeeping schema."
                        ),
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "Required for expense or income proposals. Include exactly one budget tag: "
                            "Fixed Expenses, Daily Expenses, or Unexpected Expenses "
                            "(aliases: fixed, daily, exceptional; legacy Chinese labels accepted). "
                            "Extra strings are allowed as free-form labels."
                        ),
                    },
                    "memo": {
                        "type": "string",
                        "description": (
                            "1-3 short English sentences for the proposal card Memo (CFO-style): "
                            "what this entry does, assumptions, budget-tag rationale, or what to verify. "
                            "Do not repeat the line-item table."
                        ),
                    },
                },
                "required": [
                    "type",
                    "amount",
                    "description",
                    "date",
                    "source_account_id",
                ],
                "additionalProperties": True,
            },
        ),
        _function_tool(
            name="propose_goal_change",
            description=(
                "Prepare a quantified financial goal proposal for user approval. "
                "Use this after translating a natural-language goal into measurable Quant/deepscan metrics, "
                "for example survival_runway.months >= 5 plus guardrails such as savings_rate >= 20. "
                "The proposal must be reviewed/approved before it creates or updates a goal. "
                "After success, do not repeat goal details in prose—one short line directing the user to the proposal UI is enough."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["create", "update"],
                        "description": "Create a new goal or update an existing goal.",
                    },
                    "goal_id": {
                        "type": "string",
                        "description": "Required when action is update.",
                    },
                    "title": {"type": "string"},
                    "template_id": {
                        "type": "string",
                        "description": (
                            "Optional stable goal template id such as runway_cash_reserve. "
                            "If omitted, the backend derives one from title and metric_id."
                        ),
                    },
                    "status": {
                        "type": "string",
                        "enum": ["draft", "active", "paused", "completed", "archived"],
                    },
                    "priority": {
                        "type": "string",
                        "enum": ["critical", "standard", "aspirational"],
                    },
                    "scope_type": {
                        "type": "string",
                        "enum": ["ledger", "account", "category", "tag", "piggy_bank"],
                    },
                    "scope_ref_id": {"type": "string"},
                    "scope_value": {"type": "string"},
                    "primary_metric": {
                        "type": "object",
                        "properties": {
                            "metric_id": {"type": "string"},
                            "operator": {
                                "type": "string",
                                "enum": ["gte", "lte", "eq"],
                            },
                            "target_value": {"type": "number"},
                            "unit": {"type": "string"},
                            "label": {"type": "string"},
                        },
                        "required": ["metric_id", "operator", "target_value"],
                        "additionalProperties": False,
                    },
                    "guardrails": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "metric_id": {"type": "string"},
                                "operator": {
                                    "type": "string",
                                    "enum": ["gte", "lte", "eq"],
                                },
                                "target_value": {"type": "number"},
                                "unit": {"type": "string"},
                                "label": {"type": "string"},
                                "enabled": {"type": "boolean"},
                            },
                            "required": ["metric_id", "operator", "target_value"],
                            "additionalProperties": False,
                        },
                    },
                    "target_date": {"type": "string"},
                    "linked_piggy_bank_id": {"type": "string"},
                    "metadata": {"type": "object"},
                    "patch": {
                        "type": "object",
                        "description": "Required when action is update; fields to change on the goal.",
                    },
                    "memo": {
                        "type": "string",
                        "description": (
                            "1-3 short sentences explaining how the natural-language goal was quantified "
                            "and what the user should verify before approval."
                        ),
                    },
                },
                "required": ["action"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="budget_get_plan",
            description=(
                "Read-only: fetch the effective monthly global budget plan before proposing any budget change. "
                "Returns total, category allocations, required budget-tag allocations, spent, remaining, "
                "source type, effective source month, and fixed_category_suggestions. Use this to build "
                "complete target snapshots. If fixed_category_suggestions contains housing/住房, treat that "
                "category as fixed and use its suggested_amount directly in scenarios unless the user "
                "explicitly asks to change housing."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "month": {
                        "type": "string",
                        "description": "Target month in YYYY-MM format.",
                    },
                },
                "required": ["month"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_budget_plan",
            description=(
                "Prepare 1-3 complete budget plan scenarios that require explicit user approval before execution. "
                "Call budget_get_plan first and use quant_get_budget_diagnostics when changing category amounts, "
                "then submit each scenario as a full target snapshot: total_amount, complete root-category "
                "allocations, and complete required budget-tag allocations. Do not ask the "
                "user whether the change applies only this month or from this month onward; the approval card forces "
                "that scope choice before posting. Category allocations and tag allocations are independent caps: "
                "each sum must be <= total_amount, but they do not need to equal each other. Category-only changes "
                "should preserve tag_allocations unless the user explicitly asks to change tags. For relative "
                "category adjustments like moving budget from shopping to dining, preserve every current "
                "category allocation returned by budget_get_plan except the explicitly named source/target "
                "categories; never set untargeted categories to 0. Housing/住房 is a fixed category: when "
                "budget_get_plan returns fixed_category_suggestions for it, copy that suggested_amount into "
                "every scenario instead of re-estimating or reducing housing. For flexible categories, use "
                "history distribution semantics: P75 is the suggested target for normal recurring spend, P90 is "
                "the reserve-planning bound, and P95 is tail-risk evidence rather than the default target. Use "
                "SD/CV to separate stable categories from volatile ones; volatile categories should usually "
                "place excess need into buffer instead of permanently raising the target. Explain reserve_hint "
                "= P90 - P75 and buffer_need = max(0, P90 - target) when the diagnostics support it."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "month": {
                        "type": "string",
                        "description": "Target month in YYYY-MM format.",
                    },
                    "memo": {
                        "type": "string",
                        "description": "Short rationale for the proposal group memo.",
                    },
                    "scenarios": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 3,
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "rationale": {"type": "string"},
                                "total_amount": {"type": "number"},
                                "currency": {"type": "string", "default": "HKD"},
                                "allocations": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "category_id": {"type": "string"},
                                            "amount": {"type": "number"},
                                        },
                                        "required": ["category_id", "amount"],
                                        "additionalProperties": False,
                                    },
                                },
                                "tag_allocations": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "tag": {"type": "string"},
                                            "amount": {"type": "number"},
                                        },
                                        "required": ["tag", "amount"],
                                        "additionalProperties": False,
                                    },
                                },
                            },
                            "required": [
                                "title",
                                "total_amount",
                                "allocations",
                                "tag_allocations",
                            ],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["month", "scenarios"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="subscription_search",
            description="Search existing recurring subscriptions before proposing a subscription change.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Optional case-insensitive subscription name/source_url filter.",
                    },
                    "active_only": {
                        "type": "boolean",
                        "default": True,
                        "description": "When true, return only active subscriptions.",
                    },
                },
                "required": [],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_subscription_change",
            description="Prepare subscription create/update/pause/resume/delete proposals that require explicit user approval before execution.",
            parameters={
                "type": "object",
                "properties": {
                    "changes": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 10,
                        "items": {
                            "type": "object",
                            "properties": {
                                "action": {
                                    "type": "string",
                                    "enum": [
                                        "create",
                                        "update",
                                        "pause",
                                        "resume",
                                        "delete",
                                    ],
                                },
                                "subscription_id": {"type": "string"},
                                "patch": {
                                    "type": "object",
                                    "description": "Fields to update for an existing subscription.",
                                },
                                "name": {"type": "string"},
                                "amount": {"type": "number"},
                                "currency": {"type": "string"},
                                "frequency": {
                                    "type": "string",
                                    "enum": [
                                        "weekly",
                                        "monthly",
                                        "quarterly",
                                        "yearly",
                                    ],
                                },
                                "billing_anchor_date": {"type": "string"},
                                "source_url": {
                                    "type": "string",
                                    "maxLength": SUBSCRIPTION_SOURCE_URL_MAX_LENGTH,
                                },
                                "category_id": {"type": "string"},
                                "account_id": {"type": "string"},
                                "tags": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                },
                                "auto_post": {"type": "boolean"},
                                "active": {"type": "boolean"},
                            },
                            "required": ["action"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["changes"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_installment",
            description=(
                "Prepare an installment plan proposal (installment / 分期 / 分期付款; users may typo "
                "this as installation in finance chat) that requires explicit user approval before "
                "execution. Support both manual plan creation and statement-level conversion. "
                "Manual setup needs `name`, `total_amount`, `currency`, `frequency`, "
                "`installments_total`, `installment_amount`, `start_date`, `account_id`, "
                "`category_id`, and `tags`. Do not default currency/frequency/category/tags; ask first. "
                "`next_due_date` is derived from start_date + frequency; do not ask the user for it. "
                "Statement conversion should "
                "carry `conversion_context` plus `settle_date` and `first_due_date`; "
                "`first_payment_date` is optional. Use bank-style preset tenors only: 3 / 6 / 12 / "
                "24. When details are missing, use ask_user_question for every missing installment "
                "intake field, including name, computed amount/date options, and finite account/category/"
                "tag choices. For name, offer sensible title suggestions and rely on the UI custom input "
                "for free-form names. Never ask installment intake fields in a plain-text reply."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "total_amount": {"type": "number"},
                    "currency": {"type": "string", "default": "HKD"},
                    "frequency": {
                        "type": "string",
                        "enum": ["weekly", "monthly", "quarterly", "yearly"],
                    },
                    "installments_total": {
                        "type": "integer",
                        "description": (
                            "Installment tenor in months. Must be one of the bank "
                            "preset values: 3, 6, 12, 24."
                        ),
                    },
                    "installment_amount": {"type": "number"},
                    "start_date": {"type": "string"},
                    "next_due_date": {"type": "string"},
                    "settle_date": {"type": "string"},
                    "first_due_date": {"type": "string"},
                    "first_payment_date": {"type": "string"},
                    "account_id": {"type": "string"},
                    "category_id": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "original_amount": {"type": "number"},
                    "fee_total": {"type": "number"},
                    "fee_per_period": {"type": "number"},
                    "source_transaction_id": {"type": "string"},
                    "conversion_context": {
                        "type": "object",
                        "properties": {
                            "statement_amount": {"type": "number"},
                            "statement_period_start": {"type": "string"},
                            "statement_period_end": {"type": "string"},
                            "statement_note": {"type": "string"},
                        },
                    },
                    "auto_post": {"type": "boolean", "default": False},
                    "exclude_from_budget": {"type": "boolean", "default": False},
                    "exclude_from_ei": {"type": "boolean", "default": False},
                    "notes": {"type": "string"},
                },
                "required": [
                    "name",
                    "total_amount",
                    "currency",
                    "frequency",
                    "installments_total",
                    "installment_amount",
                    "start_date",
                    "account_id",
                    "category_id",
                    "tags",
                ],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_savings_transfer",
            description=(
                "Prepare a savings goal deposit/withdrawal proposal. Always books a ledger "
                "transfer: for add, from_account_id is debited and to_account_id must be a "
                "goal-linked account; for remove, from_account_id must be linked and to_account_id "
                "receives funds."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "piggy_bank_id": {"type": "string"},
                    "amount": {"type": "number"},
                    "direction": {
                        "type": "string",
                        "enum": ["add", "remove"],
                        "default": "add",
                    },
                    "from_account_id": {"type": "string"},
                    "to_account_id": {"type": "string"},
                },
                "required": [
                    "piggy_bank_id",
                    "amount",
                    "from_account_id",
                    "to_account_id",
                ],
                "additionalProperties": False,
            },
        ),
    ]

    async def bookkeeping_suggest_defaults(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        _ = session_id, actor
        query = str(arguments.get("query") or "").strip()
        if not query:
            raise ValueError("query is required")
        raw_tags = arguments.get("tags")
        tag_list: list[str] | None = None
        if isinstance(raw_tags, list):
            tag_list = [
                str(x).strip() for x in raw_tags if x is not None and str(x).strip()
            ]
            if not tag_list:
                tag_list = None
        raw_type = arguments.get("type")
        txn_type: str | None = None
        if isinstance(raw_type, str) and raw_type.strip():
            txn_type = raw_type.strip().lower()
            if txn_type not in ("expense", "income", "transfer"):
                txn_type = None
        svc = BookkeepingDefaultsService()
        return await svc.suggest(
            query=query,
            amount=arguments.get("amount"),
            tags=tag_list,
            transaction_type=txn_type,
        )

    async def _validate_and_build_transaction_entry(
        txn_arguments: dict[str, Any],
    ) -> dict[str, Any]:
        (
            resolved_arguments,
            accounts,
            categories,
        ) = await _resolve_transaction_references(txn_arguments)
        resolved_arguments = _normalize_cross_currency_transfer_settlement(
            resolved_arguments,
            accounts=accounts,
        )
        if float(resolved_arguments.get("amount", 0)) <= 0:
            raise ValueError("amount must be positive")
        account_id = str(resolved_arguments.get("source_account_id") or "")
        if not account_id:
            raise ValueError("source_account_id is required")
        await _assert_account_exists(account_id)
        if resolved_arguments.get("destination_account_id"):
            await _assert_account_exists(
                str(resolved_arguments["destination_account_id"])
            )
        if resolved_arguments.get("category_id"):
            await _assert_category_exists(str(resolved_arguments["category_id"]))
        date.fromisoformat(
            str(
                resolved_arguments.get("date")
                or resolved_arguments.get("transaction_date")
            )
        )
        display_details = _build_transaction_display_details(
            resolved_arguments,
            accounts=accounts,
            categories=categories,
        )
        return {
            "action_type": "create_transaction",
            "payload": dict(resolved_arguments),
            "impact_snapshot": {},
            "summary": str(resolved_arguments.get("description") or "").strip()
            or "Transaction",
            "details": display_details,
        }

    async def _grouped_single_item_result(
        *,
        context: ProposalRuntimeContext,
        action_type: str,
        kind: str,
        title: str,
        group_summary: str,
        item_summary: str,
        tool_summary: str,
        payload: dict[str, Any],
        details: dict[str, Any],
        impact_snapshot: dict[str, Any],
    ) -> dict[str, Any]:
        doc = await proposal_service.create_single_item_group(
            session_id=context.session_id,
            actor=context.actor,
            action_type=action_type,
            kind=kind,
            title=title,
            summary=group_summary,
            item_summary=item_summary,
            payload=payload,
            details=details,
            impact_snapshot=impact_snapshot,
            assign_legacy_id=False,
        )
        return grouped_tool_result(
            document=doc,
            summary=tool_summary,
        )

    async def propose_transactions(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        context = ProposalRuntimeContext(
            session_id=session_id or _current_runtime_context().session_id,
            actor=actor or _current_runtime_context().actor,
        )
        raw_items = arguments.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            raise ValueError("items must be a non-empty array")
        entries: list[dict[str, Any]] = []
        for it in raw_items:
            if not isinstance(it, dict):
                raise ValueError("each item must be an object")
            entries.append(await _validate_and_build_transaction_entry(it))
        n = len(entries)
        title = f"{n} transactions ready" if n > 1 else "1 transaction ready"
        doc = await proposal_service.create_group_transaction_batch(
            session_id=context.session_id,
            actor=context.actor,
            title=title,
            summary=_proposal_group_memo_from_arguments(arguments),
            entries=entries,
            assign_legacy_ids_for_single_item=False,
        )
        summary = (
            f"Prepared {n} transaction proposals"
            if n > 1
            else "Prepared 1 transaction proposal"
        )
        return grouped_tool_result(
            document=doc,
            summary=summary,
        )

    async def propose_transaction(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        context = ProposalRuntimeContext(
            session_id=session_id or _current_runtime_context().session_id,
            actor=actor or _current_runtime_context().actor,
        )
        txn_args = {k: v for k, v in arguments.items() if k != "memo"}
        entry = await _validate_and_build_transaction_entry(txn_args)
        doc = await proposal_service.create_group_transaction_batch(
            session_id=context.session_id,
            actor=context.actor,
            title="1 transaction ready",
            summary=_proposal_group_memo_from_arguments(arguments),
            entries=[entry],
            assign_legacy_ids_for_single_item=False,
        )
        return grouped_tool_result(
            document=doc,
            summary="Create transaction proposal",
        )

    async def budget_get_plan(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        _ = session_id, actor
        month = str(arguments.get("month") or "").strip()
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            raise ValueError("month must use YYYY-MM")
        date.fromisoformat(f"{month}-01")
        repo = LedgerBudgetRepository()
        return await repo.get_plan(month=month)

    async def propose_budget_plan(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        context = ProposalRuntimeContext(
            session_id=session_id or _current_runtime_context().session_id,
            actor=actor or _current_runtime_context().actor,
        )
        month = str(arguments.get("month") or "").strip()
        raw_scenarios = arguments.get("scenarios")
        if not isinstance(raw_scenarios, list) or not raw_scenarios:
            raise ValueError("scenarios must be a non-empty array")
        if len(raw_scenarios) > 3:
            raise ValueError("scenarios may contain at most 3 items")

        scenarios: list[dict[str, Any]] = []
        for raw in raw_scenarios:
            if not isinstance(raw, dict):
                raise ValueError("each scenario must be an object")
            scenarios.append(_normalize_budget_plan_snapshot({**raw, "month": month}))

        entries: list[dict[str, Any]] = []
        repo = LedgerBudgetRepository()
        current_plan = await repo.get_plan(month=month)
        baseline = _budget_plan_baseline_from_plan(current_plan)
        recent_averages: dict[str, Any] = {}
        recent_stats: dict[str, Any] = {}
        get_recent_allocation_averages = getattr(
            repo, "get_recent_allocation_averages", None
        )
        if callable(get_recent_allocation_averages):
            recent_averages = await get_recent_allocation_averages(
                month=month,
                months=3,
            )
        get_recent_allocation_stats = getattr(repo, "get_recent_allocation_stats", None)
        if callable(get_recent_allocation_stats):
            recent_stats = await get_recent_allocation_stats(
                month=month,
                months=6,
            )
        for scenario in scenarios:
            scenario = _merge_budget_plan_snapshot_with_baseline(scenario, baseline)
            details, impact = _budget_plan_display_content(
                scenario,
                baseline=baseline,
                recent_averages=recent_averages,
                recent_stats=recent_stats,
            )
            entries.append(
                {
                    "action_type": "save_budget_plan",
                    "payload": scenario,
                    "impact_snapshot": impact,
                    "summary": str(scenario.get("title") or "Budget plan"),
                    "details": details,
                }
            )

        n = len(entries)
        doc = await proposal_service.create_group(
            session_id=context.session_id,
            actor=context.actor,
            kind="budget_plan",
            title=f"{n} budget plan options ready" if n > 1 else "1 budget plan ready",
            summary=_proposal_group_memo_from_arguments(arguments),
            entries=entries,
            assign_legacy_ids_for_single_item=False,
        )
        return grouped_tool_result(
            document=doc,
            summary=(
                f"Prepared {n} budget plan proposals"
                if n > 1
                else "Prepared 1 budget plan proposal"
            ),
        )

    async def subscription_search(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        _ = session_id, actor
        # Normalization (casefold, scheme/host stripping) happens inside the matcher.
        query = str(arguments.get("query") or "").strip()
        active_only = bool(arguments.get("active_only", True))
        rows = await LedgerSubscriptionRepository().list(active_only=active_only)
        if active_only:
            # Defense-in-depth: do not trust the repo to honour active_only.
            rows = [row for row in rows if row.get("active", True) is not False]
        if query:
            rows = [
                row
                for row in rows
                if _subscription_text_matches_query(row.get("name"), query)
                or _subscription_text_matches_query(row.get("source_url"), query)
            ]
        return {"subscriptions": rows, "count": len(rows)}

    async def _validate_and_build_subscription_change_entry(
        change: dict[str, Any],
    ) -> dict[str, Any]:
        def _subscription_current_summary(row: dict[str, Any]) -> dict[str, Any]:
            summary_fields = (
                "id",
                "name",
                "source_url",
                "amount",
                "currency",
                "frequency",
                "billing_anchor_date",
                "category_id",
                "account_id",
                "tags",
                "auto_post",
                "active",
            )
            return {
                key: _subscription_json_safe_value(row.get(key))
                for key in summary_fields
            }

        async def _existing_subscription_details(
            *,
            action: str,
            subscription_id: str,
            patch: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            current = await LedgerSubscriptionRepository().get_by_id(subscription_id)
            if current is None:
                raise ValueError("Subscription not found")

            # Resolve account/category UUIDs to names so the approval card renders
            # human-readable values (mirrors transaction/installment proposals). Only
            # touch the ledger when there is actually a reference to resolve.
            patch_dict = patch or {}
            needs_rows = bool(
                str(current.get("account_id") or "").strip()
                or str(current.get("category_id") or "").strip()
                or "account_id" in patch_dict
                or "category_id" in patch_dict
            )
            accounts: list[dict[str, Any]] = []
            categories: list[dict[str, Any]] = []
            if needs_rows:
                repo = LedgerTransactionRepository()
                accounts = await repo.get_all_accounts()
                categories = await repo.get_categories()

            def _augment(values: dict[str, Any]) -> dict[str, Any]:
                enriched = dict(values)
                if needs_rows and "account_id" in values:
                    enriched["account_display"] = _account_display_name(
                        str(values.get("account_id") or ""), accounts
                    )
                if needs_rows and "category_id" in values:
                    enriched["category_display"] = _category_display_name(
                        str(values.get("category_id") or ""), categories
                    )
                return enriched

            current_summary = _augment(_subscription_current_summary(current))
            details: dict[str, Any] = {
                "subscription_id": subscription_id,
                "current_subscription": current_summary,
            }
            if action == "update":
                changed_keys = tuple(patch_dict.keys())
                details["before"] = _augment(
                    {
                        key: _subscription_json_safe_value(current.get(key))
                        for key in changed_keys
                    }
                )
                merged = {**current, **patch_dict}
                details["after"] = _augment(
                    {
                        key: _subscription_json_safe_value(merged.get(key))
                        for key in changed_keys
                    }
                )
            elif action in {"pause", "resume"}:
                target_active = action == "resume"
                details["before"] = (
                    {"active": _subscription_json_safe_value(current.get("active"))}
                    if "active" in current
                    else {}
                )
                details["after"] = {"active": target_active}
            elif action == "delete":
                details["before"] = current_summary
                details["after"] = {"deleted": True}
                details["guardrail"] = (
                    "Approval deletes only the subscription plan. It does not delete "
                    "historical transactions or journal entries."
                )
            return details

        action = str(change.get("action") or "").strip()
        if action not in {"create", "update", "pause", "resume", "delete"}:
            raise ValueError(
                "action must be one of create, update, pause, resume, delete"
            )
        if action != "create":
            subscription_id = str(change.get("subscription_id") or "").strip()
            if not subscription_id:
                raise ValueError("subscription_id is required")
            if action == "update" and not isinstance(change.get("patch"), dict):
                raise ValueError("patch is required")
            normalized_patch = None
            if action == "update":
                normalized_patch = _validate_subscription_update_patch(
                    change.get("patch")
                )
                (
                    normalized_patch,
                    _patch_accounts,
                    _patch_categories,
                ) = await _resolve_subscription_references(normalized_patch)
                await _validate_subscription_update_patch_references(normalized_patch)
            payload = {
                key: value
                for key, value in change.items()
                if key in {"subscription_id", "patch"}
            }
            if normalized_patch is not None:
                payload["patch"] = normalized_patch
            # Fail fast on a subscription NAME (a known model failure mode)
            # before the get_by_id lookup, which coerces the id to a UUID and
            # would otherwise raise the cryptic "badly formed hexadecimal UUID
            # string". (Update patch-reference checks above may already touch the
            # DB, so this is not the first DB access — only the first id coercion.)
            if not _is_uuid_reference(subscription_id):
                raise ValueError(
                    "subscription_id must be a subscription UUID from "
                    "subscription_search, not a name"
                )
            summary = f"{action.title()} subscription {subscription_id}"
            details = await _existing_subscription_details(
                action=action,
                subscription_id=subscription_id,
                patch=payload.get("patch")
                if isinstance(payload.get("patch"), dict)
                else None,
            )
            return {
                "action_type": f"{action}_subscription",
                "payload": payload,
                "impact_snapshot": {},
                "summary": summary,
                "details": details,
            }
        payload = {key: value for key, value in change.items() if key != "action"}
        payload, accounts, categories = await _resolve_subscription_references(payload)
        normalized = await _normalize_subscription_payload(payload)
        account_id = str(normalized.get("account_id") or "")
        category_id = str(normalized.get("category_id") or "")
        # _resolve_subscription_references only loads reference rows when it has to
        # match a name; UUID inputs (the common case) leave them empty. Load on
        # demand so the approval card renders names, not raw UUIDs — mirroring the
        # transaction proposal precedent which always resolves display names.
        if (account_id and not accounts) or (category_id and not categories):
            display_repo = LedgerTransactionRepository()
            if account_id and not accounts:
                accounts = await display_repo.get_all_accounts()
            if category_id and not categories:
                categories = await display_repo.get_categories()
        return {
            "action_type": "create_subscription",
            "payload": normalized,
            "impact_snapshot": {"monthly_commitment": normalized.get("amount")},
            "summary": str(normalized.get("name") or "Subscription").strip()
            or "Subscription",
            "details": {
                "name": str(normalized.get("name") or ""),
                "currency": str(normalized.get("currency") or "HKD"),
                "frequency": str(normalized.get("frequency") or "monthly"),
                "billing_anchor_date": str(normalized.get("billing_anchor_date") or ""),
                "account_id": account_id,
                "account_display": _account_display_name(account_id, accounts),
                "category_id": category_id,
                "category_display": _category_display_name(category_id, categories),
                "source_url": normalized.get("source_url"),
            },
        }

    async def propose_subscription_change(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        context = ProposalRuntimeContext(
            session_id=session_id or _current_runtime_context().session_id,
            actor=actor or _current_runtime_context().actor,
        )
        raw_changes = arguments.get("changes")
        if not isinstance(raw_changes, list) or not raw_changes:
            raise ValueError("changes must be a non-empty array")
        if len(raw_changes) > 10:
            raise ValueError("changes must contain at most 10 items")
        entries: list[dict[str, Any]] = []
        for change in raw_changes:
            if not isinstance(change, dict):
                raise ValueError("each subscription change must be an object")
            entries.append(await _validate_and_build_subscription_change_entry(change))

        n = len(entries)
        doc = await proposal_service.create_group(
            session_id=context.session_id,
            actor=context.actor,
            kind="subscription_change",
            title=(
                f"{n} subscription changes ready"
                if n > 1
                else "1 subscription change ready"
            ),
            summary="Review and approve the subscription changes in the proposal card.",
            entries=entries,
            assign_legacy_ids_for_single_item=False,
        )
        return grouped_tool_result(
            document=doc,
            summary=(
                f"Prepared {n} subscription change proposals"
                if n > 1
                else "Prepared 1 subscription change proposal"
            ),
        )

    async def propose_installment(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        context = ProposalRuntimeContext(
            session_id=session_id or _current_runtime_context().session_id,
            actor=actor or _current_runtime_context().actor,
        )
        (
            resolved_arguments,
            _accounts,
            _categories,
        ) = await _resolve_installment_references(arguments)
        if float(resolved_arguments.get("total_amount", 0)) <= 0:
            raise ValueError("total_amount must be positive")
        await _assert_account_exists(str(resolved_arguments.get("account_id") or ""))
        if resolved_arguments.get("category_id"):
            await _assert_category_exists(str(resolved_arguments["category_id"]))
        is_statement_conversion = bool(resolved_arguments.get("conversion_context"))
        if is_statement_conversion:
            date.fromisoformat(str(resolved_arguments["settle_date"]))
            date.fromisoformat(str(resolved_arguments["first_due_date"]))
            if resolved_arguments.get("first_payment_date"):
                date.fromisoformat(str(resolved_arguments["first_payment_date"]))
            action_type = "settle_installment"
            kind = "settle_installment"
            title = "1 installment conversion ready"
            group_summary = "Review and approve the installment conversion in the proposal card."
            tool_summary = "Create installment conversion proposal"
            details = {
                "name": str(resolved_arguments.get("name") or ""),
                "currency": str(resolved_arguments.get("currency") or "HKD"),
                "frequency": str(resolved_arguments.get("frequency") or "monthly"),
                "settle_date": str(resolved_arguments.get("settle_date") or ""),
                "first_due_date": str(resolved_arguments.get("first_due_date") or ""),
                "first_payment_date": str(
                    resolved_arguments.get("first_payment_date") or ""
                ),
                "account_id": str(resolved_arguments.get("account_id") or ""),
                "account_display": _account_display_name(
                    str(resolved_arguments.get("account_id") or ""),
                    _accounts,
                ),
                "category_id": str(resolved_arguments.get("category_id") or ""),
                "category_display": _category_display_name(
                    str(resolved_arguments.get("category_id") or ""),
                    _categories,
                ),
                "conversion_context": dict(
                    resolved_arguments.get("conversion_context") or {}
                ),
            }
        else:
            if not str(resolved_arguments.get("currency") or "").strip():
                raise ValueError("currency is required")
            if not str(resolved_arguments.get("frequency") or "").strip():
                raise ValueError("frequency is required")
            if not str(resolved_arguments.get("category_id") or "").strip():
                raise ValueError("category_id is required")
            await _assert_category_exists(str(resolved_arguments["category_id"]))
            resolved_arguments["tags"] = _normalize_required_installment_tags(
                resolved_arguments.get("tags")
            )
            start_date = date.fromisoformat(str(resolved_arguments["start_date"]))
            if not resolved_arguments.get("next_due_date"):
                resolved_arguments["next_due_date"] = advance_due_date(
                    start_date,
                    str(resolved_arguments.get("frequency") or "monthly"),
                ).isoformat()
            else:
                date.fromisoformat(str(resolved_arguments["next_due_date"]))
            action_type = "create_installment"
            kind = "create_installment"
            title = "1 installment ready"
            group_summary = "Review and approve the installment in the proposal card."
            tool_summary = "Create installment proposal"
            details = {
                "name": str(resolved_arguments.get("name") or ""),
                "currency": str(resolved_arguments.get("currency") or "HKD"),
                "frequency": str(resolved_arguments.get("frequency") or "monthly"),
                "start_date": str(resolved_arguments.get("start_date") or ""),
                "next_due_date": str(resolved_arguments.get("next_due_date") or ""),
                "account_id": str(resolved_arguments.get("account_id") or ""),
                "account_display": _account_display_name(
                    str(resolved_arguments.get("account_id") or ""),
                    _accounts,
                ),
                "category_id": str(resolved_arguments.get("category_id") or ""),
                "category_display": _category_display_name(
                    str(resolved_arguments.get("category_id") or ""),
                    _categories,
                ),
                "tags_display": _format_tags_line(resolved_arguments.get("tags")),
            }
        return await _grouped_single_item_result(
            context=context,
            action_type=action_type,
            kind=kind,
            title=title,
            group_summary=group_summary,
            item_summary=str(resolved_arguments.get("name") or "Installment").strip()
            or "Installment",
            tool_summary=tool_summary,
            payload=dict(resolved_arguments),
            details=details,
            impact_snapshot={"total_amount": resolved_arguments.get("total_amount")},
        )

    async def propose_savings_transfer(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        context = ProposalRuntimeContext(
            session_id=session_id or _current_runtime_context().session_id,
            actor=actor or _current_runtime_context().actor,
        )
        if float(arguments.get("amount", 0)) <= 0:
            raise ValueError("amount must be positive")
        if not str(arguments.get("from_account_id") or "").strip():
            raise ValueError("from_account_id is required")
        if not str(arguments.get("to_account_id") or "").strip():
            raise ValueError("to_account_id is required")
        await _assert_piggy_bank_exists(str(arguments.get("piggy_bank_id") or ""))
        await _assert_account_exists(str(arguments.get("from_account_id") or ""))
        await _assert_account_exists(str(arguments.get("to_account_id") or ""))
        return await _grouped_single_item_result(
            context=context,
            action_type="savings_transfer",
            kind="savings_transfer",
            title="1 savings transfer ready",
            group_summary="Review and approve the savings transfer in the proposal card.",
            item_summary="Savings transfer",
            tool_summary="Create savings transfer proposal",
            payload=dict(arguments),
            details={
                "piggy_bank_id": str(arguments.get("piggy_bank_id") or ""),
                "direction": str(arguments.get("direction") or "add"),
                "from_account_id": str(arguments.get("from_account_id") or ""),
                "to_account_id": str(arguments.get("to_account_id") or ""),
            },
            impact_snapshot={
                "direction": str(arguments.get("direction") or "add"),
                "amount": arguments.get("amount"),
            },
        )

    async def propose_goal_change(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        context = ProposalRuntimeContext(
            session_id=session_id or _current_runtime_context().session_id,
            actor=actor or _current_runtime_context().actor,
        )
        action = str(arguments.get("action") or "create").strip().lower()
        if action not in {"create", "update"}:
            raise ValueError("action must be create or update")

        if action == "create":
            payload = {
                field: arguments[field]
                for field in PROPOSAL_EDITABLE_FIELDS["create_goal"]
                if field in arguments
            }
            payload = await _normalize_create_goal_payload(payload)
            action_type = "create_goal"
            title = "1 goal ready"
            item_summary = str(payload.get("title") or "Goal")
            tool_summary = "Prepared goal proposal"
        else:
            patch = arguments.get("patch")
            if not isinstance(patch, dict):
                patch = {
                    field: arguments[field]
                    for field in PROPOSAL_EDITABLE_FIELDS["create_goal"]
                    if field in arguments
                }
            payload = await _normalize_update_goal_payload(
                {
                    "goal_id": arguments.get("goal_id"),
                    "patch": patch,
                }
            )
            action_type = "update_goal"
            title = "1 goal update ready"
            item_summary = str(
                payload.get("patch", {}).get("title") or "Goal update"
            )
            tool_summary = "Prepared goal update proposal"

        details = await _goal_details_with_snapshot(payload)
        return await _grouped_single_item_result(
            context=context,
            action_type=action_type,
            kind="goal",
            title=title,
            group_summary=_proposal_group_memo_from_arguments(arguments),
            item_summary=item_summary,
            tool_summary=tool_summary,
            payload=payload,
            details=details,
            impact_snapshot={
                "primary_metric": details.get("primary_metric"),
                "status": details.get("status"),
                "priority": details.get("priority"),
            },
        )

    return tools, {
        "bookkeeping_suggest_defaults": bookkeeping_suggest_defaults,
        "budget_get_plan": budget_get_plan,
        "propose_transactions": propose_transactions,
        "propose_transaction": propose_transaction,
        "propose_budget_plan": propose_budget_plan,
        "propose_goal_change": propose_goal_change,
        "subscription_search": subscription_search,
        "propose_subscription_change": propose_subscription_change,
        "propose_installment": propose_installment,
        "propose_savings_transfer": propose_savings_transfer,
    }
