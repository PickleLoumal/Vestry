"""
Proposal-based ledger write tools for the unified Responses agent.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from vestry.application.services.proposal_models import grouped_tool_result
from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore
from vestry.application.services.transaction_write import TransactionWriteService
from vestry.config import settings
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel, CategoryModel, PiggyBankModel
from vestry.ledger.repositories.budget import LedgerBudgetRepository
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.piggy_bank import LedgerPiggyBankRepository
from vestry.ledger.repositories.proposal_store import PostgresProposalStore
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository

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
    async with session_scope() as session:
        row = await session.get(AccountModel, TransactionWriteService()._coerce_uuid(account_id))
        if row is None:
            raise ValueError("Account not found")


async def _assert_category_exists(category_id: str) -> None:
    async with session_scope() as session:
        row = await session.get(CategoryModel, TransactionWriteService()._coerce_uuid(category_id))
        if row is None:
            raise ValueError("Category not found")


async def _assert_piggy_bank_exists(piggy_bank_id: str) -> None:
    async with session_scope() as session:
        row = await session.get(PiggyBankModel, TransactionWriteService()._coerce_uuid(piggy_bank_id))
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
        "accounts_display": accounts_line,
        "category_display": category_line,
        "tags_display": tags_line,
        "posting_date_display": date_line,
    }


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

    destination_account_reference = str(arguments.get("destination_account_id") or "").strip()
    if destination_account_reference and not _is_uuid_reference(destination_account_reference):
        matched_destination_account = _match_account_reference(
            destination_account_reference,
            accounts,
        )
        if matched_destination_account is not None and matched_destination_account.get("id"):
            resolved_arguments["destination_account_id"] = str(matched_destination_account["id"])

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


def _proposal_output(record, *, summary: str) -> dict[str, Any]:
    payload = record.model_dump(mode="json")
    return {
        "summary": summary,
        "proposal": payload,
    }


def create_default_proposal_service() -> ProposalService:
    async def _create_transaction(payload: dict[str, Any]) -> dict[str, Any]:
        service = TransactionWriteService()
        return await service.create_transaction(dict(payload))

    async def _create_budget(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerBudgetRepository()
        return await repo.upsert(
            period_type=str(payload["period_type"]),
            period_value=str(payload["period_value"]),
            amount=Decimal(str(payload["amount"])),
            currency=str(payload.get("currency") or "HKD"),
            comparison_amount_base=(
                Decimal(str(payload["comparison_amount_base"]))
                if payload.get("comparison_amount_base") is not None
                else None
            ),
            comparison_currency=(
                str(payload["comparison_currency"])
                if payload.get("comparison_currency") is not None
                else None
            ),
            comparison_policy=str(payload.get("comparison_policy") or "fixed_at_create"),
            category_id=(
                str(payload["category_id"])
                if payload.get("category_id") is not None
                else None
            ),
        )

    async def _create_subscription(payload: dict[str, Any]) -> dict[str, Any]:
        repo = LedgerSubscriptionRepository()
        return await repo.create(
            name=str(payload["name"]),
            amount=Decimal(str(payload["amount"])),
            currency=str(payload.get("currency") or "HKD"),
            frequency=str(payload.get("frequency") or "monthly"),
            next_billing_date=date.fromisoformat(str(payload["next_billing_date"])),
            category_id=(
                str(payload["category_id"])
                if payload.get("category_id") is not None
                else None
            ),
            account_id=str(payload["account_id"]),
            auto_post=bool(payload.get("auto_post", False)),
            active=bool(payload.get("active", True)),
        )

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
            auto_post=bool(payload.get("auto_post", False)),
            exclude_from_budget=bool(payload.get("exclude_from_budget", False)),
            exclude_from_ei=bool(payload.get("exclude_from_ei", False)),
            notes=str(payload["notes"]) if payload.get("notes") is not None else None,
        )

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

    store = (
        InMemoryProposalStore()
        if settings.proposal_store_backend == "memory"
        else PostgresProposalStore()
    )
    return ProposalService(
        store=store,
        executors={
            "create_transaction": _create_transaction,
            "create_budget": _create_budget,
            "create_subscription": _create_subscription,
            "create_installment": _create_installment,
            "savings_transfer": _savings_transfer,
        },
    )


def create_ledger_proposal_tools(
    proposal_service: ProposalService,
) -> tuple[list[dict[str, Any]], dict[str, ProposalToolHandler]]:
    tools = [
        _function_tool(
            name="propose_transactions",
            description=(
                "Prepare one or more transaction write proposals in a single batch. "
                "Requires one user approval gate to commit all rows atomically."
            ),
            parameters={
                "type": "object",
                "properties": {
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
                                "description": {"type": "string"},
                                "date": {"type": "string"},
                                "source_account_id": {"type": "string"},
                                "destination_account_id": {"type": "string"},
                                "category_id": {"type": "string"},
                                "tags": {"type": "array", "items": {"type": "string"}},
                            },
                            "required": ["type", "amount", "description", "date", "source_account_id"],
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
            description="Prepare a transaction write proposal that requires explicit user approval before execution.",
            parameters={
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["expense", "income", "transfer"]},
                    "amount": {"type": "number"},
                    "currency": {"type": "string", "default": "HKD"},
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
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["type", "amount", "description", "date", "source_account_id"],
                "additionalProperties": True,
            },
        ),
        _function_tool(
            name="propose_budget",
            description="Prepare a budget upsert proposal that requires explicit user approval before execution.",
            parameters={
                "type": "object",
                "properties": {
                    "period_type": {"type": "string", "enum": ["week", "month", "year"]},
                    "period_value": {"type": "string"},
                    "amount": {"type": "number"},
                    "currency": {"type": "string", "default": "HKD"},
                    "comparison_amount_base": {"type": "number"},
                    "comparison_currency": {"type": "string"},
                    "comparison_policy": {"type": "string"},
                    "category_id": {"type": "string"},
                },
                "required": ["period_type", "period_value", "amount"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_subscription",
            description="Prepare a recurring subscription proposal that requires explicit user approval before execution.",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "amount": {"type": "number"},
                    "currency": {"type": "string", "default": "HKD"},
                    "frequency": {
                        "type": "string",
                        "enum": ["weekly", "monthly", "quarterly", "yearly"],
                    },
                    "next_billing_date": {"type": "string"},
                    "category_id": {"type": "string"},
                    "account_id": {"type": "string"},
                    "auto_post": {"type": "boolean", "default": False},
                    "active": {"type": "boolean", "default": True},
                },
                "required": ["name", "amount", "next_billing_date", "account_id"],
                "additionalProperties": False,
            },
        ),
        _function_tool(
            name="propose_installment",
            description="Prepare an installment plan proposal that requires explicit user approval before execution.",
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
                    "installments_total": {"type": "integer"},
                    "installment_amount": {"type": "number"},
                    "start_date": {"type": "string"},
                    "next_due_date": {"type": "string"},
                    "account_id": {"type": "string"},
                    "category_id": {"type": "string"},
                    "original_amount": {"type": "number"},
                    "fee_total": {"type": "number"},
                    "fee_per_period": {"type": "number"},
                    "source_transaction_id": {"type": "string"},
                    "auto_post": {"type": "boolean", "default": False},
                    "exclude_from_budget": {"type": "boolean", "default": False},
                    "exclude_from_ei": {"type": "boolean", "default": False},
                    "notes": {"type": "string"},
                },
                "required": [
                    "name",
                    "total_amount",
                    "installments_total",
                    "installment_amount",
                    "start_date",
                    "account_id",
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
                    "direction": {"type": "string", "enum": ["add", "remove"], "default": "add"},
                    "from_account_id": {"type": "string"},
                    "to_account_id": {"type": "string"},
                },
                "required": ["piggy_bank_id", "amount", "from_account_id", "to_account_id"],
                "additionalProperties": False,
            },
        ),
    ]

    async def _validate_and_build_transaction_entry(
        txn_arguments: dict[str, Any],
    ) -> dict[str, Any]:
        resolved_arguments, accounts, categories = await _resolve_transaction_references(
            txn_arguments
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
            str(resolved_arguments.get("date") or resolved_arguments.get("transaction_date"))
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
            "summary": str(resolved_arguments.get("description") or "").strip() or "Transaction",
            "details": display_details,
        }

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
            summary="Review and approve the transactions below.",
            entries=entries,
            assign_legacy_ids_for_single_item=False,
        )
        summary = f"Prepared {n} transaction proposals" if n > 1 else "Prepared 1 transaction proposal"
        return grouped_tool_result(
            document=doc,
            summary=summary,
            include_legacy_single_proposal=False,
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
        entry = await _validate_and_build_transaction_entry(arguments)
        doc = await proposal_service.create_group_transaction_batch(
            session_id=context.session_id,
            actor=context.actor,
            title="1 transaction ready",
            summary="Review and approve the transactions below.",
            entries=[entry],
            assign_legacy_ids_for_single_item=True,
        )
        return grouped_tool_result(
            document=doc,
            summary="Create transaction proposal",
            include_legacy_single_proposal=True,
        )

    async def propose_budget(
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
        if arguments.get("category_id"):
            await _assert_category_exists(str(arguments["category_id"]))
        record = await proposal_service.create_proposal(
            session_id=context.session_id,
            actor=context.actor,
            action_type="create_budget",
            payload=dict(arguments),
            impact_snapshot={"budget_amount": arguments.get("amount")},
            summary="Create budget proposal",
            details={
                "period_type": str(arguments.get("period_type") or ""),
                "period_value": str(arguments.get("period_value") or ""),
            },
        )
        return _proposal_output(record, summary="Create budget proposal")

    async def propose_subscription(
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
        await _assert_account_exists(str(arguments.get("account_id") or ""))
        if arguments.get("category_id"):
            await _assert_category_exists(str(arguments["category_id"]))
        date.fromisoformat(str(arguments["next_billing_date"]))
        record = await proposal_service.create_proposal(
            session_id=context.session_id,
            actor=context.actor,
            action_type="create_subscription",
            payload=dict(arguments),
            impact_snapshot={"monthly_commitment": arguments.get("amount")},
            summary="Create subscription proposal",
            details={
                "name": str(arguments.get("name") or ""),
                "currency": str(arguments.get("currency") or "HKD"),
            },
        )
        return _proposal_output(record, summary="Create subscription proposal")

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
        if float(arguments.get("total_amount", 0)) <= 0:
            raise ValueError("total_amount must be positive")
        await _assert_account_exists(str(arguments.get("account_id") or ""))
        if arguments.get("category_id"):
            await _assert_category_exists(str(arguments["category_id"]))
        date.fromisoformat(str(arguments["start_date"]))
        if arguments.get("next_due_date"):
            date.fromisoformat(str(arguments["next_due_date"]))
        record = await proposal_service.create_proposal(
            session_id=context.session_id,
            actor=context.actor,
            action_type="create_installment",
            payload=dict(arguments),
            impact_snapshot={"total_amount": arguments.get("total_amount")},
            summary="Create installment proposal",
            details={
                "name": str(arguments.get("name") or ""),
                "currency": str(arguments.get("currency") or "HKD"),
            },
        )
        return _proposal_output(record, summary="Create installment proposal")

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
        record = await proposal_service.create_proposal(
            session_id=context.session_id,
            actor=context.actor,
            action_type="savings_transfer",
            payload=dict(arguments),
            impact_snapshot={
                "direction": str(arguments.get("direction") or "add"),
                "amount": arguments.get("amount"),
            },
            summary="Create savings transfer proposal",
            details={
                "piggy_bank_id": str(arguments.get("piggy_bank_id") or ""),
            },
        )
        return _proposal_output(record, summary="Create savings transfer proposal")

    return tools, {
        "propose_transactions": propose_transactions,
        "propose_transaction": propose_transaction,
        "propose_budget": propose_budget,
        "propose_subscription": propose_subscription,
        "propose_installment": propose_installment,
        "propose_savings_transfer": propose_savings_transfer,
    }
