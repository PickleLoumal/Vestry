"""Canonical plan persistence and atomic Goal creation against local PostgreSQL."""

from __future__ import annotations

import os
import uuid
from datetime import date
from decimal import Decimal

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.agents.ledger.tools import (
    create_default_proposal_service,
    create_ledger_proposal_tools,
)
from vestry.application.services.analysis import _hydrate_proposal_groups_from_store
from vestry.ledger.db import close_ledger_engine
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires local PostgreSQL"
)


@pytest.mark.asyncio
@pytest.mark.parametrize("binding_fails", [False, True])
async def test_plan_and_binding_share_one_approval_and_survive_retry_and_history(
    monkeypatch,
    binding_fails,
):
    from vestry.agents.ledger import tools

    monkeypatch.setattr(tools.settings, "proposal_store_backend", "postgres")
    owner = "goal-plan-test-" + uuid.uuid4().hex
    with ledger_owner_scope(owner):
        try:
            await LedgerRepository(owner_user_id=owner).ensure_primary_ledger()
            service = create_default_proposal_service(
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
            )
            _, handlers = create_ledger_proposal_tools(
                service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
            )
            plan = {
                "currency": "HKD",
                "target_amount": "96000",
                "start_date": "2026-10-06",
                "target_date": "2027-10-06",
                "monthly_contribution": "8000",
            }
            prepared = await handlers["propose_goal_definition_change"](
                {
                    "action": "create",
                    "definition": {
                        "title": "Plan persistence test",
                        "priority": "low",
                        "effective_from": "2026-10-06",
                        "factors": [],
                        "funding_plan": plan,
                    },
                    "funding_binding": {"funding_mode": "virtual"},
                },
                session_id="chat-" + owner,
                actor=owner,
            )
            group = prepared["proposal_group"]
            if binding_fails:

                async def unavailable_account(_self, _goal_id, _payload):
                    raise ValueError("Funding account is no longer available")

                monkeypatch.setattr(
                    LedgerGoalRepository, "bind_funding", unavailable_account
                )
                with pytest.raises(ValueError, match="no longer available"):
                    await service.approve_all(
                        group["group_id"],
                        actor=owner,
                        expected_version=group["version"],
                    )
                repo = LedgerGoalRepository(
                    owner_user_id=owner,
                    market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                )
                assert await repo.list() == []
                return
            approved = await service.approve_all(
                group["group_id"], actor=owner, expected_version=group["version"]
            )
            result = approved.items[0].execution_result
            assert result is not None
            saved_plan = result["goal"]["definition"]["funding_plan"]
            for key, value in plan.items():
                if key in {"target_amount", "monthly_contribution"}:
                    assert Decimal(saved_plan[key]) == Decimal(value)
                else:
                    assert saved_plan[key] == value
            goal_id = result["goal"]["id"]
            assert "follow_up_proposal_group_id" not in result
            assert result["goal"]["funding"]["funding_mode"] == "virtual"
            assert (
                await service.get_group_document(
                    group["group_id"], actor="different-owner"
                )
                is None
            )
            retry = await service.approve_all(
                group["group_id"], actor=owner, expected_version=group["version"]
            )
            assert retry.items[0].execution_result == result
            replay = await _hydrate_proposal_groups_from_store(
                [group], service, actor=owner
            )
            assert [g["group_id"] for g in replay] == [group["group_id"]]
            assert replay[0]["status"] == "approved"
            repo = LedgerGoalRepository(
                owner_user_id=owner,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )
            current = await repo.get_by_id(goal_id)
            assert current["definition"]["funding_plan"][
                "monthly_contribution"
            ] == Decimal("8000")
            history = await repo.list_definition_revisions(goal_id)
            assert history[0]["funding_plan"]["target_date"] == date(2027, 10, 6)
            assert current["funding"]["current_amount"] == 0
        finally:
            # Retain this isolated test ledger with its append-only receipts.
            await close_ledger_engine()
