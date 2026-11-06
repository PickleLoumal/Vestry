from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER as PROVIDER,
)
from tests.test_goal_proposal_contract import _goal_row
from tests.test_ledger_proposal_approval_regressions import _installment
from vestry.application.services.ledger_commands import support
from vestry.application.services.ledger_commands.preparation import (
    LedgerCommandPreparer,
)


@pytest.mark.parametrize(
    "currency,total,allocated", [("KWD", "1.001", "0.999"), ("CLF", "1.0001", "0.9999")]
)
def test_budget_display_preserves_currency_precision(currency, total, allocated):
    baseline = support._budget_plan_baseline_from_plan(
        {
            "total_amount": total,
            "currency": currency,
            "categories": [
                {"category_id": "category-1", "allocated_amount": allocated}
            ],
        }
    )
    payload = support._normalize_budget_plan_snapshot(
        {
            "month": "2026-11",
            "currency": currency,
            "total_amount": total,
            "allocations": [{"category_id": "category-1", "amount": allocated}],
        }
    )
    details, impact = support._budget_plan_display_content(payload, baseline=baseline)
    assert Decimal(str(details["total_amount"])) == Decimal(total)
    assert Decimal(str(details["category_buffer"])) == Decimal(total) - Decimal(
        allocated
    )
    assert Decimal(str(details["previous_total_amount"])) == Decimal(total)
    assert Decimal(
        str(details["previous_category_allocations"][0]["amount"])
    ) == Decimal(allocated)
    assert Decimal(str(impact["category_allocated_amount"])) == Decimal(allocated)


async def test_installment_projection_exposes_canonical_schedule_and_remainder():
    from vestry.application.services.proposal_models import (
        document_to_proposal_group_api,
    )
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    service = ProposalService(store=InMemoryProposalStore(), executors={})
    doc = await service.create_single_item_group(
        session_id="schedule",
        actor="owner",
        action_type="create_installment",
        title="Installment",
        summary="",
        details={"next_due_date": "2026-02-28"},
        payload=_installment(
            amount=100,
            installments_total=3,
            start_date="2026-01-31",
            idempotency_key="test:projection:installment",
        ),
    )
    frozen = doc.model_dump(mode="json")
    api = document_to_proposal_group_api(doc)
    details = api["items"][0]["current_revision"]["details"]
    rows = details["schedule"]
    assert [row["due_date"] for row in rows] == [
        "2026-01-31",
        "2026-02-28",
        "2026-03-31",
    ]
    assert [Decimal(str(row["total"])) for row in rows] == [
        Decimal("33.33"),
        Decimal("33.33"),
        Decimal("33.34"),
    ]
    assert sum(Decimal(str(row["total"])) for row in rows) == Decimal("100")
    assert details["next_due_date"] == "2026-01-31"
    assert doc.model_dump(mode="json") == frozen
    from vestry.application.services.analysis import _hydrate_proposal_groups_from_store

    hydrated = await _hydrate_proposal_groups_from_store(
        [{"group_id": doc.group_id, "items": [{"current_revision": {"details": {}}}]}],
        service,
        actor="owner",
    )
    assert hydrated[0] == api


async def test_goal_definition_details_use_frozen_state_without_reread(monkeypatch):
    read = AsyncMock(side_effect=AssertionError("duplicate goal read"))
    monkeypatch.setattr(support.LedgerGoalRepository, "get_by_id", read)
    details = await support._goal_details_with_snapshot(
        {
            "goal_id": "goal-1",
            "definition": _goal_row()["definition"],
            "expected_state": {
                "definition_revision_id": "revision-1",
                "lifecycle_state": "paused",
                "funding_binding_revision": None,
            },
        },
        market_data_provider=PROVIDER,
    )
    assert details["lifecycle_state"] == "paused"
    read.assert_not_awaited()


async def test_goal_transition_uses_one_snapshot_for_payload_and_card(monkeypatch):
    read = AsyncMock(side_effect=[_goal_row(), AssertionError("duplicate goal read")])
    monkeypatch.setattr(support.LedgerGoalRepository, "get_by_id", read)
    from vestry.application.services.ledger_commands.catalog import resolve_command

    parameters = resolve_command("goal", "transition").parameters.model_validate(
        {"goal_id": "goal-1", "to_state": "active"}
    )
    prepared = await LedgerCommandPreparer(PROVIDER).goal_transition(parameters)
    entry = prepared.entries[0]
    assert (
        entry["payload"]["expected_state"]["lifecycle_state"]
        == entry["details"]["from_state"]
        == "draft"
    )
    read.assert_awaited_once()


async def test_goal_transition_edit_details_use_frozen_state(monkeypatch):
    read = AsyncMock(side_effect=AssertionError("duplicate goal read"))
    monkeypatch.setattr(support.LedgerGoalRepository, "get_by_id", read)
    from vestry.application.services.ledger_commands import handlers

    builder = handlers.build_command_handlers(
        market_data_provider=PROVIDER
    ).revision_builders["transition_goal_lifecycle"]
    result = await builder(
        {
            "goal_id": "goal-1",
            "to_state": "active",
            "reason": "Resume",
            "expected_state": {
                "definition_revision_id": "revision-1",
                "lifecycle_state": "paused",
                "funding_binding_revision": None,
            },
        },
        SimpleNamespace(summary="Emergency fund", details={"title": "Emergency fund"}),
    )
    assert (
        result.details["from_state"] == result.impact_snapshot["from_state"] == "paused"
    )
    read.assert_not_awaited()
