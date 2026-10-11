"""Approved statement controls reuse the account-page repository writes."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from vestry.ledger.business_date import ledger_business_date
from vestry.ledger.db import ledger_unit_of_work_scope, session_scope
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
    statement_control_snapshot,
)
from vestry.market.tools import MarketDataProvider


class StatementControlArguments(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    account_id: str
    statement_id: str
    action: Literal["close", "reopen", "disable_carry_forward", "restore_carry_forward"]
    note: str | None = None


class StatementControlCommand(BaseModel):
    """Durable approval command; independent of the assistant's action vocabulary."""

    model_config = ConfigDict(strict=True, extra="forbid")

    account_id: str
    statement_id: str
    control: Literal["reminders", "carry_forward"]
    enabled: bool
    note: str | None = None
    action_contract_ref: Literal["propose_credit_card_statement_control@1"]
    expected_snapshot: dict[str, Any]


async def prepare_statement_control(
    arguments: dict[str, Any], *, market_data_provider: MarketDataProvider
) -> dict[str, Any]:
    request = StatementControlArguments.model_validate(arguments)
    control = "reminders" if request.action in {"close", "reopen"} else "carry_forward"
    enabled = request.action in {"reopen", "restore_carry_forward"}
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
    snapshot = statement_control_snapshot(row, control)
    if snapshot["enabled"] == enabled:
        raise ValueError("Statement control already has the requested state")
    command = StatementControlCommand(
        account_id=request.account_id,
        statement_id=request.statement_id,
        note=request.note,
        control=control,
        enabled=enabled,
        action_contract_ref="propose_credit_card_statement_control@1",
        expected_snapshot=snapshot,
    )
    action = (
        ("Reopen statement" if enabled else "Close statement as handled")
        if control == "reminders"
        else ("Restore carry forward" if enabled else "Disable carry forward")
    )
    return {
        "tool_summary": (
            f"Prepared {action} for statement {request.statement_id}, "
            f"closing {row['closing_date']}; awaiting approval."
        ),
        "payload": command.model_dump(mode="json"),
        "summary": action,
        "details": {
            "action": action,
            "operation": request.action,
            "account_id": request.account_id,
            "account_name": account["name"],
            "card_network": account.get("card_network"),
            "card_last4": account.get("card_last4"),
            "statement_id": request.statement_id,
            "closing_date": row["closing_date"],
            "due_date": row["due_date"],
            "control": control,
            "enabled": enabled,
            "previous_enabled": snapshot["enabled"],
            "as_of": as_of.isoformat(),
            "manually_closed_after": (
                not enabled if control == "reminders" else row["manually_closed"]
            ),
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
        "manually_closed": row["manually_closed"],
        "carry_forward_disabled": row["carry_forward_disabled"],
    }
