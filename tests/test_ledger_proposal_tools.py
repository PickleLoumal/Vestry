from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import Decimal
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
)
from vestry.attribution.scope import scope_fingerprint


@pytest.mark.asyncio
async def test_category_guard_accepts_parent_category(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    ledger_id = uuid.uuid4()
    category_id = uuid.uuid4()

    class FakeSession:
        async def get(self, _model: object, entity_id: uuid.UUID) -> object:
            assert entity_id == category_id
            return SimpleNamespace(
                ledger_id=ledger_id, type="expense", archived_at=None
            )

    @asynccontextmanager
    async def fake_session_scope():
        yield FakeSession()

    class FakeLedgerModule:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def resolved_ledger_id(self) -> str:
            return str(ledger_id)

    monkeypatch.setattr(ledger_tools, "session_scope", fake_session_scope)
    monkeypatch.setattr(ledger_tools, "LedgerTransactionModule", FakeLedgerModule)

    await ledger_tools._assert_category_exists(
        str(category_id),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        expected_type="expense",
    )


def _available_budget_plan_payload(*, month: str) -> dict[str, object]:
    payload: dict[str, object] = {
        "availability": "available",
        "unavailable_reason": None,
        "issues": [],
        "query_scope": {
            "ledger_id": "ledger-test",
            "entity_scope": "ledger:ledger-test",
            "month": month,
            "as_of": "2026-05-15",
            "timezone": "Asia/Hong_Kong",
            "reporting_currency": "HKD",
            "category_grain": "root_expense",
            "respect_budget_exclusion": True,
        },
        "scope_fingerprint": "",
        "source_revision": "revision-1",
        "ledger_id": "ledger-test",
        "timezone": "Asia/Hong_Kong",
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
        "utilization_pct": 38.89,
        "period_start": "2026-05-01",
        "period_end": "2026-05-31",
        "as_of_date": "2026-05-15",
        "period_day_count": 31,
        "elapsed_day_count": 14,
        "remaining_day_count": 17,
        "period_daily_budget_amount": 580.65,
        "daily_budget_amount": 647.06,
        "pace": {
            "status": "reserve",
            "expected_amount": 8129.03,
            "expected_pct": 45.16,
            "actual_pct": 38.89,
            "delta_pct": -6.27,
            "reserve_amount": 1129.03,
            "deficit_amount": 0.0,
            "expected_basis": "planned",
            "historical_blend_weight": 0.0,
            "projected_month_end_amount": 15000.0,
            "projected_remaining_spend": 8000.0,
            "headroom_ratio": 1.38,
            "eta_date": None,
            "eta_status": "lasts_until_month_end",
            "eta_basis": "current_rate",
            "projection_method": "current_rate",
            "historical_risk_pct": None,
            "historical_risk_band": None,
            "historical_sample_count": 0,
            "historical_expected_sample_count": 0,
            "historical_expected_required_sample_count": 3,
            "historical_required_sample_count": 5,
            "historical_effective_sample_count": 0.0,
            "historical_window_months": 6,
            "historical_projected_p25_amount": None,
            "historical_projected_p50_amount": None,
            "historical_projected_p75_amount": None,
            "historical_eta_date": None,
            "historical_unavailable_reason": "insufficient_history",
        },
        "categories": [],
        "leaf_allocations": [],
        "tags": [],
    }
    query_scope = payload["query_scope"]
    assert isinstance(query_scope, dict)
    payload["scope_fingerprint"] = scope_fingerprint(query_scope)
    return payload


def _payment_options_scope() -> dict[str, object]:
    query_scope: dict[str, object] = {
        "ledger_id": "ledger-test",
        "entity_scope": "account:card-1",
        "account_id": "card-1",
        "as_of": "2026-06-10",
        "timezone": "Asia/Hong_Kong",
        "source_types": ["credit_card_statement", "asset_account"],
    }
    return {
        "query_scope": {
            **query_scope,
            "scope_fingerprint": scope_fingerprint(query_scope),
        },
        "scope_fingerprint": scope_fingerprint(query_scope),
    }


def _payment_options_result(
    *,
    statement_balance: str = "1000.00",
    remaining_due: str = "900.00",
    minimum_payment_due: str = "200.00",
    paid_amount: str = "100.00",
    snapshot_fingerprint: str = "a" * 64,
) -> dict[str, object]:
    scope = _payment_options_scope()
    return {
        **scope,
        "availability": {"state": "available", "reason": None, "issues": []},
        "as_of": "2026-06-10",
        "timezone": "Asia/Hong_Kong",
        "cards": [
            {
                "account_id": "card-1",
                "account_name": "HSBC Pulse",
                "card_network": "generic",
                "card_last4": None,
                "currency": "HKD",
                "default_funding_account_id": "cash-1",
                "payable_statements": [
                    {
                        "statement_id": "statement-1",
                        "is_confirmed": True,
                        "closing_date": "2026-05-31",
                        "due_date": "2026-06-10",
                        "statement_balance": Decimal(statement_balance),
                        "remaining_due": Decimal(remaining_due),
                        "minimum_payment_due": Decimal(minimum_payment_due),
                        "paid_amount": Decimal(paid_amount),
                        "cash_paid_amount": Decimal(paid_amount),
                        "cycle_state": "naturally_closed",
                        "obligation_state": (
                            "unpaid" if Decimal(paid_amount) == 0 else "partially_paid"
                        ),
                        "payment_attribution_basis": "posting_date",
                        "reminder_state": "actionable",
                        "reminder_reason": "finalized_unpaid",
                        "recommendation_allowed": True,
                        "payment_eligible": True,
                        "payment_snapshot_fingerprint": snapshot_fingerprint,
                    }
                ],
            }
        ],
        "card_count": 1,
        "funding_accounts": [
            {
                "account_id": "cash-1",
                "account_name": "HSBC current",
                "currency": "HKD",
                "current_balance": Decimal("5000.00"),
            }
        ],
        "funding_account_count": 1,
    }


def _compile_test_tool_registry(proposal_service: object):
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    return compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )


def test_subscription_tools_register_search_and_change_contract() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    tools, _handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    tool_names = {tool["name"] for tool in tools}
    assert "subscription_search" in tool_names
    assert "propose_subscription_change" in tool_names
    assert "propose_subscription" not in tool_names

    subscription_search_tool = next(
        tool for tool in tools if tool["name"] == "subscription_search"
    )
    search_query_description = subscription_search_tool["parameters"]["properties"][
        "query"
    ]["description"]
    assert "name" in search_query_description
    assert "source_url" in search_query_description
    assert "as_of" in subscription_search_tool["parameters"]["properties"]

    propose_subscription_change_tool = next(
        tool for tool in tools if tool["name"] == "propose_subscription_change"
    )
    parameters = propose_subscription_change_tool["parameters"]
    properties = parameters["properties"]
    required = set(parameters["required"])
    changes = properties["changes"]
    change_item = changes["items"]
    definitions = parameters["$defs"]
    variants = [
        definitions[branch["$ref"].split("/")[-1]] for branch in change_item["oneOf"]
    ]
    by_action = {
        variant["properties"]["action"]["const"]: variant for variant in variants
    }
    assert set(by_action) == {"create", "update", "delete"}
    assert changes["minItems"] == 1
    assert changes["maxItems"] == 10
    assert {"changes", "as_of"} <= required
    assert {"active", "patch", "schedule_change"} <= set(
        by_action["update"]["properties"]
    )
    assert set(by_action["delete"]["properties"]) == {"action", "subscription_id"}
    assert {"tags", "category_id", "auto_post"} <= set(by_action["create"]["required"])
    assert all(variant["additionalProperties"] is False for variant in variants)
    assert "schedule" in ledger_tools.PROPOSAL_EDITABLE_FIELDS["create_subscription"]
    assert (
        "next_billing_date"
        not in ledger_tools.PROPOSAL_EDITABLE_FIELDS["create_subscription"]
    )


def test_credit_card_payment_proposal_contract_requires_authoritative_ids() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    tool = next(tool for tool in tools if tool["name"] == "propose_credit_card_payment")
    required = set(tool["parameters"]["required"])
    assert {
        "account_id",
        "statement_id",
        "as_of",
        "scope_fingerprint",
        "mode",
        "funding_account_id",
        "payment_date",
    } <= required
    assert "propose_credit_card_payment" in handlers
    assert "ledger_credit_card_payment_options_read" in tool["description"]
    assert "Partial payments leave the unpaid remainder" in tool["description"]
    assert "over_under_decision" not in tool["parameters"]["properties"]


def test_account_reconciliation_proposal_contract_uses_server_owned_snapshot() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    tool = next(
        tool for tool in tools if tool["name"] == "propose_account_reconciliation"
    )
    parameters = tool["parameters"]

    assert parameters["required"] == ["items"]
    parameters = parameters["properties"]["items"]["items"]
    assert set(parameters["required"]) == {"account_id", "target_balance", "date"}
    assert parameters["properties"]["target_balance"]["type"] == "string"
    assert "currency" not in parameters["properties"]
    assert "expected_current_balance" not in parameters["properties"]
    assert "idempotency_key" not in parameters["properties"]
    assert "ledger_accounts_read" in tool["description"]
    assert "propose_account_reconciliation" in handlers


@pytest.mark.asyncio
async def test_account_reconciliation_proposal_freezes_exact_server_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.application.services.reconciliation import TargetBalanceSnapshot

    owners: list[str | None] = []

    class _Reconciliations:
        def __init__(self, *, owner_user_id: str | None = None) -> None:
            owners.append(owner_user_id)

        async def get_target_balance_snapshot(self, *, account_id: str, as_of):
            assert account_id == "account-1"
            assert as_of.isoformat() == "2026-08-09"
            return TargetBalanceSnapshot(
                ledger_id="ledger-1",
                account_id="account-1",
                account_name="Daily account",
                account_type="asset",
                currency="KWD",
                current_balance="90.123",
                source_revision="a" * 64,
            )

        async def apply_target_balance(self, **_kwargs):
            raise AssertionError("proposal construction must not write")

    monkeypatch.setattr(
        ledger_tools,
        "AccountReconciliationService",
        lambda **kwargs: _Reconciliations(owner_user_id=kwargs.get("owner_user_id")),
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await handlers["propose_account_reconciliation"](
        {
            "account_id": "account-1",
            "target_balance": "100.123",
            "date": "2026-08-09",
            "notes": "Bank statement balance",
        },
        session_id="session-1",
        actor="actor-1",
    )

    group = result["proposal_group"]
    item = group["items"][0]
    payload = item["current_revision"]["payload"]
    assert owners == ["actor-1"]
    assert group["kind"] == "account_reconciliation"
    assert item["action_type"] == "reconcile_account_balance"
    assert payload == {
        "account_id": "account-1",
        "target_balance": "100.123",
        "currency": "KWD",
        "expected_current_balance": "90.123",
        "expected_source_revision": "a" * 64,
        "ledger_id": "ledger-1",
        "idempotency_key": payload["idempotency_key"],
        "transaction_date": "2026-08-09",
        "notes": "Bank statement balance",
        "trigger_source": "chat_account_reconciliation",
    }
    assert payload["idempotency_key"].startswith("proposal:account-reconciliation:")
    assert result["answer_part"] == {
        "type": "proposal_ref",
        "group_id": group["group_id"],
    }
    assert result["answer_token"]


@pytest.mark.asyncio
@pytest.mark.parametrize("automatic", [False, True])
async def test_reconciliation_batch_reuses_group_and_approval_mode(
    monkeypatch, automatic
):
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.application.services.reconciliation import TargetBalanceSnapshot
    from vestry.orchestrator.tool_result_store import project_model_output

    snapshot = AsyncMock(
        side_effect=lambda *, account_id, **_kwargs: TargetBalanceSnapshot(
            ledger_id="ledger-1",
            account_id=account_id,
            account_name=account_id,
            account_type="asset",
            currency="KWD",
            current_balance="90.123",
            source_revision=("a" if account_id == "first" else "b") * 64,
        )
    )
    monkeypatch.setattr(
        ledger_tools,
        "AccountReconciliationService",
        lambda **_kwargs: SimpleNamespace(get_target_balance_snapshot=snapshot),
    )
    execute = AsyncMock(return_value={"saved": True})
    store = InMemoryProposalStore()
    service = ProposalService(
        store=store, executors={"reconcile_account_balance": execute}
    )
    if automatic:
        await service.set_approval_mode(actor="owner", mode="approve_for_me")
    _, handlers = ledger_tools.create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    result = await handlers["propose_account_reconciliation"](
        {
            "items": [
                {"account_id": account, "target_balance": target, "date": "2026-10-13"}
                for account, target in [("first", "100.123"), ("second", "-20.456")]
            ]
        },
        session_id="chat",
        actor="owner",
    )
    group = result["proposal_group"]
    assert len(await store.get_session_summary("chat", actor="owner")) == 1
    assert len(group["items"]) == 2
    assert group["status"] == ("approved" if automatic else "pending")
    payloads = [item["current_revision"]["payload"] for item in group["items"]]
    assert [p["target_balance"] for p in payloads] == ["100.123", "-20.456"]
    assert len({p["idempotency_key"] for p in payloads}) == 2
    assert [p["expected_source_revision"] for p in payloads] == ["a" * 64, "b" * 64]
    if not automatic:
        execute.assert_not_awaited()
        await service.approve_all(group["group_id"], actor="owner", expected_version=1)
    assert execute.await_count == 2
    await service.approve_all(group["group_id"], actor="owner", expected_version=2)
    assert execute.await_count == 2
    projected = project_model_output(result, "interaction_ref")
    assert projected["answer_token"] == result["answer_token"]
    assert projected["proposal_state"]["status"] == group["status"]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["invalid_second", "duplicate", "empty", "mixed"])
async def test_invalid_reconciliation_batch_does_not_persist_or_auto_execute(
    monkeypatch, case
):
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.application.services.reconciliation import TargetBalanceSnapshot

    snapshot = AsyncMock(
        return_value=TargetBalanceSnapshot(
            ledger_id="ledger-1",
            account_id="first",
            account_name="First",
            account_type="asset",
            currency="HKD",
            current_balance="90.12",
            source_revision="a" * 64,
        )
    )
    monkeypatch.setattr(
        ledger_tools,
        "AccountReconciliationService",
        lambda **_kwargs: SimpleNamespace(get_target_balance_snapshot=snapshot),
    )
    execute = AsyncMock()
    store = InMemoryProposalStore()
    service = ProposalService(
        store=store, executors={"reconcile_account_balance": execute}
    )
    await service.set_approval_mode(actor="owner", mode="approve_for_me")
    _, handlers = ledger_tools.create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    first = {"account_id": "first", "target_balance": "100.00", "date": "2026-10-13"}
    arguments = {
        "items": [first, {**first, "account_id": "second", "target_balance": "NaN"}]
    }
    if case == "duplicate":
        arguments = {"items": [first, first]}
    elif case == "empty":
        arguments = {"items": []}
    elif case == "mixed":
        arguments = {"items": [first], **first}
    with pytest.raises(ValueError):
        await handlers["propose_account_reconciliation"](
            arguments, session_id="chat", actor="owner"
        )
    assert await store.get_session_summary("chat", actor="owner") == []
    execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_account_reconciliation_approval_reuses_proposal_uow_and_actor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import asynccontextmanager

    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals_store import InMemoryProposalStore

    ledger_session = object()

    class _TransactionalStore(InMemoryProposalStore):
        @asynccontextmanager
        async def approval_unit_of_work(self, group_id: str, *, actor: str):
            async with super().approval_unit_of_work(
                group_id,
                actor=actor,
            ) as unit_of_work:
                unit_of_work.session = ledger_session
                yield unit_of_work

    store = _TransactionalStore()
    calls: list[dict[str, object]] = []
    owners: list[str | None] = []

    class _Reconciliations:
        def __init__(self, *, owner_user_id: str | None = None) -> None:
            owners.append(owner_user_id)

        async def apply_target_balance(self, **kwargs):
            calls.append(dict(kwargs))
            return {
                "reconciliation": {"id": "reconciliation-1"},
                "idempotent_retry": False,
            }

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(ledger_tools, "InMemoryProposalStore", lambda: store)
    monkeypatch.setattr(
        ledger_tools,
        "AccountReconciliationService",
        lambda **kwargs: _Reconciliations(owner_user_id=kwargs.get("owner_user_id")),
    )
    service = ledger_tools.create_default_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    payload = {
        "account_id": "account-1",
        "target_balance": "100.123",
        "currency": "KWD",
        "expected_current_balance": "90.123",
        "expected_source_revision": "a" * 64,
        "ledger_id": "ledger-1",
        "idempotency_key": "proposal:account-reconciliation:stable-key",
        "transaction_date": "2026-08-09",
        "notes": "Bank statement balance",
        "trigger_source": "chat_account_reconciliation",
    }
    document = await service.create_single_item_group(
        session_id="session-1",
        actor="actor-1",
        action_type="reconcile_account_balance",
        kind="account_reconciliation",
        title="Account reconciliation ready",
        summary="",
        item_summary="Reconcile Daily account",
        payload=payload,
    )

    approved = await service.approve_all(
        document.group_id,
        actor="actor-1",
        expected_version=document.version,
    )

    assert approved.status == "approved"
    assert owners == ["actor-1"]
    assert calls == [
        {
            "account_id": "account-1",
            "target_balance": "100.123",
            "currency": "KWD",
            "expected_current_balance": "90.123",
            "expected_source_revision": "a" * 64,
            "expected_ledger_id": "ledger-1",
            "idempotency_key": "proposal:account-reconciliation:stable-key",
            "transaction_date": date(2026, 8, 9),
            "notes": "Bank statement balance",
            "trigger_source": "chat_account_reconciliation",
            "session": ledger_session,
        }
    ]


@pytest.mark.asyncio
async def test_credit_card_payment_proposal_freezes_idempotent_approval_payload(
    monkeypatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class _Reads:
        async def credit_card_payment_options(self, **_kwargs):
            return _payment_options_result()

    monkeypatch.setattr(
        ledger_tools,
        "LedgerReadService",
        lambda **_kwargs: _Reads(),
    )
    service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    result = await handlers["propose_credit_card_payment"](
        {
            "account_id": "card-1",
            "statement_id": "statement-1",
            "as_of": "2026-06-10",
            "scope_fingerprint": _payment_options_scope()["scope_fingerprint"],
            "mode": "full",
            "funding_account_id": "cash-1",
            "payment_date": "2026-06-10",
        },
        session_id="session-card-payment",
        actor="dev-token",
    )

    item = result["proposal_group"]["items"][0]
    revision = item["current_revision"]
    assert item["action_type"] == "pay_credit_card_statement"
    assert revision["payload"]["idempotency_key"].startswith(
        "proposal:credit-card-payment:"
    )
    assert revision["details"]["payment_amount"] == "900.00"
    assert revision["payload"]["approved_payment_amount"] == "900.00"
    assert revision["payload"]["expected_snapshot_fingerprint"] == "a" * 64
    assert revision["details"]["payment_attribution_basis"] == ("posting_date")
    from vestry.attribution.references import model_evidence_cell
    from vestry.orchestrator.tools.evidence import _attach_evidence

    for entry in _attach_evidence("propose_credit_card_payment", result)["evidence"]:
        cell = model_evidence_cell("v1", entry)
        assert cell["payment_kind"] == "exact"
        assert cell["proposal_status"] == "pending"
        assert (
            cell["obligation_state_before"] == revision["details"]["obligation_state"]
        )
        assert "obligation_state" not in cell


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "custom_amount", "payment_kind"),
    [("minimum", None, "under"), ("custom", "1200", "over")],
)
async def test_credit_card_proposal_accepts_partial_payment_without_extra_policy(
    monkeypatch,
    mode,
    custom_amount,
    payment_kind,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class _Reads:
        async def credit_card_payment_options(self, **_kwargs):
            return _payment_options_result(
                remaining_due="1000.00",
                paid_amount="0.00",
                snapshot_fingerprint="b" * 64,
            )

    monkeypatch.setattr(
        ledger_tools,
        "LedgerReadService",
        lambda **_kwargs: _Reads(),
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await handlers["propose_credit_card_payment"](
        {
            "account_id": "card-1",
            "statement_id": "statement-1",
            "as_of": "2026-06-10",
            "scope_fingerprint": _payment_options_scope()["scope_fingerprint"],
            "mode": mode,
            "custom_amount": custom_amount,
            "funding_account_id": "cash-1",
            "payment_date": "2026-06-10",
        },
        session_id="session-card-payment",
        actor="dev-token",
    )
    from vestry.attribution.references import model_evidence_cell
    from vestry.orchestrator.tools.evidence import _attach_evidence

    for entry in _attach_evidence("propose_credit_card_payment", result)["evidence"]:
        cell = model_evidence_cell("v1", entry)
        assert cell["payment_kind"] == payment_kind
        assert cell["proposal_status"] == "pending"
        assert "obligation_state" not in cell


@pytest.mark.asyncio
async def test_credit_card_payment_executor_rechecks_finalized_and_preserves_key(
    monkeypatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    calls: list[dict[str, object]] = []

    class _Payments:
        async def pay_statement(self, **kwargs):
            calls.append(kwargs)
            return {
                "statement": {"id": kwargs["statement_id"]},
                "transaction": {"id": "tx-payment-1"},
            }

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(
        ledger_tools,
        "CreditCardPaymentService",
        lambda **_kwargs: _Payments(),
    )
    service = ledger_tools.create_default_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    doc = await service.create_single_item_group(
        session_id="session-card-payment",
        actor="dev-token",
        action_type="pay_credit_card_statement",
        kind="credit_card_payment",
        title="Credit-card payment ready",
        summary="",
        item_summary="Pay statement",
        payload={
            "action_contract_ref": "propose_credit_card_payment@4",
            "account_id": "card-1",
            "statement_id": "statement-1",
            "mode": "full",
            "custom_amount": None,
            "funding_account_id": "cash-1",
            "funding_amount": None,
            "card_currency": "HKD",
            "funding_currency": "HKD",
            "funding_balance": "5000.00",
            "payment_date": "2026-06-10",
            "idempotency_key": "proposal:credit-card-payment:stable-key",
            "approved_payment_amount": "900.00",
            "expected_snapshot_fingerprint": "c" * 64,
            "payment_options_scope": _payment_options_scope()["query_scope"],
        },
    )

    approved = await service.approve_all(doc.group_id, actor="dev-token")

    assert approved.status == "approved"
    assert calls == [
        {
            "account_id": "card-1",
            "statement_id": "statement-1",
            "mode": "full",
            "custom_amount": None,
            "funding_account_id": "cash-1",
            "funding_amount": None,
            "payment_date": date(2026, 6, 10),
            "idempotency_key": "proposal:credit-card-payment:stable-key",
            "approved_payment_amount": Decimal("900.00"),
            "expected_snapshot_fingerprint": "c" * 64,
            "expected_card_currency": "HKD",
            "expected_funding_currency": "HKD",
            "expected_funding_balance": Decimal("5000.00"),
            "expected_options_scope": _payment_options_scope()["query_scope"],
        }
    ]


def test_propose_subscription_change_handlers_replace_legacy_create_tool() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    assert "subscription_search" in handlers
    assert "propose_subscription_change" in handlers
    assert "propose_subscription" not in handlers
    assert "schedule" in ledger_tools.PROPOSAL_EDITABLE_FIELDS["create_subscription"]
    assert (
        "next_billing_date"
        not in ledger_tools.PROPOSAL_EDITABLE_FIELDS["create_subscription"]
    )


def test_goal_funds_proposal_tool_registers_contribution_and_release_contract() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    tool = next(tool for tool in tools if tool["name"] == "propose_goal_funds_transfer")
    transfer_variants = tool["parameters"]["anyOf"]
    assert "propose_goal_funds_transfer" in handlers
    assert {
        action
        for variant in transfer_variants
        for action in variant["properties"]["action"]["enum"]
    } == {"contribute", "release"}
    all_properties = {
        name for variant in transfer_variants for name in variant["properties"]
    }
    assert {"goal_id", "amount", "source_account_id", "destination_account_id"} <= (
        all_properties
    )
    assert "contribute_goal_funds" not in ledger_tools.PROPOSAL_EDITABLE_FIELDS
    assert "release_goal_funds" not in ledger_tools.PROPOSAL_EDITABLE_FIELDS
    assert (
        "goal_id" not in ledger_tools.PROPOSAL_EDITABLE_FIELDS["revise_goal_definition"]
    )


def test_transaction_proposal_tools_reject_undeclared_internal_fields() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    tools, _handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    single = next(tool for tool in tools if tool["name"] == "propose_transaction")
    batch = next(tool for tool in tools if tool["name"] == "propose_transactions")
    assert "memo" not in single["parameters"]["properties"]
    assert "memo" not in batch["parameters"]["properties"]
    assert single["parameters"]["additionalProperties"] is False
    assert (
        batch["parameters"]["properties"]["items"]["items"]["additionalProperties"]
        is False
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name", ["propose_transaction", "propose_transactions"])
async def test_transaction_proposals_cannot_impersonate_goal_workflow(
    tool_name: str,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    transaction = {
        "type": "transfer",
        "amount": 3000,
        "currency": "HKD",
        "description": "Bypass Goal funds",
        "date": "2026-07-16",
        "source_account_id": "00000000-0000-0000-0000-000000000001",
        "destination_account_id": "00000000-0000-0000-0000-000000000002",
        "source_type": "goal",
        "source_id": "00000000-0000-0000-0000-000000000003",
    }
    arguments = (
        {"items": [transaction]} if tool_name == "propose_transactions" else transaction
    )

    with pytest.raises(ValueError, match="internal ledger fields"):
        await handlers[tool_name](
            arguments,
            session_id="sess-goal-bypass",
            actor="dev-token",
        )


@pytest.mark.asyncio
async def test_subscription_search_matches_source_url_case_insensitively(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class FakeSubscriptionRepository:
        async def resolved_ledger_id(self) -> str:
            return "ledger-test"

        async def list(
            self, *, as_of: date, active_only: bool = True
        ) -> list[dict[str, object]]:
            _ = as_of
            assert active_only is False
            return [
                {
                    "id": "sub_netflix",
                    "name": "Streaming",
                    "source_url": "https://WWW.NETFLIX.com/account",
                    "active": True,
                },
                {
                    "id": "sub_gym",
                    "name": "Gym",
                    "source_url": "https://fitness.example.com",
                    "active": True,
                },
            ]

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        lambda **_kwargs: FakeSubscriptionRepository(),
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await handlers["subscription_search"](
        {"query": "netflix.COM", "as_of": "2026-08-02"},
        session_id="sess-1",
        actor="dev-token",
    )

    assert result["count"] == 1
    assert result["subscriptions"][0]["id"] == "sub_netflix"


@pytest.mark.asyncio
async def test_subscription_search_matches_source_url_fuzzily(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class FakeSubscriptionRepository:
        async def resolved_ledger_id(self) -> str:
            return "ledger-test"

        async def list(
            self, *, as_of: date, active_only: bool = True
        ) -> list[dict[str, object]]:
            _ = as_of
            assert active_only is False
            return [
                {
                    "id": "sub_netflix",
                    "name": "Streaming",
                    "source_url": "https://www.netflix.com/account",
                    "active": True,
                },
                {
                    "id": "sub_gym",
                    "name": "Gym",
                    "source_url": "https://fitness.example.com",
                    "active": True,
                },
            ]

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        lambda **_kwargs: FakeSubscriptionRepository(),
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await handlers["subscription_search"](
        {"query": "netflx.com/acount", "as_of": "2026-08-02"},
        session_id="sess-1",
        actor="dev-token",
    )

    assert result["count"] == 1
    assert result["subscriptions"][0]["id"] == "sub_netflix"


@pytest.mark.asyncio
async def test_subscription_search_matches_name_fuzzily(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class FakeSubscriptionRepository:
        async def resolved_ledger_id(self) -> str:
            return "ledger-test"

        async def list(
            self, *, as_of: date, active_only: bool = True
        ) -> list[dict[str, object]]:
            _ = as_of
            assert active_only is False
            return [
                {
                    "id": "sub_netflix",
                    "name": "Netflix Premium",
                    "source_url": "https://www.netflix.com/account",
                    "active": True,
                },
                {
                    "id": "sub_gym",
                    "name": "Gym",
                    "source_url": "https://fitness.example.com",
                    "active": True,
                },
            ]

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        lambda **_kwargs: FakeSubscriptionRepository(),
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await handlers["subscription_search"](
        {"query": "netflx premum", "as_of": "2026-08-02"},
        session_id="sess-1",
        actor="dev-token",
    )

    assert result["count"] == 1
    assert result["subscriptions"][0]["id"] == "sub_netflix"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("query", "expected_id"),
    [
        ("网飞", "sub_netflix"),
        ("网飞会员", "sub_netflix"),
        ("爱奇艺", "sub_iqiyi"),
    ],
)
async def test_subscription_search_matches_cjk_names(
    monkeypatch: pytest.MonkeyPatch,
    query: str,
    expected_id: str,
) -> None:
    """CJK queries must match CJK-named subscriptions.

    Regression: the matcher previously stripped everything outside ``[a-z0-9]``,
    so any Chinese query collapsed to an empty string and never matched.
    """

    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class FakeSubscriptionRepository:
        async def resolved_ledger_id(self) -> str:
            return "ledger-test"

        async def list(
            self, *, as_of: date, active_only: bool = True
        ) -> list[dict[str, object]]:
            _ = as_of
            assert active_only is False
            return [
                {
                    "id": "sub_netflix",
                    "name": "网飞会员",
                    "source_url": "https://www.netflix.com/account",
                    "active": True,
                },
                {
                    "id": "sub_iqiyi",
                    "name": "爱奇艺黄金会员",
                    "source_url": "https://www.iqiyi.com",
                    "active": True,
                },
            ]

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        lambda **_kwargs: FakeSubscriptionRepository(),
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await handlers["subscription_search"](
        {"query": query, "as_of": "2026-08-02"},
        session_id="sess-1",
        actor="dev-token",
    )

    assert result["count"] == 1
    assert result["subscriptions"][0]["id"] == expected_id


@pytest.mark.asyncio
async def test_subscription_change_update_rejects_empty_category_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An update patch may not blank out the category/account references."""

    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class FakeSubscriptionRepo:
        async def get_by_id(self, subscription_id: str) -> dict[str, object] | None:
            return {"id": subscription_id, "name": "App", "active": True}

    class FakeTransactionRepo:
        async def get_account_identities(self) -> list[dict[str, object]]:
            return []

        async def get_categories(self) -> list[dict[str, object]]:
            return []

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        lambda **_kwargs: FakeSubscriptionRepo(),
    )
    monkeypatch.setattr(
        ledger_tools,
        "LedgerTransactionRepository",
        lambda **_kwargs: FakeTransactionRepo(),
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    with pytest.raises(ledger_tools.ToolInputContractError) as rejected:
        await handlers["propose_subscription_change"](
            {
                "as_of": "2026-08-02",
                "changes": [
                    {
                        "action": "update",
                        "subscription_id": "00000000-0000-0000-0000-000000000001",
                        "patch": {"category_id": ""},
                    }
                ],
            },
            session_id="sess-1",
            actor="dev-token",
        )
    assert rejected.value.cause.errors()[0]["loc"] == (
        "changes",
        0,
        "update",
        "patch",
        "category_id",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["n", "ne", "ai", "app"])
async def test_subscription_search_rejects_short_weak_queries(
    monkeypatch: pytest.MonkeyPatch,
    query: str,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class FakeSubscriptionRepository:
        async def resolved_ledger_id(self) -> str:
            return "ledger-test"

        async def list(
            self, *, as_of: date, active_only: bool = True
        ) -> list[dict[str, object]]:
            _ = as_of
            assert active_only is False
            return [
                {
                    "id": "sub_netflix",
                    "name": "Netflix Premium",
                    "source_url": "https://www.netflix.com/account",
                    "active": True,
                },
                {
                    "id": "sub_openai",
                    "name": "OpenAI Plus",
                    "source_url": "https://chatgpt.com",
                    "active": True,
                },
                {
                    "id": "sub_whatsapp",
                    "name": "WhatsApp Business",
                    "source_url": "https://www.whatsapp.com/business",
                    "active": True,
                },
                {
                    "id": "sub_apple",
                    "name": "Apple iCloud",
                    "source_url": "https://www.apple.com/icloud",
                    "active": True,
                },
            ]

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        lambda **_kwargs: FakeSubscriptionRepository(),
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await handlers["subscription_search"](
        {"query": query, "as_of": "2026-08-02"},
        session_id="sess-1",
        actor="dev-token",
    )

    assert result["count"] == 0
    assert result["subscriptions"] == []


@pytest.mark.asyncio
async def test_subscription_search_matches_stronger_product_name_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class FakeSubscriptionRepository:
        async def resolved_ledger_id(self) -> str:
            return "ledger-test"

        async def list(
            self, *, as_of: date, active_only: bool = True
        ) -> list[dict[str, object]]:
            _ = as_of
            assert active_only is False
            return [
                {
                    "id": "sub_openai",
                    "name": "OpenAI Plus",
                    "source_url": "https://chatgpt.com",
                    "active": True,
                },
                {
                    "id": "sub_apple",
                    "name": "Apple iCloud",
                    "source_url": "https://www.apple.com/icloud",
                    "active": True,
                },
            ]

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        lambda **_kwargs: FakeSubscriptionRepository(),
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await handlers["subscription_search"](
        {"query": "openai plus", "as_of": "2026-08-02"},
        session_id="sess-1",
        actor="dev-token",
    )

    assert result["count"] == 1
    assert result["subscriptions"][0]["id"] == "sub_openai"


@pytest.mark.asyncio
async def test_subscription_search_can_include_paused_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    calls: list[bool] = []

    class FakeSubscriptionRepository:
        async def resolved_ledger_id(self) -> str:
            return "ledger-test"

        async def list(
            self, *, as_of: date, active_only: bool = True
        ) -> list[dict[str, object]]:
            _ = as_of
            calls.append(active_only)
            rows = [
                {
                    "id": "sub_active",
                    "name": "Active plan",
                    "source_url": "https://active.example.com",
                    "active": True,
                },
                {
                    "id": "sub_paused",
                    "name": "Paused plan",
                    "source_url": "https://paused.example.com/billing",
                    "active": False,
                },
            ]
            return [row for row in rows if row["active"]] if active_only else rows

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        lambda **_kwargs: FakeSubscriptionRepository(),
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await handlers["subscription_search"](
        {
            "query": "paused.example",
            "active_only": False,
            "as_of": "2026-08-02",
        },
        session_id="sess-1",
        actor="dev-token",
    )

    assert calls == [False]
    assert result["count"] == 1
    assert result["subscriptions"][0]["id"] == "sub_paused"
    assert result["subscriptions"][0]["active"] is False


@pytest.mark.asyncio
async def test_subscription_search_default_includes_paused_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    calls: list[bool] = []

    class FakeSubscriptionRepository:
        async def resolved_ledger_id(self) -> str:
            return "ledger-test"

        async def list(
            self, *, as_of: date, active_only: bool = True
        ) -> list[dict[str, object]]:
            _ = as_of
            calls.append(active_only)
            return [
                {
                    "id": "sub_active",
                    "name": "Active plan",
                    "source_url": "https://active.example.com",
                    "active": True,
                },
                {
                    "id": "sub_paused",
                    "name": "Paused plan",
                    "source_url": "https://paused.example.com/billing",
                    "active": False,
                },
            ]

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        lambda **_kwargs: FakeSubscriptionRepository(),
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={}),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    result = await handlers["subscription_search"](
        {"query": "", "as_of": "2026-08-02"},
        session_id="sess-1",
        actor="dev-token",
    )

    assert calls == [False]
    assert result["count"] == 2
    assert {row["id"] for row in result["subscriptions"]} == {
        "sub_active",
        "sub_paused",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("category_id", [None, "11111111-2222-3333-4444-555555555555"])
@pytest.mark.parametrize(
    "subscription_date", ["2026-07-31", "2026-08-02", "2026-08-20"]
)
async def test_propose_subscription_change_create_uses_typed_schedule_contract(
    monkeypatch: pytest.MonkeyPatch,
    category_id: str | None,
    subscription_date: str,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    async def _noop(*_args, **_kwargs) -> None:
        return None

    class FakeTransactionRepo:
        async def get_account_identities(self) -> list[dict[str, object]]:
            return [
                {
                    "id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                    "name": "Payment card",
                    "currency_code": "HKD",
                }
            ]

        async def get_categories(self) -> list[dict[str, object]]:
            return [
                {
                    "id": "11111111-2222-3333-4444-555555555555",
                    "name": "Streaming",
                    "full_path": "Subscriptions / Streaming",
                    "type": "expense",
                }
            ]

    monkeypatch.setattr(
        ledger_tools,
        "LedgerTransactionRepository",
        lambda **_kwargs: FakeTransactionRepo(),
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    service = ProposalService(
        store=InMemoryProposalStore(),
        executors={},
        revision_builders={
            "create_subscription": partial(
                ledger_tools._subscription_revision_content,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ),
        },
        payload_normalizers={
            "create_subscription": partial(
                ledger_tools._normalize_subscription_payload,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ),
        },
        editable_fields=ledger_tools.PROPOSAL_EDITABLE_FIELDS,
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    result = await handlers["propose_subscription_change"](
        {
            "as_of": "2026-08-02",
            "changes": [
                {
                    "action": "create",
                    "name": "Netflix",
                    "amount": 18,
                    "currency": "HKD",
                    "schedule": {
                        "frequency": "monthly",
                        "subscription_date": subscription_date,
                        "timezone": "Asia/Hong_Kong",
                    },
                    "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                    "category_id": category_id,
                    "tags": [],
                    "auto_post": False,
                }
            ],
        },
        session_id="sess-1",
        actor="dev-token",
    )

    revision = result["proposal_group"]["items"][0]["current_revision"]
    assert revision["payload"]["as_of"] == "2026-08-02"
    assert "day_of_month" not in revision["payload"]["schedule"]
    assert "billing_anchor_date" not in str(revision)
    assert "active" not in revision["payload"]
    assert revision["payload"]["category_id"] == category_id
    assert revision["payload"]["schedule"]["subscription_date"] == subscription_date
    assert revision["details"]["next_due_date"] == subscription_date
    assert "next_due_date" not in revision["payload"]

    group = result["proposal_group"]
    item = group["items"][0]
    updated = await service.edit_item(
        group["group_id"],
        item["item_id"],
        actor="dev-token",
        patch={
            "schedule": {
                "frequency": "yearly",
                "subscription_date": "2026-08-31",
                "timezone": "Asia/Hong_Kong",
            },
        },
        expected_version=group["version"],
    )
    edited = updated.require_current_revision(updated.items[0])
    assert updated.items[0].status == "pending"
    assert edited.details["next_due_date"] == "2026-08-31"
    assert edited.details["account_display"] == "Payment card"
    assert edited.details["category_display"] == revision["details"]["category_display"]
    assert "next_due_date" not in edited.payload


@pytest.mark.asyncio
async def test_all_tools_register_proposal_transaction_flow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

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
        **_kwargs: object,
    ) -> tuple[dict[str, object], list[dict[str, object]], list[dict[str, object]]]:
        return dict(args), [], []

    monkeypatch.setattr(ledger_tools, "_resolve_transaction_references", _passthrough)
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )

    tool_names = {
        tool["name"]
        for tool in registry.provider_tools()
        if tool.get("type") == "function"
    }
    assert {
        "budget_get_plan",
        "propose_transactions",
        "propose_transaction",
    }.issubset(tool_names)
    assert {
        "bookkeeping_suggest_defaults",
        "subscription_search",
    }.issubset(registry.handlers)
    bookkeeping_tool_def = registry.get_tool_def("bookkeeping_suggest_defaults")
    assert bookkeeping_tool_def is not None
    bookkeeping_parameters = bookkeeping_tool_def.input_schema
    assert tuple(bookkeeping_parameters["required"]) == ("as_of", "query")
    assert (
        "current session context"
        in bookkeeping_parameters["properties"]["as_of"]["description"]
    )
    assert {
        "propose_budget_plan",
        "propose_subscription_change",
        "propose_installment",
    }.issubset(registry.handlers)
    assert "propose_savings_transfer" not in tool_names
    assert "propose_subscription" not in tool_names
    assert "propose_budget" not in tool_names
    budget_get_plan_tool = next(
        tool
        for tool in registry.provider_tools()
        if tool.get("name") == "budget_get_plan"
    )
    propose_budget_plan_tool = next(
        tool.render_tool()
        for tool in registry.tool_defs
        if tool.name == "propose_budget_plan"
    )
    assert "canonical authored monthly budget definition" in str(
        budget_get_plan_tool.get("description")
    )
    assert "complete replacement snapshots" in str(
        propose_budget_plan_tool.get("description")
    )
    assert "does not calculate targets" in str(
        propose_budget_plan_tool.get("description")
    )

    result = await registry.handlers["propose_transaction"](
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
    assert "proposal" not in result
    assert result["summary"] == "Create transaction proposal"
    pg = result["proposal_group"]
    assert pg["group_id"].startswith("grp_")
    assert len(pg["items"]) == 1
    assert pg["items"][0]["current_revision"]["payload"]["amount"] == 88.2


@pytest.mark.asyncio
async def test_cross_currency_transfer_proposal_requires_actual_received_amount(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    source_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    destination_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    same_currency_destination_id = "cccccccc-dddd-eeee-ffff-aaaaaaaaaaaa"
    accounts = [
        {"id": source_id, "name": "HSBC", "currency_code": "HKD"},
        {"id": destination_id, "name": "ICBC", "currency_code": "CNY"},
        {
            "id": same_currency_destination_id,
            "name": "BOC HKD",
            "currency_code": "HKD",
        },
    ]

    async def _resolve(args, **_kwargs):
        return dict(args), accounts, []

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(ledger_tools, "_resolve_transaction_references", _resolve)
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    proposal_service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": lambda _payload: None},
    )
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )

    tool = next(
        candidate
        for candidate in registry.provider_tools()
        if candidate.get("name") == "propose_transaction"
    )
    assert "ask_user_question" in str(tool["description"])
    assert "settled_amount" in tool["parameters"]["properties"]
    assert "settled_currency" in tool["parameters"]["properties"]

    same_currency_result = await registry.handlers["propose_transaction"](
        {
            "type": "transfer",
            "amount": 100,
            "currency": "HKD",
            "description": "转账至中银",
            "date": "2026-07-13",
            "source_account_id": source_id,
            "destination_account_id": same_currency_destination_id,
        },
        session_id="sess-fx-same-currency",
        actor="dev-token",
    )
    same_currency_payload = same_currency_result["proposal_group"]["items"][0][
        "current_revision"
    ]["payload"]
    assert "settled_amount" not in same_currency_payload

    with pytest.raises(ValueError, match="ask_user_question"):
        await registry.handlers["propose_transaction"](
            {
                "type": "transfer",
                "amount": 2350,
                "currency": "HKD",
                "description": "转账至工商银行",
                "date": "2026-07-13",
                "source_account_id": source_id,
                "destination_account_id": destination_id,
            },
            session_id="sess-fx",
            actor="dev-token",
        )

    result = await registry.handlers["propose_transaction"](
        {
            "type": "transfer",
            "amount": 2350,
            "currency": "HKD",
            "settled_amount": 2168.42,
            "settled_currency": "CNY",
            "description": "转账至工商银行",
            "date": "2026-07-13",
            "source_account_id": source_id,
            "destination_account_id": destination_id,
        },
        session_id="sess-fx",
        actor="dev-token",
    )
    payload = result["proposal_group"]["items"][0]["current_revision"]["payload"]
    assert payload["settled_amount"] == 2168.42
    assert payload["settled_currency"] == "CNY"


@pytest.mark.asyncio
async def test_propose_transaction_converts_foreign_expense_to_account_currency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    source_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    accounts = [{"id": source_id, "name": "Visa Gold", "currency_code": "HKD"}]

    async def _resolve(args, **_kwargs):
        return dict(args), accounts, []

    async def _noop(*_args, **_kwargs) -> None:
        return None

    class _Fx:
        async def get_rate(self, from_currency, to_currency, **_kwargs):
            assert from_currency == "USD"
            assert to_currency == "HKD"
            return Decimal("7.8")

    monkeypatch.setattr(ledger_tools, "_resolve_transaction_references", _resolve)
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "LedgerFxService", lambda **_kwargs: _Fx())
    registry = _compile_test_tool_registry(
        ProposalService(
            store=InMemoryProposalStore(),
            executors={"create_transaction": lambda _payload: None},
        )
    )

    result = await registry.handlers["propose_transaction"](
        {
            "type": "expense",
            "amount": 17.74,
            "currency": "USD",
            "description": "GitHub 开发费用",
            "date": "2026-08-29",
            "source_account_id": source_id,
            "tags": ["Daily Expenses"],
        },
        session_id="sess-fx-expense",
        actor="dev-token",
    )
    payload = result["proposal_group"]["items"][0]["current_revision"]["payload"]
    details = result["proposal_group"]["items"][0]["current_revision"]["details"]
    assert payload["amount"] == 17.74
    assert payload["currency"] == "USD"
    assert payload["original_amount"] == 17.74
    assert payload["original_currency"] == "USD"
    assert payload["settled_amount"] == 138.37
    assert payload["settled_currency"] == "HKD"
    assert payload["entry_kind"] == "foreign_purchase"
    assert payload["fx_rate_source"] == "fx_rates"
    assert details["original_amount"] == 17.74
    assert details["original_currency"] == "USD"
    assert details["settled_amount"] == 138.37
    assert details["settled_currency"] == "HKD"


@pytest.mark.asyncio
async def test_propose_transaction_keeps_user_posted_foreign_expense_amount(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    source_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    accounts = [{"id": source_id, "name": "Visa Gold", "currency_code": "HKD"}]

    async def _resolve(args, **_kwargs):
        return dict(args), accounts, []

    async def _noop(*_args, **_kwargs) -> None:
        return None

    class _Fx:
        async def get_rate(self, *_args, **_kwargs):
            raise AssertionError("explicit settled amount must not fetch FX")

    monkeypatch.setattr(ledger_tools, "_resolve_transaction_references", _resolve)
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "LedgerFxService", lambda **_kwargs: _Fx())
    registry = _compile_test_tool_registry(
        ProposalService(
            store=InMemoryProposalStore(),
            executors={"create_transaction": lambda _payload: None},
        )
    )

    result = await registry.handlers["propose_transaction"](
        {
            "type": "expense",
            "amount": 17.74,
            "currency": "USD",
            "settled_amount": 139.12,
            "settled_currency": "HKD",
            "description": "GitHub 开发费用",
            "date": "2026-08-29",
            "source_account_id": source_id,
            "tags": ["Daily Expenses"],
        },
        session_id="sess-fx-expense-posted",
        actor="dev-token",
    )
    payload = result["proposal_group"]["items"][0]["current_revision"]["payload"]
    assert payload["settled_amount"] == 139.12
    assert payload["settled_currency"] == "HKD"
    assert payload["fx_rate_source"] == "actual_received_amount"


@pytest.mark.asyncio
async def test_propose_transaction_asks_for_posted_amount_when_fx_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.ledger.repositories.fx import MissingFxRatesError

    source_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    accounts = [{"id": source_id, "name": "Visa Gold", "currency_code": "HKD"}]

    async def _resolve(args, **_kwargs):
        return dict(args), accounts, []

    async def _noop(*_args, **_kwargs) -> None:
        return None

    class _Fx:
        async def get_rate(self, *_args, **_kwargs):
            raise MissingFxRatesError([{"from": "USD", "to": "HKD"}])

    monkeypatch.setattr(ledger_tools, "_resolve_transaction_references", _resolve)
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "LedgerFxService", lambda **_kwargs: _Fx())
    registry = _compile_test_tool_registry(
        ProposalService(
            store=InMemoryProposalStore(),
            executors={"create_transaction": lambda _payload: None},
        )
    )

    with pytest.raises(ValueError, match="Pass settled_amount in HKD"):
        await registry.handlers["propose_transaction"](
            {
                "type": "expense",
                "amount": 17.74,
                "currency": "USD",
                "description": "GitHub 开发费用",
                "date": "2026-08-29",
                "source_account_id": source_id,
                "tags": ["Daily Expenses"],
            },
            session_id="sess-fx-missing",
            actor="dev-token",
        )


@pytest.mark.asyncio
async def test_budget_get_plan_reads_effective_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.handlers import budget as budget_handlers
    from vestry.orchestrator.tools.registry import create_tool_registry

    class FakeBudgetRepo:
        async def get_plan(
            self, *, month: str, as_of_date=None, assume_total=None
        ) -> dict[str, object]:
            assert assume_total is None
            assert as_of_date == date(2026, 5, 15)
            assert month == "2026-05"
            return _available_budget_plan_payload(month=month)

    monkeypatch.setattr(
        budget_handlers, "LedgerBudgetRepository", lambda **_kwargs: FakeBudgetRepo()
    )
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )

    result = await registry.handlers["budget_get_plan"](
        {"month": "2026-05", "as_of": "2026-05-15"},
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
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    class FakeBudgetRepo:
        async def get_plan(self, *, month: str, as_of_date=None) -> dict[str, object]:
            _ = as_of_date
            assert month == "2026-05"
            return {
                "availability": "available",
                "source_revision": "revision-1",
                "scope_fingerprint": "scope-1",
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

        async def get_recent_allocation_averages(
            self,
            *,
            month: str,
            months: int = 3,
        ) -> dict[str, object]:
            assert month == "2026-05"
            assert months == 3
            return {
                "months": ["2026-02", "2026-03", "2026-04"],
                "currency": "HKD",
                "category_allocations": [
                    {"category_id": "cat-food", "amount": 6500.0},
                    {"category_id": "cat-rent", "amount": 9000.0},
                ],
                "tag_allocations": [
                    {"tag": "日常开支", "amount": 7600.0},
                    {"tag": "固定支出", "amount": 9000.0},
                ],
            }

        async def get_recent_allocation_stats(
            self,
            *,
            month: str,
            months: int = 6,
        ) -> dict[str, object]:
            assert month == "2026-05"
            assert months == 6
            return {
                "months": [
                    "2025-11",
                    "2025-12",
                    "2026-01",
                    "2026-02",
                    "2026-03",
                    "2026-04",
                ],
                "currency": "HKD",
                "category_allocations": [
                    {
                        "category_id": "cat-food",
                        "amount": 6200.0,
                        "mean_amount": 6200.0,
                        "standard_deviation_amount": 800.0,
                        "coefficient_of_variation": 0.129,
                        "p75_amount": 6600.0,
                        "p90_amount": 7200.0,
                        "p95_amount": 7500.0,
                        "active_months": 6,
                        "zero_months": 0,
                    },
                    {
                        "category_id": "cat-rent",
                        "amount": 9000.0,
                        "mean_amount": 9000.0,
                        "standard_deviation_amount": 0.0,
                        "coefficient_of_variation": 0.0,
                        "p75_amount": 9000.0,
                        "p90_amount": 9000.0,
                        "p95_amount": 9000.0,
                        "active_months": 6,
                        "zero_months": 0,
                    },
                ],
                "tag_allocations": [
                    {
                        "tag": "日常开支",
                        "amount": 7600.0,
                        "mean_amount": 7600.0,
                        "standard_deviation_amount": 1200.0,
                        "coefficient_of_variation": 0.158,
                        "p75_amount": 8400.0,
                        "p90_amount": 9100.0,
                        "p95_amount": 9400.0,
                        "active_months": 6,
                        "zero_months": 0,
                    },
                    {
                        "tag": "固定支出",
                        "amount": 9000.0,
                        "mean_amount": 9000.0,
                        "standard_deviation_amount": 0.0,
                        "coefficient_of_variation": 0.0,
                        "p75_amount": 9000.0,
                        "p90_amount": 9000.0,
                        "p95_amount": 9000.0,
                        "active_months": 6,
                        "zero_months": 0,
                    },
                ],
            }

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(
        ledger_tools, "LedgerBudgetRepository", lambda **_kwargs: FakeBudgetRepo()
    )
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    try:
        registry = compile_tool_execution_snapshot(
            create_tool_registry(
                quant_agent=SimpleNamespace(),
                proposal_service=proposal_service,
                analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
                web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            )
        )

        result = await registry.handlers["propose_budget_plan"](
            {
                "month": "2026-05",
                "as_of": "2026-05-15",
                "base_source_revision": "revision-1",
                "scope_fingerprint": "scope-1",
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
    assert first["current_revision"]["details"]["three_month_average_months"] == [
        "2026-02",
        "2026-03",
        "2026-04",
    ]
    assert first["current_revision"]["details"][
        "category_three_month_average_allocations"
    ] == [
        {"category_id": "cat-food", "amount": 6500.0},
        {"category_id": "cat-rent", "amount": 9000.0},
    ]
    assert first["current_revision"]["details"][
        "tag_three_month_average_allocations"
    ] == [
        {"tag": "日常开支", "amount": 7600.0},
        {"tag": "固定支出", "amount": 9000.0},
    ]
    assert first["current_revision"]["details"]["allocation_stats_months"] == [
        "2025-11",
        "2025-12",
        "2026-01",
        "2026-02",
        "2026-03",
        "2026-04",
    ]
    assert first["current_revision"]["details"]["category_allocation_stats"][0] == {
        "category_id": "cat-food",
        "amount": 6200.0,
        "mean_amount": 6200.0,
        "standard_deviation_amount": 800.0,
        "coefficient_of_variation": 0.129,
        "p75_amount": 6600.0,
        "p90_amount": 7200.0,
        "p95_amount": 7500.0,
        "active_months": 6,
        "zero_months": 0,
    }
    assert first["current_revision"]["details"]["tag_allocation_stats"][0] == {
        "tag": "日常开支",
        "amount": 7600.0,
        "mean_amount": 7600.0,
        "standard_deviation_amount": 1200.0,
        "coefficient_of_variation": 0.158,
        "p75_amount": 8400.0,
        "p90_amount": 9100.0,
        "p95_amount": 9400.0,
        "active_months": 6,
        "zero_months": 0,
    }


@pytest.mark.asyncio
async def test_propose_budget_plan_accepts_complete_replacement_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    class FakeBudgetRepo:
        async def get_plan(self, *, month: str, as_of_date=None) -> dict[str, object]:
            _ = as_of_date
            assert month == "2026-05"
            return {
                "availability": "available",
                "source_revision": "revision-1",
                "scope_fingerprint": "scope-1",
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

    monkeypatch.setattr(
        ledger_tools, "LedgerBudgetRepository", lambda **_kwargs: FakeBudgetRepo()
    )
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )

    result = await registry.handlers["propose_budget_plan"](
        {
            "month": "2026-05",
            "as_of": "2026-05-15",
            "base_source_revision": "revision-1",
            "scope_fingerprint": "scope-1",
            "scenarios": [
                {
                    "title": "Travel reallocation",
                    "total_amount": 26000,
                    "currency": "HKD",
                    "allocations": [
                        {"category_id": "cat-app", "amount": 1500},
                        {"category_id": "cat-transport", "amount": 1500},
                        {"category_id": "cat-rent", "amount": 5200},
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
async def test_propose_budget_plan_can_create_the_first_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    class FakeBudgetRepo:
        NO_EFFECTIVE_PLAN_REVISION = "no-effective-budget-plan"

        async def get_plan(self, *, month: str, as_of_date=None) -> dict[str, object]:
            _ = as_of_date
            return {
                "availability": "unavailable",
                "source_revision": None,
                "scope_fingerprint": "scope-empty",
                "month": month,
                "source_type": "empty",
            }

    monkeypatch.setattr(
        ledger_tools, "LedgerBudgetRepository", lambda **_kwargs: FakeBudgetRepo()
    )
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )

    result = await registry.handlers["propose_budget_plan"](
        {
            "month": "2026-08",
            "as_of": "2026-07-29",
            "scope_fingerprint": "scope-empty",
            "scenarios": [
                {
                    "title": "August budget",
                    "total_amount": 20000,
                    "currency": "HKD",
                    "allocations": [{"category_id": "cat-food", "amount": 5000}],
                    "tag_allocations": [],
                }
            ],
        },
        session_id="sess-1",
        actor="dev-token",
    )

    payload = result["proposal_group"]["items"][0]["current_revision"]["payload"]
    assert payload["_base_source_revision"] == "no-effective-budget-plan"
    assert payload["_scope_fingerprint"] == "scope-empty"


@pytest.mark.asyncio
async def test_budget_plan_revision_content_preserves_baseline_after_scope_patch() -> (
    None
):
    from datetime import UTC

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
            "three_month_average_months": ["2026-02", "2026-03", "2026-04"],
            "category_three_month_average_allocations": [
                {"category_id": "dining", "amount": 3200.0}
            ],
            "tag_three_month_average_allocations": [
                {"tag": "日常开支", "amount": 7000.0}
            ],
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
    assert content.details["three_month_average_months"] == [
        "2026-02",
        "2026-03",
        "2026-04",
    ]
    assert content.details["category_three_month_average_allocations"] == [
        {"category_id": "dining", "amount": 3200.0}
    ]
    assert content.details["tag_three_month_average_allocations"] == [
        {"tag": "日常开支", "amount": 7000.0}
    ]


@pytest.mark.asyncio
async def test_propose_budget_plan_rejects_allocations_over_total() -> None:
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )

    with pytest.raises(ValueError, match="category allocations cannot exceed"):
        await registry.handlers["propose_budget_plan"](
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
        await registry.handlers["propose_budget_plan"](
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
        async def save_plan_if_revision(self, **kwargs: object) -> dict[str, object]:
            calls.append(dict(kwargs))
            return {"ok": True, **kwargs}

        async def upsert(self, **_kwargs: object) -> dict[str, object]:
            raise AssertionError("legacy upsert must not be called")

    monkeypatch.setattr(
        ledger_tools, "LedgerBudgetRepository", lambda **_kwargs: FakeBudgetRepo()
    )
    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")

    service = ledger_tools.create_default_proposal_service(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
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
                    "title": "Budget plan",
                    "rationale": "",
                    "total_amount": 18000.0,
                    "currency": "HKD",
                    "_base_source_revision": "revision-1",
                    "_scope_fingerprint": "scope-1",
                    "_as_of": "2026-05-15",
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
            "expected_source_revision": "revision-1",
            "expected_scope_fingerprint": "scope-1",
            "as_of_date": date(2026, 5, 15),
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
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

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
        **_kwargs: object,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        return dict(args), [], []

    monkeypatch.setattr(ledger_tools, "_resolve_transaction_references", _passthrough)
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )

    result = await registry.handlers["propose_transactions"](
        {
            "items": [
                {
                    "type": "expense",
                    "amount": 10,
                    "currency": "HKD",
                    "description": "a",
                    "date": "2026-03-26",
                    "source_account_id": "acct_a",
                },
                {
                    "type": "expense",
                    "amount": 20,
                    "currency": "HKD",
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


@pytest.fixture
def installment_reference_repo(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    from vestry.agents.ledger import tools as ledger_tools

    repo = SimpleNamespace(
        get_account_identities=AsyncMock(
            return_value=[
                {"id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "name": "Visa Testing"}
            ]
        ),
        get_categories=AsyncMock(
            return_value=[
                {
                    "id": "bbbbbbbb-cccc-dddd-eeee-ffffffffffff",
                    "name": "Lifestyle",
                    "type": "expense",
                }
            ]
        ),
    )
    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionRepository", lambda **_kwargs: repo
    )
    return repo


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("missing-account", "Account not found"),
        ("foreign-account", "Account not found"),
        ("foreign-category", "Category not found in ledger or archived"),
        ("archived-category", "Category not found in ledger or archived"),
        ("income-category", "Category type does not match transaction type"),
        ("missing-frequency", "frequency is required"),
        ("missing-amount", "amount_basis and amount are required"),
        ("wrong-payment-amount", "regular_payment_amount"),
    ],
)
async def test_propose_installment_rejects_invalid_inputs_before_persisting(
    monkeypatch: pytest.MonkeyPatch,
    installment_reference_repo: SimpleNamespace,
    case: str,
    message: str,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    ledger_id = uuid.uuid4()
    account = SimpleNamespace(ledger_id=ledger_id)
    category = SimpleNamespace(ledger_id=ledger_id, type="expense", archived_at=None)
    if case == "missing-account":
        account = None
    elif case == "foreign-account":
        account.ledger_id = uuid.uuid4()
    elif case == "foreign-category":
        category.ledger_id = uuid.uuid4()
    elif case == "archived-category":
        category.archived_at = datetime.now()
    elif case == "income-category":
        category.type = "income"

    class FakeSession:
        async def get(self, model, _key):
            return account if model is ledger_tools.AccountModel else category

    @asynccontextmanager
    async def fake_session_scope():
        yield FakeSession()

    monkeypatch.setattr(ledger_tools, "session_scope", fake_session_scope)
    monkeypatch.setattr(
        ledger_tools,
        "LedgerTransactionModule",
        lambda **_kwargs: SimpleNamespace(
            resolved_ledger_id=AsyncMock(return_value=str(ledger_id))
        ),
    )
    service = ProposalService(store=InMemoryProposalStore(), executors={})
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    arguments = {
        "name": "Credit card installment",
        "amount_basis": "principal_total",
        "amount": 500,
        "currency": "HKD",
        "frequency": "monthly",
        "installments_total": 6,
        "start_date": "2026-10-06",
        "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "category_id": "bbbbbbbb-cccc-dddd-eeee-ffffffffffff",
        "tags": ["Fixed Expenses"],
    }
    if case == "missing-frequency":
        arguments.pop("frequency")
    elif case == "missing-amount":
        arguments.pop("amount_basis")
        arguments.pop("amount")
    elif case == "wrong-payment-amount":
        arguments["regular_payment_amount"] = 499
    with pytest.raises(ValueError, match=message):
        await registry.handlers["propose_installment"](
            arguments, session_id="invalid-installment", actor="dev-token"
        )
    assert (
        await service.get_pending_session_ids(
            ["invalid-installment"], actor="dev-token"
        )
        == set()
    )
    installment_reference_repo.get_account_identities.assert_awaited_once()


@pytest.mark.asyncio
async def test_propose_installment_creates_single_item_group(
    monkeypatch: pytest.MonkeyPatch,
    installment_reference_repo: SimpleNamespace,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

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
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )

    result = await registry.handlers["propose_installment"](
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
            "tags": ["Fixed Expenses"],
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
    assert payload["next_due_date"] == "2026-04-15"
    assert payload["tags"] == ["Fixed Expenses"]
    assert payload["exclude_from_budget"] is False
    assert payload["exclude_from_ei"] is False
    details = pg["items"][0]["current_revision"]["details"]
    assert "origin" not in payload
    assert "origin_metadata" not in payload
    assert "origin" not in details
    assert details["account_display"] == "Visa Testing"
    assert details["category_display"] == "Lifestyle"
    installment_reference_repo.get_account_identities.assert_awaited_once()
    installment_reference_repo.get_categories.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.usefixtures("installment_reference_repo")
async def test_propose_installment_excludes_principal_when_source_transaction_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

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
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )

    result = await registry.handlers["propose_installment"](
        {
            "name": "Linked purchase plan",
            "total_amount": 3000,
            "original_amount": 3000,
            "currency": "HKD",
            "frequency": "monthly",
            "installments_total": 3,
            "installment_amount": 1000,
            "start_date": "2026-04-15",
            "account_id": account_id,
            "category_id": category_id,
            "tags": ["Fixed Expenses"],
            "source_transaction_id": "11111111-1111-1111-1111-111111111111",
            "exclude_from_budget": False,
            "exclude_from_ei": False,
        },
        session_id="sess-1",
        actor="dev-token",
    )

    payload = result["proposal_group"]["items"][0]["current_revision"]["payload"]
    assert payload["exclude_from_budget"] is True
    assert payload["exclude_from_ei"] is True


@pytest.mark.asyncio
async def test_installment_normalizer_treats_start_date_as_first_due_anchor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    payload = {
        "name": "Month-end plan",
        "total_amount": 3000,
        "currency": "HKD",
        "frequency": "monthly",
        "installments_total": 3,
        "installments_paid": 0,
        "installment_amount": 1000,
        "start_date": "2026-01-31",
        "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "category_id": "bbbbbbbb-cccc-dddd-eeee-ffffffffffff",
        "tags": ["Fixed Expenses"],
    }

    normalized = await ledger_tools._normalize_installment_payload(
        payload,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    assert normalized["next_due_date"] == "2026-01-31"

    with pytest.raises(ValueError, match="derived from start_date"):
        await ledger_tools._normalize_installment_payload(
            {**payload, "next_due_date": "2026-02-28"},
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )


@pytest.mark.asyncio
async def test_installment_normalizer_preserves_principal_plus_period_fee_semantics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)

    normalized = await ledger_tools._normalize_installment_payload(
        {
            "name": "2026年6月分期",
            "amount_basis": "principal_total",
            "amount": 2963.80,
            "fee_basis": "per_period",
            "fee_amount": 8.30,
            "currency": "HKD",
            "frequency": "monthly",
            "installments_total": 6,
            "start_date": "2026-06-18",
            "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            "category_id": "bbbbbbbb-cccc-dddd-eeee-ffffffffffff",
            "tags": ["Fixed Expenses"],
        },
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    assert normalized["amount_basis"] == "principal_total"
    assert normalized["amount"] == 2963.80
    assert normalized["fee_basis"] == "per_period"
    assert normalized["fee_amount"] == 8.30
    assert normalized["total_amount"] == 3013.60
    assert normalized["original_amount"] == 2963.80
    assert normalized["fee_total"] == 49.80
    assert normalized["fee_per_period"] == 8.30
    assert normalized["installment_amount"] == 502.27


@pytest.mark.asyncio
@pytest.mark.usefixtures("installment_reference_repo")
async def test_propose_installment_statement_conversion_uses_create_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    account_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

    proposal_service = ProposalService(
        store=InMemoryProposalStore(),
        executors={},
    )

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )

    result = await registry.handlers["propose_installment"](
        {
            "name": "March statement installment",
            "amount_basis": "principal_total",
            "amount": 3000,
            "fee_basis": "total",
            "fee_amount": 99,
            "currency": "HKD",
            "frequency": "monthly",
            "installments_total": 3,
            "regular_payment_amount": 1033,
            "account_id": account_id,
            "start_date": "2026-04-10",
            "first_payment_date": "2026-04-14",
            "exclude_from_budget": True,
            "exclude_from_ei": True,
        },
        session_id="sess-1",
        actor="dev-token",
    )

    pg = result["proposal_group"]
    assert pg["kind"] == "create_installment"
    assert pg["items"][0]["action_type"] == "create_installment"
    payload = pg["items"][0]["current_revision"]["payload"]
    assert "origin" not in payload
    assert "origin_metadata" not in payload
    assert "origin" not in pg["items"][0]["current_revision"]["details"]
    assert pg["title"] == "1 installment ready"
    assert "conversion_context" not in payload
    assert payload["exclude_from_budget"] is True
    assert payload["exclude_from_ei"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("account_reference", "category_reference"),
    [
        ("花呗", "购物 / 学习"),
        (
            "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            "bbbbbbbb-cccc-dddd-eeee-ffffffffffff",
        ),
        ("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "购物 / 学习"),
        ("花呗", "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"),
    ],
    ids=["names", "uuids", "account-uuid", "category-uuid"],
)
async def test_propose_installment_resolves_account_and_category_labels(
    monkeypatch: pytest.MonkeyPatch,
    account_reference: str,
    category_reference: str,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    account_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    category_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"

    class FakeRepo:
        async def get_account_identities(self) -> list[dict[str, str]]:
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
            "create_installment": partial(
                ledger_tools._installment_revision_content,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ),
        },
        payload_normalizers={
            "create_installment": partial(
                ledger_tools._normalize_installment_payload,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ),
        },
        editable_fields=ledger_tools.PROPOSAL_EDITABLE_FIELDS,
    )

    account_check = AsyncMock()
    category_check = AsyncMock()

    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionRepository", lambda **_kwargs: _fake_repo()
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", account_check)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", category_check)
    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )

    result = await registry.handlers["propose_installment"](
        {
            "name": "索尼相机分期",
            "total_amount": 3068.06,
            "currency": "HKD",
            "frequency": "monthly",
            "installments_total": 12,
            "installment_amount": 255.67,
            "start_date": "2026-04-08",
            "account_id": account_reference,
            "category_id": category_reference,
            "tags": ["Fixed Expenses"],
        },
        session_id="sess-1",
        actor="dev-token",
    )

    account_check.assert_awaited_once()
    category_check.assert_awaited_once()
    pg = result["proposal_group"]
    item = pg["items"][0]
    payload = item["current_revision"]["payload"]
    details = item["current_revision"]["details"]
    assert payload["account_id"] == account_id
    assert payload["category_id"] == category_id
    assert payload["next_due_date"] == "2026-04-08"
    assert payload["tags"] == ["Fixed Expenses"]
    assert details["account_display"] == "花呗"
    assert details["category_display"] == "购物 / 学习"
    assert details["tags_display"] == "Fixed Expenses"

    updated = await proposal_service.edit_item(
        pg["group_id"],
        item["item_id"],
        actor="dev-token",
        patch={"auto_post": True},
        expected_version=pg["version"],
    )
    updated_item = updated.items[0]
    updated_revision = updated.require_revision(updated_item.current_revision_id)
    assert updated_revision.payload["auto_post"] is True
    assert updated_revision.details["account_display"] == "花呗"
    assert updated_revision.details["category_display"] == "购物 / 学习"
    assert updated_revision.details["tags_display"] == "Fixed Expenses"
    assert "origin" not in updated_revision.details


@pytest.mark.asyncio
async def test_resolver_does_not_fill_empty_account_and_category_from_habit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    acc_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    cat_id = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"

    class FakeRepo:
        _ledger_id: str | None = None

        async def get_account_identities(self) -> list[dict[str, str]]:
            return [{"id": acc_id, "name": "HSBC"}]

        async def get_categories(self) -> list[dict[str, str]]:
            return [{"id": cat_id, "name": "Dining", "type": "expense"}]

    def _fake_repo() -> FakeRepo:
        return FakeRepo()

    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionRepository", lambda **_kwargs: _fake_repo()
    )

    resolved, _acc, _cat = await ledger_tools._resolve_transaction_references(
        {
            "type": "expense",
            "amount": 50,
            "description": "coffee shop",
        },
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    assert "source_account_id" not in resolved
    assert "category_id" not in resolved
    assert "tags" not in resolved


@pytest.mark.asyncio
async def test_habit_does_not_override_ai_account_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    acc_id = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

    class FakeRepo:
        _ledger_id: str | None = None

        async def get_account_identities(self) -> list[dict[str, str]]:
            return [{"id": acc_id, "name": "HSBC"}]

        async def get_categories(self) -> list[dict[str, str]]:
            return [{"id": "cat-1", "name": "Dining", "type": "expense"}]

    def _fake_repo() -> FakeRepo:
        return FakeRepo()

    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionRepository", lambda **_kwargs: _fake_repo()
    )

    resolved, _a, _c = await ledger_tools._resolve_transaction_references(
        {
            "type": "expense",
            "amount": 50,
            "description": "coffee",
            "source_account_id": "Citi",
        },
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )

    # Habit must not stomp AI hint; name resolution still uses original arguments.
    assert resolved["source_account_id"] == "Citi"


@pytest.mark.asyncio
async def test_propose_subscription_change_create_details_include_display_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Create entry details carry resolved account/category names, not raw UUIDs."""

    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    account_uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    category_uuid = "11111111-2222-3333-4444-555555555555"

    class FakeTransactionRepo:
        async def get_account_identities(self) -> list[dict[str, object]]:
            return [{"id": account_uuid, "name": "信用卡"}]

        async def get_categories(self) -> list[dict[str, object]]:
            return [
                {
                    "id": category_uuid,
                    "name": "Software",
                    "full_path": "订阅 / Software",
                    "type": "expense",
                }
            ]

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(
        ledger_tools,
        "LedgerTransactionRepository",
        lambda **_kwargs: FakeTransactionRepo(),
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        proposal_service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    result = await handlers["propose_subscription_change"](
        {
            "as_of": "2026-08-02",
            "changes": [
                {
                    "action": "create",
                    "name": "XGPU",
                    "amount": 76.77,
                    "currency": "HKD",
                    "schedule": {
                        "frequency": "monthly",
                        "subscription_date": "2026-08-29",
                        "timezone": "Asia/Hong_Kong",
                    },
                    "account_id": "信用卡",
                    "category_id": "Software",
                    "tags": [],
                    "auto_post": False,
                }
            ],
        },
        session_id="sess-1",
        actor="dev-token",
    )

    details = result["proposal_group"]["items"][0]["current_revision"]["details"]
    assert details["account_display"] == "信用卡"
    assert details["category_display"] == "订阅 / Software"
    assert details["account_id"] == account_uuid
    assert details["category_id"] == category_uuid


@pytest.mark.asyncio
async def test_propose_subscription_change_update_details_include_display_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Update before/after/current carry account/category names for changed refs."""

    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    old_account = "aaaaaaaa-0000-0000-0000-000000000001"
    new_account = "aaaaaaaa-0000-0000-0000-000000000002"
    old_category = "cccccccc-0000-0000-0000-000000000001"
    new_category = "cccccccc-0000-0000-0000-000000000002"

    class FakeSubscriptionRepo:
        async def get_by_id(
            self, subscription_id: str, *, as_of: date
        ) -> dict[str, object] | None:
            _ = as_of
            return {
                "id": subscription_id,
                "name": "Netflix",
                "amount": "18.00",
                "currency": "HKD",
                "schedule": {
                    "frequency": "monthly",
                    "subscription_date": "2026-05-29",
                    "timezone": "Asia/Hong_Kong",
                },
                "account_id": old_account,
                "category_id": old_category,
                "active": True,
                "version": 4,
            }

    class FakeTransactionRepo:
        async def get_account_identities(self) -> list[dict[str, object]]:
            return [
                {"id": old_account, "name": "汇丰One"},
                {"id": new_account, "name": "信用卡"},
            ]

        async def get_categories(self) -> list[dict[str, object]]:
            return [
                {"id": old_category, "name": "App", "full_path": "订阅 / App"},
                {"id": new_category, "name": "Travel", "full_path": "旅行"},
            ]

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        lambda **_kwargs: FakeSubscriptionRepo(),
    )
    monkeypatch.setattr(
        ledger_tools,
        "LedgerTransactionRepository",
        lambda **_kwargs: FakeTransactionRepo(),
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        proposal_service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    result = await handlers["propose_subscription_change"](
        {
            "as_of": "2026-08-02",
            "changes": [
                {
                    "action": "update",
                    "subscription_id": "55555555-5555-4555-8555-555555555555",
                    "patch": {
                        "account_id": new_account,
                        "category_id": new_category,
                        "currency": "HKD",
                    },
                }
            ],
        },
        session_id="sess-1",
        actor="dev-token",
    )

    details = result["proposal_group"]["items"][0]["current_revision"]["details"]
    assert details["current_subscription"]["account_display"] == "汇丰One"
    assert details["current_subscription"]["category_display"] == "订阅 / App"
    assert details["before"]["account_display"] == "汇丰One"
    assert details["before"]["category_display"] == "订阅 / App"
    assert details["after"]["account_display"] == "信用卡"
    assert details["after"]["category_display"] == "旅行"
    assert "currency" not in details["before"]
    assert "currency" not in details["after"]
    patch = result["proposal_group"]["items"][0]["current_revision"]["payload"]["patch"]
    assert "currency" not in patch


@pytest.mark.asyncio
async def test_propose_subscription_change_create_details_resolve_uuid_inputs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Create entry resolves display names even when account/category are UUIDs.

    The AI usually supplies already-resolved UUIDs (the tool's "not found" error
    tells it to look up a valid account_id first). The card must still show names,
    not raw UUIDs — mirroring the transaction proposal precedent which always
    loads the account/category rows for display.
    """

    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    account_uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    category_uuid = "11111111-2222-3333-4444-555555555555"

    class FakeTransactionRepo:
        async def get_account_identities(self) -> list[dict[str, object]]:
            return [{"id": account_uuid, "name": "信用卡"}]

        async def get_categories(self) -> list[dict[str, object]]:
            return [
                {
                    "id": category_uuid,
                    "name": "Software",
                    "full_path": "订阅 / Software",
                    "type": "expense",
                }
            ]

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(
        ledger_tools,
        "LedgerTransactionRepository",
        lambda **_kwargs: FakeTransactionRepo(),
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        proposal_service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    result = await handlers["propose_subscription_change"](
        {
            "as_of": "2026-08-02",
            "changes": [
                {
                    "action": "create",
                    "name": "XGPU",
                    "amount": 76.77,
                    "currency": "HKD",
                    "schedule": {
                        "frequency": "monthly",
                        "subscription_date": "2026-08-29",
                        "timezone": "Asia/Hong_Kong",
                    },
                    "account_id": account_uuid,
                    "category_id": category_uuid,
                    "tags": [],
                    "auto_post": False,
                }
            ],
        },
        session_id="sess-1",
        actor="dev-token",
    )

    details = result["proposal_group"]["items"][0]["current_revision"]["details"]
    assert details["account_display"] == "信用卡"
    assert details["category_display"] == "订阅 / Software"
    assert details["account_id"] == account_uuid
    assert details["category_id"] == category_uuid
