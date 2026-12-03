from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.routers import transactions


def _transactions_app() -> FastAPI:
    app = FastAPI()
    app.include_router(transactions.router, prefix="/transactions")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        username="dev-token",
        display_name=None,
        avatar_url=None,
        is_admin=True,
    )
    return app


def _foreign_purchase_payload() -> dict[str, object]:
    return {
        "type": "expense",
        "amount": 88.2,
        "currency": "HKD",
        "entry_kind": "foreign_purchase",
        "original_amount": 1680,
        "original_currency": "JPY",
        "settled_amount": 88.2,
        "settled_currency": "HKD",
        "executed_fx_rate": 0.0525,
        "fx_fee_amount": 2.5,
        "fx_fee_currency": "HKD",
        "fx_rate_source": "statement",
        "description": "Tokyo hotel",
        "date": "2026-03-17",
        "source_account_id": "account-hkd",
        "category_id": "category-travel",
        "tags": ["Daily Expenses", "travel"],
    }


def _service_result() -> dict[str, object]:
    return {
        "success": True,
        "transaction": {
            "id": "tx-foreign-1",
            "journal_entry_id": "journal-foreign-1",
            "type": "expense",
            "amount": 88.2,
            "currency": "HKD",
            "amount_base": 88.2,
            "reporting_currency": "HKD",
            "entry_kind": "foreign_purchase",
            "original_amount": 1680.0,
            "original_currency": "JPY",
            "settled_amount": 88.2,
            "settled_currency": "HKD",
            "executed_fx_rate": 0.0525,
            "fx_fee_amount": 2.5,
            "fx_fee_currency": "HKD",
            "fx_rate_source": "statement",
            "description": "Tokyo hotel",
            "date": "2026-03-17",
            "source_account": "HSBC One",
            "destination_account": "",
            "category": "Travel",
            "category_id": "category-travel",
            "category_name": "Travel",
            "category_path": "Travel",
            "tags": ["travel"],
        },
        "message": "Transaction created successfully",
    }


def test_create_transaction_routes_multi_currency_fields_to_write_service(
    monkeypatch,
) -> None:
    class _WriteService:
        def __init__(self) -> None:
            self.payload: dict[str, object] | None = None

        async def create(
            self, payload: dict[str, object]
        ) -> dict[str, object]:
            self.payload = payload
            return _service_result()

    service = _WriteService()
    monkeypatch.setattr(
        transactions, "_get_transaction_module", lambda: service
    )
    client = TestClient(_transactions_app())

    response = client.post(
        "/transactions",
        json=_foreign_purchase_payload(),
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert service.payload is not None
    assert service.payload["entry_kind"] == "foreign_purchase"
    assert service.payload["original_currency"] == "JPY"
    assert service.payload["settled_currency"] == "HKD"
    assert service.payload["fx_rate_source"] == "statement"
    assert service.payload["category_id"] == "category-travel"
    assert "category_name" not in service.payload

    body = response.json()
    assert body["transaction"]["entry_kind"] == "foreign_purchase"
    assert body["transaction"]["original_currency"] == "JPY"
    assert body["transaction"]["fx_fee_amount"] == 2.5
    assert body["transaction"]["category_id"] == "category-travel"
    assert body["transaction"]["category_name"] == "Travel"
    assert body["transaction"]["category_path"] == "Travel"


def test_update_transaction_routes_multi_currency_fields_to_write_service(
    monkeypatch,
) -> None:
    class _WriteService:
        def __init__(self) -> None:
            self.payload: dict[str, object] | None = None
            self.transaction_id: str | None = None

        async def revise(
            self,
            transaction_id: str,
            payload: dict[str, object],
        ) -> dict[str, object]:
            self.transaction_id = transaction_id
            self.payload = payload
            return _service_result()

    service = _WriteService()
    monkeypatch.setattr(
        transactions, "_get_transaction_module", lambda: service
    )
    client = TestClient(_transactions_app())

    response = client.put(
        "/transactions/tx-foreign-1",
        json=_foreign_purchase_payload(),
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert service.transaction_id == "tx-foreign-1"
    assert service.payload is not None
    assert service.payload["entry_kind"] == "foreign_purchase"
    assert service.payload["executed_fx_rate"] == Decimal("0.0525")
    assert service.payload["category_id"] == "category-travel"
    assert "category_name" not in service.payload


def test_update_transaction_preserves_explicit_nulls_for_fx_reset(monkeypatch) -> None:
    class _WriteService:
        def __init__(self) -> None:
            self.payload: dict[str, object] | None = None

        async def revise(
            self,
            _transaction_id: str,
            payload: dict[str, object],
        ) -> dict[str, object]:
            self.payload = payload
            return _service_result()

    service = _WriteService()
    monkeypatch.setattr(
        transactions, "_get_transaction_module", lambda: service
    )
    client = TestClient(_transactions_app())
    payload = _foreign_purchase_payload()
    payload.update(
        {
            "entry_kind": "expense",
            "original_amount": None,
            "original_currency": None,
            "settled_amount": None,
            "settled_currency": None,
            "executed_fx_rate": None,
            "fx_fee_amount": None,
            "fx_fee_currency": None,
            "fx_rate_source": None,
        }
    )

    response = client.put(
        "/transactions/tx-foreign-1",
        json=payload,
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert service.payload is not None
    assert "executed_fx_rate" in service.payload
    assert service.payload["executed_fx_rate"] is None
    assert service.payload["entry_kind"] == "expense"


def test_delete_transaction_reports_immutable_installment_source_as_conflict(
    monkeypatch,
) -> None:
    detail = (
        "This transaction is immutable source evidence for an installment contract "
        "and cannot be edited or deleted directly"
    )

    class _WriteService:
        async def void(self, _transaction_id: str) -> bool:
            raise ValueError(detail)

    monkeypatch.setattr(
        transactions,
        "_get_transaction_module",
        lambda: _WriteService(),
    )
    client = TestClient(_transactions_app())

    response = client.delete(
        "/transactions/tx-installment-source",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": detail}


def test_update_transaction_reports_domain_managed_journal_as_conflict(
    monkeypatch,
) -> None:
    detail = (
        "This transaction is managed by a domain workflow and cannot be edited "
        "or deleted directly"
    )

    class _WriteService:
        async def revise(
            self,
            _transaction_id: str,
            _payload: dict[str, object],
        ) -> dict[str, object]:
            raise ValueError(detail)

    monkeypatch.setattr(
        transactions,
        "_get_transaction_module",
        lambda: _WriteService(),
    )
    client = TestClient(_transactions_app())

    response = client.put(
        "/transactions/tx-domain-managed",
        json={"description": "Attempted edit"},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": detail}


def test_update_transaction_keeps_regular_write_validation_as_bad_request(
    monkeypatch,
) -> None:
    detail = "Transfer source and destination accounts must be different"

    class _WriteService:
        async def revise(
            self,
            _transaction_id: str,
            _payload: dict[str, object],
        ) -> dict[str, object]:
            raise ValueError(detail)

    monkeypatch.setattr(
        transactions,
        "_get_transaction_module",
        lambda: _WriteService(),
    )
    client = TestClient(_transactions_app())

    response = client.put(
        "/transactions/tx-invalid-transfer",
        json={"description": "Invalid transfer"},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": detail}


def test_create_transaction_rejects_legacy_category_name_contract(monkeypatch) -> None:
    class _WriteService:
        async def create(
            self, payload: dict[str, object]
        ) -> dict[str, object]:
            raise AssertionError(f"write service should not run: {payload}")

    service = _WriteService()
    monkeypatch.setattr(
        transactions, "_get_transaction_module", lambda: service
    )
    client = TestClient(_transactions_app())
    payload = _foreign_purchase_payload()
    payload.pop("category_id")
    payload["category_name"] = "Travel"

    response = client.post(
        "/transactions",
        json=payload,
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 422


def test_list_transactions_includes_journal_fx_fields(monkeypatch) -> None:
    class _Repo:
        async def get_page(
            self,
            page: int,
            limit: int,
            tag: str | None = None,
            category_id: str | None = None,
            include_descendants: bool = True,
            tag_operator: str = "any",
            category_operator: str = "any",
        ):
            _ = (
                page,
                limit,
                tag,
                category_id,
                include_descendants,
                tag_operator,
                category_operator,
            )
            return (
                [
                    Transaction(
                        id="tx-foreign-1",
                        amount=Decimal("88.2"),
                        currency="HKD",
                        transaction_type=TransactionType.EXPENSE,
                        date=date(2026, 3, 17),
                        description="Tokyo hotel",
                        source_account="HSBC One",
                        destination_account="",
                        category="Travel",
                        tags=["travel"],
                        journal_entry_id="journal-1",
                        entry_kind="foreign_purchase",
                        subscription_id="sub-1",
                        subscription_name="Claude Pro",
                        subscription_source_url="https://apps.apple.com/us/app/claude-by-anthropic/id6473753684",
                        subscription_icon_key="claude",
                        subscription_icon_url="https://cdn.example.test/claude.png",
                        original_amount=Decimal("1680"),
                        original_currency="JPY",
                        settled_amount=Decimal("88.2"),
                        settled_currency="HKD",
                        executed_fx_rate=Decimal("0.0525"),
                        fx_fee_amount=Decimal("2.5"),
                        fx_fee_currency="HKD",
                        fx_rate_source="statement",
                        reference_fx_rate=Decimal("0.0535"),
                        reference_fx_rate_source="fx_rates",
                        fx_gain_loss_amount=Decimal("-1.68"),
                        fx_gain_loss_currency="HKD",
                    )
                ],
                1,
            )

        async def get_reporting_currency(self) -> str:
            return "HKD"

    monkeypatch.setattr(transactions, "_get_repo", lambda: _Repo(), raising=False)

    class _LedgerContext:
        async def get_reporting_currency(self) -> str:
            return "HKD"

    monkeypatch.setattr(transactions, "_get_ledger_repo", lambda: _LedgerContext())

    async def _convert(_self, rows):
        return [amount for amount, _currency, _date in rows]

    monkeypatch.setattr(
        LedgerAnalyticsRepository, "convert_projection_amounts_to_base", _convert
    )
    client = TestClient(_transactions_app())

    response = client.get(
        "/transactions/list",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    tx = body["transactions"][0]
    assert tx["journal_entry_id"] == "journal-1"
    assert tx["entry_kind"] == "foreign_purchase"
    assert tx["subscription_id"] == "sub-1"
    assert tx["subscription_name"] == "Claude Pro"
    assert (
        tx["subscription_source_url"]
        == "https://apps.apple.com/us/app/claude-by-anthropic/id6473753684"
    )
    assert tx["subscription_icon_key"] == "claude"
    assert tx["subscription_icon_url"] == "https://cdn.example.test/claude.png"
    assert tx["original_currency"] == "JPY"
    assert tx["settled_currency"] == "HKD"
    assert tx["executed_fx_rate"] == 0.0525
    assert tx["fx_fee_amount"] == 2.5
    assert tx["reference_fx_rate"] == 0.0535
    assert tx["reference_fx_rate_source"] == "fx_rates"
    assert tx["fx_gain_loss_amount"] == -1.68
    assert tx["fx_gain_loss_currency"] == "HKD"
