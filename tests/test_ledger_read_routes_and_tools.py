from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
)
from vestry.agents.guardian import GuardianAgent
from vestry.agents.ledger.evidence import extract_accounts_read_evidence
from vestry.application.services.ledger_transaction_query_contract import (
    make_ledger_transaction_query_scope,
)
from vestry.attribution.anchors import value_anchor
from vestry.attribution.run import AttributionRun
from vestry.attribution.scope import scope_fingerprint, scope_payload_with_fingerprint
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tools.evidence import (
    _attach_evidence,
    _evidence_spec_for_tool,
)
from vestry.orchestrator.tools.handlers import ledger_reads as ledger_read_handlers
from vestry.orchestrator.tools.model_projection import (
    project_card_statement_for_model,
    project_credit_card_payment_options_for_model,
)
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.routers import accounts, ledgers, subscriptions, transactions
from vestry.runtime.loop.execution import _compile_answer_for_delivery


def _runtime_tool_defs(*names: str) -> tuple[ToolDef, ...]:
    return tuple(
        ToolDef(
            name=name,
            input_schema={"type": "object", "properties": {}},
            handler=None,
            evidence=_evidence_spec_for_tool(name),
        )
        for name in names
    )


def _obligation_scope(
    *,
    source_types: list[str] | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "ledger_id": "ledger-test",
        "entity_scope": "ledger:ledger-test",
        "as_of": "2026-06-10",
        "horizon_start": "2026-06-10",
        "horizon_date": "2026-06-17",
        "timezone": "Asia/Hong_Kong",
        "include_overdue": True,
        "source_types": source_types
        or ["card_statement", "installment", "subscription"],
    }
    return {
        **payload,
        "scope_fingerprint": scope_fingerprint(payload),
    }


def _transaction_query_scope() -> dict[str, object]:
    return make_ledger_transaction_query_scope(
        ledger_id="ledger-test",
        as_of=date(2026, 6, 10),
        timezone="Asia/Hong_Kong",
        start_date=None,
        end_date=date(2026, 6, 10),
        transaction_types=[
            "expense",
            "income",
            "investment",
            "transfer",
        ],
        text_query=None,
        text_match="contains",
        account_ids_any=[],
        category_ids_any=[],
        tags_any=[],
        currencies_any=[],
        amount_min=None,
        amount_max=None,
        sort_by="transaction_date",
        sort_direction="desc",
        cursor_offset=0,
        limit=50,
    )


def _subscription_scope() -> dict[str, object]:
    payload = {
        "ledger_id": "ledger-test",
        "entity_scope": "ledger:ledger-test",
        "as_of": "2026-06-10",
        "timezone": "Asia/Hong_Kong",
        "active_only": True,
    }
    return {**payload, "scope_fingerprint": scope_fingerprint(payload)}


def _card_payment_scope(*, account_id: str = "card-1") -> dict[str, object]:
    payload: dict[str, object] = {
        "ledger_id": "ledger-test",
        "entity_scope": f"account:{account_id}",
        "account_id": account_id,
        "as_of": "2026-06-10",
        "timezone": "Asia/Hong_Kong",
        "source_types": ["credit_card_statement", "asset_account"],
    }
    return {**payload, "scope_fingerprint": scope_fingerprint(payload)}


def _merchant_spending_scope() -> dict[str, object]:
    identity = {
        "ledger_id": "ledger-test",
        "entity_scope": "ledger:ledger-test",
        "tool_name": "ledger_merchant_spending_summary",
        "as_of": "2026-06-10",
        "timezone": "Asia/Hong_Kong",
        "start_date": "2026-04-01",
        "end_date": "2026-06-10",
        "transaction_types": ["expense"],
        "account_ids": [],
        "category_ids": [],
        "currencies": ["HKD"],
    }
    query_fingerprint = scope_fingerprint(identity)
    return scope_payload_with_fingerprint(
        {
            **identity,
            "cursor_after_currency": None,
            "cursor_after_rank": None,
            "cursor_after_merchant_key": None,
            "limit": 20,
            "query_fingerprint": query_fingerprint,
        }
    )


def test_accounts_evidence_does_not_republish_statement_forecast() -> None:
    evidence = extract_accounts_read_evidence(
        {
            "accounts": [
                {
                    "id": "account-pulse",
                    "name": "Pulse CNY",
                    "currency_code": "CNY",
                    "current_balance": -930.0,
                    "repayment_summary": {
                        "currency": "CNY",
                        "amount_due": 930.0,
                        "status": "forecast",
                        "source": "profile_forecast",
                        "account_id": "account-pulse",
                        "due_date": "2026-08-02",
                        "amount_kind": "open_cycle_forecast",
                    },
                }
            ]
        }
    )

    labels = [fact.label for fact in evidence if fact.numeric_value is not None]
    assert labels == ["Pulse CNY account balance"]
    assert all("repayment_summary" not in fact.locator for fact in evidence)
    assert evidence[0].metadata["source_record_key"] == "account-pulse"


class _FakeReadService:
    def __init__(self, **_kwargs):
        pass

    async def recent_spending(self, **_kwargs):
        return {
            "items": [],
            "total": 0,
            "limit": 20,
            "currency_totals": [],
            "period": {
                "mode": "this_week",
                "start_date": "2026-06-08",
                "end_date": "2026-06-10",
                "timezone": "Asia/Hong_Kong",
            },
        }

    async def accounts_summary(self):
        return {
            "query_scope": scope_payload_with_fingerprint(
                {
                    "ledger_id": "ledger-test",
                    "entity_scope": "ledger:ledger-test",
                    "as_of": "2026-06-10",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
            "accounts": [],
            "count": 0,
        }

    async def subscriptions_summary(self, **_kwargs):
        return {
            "query_scope": _subscription_scope(),
            "scope_fingerprint": _subscription_scope()["scope_fingerprint"],
            "subscriptions": [],
            "count": 0,
            "active_only": True,
            "as_of": "2026-06-10",
            "duplicate_groups": [],
        }

    async def card_statements(self, **_kwargs):
        return _statement_history_payload()

    async def card_statement_preview(self, **_kwargs):
        return {
            "query_scope": scope_payload_with_fingerprint(
                {
                    "ledger_id": "ledger-test",
                    "entity_scope": "ledger:ledger-test",
                    "as_of": "2026-06-10",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
            "cards": [],
            "count": 0,
        }

    async def credit_card_payment_options(self, **_kwargs):
        scope = _card_payment_scope()
        return {
            "availability": {"state": "available", "reason": None, "issues": []},
            "query_scope": scope,
            "scope_fingerprint": scope["scope_fingerprint"],
            "as_of": "2026-06-10",
            "timezone": "Asia/Hong_Kong",
            "cards": [],
            "card_count": 0,
            "funding_accounts": [],
            "funding_account_count": 0,
        }

    async def upcoming_payments(self, **_kwargs):
        scope = _obligation_scope()
        return {
            "obligations": [],
            "count": 0,
            "horizon_days": 7,
            "include_overdue": True,
            "as_of": "2026-06-10",
            "horizon_date": "2026-06-17",
            "timezone": "Asia/Hong_Kong",
            "source_types": ["card_statement", "installment", "subscription"],
            "scope_fingerprint": scope["scope_fingerprint"],
            "query_scope": scope,
            "source_currency_totals": [],
            "availability": {
                "state": "available",
                "reason": None,
                "issues": [],
            },
        }

    async def payment_occurrences(self, **_kwargs):
        return {
            "items": [
                {
                    "source_type": "subscription",
                    "source_id": "sub-1",
                    "occurrence_date": "2026-06-12",
                    "status": "due",
                    "name": "iCloud",
                    "amount": 28.0,
                    "currency": "HKD",
                    "account_id": "card-1",
                    "category_id": None,
                    "tags": [],
                    "payment_number": None,
                    "installments_total": None,
                    "transaction_id": None,
                }
            ],
            "count": 1,
            "start_date": "2026-06-10",
            "end_date": "2026-07-10",
            "as_of": "2026-06-10",
        }


def _app(*, override_current_user: bool = True) -> FastAPI:
    app = FastAPI()
    if override_current_user:
        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            id="test-user",  # type: ignore[arg-type]
            username="test-user",
            display_name=None,
            avatar_url=None,
            is_admin=False,
        )
    app.include_router(transactions.router, prefix="/transactions")
    app.include_router(accounts.router, prefix="/accounts")
    app.include_router(subscriptions.router, prefix="/subscriptions")
    app.include_router(ledgers.router, prefix="/ledgers")
    return app


def test_ledger_routes_expose_singleton_read_update_contract_only() -> None:
    paths = _app().openapi()["paths"]

    assert set(paths["/ledgers"]) == {"get"}
    assert set(paths["/ledgers/{ledger_id}"]) == {"get", "patch"}


def test_account_read_endpoints_require_authentication(monkeypatch) -> None:
    monkeypatch.setattr(
        accounts, "LedgerReadService", lambda **_kwargs: _FakeReadService()
    )
    client = TestClient(_app(override_current_user=False))

    assert client.get("/accounts/read-summary").status_code == 401
    assert client.get("/accounts/credit-cards/statement-preview").status_code == 401
    assert (
        client.get(
            "/accounts/credit-cards/payment-options?as_of=2026-06-10"
        ).status_code
        == 401
    )


def test_account_read_endpoints_construct_actor_scoped_read_service(
    monkeypatch,
) -> None:
    captured_owner_user_ids: list[str | None] = []

    class _CapturingReadService(_FakeReadService):
        def __init__(self, *, account_repo=None, **_kwargs):
            captured_owner_user_ids.append(
                getattr(account_repo, "_owner_user_id", None)
            )

    monkeypatch.setattr(
        accounts, "LedgerReadService", lambda **kwargs: _CapturingReadService(**kwargs)
    )
    client = TestClient(_app())
    headers = {"Authorization": "Bearer dev-token"}

    assert client.get("/accounts/read-summary", headers=headers).status_code == 200
    assert (
        client.get(
            "/accounts/credit-cards/statement-preview",
            headers=headers,
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/accounts/credit-cards/payment-options?as_of=2026-06-10&account_id=card-1",
            headers=headers,
        ).status_code
        == 200
    )
    assert captured_owner_user_ids == ["test-user", "test-user", "test-user"]


def test_ledger_read_endpoints_return_response_models(monkeypatch) -> None:
    monkeypatch.setattr(
        transactions, "LedgerReadService", lambda **_kwargs: _FakeReadService()
    )
    monkeypatch.setattr(
        accounts, "LedgerReadService", lambda **_kwargs: _FakeReadService()
    )
    monkeypatch.setattr(
        subscriptions, "LedgerReadService", lambda **_kwargs: _FakeReadService()
    )
    monkeypatch.setattr(
        ledgers, "LedgerReadService", lambda **_kwargs: _FakeReadService()
    )
    client = TestClient(_app())
    headers = {"Authorization": "Bearer dev-token"}

    assert (
        client.get("/transactions/recent-spending", headers=headers).status_code == 200
    )
    assert client.get("/accounts/read-summary", headers=headers).status_code == 200
    assert (
        client.get(
            "/subscriptions/read-summary?as_of=2026-06-10", headers=headers
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/accounts/credit-cards/statement-preview",
            headers=headers,
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/accounts/credit-cards/payment-options?as_of=2026-06-10",
            headers=headers,
        ).status_code
        == 200
    )
    assert client.get("/ledgers/upcoming-payments", headers=headers).status_code == 200
    assert (
        client.get("/ledgers/payment-occurrences", headers=headers).status_code == 200
    )


def test_upcoming_payments_route_scopes_ledger_owner(monkeypatch) -> None:
    captured_owner_user_ids: list[str | None] = []
    captured_kwargs: list[dict[str, object]] = []

    class _CapturingReadService(_FakeReadService):
        async def upcoming_payments(self, **kwargs):
            captured_owner_user_ids.append(get_ledger_owner_user_id())
            captured_kwargs.append(kwargs)
            return await super().upcoming_payments(**kwargs)

    monkeypatch.setattr(
        ledgers, "LedgerReadService", lambda **_kwargs: _CapturingReadService()
    )
    monkeypatch.setattr(
        ledgers,
        "ledger_business_date",
        lambda: date(2026, 6, 10),
    )
    client = TestClient(_app())
    headers = {"Authorization": "Bearer dev-token"}

    response = client.get(
        "/ledgers/upcoming-payments?source_types=subscription",
        headers=headers,
    )

    assert response.status_code == 200
    assert captured_owner_user_ids == ["test-user"]
    assert captured_kwargs == [
        {
            "as_of": date(2026, 6, 10),
            "horizon_days": 7,
            "include_overdue": True,
            "source_types": ["subscription"],
        }
    ]


def test_payment_occurrences_route_passes_date_window_and_as_of(monkeypatch) -> None:
    captured_kwargs: list[dict[str, object]] = []

    class _CapturingReadService(_FakeReadService):
        async def payment_occurrences(self, **kwargs):
            captured_kwargs.append(kwargs)
            return await super().payment_occurrences(**kwargs)

    monkeypatch.setattr(
        ledgers, "LedgerReadService", lambda **_kwargs: _CapturingReadService()
    )
    client = TestClient(_app())
    headers = {"Authorization": "Bearer dev-token"}

    response = client.get(
        "/ledgers/payment-occurrences"
        "?start_date=2026-06-01&end_date=2026-07-19&as_of=2026-06-19",
        headers=headers,
    )

    assert response.status_code == 200
    assert captured_kwargs == [
        {
            "start_date": date(2026, 6, 1),
            "end_date": date(2026, 7, 19),
            "as_of": date(2026, 6, 19),
        }
    ]


def test_payment_occurrences_route_rejects_inverted_date_window() -> None:
    client = TestClient(_app())
    headers = {"Authorization": "Bearer dev-token"}

    response = client.get(
        "/ledgers/payment-occurrences?start_date=2026-07-01&end_date=2026-06-01",
        headers=headers,
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "end_date must be on or after start_date"


def test_ledger_read_tools_register_as_read_only() -> None:
    from types import SimpleNamespace

    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tools.registry import create_tool_registry

    registry = compile_tool_execution_snapshot(
        create_tool_registry(
            quant_agent=SimpleNamespace(),
            proposal_service=ProposalService(
                store=InMemoryProposalStore(), executors={}
            ),
            analysis_workspace_service=CONSTRUCTION_ONLY_ANALYSIS_EXECUTOR,
            web_search_client=CONSTRUCTION_ONLY_WEB_SEARCH_CLIENT,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
    )
    names = {
        "ledger_transactions_query",
        "ledger_accounts_read",
        "ledger_subscriptions_read",
        "ledger_card_statement_read",
        "ledger_credit_card_payment_options_read",
        "ledger_upcoming_payments_read",
    }

    assert names.issubset(registry.handlers)
    for name in names:
        tool_def = registry.get_tool_def(name)
        assert tool_def is not None
        assert tool_def.is_read_only is True
        assert tool_def.display.collapse_kind == "read"
    transaction_tool = registry.get_tool_def("ledger_transactions_query")
    assert transaction_tool is not None
    assert transaction_tool.display.result_summary is not None
    assert (
        transaction_tool.display.result_summary(
            {
                "output": {
                    "matched_count": 930,
                    "returned_count": 100,
                    "has_more": True,
                }
            }
        )
        == "Ledger Transactions Query returned 100 of 930 matching rows"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("account_id", [None, "card-1"])
async def test_payment_options_lists_finalized_debt_and_open_cycle_as_payable(
    account_id,
) -> None:
    from vestry.application.services.ledger_reads import LedgerReadService

    class _Accounts:
        async def resolved_ledger_id(self):
            return "ledger-test"

        async def list_accounts(self, account_type: str, *, balance_as_of=None):
            assert balance_as_of == date(2026, 6, 10)
            if account_type == "asset":
                return [
                    {
                        "id": "cash-1",
                        "name": "HSBC current",
                        "type": "asset",
                        "currency_code": "HKD",
                        "current_balance": 5000.0,
                        "is_system": False,
                    }
                ]
            return [
                {
                    "id": "card-1",
                    "name": "HSBC Pulse",
                    "type": "credit_card",
                    "currency_code": "HKD",
                    "card_network": "visa",
                    "card_last4": "4242",
                    "credit_card": {"default_funding_account_id": "cash-1"},
                }
            ]

    class _Statements:
        async def list_statements(self, account_id: str, *, as_of: date):
            assert account_id == "card-1"
            assert as_of == date(2026, 6, 10)
            common = {
                "manually_closed": False,
                "planned_payment_amount": 900.0,
                "statement_balance": 1000.0,
                "minimum_payment_due": 200.0,
                "paid_amount": 100.0,
                "cash_paid_amount": 100.0,
                "payment_attribution_basis": "posting_date",
                "reminder_reason": "user_suppressed",
                "recommendation_allowed": False,
            }
            return [
                {
                    **common,
                    "id": "open-1",
                    "closing_date": "2026-06-30",
                    "due_date": "2026-07-10",
                    "remaining_due": 900.0,
                    "cycle_state": "open",
                    "obligation_state": "forecast",
                    "reminder_state": "not_eligible",
                },
                {
                    **common,
                    "id": "closed-1",
                    "closing_date": "2026-05-31",
                    "due_date": "2026-06-10",
                    "remaining_due": 900.0,
                    "cycle_state": "naturally_closed",
                    "obligation_state": "partially_paid",
                    "reminder_state": "upcoming",
                    "recommendation_allowed": True,
                    "reminder_reason": "positive_remaining_before_or_on_due_date",
                },
                {
                    **common,
                    "id": "manually-closed-1",
                    "closing_date": "2026-04-30",
                    "due_date": "2026-05-10",
                    "remaining_due": 900.0,
                    "cycle_state": "naturally_closed",
                    "obligation_state": "partially_paid",
                    "manually_closed": True,
                    "reminder_state": "suppressed",
                },
            ]

    result = await LedgerReadService(
        account_repo=_Accounts(),
        statement_repo=_Statements(),
        today_provider=lambda: date(2026, 6, 10),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    ).credit_card_payment_options(account_id=account_id)

    statements = result["cards"][0]["payable_statements"]
    assert [row["statement_id"] for row in statements] == ["closed-1", "open-1"]
    assert statements[0]["recommendation_allowed"] is True
    assert statements[0]["payment_eligible"] is True
    open_cycle = statements[1]
    assert open_cycle["cycle_state"] == "open"
    assert open_cycle["obligation_state"] == "forecast"
    assert open_cycle["payment_eligible"] is True
    assert result["funding_accounts"][0]["account_id"] == "cash-1"
    assert result["scope_fingerprint"] == result["query_scope"]["scope_fingerprint"]
    assert len(statements[0]["payment_snapshot_fingerprint"]) == 64


@pytest.mark.asyncio
async def test_payment_options_read_materializes_statement_and_funding_evidence(
    monkeypatch,
) -> None:
    class _PaymentOptionsReadService:
        async def credit_card_payment_options(self, **_kwargs):
            scope = _card_payment_scope()
            return {
                "availability": {"state": "available", "reason": None, "issues": []},
                "query_scope": scope,
                "scope_fingerprint": scope["scope_fingerprint"],
                "as_of": "2026-06-10",
                "timezone": "Asia/Hong_Kong",
                "cards": [
                    {
                        "account_id": "card-1",
                        "account_name": "HSBC Pulse",
                        "card_network": "visa",
                        "card_last4": "4242",
                        "currency": "HKD",
                        "default_funding_account_id": "cash-1",
                        "payable_statements": [
                            {
                                "statement_id": "statement-1",
                                "closing_date": "2026-05-31",
                                "due_date": "2026-06-10",
                                "statement_balance": Decimal("1000"),
                                "remaining_due": Decimal("700"),
                                "minimum_payment_due": Decimal("200"),
                                "paid_amount": Decimal("300"),
                                "cash_paid_amount": Decimal("100"),
                                "cycle_state": "naturally_closed",
                                "obligation_state": "partially_paid",
                                "payment_attribution_basis": "posting_date",
                                "reminder_state": "suppressed",
                                "reminder_reason": "user_suppressed",
                                "recommendation_allowed": False,
                                "payment_eligible": True,
                                "is_confirmed": False,
                                "payment_snapshot_fingerprint": "a" * 64,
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
                        "current_balance": Decimal("5000"),
                    }
                ],
                "funding_account_count": 1,
            }

    monkeypatch.setattr(
        ledger_read_handlers,
        "LedgerReadService",
        lambda **_kwargs: _PaymentOptionsReadService(),
    )
    attribution_run = AttributionRun.open(
        run_id="run-card-payment-options",
        session_id="session",
    )
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={
            "ledger_credit_card_payment_options_read": (
                ledger_read_handlers.build_ledger_read_handlers(
                    market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
                )["ledger_credit_card_payment_options_read"]
            )
        },
        tool_defs=_runtime_tool_defs("ledger_credit_card_payment_options_read"),
        attribution_run=attribution_run,
    )
    output = (
        await handlers["ledger_credit_card_payment_options_read"](
            {"as_of": "2026-06-10", "account_id": "card-1"},
            call_id="call-card-payment-options",
        )
    ).public_payload()

    labels = [entry["item"]["label"] for entry in output["evidence"]]
    assert "HSBC Pulse 2026-05-31 remaining due" in labels
    assert "HSBC Pulse 2026-05-31 minimum payment due" in labels
    assert "HSBC Pulse 2026-05-31 post-closing cash payments" in labels
    assert "HSBC current ledger account balance" in labels
    statement_evidence = next(
        entry["item"]
        for entry in output["evidence"]
        if entry["item"]["label"] == "HSBC Pulse 2026-05-31 remaining due"
    )
    assert statement_evidence["metadata"]["scope_fingerprint"] == scope_fingerprint(
        {
            key: value
            for key, value in _card_payment_scope().items()
            if key != "scope_fingerprint"
        }
    )
    view = project_credit_card_payment_options_for_model(output)["cards"][0][
        "payable_statements"
    ][0]
    for field, display in (
        ("paid_amount", "300.00 HKD"),
        ("cash_paid_amount", "100.00 HKD"),
    ):
        cell = view[field]
        assert cell["value_marker"] == value_anchor(cell["ref"], display)
    assert view["paid_amount"]["ref"] != view["cash_paid_amount"]["ref"]
    cash = next(
        entry["item"]
        for entry in output["evidence"]
        if entry["item"]["locator"].endswith(".cash_paid_amount")
    )
    assert cash["quantity"]["measure"] == "post_closing_cash_payment_amount"
    assert cash["metadata"]["statement_id"] == "statement-1"
    assert cash["metadata"]["closing_date"] == "2026-05-31"
    # A settlement credit cannot be relabelled as cash paid using the cash ref.
    answer, _ = _compile_answer_for_delivery(
        draft=f"Cash paid: [300.00 HKD](value:{view['cash_paid_amount']['ref']}).",
        snapshot=attribution_run.freeze(),
        visibility="user",
    )
    assert "VALUE_LABEL_MISMATCH" in {
        issue.code for issue in GuardianAgent().validate(answer).issues
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("horizon_days", [0, 30])
async def test_upcoming_tool_passes_source_filter_to_canonical_query(
    monkeypatch,
    horizon_days,
) -> None:
    captured_kwargs: list[dict[str, object]] = []

    class _CapturingReadService(_FakeReadService):
        async def upcoming_payments(self, **kwargs):
            captured_kwargs.append(kwargs)
            return await super().upcoming_payments(**kwargs)

    monkeypatch.setattr(
        ledger_read_handlers,
        "LedgerReadService",
        lambda **_kwargs: _CapturingReadService(),
    )

    await ledger_read_handlers.build_ledger_read_handlers(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )["ledger_upcoming_payments_read"](
        {
            "as_of": "2026-06-10",
            "horizon_days": horizon_days,
            "include_overdue": False,
            "source_types": ["subscription", "installment"],
        }
    )

    assert captured_kwargs == [
        {
            "as_of": date(2026, 6, 10),
            "horizon_days": horizon_days,
            "include_overdue": False,
            "source_types": ["subscription", "installment"],
        }
    ]


@pytest.mark.asyncio
async def test_transaction_query_replaces_unsafe_cross_currency_amount_sort(
    monkeypatch,
) -> None:
    captured_kwargs: list[dict[str, object]] = []

    class _CapturingReadService:
        async def query_transactions(self, **kwargs):
            captured_kwargs.append(kwargs)
            scope = _transaction_query_scope()
            return {
                "availability": "available",
                "summary_text": "Transaction detail query completed.",
                "query_scope": scope,
                "scope_fingerprint": scope["scope_fingerprint"],
                "source_revision": "a" * 64,
                "match_frontier": {
                    "algorithm": "ledger-transaction-frontier-v2",
                    "source_revision": "a" * 64,
                    "record_keys": [],
                    "record_dates": [],
                },
                "items": [],
                "matched_count": 0,
                "distinct_transaction_dates": [],
                "distinct_transaction_date_count": 0,
                "returned_count": 0,
                "returned_period_totals": [],
                "returned_date_totals": [],
                "next_cursor": None,
                "has_more": False,
            }

    monkeypatch.setattr(
        ledger_read_handlers,
        "LedgerReadService",
        lambda **_kwargs: _CapturingReadService(),
    )

    output = await ledger_read_handlers.build_ledger_read_handlers(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )["ledger_transactions_query"](
        {
            "as_of": "2026-06-10",
            "start_date": "2026-04-01",
            "sort_by": "amount",
            "sort_direction": "desc",
            "limit": 100,
        }
    )

    assert captured_kwargs[0]["sort_by"] == "transaction_date"
    assert output["query_adjustments"] == [
        {
            "code": "cross_currency_amount_sort_replaced",
            "requested_sort_by": "amount",
            "effective_sort_by": "transaction_date",
            "reason": "Amounts in different currencies are not directly comparable.",
        }
    ]


def _statement_history_payload():
    row = {
        "id": "statement-1",
        "cycle_start_date": "2026-04-18",
        "closing_date": "2026-05-18",
        "due_date": "2026-06-02",
        "previous_balance": Decimal("1000"),
        "new_charges": Decimal("300"),
        "payments_credits": Decimal("100"),
        "statement_balance": Decimal("1200"),
        "paid_amount": Decimal("100"),
        "cash_paid_amount": Decimal("70"),
        "remaining_due": Decimal("1100"),
        "minimum_payment_due": Decimal("200"),
        "excluded_carry_amount": Decimal("200"),
        "planned_payment_amount": Decimal("900"),
        "balance_correction_amount": Decimal("0"),
        "cycle_state": "naturally_closed",
        "obligation_state": "partially_paid",
        "reminder_state": "overdue",
        "manually_closed": False,
        "carry_forward_disabled": True,
        "is_confirmed": True,
        "payment_attribution_basis": "posting_date",
    }
    return {
        "cards": [
            {
                "account_id": "card-1",
                "account_name": "HSBC Pulse HKD",
                "card_network": "visa",
                "card_last4": "1234",
                "currency": "HKD",
                "statements": [row],
                "visible_statement_count": 1,
                "statement_payment_status": "payment_required",
            }
        ],
        "count": 1,
        "visible_statement_count": 1,
        "query_scope": scope_payload_with_fingerprint(
            {
                "ledger_id": "ledger-test",
                "entity_scope": "account:card-1",
                "as_of": "2026-06-10",
                "timezone": "Asia/Hong_Kong",
            }
        ),
    }


def test_statement_tool_contract_rejects_user_handled_history():
    from pydantic import ValidationError

    from vestry.application.services.ledger_read_contract import (
        LedgerCardStatementHistoryReadResponse,
    )

    payload = _statement_history_payload()
    payload["cards"][0]["statements"][0]["manually_closed"] = True
    with pytest.raises(ValidationError, match="manually_closed"):
        LedgerCardStatementHistoryReadResponse.model_validate(payload)


@pytest.mark.asyncio
@pytest.mark.parametrize("statement_counts", [[], [0], [1, 0], [1, 2]])
async def test_statement_card_and_visible_counts_share_evidence_path(
    monkeypatch, statement_counts
):
    from copy import deepcopy

    payload = _statement_history_payload()
    template = payload["cards"][0]
    payload["cards"] = []
    for index, count in enumerate(statement_counts):
        card = deepcopy(template)
        card["account_id"] = f"card-{index}"
        card["account_name"] = f"Card {index}"
        card["visible_statement_count"] = count
        card["statements"] = [
            {**template["statements"][0], "id": f"statement-{index}-{row}"}
            for row in range(count)
        ]
        card["statement_payment_status"] = (
            "payment_required" if count else "no_payment_required"
        )
        payload["cards"].append(card)
    payload["count"] = len(statement_counts)
    payload["visible_statement_count"] = sum(statement_counts)

    class HistoryService:
        async def card_statements(self, **_kwargs):
            return payload

    monkeypatch.setattr(
        ledger_read_handlers, "LedgerReadService", lambda **_kwargs: HistoryService()
    )
    read_handlers = ledger_read_handlers.build_ledger_read_handlers(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={
            "ledger_card_statement_read": read_handlers["ledger_card_statement_read"]
        },
        tool_defs=_runtime_tool_defs("ledger_card_statement_read"),
        attribution_run=AttributionRun.open(run_id="run-counts", session_id="session"),
    )
    output = (
        await handlers["ledger_card_statement_read"]({}, call_id="read")
    ).public_payload()
    view = project_card_statement_for_model(output)
    assert "count" not in view
    cells = [
        (view["card_count"], len(statement_counts), "card_count"),
        (
            view["visible_statement_count"],
            sum(statement_counts),
            "visible_statement_count",
        ),
        *[
            (card["visible_statement_count"], count, "visible_statement_count")
            for card, count in zip(view["cards"], statement_counts, strict=True)
        ],
    ]
    for cell, count, measure in cells:
        assert cell["value_marker"] == value_anchor(cell["ref"], str(count))
        evidence = next(
            row["item"] for row in output["evidence"] if row["model_ref"] == cell["ref"]
        )
        assert Decimal(evidence["quantity"]["decimal_value"]) == count
        assert evidence["quantity"]["canonical_unit"] == "count"
        assert evidence["quantity"]["measure"] == measure
    assert len({cell["ref"] for cell, _, _ in cells}) == len(cells)


@pytest.mark.asyncio
async def test_card_statement_read_keeps_visible_statement_exact_evidence(monkeypatch):
    class HistoryService:
        async def card_statements(self, **_kwargs):
            return _statement_history_payload()

    monkeypatch.setattr(
        ledger_read_handlers, "LedgerReadService", lambda **_kwargs: HistoryService()
    )
    run = AttributionRun.open(run_id="run-card", session_id="session")
    read_handlers = ledger_read_handlers.build_ledger_read_handlers(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={
            "ledger_card_statement_read": read_handlers["ledger_card_statement_read"]
        },
        tool_defs=_runtime_tool_defs("ledger_card_statement_read"),
        attribution_run=run,
    )
    output = (
        await handlers["ledger_card_statement_read"]({}, call_id="read")
    ).public_payload()
    statement = project_card_statement_for_model(output)["cards"][0]["statements"][0]
    assert statement["id"] == "statement-1"
    assert "reminders_enabled" not in statement
    assert "manually_closed" not in statement
    assert statement["carry_forward_disabled"]
    for field, value in (
        ("obligation_state", "partially_paid"),
        ("reminder_state", "overdue"),
    ):
        cell = statement[field]
        assert cell["value_marker"] == value_anchor(cell["ref"], value)
    date_cell = statement["cycle_start_date"]
    assert date_cell["value_marker"] == value_anchor(date_cell["ref"], "2026-04-18")
    assert (
        "forecast" not in output["cards"][0]
        and "pending_statement" not in output["cards"][0]
    )
    for field, amount in (
        ("paid_amount", "100.00"),
        ("cash_paid_amount", "70.00"),
        ("remaining_due", "1,100.00"),
        ("planned_payment_amount", "900.00"),
    ):
        cell = statement[field]
        assert cell["value_marker"] == value_anchor(cell["ref"], f"{amount} HKD")
        evidence = next(
            e["item"] for e in output["evidence"] if e["model_ref"] == cell["ref"]
        )
        assert evidence["metadata"]["statement_id"] == "statement-1"
        assert evidence["quantity"]["entity_scope"] == "statement-1"
        assert evidence["quantity"]["temporal_scope"] == "2026-05-18"


@pytest.mark.asyncio
async def test_upcoming_payments_preserve_source_identity_and_total_formula(
    monkeypatch,
) -> None:
    expected_scope = _obligation_scope()

    class _FakeUpcomingReadService:
        async def upcoming_payments(self, **_kwargs):
            return {
                "obligations": [
                    {
                        "source_type": "subscription",
                        "payment_effect": "debt_charge",
                        "source_id": "sub-spotify",
                        "occurrence_key": ("subscription:sub-spotify:rev-1:2026-06-12"),
                        "name": "Spotify Premium",
                        "amount": 19.41,
                        "currency": "CNY",
                        "due_date": "2026-06-12",
                        "account_id": "card-cny",
                        "account_name": "HSBC Pulse CNY",
                        "card_network": "visa",
                        "card_last4": "1234",
                        "status": "upcoming",
                        "scope_fingerprint": expected_scope["scope_fingerprint"],
                        "detail_snapshot": {
                            "source_status": "active",
                            "frequency": "monthly",
                            "schedule": {
                                "frequency": "monthly",
                                "effective_from": "2026-01-12",
                                "timezone": "Asia/Hong_Kong",
                            },
                            "category_id": "category-streaming",
                            "category_name": "Media",
                            "category_path": "App subscriptions / Media",
                            "tags": ["media"],
                            "auto_post": True,
                            "source_url": "https://spotify.example/billing",
                            "active": True,
                        },
                    },
                    {
                        "source_type": "subscription",
                        "payment_effect": "debt_charge",
                        "source_id": "sub-icloud",
                        "occurrence_key": ("subscription:sub-icloud:rev-1:2026-06-15"),
                        "name": "iCloud+",
                        "amount": 28.0,
                        "currency": "CNY",
                        "due_date": "2026-06-15",
                        "account_id": "card-cny",
                        "account_name": "HSBC Pulse CNY",
                        "card_network": "visa",
                        "card_last4": "1234",
                        "status": "upcoming",
                        "scope_fingerprint": expected_scope["scope_fingerprint"],
                        "detail_snapshot": {
                            "source_status": "active",
                            "frequency": "monthly",
                            "category_id": None,
                            "category_name": None,
                            "category_path": None,
                            "tags": [],
                            "auto_post": False,
                            "schedule": {
                                "frequency": "monthly",
                                "effective_from": "2026-01-15",
                                "timezone": "Asia/Hong_Kong",
                            },
                            "source_url": None,
                            "active": True,
                        },
                    },
                    {
                        "source_type": "installment",
                        "payment_effect": "debt_charge",
                        "source_id": "inst-phone",
                        "occurrence_key": "installment:inst-phone:5",
                        "name": "Phone installment",
                        "amount": 500.0,
                        "currency": "HKD",
                        "due_date": "2026-06-16",
                        "account_id": "card-hkd",
                        "account_name": "HSBC Pulse HKD",
                        "card_network": "visa",
                        "card_last4": "5678",
                        "status": "upcoming",
                        "scope_fingerprint": expected_scope["scope_fingerprint"],
                        "detail_snapshot": {
                            "source_status": "active",
                            "frequency": "monthly",
                            "category_id": None,
                            "category_name": None,
                            "category_path": None,
                            "tags": [],
                            "auto_post": False,
                            "payment_number": 5,
                            "installments_total": 12,
                            "installments_paid": 4,
                            "remaining_payments": 8,
                            "exclude_from_budget": False,
                            "exclude_from_ei": False,
                            "original_amount": 6000.0,
                            "total_amount": 6000.0,
                            "fee_per_period": 5.0,
                            "source_transaction_id": None,
                        },
                    },
                    {
                        "source_type": "card_statement",
                        "payment_effect": "cash_payment",
                        "source_id": "statement-1",
                        "occurrence_key": "card_statement:statement-1:2026-06-11",
                        "name": "Amex statement",
                        "amount": 670.01,
                        "currency": "HKD",
                        "due_date": "2026-06-11",
                        "account_id": "card-amex",
                        "account_name": "Amex Platinum",
                        "card_network": "amex",
                        "card_last4": "9999",
                        "status": "upcoming",
                        "scope_fingerprint": expected_scope["scope_fingerprint"],
                        "detail_snapshot": {
                            "source_status": "pending",
                            "statement_id": "statement-1",
                            "closing_date": "2026-05-27",
                            "statement_balance": 700.01,
                            "settlement_remaining_due": 670.01,
                            "remaining_due": 670.01,
                            "minimum_payment_due": 70.0,
                            "paid_amount": 30.0,
                            "is_confirmed": True,
                            "cycle_state": None,
                            "obligation_state": None,
                            "reminder_reason": None,
                            "amount_kind": "settlement_remaining_due",
                        },
                    },
                ],
                "count": 4,
                "horizon_days": 7,
                "include_overdue": True,
                "as_of": "2026-06-10",
                "horizon_date": "2026-06-17",
                "timezone": "Asia/Hong_Kong",
                "source_types": ["card_statement", "installment", "subscription"],
                "scope_fingerprint": expected_scope["scope_fingerprint"],
                "query_scope": expected_scope,
                "source_currency_totals": [
                    {
                        "source_type": "subscription",
                        "payment_effect": "debt_charge",
                        "currency": "CNY",
                        "amount": 47.41,
                        "count": 2,
                    }
                ],
                "availability": {
                    "state": "available",
                    "reason": None,
                    "issues": [],
                },
            }

    monkeypatch.setattr(
        ledger_read_handlers,
        "LedgerReadService",
        lambda **_kwargs: _FakeUpcomingReadService(),
    )
    attribution_run = AttributionRun.open(
        run_id="run-upcoming",
        session_id="session",
    )
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={
            "ledger_upcoming_payments_read": (
                ledger_read_handlers.build_ledger_read_handlers(
                    market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
                )["ledger_upcoming_payments_read"]
            )
        },
        tool_defs=_runtime_tool_defs("ledger_upcoming_payments_read"),
        attribution_run=attribution_run,
    )

    await handlers["ledger_upcoming_payments_read"](
        {"as_of": "2026-06-10"},
        call_id="call-upcoming",
    )

    snapshot = attribution_run.freeze()
    by_label = {item.label: item for item in snapshot.evidence}
    spotify = by_label["Spotify Premium debt charge (2026-06-12)"]
    assert spotify.metadata["entity_type"] == "subscription"
    assert spotify.metadata["source_id"] == "sub-spotify"
    assert spotify.metadata["source_record_key"] == (
        "subscription:sub-spotify:rev-1:2026-06-12"
    )
    assert spotify.metadata["occurrence_key"] == (
        "subscription:sub-spotify:rev-1:2026-06-12"
    )
    assert spotify.metadata["account_name"] == "HSBC Pulse CNY"
    assert spotify.metadata["frequency"] == "monthly"
    assert "day_of_month" not in spotify.metadata["schedule"]
    assert spotify.metadata["category"] == "App subscriptions / Media"
    assert (
        spotify.metadata["query_scope_fingerprint"]
        == (expected_scope["scope_fingerprint"])
    )
    assert spotify.metadata["scope_fingerprint"] == expected_scope["scope_fingerprint"]
    assert spotify.metadata["raw_fields"]["name"] == "Spotify Premium"

    installment = by_label["Phone installment debt charge (2026-06-16)"]
    assert installment.metadata["entity_type"] == "installment"
    assert installment.metadata["payment_number"] == 5
    assert installment.metadata["remaining_payments"] == 8

    statement = by_label["Amex statement cash payment (2026-06-11)"]
    assert statement.metadata["entity_type"] == "statement"
    assert statement.metadata["statement_id"] == "statement-1"
    assert statement.metadata["minimum_payment_due"] == "70.0"

    total = by_label["Known subscription debt charge total (CNY)"]
    assert total.kind == "calculation"
    assert total.quantity is not None
    assert total.quantity.aggregation == "sum"
    assert total.quantity.temporal_scope == "2026-06-10/2026-06-17"
    assert total.metadata["obligation_count"] == 2
    assert total.metadata["scope_fingerprint"] == expected_scope["scope_fingerprint"]
    formula = next(
        item
        for item in snapshot.formulas
        if item.output_evidence_id == total.evidence_id
    )
    assert formula.expression == "x0 + x1"
    assert {
        snapshot_item.label
        for snapshot_item in snapshot.evidence
        if snapshot_item.evidence_id in formula.input_evidence_ids
    } == {
        "Spotify Premium debt charge (2026-06-12)",
        "iCloud+ debt charge (2026-06-15)",
    }


@pytest.mark.asyncio
async def test_all_ledger_read_tools_materialize_financial_evidence(
    monkeypatch,
) -> None:
    class _FakeLedgerReadService:
        async def query_transactions(self, **_kwargs):
            scope = _transaction_query_scope()
            return {
                "items": [
                    {
                        "transaction_id": "tx-1",
                        "exclude_from_ei": False,
                        "exclude_from_budget": False,
                        "journal_entry_id": "journal-tx-1",
                        "entry_kind": "expense",
                        "transaction_type": "expense",
                        "amount": "42.5",
                        "currency": "HKD",
                        "reporting_amount": {"amount": "42.5", "currency": "HKD"},
                        "transaction_date": "2026-06-10",
                        "description": "Coffee",
                        "source_account_id": "acct-1",
                        "source_account": "HSBC Pulse HKD",
                        "account_id": "acct-1",
                        "account_name": "HSBC Pulse HKD",
                        "card_network": "visa",
                        "card_last4": "1234",
                        "destination_account_id": None,
                        "destination_account": None,
                        "category_id": None,
                        "category": None,
                        "tags": [],
                    }
                ],
                "availability": "available",
                "summary_text": "Transaction detail query completed.",
                "query_scope": scope,
                "scope_fingerprint": scope["scope_fingerprint"],
                "source_revision": "a" * 64,
                "match_frontier": {
                    "algorithm": "ledger-transaction-frontier-v2",
                    "source_revision": "a" * 64,
                    "record_keys": ["tx-1"],
                    "record_dates": ["2026-06-10"],
                },
                "matched_count": 1,
                "distinct_transaction_dates": ["2026-06-10"],
                "distinct_transaction_date_count": 1,
                "returned_count": 1,
                "returned_period_totals": [
                    {
                        "period": "2026-06",
                        "currency": "HKD",
                        "amount": "42.5",
                        "reporting_amount": {"amount": "42.5", "currency": "HKD"},
                        "count": 1,
                    }
                ],
                "returned_date_totals": [
                    {
                        "transaction_date": "2026-06-10",
                        "currency": "HKD",
                        "amount": "42.5",
                        "reporting_amount": {"amount": "42.5", "currency": "HKD"},
                        "count": 1,
                    }
                ],
                "next_cursor": None,
                "has_more": False,
            }

        async def accounts_summary(self):
            return {
                "query_scope": scope_payload_with_fingerprint(
                    {
                        "ledger_id": "ledger-test",
                        "entity_scope": "ledger:ledger-test",
                        "as_of": "2026-06-10",
                        "timezone": "Asia/Hong_Kong",
                    }
                ),
                "accounts": [
                    {
                        "id": "acct-1",
                        "name": "HSBC Pulse HKD",
                        "type": "credit_card",
                        "currency_code": "HKD",
                        "current_balance": -1200.0,
                        "include_net_worth": True,
                        "card_network": "visa",
                        "card_last4": "1234",
                    }
                ],
                "count": 1,
            }

        async def subscriptions_summary(self, **_kwargs):
            return {
                "query_scope": _subscription_scope(),
                "scope_fingerprint": _subscription_scope()["scope_fingerprint"],
                "subscriptions": [
                    {
                        "id": "sub-1",
                        "name": "Netflix",
                        "currency": "HKD",
                        "amount": 88.0,
                        "frequency": "monthly",
                        "source_url": None,
                        "next_due_date": "2026-07-10",
                        "category_id": None,
                        "account_id": "acct-1",
                        "account_name": "HSBC Pulse HKD",
                        "card_network": "visa",
                        "card_last4": "1234",
                        "tags": [],
                        "auto_post": False,
                        "active": True,
                    }
                ],
                "count": 1,
                "active_only": True,
                "as_of": "2026-06-10",
                "duplicate_groups": [
                    {
                        "group_id": "dup_1",
                        "reason": "similar_name_amount_currency_frequency",
                        "subscriptions": [
                            {
                                "id": "sub-1",
                                "name": "Netflix",
                                "currency": "HKD",
                                "amount": 88.0,
                                "frequency": "monthly",
                                "source_url": None,
                                "next_due_date": "2026-07-10",
                                "category_id": None,
                                "account_id": "acct-1",
                                "account_name": "HSBC Pulse HKD",
                                "card_network": "visa",
                                "card_last4": "1234",
                                "tags": [],
                                "auto_post": False,
                                "active": True,
                            }
                        ],
                    }
                ],
            }

        async def card_statements(self, **_kwargs):
            return _statement_history_payload()

        async def card_statement_preview(self, **_kwargs):
            return {
                "query_scope": scope_payload_with_fingerprint(
                    {
                        "ledger_id": "ledger-test",
                        "entity_scope": "ledger:ledger-test",
                        "as_of": "2026-06-10",
                        "timezone": "Asia/Hong_Kong",
                    }
                ),
                "cards": [
                    {
                        "account_id": "card-1",
                        "account_name": "HSBC Pulse HKD",
                        "card_network": "visa",
                        "card_last4": "1234",
                        "currency": "HKD",
                        "forecast": {
                            "statement_amount": 1200.0,
                            "new_charges": 300.0,
                            "source": "open_cycle_forecast",
                        },
                        "pending_statement": None,
                    }
                ],
                "count": 1,
            }

        async def upcoming_payments(self, **_kwargs):
            scope = _obligation_scope()
            return {
                "obligations": [
                    {
                        "source_type": "subscription",
                        "payment_effect": "debt_charge",
                        "source_id": "sub-1",
                        "occurrence_key": "subscription:sub-1:rev-1:2026-06-12",
                        "name": "Netflix",
                        "amount": 88.0,
                        "currency": "HKD",
                        "due_date": "2026-06-12",
                        "account_id": "acct-1",
                        "account_name": "HSBC Pulse HKD",
                        "card_network": "visa",
                        "card_last4": "1234",
                        "status": "upcoming",
                        "scope_fingerprint": scope["scope_fingerprint"],
                        "detail_snapshot": {
                            "frequency": "monthly",
                            "source_status": "active",
                            "category_id": None,
                            "category_name": None,
                            "category_path": None,
                            "tags": [],
                            "auto_post": False,
                            "schedule": {
                                "frequency": "monthly",
                                "effective_from": "2026-01-12",
                                "timezone": "Asia/Hong_Kong",
                            },
                            "source_url": None,
                            "active": True,
                        },
                    }
                ],
                "count": 1,
                "horizon_days": 7,
                "include_overdue": True,
                "as_of": "2026-06-10",
                "horizon_date": "2026-06-17",
                "timezone": "Asia/Hong_Kong",
                "source_types": ["card_statement", "installment", "subscription"],
                "scope_fingerprint": scope["scope_fingerprint"],
                "query_scope": scope,
                "source_currency_totals": [
                    {
                        "source_type": "subscription",
                        "payment_effect": "debt_charge",
                        "currency": "HKD",
                        "amount": 88.0,
                        "count": 1,
                    }
                ],
                "availability": {
                    "state": "available",
                    "reason": None,
                    "issues": [],
                },
            }

    monkeypatch.setattr(
        ledger_read_handlers,
        "LedgerReadService",
        lambda **_kwargs: _FakeLedgerReadService(),
    )
    attribution_run = AttributionRun.open(
        run_id="run-ledger",
        session_id="session",
    )
    selected_names = (
        "ledger_transactions_query",
        "ledger_accounts_read",
        "ledger_subscriptions_read",
        "ledger_card_statement_read",
        "ledger_upcoming_payments_read",
    )
    raw_handlers = ledger_read_handlers.build_ledger_read_handlers(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={name: raw_handlers[name] for name in selected_names},
        tool_defs=_runtime_tool_defs(*selected_names),
        attribution_run=attribution_run,
    )

    for index, tool_name in enumerate(
        (
            "ledger_transactions_query",
            "ledger_accounts_read",
            "ledger_subscriptions_read",
            "ledger_card_statement_read",
            "ledger_upcoming_payments_read",
        )
    ):
        arguments = (
            {"as_of": "2026-06-10"}
            if tool_name
            in {
                "ledger_transactions_query",
                "ledger_subscriptions_read",
                "ledger_upcoming_payments_read",
            }
            else {}
        )
        output = (
            await handlers[tool_name](arguments, call_id=f"call-{index}")
        ).public_payload()
        assert output.get("evidence"), (tool_name, output)

    evidence = attribution_run.freeze().evidence
    labels = [item.label for item in evidence]
    assert "Matched transaction count" in labels
    assert "Coffee expense (2026-06-10)" in labels
    assert "HSBC Pulse HKD account balance" in labels
    assert not any("signed balance" in label for label in labels)
    assert "Netflix subscription amount" in labels
    assert "HSBC Pulse HKD 2026-05-18 statement balance" in labels
    assert "Netflix debt charge (2026-06-12)" in labels
    recent_item = next(
        item for item in evidence if item.label == "Coffee expense (2026-06-10)"
    )
    expected_transaction_metadata = {
        "transaction_id": "tx-1",
        "transaction_description": "Coffee",
        "transaction_type": "expense",
        "transaction_date": "2026-06-10",
        "account_id": "acct-1",
        "account_name": "HSBC Pulse HKD",
        "card_network": "visa",
        "card_last4": "1234",
    }
    assert all(
        recent_item.metadata[key] == value
        for key, value in expected_transaction_metadata.items()
    )
    for label in (
        "HSBC Pulse HKD account balance",
        "Netflix subscription amount",
        "HSBC Pulse HKD 2026-05-18 statement balance",
        "Netflix debt charge (2026-06-12)",
    ):
        item = next(item for item in evidence if item.label == label)
        assert item.metadata["account_id"] in {"acct-1", "card-1"}
        assert item.metadata["account_name"] == "HSBC Pulse HKD"
        assert item.metadata["card_network"] == "visa"
        assert item.metadata["card_last4"] == "1234"


@pytest.mark.asyncio
async def test_merchant_spending_tool_pins_range_and_emits_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    scope = _merchant_spending_scope()

    class _MerchantReadService:
        async def merchant_spending_summary(self, **kwargs):
            captured.update(kwargs)
            merchant = {
                "rank": 1,
                "merchant_key": "starbucks central",
                "merchant": "Starbucks Central",
                "currency": "HKD",
                "total_amount": "50.00",
                "transaction_count": 2,
                "average_amount": "25.00",
                "minimum_amount": "25.00",
                "maximum_amount": "25.00",
                "first_transaction_date": "2026-05-10",
                "last_transaction_date": "2026-06-01",
                "is_repeated": True,
            }
            return {
                "availability": "available",
                "summary_text": "Merchant spending aggregation completed.",
                "query_scope": scope,
                "scope_fingerprint": scope["scope_fingerprint"],
                "source_revision": "revision-1",
                "matched_transaction_count": 2,
                "merchant_count": 1,
                "returned_merchant_count": 1,
                "next_cursor": None,
                "has_more": False,
                "excluded_unidentified_count": 0,
                "currency_totals": [{"currency": "HKD", "amount": "50.00", "count": 2}],
                "merchants": [merchant],
            }

    monkeypatch.setattr(
        ledger_read_handlers,
        "LedgerReadService",
        lambda **_kwargs: _MerchantReadService(),
    )
    output = await ledger_read_handlers.build_ledger_read_handlers(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )["ledger_merchant_spending_summary"](
        {
            "as_of": "2026-06-10",
            "start_date": "2026-04-01",
            "currencies": ["HKD"],
        }
    )
    output = _attach_evidence("ledger_merchant_spending_summary", output)

    assert captured["as_of"] == date(2026, 6, 10)
    assert captured["start_date"] == date(2026, 4, 1)
    assert captured["cursor"] is None
    assert captured["limit"] == 20
    assert output["tool_name"] == "ledger_merchant_spending_summary"
    assert output["evidence"]
