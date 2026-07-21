from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.agents.ledger.evidence import extract_accounts_read_evidence
from vestry.attribution.run import AttributionRun
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tools.handlers import ledger_reads as ledger_read_handlers
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.routers import accounts, ledgers, subscriptions, transactions


def test_accounts_fact_labels_profile_amount_as_forecast_not_due() -> None:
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

    labels = [fact.label for fact in evidence]
    assert "Pulse CNY next statement forecast" in labels
    assert "Pulse CNY card amount due" not in labels
    account = next(
        fact for fact in evidence if fact.label == "Pulse CNY account balance"
    )
    forecast = next(
        fact for fact in evidence if fact.label == "Pulse CNY next statement forecast"
    )
    assert account.metadata["source_record_key"] == "account-pulse"
    assert forecast.metadata["entity_type"] == "statement"
    assert forecast.metadata["due_date"] == "2026-08-02"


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
        return {"accounts": [], "count": 0, "credit_card_repayment_summaries": []}

    async def subscriptions_summary(self, **_kwargs):
        return {
            "subscriptions": [],
            "count": 0,
            "active_only": True,
            "duplicate_groups": [],
        }

    async def card_statement_preview(self, **_kwargs):
        return {"cards": [], "count": 0}

    async def upcoming_payments(self, **_kwargs):
        return {
            "obligations": [],
            "count": 0,
            "horizon_days": 7,
            "include_overdue": True,
            "as_of": "2026-06-10",
            "horizon_date": "2026-06-17",
            "summary": [],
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


def test_account_read_endpoints_require_authentication(monkeypatch) -> None:
    monkeypatch.setattr(accounts, "LedgerReadService", _FakeReadService)
    client = TestClient(_app(override_current_user=False))

    assert client.get("/accounts/read-summary").status_code == 401
    assert client.get("/accounts/credit-cards/statement-preview").status_code == 401


def test_account_read_endpoints_construct_actor_scoped_read_service(
    monkeypatch,
) -> None:
    captured_owner_user_ids: list[str | None] = []

    class _CapturingReadService(_FakeReadService):
        def __init__(self, *, account_repo=None, **_kwargs):
            captured_owner_user_ids.append(
                getattr(account_repo, "_owner_user_id", None)
            )

    monkeypatch.setattr(accounts, "LedgerReadService", _CapturingReadService)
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
    assert captured_owner_user_ids == ["test-user", "test-user"]


def test_ledger_read_endpoints_return_response_models(monkeypatch) -> None:
    monkeypatch.setattr(transactions, "LedgerReadService", _FakeReadService)
    monkeypatch.setattr(accounts, "LedgerReadService", _FakeReadService)
    monkeypatch.setattr(subscriptions, "LedgerReadService", _FakeReadService)
    monkeypatch.setattr(ledgers, "LedgerReadService", _FakeReadService)
    client = TestClient(_app())
    headers = {"Authorization": "Bearer dev-token"}

    assert (
        client.get("/transactions/recent-spending", headers=headers).status_code == 200
    )
    assert client.get("/accounts/read-summary", headers=headers).status_code == 200
    assert client.get("/subscriptions/read-summary", headers=headers).status_code == 200
    assert (
        client.get(
            "/accounts/credit-cards/statement-preview",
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

    class _CapturingReadService(_FakeReadService):
        async def upcoming_payments(self, **kwargs):
            captured_owner_user_ids.append(get_ledger_owner_user_id())
            return await super().upcoming_payments(**kwargs)

    monkeypatch.setattr(ledgers, "LedgerReadService", _CapturingReadService)
    client = TestClient(_app())
    headers = {"Authorization": "Bearer dev-token"}

    response = client.get("/ledgers/upcoming-payments", headers=headers)

    assert response.status_code == 200
    assert captured_owner_user_ids == ["test-user"]


def test_payment_occurrences_route_passes_date_window_and_as_of(monkeypatch) -> None:
    captured_kwargs: list[dict[str, object]] = []

    class _CapturingReadService(_FakeReadService):
        async def payment_occurrences(self, **kwargs):
            captured_kwargs.append(kwargs)
            return await super().payment_occurrences(**kwargs)

    monkeypatch.setattr(ledgers, "LedgerReadService", _CapturingReadService)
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
    from vestry.orchestrator.tools import create_all_tools

    registry = create_all_tools(
        quant_agent=SimpleNamespace(),
        scout_agent=SimpleNamespace(),
        proposal_service=ProposalService(store=InMemoryProposalStore(), executors={}),
    )
    names = {
        "ledger_recent_spending_read",
        "ledger_accounts_read",
        "ledger_subscriptions_read",
        "ledger_card_statement_read",
        "ledger_upcoming_payments_read",
    }

    assert names.issubset(registry.custom_tool_handlers)
    for name in names:
        tool_def = registry.get_tool_def(name)
        assert tool_def is not None
        assert tool_def.semantics.is_read_only(None) is True
        assert tool_def.display.collapse_kind == "read"


@pytest.mark.asyncio
async def test_card_statement_read_materializes_forecast_evidence(monkeypatch) -> None:
    class _FakeCardStatementReadService:
        async def card_statement_preview(self, **_kwargs):
            return {
                "cards": [
                    {
                        "account_id": "card-1",
                        "account_name": "HSBC Pulse HKD",
                        "currency": "HKD",
                        "forecast": {
                            "account_id": "card-1",
                            "statement_amount": 1200.0,
                            "new_charges": 300.0,
                            "cycle_start": "2026-05-18",
                            "cycle_end": "2026-06-18",
                            "due_date": "2026-07-02",
                            "source": "open_cycle_forecast",
                        },
                        "pending_statement": {
                            "id": "statement-1",
                            "account_id": "card-1",
                            "remaining_due": 88.5,
                            "due_date": "2026-06-12",
                            "status": "pending",
                        },
                    }
                ],
                "count": 1,
            }

    monkeypatch.setattr(
        ledger_read_handlers,
        "LedgerReadService",
        _FakeCardStatementReadService,
    )
    attribution_run = AttributionRun.open(run_id="run-card", session_id="session")
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers=ledger_read_handlers.build_ledger_read_handlers(),
        attribution_run=attribution_run,
    )

    output = await handlers["ledger_card_statement_read"]({}, call_id="call-card")

    labels = [entry["item"]["label"] for entry in output["evidence"]]
    assert labels == [
        "HSBC Pulse HKD next statement forecast",
        "HSBC Pulse HKD open-cycle new charges",
        "HSBC Pulse HKD pending statement remaining due",
    ]
    first_item = output["evidence"][0]["item"]
    assert first_item["evidence_id"].startswith("ev_run-card_")
    assert first_item["display_value"] == "HKD 1,200.00"
    assert first_item["locator"] == "cards.0.forecast.statement_amount"
    assert first_item["metadata"]["source_record_key"] == "card-1"
    pending_item = output["evidence"][2]["item"]
    assert pending_item["metadata"]["source_record_key"] == "statement-1"
    assert [item.display_value for item in attribution_run.freeze().evidence] == [
        "HKD 1,200.00",
        "HKD 300.00",
        "HKD 88.50",
    ]


@pytest.mark.asyncio
async def test_all_ledger_read_tools_materialize_financial_evidence(
    monkeypatch,
) -> None:
    class _FakeLedgerReadService:
        async def recent_spending(self, **_kwargs):
            return {
                "items": [
                    {
                        "id": "tx-1",
                        "amount": 42.5,
                        "currency": "HKD",
                        "transaction_date": "2026-06-10",
                        "description": "Coffee",
                        "source_account_id": "acct-1",
                        "source_account": "HSBC Pulse HKD",
                    }
                ],
                "total": 1,
                "limit": 20,
                "currency_totals": [{"currency": "HKD", "amount": 42.5, "count": 1}],
                "period": {
                    "mode": "this_week",
                    "start_date": "2026-06-08",
                    "end_date": "2026-06-10",
                    "timezone": "Asia/Hong_Kong",
                },
            }

        async def accounts_summary(self):
            return {
                "accounts": [
                    {
                        "id": "acct-1",
                        "name": "HSBC Pulse HKD",
                        "currency_code": "HKD",
                        "current_balance": -1200.0,
                        "repayment_summary": {
                            "currency": "HKD",
                            "amount_due": 1200.0,
                        },
                    }
                ],
                "count": 1,
                "credit_card_repayment_summaries": [],
            }

        async def subscriptions_summary(self, **_kwargs):
            return {
                "subscriptions": [
                    {
                        "id": "sub-1",
                        "name": "Netflix",
                        "currency": "HKD",
                        "amount": 88.0,
                    }
                ],
                "count": 1,
                "active_only": True,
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
                            }
                        ],
                    }
                ],
            }

        async def card_statement_preview(self, **_kwargs):
            return {
                "cards": [
                    {
                        "account_id": "card-1",
                        "account_name": "HSBC Pulse HKD",
                        "currency": "HKD",
                        "forecast": {
                            "statement_amount": 1200.0,
                            "new_charges": 300.0,
                        },
                        "pending_statement": None,
                    }
                ],
                "count": 1,
            }

        async def upcoming_payments(self, **_kwargs):
            return {
                "obligations": [
                    {
                        "source_type": "subscription",
                        "name": "Netflix",
                        "amount": 88.0,
                        "currency": "HKD",
                        "due_date": "2026-06-12",
                    }
                ],
                "count": 1,
                "horizon_days": 7,
                "include_overdue": True,
                "as_of": "2026-06-10",
                "horizon_date": "2026-06-17",
                "summary": [
                    {
                        "source_type": "subscription",
                        "currency": "HKD",
                        "amount": 88.0,
                        "count": 1,
                    }
                ],
            }

    monkeypatch.setattr(
        ledger_read_handlers,
        "LedgerReadService",
        _FakeLedgerReadService,
    )
    attribution_run = AttributionRun.open(
        run_id="run-ledger",
        session_id="session",
    )
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers=ledger_read_handlers.build_ledger_read_handlers(),
        attribution_run=attribution_run,
    )

    for index, tool_name in enumerate(
        (
            "ledger_recent_spending_read",
            "ledger_accounts_read",
            "ledger_subscriptions_read",
            "ledger_card_statement_read",
            "ledger_upcoming_payments_read",
        )
    ):
        output = await handlers[tool_name]({}, call_id=f"call-{index}")
        assert output["evidence"], tool_name

    evidence = attribution_run.freeze().evidence
    labels = [item.label for item in evidence]
    assert "Recent spending total (HKD)" in labels
    assert "HSBC Pulse HKD account balance" in labels
    assert "Netflix subscription amount" in labels
    assert "HSBC Pulse HKD next statement forecast" in labels
    assert "Netflix due (2026-06-12)" in labels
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
    }
    assert all(
        recent_item.metadata[key] == value
        for key, value in expected_transaction_metadata.items()
    )
