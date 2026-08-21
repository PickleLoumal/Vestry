from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from vestry.attribution.scope import scope_fingerprint
from vestry.ledger.models import GoalFundingOccurrenceBindingModel
from vestry.presentation.app import app
from vestry.presentation.schemas.goals import (
    GoalCommandReceiptResponse,
    GoalFundingHistoryResponse,
)


def test_goal_funding_occurrence_owns_identity_not_money_snapshot() -> None:
    columns = set(GoalFundingOccurrenceBindingModel.__table__.columns.keys())

    assert {
        "goal_id",
        "occurrence_key",
        "movement_kind",
        "binding_revision",
        "transaction_id",
    } <= columns
    assert {"amount", "currency", "source_account_name"}.isdisjoint(columns)


def test_goal_funding_history_exposes_typed_scope_and_exact_money() -> None:
    scope = {
        "scope_kind": "goal_funding_history",
        "ledger_id": "ledger-1",
        "goal_id": "goal-1",
        "as_of": "2026-08-14",
        "evaluator_version": "goal-funding-history@1",
    }
    response = GoalFundingHistoryResponse.model_validate(
        {
            "goal_id": "goal-1",
            "movements": [
                {
                    "occurrence_key": "goal:goal-1:contribution:1",
                    "movement_kind": "contribution",
                    "binding_revision": 1,
                    "transaction_id": "transaction-1",
                    "date": "2026-08-14",
                    "amount": "500.25",
                    "currency": "HKD",
                    "settled_amount": "500.25",
                    "settled_currency": "HKD",
                    "source_account_id": "account-1",
                    "source_account_name": "Current account",
                    "destination_account_id": "account-2",
                    "destination_account_name": "Goal account",
                }
            ],
            "availability": "available",
            "as_of": date(2026, 8, 14),
            "captured_at": datetime(2026, 8, 14, tzinfo=timezone.utc),
            "source_record_key": "goal-funding-history:goal-1",
            "source_revision": "revision-1",
            "scope_payload": scope,
            "scope_fingerprint": scope_fingerprint(scope),
            "evaluator_version": "goal-funding-history@1",
        }
    )

    assert response.movements[0].amount == Decimal("500.25")
    assert response.scope_fingerprint == scope_fingerprint(scope)


def test_goal_funding_routes_are_in_the_openapi_contract() -> None:
    paths = app.openapi()["paths"]

    assert "/goals/{goal_id}/funding-history" in paths
    assert "/goals/{goal_id}/funding-bindings/balance-inclusion" in paths


def test_goal_balance_inclusion_command_receipt_is_a_valid_mutation_receipt() -> None:
    receipt = GoalCommandReceiptResponse.model_validate(
        {
            "idempotency_key": "goal:goal-1:funding_balance_inclusion:1",
            "command_kind": "funding_balance_inclusion",
            "payload_fingerprint": "fingerprint-1",
            "replayed": False,
            "completed_at": datetime(2026, 8, 15, tzinfo=timezone.utc),
        }
    )

    assert receipt.command_kind == "funding_balance_inclusion"
