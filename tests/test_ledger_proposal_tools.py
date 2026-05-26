from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest


def test_propose_subscription_tool_contract_uses_billing_anchor_date() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    tools, _handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    propose_subscription_tool = next(
        tool for tool in tools if tool["name"] == "propose_subscription"
    )
    parameters = propose_subscription_tool["parameters"]
    properties = parameters["properties"]
    required = set(parameters["required"])

    assert "billing_anchor_date" in properties
    assert "quarterly" in properties["frequency"]["enum"]
    assert "next_billing_date" not in properties
    assert "billing_anchor_date" in required
    assert "next_billing_date" not in required
    assert "billing_anchor_date" in ledger_tools.PROPOSAL_EDITABLE_FIELDS[
        "create_subscription"
    ]
    assert "next_billing_date" not in ledger_tools.PROPOSAL_EDITABLE_FIELDS[
        "create_subscription"
    ]


@pytest.mark.asyncio
async def test_propose_subscription_payload_uses_billing_anchor_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_subscription"](
        {
            "name": "Netflix",
            "amount": 18,
            "currency": "HKD",
            "frequency": "monthly",
            "billing_anchor_date": "2026-05-03",
            "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            "tags": [],
        },
        session_id="sess-1",
        actor="dev-token",
    )

    item = result["proposal_group"]["items"][0]
    payload = item["current_revision"]["payload"]
    details = item["current_revision"]["details"]

    assert payload["billing_anchor_date"] == "2026-05-03"
    assert "next_billing_date" not in payload
    assert details["billing_anchor_date"] == "2026-05-03"
    assert "next_billing_date" not in details


@pytest.mark.asyncio
async def test_subscription_proposal_executor_passes_billing_anchor_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    calls: list[dict[str, object]] = []

    class FakeSubscriptionRepo:
        async def create(self, **kwargs: object) -> dict[str, object]:
            calls.append(dict(kwargs))
            return {"ok": True}

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        FakeSubscriptionRepo,
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")

    service = ledger_tools.create_default_proposal_service()
    doc = await service.create_group(
        session_id="sess-1",
        actor="dev-token",
        kind="create_subscription",
        title="Subscription",
        summary="Review",
        entries=[
            {
                "action_type": "create_subscription",
                "payload": {
                    "name": "Netflix",
                    "amount": 18,
                    "currency": "HKD",
                    "frequency": "monthly",
                    "billing_anchor_date": "2026-05-03",
                    "category_id": None,
                    "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                    "tags": [],
                    "auto_post": False,
                    "active": True,
                },
                "impact_snapshot": {},
                "summary": "Netflix",
                "details": {},
            }
        ],
    )

    await service.approve_all(
        doc.group_id,
        actor="dev-token",
        expected_version=doc.version,
    )

    assert calls == [
        {
            "name": "Netflix",
            "amount": Decimal("18"),
            "currency": "HKD",
            "frequency": "monthly",
            "billing_anchor_date": date(2026, 5, 3),
            "category_id": None,
            "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            "tags": [],
            "auto_post": False,
            "active": True,
        }
    ]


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
        "budget_get_plan",
        "propose_transactions",
        "propose_transaction",
        "propose_budget_plan",
        "propose_subscription",
        "propose_installment",
        "propose_savings_transfer",
    }.issubset(tool_names)
    assert "propose_budget" not in tool_names
    budget_get_plan_tool = next(
        tool for tool in registry.tools if tool.get("name") == "budget_get_plan"
    )
    propose_budget_plan_tool = next(
        tool for tool in registry.tools if tool.get("name") == "propose_budget_plan"
    )
    assert "fixed_category_suggestions" in str(budget_get_plan_tool.get("description"))
    assert "Housing/住房 is a fixed category" in str(
        propose_budget_plan_tool.get("description")
    )
    assert "never set untargeted categories to 0" in str(
        propose_budget_plan_tool.get("description")
    )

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
async def test_budget_get_plan_reads_effective_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tools import create_all_tools

    class FakeBudgetRepo:
        async def get_plan(self, *, month: str) -> dict[str, object]:
            assert month == "2026-05"
            return {
                "month": month,
                "source_type": "template",
                "effective_month": "2026-04",
                "total_amount": 18000.0,
                "currency": "HKD",
                "allocated_amount": 16000.0,
                "tag_allocated_amount": 15000.0,
                "unallocated_amount": 2000.0,
                "spent": 7000.0,
                "remaining": 11000.0,
                "categories": [],
                "tags": [],
            }

    monkeypatch.setattr(ledger_tools, "LedgerBudgetRepository", FakeBudgetRepo)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        proposal_service=proposal_service,
    )

    result = await registry.custom_tool_handlers["budget_get_plan"](
        {"month": "2026-05"},
        session_id="sess-1",
        actor="dev-token",
    )

    assert result["total_amount"] == 18000.0
    assert result["effective_month"] == "2026-04"


@pytest.mark.asyncio
async def test_propose_budget_plan_creates_independent_complete_scenarios() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tools import create_all_tools

    class FakeBudgetRepo:
        async def get_plan(self, *, month: str) -> dict[str, object]:
            assert month == "2026-05"
            return {
                "month": month,
                "source_type": "template",
                "effective_month": "2026-04",
                "total_amount": 18000.0,
                "currency": "HKD",
                "categories": [
                    {"category_id": "cat-food", "allocated_amount": 6000.0},
                    {"category_id": "cat-rent", "allocated_amount": 9000.0},
                ],
                "tags": [
                    {"tag": "日常开支", "allocated_amount": 8000.0},
                    {"tag": "固定支出", "allocated_amount": 9000.0},
                ],
            }

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(ledger_tools, "LedgerBudgetRepository", FakeBudgetRepo)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    try:
        registry = create_all_tools(
            quant_agent=SimpleNamespace(),
            scout_agent=SimpleNamespace(),
            proposal_service=proposal_service,
        )

        result = await registry.custom_tool_handlers["propose_budget_plan"](
            {
                "month": "2026-05",
                "memo": (
                    "Dining needs a higher cap. Review the trade-off before posting."
                ),
                "scenarios": [
                    {
                        "title": "Raise global budget",
                        "rationale": (
                            "Keep existing tag allocations and add room for dining."
                        ),
                        "total_amount": 19000,
                        "currency": "HKD",
                        "allocations": [
                            {"category_id": "cat-food", "amount": 7000},
                            {"category_id": "cat-rent", "amount": 9000},
                        ],
                        "tag_allocations": [
                            {"tag": "日常开支", "amount": 8000},
                            {"tag": "固定支出", "amount": 9000},
                        ],
                    },
                    {
                        "title": "Reallocate inside current cap",
                        "rationale": (
                            "Increase dining by reducing discretionary room elsewhere."
                        ),
                        "total_amount": 18000,
                        "currency": "HKD",
                        "allocations": [
                            {"category_id": "cat-food", "amount": 7000},
                            {"category_id": "cat-rent", "amount": 9000},
                        ],
                        "tag_allocations": [
                            {"tag": "日常开支", "amount": 8000},
                            {"tag": "固定支出", "amount": 9000},
                        ],
                    },
                ],
            },
            session_id="sess-1",
            actor="dev-token",
        )
    finally:
        monkeypatch.undo()

    assert result["summary"] == "Prepared 2 budget plan proposals"
    pg = result["proposal_group"]
    assert pg["kind"] == "budget_plan"
    assert len(pg["items"]) == 2
    first = pg["items"][0]
    assert first["action_type"] == "save_budget_plan"
    payload = first["current_revision"]["payload"]
    assert payload["month"] == "2026-05"
    assert "scope" not in payload
    assert payload["allocations"] == [
        {"category_id": "cat-food", "amount": 7000.0},
        {"category_id": "cat-rent", "amount": 9000.0},
    ]
    assert payload["tag_allocations"] == [
        {"tag": "日常开支", "amount": 8000.0},
        {"tag": "固定支出", "amount": 9000.0},
    ]
    assert first["current_revision"]["details"]["category_buffer"] == 3000.0
    assert first["current_revision"]["details"]["tag_buffer"] == 2000.0
    assert first["current_revision"]["details"]["previous_category_allocations"] == [
        {"category_id": "cat-food", "amount": 6000.0},
        {"category_id": "cat-rent", "amount": 9000.0},
    ]


@pytest.mark.asyncio
async def test_propose_budget_plan_completes_mixed_partial_scenarios_from_current_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tools import create_all_tools

    class FakeBudgetRepo:
        async def get_plan(self, *, month: str) -> dict[str, object]:
            assert month == "2026-05"
            return {
                "month": month,
                "source_type": "template",
                "effective_month": "2026-04",
                "total_amount": 26000.0,
                "currency": "HKD",
                "categories": [
                    {"category_id": "cat-app", "allocated_amount": 1500.0},
                    {"category_id": "cat-transport", "allocated_amount": 1200.0},
                    {"category_id": "cat-rent", "allocated_amount": 5200.0},
                    {"category_id": "cat-travel", "allocated_amount": 0.0},
                ],
                "tags": [
                    {"tag": "日常开支", "allocated_amount": 9000.0},
                    {"tag": "固定支出", "allocated_amount": 7000.0},
                ],
            }

    monkeypatch.setattr(ledger_tools, "LedgerBudgetRepository", FakeBudgetRepo)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        proposal_service=proposal_service,
    )

    result = await registry.custom_tool_handlers["propose_budget_plan"](
        {
            "month": "2026-05",
            "scenarios": [
                {
                    "title": "Travel reallocation",
                    "total_amount": 26000,
                    "currency": "HKD",
                    "allocations": [
                        {"category_id": "cat-app", "amount": 1500},
                        {"category_id": "cat-transport", "amount": 1500},
                        {"category_id": "cat-travel", "amount": 4000},
                    ],
                    "tag_allocations": [
                        {"tag": "日常开支", "amount": 9300},
                        {"tag": "固定支出", "amount": 7000},
                    ],
                }
            ],
        },
        session_id="sess-1",
        actor="dev-token",
    )

    item = result["proposal_group"]["items"][0]
    payload = item["current_revision"]["payload"]
    assert payload["allocations"] == [
        {"category_id": "cat-app", "amount": 1500.0},
        {"category_id": "cat-transport", "amount": 1500.0},
        {"category_id": "cat-rent", "amount": 5200.0},
        {"category_id": "cat-travel", "amount": 4000.0},
    ]
    assert payload["tag_allocations"] == [
        {"tag": "日常开支", "amount": 9300.0},
        {"tag": "固定支出", "amount": 7000.0},
    ]
    assert item["current_revision"]["details"]["allocation_count"] == 4
    assert item["current_revision"]["details"]["tag_allocation_count"] == 2


@pytest.mark.asyncio
async def test_budget_plan_revision_content_preserves_baseline_after_scope_patch() -> None:  # noqa: E501
    from datetime import UTC, datetime

    from vestry.agents.ledger.tools import _budget_plan_revision_content
    from vestry.application.services.proposal_models import ProposalRevision

    previous_revision = ProposalRevision(
        revision_id="rev-1",
        item_id="item-1",
        summary="Balanced budget",
        payload={
            "month": "2026-05",
            "title": "Balanced budget",
            "total_amount": 26000.0,
            "currency": "HKD",
            "allocations": [{"category_id": "dining", "amount": 3500.0}],
            "tag_allocations": [{"tag": "日常开支", "amount": 8800.0}],
        },
        details={
            "previous_total_amount": 20000.0,
            "previous_category_allocations": [
                {"category_id": "dining", "amount": 2800.0}
            ],
            "previous_tag_allocations": [{"tag": "日常开支", "amount": 6800.0}],
        },
        impact_snapshot={},
        created_at=datetime(2026, 5, 1, tzinfo=UTC),
    )

    content = await _budget_plan_revision_content(
        {
            "month": "2026-05",
            "title": "Balanced budget",
            "scope": "this_month",
            "total_amount": 26000.0,
            "currency": "HKD",
            "allocations": [{"category_id": "dining", "amount": 3500.0}],
            "tag_allocations": [{"tag": "日常开支", "amount": 8800.0}],
        },
        previous_revision,
    )

    assert content.details["previous_total_amount"] == 20000.0
    assert content.details["previous_category_allocations"] == [
        {"category_id": "dining", "amount": 2800.0}
    ]
    assert content.details["previous_tag_allocations"] == [
        {"tag": "日常开支", "amount": 6800.0}
    ]


@pytest.mark.asyncio
async def test_propose_budget_plan_rejects_allocations_over_total() -> None:
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tools import create_all_tools

    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        proposal_service=proposal_service,
    )

    with pytest.raises(ValueError, match="category allocations cannot exceed"):
        await registry.custom_tool_handlers["propose_budget_plan"](
            {
                "month": "2026-05",
                "scenarios": [
                    {
                        "title": "Invalid category cap",
                        "total_amount": 1000,
                        "allocations": [{"category_id": "cat-food", "amount": 1001}],
                        "tag_allocations": [],
                    }
                ],
            },
            session_id="sess-1",
            actor="dev-token",
        )

    with pytest.raises(ValueError, match="tag allocations cannot exceed"):
        await registry.custom_tool_handlers["propose_budget_plan"](
            {
                "month": "2026-05",
                "scenarios": [
                    {
                        "title": "Invalid tag cap",
                        "total_amount": 1000,
                        "allocations": [],
                        "tag_allocations": [{"tag": "日常开支", "amount": 1001}],
                    }
                ],
            },
            session_id="sess-1",
            actor="dev-token",
        )


@pytest.mark.asyncio
async def test_budget_plan_executor_saves_snapshot_not_legacy_upsert(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    calls: list[dict[str, object]] = []

    class FakeBudgetRepo:
        async def save_plan(self, **kwargs: object) -> dict[str, object]:
            calls.append(dict(kwargs))
            return {"ok": True, **kwargs}

        async def upsert(self, **_kwargs: object) -> dict[str, object]:
            raise AssertionError("legacy upsert must not be called")

    monkeypatch.setattr(ledger_tools, "LedgerBudgetRepository", FakeBudgetRepo)
    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")

    service = ledger_tools.create_default_proposal_service()
    doc = await service.create_group(
        session_id="sess-1",
        actor="dev-token",
        kind="budget_plan",
        title="Budget options",
        summary="Review",
        entries=[
            {
                "action_type": "save_budget_plan",
                "payload": {
                    "scope": "from_month",
                    "month": "2026-05",
                    "total_amount": 18000.0,
                    "currency": "HKD",
                    "allocations": [{"category_id": "cat-food", "amount": 6000.0}],
                    "tag_allocations": [{"tag": "日常开支", "amount": 6000.0}],
                },
                "impact_snapshot": {},
                "summary": "Budget",
                "details": {},
            }
        ],
    )

    await service.approve_all(
        doc.group_id,
        actor="dev-token",
        expected_version=doc.version,
    )

    assert calls == [
        {
            "scope": "from_month",
            "month": "2026-05",
            "total_amount": 18000.0,
            "currency": "HKD",
            "allocations": [{"category_id": "cat-food", "amount": 6000.0}],
            "tag_allocations": [{"tag": "日常开支", "amount": 6000.0}],
        }
    ]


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
async def test_propose_installment_creates_single_item_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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
            "frequency": "monthly",
            "installments_total": 12,
            "installment_amount": 1000,
            "start_date": "2026-04-15",
            "account_id": account_id,
            "category_id": category_id,
            "tags": ["固定"],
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
    payload = pg["items"][0]["current_revision"]["payload"]
    assert payload["installments_total"] == 12
    assert payload["account_id"] == account_id
    assert payload["next_due_date"] == "2026-05-15"
    assert payload["tags"] == ["固定支出"]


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
    payload = pg["items"][0]["current_revision"]["payload"]
    assert payload["conversion_context"]["statement_note"] == "March card statement"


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
        revision_builders={
            "create_installment": ledger_tools._installment_revision_content,
        },
        payload_normalizers={
            "create_installment": ledger_tools._normalize_installment_payload,
        },
        editable_fields=ledger_tools.PROPOSAL_EDITABLE_FIELDS,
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
            "frequency": "monthly",
            "installments_total": 12,
            "installment_amount": 255.67,
            "start_date": "2026-04-08",
            "account_id": "花呗",
            "category_id": "购物 / 学习",
            "tags": ["固定"],
        },
        session_id="sess-1",
        actor="dev-token",
    )

    pg = result["proposal_group"]
    item = pg["items"][0]
    payload = item["current_revision"]["payload"]
    details = item["current_revision"]["details"]
    assert payload["account_id"] == account_id
    assert payload["category_id"] == category_id
    assert payload["next_due_date"] == "2026-05-08"
    assert payload["tags"] == ["固定支出"]
    assert details["account_display"] == "花呗"
    assert details["category_display"] == "购物 / 学习"
    assert details["tags_display"] == "固定支出"

    updated = await proposal_service.edit_item(
        pg["group_id"],
        item["item_id"],
        patch={"auto_post": True},
        expected_version=pg["version"],
    )
    updated_item = updated.items[0]
    updated_revision = updated.require_revision(updated_item.current_revision_id)
    assert updated_revision.payload["auto_post"] is True
    assert updated_revision.details["account_display"] == "花呗"
    assert updated_revision.details["category_display"] == "购物 / 学习"
    assert updated_revision.details["tags_display"] == "固定支出"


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
