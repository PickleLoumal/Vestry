from __future__ import annotations

import json
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from vestry.attribution.scope import scope_fingerprint


def _available_budget_plan_payload(*, month: str) -> dict[str, object]:
    payload: dict[str, object] = {
        "availability": "available",
        "unavailable_reason": None,
        "issues": [],
        "query_scope": {
            "ledger_id": "ledger-test",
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


def test_subscription_tools_register_search_and_change_contract() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    tools, _handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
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

    propose_subscription_change_tool = next(
        tool for tool in tools if tool["name"] == "propose_subscription_change"
    )
    parameters = propose_subscription_change_tool["parameters"]
    properties = parameters["properties"]
    required = set(parameters["required"])
    changes = properties["changes"]
    change_item = changes["items"]
    change_properties = change_item["properties"]
    change_required = set(change_item["required"])

    assert changes["type"] == "array"
    assert changes["minItems"] == 1
    assert changes["maxItems"] == 10
    assert change_properties["action"]["enum"] == [
        "create",
        "update",
        "pause",
        "resume",
        "delete",
    ]
    assert "changes" in required
    assert "action" in change_required
    assert "billing_anchor_date" in change_properties
    assert change_properties["source_url"] == {
        "type": "string",
        "maxLength": 2000,
    }
    assert "quarterly" in change_properties["frequency"]["enum"]
    assert "next_billing_date" not in change_properties
    assert "default" not in change_properties["currency"]
    assert "default" not in change_properties["tags"]
    assert "default" not in change_properties["auto_post"]
    assert "default" not in change_properties["active"]
    assert (
        "billing_anchor_date"
        in ledger_tools.PROPOSAL_EDITABLE_FIELDS["create_subscription"]
    )
    assert (
        "next_billing_date"
        not in ledger_tools.PROPOSAL_EDITABLE_FIELDS["create_subscription"]
    )


def test_credit_card_payment_proposal_contract_requires_authoritative_ids() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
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


@pytest.mark.asyncio
async def test_credit_card_payment_proposal_freezes_idempotent_approval_payload(
    monkeypatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class _Reads:
        async def credit_card_payment_options(self, **_kwargs):
            scope = _payment_options_scope()
            return {
                **scope,
                "cards": [
                    {
                        "account_id": "card-1",
                        "account_name": "HSBC Pulse",
                        "currency": "HKD",
                        "payable_statements": [
                            {
                                "statement_id": "statement-1",
                                "closing_date": "2026-05-31",
                                "due_date": "2026-06-10",
                                "statement_balance": 1000.0,
                                "remaining_due": 900.0,
                                "minimum_payment_due": 200.0,
                                "effective_paid_amount": 100.0,
                                "cycle_state": "naturally_closed",
                                "obligation_state": "partially_paid",
                                "payment_attribution_basis": "effective_fifo_allocated",
                                "payment_snapshot_fingerprint": "a" * 64,
                            }
                        ],
                    }
                ],
                "funding_accounts": [
                    {
                        "account_id": "cash-1",
                        "account_name": "HSBC current",
                        "currency": "HKD",
                    }
                ],
            }

    monkeypatch.setattr(ledger_tools, "LedgerReadService", _Reads)
    service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(service)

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
    assert revision["details"]["payment_amount"] == 900.0
    assert revision["payload"]["approved_payment_amount"] == "900.00"
    assert revision["payload"]["expected_snapshot_fingerprint"] == "a" * 64
    assert revision["details"]["payment_attribution_basis"] == (
        "effective_fifo_allocated"
    )


@pytest.mark.asyncio
async def test_credit_card_payment_proposal_requires_explicit_underpayment_policy(
    monkeypatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class _Reads:
        async def credit_card_payment_options(self, **_kwargs):
            scope = _payment_options_scope()
            return {
                **scope,
                "cards": [
                    {
                        "account_id": "card-1",
                        "account_name": "Card",
                        "currency": "HKD",
                        "payable_statements": [
                            {
                                "statement_id": "statement-1",
                                "statement_balance": 1000.0,
                                "remaining_due": 1000.0,
                                "minimum_payment_due": 200.0,
                                "effective_paid_amount": 0.0,
                                "closing_date": "2026-05-31",
                                "due_date": "2026-06-10",
                                "cycle_state": "naturally_closed",
                                "obligation_state": "unpaid",
                                "payment_attribution_basis": "effective_fifo_allocated",
                                "payment_snapshot_fingerprint": "b" * 64,
                            }
                        ],
                    }
                ],
                "funding_accounts": [
                    {
                        "account_id": "cash-1",
                        "account_name": "Cash",
                        "currency": "HKD",
                    }
                ],
            }

    monkeypatch.setattr(ledger_tools, "LedgerReadService", _Reads)
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    with pytest.raises(ValueError, match="Underpayment requires"):
        await handlers["propose_credit_card_payment"](
            {
                "account_id": "card-1",
                "statement_id": "statement-1",
                "as_of": "2026-06-10",
                "scope_fingerprint": _payment_options_scope()["scope_fingerprint"],
                "mode": "minimum",
                "funding_account_id": "cash-1",
                "payment_date": "2026-06-10",
            },
            session_id="session-card-payment",
            actor="dev-token",
        )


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
    monkeypatch.setattr(ledger_tools, "CreditCardPaymentService", _Payments)
    service = ledger_tools.create_default_proposal_service()
    doc = await service.create_single_item_group(
        session_id="session-card-payment",
        actor="dev-token",
        action_type="pay_credit_card_statement",
        kind="credit_card_payment",
        title="Credit-card payment ready",
        summary="",
        item_summary="Pay statement",
        payload={
            "account_id": "card-1",
            "statement_id": "statement-1",
            "mode": "full",
            "custom_amount": None,
            "funding_account_id": "cash-1",
            "funding_amount": None,
            "over_under_decision": None,
            "payment_date": "2026-06-10",
            "idempotency_key": "proposal:credit-card-payment:stable-key",
            "approved_payment_amount": "900.00",
            "expected_snapshot_fingerprint": "c" * 64,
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
            "decision": None,
            "payment_date": date(2026, 6, 10),
            "idempotency_key": "proposal:credit-card-payment:stable-key",
            "require_finalized": True,
            "approved_payment_amount": Decimal("900.00"),
            "expected_snapshot_fingerprint": "c" * 64,
        }
    ]


def test_propose_subscription_change_handlers_replace_legacy_create_tool() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    assert "subscription_search" in handlers
    assert "propose_subscription_change" in handlers
    assert "propose_subscription" not in handlers
    assert (
        "billing_anchor_date"
        in ledger_tools.PROPOSAL_EDITABLE_FIELDS["create_subscription"]
    )
    assert (
        "next_billing_date"
        not in ledger_tools.PROPOSAL_EDITABLE_FIELDS["create_subscription"]
    )


def test_goal_proposal_tool_registers_create_and_update_contract() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    tool = next(tool for tool in tools if tool["name"] == "propose_goal_change")
    properties = tool["parameters"]["properties"]

    assert "propose_goal_change" in handlers
    assert properties["action"]["enum"] == ["create", "update"]
    assert properties["kind"]["enum"] == ["quantified", "savings"]
    assert "primary_metric" in properties
    assert "guardrails" in properties
    assert properties["savings"]["properties"]["funding_mode"]["enum"] == [
        "existing",
        "virtual",
    ]
    assert "initial_contribution" in properties["savings"]["properties"]
    assert "create_goal" in ledger_tools.PROPOSAL_EDITABLE_FIELDS
    assert "update_goal" in ledger_tools.PROPOSAL_EDITABLE_FIELDS
    assert "kind" in ledger_tools.PROPOSAL_EDITABLE_FIELDS["create_goal"]
    assert "savings" in ledger_tools.PROPOSAL_EDITABLE_FIELDS["create_goal"]
    assert "primary_metric" in ledger_tools.PROPOSAL_EDITABLE_FIELDS["create_goal"]


@pytest.mark.asyncio
async def test_propose_goal_change_create_returns_approval_group() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_goal_change"](
        {
            "action": "create",
            "title": "Keep runway above 5 months",
            "template_id": "runway_cash_reserve",
            "status": "active",
            "priority": "critical",
            "scope_type": "ledger",
            "primary_metric": {
                "metric_id": "survival_runway.months",
                "operator": "gte",
                "target_value": 5,
                "unit": "months",
            },
            "guardrails": [
                {
                    "metric_id": "savings_rate_percent",
                    "operator": "gte",
                    "target_value": 20,
                    "unit": "percent",
                    "enabled": True,
                }
            ],
            "memo": "Quantified from the user's runway preference.",
        },
        session_id="sess-1",
        actor="dev-token",
    )

    group = result["proposal_group"]
    item = group["items"][0]
    revision = item["current_revision"]

    assert item["action_type"] == "create_goal"
    assert revision["summary"] == "Keep runway above 5 months"
    assert revision["payload"]["primary_metric"]["target_value"] == 5
    assert revision["details"]["primary_metric"] == "survival_runway.months >= 5 months"
    assert revision["details"]["guardrails"] == ["savings_rate_percent >= 20 percent"]
    assert result["summary"] == "Prepared goal proposal"
    assert result["answer_part"] == {
        "type": "proposal_ref",
        "group_id": group["group_id"],
    }
    assert result["answer_token"] == f"[proposal:{group['group_id']}]"
    assert "exactly once" in result["render_contract"]


@pytest.mark.asyncio
async def test_propose_goal_change_accepts_virtual_savings_goal(monkeypatch) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})

    class _Accounts:
        async def get_all_accounts(self):
            return [
                {
                    "id": "account-hkd",
                    "name": "HSBC current",
                    "currency_code": "HKD",
                }
            ]

    class _FxService:
        async def get_rate(
            self,
            from_currency: str,
            to_currency: str,
            *,
            as_of: date,
        ) -> Decimal:
            assert (from_currency, to_currency) == ("HKD", "JPY")
            assert as_of == date(2026, 7, 16)
            return Decimal("19")

    monkeypatch.setattr(ledger_tools, "LedgerTransactionRepository", _Accounts)
    monkeypatch.setattr(ledger_tools, "LedgerFxService", _FxService)
    monkeypatch.setattr(
        ledger_tools,
        "ledger_business_date",
        lambda: date(2026, 7, 16),
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_goal_change"](
        {
            "action": "create",
            "title": "Japan trip",
            "kind": "savings",
            "status": "active",
            "priority": "standard",
            "scope_type": "ledger",
            "target_date": "2027-04-01",
            "savings": {
                "funding_mode": "virtual",
                "currency": "jpy",
                "target_amount": 500_000,
                "initial_contribution": {
                    "source_account_id": "account-hkd",
                    "amount": 1_000,
                    "fx_fee_amount": 20,
                    "fx_fee_currency": "hkd",
                },
            },
            "memo": "Create a dedicated savings account for the trip.",
        },
        session_id="sess-savings",
        actor="dev-token",
    )

    item = result["proposal_group"]["items"][0]
    revision = item["current_revision"]

    assert item["action_type"] == "create_goal"
    assert revision["payload"]["kind"] == "savings"
    assert revision["payload"]["template_id"] == "savings_goal"
    assert revision["payload"]["primary_metric"] is None
    assert revision["payload"]["savings"] == {
        "funding_mode": "virtual",
        "existing_account_id": None,
        "currency": "JPY",
        "target_amount": 500_000.0,
        "initial_contribution": {
            "source_account_id": "account-hkd",
            "amount": 1_000.0,
            "settled_amount": 19_000.0,
            "executed_fx_rate": 19.0,
            "fx_fee_amount": 20.0,
            "fx_fee_currency": "HKD",
        },
    }
    assert revision["details"]["kind"] == "savings"
    assert revision["details"]["savings"]["funding_mode"] == "virtual"
    assert revision["details"]["savings"]["target_amount"] == 500_000.0
    initial_details = revision["details"]["savings"]["initial_contribution"]
    assert initial_details["source_account_display"] == "HSBC current"
    assert initial_details["source_currency"] == "HKD"
    assert initial_details["destination_currency"] == "JPY"


@pytest.mark.asyncio
async def test_propose_savings_goal_target_update_hydrates_money_context(
    monkeypatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class _Goals:
        async def get_by_id(self, goal_id: str):
            assert goal_id == "goal-home"
            return {
                "id": goal_id,
                "title": "Home deposit",
                "kind": "savings",
                "savings": {
                    "funding_mode": "existing",
                    "funding_account": {
                        "id": "account-home",
                        "name": "HSBC Home Savings",
                        "currency_code": "HKD",
                    },
                },
            }

    monkeypatch.setattr(ledger_tools, "LedgerGoalRepository", _Goals)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_goal_change"](
        {
            "action": "update",
            "goal_id": "goal-home",
            "patch": {"savings": {"target_amount": 800_000}},
        },
        session_id="sess-goal-update",
        actor="dev-token",
    )

    revision = result["proposal_group"]["items"][0]["current_revision"]
    assert revision["payload"] == {
        "goal_id": "goal-home",
        "patch": {"savings": {"target_amount": 800_000.0}},
    }
    assert revision["details"]["title"] == "Home deposit"
    assert revision["details"]["savings"] == {
        "funding_mode": "existing",
        "existing_account_id": "account-home",
        "currency": "HKD",
        "target_amount": 800_000.0,
        "initial_contribution": None,
        "funding_account_display": "HSBC Home Savings",
        "funding_account_currency": "HKD",
    }


def test_goal_funds_proposal_tool_registers_contribution_and_release_contract() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    tool = next(tool for tool in tools if tool["name"] == "propose_goal_funds_transfer")
    properties = tool["parameters"]["properties"]

    assert "propose_goal_funds_transfer" in handlers
    assert properties["action"]["enum"] == ["contribute", "release"]
    assert {"goal_id", "amount", "source_account_id", "destination_account_id"} <= set(
        properties
    )
    assert "contribute_goal_funds" in ledger_tools.PROPOSAL_EDITABLE_FIELDS
    assert "release_goal_funds" in ledger_tools.PROPOSAL_EDITABLE_FIELDS
    assert "goal_id" not in ledger_tools.PROPOSAL_EDITABLE_FIELDS["update_goal"]
    assert (
        "goal_id" not in ledger_tools.PROPOSAL_EDITABLE_FIELDS["contribute_goal_funds"]
    )
    assert "goal_id" not in ledger_tools.PROPOSAL_EDITABLE_FIELDS["release_goal_funds"]
    assert (
        "fx_fee_currency"
        not in ledger_tools.PROPOSAL_EDITABLE_FIELDS["contribute_goal_funds"]
    )
    assert (
        "fx_fee_currency"
        not in ledger_tools.PROPOSAL_EDITABLE_FIELDS["release_goal_funds"]
    )


def test_transaction_proposal_tools_reject_undeclared_internal_fields() -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    tools, _handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    single = next(tool for tool in tools if tool["name"] == "propose_transaction")
    batch = next(tool for tool in tools if tool["name"] == "propose_transactions")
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
        ProposalService(store=InMemoryProposalStore(), executors={})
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
@pytest.mark.parametrize(
    ("arguments", "expected_action_type", "expected_account_field"),
    [
        (
            {
                "action": "contribute",
                "goal_id": "goal-trip",
                "source_account_id": "account-hkd",
                "amount": 1_000,
                "fx_fee_amount": 20,
                "fx_fee_currency": "hkd",
            },
            "contribute_goal_funds",
            "source_account_id",
        ),
        (
            {
                "action": "release",
                "goal_id": "goal-trip",
                "destination_account_id": "account-jpy",
                "amount": 5_000,
            },
            "release_goal_funds",
            "destination_account_id",
        ),
    ],
)
async def test_propose_goal_funds_transfer_returns_approval_group(
    arguments: dict[str, object],
    expected_action_type: str,
    expected_account_field: str,
    monkeypatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})

    class _Goals:
        async def get_by_id(self, goal_id: str):
            assert goal_id == "goal-trip"
            return {
                "id": goal_id,
                "title": "Japan trip",
                "kind": "savings",
                "savings": {
                    "funding_account": {
                        "id": "goal-jpy",
                        "name": "Japan trip savings",
                        "currency_code": "JPY",
                    }
                },
            }

    class _Accounts:
        async def get_all_accounts(self):
            return [
                {
                    "id": "account-hkd",
                    "name": "HSBC current",
                    "currency_code": "HKD",
                },
                {
                    "id": "account-jpy",
                    "name": "SMBC",
                    "currency_code": "JPY",
                },
            ]

    class _FxService:
        async def get_rate(
            self,
            from_currency: str,
            to_currency: str,
            *,
            as_of: date,
        ) -> Decimal:
            assert (from_currency, to_currency) == ("HKD", "JPY")
            assert as_of == date(2026, 7, 16)
            return Decimal("19")

    monkeypatch.setattr(ledger_tools, "LedgerGoalRepository", _Goals)
    monkeypatch.setattr(ledger_tools, "LedgerTransactionRepository", _Accounts)
    monkeypatch.setattr(ledger_tools, "LedgerFxService", _FxService)
    monkeypatch.setattr(
        ledger_tools,
        "ledger_business_date",
        lambda: date(2026, 7, 16),
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_goal_funds_transfer"](
        arguments,
        session_id="sess-funds",
        actor="dev-token",
    )

    group = result["proposal_group"]
    item = group["items"][0]
    payload = item["current_revision"]["payload"]

    assert group["kind"] == "goal_funds"
    assert item["action_type"] == expected_action_type
    assert payload["goal_id"] == "goal-trip"
    assert payload[expected_account_field] == arguments[expected_account_field]
    assert payload["idempotency_key"].startswith("goal:goal-trip:")
    if arguments["action"] == "contribute":
        assert payload["settled_amount"] == 19_000.0
        assert payload["executed_fx_rate"] == 19.0
        assert payload["fx_fee_amount"] == 20.0
        assert payload["fx_fee_currency"] == "HKD"
    details = item["current_revision"]["details"]
    assert details["goal_display"] == "Japan trip"
    assert details["source_currency"] == (
        "HKD" if arguments["action"] == "contribute" else "JPY"
    )
    assert details["destination_currency"] == "JPY"
    assert details["system_fx_rate"] == (
        19.0 if arguments["action"] == "contribute" else 1.0
    )
    assert details["fx_quote_date"] == "2026-07-16"
    if arguments["action"] == "contribute":
        assert details["fx_fee_amount"] == 20.0
        assert details["fx_fee_currency"] == "HKD"
    assert result["summary"] == "Prepared Goal funds transfer proposal"


@pytest.mark.asyncio
async def test_default_proposal_service_approves_create_goal(monkeypatch) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    created_payloads: list[dict] = []

    class _Repo:
        async def create(self, payload: dict):
            created_payloads.append(payload)
            return {
                "id": "goal-new",
                **payload,
                "latest_snapshot": None,
                "created_at": datetime(2026, 6, 6, 8, 30, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 6, 6, 8, 31, tzinfo=timezone.utc),
            }

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(ledger_tools, "LedgerGoalRepository", lambda: _Repo())

    service = ledger_tools.create_default_proposal_service()
    doc = await service.create_single_item_group(
        session_id="sess-1",
        actor="dev-token",
        action_type="create_goal",
        kind="goal",
        title="1 goal ready",
        summary="",
        item_summary="Keep runway above 5 months",
        payload={
            "title": "Keep runway above 5 months",
            "template_id": "runway_cash_reserve",
            "status": "active",
            "priority": "critical",
            "scope_type": "ledger",
            "primary_metric": {
                "metric_id": "survival_runway.months",
                "operator": "gte",
                "target_value": 5,
            },
        },
    )

    approved = await service.approve_all(doc.group_id, actor="dev-token")

    assert approved.status == "approved"
    assert created_payloads[0]["title"] == "Keep runway above 5 months"
    assert created_payloads[0]["primary_metric"]["target_value"] == 5.0
    assert approved.items[0].execution_result is not None
    json.dumps(approved.items[0].execution_result)
    assert approved.items[0].execution_result["created_at"] == "2026-06-06T08:30:00Z"


@pytest.mark.asyncio
async def test_default_proposal_service_approves_create_savings_goal(
    monkeypatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    created_payloads: list[dict[str, object]] = []

    class _Repo:
        async def create(self, payload: dict[str, object]):
            created_payloads.append(payload)
            return {
                **payload,
                "id": "goal-trip",
                "savings": {
                    "funding_mode": "virtual",
                    "funding_account": {
                        "id": "goal-account",
                        "name": "Japan trip savings",
                        "currency_code": "JPY",
                        "is_virtual": True,
                        "current_balance": 0,
                    },
                    "target_amount": 500_000,
                    "current_amount": 0,
                    "percentage": 0,
                    "funded": False,
                    "source_breakdown": [],
                },
                "latest_snapshot": None,
                "created_at": datetime(2026, 7, 16, 8, 30, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 7, 16, 8, 31, tzinfo=timezone.utc),
            }

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(ledger_tools, "LedgerGoalRepository", lambda: _Repo())

    service = ledger_tools.create_default_proposal_service()
    doc = await service.create_single_item_group(
        session_id="sess-savings",
        actor="dev-token",
        action_type="create_goal",
        kind="goal",
        title="1 goal ready",
        summary="",
        item_summary="Japan trip",
        payload={
            "title": "Japan trip",
            "kind": "savings",
            "status": "active",
            "savings": {
                "funding_mode": "virtual",
                "currency": "JPY",
                "target_amount": 500_000,
            },
        },
    )

    approved = await service.approve_all(doc.group_id, actor="dev-token")

    assert approved.status == "approved"
    assert created_payloads[0]["kind"] == "savings"
    assert created_payloads[0]["template_id"] == "savings_goal"
    assert created_payloads[0]["savings"] == {
        "funding_mode": "virtual",
        "existing_account_id": None,
        "currency": "JPY",
        "target_amount": 500_000.0,
        "initial_contribution": None,
    }
    execution_result = approved.items[0].execution_result
    assert execution_result is not None
    assert execution_result["savings"]["funding_account"]["id"] == "goal-account"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("action_type", "repo_method", "payload"),
    [
        (
            "contribute_goal_funds",
            "contribute",
            {
                "goal_id": "goal-trip",
                "source_account_id": "account-hkd",
                "amount": 1_000,
                "idempotency_key": "goal-funds-contribute-1",
            },
        ),
        (
            "release_goal_funds",
            "release",
            {
                "goal_id": "goal-trip",
                "destination_account_id": "account-jpy",
                "amount": 5_000,
                "idempotency_key": "goal-funds-release-1",
            },
        ),
    ],
)
async def test_default_proposal_service_approves_goal_funds_transfer(
    monkeypatch,
    action_type: str,
    repo_method: str,
    payload: dict[str, object],
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    calls: list[tuple[str, str, dict[str, object]]] = []

    def _result() -> dict[str, object]:
        return {
            "goal": {
                "id": "goal-trip",
                "title": "Japan trip",
                "kind": "savings",
                "template_id": "savings_goal",
                "status": "active",
                "priority": "standard",
                "scope_type": "ledger",
                "scope_ref_id": None,
                "scope_value": None,
                "primary_metric": None,
                "guardrails": [],
                "target_date": None,
                "savings": {
                    "funding_mode": "virtual",
                    "funding_account": {
                        "id": "goal-account",
                        "name": "Japan trip savings",
                        "currency_code": "JPY",
                        "is_virtual": True,
                        "current_balance": 19_000,
                    },
                    "target_amount": 500_000,
                    "current_amount": 19_000,
                    "percentage": 3.8,
                    "funded": False,
                    "source_breakdown": [],
                },
                "metadata": {},
                "latest_snapshot": None,
                "created_at": datetime(2026, 7, 16, 8, 30, tzinfo=timezone.utc),
                "updated_at": datetime(2026, 7, 16, 8, 31, tzinfo=timezone.utc),
            },
            "transaction": {
                "id": "txn-goal-funds",
                "posted_at": datetime(2026, 7, 16, 8, 31, tzinfo=timezone.utc),
            },
        }

    class _Repo:
        async def contribute(self, goal_id: str, body: dict[str, object]):
            calls.append(("contribute", goal_id, body))
            return _result()

        async def release(self, goal_id: str, body: dict[str, object]):
            calls.append(("release", goal_id, body))
            return _result()

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(ledger_tools, "LedgerGoalRepository", lambda: _Repo())

    service = ledger_tools.create_default_proposal_service()
    doc = await service.create_single_item_group(
        session_id="sess-funds",
        actor="dev-token",
        action_type=action_type,
        kind="goal_funds",
        title="1 Goal funds transfer ready",
        summary="",
        item_summary="Goal funds transfer",
        payload=payload,
    )

    approved = await service.approve_all(doc.group_id, actor="dev-token")

    assert approved.status == "approved"
    assert len(calls) == 1
    called_method, called_goal_id, called_payload = calls[0]
    assert called_method == repo_method
    assert called_goal_id == "goal-trip"
    assert called_payload["amount"] == float(payload["amount"])
    assert called_payload["idempotency_key"] == payload["idempotency_key"]
    execution_result = approved.items[0].execution_result
    assert execution_result is not None
    assert execution_result["goal"]["kind"] == "savings"
    assert execution_result["transaction"]["posted_at"] == "2026-07-16T08:31:00+00:00"


@pytest.mark.asyncio
async def test_goal_funds_edit_freezes_user_settlement_without_approval_requote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    fx_calls: list[tuple[str, str, date]] = []
    contributions: list[tuple[str, dict[str, object]]] = []

    def _goal(*, balance: float = 0) -> dict[str, object]:
        return {
            "id": "goal-trip",
            "title": "Japan trip",
            "kind": "savings",
            "template_id": "savings_goal",
            "status": "active",
            "priority": "standard",
            "scope_type": "ledger",
            "scope_ref_id": None,
            "scope_value": None,
            "primary_metric": None,
            "guardrails": [],
            "target_date": None,
            "savings": {
                "funding_mode": "virtual",
                "funding_account": {
                    "id": "goal-account",
                    "name": "Japan trip savings",
                    "currency_code": "JPY",
                    "is_virtual": True,
                    "current_balance": balance,
                },
                "target_amount": 500_000,
                "current_amount": balance,
                "percentage": balance / 5_000,
                "funded": False,
                "source_breakdown": [],
            },
            "metadata": {},
            "latest_snapshot": None,
            "created_at": datetime(2026, 7, 16, 8, 30, tzinfo=timezone.utc),
            "updated_at": datetime(2026, 7, 16, 8, 31, tzinfo=timezone.utc),
        }

    class _Repo:
        async def get_by_id(self, goal_id: str):
            assert goal_id == "goal-trip"
            return _goal()

        async def contribute(self, goal_id: str, body: dict[str, object]):
            contributions.append((goal_id, body))
            return {
                "goal": _goal(balance=float(body["settled_amount"])),
                "transaction": {
                    "id": "txn-goal-funds",
                    "posted_at": datetime(2026, 7, 16, 8, 31, tzinfo=timezone.utc),
                },
            }

    class _Accounts:
        async def get_all_accounts(self):
            return [
                {
                    "id": "account-hkd",
                    "name": "HSBC current",
                    "currency_code": "HKD",
                    "current_balance": 10_000,
                }
            ]

    class _FxService:
        async def get_rate(
            self,
            from_currency: str,
            to_currency: str,
            *,
            as_of: date,
        ) -> Decimal:
            fx_calls.append((from_currency, to_currency, as_of))
            return Decimal("20")

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(ledger_tools, "LedgerGoalRepository", _Repo)
    monkeypatch.setattr(ledger_tools, "LedgerTransactionRepository", _Accounts)
    monkeypatch.setattr(ledger_tools, "LedgerFxService", _FxService)
    monkeypatch.setattr(
        ledger_tools,
        "ledger_business_date",
        lambda: date(2026, 7, 16),
    )

    service = ledger_tools.create_default_proposal_service()
    doc = await service.create_single_item_group(
        session_id="sess-edit-goal-funds",
        actor="dev-token",
        action_type="contribute_goal_funds",
        kind="goal_funds",
        title="1 Goal contribution ready",
        summary="",
        item_summary="Contribute to Goal",
        payload={
            "goal_id": "goal-trip",
            "source_account_id": "account-hkd",
            "amount": 1_000,
            "settled_amount": 19_000,
            "executed_fx_rate": 19,
            "fx_fee_amount": 20,
            "fx_fee_currency": "HKD",
            "idempotency_key": "goal-funds-edit-1",
        },
    )

    with pytest.raises(ValueError, match="Unsupported edit fields.*goal_id"):
        await service.edit_item(
            doc.group_id,
            doc.items[0].item_id,
            actor="dev-token",
            patch={"goal_id": "goal-other"},
        )

    with pytest.raises(
        ValueError,
        match="executed_fx_rate does not match settled_amount",
    ):
        await service.edit_item(
            doc.group_id,
            doc.items[0].item_id,
            actor="dev-token",
            patch={
                "amount": 2_000,
                "settled_amount": 41_000,
                "executed_fx_rate": 19,
            },
        )
    fx_calls.clear()

    edited = await service.edit_item(
        doc.group_id,
        doc.items[0].item_id,
        actor="dev-token",
        patch={
            "amount": 2_000,
            "settled_amount": 41_000,
            "executed_fx_rate": 20.5,
            "fx_fee_amount": 30,
        },
    )
    revision = edited.require_revision(edited.items[0].current_revision_id)
    assert revision.payload["goal_id"] == "goal-trip"
    assert revision.payload["amount"] == 2_000
    assert revision.payload["settled_amount"] == 41_000
    assert revision.payload["executed_fx_rate"] == 20.5
    assert revision.payload["fx_fee_amount"] == 30
    assert revision.payload["fx_fee_currency"] == "HKD"
    assert fx_calls == [("HKD", "JPY", date(2026, 7, 16))]

    approved = await service.approve_all(edited.group_id, actor="dev-token")

    assert approved.status == "approved"
    assert fx_calls == [("HKD", "JPY", date(2026, 7, 16))]
    assert contributions == [
        (
            "goal-trip",
            {
                "source_account_id": "account-hkd",
                "amount": 2_000.0,
                "settled_amount": 41_000.0,
                "executed_fx_rate": 20.5,
                "fx_fee_amount": 30.0,
                "fx_fee_currency": "HKD",
                "idempotency_key": "goal-funds-edit-1",
            },
        )
    ]


@pytest.mark.asyncio
async def test_initial_contribution_edit_refreshes_quote_and_clears_same_currency_fx(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    fx_calls: list[tuple[str, str, date]] = []

    class _Accounts:
        async def get_all_accounts(self):
            return [
                {
                    "id": "account-hkd",
                    "name": "HSBC current",
                    "currency_code": "HKD",
                    "current_balance": 10_000,
                }
            ]

    class _FxService:
        async def get_rate(
            self,
            from_currency: str,
            to_currency: str,
            *,
            as_of: date,
        ) -> Decimal:
            fx_calls.append((from_currency, to_currency, as_of))
            return Decimal("20")

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    monkeypatch.setattr(ledger_tools, "LedgerTransactionRepository", _Accounts)
    monkeypatch.setattr(ledger_tools, "LedgerFxService", _FxService)
    monkeypatch.setattr(
        ledger_tools,
        "ledger_business_date",
        lambda: date(2026, 7, 16),
    )

    service = ledger_tools.create_default_proposal_service()
    doc = await service.create_single_item_group(
        session_id="sess-edit-initial",
        actor="dev-token",
        action_type="create_goal",
        kind="goal",
        title="1 Goal ready",
        summary="",
        item_summary="Japan trip",
        payload={
            "title": "Japan trip",
            "kind": "savings",
            "status": "active",
            "savings": {
                "funding_mode": "virtual",
                "currency": "JPY",
                "target_amount": 500_000,
                "initial_contribution": {
                    "source_account_id": "account-hkd",
                    "amount": 1_000,
                    "settled_amount": 19_000,
                    "executed_fx_rate": 19,
                    "fx_fee_amount": 20,
                    "fx_fee_currency": "HKD",
                },
            },
        },
    )

    edited = await service.edit_item(
        doc.group_id,
        doc.items[0].item_id,
        actor="dev-token",
        patch={
            "savings": {
                "funding_mode": "virtual",
                "currency": "JPY",
                "target_amount": 500_000,
                "initial_contribution": {
                    "source_account_id": "account-hkd",
                    "amount": 2_000,
                    "fx_fee_amount": 30,
                    "fx_fee_currency": "USD",
                },
            }
        },
    )
    revision = edited.require_revision(edited.items[0].current_revision_id)
    initial = revision.payload["savings"]["initial_contribution"]
    assert initial["settled_amount"] == 40_000
    assert initial["executed_fx_rate"] == 20
    assert initial["fx_fee_currency"] == "HKD"
    assert fx_calls == [("HKD", "JPY", date(2026, 7, 16))]

    same_currency = await service.edit_item(
        edited.group_id,
        edited.items[0].item_id,
        actor="dev-token",
        patch={
            "savings": {
                "funding_mode": "virtual",
                "currency": "HKD",
                "target_amount": 500_000,
                "initial_contribution": {
                    "source_account_id": "account-hkd",
                    "amount": 2_000,
                    "settled_amount": 40_000,
                    "executed_fx_rate": 20,
                    "fx_fee_amount": 30,
                    "fx_fee_currency": "HKD",
                },
            }
        },
    )
    same_currency_revision = same_currency.require_revision(
        same_currency.items[0].current_revision_id
    )
    same_currency_initial = same_currency_revision.payload["savings"][
        "initial_contribution"
    ]
    assert "settled_amount" not in same_currency_initial
    assert "executed_fx_rate" not in same_currency_initial
    assert fx_calls == [("HKD", "JPY", date(2026, 7, 16))]


@pytest.mark.asyncio
async def test_subscription_search_matches_source_url_case_insensitively(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class FakeSubscriptionRepository:
        async def list(self, *, active_only: bool = True) -> list[dict[str, object]]:
            assert active_only is True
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
        FakeSubscriptionRepository,
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    result = await handlers["subscription_search"](
        {"query": "netflix.COM"},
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
        async def list(self, *, active_only: bool = True) -> list[dict[str, object]]:
            assert active_only is True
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
        FakeSubscriptionRepository,
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    result = await handlers["subscription_search"](
        {"query": "netflx.com/acount"},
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
        async def list(self, *, active_only: bool = True) -> list[dict[str, object]]:
            assert active_only is True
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
        FakeSubscriptionRepository,
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    result = await handlers["subscription_search"](
        {"query": "netflx premum"},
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
        async def list(self, *, active_only: bool = True) -> list[dict[str, object]]:
            assert active_only is True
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
        FakeSubscriptionRepository,
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    result = await handlers["subscription_search"](
        {"query": query},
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
        async def get_all_accounts(self) -> list[dict[str, object]]:
            return []

        async def get_categories(self) -> list[dict[str, object]]:
            return []

    monkeypatch.setattr(
        ledger_tools, "LedgerSubscriptionRepository", FakeSubscriptionRepo
    )
    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionRepository", FakeTransactionRepo
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    with pytest.raises(ValueError, match="category_id cannot be empty"):
        await handlers["propose_subscription_change"](
            {
                "changes": [
                    {
                        "action": "update",
                        "subscription_id": "sub_1",
                        "patch": {"category_id": None},
                    }
                ]
            },
            session_id="sess-1",
            actor="dev-token",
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
        async def list(self, *, active_only: bool = True) -> list[dict[str, object]]:
            assert active_only is True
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
        FakeSubscriptionRepository,
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    result = await handlers["subscription_search"](
        {"query": query},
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
        async def list(self, *, active_only: bool = True) -> list[dict[str, object]]:
            assert active_only is True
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
        FakeSubscriptionRepository,
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    result = await handlers["subscription_search"](
        {"query": "openai plus"},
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
        async def list(self, *, active_only: bool = True) -> list[dict[str, object]]:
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
        FakeSubscriptionRepository,
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    result = await handlers["subscription_search"](
        {"query": "paused.example", "active_only": False},
        session_id="sess-1",
        actor="dev-token",
    )

    assert calls == [False]
    assert result["count"] == 1
    assert result["subscriptions"][0]["id"] == "sub_paused"
    assert result["subscriptions"][0]["active"] is False


@pytest.mark.asyncio
async def test_subscription_search_default_excludes_paused_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    calls: list[bool] = []

    class FakeSubscriptionRepository:
        async def list(self, *, active_only: bool = True) -> list[dict[str, object]]:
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
        FakeSubscriptionRepository,
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(
        ProposalService(store=InMemoryProposalStore(), executors={})
    )

    result = await handlers["subscription_search"](
        {"query": ""},
        session_id="sess-1",
        actor="dev-token",
    )

    assert calls == [True]
    assert result["count"] == 1
    assert [row["id"] for row in result["subscriptions"]] == ["sub_active"]


@pytest.mark.asyncio
async def test_propose_subscription_change_create_payload_uses_billing_anchor_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    async def _noop(*_args, **_kwargs) -> None:
        return None

    class FakeTransactionRepo:
        async def get_all_accounts(self) -> list[dict[str, object]]:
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
        ledger_tools, "LedgerTransactionRepository", FakeTransactionRepo
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_subscription_change"](
        {
            "changes": [
                {
                    "action": "create",
                    "name": "Netflix",
                    "amount": 18,
                    "currency": "HKD",
                    "frequency": "monthly",
                    "billing_anchor_date": "2026-05-03",
                    "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                    "category_id": "11111111-2222-3333-4444-555555555555",
                    "tags": [],
                    "auto_post": False,
                    "active": True,
                }
            ]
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
async def test_propose_subscription_change_create_resolves_name_references(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Account/category names are resolved to UUIDs before validation.

    Regression: passing a name (instead of a UUID) previously reached
    ``_coerce_uuid`` and raised ``badly formed hexadecimal UUID string``,
    causing the strategist to retry the tool in a loop.
    """

    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    account_uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    category_uuid = "11111111-2222-3333-4444-555555555555"

    class FakeTransactionRepo:
        async def get_all_accounts(self) -> list[dict[str, object]]:
            return [{"id": account_uuid, "name": "信用卡"}]

        async def get_categories(self) -> list[dict[str, object]]:
            return [
                {
                    "id": category_uuid,
                    "name": "Software",
                    "full_path": "Software",
                    "type": "expense",
                }
            ]

    async def _assert_account_exists(account_id: str) -> None:
        if account_id != account_uuid:
            raise ValueError("Account not found")

    async def _assert_category_exists(
        category_id: str,
        *,
        expected_type: str | None = None,
    ) -> None:
        assert expected_type == "expense"
        if category_id != category_uuid:
            raise ValueError("Category not found")

    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionRepository", FakeTransactionRepo
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _assert_account_exists)
    monkeypatch.setattr(
        ledger_tools, "_assert_category_exists", _assert_category_exists
    )
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_subscription_change"](
        {
            "changes": [
                {
                    "action": "create",
                    "name": "XGPU",
                    "amount": 76.77,
                    "currency": "HKD",
                    "frequency": "monthly",
                    "billing_anchor_date": "2026-05-29",
                    "account_id": "信用卡",
                    "category_id": "Software",
                    "tags": [],
                    "auto_post": False,
                    "active": True,
                }
            ]
        },
        session_id="sess-1",
        actor="dev-token",
    )

    payload = result["proposal_group"]["items"][0]["current_revision"]["payload"]
    assert payload["account_id"] == account_uuid
    assert payload["category_id"] == category_uuid


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source_url", "expected_payload", "expected_details"),
    [
        ({"href": "https://www.netflix.com"}, None, None),
        ("   ", None, None),
        (
            "  https://www.netflix.com  ",
            "https://www.netflix.com",
            "https://www.netflix.com",
        ),
    ],
)
async def test_propose_subscription_change_create_validates_source_url_before_persist(
    monkeypatch: pytest.MonkeyPatch,
    source_url: object,
    expected_payload: str | None,
    expected_details: str | None,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class RecordingProposalStore(InMemoryProposalStore):
        def __init__(self) -> None:
            super().__init__()
            self.saved_group_count = 0

        async def save_group(self, document: dict[str, object]) -> None:
            self.saved_group_count += 1
            await super().save_group(document)

    class FakeTransactionRepo:
        async def get_all_accounts(self) -> list[dict[str, object]]:
            return [{"id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "name": "信用卡"}]

        async def get_categories(self) -> list[dict[str, object]]:
            return [
                {
                    "id": "11111111-2222-3333-4444-555555555555",
                    "name": "Software",
                    "full_path": "Software",
                    "type": "expense",
                }
            ]

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionRepository", FakeTransactionRepo
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    store = RecordingProposalStore()
    proposal_service = ProposalService(store=store, executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)
    arguments = {
        "changes": [
            {
                "action": "create",
                "name": "Netflix",
                "source_url": source_url,
                "amount": 18,
                "currency": "HKD",
                "frequency": "monthly",
                "billing_anchor_date": "2026-05-03",
                "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                "category_id": "11111111-2222-3333-4444-555555555555",
                "tags": [],
                "auto_post": False,
                "active": True,
            }
        ]
    }

    if isinstance(source_url, dict):
        with pytest.raises(ValueError, match="source_url must be a string or null"):
            await handlers["propose_subscription_change"](
                arguments,
                session_id="sess-1",
                actor="dev-token",
            )
        assert store.saved_group_count == 0
        return

    result = await handlers["propose_subscription_change"](
        arguments,
        session_id="sess-1",
        actor="dev-token",
    )

    revision = result["proposal_group"]["items"][0]["current_revision"]
    assert revision["payload"]["source_url"] == expected_payload
    assert revision["details"]["source_url"] == expected_details


@pytest.mark.asyncio
async def test_propose_subscription_change_create_rejects_long_source_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class RecordingProposalStore(InMemoryProposalStore):
        def __init__(self) -> None:
            super().__init__()
            self.saved_group_count = 0

        async def save_group(self, document: dict[str, object]) -> None:
            self.saved_group_count += 1
            await super().save_group(document)

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    store = RecordingProposalStore()
    proposal_service = ProposalService(store=store, executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    with pytest.raises(ValueError, match="source_url must be at most 2000 characters"):
        await handlers["propose_subscription_change"](
            {
                "changes": [
                    {
                        "action": "create",
                        "name": "Netflix",
                        "source_url": "https://example.com/" + ("a" * 2000),
                        "amount": 18,
                        "currency": "HKD",
                        "frequency": "monthly",
                        "billing_anchor_date": "2026-05-03",
                        "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                        "category_id": "11111111-2222-3333-4444-555555555555",
                        "tags": [],
                        "auto_post": False,
                        "active": True,
                    }
                ]
            },
            session_id="sess-1",
            actor="dev-token",
        )

    assert store.saved_group_count == 0


@pytest.mark.asyncio
async def test_create_subscription_revision_rebuild_preserves_source_url_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class FakeTransactionRepo:
        async def get_all_accounts(self) -> list[dict[str, object]]:
            return [{"id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "name": "信用卡"}]

        async def get_categories(self) -> list[dict[str, object]]:
            return [
                {
                    "id": "11111111-2222-3333-4444-555555555555",
                    "name": "Software",
                    "full_path": "Software",
                    "type": "expense",
                }
            ]

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionRepository", FakeTransactionRepo
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    proposal_service = ProposalService(
        store=InMemoryProposalStore(),
        executors={},
        revision_builders={
            "create_subscription": ledger_tools._subscription_revision_content,
        },
        payload_normalizers={
            "create_subscription": ledger_tools._normalize_subscription_payload,
        },
        editable_fields=ledger_tools.PROPOSAL_EDITABLE_FIELDS,
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_subscription_change"](
        {
            "changes": [
                {
                    "action": "create",
                    "name": "Netflix",
                    "source_url": None,
                    "amount": 18,
                    "currency": "HKD",
                    "frequency": "monthly",
                    "billing_anchor_date": "2026-05-03",
                    "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                    "category_id": "11111111-2222-3333-4444-555555555555",
                    "tags": [],
                    "auto_post": False,
                    "active": True,
                }
            ]
        },
        session_id="sess-1",
        actor="dev-token",
    )
    group = result["proposal_group"]
    item = group["items"][0]

    edited = await proposal_service.edit_item(
        group["group_id"],
        item["item_id"],
        actor="dev-token",
        patch={
            "name": "Netflix Premium",
            "source_url": "  https://www.netflix.com/premium  ",
        },
        expected_version=group["version"],
    )
    current_item = edited.items[0]
    current_revision = edited.require_revision(current_item.current_revision_id)

    assert current_revision.payload["source_url"] == "https://www.netflix.com/premium"
    assert current_revision.details["name"] == "Netflix Premium"
    assert current_revision.details["source_url"] == "https://www.netflix.com/premium"


@pytest.mark.asyncio
async def test_update_subscription_edit_keeps_payload_patch_nested(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    proposal_service = ledger_tools.create_default_proposal_service()
    doc = await proposal_service.create_group(
        session_id="sess-1",
        actor="dev-token",
        kind="subscription_change",
        title="Subscription changes",
        summary="Review",
        entries=[
            {
                "action_type": "update_subscription",
                "payload": {
                    "subscription_id": "sub_123",
                    "patch": {
                        "amount": 18,
                        "billing_anchor_date": "2026-05-03",
                    },
                },
                "impact_snapshot": {},
                "summary": "Update subscription sub_123",
                "details": {
                    "subscription_id": "sub_123",
                    "current_subscription": {
                        "id": "sub_123",
                        "name": "Netflix",
                        "amount": 12,
                        "currency": "HKD",
                    },
                    "before": {
                        "amount": 12,
                        "billing_anchor_date": "2026-04-03",
                    },
                    "after": {
                        "amount": 18,
                        "billing_anchor_date": "2026-05-03",
                    },
                },
            }
        ],
    )

    edited = await proposal_service.edit_item(
        doc.group_id,
        doc.items[0].item_id,
        actor="dev-token",
        patch={
            "patch": {
                "amount": 25,
                "billing_anchor_date": "2026-06-03",
            }
        },
        expected_version=doc.version,
    )

    current_item = edited.items[0]
    current_revision = edited.require_revision(current_item.current_revision_id)

    assert current_revision.payload == {
        "subscription_id": "sub_123",
        "patch": {
            "amount": 25.0,
            "billing_anchor_date": "2026-06-03",
        },
    }
    assert "amount" not in current_revision.payload
    assert current_revision.details["before"] == {
        "amount": 12,
        "billing_anchor_date": "2026-04-03",
    }
    assert current_revision.details["after"] == {
        "amount": 25.0,
        "billing_anchor_date": "2026-06-03",
    }


@pytest.mark.asyncio
async def test_update_subscription_edit_preserves_untouched_nested_patch_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")
    proposal_service = ledger_tools.create_default_proposal_service()
    doc = await proposal_service.create_group(
        session_id="sess-1",
        actor="dev-token",
        kind="subscription_change",
        title="Subscription changes",
        summary="Review",
        entries=[
            {
                "action_type": "update_subscription",
                "payload": {
                    "subscription_id": "sub_123",
                    "patch": {
                        "amount": 18,
                        "billing_anchor_date": "2026-05-03",
                    },
                },
                "impact_snapshot": {},
                "summary": "Update subscription sub_123",
                "details": {
                    "subscription_id": "sub_123",
                    "current_subscription": {
                        "id": "sub_123",
                        "name": "Netflix",
                        "amount": 12,
                        "currency": "HKD",
                    },
                    "before": {
                        "amount": 12,
                        "billing_anchor_date": "2026-04-03",
                    },
                    "after": {
                        "amount": 18,
                        "billing_anchor_date": "2026-05-03",
                    },
                },
            }
        ],
    )

    edited = await proposal_service.edit_item(
        doc.group_id,
        doc.items[0].item_id,
        actor="dev-token",
        patch={"patch": {"amount": 25}},
        expected_version=doc.version,
    )

    current_item = edited.items[0]
    current_revision = edited.require_revision(current_item.current_revision_id)

    assert current_revision.payload == {
        "subscription_id": "sub_123",
        "patch": {
            "amount": 25.0,
            "billing_anchor_date": "2026-05-03",
        },
    }
    assert current_revision.details["after"] == {
        "amount": 25.0,
        "billing_anchor_date": "2026-05-03",
    }


@pytest.mark.asyncio
async def test_propose_subscription_change_create_rejects_missing_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    with pytest.raises(ValueError, match="name is required"):
        await handlers["propose_subscription_change"](
            {
                "changes": [
                    {
                        "action": "create",
                        "amount": 18,
                        "currency": "HKD",
                        "frequency": "monthly",
                        "billing_anchor_date": "2026-05-03",
                        "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                    }
                ]
            },
            session_id="sess-1",
            actor="dev-token",
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("missing_field", "expected_error"),
    [
        ("frequency", "frequency is required"),
        ("amount", "amount must be positive"),
        ("billing_anchor_date", "billing_anchor_date is required"),
        ("account_id", "account_id is required"),
        ("category_id", "category_id is required"),
        ("tags", "tags is required"),
        ("auto_post", "auto_post is required"),
        ("active", "active is required"),
    ],
)
async def test_propose_subscription_change_create_rejects_missing_required_fields(
    monkeypatch: pytest.MonkeyPatch,
    missing_field: str,
    expected_error: str,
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
    change = {
        "action": "create",
        "name": "Netflix",
        "amount": 18,
        "currency": "HKD",
        "frequency": "monthly",
        "billing_anchor_date": "2026-05-03",
        "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        "category_id": "11111111-2222-3333-4444-555555555555",
        "tags": [],
        "auto_post": False,
        "active": True,
    }
    del change[missing_field]

    with pytest.raises(ValueError, match=expected_error):
        await handlers["propose_subscription_change"](
            {"changes": [change]},
            session_id="sess-1",
            actor="dev-token",
        )


@pytest.mark.asyncio
async def test_propose_subscription_change_create_defaults_currency_from_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    async def _noop(*_args, **_kwargs) -> None:
        return None

    class FakeTransactionRepo:
        async def get_all_accounts(self) -> list[dict[str, object]]:
            return [
                {
                    "id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                    "name": "Payment card",
                    "currency_code": "JPY",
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
        ledger_tools, "LedgerTransactionRepository", FakeTransactionRepo
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_subscription_change"](
        {
            "changes": [
                {
                    "action": "create",
                    "name": "Netflix",
                    "amount": 18,
                    "frequency": "monthly",
                    "billing_anchor_date": "2026-05-03",
                    "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                    "category_id": "11111111-2222-3333-4444-555555555555",
                    "tags": [],
                    "auto_post": False,
                    "active": True,
                }
            ]
        },
        session_id="sess-1",
        actor="dev-token",
    )

    payload = result["proposal_group"]["items"][0]["current_revision"]["payload"]
    assert payload["currency"] == "JPY"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("change", "expected_error"),
    [
        ({"action": "update", "patch": {"amount": 20}}, "subscription_id is required"),
        (
            {
                "action": "update",
                "subscription_id": "sub_123",
            },
            "patch is required",
        ),
        ({"action": "pause"}, "subscription_id is required"),
        ({"action": "resume"}, "subscription_id is required"),
        ({"action": "delete"}, "subscription_id is required"),
    ],
)
async def test_propose_subscription_change_actions_require_identity_and_patch(
    change: dict[str, object],
    expected_error: str,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    with pytest.raises(ValueError, match=expected_error):
        await handlers["propose_subscription_change"](
            {"changes": [change]},
            session_id="sess-1",
            actor="dev-token",
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["pause", "resume", "update", "delete"])
async def test_propose_subscription_change_rejects_non_uuid_subscription_id(
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    """A subscription NAME passed as subscription_id must fail fast with an
    actionable message — not the cryptic ``badly formed hexadecimal UUID
    string`` coercion error — and before any repository lookup runs (so the
    guard works without a database)."""

    import uuid as _uuid

    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    get_by_id_calls: list[str] = []

    class FakeSubscriptionRepo:
        async def get_by_id(self, subscription_id: str) -> dict[str, object] | None:
            get_by_id_calls.append(subscription_id)
            # Mirror the real repository, which coerces the id to a UUID before
            # any row lookup — this is the origin of the cryptic ValueError.
            _uuid.UUID(str(subscription_id))
            return {"id": subscription_id, "name": "App", "active": True}

    class FakeTransactionRepo:
        async def get_all_accounts(self) -> list[dict[str, object]]:
            return []

        async def get_categories(self) -> list[dict[str, object]]:
            return []

    monkeypatch.setattr(
        ledger_tools, "LedgerSubscriptionRepository", FakeSubscriptionRepo
    )
    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionRepository", FakeTransactionRepo
    )

    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    change: dict[str, object] = {"action": action, "subscription_id": "Netflix"}
    if action == "update":
        change["patch"] = {"amount": 20}

    with pytest.raises(
        ValueError,
        match=r"subscription_id must be a subscription UUID from subscription_search",
    ) as excinfo:
        await handlers["propose_subscription_change"](
            {"changes": [change]},
            session_id="sess-1",
            actor="dev-token",
        )

    # The guard must fire before any repository call and must NOT surface the
    # cryptic hexadecimal coercion error.
    assert "badly formed hexadecimal UUID string" not in str(excinfo.value)
    assert get_by_id_calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("patch", "expected_error"),
    [
        ({}, "patch must be non-empty"),
        ({"notes": "legacy field"}, "Unsupported update fields"),
        ({"frequency": "daily"}, "frequency must be one of"),
        ({"active": False}, "active changes must use pause/resume"),
        ({"billing_anchor_date": None}, "billing_anchor_date is required"),
        ({"name": None}, "name is required"),
        ({"currency": None}, "currency is required"),
        (
            {"source_url": {"href": "https://example.com"}},
            "source_url must be a string or null",
        ),
        (
            {"source_url": "https://example.com/" + ("a" * 2000)},
            "source_url must be at most 2000 characters",
        ),
    ],
)
async def test_propose_subscription_change_update_rejects_invalid_patch_before_persist(
    monkeypatch: pytest.MonkeyPatch,
    patch: dict[str, object],
    expected_error: str,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class RecordingProposalStore(InMemoryProposalStore):
        def __init__(self) -> None:
            super().__init__()
            self.saved_group_count = 0

        async def save_group(self, document: dict[str, object]) -> None:
            self.saved_group_count += 1
            await super().save_group(document)

    class FakeSubscriptionRepo:
        async def get_by_id(self, subscription_id: str) -> dict[str, object] | None:
            return {
                "id": subscription_id,
                "name": "Old App",
                "amount": "99.00",
                "currency": "HKD",
                "frequency": "monthly",
                "active": True,
            }

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        FakeSubscriptionRepo,
    )
    store = RecordingProposalStore()
    proposal_service = ProposalService(store=store, executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    with pytest.raises(ValueError, match=expected_error):
        await handlers["propose_subscription_change"](
            {
                "changes": [
                    {
                        "action": "update",
                        "subscription_id": "sub_update",
                        "patch": patch,
                    }
                ]
            },
            session_id="sess-1",
            actor="dev-token",
        )

    assert store.saved_group_count == 0


@pytest.mark.asyncio
async def test_propose_subscription_change_update_rejects_active_patch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`update` must not toggle `active`; pause/resume own that transition."""

    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class RecordingProposalStore(InMemoryProposalStore):
        def __init__(self) -> None:
            super().__init__()
            self.saved_group_count = 0

        async def save_group(self, document: dict[str, object]) -> None:
            self.saved_group_count += 1
            await super().save_group(document)

    class FakeSubscriptionRepo:
        async def get_by_id(self, subscription_id: str) -> dict[str, object] | None:
            return {
                "id": subscription_id,
                "name": "Old App",
                "amount": "99.00",
                "currency": "HKD",
                "frequency": "monthly",
                "active": True,
            }

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        FakeSubscriptionRepo,
    )
    store = RecordingProposalStore()
    proposal_service = ProposalService(store=store, executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    with pytest.raises(ValueError, match="active changes must use pause/resume"):
        await handlers["propose_subscription_change"](
            {
                "changes": [
                    {
                        "action": "update",
                        "subscription_id": "sub_update",
                        "patch": {"active": False},
                    }
                ]
            },
            session_id="sess-1",
            actor="dev-token",
        )

    assert store.saved_group_count == 0


@pytest.mark.asyncio
async def test_propose_subscription_change_create_still_accepts_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`active` remains a valid CREATE field even though UPDATE rejects it."""

    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    account_uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    category_uuid = "11111111-2222-3333-4444-555555555555"

    class FakeTransactionRepo:
        async def get_all_accounts(self) -> list[dict[str, object]]:
            return [{"id": account_uuid, "name": "信用卡"}]

        async def get_categories(self) -> list[dict[str, object]]:
            return [
                {
                    "id": category_uuid,
                    "name": "Software",
                    "full_path": "Software",
                    "type": "expense",
                }
            ]

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionRepository", FakeTransactionRepo
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_subscription_change"](
        {
            "changes": [
                {
                    "action": "create",
                    "name": "Netflix",
                    "amount": 18,
                    "currency": "HKD",
                    "frequency": "monthly",
                    "billing_anchor_date": "2026-05-03",
                    "account_id": account_uuid,
                    "category_id": category_uuid,
                    "tags": [],
                    "auto_post": False,
                    "active": True,
                }
            ]
        },
        session_id="sess-1",
        actor="dev-token",
    )

    payload = result["proposal_group"]["items"][0]["current_revision"]["payload"]
    assert payload["active"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("patch", "expected_error"),
    [
        ({"account_id": "bad_account"}, "Account not found"),
        ({"category_id": "bad_category"}, "Category not found"),
    ],
)
async def test_propose_subscription_change_update_rejects_bad_refs_before_persist(
    monkeypatch: pytest.MonkeyPatch,
    patch: dict[str, object],
    expected_error: str,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class RecordingProposalStore(InMemoryProposalStore):
        def __init__(self) -> None:
            super().__init__()
            self.saved_group_count = 0

        async def save_group(self, document: dict[str, object]) -> None:
            self.saved_group_count += 1
            await super().save_group(document)

    class FakeSubscriptionRepo:
        async def get_by_id(self, subscription_id: str) -> dict[str, object] | None:
            return {
                "id": subscription_id,
                "name": "Old App",
                "amount": "99.00",
                "currency": "HKD",
                "frequency": "monthly",
                "active": True,
            }

    class FakeTransactionRepo:
        async def get_all_accounts(self) -> list[dict[str, object]]:
            return []

        async def get_categories(self) -> list[dict[str, object]]:
            return []

    async def _assert_account_exists(account_id: str) -> None:
        if account_id == "bad_account":
            raise ValueError("Account not found")

    async def _assert_category_exists(
        category_id: str,
        *,
        expected_type: str | None = None,
    ) -> None:
        assert expected_type == "expense"
        if category_id == "bad_category":
            raise ValueError("Category not found")

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        FakeSubscriptionRepo,
    )
    monkeypatch.setattr(
        ledger_tools,
        "LedgerTransactionRepository",
        FakeTransactionRepo,
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _assert_account_exists)
    monkeypatch.setattr(
        ledger_tools,
        "_assert_category_exists",
        _assert_category_exists,
    )
    store = RecordingProposalStore()
    proposal_service = ProposalService(store=store, executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    with pytest.raises(ValueError, match=expected_error):
        await handlers["propose_subscription_change"](
            {
                "changes": [
                    {
                        "action": "update",
                        "subscription_id": "sub_update",
                        "patch": patch,
                    }
                ]
            },
            session_id="sess-1",
            actor="dev-token",
        )

    assert store.saved_group_count == 0


@pytest.mark.asyncio
async def test_propose_subscription_change_update_details_use_normalized_patch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    class JsonSerializingProposalStore(InMemoryProposalStore):
        async def save_group(self, document: dict[str, object]) -> None:
            revisions = document.get("revisions")
            assert isinstance(revisions, dict)
            for revision in revisions.values():
                assert isinstance(revision, dict)
                json.dumps(
                    {
                        "payload": revision.get("payload"),
                        "details": revision.get("details"),
                    }
                )
            await super().save_group(document)

    class FakeSubscriptionRepo:
        async def get_by_id(self, subscription_id: str) -> dict[str, object] | None:
            return {
                "id": subscription_id,
                "name": "Old App",
                "amount": Decimal("99.00"),
                "currency": "HKD",
                "frequency": "monthly",
                "billing_anchor_date": date(2026, 5, 3),
                "next_due_date": date(2026, 7, 3),
                "active": True,
            }

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        FakeSubscriptionRepo,
    )
    proposal_service = ProposalService(
        store=JsonSerializingProposalStore(),
        executors={},
    )
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_subscription_change"](
        {
            "changes": [
                {
                    "action": "update",
                    "subscription_id": "11111111-1111-4111-8111-111111111111",
                    "patch": {
                        "amount": "109.00",
                        "currency": "usd",
                        "billing_anchor_date": "2026-06-01",
                        "source_url": "   ",
                    },
                }
            ]
        },
        session_id="sess-1",
        actor="dev-token",
    )

    revision = result["proposal_group"]["items"][0]["current_revision"]
    assert revision["payload"]["patch"] == {
        "amount": 109.0,
        "currency": "USD",
        "billing_anchor_date": "2026-06-01",
        "source_url": None,
    }
    assert revision["details"]["after"] == revision["payload"]["patch"]
    assert revision["details"]["current_subscription"]["source_url"] is None
    assert revision["details"]["current_subscription"]["next_due_date"] == "2026-07-03"
    assert revision["details"]["before"]["source_url"] is None
    assert revision["details"]["after"]["source_url"] is None
    assert type(revision["payload"]["patch"]["amount"]) is float
    assert revision["payload"]["patch"]["amount"] == 109.0
    assert type(revision["payload"]["patch"]["billing_anchor_date"]) is str
    assert revision["payload"]["patch"]["billing_anchor_date"] == "2026-06-01"
    assert not isinstance(revision["payload"]["patch"]["amount"], Decimal)
    assert not isinstance(revision["payload"]["patch"]["billing_anchor_date"], date)


@pytest.mark.asyncio
async def test_propose_subscription_change_batch_details_include_diff_and_guardrail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    rows = {
        "11111111-1111-4111-8111-111111111111": {
            "id": "11111111-1111-4111-8111-111111111111",
            "name": "Old App",
            "amount": "99.00",
            "currency": "HKD",
            "frequency": "monthly",
            "billing_anchor_date": "2026-05-03",
            "account_id": "account_1",
            "category_id": "category_1",
            "tags": ["legacy"],
            "auto_post": True,
            "active": True,
        },
        "22222222-2222-4222-8222-222222222222": {
            "id": "22222222-2222-4222-8222-222222222222",
            "name": "Gym",
            "amount": "500.00",
            "currency": "HKD",
            "frequency": "monthly",
            "active": True,
        },
        "33333333-3333-4333-8333-333333333333": {
            "id": "33333333-3333-4333-8333-333333333333",
            "name": "Music",
            "amount": "88.00",
            "currency": "HKD",
            "frequency": "monthly",
            "active": False,
        },
        "44444444-4444-4444-8444-444444444444": {
            "id": "44444444-4444-4444-8444-444444444444",
            "name": "Archive Plan",
            "amount": "42.00",
            "currency": "HKD",
            "frequency": "monthly",
            "billing_anchor_date": "2026-04-01",
            "account_id": "account_2",
            "category_id": "category_2",
            "tags": ["old"],
            "auto_post": False,
            "active": True,
        },
    }

    class FakeSubscriptionRepo:
        async def get_by_id(self, subscription_id: str) -> dict[str, object] | None:
            return rows.get(subscription_id)

    class FakeTransactionRepo:
        async def get_all_accounts(self) -> list[dict[str, object]]:
            return [
                {"id": "account_1", "name": "汇丰One"},
                {"id": "account_2", "name": "信用卡"},
            ]

        async def get_categories(self) -> list[dict[str, object]]:
            return [
                {"id": "category_1", "name": "App", "full_path": "订阅 / App"},
                {"id": "category_2", "name": "Archive", "full_path": "归档"},
            ]

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        FakeSubscriptionRepo,
    )
    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionRepository", FakeTransactionRepo
    )
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_subscription_change"](
        {
            "changes": [
                {
                    "action": "update",
                    "subscription_id": "11111111-1111-4111-8111-111111111111",
                    "patch": {"amount": "109.00", "tags": ["legacy", "work"]},
                },
                {
                    "action": "pause",
                    "subscription_id": "22222222-2222-4222-8222-222222222222",
                },
                {
                    "action": "resume",
                    "subscription_id": "33333333-3333-4333-8333-333333333333",
                },
                {
                    "action": "delete",
                    "subscription_id": "44444444-4444-4444-8444-444444444444",
                },
            ]
        },
        session_id="sess-1",
        actor="dev-token",
    )

    group = result["proposal_group"]
    items = group["items"]

    assert group["kind"] == "subscription_change"
    assert [item["action_type"] for item in items] == [
        "update_subscription",
        "pause_subscription",
        "resume_subscription",
        "delete_subscription",
    ]

    update_details = items[0]["current_revision"]["details"]
    assert update_details["current_subscription"]["name"] == "Old App"
    assert update_details["current_subscription"]["amount"] == "99.00"
    assert update_details["before"] == {
        "amount": "99.00",
        "tags": ["legacy"],
    }
    assert update_details["after"]["amount"] == 109.0
    assert type(update_details["after"]["amount"]) is float
    assert not isinstance(update_details["after"]["amount"], Decimal)
    assert update_details["after"]["tags"] == ["legacy", "work"]

    pause_details = items[1]["current_revision"]["details"]
    assert pause_details["current_subscription"]["name"] == "Gym"
    assert pause_details["before"] == {"active": True}
    assert pause_details["after"] == {"active": False}

    resume_details = items[2]["current_revision"]["details"]
    assert resume_details["current_subscription"]["name"] == "Music"
    assert resume_details["before"] == {"active": False}
    assert resume_details["after"] == {"active": True}

    delete_details = items[3]["current_revision"]["details"]
    assert delete_details["current_subscription"]["name"] == "Archive Plan"
    assert delete_details["current_subscription"]["billing_anchor_date"] == "2026-04-01"
    assert delete_details["before"] == delete_details["current_subscription"]
    assert delete_details["after"] == {"deleted": True}
    assert "historical transactions" in delete_details["guardrail"]
    assert "journal entries" in delete_details["guardrail"]


@pytest.mark.asyncio
async def test_subscription_proposal_executor_passes_billing_anchor_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    calls: list[dict[str, object]] = []
    icon_calls: list[tuple[str, str | None]] = []

    class FakeSubscriptionRepo:
        async def create(self, **kwargs: object) -> dict[str, object]:
            calls.append(dict(kwargs))
            return {"ok": True}

    async def _resolve_icon(
        name: str,
        source_url: str | None = None,
    ) -> SimpleNamespace:
        icon_calls.append((name, source_url))
        return SimpleNamespace(
            icon_source="favicon",
            icon_key="netflix",
            icon_url="https://assets.example/netflix.png",
        )

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        FakeSubscriptionRepo,
    )
    monkeypatch.setattr(
        ledger_tools,
        "resolve_subscription_icon",
        _resolve_icon,
        raising=False,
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
                    "source_url": "https://www.netflix.com",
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
            "source_url": "https://www.netflix.com",
            "icon_source": "favicon",
            "icon_key": "netflix",
            "icon_url": "https://assets.example/netflix.png",
            "category_id": None,
            "account_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            "tags": [],
            "auto_post": False,
            "active": True,
        }
    ]
    assert icon_calls == [("Netflix", "https://www.netflix.com")]


@pytest.mark.asyncio
async def test_subscription_update_executor_submits_patch_and_refreshes_icon(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    updates: list[tuple[str, dict[str, object]]] = []
    icon_calls: list[tuple[str, str | None]] = []

    class FakeSubscriptionRepo:
        async def get_by_id(self, subscription_id: str) -> dict[str, object] | None:
            assert subscription_id == "sub_123"
            return {
                "id": subscription_id,
                "name": "Existing Name",
                "source_url": "https://old.example/app",
                "amount": Decimal("99"),
                "currency": "HKD",
            }

        async def update(
            self,
            subscription_id: str,
            **changes: object,
        ) -> dict[str, object]:
            updates.append((subscription_id, dict(changes)))
            return {"id": subscription_id, **changes}

    async def _resolve_icon(
        name: str,
        source_url: str | None = None,
    ) -> SimpleNamespace:
        icon_calls.append((name, source_url))
        return SimpleNamespace(
            icon_source="app_store",
            icon_key="123456",
            icon_url="https://assets.example/app.png",
        )

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        FakeSubscriptionRepo,
    )
    monkeypatch.setattr(
        ledger_tools,
        "resolve_subscription_icon",
        _resolve_icon,
        raising=False,
    )
    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")

    service = ledger_tools.create_default_proposal_service()
    doc = await service.create_group(
        session_id="sess-1",
        actor="dev-token",
        kind="subscription_change",
        title="Subscription",
        summary="Review",
        entries=[
            {
                "action_type": "update_subscription",
                "payload": {
                    "subscription_id": "sub_123",
                    "patch": {
                        "source_url": "https://apps.apple.com/us/app/example/id123456",
                        "amount": 25,
                    },
                },
                "impact_snapshot": {},
                "summary": "Update subscription sub_123",
                "details": {},
            }
        ],
    )

    await service.approve_all(
        doc.group_id,
        actor="dev-token",
        expected_version=doc.version,
    )

    assert updates == [
        (
            "sub_123",
            {
                "source_url": "https://apps.apple.com/us/app/example/id123456",
                "amount": 25,
                "icon_source": "app_store",
                "icon_key": "123456",
                "icon_url": "https://assets.example/app.png",
            },
        )
    ]
    assert icon_calls == [
        ("Existing Name", "https://apps.apple.com/us/app/example/id123456")
    ]


@pytest.mark.asyncio
async def test_subscription_update_executor_rejects_non_array_tags_before_repo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    updates: list[tuple[str, dict[str, object]]] = []

    class FakeSubscriptionRepo:
        async def update(
            self,
            subscription_id: str,
            **changes: object,
        ) -> dict[str, object]:
            updates.append((subscription_id, dict(changes)))
            return {"id": subscription_id, **changes}

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        FakeSubscriptionRepo,
    )
    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")

    service = ledger_tools.create_default_proposal_service()
    doc = await service.create_group(
        session_id="sess-1",
        actor="dev-token",
        kind="subscription_change",
        title="Subscription",
        summary="Review",
        entries=[
            {
                "action_type": "update_subscription",
                "payload": {
                    "subscription_id": "sub_123",
                    "patch": {"tags": "fixed"},
                },
                "impact_snapshot": {},
                "summary": "Update subscription sub_123",
                "details": {},
            }
        ],
    )

    with pytest.raises(ValueError, match="tags must be an array"):
        await service.approve_all(
            doc.group_id,
            actor="dev-token",
            expected_version=doc.version,
        )

    assert updates == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("patch", "expected_error"),
    [
        ({"amount": -1}, "amount must be positive"),
        ({"amount": None}, "amount must be positive"),
        ({}, "patch must be non-empty"),
        ({"notes": "legacy field"}, "Unsupported update fields"),
    ],
)
async def test_subscription_update_executor_rejects_invalid_patch_before_repo(
    monkeypatch: pytest.MonkeyPatch,
    patch: dict[str, object],
    expected_error: str,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    updates: list[tuple[str, dict[str, object]]] = []

    class FakeSubscriptionRepo:
        async def update(
            self,
            subscription_id: str,
            **changes: object,
        ) -> dict[str, object]:
            updates.append((subscription_id, dict(changes)))
            return {"id": subscription_id, **changes}

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        FakeSubscriptionRepo,
    )
    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")

    service = ledger_tools.create_default_proposal_service()
    doc = await service.create_group(
        session_id="sess-1",
        actor="dev-token",
        kind="subscription_change",
        title="Subscription",
        summary="Review",
        entries=[
            {
                "action_type": "update_subscription",
                "payload": {
                    "subscription_id": "sub_123",
                    "patch": patch,
                },
                "impact_snapshot": {},
                "summary": "Update subscription sub_123",
                "details": {},
            }
        ],
    )

    with pytest.raises(ValueError, match=expected_error):
        await service.approve_all(
            doc.group_id,
            actor="dev-token",
            expected_version=doc.version,
        )

    assert updates == []


@pytest.mark.asyncio
async def test_subscription_status_and_delete_executors_call_repository(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

    updates: list[tuple[str, dict[str, object]]] = []
    deletes: list[str] = []

    class FakeSubscriptionRepo:
        async def update(
            self,
            subscription_id: str,
            **changes: object,
        ) -> dict[str, object]:
            updates.append((subscription_id, dict(changes)))
            return {"id": subscription_id, **changes}

        async def delete(self, subscription_id: str) -> dict[str, object]:
            deletes.append(subscription_id)
            return {"success": True}

    monkeypatch.setattr(
        ledger_tools,
        "LedgerSubscriptionRepository",
        FakeSubscriptionRepo,
    )
    monkeypatch.setattr(ledger_tools.settings, "proposal_store_backend", "memory")

    service = ledger_tools.create_default_proposal_service()
    doc = await service.create_group(
        session_id="sess-1",
        actor="dev-token",
        kind="subscription_change",
        title="Subscription",
        summary="Review",
        entries=[
            {
                "action_type": "pause_subscription",
                "payload": {"subscription_id": "sub_pause"},
                "impact_snapshot": {},
                "summary": "Pause subscription sub_pause",
                "details": {},
            },
            {
                "action_type": "resume_subscription",
                "payload": {"subscription_id": "sub_resume"},
                "impact_snapshot": {},
                "summary": "Resume subscription sub_resume",
                "details": {},
            },
            {
                "action_type": "delete_subscription",
                "payload": {"subscription_id": "sub_delete"},
                "impact_snapshot": {},
                "summary": "Delete subscription sub_delete",
                "details": {},
            },
        ],
    )

    await service.approve_all(
        doc.group_id,
        actor="dev-token",
        expected_version=doc.version,
    )

    assert updates == [
        ("sub_pause", {"active": False}),
        ("sub_resume", {"active": True}),
    ]
    assert deletes == ["sub_delete"]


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
        proposal_service=proposal_service,
    )

    tool_names = {
        tool["name"] for tool in registry.tools if tool.get("type") == "function"
    }
    assert {
        "bookkeeping_suggest_defaults",
        "budget_get_plan",
        "propose_transactions",
        "propose_transaction",
        "subscription_search",
    }.issubset(tool_names)
    assert {
        "propose_budget_plan",
        "propose_subscription_change",
        "propose_installment",
    }.issubset(registry.custom_tool_handlers)
    assert "propose_savings_transfer" not in tool_names
    assert "propose_subscription" not in tool_names
    assert "propose_budget" not in tool_names
    budget_get_plan_tool = next(
        tool for tool in registry.tools if tool.get("name") == "budget_get_plan"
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
    assert "proposal" not in result
    assert result["summary"] == "Create transaction proposal"
    pg = result["proposal_group"]
    assert pg["group_id"].startswith("grp_")
    assert len(pg["items"]) == 1
    assert pg["items"][0].get("legacy_proposal_id") is None
    assert pg["items"][0]["current_revision"]["payload"]["amount"] == 88.2


@pytest.mark.asyncio
async def test_cross_currency_transfer_proposal_requires_actual_received_amount(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tools import create_all_tools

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

    async def _resolve(args):
        return dict(args), accounts, []

    async def _noop(*_args, **_kwargs) -> None:
        return None

    monkeypatch.setattr(ledger_tools, "_resolve_transaction_references", _resolve)
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    proposal_service = ProposalService(
        store=InMemoryProposalStore(),
        executors={"create_transaction": lambda _payload: None},
    )
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        proposal_service=proposal_service,
    )

    tool = next(
        candidate
        for candidate in registry.tools
        if candidate.get("name") == "propose_transaction"
    )
    assert "ask_user_question" in str(tool["description"])
    assert "settled_amount" in tool["parameters"]["properties"]
    assert "settled_currency" in tool["parameters"]["properties"]

    same_currency_result = await registry.custom_tool_handlers["propose_transaction"](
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
        await registry.custom_tool_handlers["propose_transaction"](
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

    result = await registry.custom_tool_handlers["propose_transaction"](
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
async def test_budget_get_plan_reads_effective_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tools import create_all_tools
    from vestry.orchestrator.tools.handlers import budget as budget_handlers

    class FakeBudgetRepo:
        async def get_plan(self, *, month: str, as_of_date=None) -> dict[str, object]:
            assert as_of_date == date(2026, 5, 15)
            assert month == "2026-05"
            return _available_budget_plan_payload(month=month)

    monkeypatch.setattr(budget_handlers, "LedgerBudgetRepository", FakeBudgetRepo)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        proposal_service=proposal_service,
    )

    result = await registry.custom_tool_handlers["budget_get_plan"](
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
    from vestry.orchestrator.tools import create_all_tools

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
                        "variance_amount": 640000.0,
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
                        "variance_amount": 0.0,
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
                        "variance_amount": 1440000.0,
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
                        "variance_amount": 0.0,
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
    monkeypatch.setattr(ledger_tools, "LedgerBudgetRepository", FakeBudgetRepo)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    try:
        registry = create_all_tools(
            quant_agent=SimpleNamespace(),
            proposal_service=proposal_service,
        )

        result = await registry.custom_tool_handlers["propose_budget_plan"](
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
        "variance_amount": 640000.0,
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
        "variance_amount": 1440000.0,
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
    from vestry.orchestrator.tools import create_all_tools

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

    monkeypatch.setattr(ledger_tools, "LedgerBudgetRepository", FakeBudgetRepo)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        proposal_service=proposal_service,
    )

    result = await registry.custom_tool_handlers["propose_budget_plan"](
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
    from vestry.orchestrator.tools import create_all_tools

    class FakeBudgetRepo:
        NO_EFFECTIVE_PLAN_REVISION = "no-effective-budget-plan"

        async def get_plan(self, *, month: str, as_of_date=None) -> dict[str, object]:
            return {
                "availability": "unavailable",
                "source_revision": None,
                "scope_fingerprint": "scope-empty",
                "month": month,
                "source_type": "empty",
            }

    monkeypatch.setattr(ledger_tools, "LedgerBudgetRepository", FakeBudgetRepo)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        proposal_service=proposal_service,
    )

    result = await registry.custom_tool_handlers["propose_budget_plan"](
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
    from vestry.orchestrator.tools import create_all_tools

    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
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
        async def save_plan_if_revision(self, **kwargs: object) -> dict[str, object]:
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
        proposal_service=proposal_service,
    )

    result = await registry.custom_tool_handlers["propose_transactions"](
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
    assert payload["next_due_date"] == "2026-04-15"
    assert payload["tags"] == ["Fixed Expenses"]
    assert payload["exclude_from_budget"] is False
    assert payload["exclude_from_ei"] is False


@pytest.mark.asyncio
async def test_propose_installment_excludes_principal_when_source_transaction_exists(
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
        proposal_service=proposal_service,
    )

    result = await registry.custom_tool_handlers["propose_installment"](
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

    normalized = await ledger_tools._normalize_installment_payload(payload)

    assert normalized["next_due_date"] == "2026-01-31"

    with pytest.raises(ValueError, match="derived from start_date"):
        await ledger_tools._normalize_installment_payload(
            {**payload, "next_due_date": "2026-02-28"}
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
        }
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
async def test_propose_installment_statement_conversion_uses_create_action(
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
        proposal_service=proposal_service,
    )

    result = await registry.custom_tool_handlers["propose_installment"](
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
            "conversion_context": {
                "statement_amount": 3000,
                "statement_period_start": "2026-03-01",
                "statement_period_end": "2026-03-31",
                "statement_note": "March card statement",
            },
            "exclude_from_budget": False,
            "exclude_from_ei": False,
        },
        session_id="sess-1",
        actor="dev-token",
    )

    pg = result["proposal_group"]
    assert pg["kind"] == "create_installment"
    assert pg["items"][0]["action_type"] == "create_installment"
    payload = pg["items"][0]["current_revision"]["payload"]
    assert payload["origin"] == "statement_conversion"
    assert payload["conversion_context"]["statement_note"] == "March card statement"
    assert payload["exclude_from_budget"] is True
    assert payload["exclude_from_ei"] is True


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


@pytest.mark.asyncio
async def test_resolver_does_not_fill_empty_account_and_category_from_habit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.agents.ledger import tools as ledger_tools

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

    resolved, _acc, _cat = await ledger_tools._resolve_transaction_references(
        {
            "type": "expense",
            "amount": 50,
            "description": "coffee shop",
        },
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

        async def get_all_accounts(self) -> list[dict[str, str]]:
            return [{"id": acc_id, "name": "HSBC"}]

        async def get_categories(self) -> list[dict[str, str]]:
            return [{"id": "cat-1", "name": "Dining", "type": "expense"}]

    def _fake_repo() -> FakeRepo:
        return FakeRepo()

    monkeypatch.setattr(ledger_tools, "LedgerTransactionRepository", _fake_repo)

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
        async def get_all_accounts(self) -> list[dict[str, object]]:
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
        ledger_tools, "LedgerTransactionRepository", FakeTransactionRepo
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_subscription_change"](
        {
            "changes": [
                {
                    "action": "create",
                    "name": "XGPU",
                    "amount": 76.77,
                    "currency": "HKD",
                    "frequency": "monthly",
                    "billing_anchor_date": "2026-05-29",
                    "account_id": "信用卡",
                    "category_id": "Software",
                    "tags": [],
                    "auto_post": False,
                    "active": True,
                }
            ]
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
        async def get_by_id(self, subscription_id: str) -> dict[str, object] | None:
            return {
                "id": subscription_id,
                "name": "Netflix",
                "amount": "18.00",
                "currency": "HKD",
                "frequency": "monthly",
                "account_id": old_account,
                "category_id": old_category,
                "active": True,
            }

    class FakeTransactionRepo:
        async def get_all_accounts(self) -> list[dict[str, object]]:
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
        ledger_tools, "LedgerSubscriptionRepository", FakeSubscriptionRepo
    )
    monkeypatch.setattr(
        ledger_tools, "LedgerTransactionRepository", FakeTransactionRepo
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_subscription_change"](
        {
            "changes": [
                {
                    "action": "update",
                    "subscription_id": "55555555-5555-4555-8555-555555555555",
                    "patch": {
                        "account_id": new_account,
                        "category_id": new_category,
                    },
                }
            ]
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
        async def get_all_accounts(self) -> list[dict[str, object]]:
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
        ledger_tools, "LedgerTransactionRepository", FakeTransactionRepo
    )
    monkeypatch.setattr(ledger_tools, "_assert_account_exists", _noop)
    monkeypatch.setattr(ledger_tools, "_assert_category_exists", _noop)
    proposal_service = ProposalService(store=InMemoryProposalStore(), executors={})
    _tools, handlers = ledger_tools.create_ledger_proposal_tools(proposal_service)

    result = await handlers["propose_subscription_change"](
        {
            "changes": [
                {
                    "action": "create",
                    "name": "XGPU",
                    "amount": 76.77,
                    "currency": "HKD",
                    "frequency": "monthly",
                    "billing_anchor_date": "2026-05-29",
                    "account_id": account_uuid,
                    "category_id": category_uuid,
                    "tags": [],
                    "auto_post": False,
                    "active": True,
                }
            ]
        },
        session_id="sess-1",
        actor="dev-token",
    )

    details = result["proposal_group"]["items"][0]["current_revision"]["details"]
    assert details["account_display"] == "信用卡"
    assert details["category_display"] == "订阅 / Software"
    assert details["account_id"] == account_uuid
    assert details["category_id"] == category_uuid
