"""Approved statement controls reuse the account-page repository writes."""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.db import ledger_unit_of_work_scope, session_scope
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
    statement_control_snapshot,
)
from vestry.ledger.services.credit_card_statement_projection import (
    project_credit_card_statement,
)
from vestry.market.tools import MarketDataProvider


class StatementControlArguments(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    account_id: str
    statement_id: str
    control: Literal["reminders", "carry_forward"]
    enabled: bool
    note: str | None = None


class StatementControlCommand(StatementControlArguments):
    action_contract_ref: Literal["propose_credit_card_statement_control@1"]
    expected_snapshot: dict[str, Any]


async def prepare_statement_control(
    arguments: dict[str, Any], *, market_data_provider: MarketDataProvider
) -> dict[str, Any]:
    request = StatementControlArguments.model_validate(arguments)
    as_of = ledger_business_date()
    async with session_scope() as session:
        with ledger_unit_of_work_scope(session):
            # The canonical statement read holds the account lock through both reads.
            rows = await CreditCardStatementRepository().list_statements(
                request.account_id, as_of=as_of
            )
            account = await LedgerAccountRepository(
                market_data_provider=market_data_provider
            ).get_account_by_id(request.account_id)
            if not account or account.get("type") != "credit_card":
                raise ValueError("Credit card account not found")
    row = next((row for row in rows if row["id"] == request.statement_id), None)
    if row is None:
        raise ValueError("Credit card statement not found")
    snapshot = statement_control_snapshot(row, request.control)
    if snapshot["enabled"] == request.enabled:
        raise ValueError("Statement control already has the requested state")
    command = StatementControlCommand(
        **request.model_dump(),
        action_contract_ref="propose_credit_card_statement_control@1",
        expected_snapshot=snapshot,
    )
    action = (
        (
            "Enable statement reminders"
            if request.enabled
            else "Disable statement reminders"
        )
        if request.control == "reminders"
        else ("Restore carry forward" if request.enabled else "Disable carry forward")
    )
    manual_close_date = (
        (None if request.enabled else as_of)
        if request.control == "reminders"
        else (
            date.fromisoformat(row["manual_close_date"])
            if row["manual_close_date"]
            else None
        )
    )
    preview = project_credit_card_statement(
        statement_balance=row["statement_balance"],
        paid_amount=row["paid_amount"],
        closing_date=date.fromisoformat(row["closing_date"]),
        due_date=date.fromisoformat(row["due_date"]),
        manual_close_date=manual_close_date,
        as_of=as_of,
        currency=account["currency_code"],
    )
    return {
        "tool_summary": (
            f"Prepared {action} for statement {request.statement_id}, "
            f"closing {row['closing_date']}; awaiting approval. "
            f"As of {as_of.isoformat()}, "
            f"reminder_state before={row['reminder_state']}; "
            f"preview after approval={preview.reminder_state}; "
            f"obligation_state={preview.obligation_state}."
        ),
        "payload": command.model_dump(mode="json"),
        "summary": action,
        "details": {
            "action": action,
            "account_id": request.account_id,
            "account_name": account["name"],
            "card_network": account.get("card_network"),
            "card_last4": account.get("card_last4"),
            "statement_id": request.statement_id,
            "closing_date": row["closing_date"],
            "due_date": row["due_date"],
            "control": request.control,
            "enabled": request.enabled,
            "previous_enabled": snapshot["enabled"],
            "as_of": as_of.isoformat(),
            "reminder_state_before": row["reminder_state"],
            "reminder_state_after": preview.reminder_state,
            "obligation_state": preview.obligation_state,
            "currency": account["currency_code"],
            "current_balance": format(account["current_balance"], "f"),
            **{
                field: format(row[field], "f")
                for field in (
                    "statement_balance",
                    "remaining_due",
                    "paid_amount",
                    "cash_paid_amount",
                    "excluded_carry_amount",
                    "planned_payment_amount",
                )
            },
        },
    }


async def normalize_statement_control(payload: dict[str, Any]) -> dict[str, Any]:
    return StatementControlCommand.model_validate(payload).model_dump(mode="json")


async def execute_statement_control(payload: dict[str, Any]) -> dict[str, Any]:
    command = StatementControlCommand.model_validate(payload)
    repository = CreditCardStatementRepository()
    common = {
        "account_id": command.account_id,
        "statement_id": command.statement_id,
        "note": command.note,
        "expected_snapshot": command.expected_snapshot,
    }
    if command.control == "reminders":
        row = await repository.update_manual_close(**common, closed=not command.enabled)
    else:
        row = await repository.update_carry_forward(
            **common, disabled=not command.enabled
        )
    return {
        "account_id": command.account_id,
        "statement_id": row["id"],
        "closing_date": row["closing_date"],
        "reminders_enabled": not row["manually_closed"],
        "obligation_state": row["obligation_state"],
        "remaining_due": row["remaining_due"],
        "carry_forward_disabled": row["carry_forward_disabled"],
        "reminder_state": row["reminder_state"],
    }
