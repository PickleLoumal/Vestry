from __future__ import annotations

from types import SimpleNamespace

import pytest


@pytest.mark.asyncio
async def test_all_tools_register_proposal_transaction_flow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tools import create_all_tools

    async def _tx(_payload: dict[str, object]) -> dict[str, object]:
        return {"transaction_id": "tx_123", "success": True}

    proposal_service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": _tx},
    )

    async def _noop(*_args, **_kwargs) -> None:
        return None

    async def _passthrough(
        args: dict[str, object],
    ) -> tuple[dict[str, object], list[dict[str, object]], list[dict[str, object]]]:
        return dict(args), [], []

    monkeypatch.setattr(ledger_tools, "_resolve_transaction_references", _passthrough)
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        proposal_service=proposal_service,
    )

    tool_names = {
        tool["name"]
        for tool in registry.tools
        if tool.get("type") == "function"
    }
    assert {
        "bookkeeping_suggest_defaults",
        "propose_transactions",
        "propose_transaction",
        "propose_budget",
        "propose_subscription",
        "propose_installment",
        "propose_savings_transfer",
    }.issubset(tool_names)

    result = await registry.custom_tool_handlers["propose_transaction"](
        {
            "type": "expense",
            "amount": 88.2,
            "currency": "HKD",
            "description": "Tokyo hotel",
            "date": "2026-03-26",
            "source_account_id": "acct_hkd",
            "category_id": "category-travel",
        },
        session_id="sess-1",
        actor="dev-token",
    )

    assert "proposal_group" in result
    legacy = result.get("proposal")
    assert isinstance(legacy, dict)
    pid = legacy.get("proposal_id")
    assert isinstance(pid, str) and pid.startswith("prop_")
    assert legacy["action_type"] == "create_transaction"
    assert result["summary"] == "Create transaction proposal"
    pg = result["proposal_group"]
    assert pg["group_id"].startswith("grp_")
    assert len(pg["items"]) == 1
    assert pg["items"][0]["current_revision"]["payload"]["amount"] == 88.2


@pytest.mark.asyncio
async def test_propose_transactions_batch_creates_one_group(monkeypatch) -> None:
    from typing import Any

    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tools import create_all_tools

    async def _tx(_payload: dict[str, object]) -> dict[str, object]:
        return {"ok": True}

    proposal_service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": _tx},
    )

    async def _noop(*_args, **_kwargs) -> None:
        return None

    async def _passthrough(
        args: dict[str, Any],
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        return dict(args), [], []

    monkeypatch.setattr(ledger_tools, "_resolve_transaction_references", _passthrough)
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        proposal_service=proposal_service,
    )

    result = await registry.custom_tool_handlers["propose_transactions"](
        {
            "items": [
                {
                    "type": "expense",
                    "amount": 10,
                    "description": "a",
                    "date": "2026-03-26",
                    "source_account_id": "acct_a",
                },
                {
                    "type": "expense",
                    "amount": 20,
                    "description": "b",
                    "date": "2026-03-26",
                    "source_account_id": "acct_b",
                },
            ],
        },
        session_id="sess-1",
        actor="dev-token",
    )
    assert "proposal" not in result
    pg = result["proposal_group"]
    assert len(pg["items"]) == 2


@pytest.mark.asyncio
async def test_propose_installment_creates_single_item_group(monkeypatch: pytest.MonkeyPatch) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tools import create_all_tools

    proposal_service = ProposalService(
        store=InMemoryProposalStore(),
        executors={},
    )

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        proposal_service=proposal_service,
    )

    result = await registry.custom_tool_handlers["propose_installment"](
        {
            "name": "MacBook installment",
            "total_amount": 12000,
            "currency": "HKD",
            "installments_total": 12,
            "installment_amount": 1000,
            "start_date": "2026-04-15",
            "account_id": "acct_card",
            "category_id": "category-tech",
        },
        session_id="sess-1",
        actor="dev-token",
    )

    assert "proposal_group" in result
    assert result["summary"] == "Create installment proposal"
    pg = result["proposal_group"]
    assert pg["group_id"].startswith("grp_")
    assert len(pg["items"]) == 1
    assert pg["items"][0]["action_type"] == "create_installment"
    assert pg["items"][0]["current_revision"]["payload"]["installments_total"] == 12
    assert pg["items"][0]["current_revision"]["payload"]["account_id"] == "acct_card"


@pytest.mark.asyncio
async def test_habit_fills_empty_account_and_category(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.habit import HabitDefaults, HabitService

    acc_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    cat_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"

    class FakeRepo:
        _ledger_id: str | None = None

        async def get_all_accounts(self) -> list[dict[str, str]]:
            return [{"id": acc_id, "name": "HSBC"}]

        async def get_categories(self) -> list[dict[str, str]]:
            return [{"id": cat_id, "name": "Dining", "type": "expense"}]

    def _fake_repo() -> FakeRepo:
        return FakeRepo()

    monkeypatch.setattr(ledger_tools, "LedgerTransactionRepository", _fake_repo)

    async def fake_get_defaults(
        _self: HabitService,
        description: str,
        ledger_id: str | None = None,
        **_kwargs: object,
    ) -> HabitDefaults:
        _ = description, ledger_id, _kwargs
        return HabitDefaults(
            account_name="HSBC",
            category_name="Dining",
            tags=["from-habit"],
        )

    monkeypatch.setattr(HabitService, "get_defaults", fake_get_defaults)

    resolved, _acc, _cat = await ledger_tools._resolve_transaction_references(
        {
            "type": "expense",
            "amount": 50,
            "description": "coffee shop",
        },
    )

    assert resolved["source_account_id"] == acc_id
    assert resolved["category_id"] == cat_id
    assert resolved.get("tags") == ["from-habit"]


@pytest.mark.asyncio
async def test_habit_does_not_override_ai_account_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.habit import HabitDefaults, HabitService

    acc_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

    class FakeRepo:
        _ledger_id: str | None = None

        async def get_all_accounts(self) -> list[dict[str, str]]:
            return [{"id": acc_id, "name": "HSBC"}]

        async def get_categories(self) -> list[dict[str, str]]:
            return [{"id": "cat-1", "name": "Dining", "type": "expense"}]

    def _fake_repo() -> FakeRepo:
        return FakeRepo()

    monkeypatch.setattr(ledger_tools, "LedgerTransactionRepository", _fake_repo)

    async def fake_get_defaults(
        _self: HabitService,
        description: str,
        ledger_id: str | None = None,
        **_kwargs: object,
    ) -> HabitDefaults:
        _ = description, ledger_id, _kwargs
        return HabitDefaults(account_name="HSBC", category_name="Dining")

    monkeypatch.setattr(HabitService, "get_defaults", fake_get_defaults)

    resolved, _a, _c = await ledger_tools._resolve_transaction_references(
        {
            "type": "expense",
            "amount": 50,
            "description": "coffee",
            "source_account_id": "Citi",
        },
    )

    # Habit must not stomp AI hint; name resolution still uses original arguments.
    assert resolved["source_account_id"] == "Citi"
