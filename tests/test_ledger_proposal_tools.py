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

    account_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    category_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"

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
            "account_id": account_id,
            "category_id": category_id,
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
    assert pg["items"][0]["current_revision"]["payload"]["account_id"] == account_id


@pytest.mark.asyncio
async def test_propose_installment_statement_conversion_uses_settle_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tools import create_all_tools

    account_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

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
            "name": "March statement installment",
            "total_amount": 3099,
            "currency": "HKD",
            "installments_total": 3,
            "installment_amount": 1033,
            "account_id": account_id,
            "settle_date": "2026-04-14",
            "first_due_date": "2026-04-10",
            "first_payment_date": "2026-04-14",
            "conversion_context": {
                "statement_amount": 3000,
                "statement_period_start": "2026-03-01",
                "statement_period_end": "2026-03-31",
                "statement_note": "March card statement",
            },
        },
        session_id="sess-1",
        actor="dev-token",
    )

    pg = result["proposal_group"]
    assert pg["items"][0]["action_type"] == "settle_installment"
    assert pg["items"][0]["current_revision"]["payload"]["conversion_context"]["statement_note"] == (
        "March card statement"
    )


@pytest.mark.asyncio
async def test_propose_installment_resolves_account_and_category_labels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tools import create_all_tools

    account_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    category_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"

    class FakeRepo:
        async def get_all_accounts(self) -> list[dict[str, str]]:
            return [{"id": account_id, "name": "花呗"}]

        async def get_categories(self) -> list[dict[str, str]]:
            return [
                {
                    "id": category_id,
                    "name": "学习",
                    "full_path": "购物 / 学习",
                    "type": "expense",
                }
            ]

    def _fake_repo() -> FakeRepo:
        return FakeRepo()

    proposal_service = ProposalService(
        store=InMemoryProposalStore(),
        executors={},
    )

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(ledger_tools, "LedgerTransactionRepository", _fake_repo)
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        proposal_service=proposal_service,
    )

    result = await registry.custom_tool_handlers["propose_installment"](
        {
            "name": "索尼相机分期",
            "total_amount": 3068.06,
            "currency": "HKD",
            "installments_total": 12,
            "installment_amount": 255.67,
            "start_date": "2026-04-08",
            "account_id": "花呗",
            "category_id": "购物 / 学习",
        },
        session_id="sess-1",
        actor="dev-token",
    )

    payload = result["proposal_group"]["items"][0]["current_revision"]["payload"]
    details = result["proposal_group"]["items"][0]["current_revision"]["details"]
    assert payload["account_id"] == account_id
    assert payload["category_id"] == category_id
    assert details["account_display"] == "花呗"
    assert details["category_display"] == "购物 / 学习"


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
