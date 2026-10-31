from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import StatementError

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.reconciliation import (
    AccountReconciliationService,
    ReconciliationError,
    ReconciliationIdempotencyConflictError,
    reconciliation_row_to_dict,
)
from vestry.ledger.business_date import actor_timezone_scope, ledger_business_date
from vestry.presentation.dependencies.auth import get_current_user
from vestry.presentation.dependencies.ledger import get_account_reconciliation_service
from vestry.presentation.routers.accounts import (
    reconcile_account_target_balance,
    router,
)
from vestry.presentation.schemas.reconciliations import TargetBalanceReconcileRequest


def _account(*, currency: str = "HKD") -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        ledger_id=uuid4(),
        currency=currency,
    )


@pytest.fixture
def reconciliation_http_client():
    service = AsyncMock()
    app = FastAPI()
    app.include_router(router, prefix="/accounts")

    async def current_user():
        with actor_timezone_scope("America/Los_Angeles"):
            yield

    app.dependency_overrides[get_current_user] = current_user
    app.dependency_overrides[get_account_reconciliation_service] = lambda: service
    with TestClient(app) as client:
        yield client, service


def _reconciliation_payload() -> dict[str, str]:
    return {
        "target_balance": "100.00",
        "currency": "HKD",
        "expected_current_balance": "90.00",
        "idempotency_key": "reconcile-0001",
    }


@pytest.mark.parametrize("idempotent_retry", [False, True])
def test_reconciliation_http_returns_actual_service_decimal_strings(
    reconciliation_http_client, idempotent_retry
):
    client, service = reconciliation_http_client
    row = _reconciliation_row(_account())
    service.apply_target_balance.return_value = {
        "reconciliation": reconciliation_row_to_dict(row),
        "idempotent_retry": idempotent_retry,
    }
    response = client.post(
        f"/accounts/{row.account_id}/reconciliations/target-balance",
        json=_reconciliation_payload(),
    )
    assert response.status_code == 200
    assert response.json()["reconciliation"]["balance_before"] == "90.00"
    assert response.json()["reconciliation"]["difference_amount"] == "10.00"
    assert response.json()["idempotent_retry"] is idempotent_retry


@pytest.mark.parametrize("explicit_date", [None, "2025-12-20"])
def test_reconciliation_http_uses_actor_date_unless_explicit(
    reconciliation_http_client, monkeypatch, explicit_date
) -> None:
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 1, 1, 1, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr("vestry.ledger.business_date.datetime", FixedDateTime)
    client, service = reconciliation_http_client
    service.apply_target_balance.side_effect = ReconciliationError("Account not found")
    payload = _reconciliation_payload()
    if explicit_date is not None:
        payload["date"] = explicit_date

    response = client.post(
        f"/accounts/{uuid4()}/reconciliations/target-balance", json=payload
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "Account not found"}
    assert service.apply_target_balance.await_args.kwargs["transaction_date"] == (
        date.fromisoformat(explicit_date) if explicit_date else date(2025, 12, 31)
    )


@pytest.mark.parametrize(
    "failure",
    [
        RuntimeError("private-provider-credential"),
        StatementError(
            "database rejected private statement",
            "INSERT INTO private_ledger VALUES (:secret)",
            {"secret": "private-ledger-value"},
            RuntimeError("internal database error"),
        ),
    ],
)
def test_reconciliation_http_hides_unexpected_error_details(
    reconciliation_http_client, failure
) -> None:
    client, service = reconciliation_http_client
    service.apply_target_balance.side_effect = failure

    response = client.post(
        f"/accounts/{uuid4()}/reconciliations/target-balance",
        json=_reconciliation_payload(),
    )

    assert response.status_code == 502
    assert response.json() == {
        "detail": "Unable to reconcile account balance. Please try again later."
    }


def _reconciliation_row(
    account: SimpleNamespace,
    *,
    target_balance: Decimal = Decimal("100.00"),
    balance_before: Decimal = Decimal("90.00"),
    currency: str | None = None,
    notes: str | None = "Balance correction",
    trigger_source: str = "account_detail_inline_edit",
) -> SimpleNamespace:
    transaction_date = ledger_business_date()
    request_payload = {
        "account_id": str(account.id),
        "currency": currency or account.currency,
        "transaction_date": transaction_date.isoformat(),
        "notes": notes.strip() if notes else None,
        "trigger_source": trigger_source.strip(),
        "request_kind": "target_balance",
        "target_balance": format(target_balance, "f"),
        "expected_current_balance": format(balance_before, "f"),
        "expected_source_revision": None,
    }
    return SimpleNamespace(
        id=uuid4(),
        ledger_id=account.ledger_id,
        account_id=account.id,
        currency=currency or account.currency,
        balance_before=balance_before,
        target_balance=target_balance,
        difference_amount=target_balance - balance_before,
        balance_after=target_balance,
        correction_transaction_id=uuid4(),
        idempotency_key="reconcile-0001",
        request_kind="target_balance",
        transaction_date=transaction_date,
        request_payload=request_payload,
        status="posted",
        notes=notes,
        trigger_source=trigger_source,
        created_at=datetime.now(UTC),
    )


@pytest.mark.asyncio
async def test_apply_target_balance_reuses_caller_transaction(monkeypatch):
    service = AccountReconciliationService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    session = object()
    expected = {"reconciliation": {"id": "rec-1"}, "idempotent_retry": False}
    batch = AsyncMock(return_value=[expected])
    monkeypatch.setattr(service, "apply_target_balances", batch)
    result = await service.apply_target_balance(
        account_id=str(uuid4()),
        target_balance="100.00",
        currency="HKD",
        expected_current_balance="90.00",
        idempotency_key="reconcile-0001",
        transaction_date=date(2026, 7, 18),
        session=session,
    )
    assert result == expected
    assert batch.await_args.kwargs["session"] is session
    assert batch.await_args.args[0][0]["transaction_date"] == date(2026, 7, 18)


@pytest.mark.asyncio
async def test_target_balance_snapshot_uses_canonical_effective_balance(
    monkeypatch,
) -> None:
    account = _account(currency="KWD")
    account.name = "Daily account"
    account.type = "asset"
    service = AccountReconciliationService(
        owner_user_id="actor-1",
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    monkeypatch.setattr(service, "_load_user_account", AsyncMock(return_value=account))
    monkeypatch.setattr(
        service,
        "_effective_current_balance",
        AsyncMock(return_value=Decimal("90.123")),
    )

    snapshot = await service.get_target_balance_snapshot(
        account_id=str(account.id),
        session=object(),
    )

    assert snapshot.ledger_id == str(account.ledger_id)
    assert snapshot.account_id == str(account.id)
    assert snapshot.account_name == "Daily account"
    assert snapshot.account_type == "asset"
    assert snapshot.currency == "KWD"
    assert snapshot.current_balance == "90.123"
    assert len(snapshot.source_revision) == 64


@pytest.fixture
def reconciliation_service():
    return AccountReconciliationService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )


def canonical(service, account, **changes):
    fields = {
        "target_balance": "100.00",
        "currency": account.currency,
        "expected_current_balance": "90.00",
        "idempotency_key": "reconcile-0001",
        "notes": "Balance correction",
        "trigger_source": "account_detail_inline_edit",
        **changes,
    }
    return service._canonicalize_target_balance_request(account=account, **fields)


def test_reconciliation_rejects_changed_source_snapshot_before_write(
    reconciliation_service,
):
    account = _account()
    account.name, account.type = "Daily account", "asset"
    request = canonical(
        reconciliation_service, account, expected_source_revision="0" * 64
    )
    with pytest.raises(ReconciliationError, match="snapshot changed"):
        reconciliation_service._resolve_reconciliation(
            account=account, canonical=request, current_effective=Decimal("90.00")
        )


def test_reconciliation_replays_only_matching_normalized_content(
    reconciliation_service,
):
    account = _account(currency="KWD")
    existing = _reconciliation_row(
        account, target_balance=Decimal("100.123"), balance_before=Decimal("90.123")
    )
    request = canonical(
        reconciliation_service,
        account,
        target_balance="100.123",
        expected_current_balance="90.123",
        currency="kwd",
        idempotency_key=" reconcile-0001 ",
        notes=" Balance correction ",
        trigger_source=" account_detail_inline_edit ",
    )
    result = reconciliation_service._idempotent_replay(existing, canonical=request)
    assert result["idempotent_retry"] is True
    assert result["reconciliation"]["id"] == str(existing.id)


@pytest.mark.parametrize(
    ("changed", "value"),
    [
        ("account_id", "different"),
        ("target_balance", "101.00"),
        ("currency", "USD"),
        ("expected_current_balance", "91.00"),
        ("notes", "different note"),
        ("trigger_source", "credit_card_statement_payment"),
        ("transaction_date", "2026-08-20"),
    ],
)
def test_reconciliation_rejects_same_key_with_different_payload(
    reconciliation_service, changed, value
):
    account = _account()
    existing = _reconciliation_row(account)
    if changed == "account_id":
        request = canonical(reconciliation_service, _account())
    else:
        request = canonical(reconciliation_service, account, **{changed: value})
    with pytest.raises(
        ReconciliationIdempotencyConflictError, match="different payload"
    ):
        reconciliation_service._idempotent_replay(existing, canonical=request)


def test_reconciliation_rejects_cross_intent_idempotency_replay(reconciliation_service):
    account = _account()
    existing = _reconciliation_row(account)
    request = reconciliation_service._canonicalize_balance_correction_request(
        account=account,
        difference_amount="10.00",
        currency="HKD",
        idempotency_key="reconcile-0001",
        transaction_date=None,
        notes="Balance correction",
        trigger_source="account_detail_inline_edit",
    )
    with pytest.raises(ReconciliationIdempotencyConflictError):
        reconciliation_service._idempotent_replay(existing, canonical=request)


def test_reconciliation_rejects_invalid_currency_precision(reconciliation_service):
    with pytest.raises(ReconciliationError, match="JPY supports 0 minor units"):
        canonical(
            reconciliation_service, _account(currency="JPY"), target_balance="100.1"
        )


def test_native_reconciliation_has_no_generated_idempotency_identity(
    reconciliation_service,
):
    request = canonical(reconciliation_service, _account(), idempotency_key=None)
    assert request.metadata.idempotency_key is None
    assert (
        "request_fingerprint"
        not in reconciliation_service._canonical_request_payload(request)
    )


@pytest.mark.asyncio
async def test_reconciliation_router_maps_idempotency_conflict_to_http_409() -> None:
    service = AsyncMock()
    service.apply_target_balance.side_effect = ReconciliationIdempotencyConflictError(
        "idempotency_key was already used with a different payload"
    )
    request = TargetBalanceReconcileRequest(
        target_balance="100.00",
        currency="HKD",
        expected_current_balance="90.00",
        idempotency_key="reconcile-0001",
    )

    with pytest.raises(HTTPException) as exc_info:
        await reconcile_account_target_balance(
            request=request,
            svc=service,
            account_id=str(uuid4()),
        )

    assert exc_info.value.status_code == 409
    assert "different payload" in str(exc_info.value.detail)
    assert (
        service.apply_target_balance.await_args.kwargs["transaction_date"]
        == request.date
    )
