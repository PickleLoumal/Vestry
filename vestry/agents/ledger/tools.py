"""
Proposal-based ledger write tools for the unified Responses agent.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

import structlog
from sqlalchemy import select

from vestry.application.services.bookkeeping_defaults import BookkeepingDefaultsService
from vestry.application.services.credit_card_payment import CreditCardPaymentService
from vestry.application.services.installment_policy import (
    InstallmentAmountBasis,
    InstallmentFeeBasis,
    normalize_installment_terms,
    scheduled_due_date,
    validate_installment_tenor,
)
from vestry.application.services.installments import (
    InstallmentCommand,
    InstallmentLifecycle,
)
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.application.services.proposal_models import grouped_tool_result
from vestry.application.services.proposals import (
    ProposalRevisionContent,
    ProposalService,
)
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.application.services.subscription_icons import resolve_subscription_icon
from vestry.application.services.subscription_schedule_contract import (
    subscription_schedule_tool_schema,
)
from vestry.application.services.transaction_write import TransactionWriteService
from vestry.config import settings
from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.currencies import (
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, CategoryModel
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.repositories.proposal_store import PostgresProposalStore
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.services.credit_card_statements import (
    classify_payment,
    resolve_payment_amount,
)
from vestry.ledger.tag_query import (
    extract_business_tag_from_stored,
    normalize_transaction_tags_for_write,
)
from vestry.presentation.schemas.goals import (
    GoalContributionRequest,
    GoalCreateRequest,
    GoalReleaseRequest,
    GoalResponse,
    GoalUpdateRequest,
)
from vestry.presentation.schemas.subscriptions import (
    SubscriptionCreateRequest,
    SubscriptionMetadataPatch,
    SubscriptionUpdateRequest,
)

logger = structlog.get_logger(__name__)

ProposalToolHandler = Callable[..., Awaitable[dict[str, Any]]]


async def _settings_reporting_currency() -> str:
    return await LedgerRepository().get_reporting_currency()


async def _account_currency(account_id: object) -> str:
    normalized_id = str(account_id or "").strip()
    if not normalized_id:
        raise ValueError("account_id is required before resolving currency")
    accounts = await LedgerTransactionRepository().get_all_accounts()
    account = next(
        (row for row in accounts if str(row.get("id") or "") == normalized_id),
        None,
    )
    currency = str((account or {}).get("currency_code") or "").strip().upper()
    if not currency:
        raise ValueError("account currency is required")
    return currency


_FORBIDDEN_USER_TRANSACTION_FIELDS = frozenset(
    {
        "entry_kind",
        "fx_gain_loss_amount",
        "fx_gain_loss_currency",
        "fx_rate_source",
        "idempotency_key",
        "journal_entry_id",
        "reference_fx_rate",
        "reference_fx_rate_source",
        "request_fingerprint",
        "source_id",
        "source_type",
        "transaction_type",
    }
)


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


async def _assert_category_exists(
    category_id: str,
    *,
    expected_type: str | None = None,
    require_leaf: bool = True,
) -> None:
    try:
        category_uuid = TransactionWriteService()._coerce_uuid(category_id)
    except ValueError:
        raise ValueError(
            f"Category not found: {category_id!r} is not a known category name or id. "
            "Resolve the category to a valid category_id before proposing the change."
        ) from None
    service = TransactionWriteService()
    async with session_scope() as session:
        ledger_id = await service._resolve_ledger_id(session)
        row = await session.get(CategoryModel, category_uuid)
        if row is None or row.ledger_id != ledger_id:
            raise ValueError("Category not found in ledger")
        if expected_type is not None and row.type != expected_type:
            raise ValueError("Category type does not match transaction type")
        if require_leaf:
            child_id = await session.scalar(
                select(CategoryModel.id)
                .where(
                    CategoryModel.ledger_id == ledger_id,
                    CategoryModel.parent_id == row.id,
                )
                .limit(1)
            )
            if child_id is not None:
                raise ValueError("Transactions must use a leaf category")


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


def _account_context(
    account_id: str | None,
    accounts: list[dict[str, Any]],
) -> tuple[str, str]:
    """Return an account's display name and ledger currency without guessing."""

    aid = str(account_id or "").strip()
    if not aid:
        return "", ""
    for row in accounts:
        if str(row.get("id")) == aid:
            name = str(row.get("name") or aid).strip()
            currency = str(row.get("currency_code") or "").strip().upper()
            return name, currency
    return aid, ""


def _account_current_balance(
    account_id: str | None,
    accounts: list[dict[str, Any]],
) -> Decimal | None:
    """Return the tenant-scoped live balance when the account projection exposes it."""

    aid = str(account_id or "").strip()
    for row in accounts:
        if str(row.get("id")) != aid or row.get("current_balance") is None:
            continue
        return Decimal(str(row["current_balance"]))
    return None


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
        "currency": str(resolved.get("currency") or ""),
        "type_display": _transaction_type_display(txn_type),
        "source_account_display": src_name or source_id,
        "destination_account_display": dst_name or dest_id,
        "accounts_display": accounts_line,
        "category_display": category_line,
        "tags_display": tags_line,
        "posting_date_display": date_line,
        "original_amount": resolved.get("amount"),
        "original_currency": str(resolved.get("currency") or ""),
        "settled_amount": resolved.get("settled_amount"),
        "settled_currency": resolved.get("settled_currency"),
        "transfer_fee_amount": resolved.get("fx_fee_amount"),
        "transfer_fee_currency": resolved.get("fx_fee_currency"),
    }


def _normalize_cross_currency_transfer_settlement(
    resolved: dict[str, Any],
    *,
    accounts: list[dict[str, Any]],
) -> dict[str, Any]:
    transaction_type = str(resolved.get("type") or "").strip().lower()
    if transaction_type not in {"expense", "income", "transfer"}:
        raise ValueError("type must be expense, income, or transfer")
    if resolved.get("amount") is None:
        raise ValueError("amount is required")
    if not str(resolved.get("currency") or "").strip():
        raise ValueError("currency is required and must not be inferred")

    source_id = str(resolved.get("source_account_id") or "").strip()
    destination_id = str(resolved.get("destination_account_id") or "").strip()
    accounts_by_id = {str(row.get("id") or ""): row for row in accounts}
    source = accounts_by_id.get(source_id)
    destination = accounts_by_id.get(destination_id)
    source_currency = (
        str(
            (source or {}).get("currency_code")
            or (source or {}).get("currency")
            or resolved.get("currency")
            or ""
        )
        .strip()
        .upper()
    )
    destination_currency = (
        str(
            (destination or {}).get("currency_code")
            or (destination or {}).get("currency")
            or ""
        )
        .strip()
        .upper()
    )

    normalized = dict(resolved)
    if source_currency:
        provided_currency = str(resolved.get("currency") or source_currency).upper()
        if provided_currency != source_currency:
            raise ValueError("currency must match the source account currency")
        normalized["currency"] = source_currency
        normalized["amount"] = float(
            validate_currency_amount_precision(
                Decimal(str(resolved.get("amount"))),
                source_currency,
            )
        )

    if transaction_type != "transfer":
        if (
            resolved.get("fx_fee_amount") is not None
            or resolved.get("fx_fee_currency") is not None
        ):
            raise ValueError("Transfer fee fields are only valid for transfers")
        return normalized

    if not destination_id:
        raise ValueError("destination_account_id is required for a transfer")
    if source_id == destination_id:
        raise ValueError("Transfer source and destination must be different accounts")
    if resolved.get("category_id"):
        raise ValueError("Transfers must not use an expense or income category")

    fee_is_set = resolved.get("fx_fee_amount") is not None
    fee_currency_is_set = resolved.get("fx_fee_currency") is not None
    if fee_currency_is_set and not fee_is_set:
        raise ValueError("fx_fee_currency requires fx_fee_amount")
    if fee_is_set:
        if not source_currency:
            raise ValueError("Transfer fee currency requires a known source account")
        fee_amount = validate_currency_amount_precision(
            Decimal(str(resolved["fx_fee_amount"])),
            source_currency,
        )
        if fee_amount < 0:
            raise ValueError("fx_fee_amount must be non-negative")
        fee_currency = str(resolved.get("fx_fee_currency") or source_currency).upper()
        if fee_currency != source_currency:
            raise ValueError("Transfer fee must use the source account currency")
        normalized["fx_fee_amount"] = float(fee_amount)
        normalized["fx_fee_currency"] = source_currency

    if not source_currency or not destination_currency:
        return normalized
    if source_currency == destination_currency:
        if (
            resolved.get("settled_currency") is not None
            and str(resolved["settled_currency"]).upper() != destination_currency
        ):
            raise ValueError(
                "settled_currency must match the destination account currency"
            )
        if resolved.get("settled_amount") is not None:
            settled_amount = validate_currency_amount_precision(
                Decimal(str(resolved["settled_amount"])),
                destination_currency,
            )
            amount = validate_currency_amount_precision(
                Decimal(str(resolved.get("amount"))),
                source_currency,
            )
            if settled_amount != amount:
                raise ValueError(
                    "Received amount must equal the sent amount for a "
                    "same-currency transfer; record fees separately"
                )
            normalized["settled_amount"] = float(settled_amount)
            normalized["settled_currency"] = destination_currency
        return normalized

    if resolved.get("settled_amount") is None:
        raise ValueError(
            "Cross-currency transfer requires the actual amount received in the "
            "destination account. Call ask_user_question before proposing it."
        )
    settled_amount = validate_currency_amount_precision(
        Decimal(str(resolved["settled_amount"])),
        destination_currency,
    )
    if settled_amount <= 0:
        raise ValueError("settled_amount must be positive")

    settled_currency = (
        str(resolved.get("settled_currency") or destination_currency).strip().upper()
    )
    if settled_currency != destination_currency:
        raise ValueError("settled_currency must match the destination account currency")

    normalized["currency"] = source_currency
    normalized["settled_amount"] = float(settled_amount)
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
    "fx_fee_amount",
    "fx_fee_currency",
    "category_id",
    "source_account_id",
    "destination_account_id",
    "date",
    "transaction_date",
    "type",
    "tags",
)

SUBSCRIPTION_METADATA_EDITABLE_FIELDS: tuple[str, ...] = (
    "name",
    "source_url",
    "amount",
    "currency",
    "category_id",
    "account_id",
    "tags",
    "auto_post",
)
SUBSCRIPTION_CREATE_EDITABLE_FIELDS: tuple[str, ...] = (
    *SUBSCRIPTION_METADATA_EDITABLE_FIELDS,
    "as_of",
    "schedule",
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
    "create_subscription": SUBSCRIPTION_CREATE_EDITABLE_FIELDS,
    "update_subscription": ("patch", "schedule_change"),
    "create_installment": (
        "name",
        "amount_basis",
        "amount",
        "fee_basis",
        "fee_amount",
        "currency",
        "frequency",
        "installments_total",
        "regular_payment_amount",
        "start_date",
        "account_id",
        "category_id",
        "tags",
        "source_transaction_id",
        "auto_post",
        "exclude_from_budget",
        "exclude_from_ei",
        "notes",
    ),
    "create_goal": (
        "title",
        "kind",
        "template_id",
        "status",
        "priority",
        "scope_type",
        "scope_ref_id",
        "scope_value",
        "primary_metric",
        "guardrails",
        "target_date",
        "savings",
        "metadata",
    ),
    "update_goal": ("patch",),
    "contribute_goal_funds": (
        "source_account_id",
        "amount",
        "settled_amount",
        "executed_fx_rate",
        "fx_fee_amount",
    ),
    "release_goal_funds": (
        "destination_account_id",
        "amount",
        "settled_amount",
        "executed_fx_rate",
        "fx_fee_amount",
    ),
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


def _normalize_budget_plan_snapshot(
    payload: dict[str, Any],
    *,
    allow_missing_currency: bool = False,
) -> dict[str, Any]:
    month = str(payload.get("month") or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        raise ValueError("month must use YYYY-MM")
    date.fromisoformat(f"{month}-01")
    total_amount = _budget_plan_amount(
        payload.get("total_amount"), field="total_amount"
    )
    currency = str(payload.get("currency") or "").strip().upper()
    # The propose path validates structure first and fills a missing currency
    # from the ledger reporting currency afterwards, so structural errors
    # surface without any database access.
    if currency or not allow_missing_currency:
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
        "currency": str(plan.get("currency") or ""),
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
        "currency": str(payload.get("currency") or ""),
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
            "currency": str(payload.get("currency") or ""),
            "schedule": _subscription_json_safe_value(payload.get("schedule")),
            "as_of": str(payload.get("as_of") or ""),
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
            "schedule_change": _subscription_json_safe_value(
                payload.get("schedule_change")
            ),
            "as_of": str(payload.get("as_of") or ""),
            "expected_version": payload.get("expected_version"),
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
            "currency": str(payload.get("currency") or ""),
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
    savings = source.get("savings")
    savings_details = None
    if isinstance(savings, dict):
        initial = savings.get("initial_contribution")
        savings_details = {
            "funding_mode": str(savings.get("funding_mode") or ""),
            "existing_account_id": savings.get("existing_account_id"),
            "currency": savings.get("currency"),
            "target_amount": savings.get("target_amount"),
            "initial_contribution": (
                {
                    "source_account_id": initial.get("source_account_id"),
                    "amount": initial.get("amount"),
                    "settled_amount": initial.get("settled_amount"),
                    "executed_fx_rate": initial.get("executed_fx_rate"),
                }
                if isinstance(initial, dict)
                else None
            ),
        }
    guardrails = [
        _goal_metric_target_display(item)
        for item in source.get("guardrails") or []
        if isinstance(item, dict)
    ]
    return {
        "title": str(source.get("title") or ""),
        "kind": str(
            source.get("kind")
            or ("savings" if savings_details is not None else "quantified")
        ),
        "status": str(source.get("status") or ""),
        "priority": str(source.get("priority") or ""),
        "scope_type": str(source.get("scope_type") or ""),
        "scope_ref_id": source.get("scope_ref_id"),
        "scope_value": source.get("scope_value"),
        "primary_metric": _goal_metric_target_display(source.get("primary_metric")),
        "guardrails": guardrails,
        "target_date": source.get("target_date"),
        "savings": savings_details,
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
    except Exception as exc:  # snapshot is best-effort and never fatal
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
    savings = details.get("savings")
    if isinstance(savings, dict):
        goal_id = str(payload.get("goal_id") or "").strip()
        if goal_id:
            existing_goal = await LedgerGoalRepository().get_by_id(goal_id)
            if existing_goal is None:
                raise ValueError("Goal not found")
            existing_savings = existing_goal.get("savings")
            if existing_goal.get("kind") != "savings" or not isinstance(
                existing_savings,
                dict,
            ):
                raise ValueError("Only savings Goals accept a savings update")
            funding_account = dict(existing_savings.get("funding_account") or {})
            funding_currency = str(funding_account.get("currency_code") or "").upper()
            if not funding_account.get("id") or not funding_currency:
                raise ValueError("Savings Goal funding account is unavailable")
            details["title"] = str(
                details.get("title") or existing_goal.get("title") or goal_id
            )
            details["kind"] = "savings"
            savings["funding_mode"] = str(existing_savings.get("funding_mode") or "")
            savings["funding_account_display"] = str(
                funding_account.get("name") or details["title"]
            )
            savings["funding_account_currency"] = funding_currency
            savings["currency"] = funding_currency
            if savings["funding_mode"] == "existing":
                savings["existing_account_id"] = str(funding_account["id"])

        existing_id = str(savings.get("existing_account_id") or "")
        initial = savings.get("initial_contribution")
        accounts = (
            await LedgerTransactionRepository().get_all_accounts()
            if (existing_id and not goal_id) or isinstance(initial, dict)
            else []
        )
        existing_display, existing_currency = _account_context(existing_id, accounts)
        if existing_id and not goal_id:
            if not existing_currency:
                raise ValueError("Savings Goal funding account not found")
            savings["funding_account_display"] = existing_display
            savings["funding_account_currency"] = existing_currency

        if isinstance(initial, dict):
            source_display, source_currency = _account_context(
                str(initial.get("source_account_id") or ""),
                accounts,
            )
            if not source_currency:
                raise ValueError("Initial contribution source account not found")
            initial["source_account_display"] = source_display
            initial["source_currency"] = source_currency
            initial["destination_account_display"] = str(
                details.get("title") or "Goal account"
            )
            initial["destination_currency"] = str(
                savings.get("currency") or existing_currency
            ).upper()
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
            "kind": details.get("kind"),
            "primary_metric": details.get("primary_metric"),
            "target_amount": (details.get("savings") or {}).get("target_amount"),
            "status": details.get("status"),
            "priority": details.get("priority"),
        },
    )


async def _goal_funds_details(
    payload: dict[str, Any],
    *,
    action: str,
) -> dict[str, Any]:
    goal_id = str(payload.get("goal_id") or "")
    goal = await LedgerGoalRepository().get_by_id(goal_id)
    if goal is None or goal.get("kind") != "savings" or not goal.get("savings"):
        raise ValueError("Savings Goal not found")
    if str(goal.get("status") or "") == "archived":
        raise ValueError("Goal is not an active savings Goal")

    accounts = await LedgerTransactionRepository().get_all_accounts()
    savings = dict(goal["savings"])
    funding_account = dict(savings.get("funding_account") or {})
    funding_id = str(funding_account.get("id") or "")
    funding_display = str(
        funding_account.get("name") or goal.get("title") or funding_id
    )
    funding_currency = str(funding_account.get("currency_code") or "").upper()
    if not funding_id or not funding_currency:
        raise ValueError("Savings Goal funding account is unavailable")

    if action == "contribute":
        source_id = str(payload.get("source_account_id") or "")
        destination_id = funding_id
        source_display, source_currency = _account_context(source_id, accounts)
        if not source_currency:
            raise ValueError("Contribution source account not found")
        source_available_balance = _account_current_balance(source_id, accounts)
        destination_display = funding_display
        destination_currency = funding_currency
    else:
        source_id = funding_id
        destination_id = str(payload.get("destination_account_id") or "")
        source_display = funding_display
        source_currency = funding_currency
        source_available_balance = (
            Decimal(str(funding_account["current_balance"]))
            if funding_account.get("current_balance") is not None
            else None
        )
        destination_display, destination_currency = _account_context(
            destination_id,
            accounts,
        )
        if not destination_currency:
            raise ValueError("Release destination account not found")

    return {
        "goal_id": goal_id,
        "goal_display": str(goal.get("title") or goal_id),
        "action": action,
        "source_account_id": source_id,
        "source_account_display": source_display,
        "source_currency": source_currency,
        "source_available_balance": (
            float(source_available_balance)
            if source_available_balance is not None
            else None
        ),
        "destination_account_id": destination_id,
        "destination_account_display": destination_display,
        "destination_currency": destination_currency,
        "amount": payload.get("amount"),
        "settled_amount": payload.get("settled_amount"),
        "executed_fx_rate": payload.get("executed_fx_rate"),
        "fx_fee_amount": payload.get("fx_fee_amount"),
        "fx_fee_currency": payload.get("fx_fee_currency"),
    }


def _normalize_goal_proposal_fee(
    payload: dict[str, Any],
    *,
    debit_currency: str,
) -> None:
    amount_is_set = payload.get("fx_fee_amount") is not None
    currency_is_set = payload.get("fx_fee_currency") is not None
    if amount_is_set != currency_is_set:
        raise ValueError("fx_fee_amount and fx_fee_currency must be provided together")
    if not amount_is_set:
        return

    normalized_currency = str(payload["fx_fee_currency"]).upper()
    if normalized_currency != debit_currency:
        raise ValueError("FX fee must use the debited account currency")
    amount = validate_currency_amount_precision(
        Decimal(str(payload["fx_fee_amount"])),
        debit_currency,
    )
    payload["fx_fee_amount"] = float(amount)
    payload["fx_fee_currency"] = normalized_currency


async def _freeze_goal_funds_quote(
    payload: dict[str, Any],
    *,
    action: str,
    resolved_details: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve tenant-scoped currencies and freeze any FX settlement in a proposal."""

    details = (
        dict(resolved_details)
        if resolved_details is not None
        else await _goal_funds_details(payload, action=action)
    )
    source_currency = str(details["source_currency"]).upper()
    destination_currency = str(details["destination_currency"]).upper()
    amount = validate_currency_amount_precision(
        Decimal(str(payload.get("amount"))),
        source_currency,
    )
    if amount <= 0:
        raise ValueError("Goal transfer amount must be positive")

    normalized = dict(payload)
    normalized["amount"] = float(amount)
    _normalize_goal_proposal_fee(
        normalized,
        debit_currency=source_currency,
    )
    source_available_balance = details.get("source_available_balance")
    if source_available_balance is not None:
        fee_amount = Decimal(str(normalized.get("fx_fee_amount") or 0))
        if amount + fee_amount > Decimal(str(source_available_balance)):
            raise ValueError("Insufficient funds in the debited account")
    quote_date = ledger_business_date()
    is_cross_currency = source_currency != destination_currency
    system_rate = Decimal("1")
    system_settlement = amount
    settlement_source = "identity"

    if is_cross_currency:
        system_rate = await LedgerFxService().get_rate(
            source_currency,
            destination_currency,
            as_of=quote_date,
        )
        if system_rate <= 0:
            raise ValueError("FX rate must be positive")
        system_settlement = quantize_currency_amount(
            amount * system_rate,
            destination_currency,
        )

        provided_settlement = payload.get("settled_amount")
        provided_rate = payload.get("executed_fx_rate")
        if provided_settlement is None:
            execution_rate = (
                Decimal(str(provided_rate))
                if provided_rate is not None
                else system_rate
            )
            settled_amount = quantize_currency_amount(
                amount * execution_rate,
                destination_currency,
            )
            normalized["settled_amount"] = float(settled_amount)
            normalized["executed_fx_rate"] = float(execution_rate)
            settlement_source = (
                "user_rate_override" if provided_rate is not None else "system_quote"
            )
        else:
            settled_amount = validate_currency_amount_precision(
                Decimal(str(provided_settlement)),
                destination_currency,
            )
            if settled_amount <= 0:
                raise ValueError("settled_amount must be positive")
            normalized["settled_amount"] = float(settled_amount)
            if provided_rate is not None:
                expected_settlement = quantize_currency_amount(
                    amount * Decimal(str(provided_rate)),
                    destination_currency,
                )
                if expected_settlement != settled_amount:
                    raise ValueError("executed_fx_rate does not match settled_amount")
            normalized["executed_fx_rate"] = float(
                (settled_amount / amount).quantize(Decimal("0.0000000001"))
            )
            settlement_source = "user_settlement_override"
    else:
        normalized.pop("settled_amount", None)
        normalized.pop("executed_fx_rate", None)

    details.update(
        {
            "amount": normalized["amount"],
            "settled_amount": normalized.get("settled_amount"),
            "executed_fx_rate": normalized.get("executed_fx_rate"),
            "system_fx_rate": float(system_rate),
            "system_settled_amount": float(system_settlement),
            "is_cross_currency": is_cross_currency,
            "fx_quote_date": quote_date.isoformat(),
            "settlement_source": settlement_source,
            "fx_fee_amount": normalized.get("fx_fee_amount"),
            "fx_fee_currency": normalized.get("fx_fee_currency"),
        }
    )
    return normalized, details


async def _goal_contribution_revision_content(
    payload: dict[str, Any],
    previous_revision,
) -> ProposalRevisionContent:
    details = await _goal_funds_details(payload, action="contribute")
    return ProposalRevisionContent(
        summary=previous_revision.summary or "Contribute to Goal",
        details=details,
        impact_snapshot={"action": "contribute", "amount": payload.get("amount")},
    )


async def _goal_release_revision_content(
    payload: dict[str, Any],
    previous_revision,
) -> ProposalRevisionContent:
    details = await _goal_funds_details(payload, action="release")
    return ProposalRevisionContent(
        summary=previous_revision.summary or "Release from Goal",
        details=details,
        impact_snapshot={"action": "release", "amount": payload.get("amount")},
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
    if not str(resolved_arguments.get("currency") or "").strip():
        resolved_arguments["currency"] = await _account_currency(account_id)
    if resolved_arguments.get("destination_account_id"):
        await _assert_account_exists(str(resolved_arguments["destination_account_id"]))
    if resolved_arguments.get("category_id"):
        await _assert_category_exists(
            str(resolved_arguments["category_id"]),
            expected_type=(
                "income"
                if str(resolved_arguments.get("type") or "").lower() == "income"
                else "expense"
            ),
            require_leaf=False,
        )
    date.fromisoformat(
        str(
            resolved_arguments.get("date") or resolved_arguments.get("transaction_date")
        )
    )
    return dict(resolved_arguments)


async def _normalize_budget_plan_payload(payload: dict[str, Any]) -> dict[str, Any]:
    with_currency = dict(payload)
    if not str(with_currency.get("currency") or "").strip():
        with_currency["currency"] = await _settings_reporting_currency()
    normalized = _normalize_budget_plan_snapshot(with_currency)
    scope = str(payload.get("scope") or "").strip()
    if scope not in {"this_month", "from_month"}:
        raise ValueError("scope is required before approving a budget plan")
    normalized["scope"] = scope
    for key in ("_base_source_revision", "_scope_fingerprint", "_as_of"):
        value = str(payload.get(key) or "").strip()
        if value:
            normalized[key] = value
    return normalized


async def _normalize_subscription_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not str(payload.get("name") or "").strip():
        raise ValueError("name is required")
    if float(payload.get("amount", 0)) <= 0:
        raise ValueError("amount must be positive")
    if not str(payload.get("account_id") or "").strip():
        raise ValueError("account_id is required")
    await _assert_account_exists(str(payload.get("account_id") or ""))
    if not str(payload.get("category_id") or "").strip():
        raise ValueError("category_id is required")
    await _assert_category_exists(
        str(payload["category_id"]),
        expected_type="expense",
    )
    if not isinstance(payload.get("schedule"), dict):
        raise ValueError("schedule is required")
    if not payload.get("as_of"):
        raise ValueError("as_of is required")
    if "tags" not in payload:
        raise ValueError("tags is required")
    if not isinstance(payload.get("tags"), list):
        raise ValueError("tags must be an array")
    if "auto_post" not in payload:
        raise ValueError("auto_post is required")
    normalized = dict(payload)
    if not str(normalized.get("currency") or "").strip():
        normalized["currency"] = await _account_currency(normalized.get("account_id"))
    if "source_url" in normalized:
        normalized["source_url"] = _normalize_subscription_source_url(
            normalized["source_url"]
        )
    request = SubscriptionCreateRequest.model_validate(normalized)
    return request.model_dump(mode="json")


async def _normalize_update_subscription_payload(
    payload: dict[str, Any],
) -> dict[str, Any]:
    subscription_id = str(payload.get("subscription_id") or "").strip()
    if not subscription_id:
        raise ValueError("subscription_id is required")
    request = SubscriptionUpdateRequest.model_validate(
        {
            "expected_version": payload.get("expected_version"),
            "as_of": payload.get("as_of"),
            "patch": payload.get("patch"),
            "schedule_change": payload.get("schedule_change"),
        }
    )
    patch = request.patch.model_dump(exclude_unset=True) if request.patch else None
    if patch:
        await _validate_subscription_update_patch_references(patch)
    return {
        "subscription_id": subscription_id,
        **request.model_dump(mode="json", exclude_none=True),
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
    patch = SubscriptionMetadataPatch.model_validate(raw_patch).model_dump(
        exclude_unset=True
    )
    if not patch:
        raise ValueError("patch must be non-empty")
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
        await _assert_category_exists(
            str(patch["category_id"]),
            expected_type="expense",
        )


def _normalize_installment_amounts(payload: dict[str, Any]) -> dict[str, Any]:
    """Resolve one explicit source amount into the persisted cash contract."""

    installments_total = validate_installment_tenor(int(payload["installments_total"]))
    if payload.get("amount_basis") is not None:
        amount_basis = InstallmentAmountBasis(str(payload["amount_basis"]))
        if payload.get("amount") is None:
            raise ValueError("amount is required")
        amount = payload["amount"]
        asserted_regular_payment = payload.get("regular_payment_amount")
    else:
        if payload.get("total_amount") is None:
            raise ValueError("amount_basis and amount are required")
        if payload.get("original_amount") is not None:
            amount_basis = InstallmentAmountBasis.PRINCIPAL_TOTAL
            amount = payload["original_amount"]
        else:
            amount_basis = InstallmentAmountBasis.REPAYMENT_TOTAL
            amount = payload["total_amount"]
        asserted_regular_payment = payload.get("installment_amount")

    if payload.get("fee_basis") is not None:
        fee_basis = InstallmentFeeBasis(str(payload["fee_basis"]))
        fee_amount = payload.get("fee_amount")
    elif payload.get("fee_total") is not None:
        fee_basis = InstallmentFeeBasis.TOTAL
        fee_amount = payload["fee_total"]
    elif payload.get("fee_per_period") is not None:
        fee_basis = InstallmentFeeBasis.PER_PERIOD
        fee_amount = payload["fee_per_period"]
    else:
        fee_basis = InstallmentFeeBasis.NONE
        fee_amount = None

    contract = normalize_installment_terms(
        amount_basis=amount_basis,
        amount=amount,
        installments_total=installments_total,
        fee_basis=fee_basis,
        fee_amount=(Decimal(str(fee_amount)) if fee_amount is not None else None),
        currency=str(payload["currency"]),
        regular_payment_amount=(
            Decimal(str(asserted_regular_payment))
            if asserted_regular_payment is not None
            else None
        ),
    )
    if (
        payload.get("total_amount") is not None
        and Decimal(str(payload["total_amount"])) != contract.total_amount
    ):
        raise ValueError("total_amount conflicts with the normalized contract")
    return {
        **payload,
        "amount_basis": amount_basis.value,
        "amount": float(Decimal(str(amount))),
        "fee_basis": fee_basis.value,
        "fee_amount": (
            float(Decimal(str(fee_amount))) if fee_amount is not None else None
        ),
        "total_amount": float(contract.total_amount),
        "original_amount": float(contract.original_amount),
        "installment_amount": float(contract.installment_amount),
        "fee_total": float(contract.fee_total),
        "fee_per_period": float(contract.fee_per_period),
    }


async def _normalize_installment_payload(payload: dict[str, Any]) -> dict[str, Any]:
    payload = dict(payload)
    if not payload.get("start_date") and payload.get("first_due_date"):
        # Read-only compatibility for proposal snapshots created before the
        # canonical lifecycle; no current tool schema exposes first_due_date.
        payload["start_date"] = payload["first_due_date"]
    payload.pop("settle_date", None)
    payload.pop("first_due_date", None)
    if not str(payload.get("currency") or "").strip():
        payload["currency"] = await _account_currency(payload.get("account_id"))
    if not str(payload.get("frequency") or "").strip():
        raise ValueError("frequency is required")
    await _assert_account_exists(str(payload.get("account_id") or ""))
    is_statement_conversion = bool(payload.get("conversion_context"))
    if (
        not is_statement_conversion
        and not str(payload.get("category_id") or "").strip()
    ):
        raise ValueError("category_id is required")
    if str(payload.get("category_id") or "").strip():
        await _assert_category_exists(
            str(payload["category_id"]),
            expected_type="expense",
        )
    date.fromisoformat(str(payload["start_date"]))
    normalized = _normalize_installment_amounts(payload)
    source_already_recorded = (
        bool(payload.get("source_transaction_id")) or is_statement_conversion
    )
    normalized.update(
        {
            "tags": (
                _normalize_required_installment_tags(payload.get("tags"))
                if not is_statement_conversion
                else list(payload.get("tags") or [])
            ),
            # A linked source transaction already represents the purchase.
            # Unlinked manual plans still need their scheduled payments to
            # contribute to budget and expense/income reporting.
            "exclude_from_budget": source_already_recorded,
            "exclude_from_ei": source_already_recorded,
            "origin": (
                "statement_conversion"
                if is_statement_conversion
                else str(payload.get("origin") or "conversation")
            ),
            "idempotency_key": str(
                payload.get("idempotency_key")
                or f"proposal:installment:{uuid.uuid4().hex}"
            ),
        }
    )
    first_due_date = date.fromisoformat(str(normalized["start_date"]))
    payment_number = int(normalized.get("installments_paid") or 0) + 1
    derived_next_due_date = scheduled_due_date(
        anchor_date=first_due_date,
        frequency=str(normalized["frequency"]),
        payment_number=payment_number,
    )
    if (
        normalized.get("next_due_date")
        and date.fromisoformat(str(normalized["next_due_date"]))
        != derived_next_due_date
    ):
        raise ValueError(
            "next_due_date is derived from start_date and installments_paid"
        )
    normalized["next_due_date"] = derived_next_due_date.isoformat()
    InstallmentCommand.from_mapping(normalized)
    return normalized


async def _normalize_create_goal_payload(payload: dict[str, Any]) -> dict[str, Any]:
    normalized = GoalCreateRequest.model_validate(payload).model_dump(mode="json")
    savings = normalized.get("savings")
    if not isinstance(savings, dict) or savings.get("funding_mode") != "virtual":
        return normalized
    initial = savings.get("initial_contribution")
    if not isinstance(initial, dict):
        return normalized

    accounts = await LedgerTransactionRepository().get_all_accounts()
    _source_display, source_currency = _account_context(
        str(initial.get("source_account_id") or ""),
        accounts,
    )
    if not source_currency:
        raise ValueError("Initial contribution source account not found")
    destination_currency = str(savings.get("currency") or "").upper()
    amount = validate_currency_amount_precision(
        Decimal(str(initial.get("amount"))),
        source_currency,
    )
    initial["amount"] = float(amount)
    _normalize_goal_proposal_fee(
        initial,
        debit_currency=source_currency,
    )
    source_available_balance = _account_current_balance(
        str(initial.get("source_account_id") or ""),
        accounts,
    )
    if source_available_balance is not None:
        fee_amount = Decimal(str(initial.get("fx_fee_amount") or 0))
        if amount + fee_amount > source_available_balance:
            raise ValueError("Insufficient funds in the debited account")
    if source_currency == destination_currency:
        initial.pop("settled_amount", None)
        initial.pop("executed_fx_rate", None)
        return normalized

    provided_settlement = initial.get("settled_amount")
    if provided_settlement is not None:
        settled_amount = validate_currency_amount_precision(
            Decimal(str(provided_settlement)),
            destination_currency,
        )
        initial["settled_amount"] = float(settled_amount)
        provided_rate = initial.get("executed_fx_rate")
        if provided_rate is not None:
            expected_settlement = quantize_currency_amount(
                amount * Decimal(str(provided_rate)),
                destination_currency,
            )
            if expected_settlement != settled_amount:
                raise ValueError("executed_fx_rate does not match settled_amount")
        initial["executed_fx_rate"] = float(
            (settled_amount / amount).quantize(Decimal("0.0000000001"))
        )
        return normalized

    provided_rate = initial.get("executed_fx_rate")
    rate = (
        Decimal(str(provided_rate))
        if provided_rate is not None
        else await LedgerFxService().get_rate(
            source_currency,
            destination_currency,
            as_of=ledger_business_date(),
        )
    )
    if rate <= 0:
        raise ValueError("FX rate must be positive")
    initial["executed_fx_rate"] = float(rate)
    initial["settled_amount"] = float(
        quantize_currency_amount(amount * rate, destination_currency)
    )
    return normalized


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


async def _normalize_goal_contribution_payload(
    payload: dict[str, Any],
) -> dict[str, Any]:
    goal_id = str(payload.get("goal_id") or "").strip()
    if not goal_id:
        raise ValueError("goal_id is required")
    request = GoalContributionRequest.model_validate(
        {key: value for key, value in payload.items() if key != "goal_id"}
    )
    return {"goal_id": goal_id, **request.model_dump(mode="json")}


async def _normalize_goal_release_payload(payload: dict[str, Any]) -> dict[str, Any]:
    goal_id = str(payload.get("goal_id") or "").strip()
    if not goal_id:
        raise ValueError("goal_id is required")
    request = GoalReleaseRequest.model_validate(
        {key: value for key, value in payload.items() if key != "goal_id"}
    )
    return {"goal_id": goal_id, **request.model_dump(mode="json")}


async def _normalize_create_goal_patched_payload(
    payload: dict[str, Any],
    previous_payload: dict[str, Any],
    patch: dict[str, Any],
) -> dict[str, Any]:
    """Refresh a virtual Goal's initial FX quote when its transfer basis changes."""

    normalized = deepcopy(payload)
    savings = normalized.get("savings")
    if not isinstance(savings, dict) or savings.get("funding_mode") != "virtual":
        return await _normalize_create_goal_payload(normalized)
    initial = savings.get("initial_contribution")
    if not isinstance(initial, dict):
        return await _normalize_create_goal_payload(normalized)

    accounts = await LedgerTransactionRepository().get_all_accounts()
    _source_display, source_currency = _account_context(
        str(initial.get("source_account_id") or ""),
        accounts,
    )
    if not source_currency:
        raise ValueError("Initial contribution source account not found")
    if initial.get("fx_fee_amount") is None:
        initial.pop("fx_fee_currency", None)
    else:
        initial["fx_fee_currency"] = source_currency

    previous_savings = previous_payload.get("savings")
    previous_savings = previous_savings if isinstance(previous_savings, dict) else {}
    previous_initial = previous_savings.get("initial_contribution")
    previous_initial = previous_initial if isinstance(previous_initial, dict) else {}
    quote_basis_changed = (
        str(previous_savings.get("funding_mode") or "")
        != str(savings.get("funding_mode") or "")
        or str(previous_savings.get("currency") or "").upper()
        != str(savings.get("currency") or "").upper()
        or previous_initial.get("source_account_id") != initial.get("source_account_id")
        or previous_initial.get("amount") != initial.get("amount")
    )
    patch_savings = patch.get("savings")
    patch_savings = patch_savings if isinstance(patch_savings, dict) else {}
    patch_initial = patch_savings.get("initial_contribution")
    patch_initial = patch_initial if isinstance(patch_initial, dict) else {}
    settlement_provided = (
        "settled_amount" in patch_initial
        and patch_initial.get("settled_amount") is not None
    )
    rate_provided = (
        "executed_fx_rate" in patch_initial
        and patch_initial.get("executed_fx_rate") is not None
    )
    if quote_basis_changed:
        if not settlement_provided and not rate_provided:
            initial.pop("settled_amount", None)
            initial.pop("executed_fx_rate", None)
        elif settlement_provided and not rate_provided:
            initial.pop("executed_fx_rate", None)
        elif rate_provided and not settlement_provided:
            initial.pop("settled_amount", None)
    else:
        settlement_changed = previous_initial.get("settled_amount") != initial.get(
            "settled_amount"
        )
        rate_changed = previous_initial.get("executed_fx_rate") != initial.get(
            "executed_fx_rate"
        )
        if settlement_changed and not rate_changed:
            initial.pop("executed_fx_rate", None)
        elif rate_changed and not settlement_changed:
            initial.pop("settled_amount", None)

    return await _normalize_create_goal_payload(normalized)


async def _normalize_goal_funds_patched_payload(
    payload: dict[str, Any],
    _previous_payload: dict[str, Any],
    patch: dict[str, Any],
    *,
    action: str,
) -> dict[str, Any]:
    """Re-resolve Goal/account context and freeze a coherent edited transfer."""

    normalized = deepcopy(payload)
    details = await _goal_funds_details(normalized, action=action)
    debit_currency = str(details["source_currency"]).upper()
    if normalized.get("fx_fee_amount") is None:
        normalized.pop("fx_fee_currency", None)
    else:
        normalized["fx_fee_currency"] = debit_currency

    account_field = (
        "source_account_id" if action == "contribute" else "destination_account_id"
    )
    basis_edited = "amount" in patch or account_field in patch
    settlement_touched = "settled_amount" in patch
    rate_touched = "executed_fx_rate" in patch
    settlement_edited = settlement_touched and patch.get("settled_amount") is not None
    rate_edited = rate_touched and patch.get("executed_fx_rate") is not None
    if basis_edited and not settlement_edited and not rate_edited:
        normalized.pop("settled_amount", None)
        normalized.pop("executed_fx_rate", None)
    elif settlement_edited and not rate_edited:
        normalized.pop("executed_fx_rate", None)
    elif rate_edited and not settlement_edited:
        normalized.pop("settled_amount", None)
    elif (
        not settlement_edited
        and not rate_edited
        and (settlement_touched or rate_touched)
    ):
        normalized.pop("settled_amount", None)
        normalized.pop("executed_fx_rate", None)

    if action == "contribute":
        normalized = await _normalize_goal_contribution_payload(normalized)
    else:
        normalized = await _normalize_goal_release_payload(normalized)
    normalized, _details = await _freeze_goal_funds_quote(
        normalized,
        action=action,
        resolved_details=details,
    )
    return normalized


async def _normalize_goal_contribution_patched_payload(
    payload: dict[str, Any],
    previous_payload: dict[str, Any],
    patch: dict[str, Any],
) -> dict[str, Any]:
    return await _normalize_goal_funds_patched_payload(
        payload,
        previous_payload,
        patch,
        action="contribute",
    )


async def _normalize_goal_release_patched_payload(
    payload: dict[str, Any],
    previous_payload: dict[str, Any],
    patch: dict[str, Any],
) -> dict[str, Any]:
    return await _normalize_goal_funds_patched_payload(
        payload,
        previous_payload,
        patch,
        action="release",
    )


def create_default_proposal_service() -> ProposalService:
    async def _create_transaction(payload: dict[str, Any]) -> dict[str, Any]:
        service = TransactionWriteService()
        return await service.create_transaction(dict(payload))

    async def _save_budget_plan(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerBudgetRepository()
        source_revision = str(payload.get("_base_source_revision") or "").strip()
        scope_fingerprint = str(payload.get("_scope_fingerprint") or "").strip()
        raw_as_of = str(payload.get("_as_of") or "").strip()
        if not source_revision or not scope_fingerprint or not raw_as_of:
            raise ValueError(
                "legacy budget proposal lacks source provenance; create a fresh proposal"
            )
        return await repo.save_plan_if_revision(
            scope=str(payload["scope"]),
            month=str(payload["month"]),
            total_amount=float(payload["total_amount"]),
            currency=str(payload.get("currency") or ""),
            expected_source_revision=source_revision,
            expected_scope_fingerprint=scope_fingerprint,
            as_of_date=date.fromisoformat(raw_as_of),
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
            currency=str(payload.get("currency") or ""),
            schedule=dict(payload["schedule"]),
            category_id=(
                str(payload["category_id"])
                if payload.get("category_id") is not None
                else None
            ),
            account_id=str(payload["account_id"]),
            tags=list(payload.get("tags") or []),
            auto_post=bool(payload.get("auto_post", False)),
            as_of=date.fromisoformat(str(payload["as_of"])),
        )

    async def _subscription_update_patch(payload: dict[str, Any]) -> dict[str, Any]:
        if payload.get("patch") is None:
            return {}
        patch = _validate_subscription_update_patch(payload.get("patch"))
        await _validate_subscription_update_patch_references(patch)
        if "amount" in patch:
            patch["amount"] = Decimal(str(patch["amount"]))
        return patch

    async def _update_subscription(payload: dict[str, Any]) -> dict[str, Any]:
        subscription_id = str(payload["subscription_id"])
        repo = LedgerSubscriptionRepository()
        patch = await _subscription_update_patch(payload)
        as_of = date.fromisoformat(str(payload["as_of"]))
        if "name" in patch or "source_url" in patch:
            existing = await repo.get_by_id(subscription_id, as_of=as_of)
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
        result = await repo.update(
            subscription_id,
            expected_version=int(payload["expected_version"]),
            as_of=as_of,
            patch=patch,
            schedule_change=(
                dict(payload["schedule_change"])
                if payload.get("schedule_change") is not None
                else None
            ),
        )
        if result is None:
            raise ValueError("Subscription not found")
        return result

    async def _pause_subscription(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerSubscriptionRepository()
        subscription_id = str(payload["subscription_id"])
        result = await repo.pause(
            subscription_id,
            expected_version=int(payload["expected_version"]),
            as_of=date.fromisoformat(str(payload["as_of"])),
        )
        if result is None:
            raise ValueError("Subscription not found")
        return result

    async def _resume_subscription(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerSubscriptionRepository()
        subscription_id = str(payload["subscription_id"])
        result = await repo.resume(
            subscription_id,
            expected_version=int(payload["expected_version"]),
            as_of=date.fromisoformat(str(payload["as_of"])),
        )
        if result is None:
            raise ValueError("Subscription not found")
        return result

    async def _delete_subscription(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerSubscriptionRepository()
        subscription_id = str(payload["subscription_id"])
        deleted = await repo.delete(
            subscription_id,
            expected_version=int(payload["expected_version"]),
        )
        if not deleted:
            raise ValueError("Subscription not found")
        return {"success": True}

    async def _create_installment(payload: dict[str, Any]) -> dict[str, Any]:
        return await InstallmentLifecycle().create(
            InstallmentCommand.from_mapping(payload)
        )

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

    async def _contribute_goal_funds(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerGoalRepository()
        normalized = await _normalize_goal_contribution_payload(payload)
        goal_id = str(normalized.pop("goal_id"))
        result = await repo.contribute(goal_id, normalized)
        if result is None:
            raise ValueError("Goal not found")
        return {
            "goal": GoalResponse.model_validate(result.get("goal")).model_dump(
                mode="json"
            ),
            "transaction": _subscription_json_safe_value(
                dict(result.get("transaction") or {})
            ),
        }

    async def _release_goal_funds(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerGoalRepository()
        normalized = await _normalize_goal_release_payload(payload)
        goal_id = str(normalized.pop("goal_id"))
        result = await repo.release(goal_id, normalized)
        if result is None:
            raise ValueError("Goal not found")
        return {
            "goal": GoalResponse.model_validate(result.get("goal")).model_dump(
                mode="json"
            ),
            "transaction": _subscription_json_safe_value(
                dict(result.get("transaction") or {})
            ),
        }

    async def _pay_credit_card_statement(
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        raw_custom_amount = payload.get("custom_amount")
        raw_funding_amount = payload.get("funding_amount")
        return await CreditCardPaymentService().pay_statement(
            account_id=str(payload["account_id"]),
            statement_id=str(payload["statement_id"]),
            mode=str(payload["mode"]),
            custom_amount=(
                None if raw_custom_amount is None else Decimal(str(raw_custom_amount))
            ),
            funding_account_id=str(payload["funding_account_id"]),
            funding_amount=(
                None if raw_funding_amount is None else Decimal(str(raw_funding_amount))
            ),
            decision=(
                str(payload["over_under_decision"])
                if payload.get("over_under_decision") is not None
                else None
            ),
            payment_date=date.fromisoformat(str(payload["payment_date"])),
            idempotency_key=str(payload["idempotency_key"]),
            require_finalized=True,
            approved_payment_amount=Decimal(str(payload["approved_payment_amount"])),
            expected_snapshot_fingerprint=str(payload["expected_snapshot_fingerprint"]),
        )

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
            "create_goal": _create_goal,
            "update_goal": _update_goal,
            "contribute_goal_funds": _contribute_goal_funds,
            "release_goal_funds": _release_goal_funds,
            "pay_credit_card_statement": _pay_credit_card_statement,
        },
        revision_builders={
            "create_transaction": _transaction_revision_content,
            "save_budget_plan": _budget_plan_revision_content,
            "create_subscription": _subscription_revision_content,
            "update_subscription": _subscription_update_revision_content,
            "create_installment": _installment_revision_content,
            "create_goal": _goal_revision_content,
            "update_goal": _goal_revision_content,
            "contribute_goal_funds": _goal_contribution_revision_content,
            "release_goal_funds": _goal_release_revision_content,
        },
        payload_normalizers={
            "create_transaction": _normalize_transaction_payload,
            "save_budget_plan": _normalize_budget_plan_payload,
            "create_subscription": _normalize_subscription_payload,
            "update_subscription": _normalize_update_subscription_payload,
            "create_installment": _normalize_installment_payload,
            "create_goal": _normalize_create_goal_payload,
            "update_goal": _normalize_update_goal_payload,
            "contribute_goal_funds": _normalize_goal_contribution_payload,
            "release_goal_funds": _normalize_goal_release_payload,
        },
        payload_patch_normalizers={
            "create_goal": _normalize_create_goal_patched_payload,
            "contribute_goal_funds": _normalize_goal_contribution_patched_payload,
            "release_goal_funds": _normalize_goal_release_patched_payload,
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
                "spend this week' or 'list my recent expenses'; use `ledger_transactions_query` "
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
                    "as_of": {
                        "type": "string",
                        "description": "Explicit ledger business date (YYYY-MM-DD).",
                    },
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
            name="propose_credit_card_payment",
            description=(
                "Prepare one credit-card statement payment for explicit approval. "
                "Always call ledger_credit_card_payment_options_read first and use its "
                "exact finalized statement_id, card account_id, and asset funding_account_id. "
                "Open-cycle forecasts are not payable. The approved amount and statement "
                "snapshot are immutable; approval fails if the statement changes. Custom "
                "mode requires custom_amount. "
                "For cross-currency funding, funding_amount is the exact amount debited in "
                "the funding account currency and must come from the user, not an estimate. "
                "Underpayment requires carry or reconcile; overpayment requires overpay or "
                "reconcile. The proposal creates no ledger transaction until approved."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "account_id": {"type": "string"},
                    "statement_id": {"type": "string"},
                    "as_of": {
                        "type": "string",
                        "description": "Exact as_of returned by the payment-options read.",
                    },
                    "scope_fingerprint": {
                        "type": "string",
                        "description": (
                            "Exact scope_fingerprint returned by the payment-options read."
                        ),
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["minimum", "full", "custom"],
                    },
                    "custom_amount": {
                        "type": "number",
                        "exclusiveMinimum": 0,
                        "description": "Card-currency amount; required for custom mode.",
                    },
                    "funding_account_id": {"type": "string"},
                    "funding_amount": {
                        "type": "number",
                        "exclusiveMinimum": 0,
                        "description": (
                            "Exact amount debited in the funding account currency. "
                            "Required for cross-currency payment."
                        ),
                    },
                    "over_under_decision": {
                        "type": "string",
                        "enum": ["carry", "overpay", "reconcile"],
                    },
                    "payment_date": {
                        "type": "string",
                        "description": "Explicit ledger payment date in YYYY-MM-DD.",
                    },
                    "memo": {
                        "type": "string",
                        "description": "Optional short memo shown on the approval card.",
                    },
                },
                "required": [
                    "account_id",
                    "statement_id",
                    "as_of",
                    "scope_fingerprint",
                    "mode",
                    "funding_account_id",
                    "payment_date",
                ],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_transactions",
            description=(
                "Prepare one or more transaction write proposals in a single batch. "
                "Requires one user approval gate to commit all rows atomically. "
                "An existing real account bound to a savings Goal remains an ordinary "
                "account for normal income, spending, and transfers. Do not use this tool "
                "for a system-managed virtual Goal account or try to supply internal Goal "
                "source fields; use propose_goal_funds_transfer for Goal contributions and "
                "releases so their provenance is preserved. "
                "For a transfer whose account currencies differ, settled_amount is the actual "
                "amount received in the destination account and settled_currency is that account's "
                "currency. If the user did not provide it, call ask_user_question first; do not "
                "silently substitute a market estimate. "
                "After success, do not narrate each row in the assistant message—the UI shows the table. "
                "Put the returned answer_token exactly once at the semantic position where the card belongs, "
                "on its own line as a standalone paragraph, "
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
                                "currency": {"type": "string"},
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
                            "additionalProperties": False,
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
                "An existing real account bound to a savings Goal remains an ordinary account "
                "for normal income, spending, and transfers. Do not use this tool for a "
                "system-managed virtual Goal account or try to supply internal Goal source "
                "fields; use propose_goal_funds_transfer for Goal contributions and releases "
                "so their provenance is preserved. "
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
                    "currency": {"type": "string"},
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
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_goal_change",
            description=(
                "Prepare a financial Goal proposal for user approval. A quantified Goal translates "
                "a desired outcome into measurable Quant/deepscan metrics, for example "
                "survival_runway.months >= 5. A savings Goal creates or binds a dedicated asset "
                "account and derives progress from real ledger money, never a duplicate allocation. "
                "An existing bound account remains an ordinary account and its whole live balance "
                "is Goal progress. A virtual Goal account is system-managed, starts at zero, and "
                "only accepts movement through the Goal workflow. Reaching the savings target "
                "reports funded progress only and never auto-completes the Goal. Archiving a "
                "savings Goal and returning virtual funds must use the dedicated savings-Goal "
                "archive workflow; never set status=archived through this update tool. "
                "A cross-currency virtual initial "
                "contribution freezes a business-date reference settlement when none is supplied; "
                "any FX fee must provide amount and currency together in the debited currency. "
                "A pre-confirmed Automation capability grant lets the run prepare this proposal "
                "without another tool-permission prompt. The run presents one ProposalCard; "
                "approving that card creates or updates the Goal. "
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
                    "kind": {
                        "type": "string",
                        "enum": ["quantified", "savings"],
                        "description": (
                            "Use quantified for metric-backed outcomes and savings for a "
                            "dedicated account-backed savings Goal."
                        ),
                    },
                    "template_id": {
                        "type": "string",
                        "description": (
                            "Optional stable goal template id such as runway_cash_reserve or "
                            "savings_goal. If omitted, the backend derives one from goal kind, "
                            "title, and metric_id."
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
                        "enum": ["ledger", "account", "category", "tag"],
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
                    "savings": {
                        "type": "object",
                        "description": (
                            "Required when kind is savings. Bind an existing dedicated real "
                            "asset account whose whole live balance becomes progress, or create "
                            "a system-managed virtual Goal account. Existing accounts keep normal "
                            "account behavior; virtual accounts start at zero unless an initial "
                            "contribution transfers real funds."
                        ),
                        "properties": {
                            "funding_mode": {
                                "type": "string",
                                "enum": ["existing", "virtual"],
                            },
                            "existing_account_id": {
                                "type": "string",
                                "description": (
                                    "Required only for existing funding; the whole account "
                                    "balance becomes Goal progress."
                                ),
                            },
                            "currency": {
                                "type": "string",
                                "description": (
                                    "Three-letter currency required only for virtual funding."
                                ),
                            },
                            "target_amount": {
                                "type": "number",
                                "description": (
                                    "Optional positive target in the funding account currency. "
                                    "Omit for open-ended accumulation."
                                ),
                            },
                            "initial_contribution": {
                                "type": "object",
                                "description": (
                                    "Optional real-account transfer into a new virtual Goal "
                                    "account. For cross-currency transfers, amount is in the "
                                    "source currency and settled_amount is in Goal currency. "
                                    "If settlement is omitted, the proposal freezes a dated "
                                    "reference quote for review. FX fee amount and currency must "
                                    "be supplied together, using the source/debited currency."
                                ),
                                "properties": {
                                    "source_account_id": {"type": "string"},
                                    "amount": {"type": "number"},
                                    "settled_amount": {"type": "number"},
                                    "executed_fx_rate": {"type": "number"},
                                    "fx_fee_amount": {"type": "number"},
                                    "fx_fee_currency": {"type": "string"},
                                },
                                "required": ["source_account_id", "amount"],
                                "additionalProperties": False,
                            },
                        },
                        "required": ["funding_mode"],
                        "additionalProperties": False,
                    },
                    "metadata": {"type": "object"},
                    "patch": {
                        "type": "object",
                        "description": "Required when action is update; fields to change on the goal.",
                    },
                    "memo": {
                        "type": "string",
                        "description": (
                            "1-3 short sentences explaining how the natural-language Goal was "
                            "represented and what the user should verify before approval."
                        ),
                    },
                },
                "required": ["action"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_goal_funds_transfer",
            description=(
                "Prepare an approval-gated transfer into or out of a savings Goal. "
                "A contribution always debits a real source asset account and credits the "
                "Goal funding account; it is never a conceptual allocation. A release debits "
                "the Goal funding account and credits a real destination asset account, while "
                "the Goal workflow preserves source provenance. "
                "For cross-currency transfers, amount is in the debited account currency and "
                "settled_amount is in the credited account currency. If settlement is omitted, "
                "the proposal freezes a business-date reference quote for the user to review or "
                "edit; never describe it as the bank's actual settlement. FX fee amount and "
                "currency must be supplied together in the debited currency. A pre-confirmed "
                "Automation capability grant lets the run prepare the proposal without another "
                "tool-permission prompt. The run presents one ProposalCard; approving it posts "
                "the transfer."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["contribute", "release"],
                    },
                    "goal_id": {
                        "type": "string",
                        "description": "The active savings Goal receiving or releasing funds.",
                    },
                    "source_account_id": {
                        "type": "string",
                        "description": (
                            "Required for contribute: the real asset account to debit."
                        ),
                    },
                    "destination_account_id": {
                        "type": "string",
                        "description": (
                            "Required for release: the real asset account to credit."
                        ),
                    },
                    "amount": {
                        "type": "number",
                        "description": (
                            "Positive amount in the debited account currency: source currency "
                            "for contribute, Goal account currency for release."
                        ),
                    },
                    "settled_amount": {
                        "type": "number",
                        "description": (
                            "Cross-currency amount credited to the destination account. If "
                            "omitted, the proposal freezes a dated reference estimate for review."
                        ),
                    },
                    "executed_fx_rate": {
                        "type": "number",
                        "description": "Optional actual or user-confirmed destination-per-source rate.",
                    },
                    "fx_fee_amount": {
                        "type": "number",
                        "description": "Optional FX fee; requires fx_fee_currency.",
                    },
                    "fx_fee_currency": {
                        "type": "string",
                        "description": (
                            "Required with fx_fee_amount and must equal the debited account currency."
                        ),
                    },
                    "memo": {
                        "type": "string",
                        "description": (
                            "Optional short explanation shown on the proposal card."
                        ),
                    },
                },
                "required": ["action", "goal_id", "amount"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_budget_plan",
            description=(
                "Create 1-3 approval-gated monthly budget snapshots. This supports both "
                "the first plan and complete replacement snapshots of an existing plan. For "
                "replacements, each scenario must include every root category and budget "
                "tag returned by budget_get_plan, including unchanged and zero "
                "allocations. Pass the scope fingerprint from that read, and pass its "
                "source revision when one exists, so stale or cross-scope proposals are "
                "rejected. This tool validates snapshots; it does not calculate targets, "
                "classify fixed spending, fill missing allocations, or mutate the ledger "
                "before approval."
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
                        "description": "Same YYYY-MM-DD cut-off used by budget_get_plan.",
                    },
                    "base_source_revision": {
                        "type": "string",
                        "description": (
                            "source_revision returned by budget_get_plan. Omit only when "
                            "that read reports no_effective_plan."
                        ),
                    },
                    "scope_fingerprint": {
                        "type": "string",
                        "description": "scope_fingerprint returned by budget_get_plan.",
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
                                "currency": {"type": "string"},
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
                "required": [
                    "month",
                    "as_of",
                    "scope_fingerprint",
                    "scenarios",
                ],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="subscription_search",
            description="Search existing recurring subscriptions before proposing a subscription change.",
            parameters={
                "type": "object",
                "properties": {
                    "as_of": {
                        "type": "string",
                        "description": "Explicit ledger business date (YYYY-MM-DD).",
                    },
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
                "required": ["as_of"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_subscription_change",
            description=(
                "Prepare subscription create/update/pause/resume/delete proposals that require "
                "explicit user approval before execution. Every call requires the explicit ledger "
                "business date in as_of. A schedule update replaces future recurrence from "
                "schedule_change.effective_from without rewriting prior occurrences; when the user "
                "changes today's billing rule, use as_of as effective_from. next_due_date is always "
                "derived from the versioned schedule and occurrence bindings and is never writable."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "as_of": {
                        "type": "string",
                        "description": "Explicit ledger business date for every proposed change (YYYY-MM-DD).",
                    },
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
                                    "properties": {
                                        "name": {"type": "string"},
                                        "source_url": {
                                            "type": "string",
                                            "nullable": True,
                                        },
                                        "amount": {"type": "number"},
                                        "currency": {"type": "string"},
                                        "category_id": {
                                            "type": "string",
                                            "nullable": True,
                                        },
                                        "account_id": {"type": "string"},
                                        "tags": {
                                            "type": "array",
                                            "items": {"type": "string"},
                                        },
                                        "auto_post": {"type": "boolean"},
                                    },
                                    "additionalProperties": False,
                                },
                                "name": {"type": "string"},
                                "amount": {"type": "number"},
                                "currency": {"type": "string"},
                                "schedule": subscription_schedule_tool_schema(),
                                "schedule_change": subscription_schedule_tool_schema(),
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
                            },
                            "required": ["action"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["as_of", "changes"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_installment",
            description=(
                "Prepare an installment plan proposal (installment / 分期 / 分期付款; users may typo "
                "this as installation in finance chat) that requires explicit user approval before "
                "execution. Support both manual plan creation and statement-level conversion. "
                "Always preserve the meaning of the user's amount with `amount_basis`: "
                "`repayment_total` means the amount already includes all fees; "
                "`repayment_per_period` means one ordinary payment already includes its fee; "
                "`principal_total` means total principal before fees; "
                "`principal_per_period` means principal in one ordinary period. "
                "`amount` is interpreted only according to that basis. Supply either "
                "`fee_basis=total` with the one total fee, or `fee_basis=per_period` "
                "with the one ordinary-period fee. Use `fee_basis=none` only when the "
                "contract has no fee. `fee_amount` is interpreted only by `fee_basis`. "
                "`regular_payment_amount` is optional and must only confirm an amount explicitly "
                "given by the user; Vestry derives it otherwise. Manual setup needs `name`, "
                "`amount_basis`, `amount`, `currency`, `frequency`, "
                "`installments_total`, `start_date`, `account_id`, "
                "`category_id`, and `tags`. `start_date` is the first contractual due date, "
                "not a purchase or signing date. Do not default currency/frequency/category/tags; "
                "ask first. `next_due_date` is derived from the first due anchor, frequency, "
                "and paid count; do not ask the user for it. "
                "Statement conversion is the same create action with "
                "`conversion_context`; `start_date` remains the first contractual due "
                "date and `first_payment_date` optionally records payment 1 atomically. "
                "Use bank-style preset tenors only: 3 / 6 / 12 / "
                "24. When details are missing, use ask_user_question for every missing installment "
                "intake field, including name, computed amount/date options, and finite account/category/"
                "tag choices. For name, offer sensible title suggestions and rely on the UI custom input "
                "for free-form names. Never ask installment intake fields in a plain-text reply."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "amount_basis": {
                        "type": "string",
                        "enum": [
                            "repayment_total",
                            "repayment_per_period",
                            "principal_total",
                            "principal_per_period",
                        ],
                        "description": (
                            "Accounting meaning of amount. repayment values already include fees."
                        ),
                    },
                    "amount": {
                        "type": "number",
                        "description": "User-stated amount interpreted by amount_basis.",
                    },
                    "fee_basis": {
                        "type": "string",
                        "enum": ["none", "total", "per_period"],
                        "description": "Meaning of the one authoritative fee amount.",
                    },
                    "fee_amount": {
                        "type": "number",
                        "description": (
                            "Required for total or per_period fee basis; omitted for none."
                        ),
                    },
                    "currency": {"type": "string"},
                    "frequency": {
                        "type": "string",
                        "enum": ["weekly", "monthly", "yearly"],
                    },
                    "installments_total": {
                        "type": "integer",
                        "description": (
                            "Installment payment count. Must be one of the bank "
                            "preset values: 3, 6, 12, 24."
                        ),
                    },
                    "regular_payment_amount": {
                        "type": "number",
                        "description": (
                            "Optional user-stated ordinary cash payment; used only as a "
                            "consistency check."
                        ),
                    },
                    "start_date": {"type": "string"},
                    "first_payment_date": {"type": "string"},
                    "account_id": {"type": "string"},
                    "category_id": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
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
                    "auto_post": {
                        "type": "boolean",
                        "default": False,
                        "description": (
                            "Include due periods when the user runs installment auto-post."
                        ),
                    },
                    "exclude_from_budget": {
                        "type": "boolean",
                        "default": False,
                        "description": (
                            "Derived by Vestry: true when an original source transaction or "
                            "statement conversion already represents the principal."
                        ),
                    },
                    "exclude_from_ei": {
                        "type": "boolean",
                        "default": False,
                        "description": (
                            "Derived by Vestry: true when an original source transaction or "
                            "statement conversion already represents the principal."
                        ),
                    },
                    "notes": {"type": "string"},
                },
                "required": [
                    "name",
                    "amount_basis",
                    "amount",
                    "fee_basis",
                    "currency",
                    "frequency",
                    "installments_total",
                    "start_date",
                    "account_id",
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
        forbidden = sorted(_FORBIDDEN_USER_TRANSACTION_FIELDS & txn_arguments.keys())
        if forbidden:
            raise ValueError(
                "Transaction proposals cannot set internal ledger fields: "
                + ", ".join(forbidden)
            )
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
            await _assert_category_exists(
                str(resolved_arguments["category_id"]),
                expected_type=(
                    "income"
                    if str(resolved_arguments.get("type") or "").lower() == "income"
                    else "expense"
                ),
                require_leaf=False,
            )
        date.fromisoformat(
            str(
                resolved_arguments.get("date")
                or resolved_arguments.get("transaction_date")
            )
        )
        # The model cannot supply internal write identity. Freeze one key in the
        # proposal so an approval retry reaches TransactionWriteService as an
        # idempotent replay instead of creating a second journal entry.
        resolved_arguments["idempotency_key"] = (
            f"proposal:transaction:{uuid.uuid4().hex}"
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

    async def propose_credit_card_payment(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        context = ProposalRuntimeContext(
            session_id=session_id or _current_runtime_context().session_id,
            actor=actor or _current_runtime_context().actor,
        )
        account_id = str(arguments.get("account_id") or "").strip()
        statement_id = str(arguments.get("statement_id") or "").strip()
        funding_account_id = str(arguments.get("funding_account_id") or "").strip()
        if not account_id or not statement_id or not funding_account_id:
            raise ValueError(
                "account_id, statement_id, and funding_account_id are required"
            )
        payment_date = date.fromisoformat(str(arguments.get("payment_date") or ""))
        as_of = date.fromisoformat(str(arguments.get("as_of") or ""))
        provided_scope_fingerprint = str(
            arguments.get("scope_fingerprint") or ""
        ).strip()
        if not provided_scope_fingerprint:
            raise ValueError("scope_fingerprint is required")
        mode = str(arguments.get("mode") or "").strip().lower()
        if mode not in {"minimum", "full", "custom"}:
            raise ValueError("mode must be minimum, full, or custom")
        custom_amount = arguments.get("custom_amount")
        if mode == "custom" and custom_amount is None:
            raise ValueError("custom_amount is required when mode='custom'")
        if mode != "custom" and custom_amount is not None:
            raise ValueError("custom_amount is only valid when mode='custom'")

        options = await LedgerReadService().credit_card_payment_options(
            account_id=account_id,
            as_of=as_of,
        )
        if str(options.get("scope_fingerprint") or "") != provided_scope_fingerprint:
            raise ValueError(
                "Payment-options scope changed; read payment options again"
            )
        card = next(
            (
                row
                for row in options.get("cards") or []
                if str(row.get("account_id") or "") == account_id
            ),
            None,
        )
        if card is None:
            raise ValueError("Credit-card account not found")
        statement = next(
            (
                row
                for row in card.get("payable_statements") or []
                if str(row.get("statement_id") or "") == statement_id
            ),
            None,
        )
        if statement is None:
            raise ValueError(
                "Statement is not a finalized unpaid payment obligation; read payment "
                "options again"
            )
        funding = next(
            (
                row
                for row in options.get("funding_accounts") or []
                if str(row.get("account_id") or "") == funding_account_id
            ),
            None,
        )
        if funding is None:
            raise ValueError("Funding account is not an eligible asset account")

        card_currency = str(card.get("currency") or "").upper()
        funding_currency = str(funding.get("currency") or "").upper()
        resolved_amount = resolve_payment_amount(
            mode=mode,
            custom_amount=(
                None if custom_amount is None else Decimal(str(custom_amount))
            ),
            minimum_due=Decimal(str(statement["minimum_payment_due"])),
            statement_balance=Decimal(str(statement["statement_balance"])),
            paid_amount=Decimal(str(statement["effective_paid_amount"])),
            currency=card_currency,
        )
        if resolved_amount <= Decimal("0"):
            if mode == "minimum":
                raise ValueError("Minimum payment is already satisfied")
            raise ValueError("Payment amount must be greater than zero")
        remaining_due = Decimal(str(statement["remaining_due"]))
        payment_kind = classify_payment(
            paid_amount=resolved_amount,
            statement_balance=remaining_due,
            currency=card_currency,
        )
        decision = str(arguments.get("over_under_decision") or "").strip() or None
        if payment_kind == "under" and decision not in {"carry", "reconcile"}:
            raise ValueError(
                "Underpayment requires over_under_decision='carry' or 'reconcile'"
            )
        if payment_kind == "over" and decision not in {"overpay", "reconcile"}:
            raise ValueError(
                "Overpayment requires over_under_decision='overpay' or 'reconcile'"
            )
        if payment_kind == "exact" and decision not in {None, "reconcile"}:
            raise ValueError(
                "carry/overpay is inconsistent with an exact statement payment"
            )

        funding_amount = arguments.get("funding_amount")
        source_amount = CreditCardPaymentService._resolve_funding_amount(
            payment_amount=resolved_amount,
            card_currency=card_currency,
            funding_amount=(
                None if funding_amount is None else Decimal(str(funding_amount))
            ),
            funding_currency=funding_currency,
        )
        payload = {
            "account_id": account_id,
            "statement_id": statement_id,
            "mode": mode,
            "custom_amount": (
                None if custom_amount is None else float(Decimal(str(custom_amount)))
            ),
            "funding_account_id": funding_account_id,
            "funding_amount": (
                None if funding_amount is None else float(Decimal(str(funding_amount)))
            ),
            "over_under_decision": decision,
            "payment_date": payment_date.isoformat(),
            "approved_payment_amount": str(resolved_amount),
            "expected_snapshot_fingerprint": str(
                statement["payment_snapshot_fingerprint"]
            ),
            "payment_options_as_of": as_of.isoformat(),
            "payment_options_scope_fingerprint": provided_scope_fingerprint,
            "idempotency_key": f"proposal:credit-card-payment:{uuid.uuid4().hex}",
        }
        details = {
            "card_account_id": account_id,
            "card_account": str(card.get("account_name") or account_id),
            "card_network": card.get("card_network"),
            "card_last4": card.get("card_last4"),
            "statement_id": statement_id,
            "closing_date": statement.get("closing_date"),
            "due_date": statement.get("due_date"),
            "cycle_state": statement.get("cycle_state"),
            "obligation_state": statement.get("obligation_state"),
            "payment_attribution_basis": statement.get("payment_attribution_basis"),
            "mode": mode,
            "payment_amount": float(resolved_amount),
            "payment_currency": card_currency,
            "payment_kind": payment_kind,
            "funding_account_id": funding_account_id,
            "funding_account": str(funding.get("account_name") or funding_account_id),
            "funding_amount": float(source_amount),
            "funding_currency": funding_currency,
            "payment_date": payment_date.isoformat(),
            "over_under_decision": decision,
        }
        return await _grouped_single_item_result(
            context=context,
            action_type="pay_credit_card_statement",
            kind="credit_card_payment",
            title="Credit-card payment ready",
            group_summary=_proposal_group_memo_from_arguments(arguments),
            item_summary=(f"Pay {card.get('account_name') or 'credit card'} statement"),
            tool_summary="Prepared credit-card payment proposal",
            payload=payload,
            details=details,
            impact_snapshot={
                "payment_amount": float(resolved_amount),
                "payment_currency": card_currency,
                "funding_amount": float(source_amount),
                "funding_currency": funding_currency,
            },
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
            scenarios.append(
                _normalize_budget_plan_snapshot(
                    {**raw, "month": month},
                    allow_missing_currency=True,
                )
            )
        raw_as_of = str(arguments.get("as_of") or "").strip()
        if not raw_as_of:
            raise ValueError("as_of is required and must use YYYY-MM-DD")
        as_of = date.fromisoformat(raw_as_of)
        if any(not scenario["currency"] for scenario in scenarios):
            reporting_currency = await _settings_reporting_currency()
            for scenario in scenarios:
                if not scenario["currency"]:
                    scenario["currency"] = reporting_currency

        entries: list[dict[str, Any]] = []
        repo = LedgerBudgetRepository()
        current_plan = await repo.get_plan(month=month, as_of_date=as_of)
        availability = current_plan.get("availability")
        if availability not in {"available", "unavailable"}:
            raise ValueError(
                "budget plan availability is invalid; call budget_get_plan again"
            )
        is_initial_plan = availability == "unavailable"
        if is_initial_plan:
            expected_revision = repo.NO_EFFECTIVE_PLAN_REVISION
        else:
            expected_revision = str(current_plan.get("source_revision") or "").strip()
        expected_scope = str(current_plan.get("scope_fingerprint") or "").strip()
        if not expected_revision or not expected_scope:
            raise ValueError(
                "budget plan provenance is incomplete; call budget_get_plan again"
            )
        provided_revision = str(arguments.get("base_source_revision") or "").strip()
        provided_scope = str(arguments.get("scope_fingerprint") or "").strip()
        if is_initial_plan and provided_revision not in {
            "",
            repo.NO_EFFECTIVE_PLAN_REVISION,
        }:
            raise ValueError(
                "budget plan source revision does not match the empty plan; "
                "call budget_get_plan again"
            )
        if not is_initial_plan and provided_revision != expected_revision:
            raise ValueError(
                "budget plan source revision is stale; call budget_get_plan again"
            )
        if provided_scope != expected_scope:
            raise ValueError(
                "budget plan scope fingerprint does not match; call budget_get_plan again"
            )
        baseline = (
            {
                "total_amount": 0.0,
                "currency": scenarios[0]["currency"],
                "allocations": [],
                "tag_allocations": [],
            }
            if is_initial_plan
            else _budget_plan_baseline_from_plan(current_plan)
        )
        required_category_ids = {
            str(row.get("category_id") or "").strip() for row in baseline["allocations"]
        }
        required_tags = {
            str(row.get("tag") or "").strip() for row in baseline["tag_allocations"]
        }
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
            scenario_category_ids = {
                str(row.get("category_id") or "").strip()
                for row in scenario["allocations"]
            }
            scenario_tags = {
                str(row.get("tag") or "").strip() for row in scenario["tag_allocations"]
            }
            if not is_initial_plan and scenario_category_ids != required_category_ids:
                raise ValueError(
                    "each scenario must contain the complete root-category snapshot"
                )
            if not is_initial_plan and scenario_tags != required_tags:
                raise ValueError(
                    "each scenario must contain the complete budget-tag snapshot"
                )
            scenario["_base_source_revision"] = expected_revision
            scenario["_scope_fingerprint"] = expected_scope
            scenario["_as_of"] = as_of.isoformat()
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
        as_of = date.fromisoformat(str(arguments.get("as_of") or ""))
        rows = await LedgerSubscriptionRepository().list(
            as_of=as_of, active_only=active_only
        )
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
        *,
        as_of: date,
    ) -> dict[str, Any]:
        def _subscription_current_summary(row: dict[str, Any]) -> dict[str, Any]:
            summary_fields = (
                "id",
                "name",
                "source_url",
                "amount",
                "currency",
                "schedule",
                "schedule_revisions",
                "next_due_date",
                "category_id",
                "account_id",
                "tags",
                "auto_post",
                "active",
                "version",
                "as_of",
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
            current = await LedgerSubscriptionRepository().get_by_id(
                subscription_id, as_of=as_of
            )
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
            if (
                action == "update"
                and not isinstance(change.get("patch"), dict)
                and not isinstance(change.get("schedule_change"), dict)
            ):
                raise ValueError("patch or schedule_change is required")
            normalized_patch = None
            if action == "update" and isinstance(change.get("patch"), dict):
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
                if key in {"subscription_id", "patch", "schedule_change"}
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
            payload.update(
                {
                    "expected_version": int(details["current_subscription"]["version"]),
                    "as_of": as_of.isoformat(),
                }
            )
            if action == "update":
                payload = await _normalize_update_subscription_payload(payload)
                if payload.get("schedule_change") is not None:
                    preview = (
                        await LedgerSubscriptionRepository().preview_schedule_change(
                            subscription_id,
                            expected_version=int(payload["expected_version"]),
                            as_of=as_of,
                            schedule_change=dict(payload["schedule_change"]),
                        )
                    )
                    details["before_schedule"] = details["current_subscription"].get(
                        "schedule"
                    )
                    details["after_schedule"] = preview["schedule"]
                    details["before_next_due_date"] = details[
                        "current_subscription"
                    ].get("next_due_date")
                    details["after_next_due_date"] = preview["next_due_date"]
            return {
                "action_type": f"{action}_subscription",
                "payload": payload,
                "impact_snapshot": {},
                "summary": summary,
                "details": details,
            }
        payload = {key: value for key, value in change.items() if key != "action"}
        payload["as_of"] = as_of.isoformat()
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
                "currency": str(normalized.get("currency") or ""),
                "schedule": _subscription_json_safe_value(normalized.get("schedule")),
                "as_of": normalized.get("as_of"),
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
        as_of = date.fromisoformat(str(arguments.get("as_of") or ""))
        if not isinstance(raw_changes, list) or not raw_changes:
            raise ValueError("changes must be a non-empty array")
        if len(raw_changes) > 10:
            raise ValueError("changes must contain at most 10 items")
        entries: list[dict[str, Any]] = []
        for change in raw_changes:
            if not isinstance(change, dict):
                raise ValueError("each subscription change must be an object")
            entries.append(
                await _validate_and_build_subscription_change_entry(change, as_of=as_of)
            )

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
        if (
            resolved_arguments.get("amount") is None
            and resolved_arguments.get("total_amount") is None
        ):
            raise ValueError("amount_basis and amount are required")
        if not str(resolved_arguments.get("frequency") or "").strip():
            raise ValueError("frequency is required")
        await _assert_account_exists(str(resolved_arguments.get("account_id") or ""))
        if resolved_arguments.get("category_id"):
            await _assert_category_exists(
                str(resolved_arguments["category_id"]),
                expected_type="expense",
            )
        resolved_arguments = await _normalize_installment_payload(resolved_arguments)
        is_statement_conversion = (
            resolved_arguments.get("origin") == "statement_conversion"
        )
        action_type = "create_installment"
        kind = "create_installment"
        title = (
            "1 installment conversion ready"
            if is_statement_conversion
            else "1 installment ready"
        )
        group_summary = (
            "Review and approve the installment conversion in the proposal card."
            if is_statement_conversion
            else "Review and approve the installment in the proposal card."
        )
        tool_summary = (
            "Create installment conversion proposal"
            if is_statement_conversion
            else "Create installment proposal"
        )
        details = {
            "name": str(resolved_arguments.get("name") or ""),
            "currency": str(resolved_arguments.get("currency") or ""),
            "frequency": str(resolved_arguments.get("frequency") or "monthly"),
            "origin": str(resolved_arguments.get("origin") or ""),
            "repayment_total": resolved_arguments.get("total_amount"),
            "principal_total": resolved_arguments.get("original_amount"),
            "installments_total": resolved_arguments.get("installments_total"),
            "installments_paid": resolved_arguments.get("installments_paid"),
            "regular_payment_amount": resolved_arguments.get("installment_amount"),
            "fee_total": resolved_arguments.get("fee_total"),
            "fee_per_period": resolved_arguments.get("fee_per_period"),
            "start_date": str(resolved_arguments.get("start_date") or ""),
            "next_due_date": str(resolved_arguments.get("next_due_date") or ""),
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
            "tags_display": _format_tags_line(resolved_arguments.get("tags")),
            "conversion_context": dict(
                resolved_arguments.get("conversion_context") or {}
            ),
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

    async def propose_goal_funds_transfer(
        arguments: dict[str, Any],
        *,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        context = ProposalRuntimeContext(
            session_id=session_id or _current_runtime_context().session_id,
            actor=actor or _current_runtime_context().actor,
        )
        action = str(arguments.get("action") or "").strip().lower()
        if action not in {"contribute", "release"}:
            raise ValueError("action must be contribute or release")
        goal_id = str(arguments.get("goal_id") or "").strip()
        if not goal_id:
            raise ValueError("goal_id is required")

        payload: dict[str, Any] = {
            "goal_id": goal_id,
            "amount": arguments.get("amount"),
            "idempotency_key": f"goal:{goal_id}:{action}:{uuid.uuid4().hex}",
        }
        for key in (
            "settled_amount",
            "executed_fx_rate",
            "fx_fee_amount",
            "fx_fee_currency",
        ):
            if arguments.get(key) is not None:
                payload[key] = arguments[key]

        if action == "contribute":
            payload["source_account_id"] = arguments.get("source_account_id")
            payload = await _normalize_goal_contribution_payload(payload)
            action_type = "contribute_goal_funds"
            title = "1 Goal contribution ready"
            item_summary = "Contribute to Goal"
        else:
            payload["destination_account_id"] = arguments.get("destination_account_id")
            payload = await _normalize_goal_release_payload(payload)
            action_type = "release_goal_funds"
            title = "1 Goal release ready"
            item_summary = "Release from Goal"

        payload, details = await _freeze_goal_funds_quote(payload, action=action)
        return await _grouped_single_item_result(
            context=context,
            action_type=action_type,
            kind="goal_funds",
            title=title,
            group_summary=_proposal_group_memo_from_arguments(arguments),
            item_summary=item_summary,
            tool_summary="Prepared Goal funds transfer proposal",
            payload=payload,
            details=details,
            impact_snapshot={"action": action, "amount": payload.get("amount")},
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
            item_summary = str(payload.get("patch", {}).get("title") or "Goal update")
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
                "kind": details.get("kind"),
                "primary_metric": details.get("primary_metric"),
                "target_amount": (details.get("savings") or {}).get("target_amount"),
                "status": details.get("status"),
                "priority": details.get("priority"),
            },
        )

    return tools, {
        "bookkeeping_suggest_defaults": bookkeeping_suggest_defaults,
        "propose_credit_card_payment": propose_credit_card_payment,
        "propose_transactions": propose_transactions,
        "propose_transaction": propose_transaction,
        "propose_budget_plan": propose_budget_plan,
        "propose_goal_change": propose_goal_change,
        "propose_goal_funds_transfer": propose_goal_funds_transfer,
        "subscription_search": subscription_search,
        "propose_subscription_change": propose_subscription_change,
        "propose_installment": propose_installment,
    }
