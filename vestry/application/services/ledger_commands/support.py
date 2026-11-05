"""Canonical command normalization, revision snapshots and display fields."""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import structlog
from pydantic import (
    BaseModel,
)
from pydantic_core import to_jsonable_python

from vestry.application.services.credit_card_payment import (
    CreditCardPaymentActionCommand,
)
from vestry.application.services.goal_commands_contract import (
    GoalCreationFundingBinding,
)
from vestry.application.services.goal_funding_actions import GoalFundingActionService
from vestry.application.services.goal_funding_contract import (
    GoalFundingBindingActionability,
    GoalTransferQuote,
    GoalTransferWriteCommand,
)
from vestry.application.services.installment_policy import (
    InstallmentAmountBasis,
    InstallmentFeeBasis,
    normalize_installment_terms,
    scheduled_due_date,
    validate_installment_tenor,
)
from vestry.application.services.installments import (
    InstallmentCommand,
)
from vestry.application.services.proposals import (
    ProposalRevisionContent,
    proposal_validation_cache,
)
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.domain.fx import MissingFxRatesError
from vestry.ledger.currencies import (
    quantize_currency_amount,
    validate_currency_amount_precision,
)
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, CategoryModel
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.repositories.subscription import (
    LedgerSubscriptionRepository,
    normalize_subscription_money,
)
from vestry.ledger.repositories.transaction import LedgerTransactionRepository
from vestry.ledger.subscription_recurrence import (
    SubscriptionScheduleRevision,
    project_schedule,
)
from vestry.ledger.tag_query import (
    extract_business_tag_from_stored,
    normalize_transaction_tags_for_write,
)
from vestry.market.tools import MarketDataProvider
from vestry.presentation.schemas.accounts import (
    AccountCreateRequest,
    AccountUpdateRequest,
    CreditCardProfileInput,
    CreditCardSeedStatementInput,
)
from vestry.presentation.schemas.goals import (
    GoalArchiveRequest,
    GoalCommandReceiptResponse,
    GoalContributionRequest,
    GoalCreateRequest,
    GoalDefinitionRevisionRequest,
    GoalExpectedOperationalState,
    GoalFundingBindRequest,
    GoalFundingRebindRequest,
    GoalFundingUnbindRequest,
    GoalLifecycleTransitionRequest,
    GoalReleaseRequest,
    GoalResponse,
)
from vestry.presentation.schemas.subscriptions import (
    SubscriptionCreateRequest,
    SubscriptionMetadataPatch,
    SubscriptionUpdateRequest,
)
from vestry.presentation.schemas.transactions import (
    TransactionUpdateRequest,
)

from .contracts import TRANSACTION_EDITABLE_FIELDS, TransactionChangeArguments

logger = structlog.get_logger(__name__)


async def _settings_reporting_currency() -> str:
    return await LedgerRepository().get_reporting_currency()


async def _account_currency(
    account_id: object,
    *,
    market_data_provider: MarketDataProvider,
) -> str:
    normalized_id = str(account_id or "").strip()
    if not normalized_id:
        raise ValueError("account_id is required before resolving currency")
    accounts = await LedgerTransactionRepository(
        market_data_provider=market_data_provider
    ).get_account_identities()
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
        "source_id",
        "source_type",
        "transaction_type",
    }
)


def _account_change_request(action: str, fields: dict[str, Any]) -> BaseModel:
    model = AccountCreateRequest if action == "create" else AccountUpdateRequest
    unknown = fields.keys() - model.model_fields.keys()
    if unknown:
        raise ValueError("Unsupported account fields: " + ", ".join(sorted(unknown)))
    if action == "update":
        clearable = {"notes", "card_last4", "debt_class"}
        for key, value in fields.items():
            if value is None and key not in clearable:
                raise ValueError(f"{key} needs an explicit replacement value")
    for key, nested_model in (
        ("credit_card", CreditCardProfileInput),
        ("seed_statement", CreditCardSeedStatementInput),
    ):
        nested = fields.get(key)
        if (
            isinstance(nested, dict)
            and nested.keys() - nested_model.model_fields.keys()
        ):
            raise ValueError(f"Unsupported {key} fields")
    monetary_fields = {
        "opening_balance",
        "credit_limit",
        "planned_monthly_payment",
        "statement_balance",
        "minimum_due",
    }
    for key, value in fields.items():
        if key in monetary_fields and value is not None and not isinstance(value, str):
            raise ValueError(f"{key} must be an exact decimal string")
        if isinstance(value, dict):
            for child, amount in value.items():
                if (
                    child in monetary_fields
                    and amount is not None
                    and not isinstance(amount, str)
                ):
                    raise ValueError(f"{key}.{child} must be an exact decimal string")
    # JSON validation accepts canonical enum/date strings even for strict models.

    return model.model_validate_json(json.dumps(fields))


async def _assert_account_exists(
    account_id: str,
    *,
    market_data_provider: MarketDataProvider,
) -> None:
    try:
        account_uuid = uuid.UUID(str(account_id).strip())
    except ValueError:
        raise ValueError(
            f"Account not found: {account_id!r} is not a known account name or id. "
            "Use VQL account identities to obtain a valid account_id."
        ) from None
    async with session_scope() as session:
        row = await session.get(AccountModel, account_uuid)
        ledger_id = uuid.UUID(
            await LedgerTransactionModule(
                market_data_provider=market_data_provider
            ).resolved_ledger_id()
        )
        if row is None or row.ledger_id != ledger_id:
            raise ValueError("Account not found")


async def _assert_category_exists(
    category_id: str,
    *,
    market_data_provider: MarketDataProvider,
    expected_type: str | None = None,
) -> None:
    try:
        category_uuid = uuid.UUID(str(category_id).strip())
    except ValueError:
        raise ValueError(
            f"Category not found: {category_id!r} is not a known category name or id. "
            "Resolve the category to a valid category_id before proposing the change."
        ) from None
    ledger_id = uuid.UUID(
        await LedgerTransactionModule(
            market_data_provider=market_data_provider
        ).resolved_ledger_id()
    )
    async with session_scope() as session:
        row = await session.get(CategoryModel, category_uuid)
        if row is None or row.ledger_id != ledger_id or row.archived_at is not None:
            raise ValueError("Category not found in ledger or archived")
        if expected_type is not None and row.type != expected_type:
            raise ValueError("Category type does not match transaction type")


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
        uuid.UUID(value.strip())
    except ValueError:
        return False
    return True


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
        "original_amount": resolved.get("original_amount", resolved.get("amount")),
        "original_currency": str(
            resolved.get("original_currency") or resolved.get("currency") or ""
        ),
        "settled_amount": resolved.get("settled_amount"),
        "settled_currency": resolved.get("settled_currency"),
        "transfer_fee_amount": resolved.get("fx_fee_amount"),
        "transfer_fee_currency": resolved.get("fx_fee_currency"),
    }


def _transaction_occurred_on(resolved: Mapping[str, Any]) -> date:
    return date.fromisoformat(
        str(resolved.get("date") or resolved.get("transaction_date") or "")
    )


async def _apply_foreign_purchase_settlement(
    resolved: dict[str, Any],
    *,
    original_amount: Decimal,
    original_currency: str,
    settlement_currency: str,
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    """Fill account-currency settlement the same way the manual write path does."""

    keep_explicit_settled = resolved.get("settled_amount") is not None
    occurred_at = _transaction_occurred_on(resolved)
    next_payload = dict(resolved)
    next_payload["amount"] = float(original_amount)
    next_payload["currency"] = original_currency
    next_payload["original_amount"] = float(original_amount)
    next_payload["original_currency"] = original_currency

    if keep_explicit_settled:
        settled_currency = (
            str(resolved.get("settled_currency") or settlement_currency).strip().upper()
        )
        if settled_currency != settlement_currency:
            raise ValueError("settled_currency must match the paying account currency")
        settled_amount = validate_currency_amount_precision(
            Decimal(str(resolved["settled_amount"])),
            settlement_currency,
        )
        if settled_amount <= 0:
            raise ValueError("settled_amount must be positive")
        if resolved.get("fx_rate_source") == "fx_rates":
            # This settlement was frozen by the server, not supplied by the
            # user. Preserve the quoted rate, including its rounding basis.
            try:
                executed_rate = Decimal(str(resolved.get("executed_fx_rate")))
            except InvalidOperation as exc:
                raise ValueError("Frozen FX quote requires its executed rate") from exc
            if (
                not executed_rate.is_finite()
                or executed_rate <= 0
                or quantize_currency_amount(
                    original_amount * executed_rate, settlement_currency
                )
                != settled_amount
            ):
                raise ValueError("Frozen FX quote does not match the settlement")
            fx_rate_source = "fx_rates"
        else:
            executed_rate = (settled_amount / original_amount).quantize(
                Decimal("0.0000000001"),
                rounding=ROUND_HALF_UP,
            )
            fx_rate_source = "actual_received_amount"
    else:
        try:
            executed_rate = await LedgerFxService(
                market_data_provider=market_data_provider
            ).get_rate(
                original_currency,
                settlement_currency,
                as_of=occurred_at,
            )
        except MissingFxRatesError as exc:
            raise ValueError(
                "No ledger FX rate for "
                f"{original_currency}/{settlement_currency} on "
                f"{occurred_at.isoformat()}. Pass settled_amount in "
                f"{settlement_currency} (the amount posted to the paying account)."
            ) from exc
        settled_amount = quantize_currency_amount(
            original_amount * executed_rate,
            settlement_currency,
        )
        fx_rate_source = "fx_rates"

    next_payload["settled_amount"] = float(settled_amount)
    next_payload["settled_currency"] = settlement_currency
    next_payload["executed_fx_rate"] = float(executed_rate)
    next_payload["fx_rate_source"] = fx_rate_source
    if str(next_payload.get("type") or "").strip().lower() == "expense":
        next_payload["entry_kind"] = "foreign_purchase"
    return next_payload


async def _normalize_cross_currency_transfer_settlement(
    resolved: dict[str, Any],
    *,
    accounts: list[dict[str, Any]],
    market_data_provider: MarketDataProvider,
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
    provided_currency = str(resolved.get("currency") or source_currency).upper()
    original_amount = validate_currency_amount_precision(
        Decimal(str(resolved.get("amount"))),
        provided_currency,
    )
    if source_currency:
        if transaction_type == "transfer" and provided_currency != source_currency:
            raise ValueError("currency must match the source account currency")
        if transaction_type == "transfer":
            normalized["currency"] = source_currency
            normalized["amount"] = (
                format(original_amount, "f")
                if isinstance(resolved["amount"], str)
                else float(original_amount)
            )
        else:
            normalized["currency"] = provided_currency
            normalized["amount"] = (
                format(original_amount, "f")
                if isinstance(resolved["amount"], str)
                else float(original_amount)
            )

    if transaction_type != "transfer":
        if (
            resolved.get("fx_fee_amount") is not None
            or resolved.get("fx_fee_currency") is not None
        ):
            raise ValueError("Transfer fee fields are only valid for transfers")
        if source_currency and provided_currency != source_currency:
            return await _apply_foreign_purchase_settlement(
                normalized,
                original_amount=original_amount,
                original_currency=provided_currency,
                settlement_currency=source_currency,
                market_data_provider=market_data_provider,
            )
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
    *,
    market_data_provider: MarketDataProvider,
    references: tuple[list[dict[str, Any]], list[dict[str, Any]]] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    resolved_arguments = dict(arguments)
    repo = LedgerTransactionRepository(market_data_provider=market_data_provider)
    if references is None:
        accounts = await repo.get_account_identities()
        categories = await repo.get_categories()
    else:
        accounts, categories = references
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
    *,
    market_data_provider: MarketDataProvider,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    resolved_arguments = dict(arguments)
    repo = LedgerTransactionRepository(market_data_provider=market_data_provider)
    account_reference = str(arguments.get("account_id") or "").strip()
    category_reference = str(arguments.get("category_id") or "").strip()
    # UUIDs still need ledger rows for the proposal's human-readable details.
    accounts = await repo.get_account_identities() if account_reference else []
    categories = await repo.get_categories() if category_reference else []

    if account_reference and not _is_uuid_reference(account_reference):
        matched_account = _match_account_reference(account_reference, accounts)
        if matched_account is not None and matched_account.get("id"):
            resolved_arguments["account_id"] = str(matched_account["id"])

    if category_reference and not _is_uuid_reference(category_reference):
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
    *,
    market_data_provider: MarketDataProvider,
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
    repo = LedgerTransactionRepository(market_data_provider=market_data_provider)
    accounts: list[dict[str, Any]] = []
    categories: list[dict[str, Any]] = []

    account_reference = str(arguments.get("account_id") or "").strip()
    if account_reference and not _is_uuid_reference(account_reference):
        accounts = await repo.get_account_identities()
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


PROPOSAL_EDITABLE_FIELDS: dict[str, tuple[str, ...]] = {
    "revise_transaction": ("patch",),
    "category_change": ("change",),
    "create_transaction": TRANSACTION_EDITABLE_FIELDS,
    "save_budget_plan": ("scope",),
    "create_subscription": SUBSCRIPTION_CREATE_EDITABLE_FIELDS,
    "update_subscription": ("patch", "schedule_change", "active"),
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
    "create_goal": ("definition",),
    "revise_goal_definition": ("definition",),
    "transition_goal_lifecycle": ("to_state", "reason"),
    "bind_goal_funding": ("funding_mode", "existing_account_id"),
    "rebind_goal_funding": (
        "funding_mode",
        "existing_account_id",
        "reason",
    ),
    "unbind_goal_funding": ("reason",),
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
    if (currency or not allow_missing_currency) and not re.fullmatch(
        r"[A-Z]{3}", currency
    ):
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


def _revision_patch(payload: dict[str, Any]) -> dict[str, Any]:
    before, after = payload["_before"], payload["_after"]
    keys = {
        field.alias or key
        for key, field in TransactionUpdateRequest.model_fields.items()
    }
    numeric = {
        "amount",
        "original_amount",
        "settled_amount",
        "executed_fx_rate",
        "fx_fee_amount",
    }
    return {
        key: after.get(key)
        for key in sorted(keys - {"expected_journal_entry_id"})
        if (
            Decimal(str(before[key]))
            if key in numeric and before.get(key) is not None
            else before.get(key)
        )
        != (
            Decimal(str(after[key]))
            if key in numeric and after.get(key) is not None
            else after.get(key)
        )
    }


async def _prepare_transaction_change(arguments, *, market_data_provider):
    request = TransactionChangeArguments.model_validate(arguments)
    public = request.model_dump(mode="json", by_alias=True, exclude_unset=True)
    patch = public["patch"]
    before = await LedgerTransactionModule(
        market_data_provider=market_data_provider
    ).revision_snapshot(
        public["transaction_id"],
        public["expected_journal_entry_id"],
        patch,
    )
    before["amount"] = before.get("original_amount", before["amount"])
    before["currency"] = before.get("original_currency", before["currency"])
    before.pop("transaction_date", None)
    before = to_jsonable_python(before)
    after = {**before, **patch}
    financial = set(patch) - {
        "description",
        "notes",
        "category_id",
        "tags",
        "exclude_from_budget",
        "exclude_from_ei",
    }
    if financial:
        after = await _normalize_transaction_patched_payload(
            after,
            before,
            patch,
            market_data_provider=market_data_provider,
        )
    elif patch.get("category_id") is not None and patch["category_id"] != before.get(
        "category_id"
    ):
        await _assert_category_exists(
            str(patch["category_id"]),
            market_data_provider=market_data_provider,
            expected_type=str(after["type"]),
        )

    def canonical(values):
        known = {
            field.alias or key
            for key, field in TransactionUpdateRequest.model_fields.items()
        }
        typed = TransactionUpdateRequest.model_validate(
            {key: value for key, value in values.items() if key in known}
        ).model_dump(mode="json", by_alias=True, exclude_unset=True)
        return {**values, **typed}

    payload = {**public, "_before": canonical(before), "_after": canonical(after)}
    if not _revision_patch(payload):
        raise ValueError("The proposed values are unchanged")
    return payload


async def _normalize_transaction_change(payload):
    if not isinstance(payload.get("_before"), dict) or not isinstance(
        payload.get("_after"), dict
    ):
        raise ValueError("Transaction change lacks its reviewed snapshot")
    TransactionChangeArguments.model_validate(
        {
            key: payload[key]
            for key in ("transaction_id", "expected_journal_entry_id", "patch")
        }
    )
    # revise owns the locked version/eligibility check; re-reading here would
    # duplicate it without closing the race before the write.
    return payload


async def _patch_transaction_change(
    payload, previous_payload, patch, *, market_data_provider
):
    del previous_payload, patch
    return await _prepare_transaction_change(
        {
            key: payload[key]
            for key in ("transaction_id", "expected_journal_entry_id", "patch")
        },
        market_data_provider=market_data_provider,
    )


async def _transaction_change_content(
    payload, previous_revision, *, market_data_provider
):
    del previous_revision
    repo = LedgerTransactionRepository(market_data_provider=market_data_provider)
    accounts, categories = (
        await repo.get_account_identities(),
        await repo.get_categories(),
    )
    return ProposalRevisionContent(
        summary=str(payload["_after"].get("description") or "Transaction change"),
        details={
            "before": payload["_before"],
            "after": payload["_after"],
            "changed_fields": list(_revision_patch(payload)),
            "before_display": _build_transaction_display_details(
                payload["_before"], accounts=accounts, categories=categories
            ),
            "after_display": _build_transaction_display_details(
                payload["_after"], accounts=accounts, categories=categories
            ),
        },
    )


async def _transaction_revision_content(
    payload: dict[str, Any],
    previous_revision,
    *,
    market_data_provider: MarketDataProvider,
) -> ProposalRevisionContent:
    repo = LedgerTransactionRepository(market_data_provider=market_data_provider)
    accounts = await repo.get_account_identities()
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


def _subscription_create_details(
    payload: dict[str, Any],
    *,
    accounts: list[dict[str, Any]],
    categories: list[dict[str, Any]],
) -> dict[str, Any]:
    schedule = payload["schedule"]
    subscription_date = date.fromisoformat(schedule["subscription_date"])
    projection = project_schedule(
        subscription_id="preview",
        revisions=(
            SubscriptionScheduleRevision(
                revision_id="preview",
                subscription_date=subscription_date,
                effective_from=subscription_date,
                effective_until=None,
                timezone=schedule["timezone"],
                frequency=schedule["frequency"],
            ),
        ),
        posted_due_dates=set(),
        as_of=date.fromisoformat(payload["as_of"]),
    )
    account_id = str(payload["account_id"])
    category_id = str(payload.get("category_id") or "")
    return {
        "name": str(payload.get("name") or ""),
        "currency": str(payload.get("currency") or ""),
        "schedule": to_jsonable_python(schedule),
        "as_of": payload["as_of"],
        "next_due_date": (
            projection.next_due.due_date.isoformat() if projection.next_due else None
        ),
        "account_id": account_id,
        "account_display": _account_display_name(account_id, accounts),
        "category_id": category_id,
        "category_display": _category_display_name(category_id, categories),
        "source_url": payload.get("source_url"),
    }


async def _subscription_revision_content(
    payload: dict[str, Any],
    previous_revision,
    *,
    market_data_provider: MarketDataProvider,
) -> ProposalRevisionContent:
    repo = LedgerTransactionRepository(market_data_provider=market_data_provider)
    accounts = await repo.get_account_identities()
    categories = await repo.get_categories() if payload.get("category_id") else []
    summary = str(
        payload.get("name") or previous_revision.summary or "Subscription"
    ).strip()
    return ProposalRevisionContent(
        summary=summary or "Subscription",
        details=_subscription_create_details(
            payload, accounts=accounts, categories=categories
        ),
        impact_snapshot={"monthly_commitment": payload.get("amount")},
    )


async def _subscription_update_details(
    payload: dict[str, Any],
    previous_details: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    """Creation and edits render the same canonical target-state projection."""
    current = dict(previous_details.get("current_subscription") or {})
    after = dict(payload.get("patch") or {})
    if "amount" in after or "currency" in after:
        normalize_subscription_money(
            after.get("amount", current.get("amount")),
            after.get("currency", current.get("currency")),
        )
    if payload.get("active") is not None or payload.get("schedule_change") is not None:
        after = await LedgerSubscriptionRepository(
            market_data_provider=market_data_provider
        ).preview_update(
            str(payload["subscription_id"]),
            expected_version=int(payload["expected_version"]),
            as_of=date.fromisoformat(str(payload["as_of"])),
            patch=after,
            schedule_change=payload.get("schedule_change"),
            active=payload.get("active"),
        )
    before = {key: current.get(key) for key in after}
    if (
        current.get("account_id")
        or current.get("category_id")
        or "account_id" in after
        or "category_id" in after
    ):
        repo = LedgerTransactionRepository(market_data_provider=market_data_provider)
        if current.get("account_id") or "account_id" in after:
            accounts = await repo.get_account_identities()
            current["account_display"] = _account_display_name(
                str(current.get("account_id") or ""), accounts
            )
            if "account_id" in after:
                before["account_display"] = current["account_display"]
                after["account_display"] = _account_display_name(
                    str(after.get("account_id") or ""), accounts
                )
        if current.get("category_id") or "category_id" in after:
            categories = await repo.get_categories()
            current["category_display"] = _category_display_name(
                str(current.get("category_id") or ""), categories
            )
            if "category_id" in after:
                before["category_display"] = current["category_display"]
                after["category_display"] = _category_display_name(
                    str(after.get("category_id") or ""), categories
                )
    return {
        "subscription_id": str(payload["subscription_id"]),
        "current_subscription": current,
        "before": to_jsonable_python(before),
        "after": to_jsonable_python(after),
        "as_of": str(payload["as_of"]),
    }


async def _subscription_update_revision_content(
    payload: dict[str, Any],
    previous_revision,
    *,
    market_data_provider: MarketDataProvider,
) -> ProposalRevisionContent:
    return ProposalRevisionContent(
        summary=previous_revision.summary,
        details=await _subscription_update_details(
            payload,
            dict(previous_revision.details),
            market_data_provider=market_data_provider,
        ),
        impact_snapshot=dict(previous_revision.impact_snapshot),
    )


def _build_installment_display_details(
    payload: dict[str, Any],
    *,
    accounts: list[dict[str, Any]],
    categories: list[dict[str, Any]],
) -> dict[str, Any]:
    account_id = str(payload.get("account_id") or "")
    category_id = str(payload.get("category_id") or "")
    return {
        "name": str(payload.get("name") or ""),
        "currency": str(payload.get("currency") or ""),
        "frequency": str(payload.get("frequency") or "monthly"),
        "repayment_total": payload.get("total_amount"),
        "principal_total": payload.get("original_amount"),
        "installments_total": payload.get("installments_total"),
        "installments_paid": payload.get("installments_paid"),
        "regular_payment_amount": payload.get("installment_amount"),
        "fee_total": payload.get("fee_total"),
        "fee_per_period": payload.get("fee_per_period"),
        "start_date": str(payload.get("start_date") or ""),
        "next_due_date": str(payload.get("next_due_date") or ""),
        "first_payment_date": str(payload.get("first_payment_date") or ""),
        "account_id": account_id,
        "account_display": _account_display_name(account_id, accounts),
        "category_id": category_id,
        "category_display": _category_display_name(category_id, categories),
        "tags_display": _format_tags_line(payload.get("tags")),
    }


async def _installment_revision_content(
    payload: dict[str, Any],
    previous_revision,
    *,
    market_data_provider: MarketDataProvider,
) -> ProposalRevisionContent:
    summary = str(
        payload.get("name") or previous_revision.summary or "Installment"
    ).strip()
    repo = LedgerTransactionRepository(market_data_provider=market_data_provider)
    accounts = await repo.get_account_identities()
    categories = await repo.get_categories()
    return ProposalRevisionContent(
        summary=summary or "Installment",
        details=_build_installment_display_details(
            payload, accounts=accounts, categories=categories
        ),
        impact_snapshot={"total_amount": payload.get("total_amount")},
    )


def _goal_exact_json_value(value: Any) -> Any:
    """Serialize Goal quantities without a Decimal-to-float precision loss."""

    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _goal_exact_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_goal_exact_json_value(item) for item in value]
    return value


def _new_goal_command_idempotency_key(
    command_kind: str,
    *,
    goal_id: str | None = None,
) -> str:
    """Mint one terminal-command identity at proposal revision creation time."""

    identity = str(goal_id or "new").strip() or "new"
    return f"goal:{identity}:{command_kind}:{uuid.uuid4().hex}"


def _goal_command_execution_result(row: dict[str, Any]) -> dict[str, Any]:
    """Expose the canonical Goal plus its durable terminal-command receipt."""

    receipt = row.get("_command_receipt")
    if not isinstance(receipt, dict):
        raise RuntimeError("Goal terminal command returned no command receipt")
    goal = {
        key: value
        for key, value in row.items()
        if key not in {"_command_receipt", "ledger_id"}
    }
    return {
        "goal": GoalResponse.model_validate(goal).model_dump(mode="json"),
        "command_receipt": GoalCommandReceiptResponse.model_validate(
            receipt
        ).model_dump(mode="json"),
    }


def _goal_display_details(payload: dict[str, Any]) -> dict[str, Any]:
    from vestry.domain.goals import factor_rule_identity

    definition = payload.get("definition")
    if not isinstance(definition, dict):
        raise ValueError("definition is required")
    funding_plan = definition.get("funding_plan")
    return {
        "title": str(definition.get("title") or ""),
        "purpose": definition.get("purpose"),
        "priority": str(definition.get("priority") or ""),
        "effective_from": definition.get("effective_from"),
        "lifecycle_state": payload.get("lifecycle_state") or "active",
        "factors": [
            {
                **dict(item),
                "proposal_factor_rule_id": f"preview:{index}",
                "identity_key": factor_rule_identity(dict(item)),
            }
            for index, item in enumerate(definition.get("factors") or [])
            if isinstance(item, dict)
        ],
        "funding_plan": _goal_exact_json_value(funding_plan)
        if isinstance(funding_plan, dict)
        else None,
        "goal_id": payload.get("goal_id"),
        "funding_binding": payload.get("funding_binding"),
    }


async def _goal_metric_snapshot(
    payload: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
) -> dict[str, Any] | None:
    """Freeze an exact, generation-time factor assessment for proposal review."""
    definition = payload.get("definition")
    if not isinstance(definition, dict) or not definition.get("factors"):
        return None
    from vestry.application.services.goal_assessment import GoalAssessmentService

    assessment = await GoalAssessmentService(
        market_data_provider=market_data_provider
    ).preview_definition(definition)
    return _goal_exact_json_value(
        {"captured_at": datetime.now(UTC).isoformat(), **assessment}
    )


async def _goal_details_with_snapshot(
    payload: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    """Build approval details with a required generation-time metric snapshot."""
    details = _goal_display_details(payload)
    goal_id = str(payload.get("goal_id") or "").strip()
    if goal_id:
        current = await LedgerGoalRepository(
            market_data_provider=market_data_provider
        ).get_by_id(goal_id)
        if current is None:
            raise ValueError("Goal not found")
        details["lifecycle_state"] = str(current["lifecycle_state"])
    binding = payload.get("funding_binding")
    if isinstance(binding, dict):
        preview = dict(binding)
        if binding["funding_mode"] == "existing":
            accounts = await LedgerAccountRepository(
                market_data_provider=market_data_provider
            ).get_account_identities(
                [binding["existing_account_id"]], include_goal_virtual=False
            )
            if (
                not accounts
                or accounts[0]["currency_code"]
                != payload["definition"]["funding_plan"]["currency"]
            ):
                raise ValueError(
                    "Funding account must be available in this ledger "
                    "and match the plan currency"
                )
            preview["selected_account_name"] = accounts[0]["name"]
        else:
            preview["selected_account_name"] = "New dedicated savings account"
        details["funding_binding_preview"] = preview
    snapshot = await _goal_metric_snapshot(
        payload,
        market_data_provider=market_data_provider,
    )
    if snapshot is not None:
        details["metric_snapshot"] = snapshot
    from vestry.domain.goals import GOAL_FACTOR_CATALOG_VERSION

    payload["_base_factor_catalog_version"] = GOAL_FACTOR_CATALOG_VERSION
    return details


def _validate_goal_definition_catalog(payload: dict[str, Any]) -> None:
    from vestry.domain.goals import GOAL_FACTOR_CATALOG_VERSION

    if payload.get("_base_factor_catalog_version") != GOAL_FACTOR_CATALOG_VERSION:
        raise ValueError("Goal factor catalog changed; create a fresh proposal")


async def _assert_goal_lifecycle_proposal_fresh(
    payload: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
) -> None:
    await _assert_goal_operational_state_fresh(
        payload,
        market_data_provider=market_data_provider,
    )


async def _goal_revision_content(
    payload: dict[str, Any],
    previous_revision,
    *,
    market_data_provider: MarketDataProvider,
) -> ProposalRevisionContent:
    details = await _goal_details_with_snapshot(
        payload,
        market_data_provider=market_data_provider,
    )
    summary = str(
        details.get("title") or previous_revision.summary or "Goal definition"
    ).strip()
    return ProposalRevisionContent(
        summary=summary or "Goal definition",
        details=details,
        impact_snapshot={
            "priority": details.get("priority"),
            "factor_count": len(details.get("factors") or []),
            "target_amount": (details.get("funding_plan") or {}).get("target_amount"),
            "currency": (details.get("funding_plan") or {}).get("currency"),
            "lifecycle_state": details.get("lifecycle_state"),
        },
    )


async def _goal_lifecycle_revision_content(
    payload: dict[str, Any],
    previous_revision,
    *,
    market_data_provider: MarketDataProvider,
) -> ProposalRevisionContent:
    goal = await LedgerGoalRepository(
        market_data_provider=market_data_provider
    ).get_by_id(str(payload.get("goal_id") or ""))
    if goal is None:
        raise ValueError("Goal not found")
    title = str(goal["definition"]["title"])
    to_state = str(payload.get("to_state") or "")
    return ProposalRevisionContent(
        summary=previous_revision.summary or f"{title} → {to_state}",
        details={
            "goal_id": goal["id"],
            "title": title,
            "from_state": goal["lifecycle_state"],
            "to_state": to_state,
            "reason": payload.get("reason"),
        },
        impact_snapshot={
            "from_state": goal["lifecycle_state"],
            "to_state": to_state,
        },
    )


def _goal_operational_state(goal: dict[str, Any]) -> dict[str, Any]:
    definition = goal.get("definition")
    if not isinstance(definition, dict) or not definition.get("id"):
        raise ValueError("Goal current definition is unavailable")
    funding = goal.get("funding")
    state = GoalExpectedOperationalState.model_validate(
        {
            "definition_revision_id": definition["id"],
            "lifecycle_state": goal.get("lifecycle_state"),
            "funding_binding_revision": (
                funding.get("binding_revision") if isinstance(funding, dict) else None
            ),
        }
    )
    return state.model_dump(mode="json")


async def _assert_goal_operational_state_fresh(
    payload: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    goal = await LedgerGoalRepository(
        market_data_provider=market_data_provider
    ).get_by_id(str(payload.get("goal_id") or ""))
    if goal is None:
        raise ValueError("Goal not found")
    expected = GoalExpectedOperationalState.model_validate(
        payload.get("expected_state")
    ).model_dump(mode="json")
    if _goal_operational_state(goal) != expected:
        raise ValueError("Goal operational state changed; create a fresh proposal")
    return goal


async def _goal_funding_binding_actionability(
    payload: dict[str, Any],
    *,
    action: str,
    market_data_provider: MarketDataProvider,
) -> GoalFundingBindingActionability:
    goal_id = str(payload.get("goal_id") or "")
    if not goal_id:
        raise ValueError("goal_id is required")
    actionability = await GoalFundingActionService(
        market_data_provider=market_data_provider
    ).preview_binding(
        goal_id=goal_id,
        action=action,
        funding_mode=(
            str(payload.get("funding_mode") or "") or None
            if action != "unbind"
            else None
        ),
        existing_account_id=(
            str(payload.get("existing_account_id") or "") or None
            if action != "unbind"
            else None
        ),
        include_account_balance=(
            payload.get("include_account_balance") if action != "unbind" else None
        ),
        funds_disposition=(
            payload.get("funds_disposition") if action == "rebind" else None
        ),
    )
    if not actionability.can_execute:
        raise ValueError(" ".join(actionability.blockers))
    return actionability


def _goal_funding_binding_details(
    actionability: GoalFundingBindingActionability,
    *,
    reason: object = None,
) -> dict[str, Any]:
    return {
        **_goal_exact_json_value(actionability.model_dump(mode="python")),
        "reason": reason,
    }


async def _goal_funding_binding_revision_content(
    payload: dict[str, Any],
    previous_revision,
    *,
    market_data_provider: MarketDataProvider,
) -> ProposalRevisionContent:
    action = str(payload.get("action") or "")
    actionability = await _goal_funding_binding_actionability(
        payload,
        action=action,
        market_data_provider=market_data_provider,
    )
    expected_state = actionability.expected_state.model_dump(mode="json")
    if expected_state != payload.get("expected_state"):
        raise ValueError("Goal operational state changed; create a fresh proposal")
    details = _goal_funding_binding_details(
        actionability,
        reason=payload.get("reason"),
    )
    return ProposalRevisionContent(
        summary=(
            previous_revision.summary
            or f"{action.capitalize()} funding for {details['goal_title']}"
        ),
        details=details,
        impact_snapshot={
            "action": action,
            "plan_currency": details["plan_currency"],
            "funding_mode": details["funding_mode"],
            "selected_account_id": details["selected_account_id"],
            "current_binding_revision": details["current_binding_revision"],
            "current_funding_amount": details["current_funding_amount"],
        },
    )


def _goal_transfer_payload(
    quote: GoalTransferQuote,
    *,
    idempotency_key: str,
) -> dict[str, Any]:
    return {
        "write_payload": _goal_exact_json_value(
            quote.write_payload.model_dump(mode="python")
        ),
        "idempotency_key": idempotency_key,
    }


def _goal_transfer_details(quote: GoalTransferQuote) -> dict[str, Any]:
    return _goal_exact_json_value(quote.preview.model_dump(mode="python"))


def _goal_transfer_command(
    payload: dict[str, Any],
    *,
    direction: str,
) -> GoalTransferWriteCommand:
    request_model = (
        GoalContributionRequest if direction == "contribution" else GoalReleaseRequest
    )
    request = request_model.model_validate(payload)
    command = GoalTransferWriteCommand.model_validate(
        request.write_payload.model_dump(mode="python")
    )
    if command.direction != direction:
        raise ValueError("Goal transfer direction does not match its action type")
    return command


async def _normalize_transaction_payload(
    payload: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
    batch: _TransactionBatchReferences | None = None,
) -> dict[str, Any]:
    if batch is None:
        cache = proposal_validation_cache()
        batch = (
            cache.setdefault("transaction_references", _TransactionBatchReferences())
            if cache is not None
            else _TransactionBatchReferences()
        )
    resolved_arguments, accounts, _categories = await _resolve_transaction_references(
        payload,
        market_data_provider=market_data_provider,
        references=batch.catalog,
    )
    batch.catalog = accounts, _categories
    resolved_arguments = await _normalize_cross_currency_transfer_settlement(
        resolved_arguments,
        market_data_provider=market_data_provider,
        accounts=accounts,
    )
    if float(resolved_arguments.get("amount", 0)) <= 0:
        raise ValueError("amount must be positive")
    account_id = str(resolved_arguments.get("source_account_id") or "")
    if not account_id:
        raise ValueError("source_account_id is required")
    if account_id not in batch.accounts_checked:
        await _assert_account_exists(
            account_id, market_data_provider=market_data_provider
        )
        batch.accounts_checked.add(account_id)
    if not str(resolved_arguments.get("currency") or "").strip():
        resolved_arguments["currency"] = await _account_currency(
            account_id,
            market_data_provider=market_data_provider,
        )
    if resolved_arguments.get("destination_account_id"):
        destination = str(resolved_arguments["destination_account_id"])
        if destination not in batch.accounts_checked:
            await _assert_account_exists(
                destination, market_data_provider=market_data_provider
            )
            batch.accounts_checked.add(destination)
    if resolved_arguments.get("category_id"):
        category_id = str(resolved_arguments["category_id"])
        expected_type = (
            "income" if resolved_arguments.get("type") == "income" else "expense"
        )
        if (category_id, expected_type) not in batch.categories_checked:
            await _assert_category_exists(
                category_id,
                market_data_provider=market_data_provider,
                expected_type=expected_type,
            )
            batch.categories_checked.add((category_id, expected_type))
    date.fromisoformat(
        str(
            resolved_arguments.get("date") or resolved_arguments.get("transaction_date")
        )
    )
    return dict(resolved_arguments)


async def _normalize_transaction_patched_payload(
    payload: dict[str, Any],
    previous_payload: dict[str, Any],
    patch: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    changed = {key for key in patch if payload.get(key) != previous_payload.get(key)}
    quote_basis_changed = bool(
        changed
        & {
            "amount",
            "currency",
            "source_account_id",
            "type",
            "date",
            "transaction_date",
        }
    )
    settlement_changed = bool(changed & {"settled_amount", "settled_currency"})
    inputs = dict(payload)
    if quote_basis_changed or settlement_changed:
        # Only a user edit may replace a frozen quote. Metadata edits retain it;
        # financial edits author a new quote or explicit settlement revision.
        if previous_payload.get("fx_rate_source") == "fx_rates" and quote_basis_changed:
            for field in ("settled_amount", "settled_currency"):
                if field not in changed:
                    inputs.pop(field, None)
        for field in (
            "original_amount",
            "original_currency",
            "executed_fx_rate",
            "fx_rate_source",
        ):
            inputs.pop(field, None)
        if inputs.get("entry_kind") == "foreign_purchase":
            inputs.pop("entry_kind")
    return await _normalize_transaction_payload(
        inputs, market_data_provider=market_data_provider
    )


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


async def _normalize_subscription_payload(
    payload: dict[str, Any], *, market_data_provider: MarketDataProvider
) -> dict[str, Any]:
    request = SubscriptionCreateRequest.model_validate(payload)
    normalize_subscription_money(request.amount, request.currency)
    await _assert_account_exists(
        request.account_id, market_data_provider=market_data_provider
    )
    if request.category_id is not None:
        await _assert_category_exists(
            request.category_id,
            market_data_provider=market_data_provider,
            expected_type="expense",
        )
    normalized = request.model_dump(mode="python")
    normalized["tags"] = normalize_transaction_tags_for_write(request.tags)
    return to_jsonable_python(normalized)


async def _normalize_update_subscription_payload(
    payload: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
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
            "active": payload.get("active"),
        }
    )
    patch = request.patch.model_dump(exclude_unset=True) if request.patch else None
    if patch:
        await _validate_subscription_update_patch_references(
            patch, market_data_provider=market_data_provider
        )
        if "tags" in patch:
            patch["tags"] = normalize_transaction_tags_for_write(patch["tags"])
    command = {
        key: value
        for key, value in request.model_dump(mode="python", exclude={"patch"}).items()
        if value is not None
    }
    if patch:
        command["patch"] = patch
    return to_jsonable_python({"subscription_id": subscription_id, **command})


def _validate_subscription_update_patch(raw_patch: Any) -> dict[str, Any]:
    if not isinstance(raw_patch, dict):
        raise ValueError("patch is required")
    patch = SubscriptionMetadataPatch.model_validate(raw_patch).model_dump(
        exclude_unset=True
    )
    if not patch:
        raise ValueError("patch must be non-empty")
    return patch


def _subscription_metadata_value_changed(
    key: str,
    current: Any,
    proposed: Any,
) -> bool:
    if key == "amount":
        if current is None or proposed is None:
            return current is not proposed
        return Decimal(str(current)) != Decimal(str(proposed))
    if key == "currency":
        return str(current or "").strip().upper() != str(proposed or "").strip().upper()
    if key == "tags":
        current_tags = normalize_transaction_tags_for_write(list(current or []))
        proposed_tags = normalize_transaction_tags_for_write(list(proposed or []))
        return current_tags != proposed_tags
    if key in {"name", "account_id", "category_id", "source_url"}:
        current_text = str(current).strip() if current is not None else None
        proposed_text = str(proposed).strip() if proposed is not None else None
        return current_text != proposed_text
    return current != proposed


def _subscription_changed_metadata_patch(
    current: Mapping[str, Any],
    patch: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        key: value
        for key, value in patch.items()
        if _subscription_metadata_value_changed(key, current.get(key), value)
    }


async def _validate_subscription_update_patch_references(
    patch: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
) -> None:
    if "account_id" in patch:
        await _assert_account_exists(
            str(patch.get("account_id") or ""),
            market_data_provider=market_data_provider,
        )
    if "category_id" in patch and patch.get("category_id") is not None:
        await _assert_category_exists(
            str(patch["category_id"]),
            market_data_provider=market_data_provider,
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


async def _normalize_installment_payload(
    payload: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    payload = dict(payload)
    if not str(payload.get("currency") or "").strip():
        payload["currency"] = await _account_currency(
            payload.get("account_id"),
            market_data_provider=market_data_provider,
        )
    if not str(payload.get("frequency") or "").strip():
        raise ValueError("frequency is required")
    await _assert_account_exists(
        str(payload.get("account_id") or ""),
        market_data_provider=market_data_provider,
    )
    linked_purchase = bool(payload.get("source_transaction_id"))
    exclude_from_budget = linked_purchase or bool(payload.get("exclude_from_budget"))
    exclude_from_ei = linked_purchase or bool(payload.get("exclude_from_ei"))
    if not exclude_from_ei and not str(payload.get("category_id") or "").strip():
        raise ValueError("category_id is required")
    if str(payload.get("category_id") or "").strip():
        await _assert_category_exists(
            str(payload["category_id"]),
            market_data_provider=market_data_provider,
            expected_type="expense",
        )
    date.fromisoformat(str(payload["start_date"]))
    normalized = _normalize_installment_amounts(payload)
    normalized.update(
        {
            "tags": (
                _normalize_required_installment_tags(payload.get("tags"))
                if not exclude_from_ei
                else list(payload.get("tags") or [])
            ),
            "exclude_from_budget": exclude_from_budget,
            "exclude_from_ei": exclude_from_ei,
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


async def _normalize_installment_patched_payload(
    payload: dict[str, Any],
    _previous_payload: dict[str, Any],
    _patch: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    # Editing authors a new revision from input terms. Derived values from the
    # previous revision are not additional user assertions. In particular,
    # regular_payment_amount remains an explicit assertion and is not removed.
    inputs = dict(payload)
    for field in (
        "total_amount",
        "original_amount",
        "installment_amount",
        "fee_total",
        "fee_per_period",
        "next_due_date",
    ):
        inputs.pop(field, None)
    return await _normalize_installment_payload(
        inputs, market_data_provider=market_data_provider
    )


async def _normalize_create_goal_payload(payload: dict[str, Any]) -> dict[str, Any]:
    normalized = GoalCreateRequest.model_validate(
        {
            "idempotency_key": payload.get("idempotency_key"),
            "definition": payload.get("definition"),
        }
    ).model_dump(mode="json")
    if payload.get("funding_binding") is not None:
        if normalized["definition"].get("funding_plan") is None:
            raise ValueError("A funding binding requires a funding plan")
        normalized["funding_binding"] = GoalCreationFundingBinding.model_validate(
            payload["funding_binding"]
        ).model_dump(mode="json", exclude_none=True)
    for key in (
        "_base_factor_catalog_version",
        "_base_factor_actionability_fingerprint",
    ):
        if key in payload:
            normalized[key] = payload[key]
    return normalized


async def _normalize_goal_definition_revision_payload(
    payload: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
    freeze_expected_state: bool = False,
) -> dict[str, Any]:
    goal_id = str(payload.get("goal_id") or "").strip()
    if not goal_id:
        raise ValueError("goal_id is required")
    goal = await LedgerGoalRepository(
        market_data_provider=market_data_provider
    ).get_by_id(goal_id)
    if goal is None:
        raise ValueError("Goal not found")
    request = GoalDefinitionRevisionRequest.model_validate(
        {
            "idempotency_key": payload.get("idempotency_key"),
            "expected_state": (
                _goal_operational_state(goal)
                if freeze_expected_state
                else payload.get("expected_state")
            ),
            "definition": payload.get("definition"),
        }
    )
    definition = request.definition.model_dump(mode="json")
    if isinstance(goal.get("funding"), dict):
        current_plan = goal.get("definition", {}).get("funding_plan")
        revised_plan = definition.get("funding_plan")
        current_currency = (
            str(current_plan.get("currency") or "").upper()
            if isinstance(current_plan, dict)
            else ""
        )
        revised_currency = (
            str(revised_plan.get("currency") or "").upper()
            if isinstance(revised_plan, dict)
            else ""
        )
        if not revised_currency or revised_currency != current_currency:
            raise ValueError(
                "Release and unbind Goal funding before removing or changing the "
                "funding-plan currency"
            )
    return {
        "goal_id": goal_id,
        "idempotency_key": request.idempotency_key,
        "expected_state": request.expected_state.model_dump(mode="json"),
        "definition": definition,
        **(
            {"_base_factor_catalog_version": payload["_base_factor_catalog_version"]}
            if payload.get("_base_factor_catalog_version")
            else {}
        ),
        **(
            {
                "_base_factor_actionability_fingerprint": payload[
                    "_base_factor_actionability_fingerprint"
                ]
            }
            if payload.get("_base_factor_actionability_fingerprint")
            else {}
        ),
    }


async def _normalize_goal_lifecycle_payload(
    payload: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
    freeze_expected_state: bool = False,
) -> dict[str, Any]:
    goal_id = str(payload.get("goal_id") or "").strip()
    if not goal_id:
        raise ValueError("goal_id is required")
    goal = await LedgerGoalRepository(
        market_data_provider=market_data_provider
    ).get_by_id(goal_id)
    if goal is None:
        raise ValueError("Goal not found")
    transition = GoalLifecycleTransitionRequest.model_validate(
        {
            "to_state": payload.get("to_state"),
            "reason": payload.get("reason"),
            "idempotency_key": payload.get("idempotency_key"),
            "expected_state": (
                _goal_operational_state(goal)
                if freeze_expected_state
                else payload.get("expected_state")
            ),
        }
    )
    current_state = str(goal["lifecycle_state"])
    to_state = transition.to_state.value
    raw_targets = goal.get("allowed_lifecycle_targets")
    if not isinstance(raw_targets, list):
        raise ValueError("Goal lifecycle actionability is unavailable")
    targets = tuple(str(target) for target in raw_targets)
    if to_state not in targets:
        if to_state == "archived" and goal.get("funding"):
            raise ValueError(
                "Funded Goals must use goal.archive so funds and lifecycle "
                "are settled atomically"
            )
        raise ValueError(
            f"Invalid Goal lifecycle transition: {current_state} -> {to_state}"
        )
    return {
        "goal_id": goal_id,
        **transition.model_dump(mode="json"),
    }


async def _normalize_goal_funding_binding_payload(
    payload: dict[str, Any],
    *,
    action: str,
    market_data_provider: MarketDataProvider,
    freeze_expected_state: bool = False,
    actionability: GoalFundingBindingActionability | None = None,
) -> dict[str, Any]:
    goal_id = str(payload.get("goal_id") or "").strip()
    if not goal_id:
        raise ValueError("goal_id is required")
    if action not in {"bind", "rebind", "unbind"}:
        raise ValueError("action must be bind, rebind, or unbind")
    actionability = actionability or await _goal_funding_binding_actionability(
        payload,
        action=action,
        market_data_provider=market_data_provider,
    )
    if actionability.action != action or actionability.goal_id != goal_id:
        raise ValueError("Goal funding actionability identity mismatch")

    request_payload = {
        key: value
        for key, value in payload.items()
        if key
        in {
            "funding_mode",
            "existing_account_id",
            "include_account_balance",
            "reason",
            "funds_disposition",
            "idempotency_key",
            "expected_state",
            "expected_funding_source_revision",
        }
    }
    if freeze_expected_state:
        request_payload["expected_state"] = actionability.expected_state.model_dump(
            mode="json"
        )
        if action == "rebind":
            request_payload["expected_funding_source_revision"] = (
                actionability.current_funding_source_revision
            )
    if action == "bind":
        request = GoalFundingBindRequest.model_validate(request_payload)
    elif action == "rebind":
        request = GoalFundingRebindRequest.model_validate(request_payload)
    else:
        request = GoalFundingUnbindRequest.model_validate(request_payload)
    expected_state = actionability.expected_state.model_dump(mode="json")
    if request.expected_state.model_dump(mode="json") != expected_state:
        raise ValueError("Goal operational state changed; create a fresh proposal")

    normalized = {
        "action": action,
        "goal_id": goal_id,
        **request.model_dump(mode="json", exclude_none=True),
        "expected_state": request.expected_state.model_dump(mode="json"),
    }
    return normalized


async def _normalize_goal_funding_bind_payload(
    payload: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
    freeze_expected_state: bool = False,
    actionability: GoalFundingBindingActionability | None = None,
) -> dict[str, Any]:
    return await _normalize_goal_funding_binding_payload(
        payload,
        action="bind",
        market_data_provider=market_data_provider,
        freeze_expected_state=freeze_expected_state,
        actionability=actionability,
    )


async def _normalize_goal_funding_rebind_payload(
    payload: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
    freeze_expected_state: bool = False,
    actionability: GoalFundingBindingActionability | None = None,
) -> dict[str, Any]:
    return await _normalize_goal_funding_binding_payload(
        payload,
        action="rebind",
        market_data_provider=market_data_provider,
        freeze_expected_state=freeze_expected_state,
        actionability=actionability,
    )


async def _normalize_goal_funding_unbind_payload(
    payload: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
    freeze_expected_state: bool = False,
    actionability: GoalFundingBindingActionability | None = None,
) -> dict[str, Any]:
    return await _normalize_goal_funding_binding_payload(
        payload,
        action="unbind",
        market_data_provider=market_data_provider,
        freeze_expected_state=freeze_expected_state,
        actionability=actionability,
    )


async def _normalize_goal_contribution_payload(
    payload: dict[str, Any],
) -> dict[str, Any]:
    request = GoalContributionRequest.model_validate(payload)
    return _goal_exact_json_value(request.model_dump(mode="python"))


async def _normalize_goal_release_payload(payload: dict[str, Any]) -> dict[str, Any]:
    request = GoalReleaseRequest.model_validate(payload)
    return _goal_exact_json_value(request.model_dump(mode="python"))


async def _normalize_goal_archive_payload(
    payload: dict[str, Any],
) -> dict[str, Any]:
    request = GoalArchiveRequest.model_validate(
        {
            "idempotency_key": payload.get("idempotency_key"),
            "write_payload": payload.get("write_payload"),
        }
    )
    return _goal_exact_json_value(request.model_dump(mode="python"))


async def _normalize_credit_card_payment_payload(
    payload: dict[str, Any],
) -> dict[str, Any]:
    return CreditCardPaymentActionCommand.model_validate(payload).model_dump(
        mode="json"
    )


async def _normalize_create_goal_patched_payload(
    payload: dict[str, Any],
    _previous_payload: dict[str, Any],
    _patch: dict[str, Any],
) -> dict[str, Any]:
    return await _normalize_create_goal_payload(
        {
            **payload,
            "idempotency_key": _new_goal_command_idempotency_key("create"),
        }
    )


async def _normalize_goal_definition_revision_patched_payload(
    payload: dict[str, Any],
    _previous_payload: dict[str, Any],
    _patch: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    goal_id = str(payload.get("goal_id") or "").strip()
    return await _normalize_goal_definition_revision_payload(
        {
            **payload,
            "idempotency_key": _new_goal_command_idempotency_key(
                "definition-revision",
                goal_id=goal_id,
            ),
        },
        market_data_provider=market_data_provider,
        freeze_expected_state=True,
    )


async def _normalize_goal_lifecycle_patched_payload(
    payload: dict[str, Any],
    _previous_payload: dict[str, Any],
    _patch: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    goal_id = str(payload.get("goal_id") or "").strip()
    return await _normalize_goal_lifecycle_payload(
        {
            **payload,
            "idempotency_key": _new_goal_command_idempotency_key(
                "lifecycle-transition",
                goal_id=goal_id,
            ),
        },
        market_data_provider=market_data_provider,
        freeze_expected_state=True,
    )


async def _normalize_goal_funding_binding_patched_payload(
    payload: dict[str, Any],
    _previous_payload: dict[str, Any],
    _patch: dict[str, Any],
    *,
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    action = str(payload.get("action") or "").strip()
    normalizers = {
        "bind": _normalize_goal_funding_bind_payload,
        "rebind": _normalize_goal_funding_rebind_payload,
        "unbind": _normalize_goal_funding_unbind_payload,
    }
    normalizer = normalizers.get(action)
    if normalizer is None:
        raise ValueError("action must be bind, rebind, or unbind")
    goal_id = str(payload.get("goal_id") or "").strip()
    return await normalizer(
        {
            **payload,
            "idempotency_key": _new_goal_command_idempotency_key(
                f"funding-{action}",
                goal_id=goal_id,
            ),
        },
        market_data_provider=market_data_provider,
        freeze_expected_state=True,
    )


_PROPOSAL_GROUP_MEMO_MAX_LEN = 4000


def _proposal_group_memo_from_arguments(arguments: dict[str, Any]) -> str:
    """Group memo stored as proposal `summary`; empty hides Memo in the client."""
    raw = arguments.get("memo")
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    if len(text) > _PROPOSAL_GROUP_MEMO_MAX_LEN:
        return text[:_PROPOSAL_GROUP_MEMO_MAX_LEN]
    return text


@dataclass
class _TransactionBatchReferences:
    """One proposal construction's references; never shared across requests."""

    catalog: tuple[list[dict[str, Any]], list[dict[str, Any]]] | None = None
    accounts_checked: set[str] = dataclass_field(default_factory=set)
    categories_checked: set[tuple[str, str]] = dataclass_field(default_factory=set)
