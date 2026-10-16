from contextlib import AbstractAsyncContextManager
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError, StatementError

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.reconciliation import (
    AccountReconciliationService,
    ReconciliationError,
    ReconciliationIdempotencyConflictError,
    reconciliation_row_to_dict,
)
from vestry.attribution.scope import scope_fingerprint
from vestry.ledger.business_date import actor_timezone_scope, ledger_business_date
from vestry.presentation.dependencies.auth import get_current_user
from vestry.presentation.dependencies.ledger import get_account_reconciliation_service
from vestry.presentation.routers.accounts import (
    reconcile_account_target_balance,
    router,
)
from vestry.presentation.schemas.reconciliations import TargetBalanceReconcileRequest


class _NestedTransaction(AbstractAsyncContextManager[None]):
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_exc_info: object) -> None:
        return None


class _SessionWithSavepoint:
    def begin_nested(self) -> _NestedTransaction:
        return _NestedTransaction()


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
        request_fingerprint=scope_fingerprint(request_payload),
        status="posted",
        notes=notes,
        trigger_source=trigger_source,
        created_at=datetime.now(UTC),
    )


@pytest.mark.asyncio
async def test_apply_target_balance_reuses_caller_transaction(monkeypatch) -> None:
    service = AccountReconciliationService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    session = object()
    expected = {"reconciliation": {"id": "rec-1"}, "idempotent_retry": False}
    apply_in_session = AsyncMock(return_value=expected)
    monkeypatch.setattr(service, "_apply_target_balance_in_session", apply_in_session)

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
    assert apply_in_session.await_args.kwargs["session"] is session
    assert apply_in_session.await_args.kwargs["transaction_date"] == date(2026, 7, 18)


@pytest.mark.asyncio
async def test_reconciliation_uses_shared_account_write_lock(monkeypatch) -> None:
    account = _account()
    shared_lock = AsyncMock(return_value={account.id: account})
    monkeypatch.setattr(
        "vestry.application.services.reconciliation.lock_ledger_accounts_for_write",
        shared_lock,
    )

    class _Session:
        def __init__(self) -> None:
            self.statement = None

        async def scalar(self, statement):
            self.statement = statement
            return account

    service = AccountReconciliationService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    session = _Session()

    loaded = await service._load_user_account(session, str(account.id), for_update=True)

    assert loaded is account
    shared_lock.assert_awaited_once_with(
        session,
        ledger_id=account.ledger_id,
        account_ids=[account.id],
    )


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


@pytest.mark.asyncio
async def test_reconciliation_rejects_changed_source_snapshot_before_write(
    monkeypatch,
) -> None:
    account = _account(currency="HKD")
    account.name = "Daily account"
    account.type = "asset"
    service = AccountReconciliationService(
        owner_user_id="actor-1",
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    monkeypatch.setattr(service, "_load_user_account", AsyncMock(return_value=account))
    monkeypatch.setattr(
        service,
        "_load_idempotent_reconciliation",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        service,
        "_effective_current_balance",
        AsyncMock(return_value=Decimal("90.00")),
    )

    with pytest.raises(ReconciliationError, match="snapshot changed"):
        await service.apply_target_balance(
            account_id=str(account.id),
            target_balance="100.00",
            currency="HKD",
            expected_current_balance="90.00",
            expected_source_revision="0" * 64,
            expected_ledger_id=str(account.ledger_id),
            idempotency_key="reconcile-0001",
            transaction_date=date(2026, 8, 9),
            trigger_source="chat_account_reconciliation",
            session=_SessionWithSavepoint(),
        )


@pytest.mark.asyncio
async def test_reconciliation_replays_only_a_canonical_matching_request(
    monkeypatch,
) -> None:
    service = AccountReconciliationService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    account = _account(currency="KWD")
    existing = _reconciliation_row(
        account,
        target_balance=Decimal("100.123"),
        balance_before=Decimal("90.123"),
        currency="KWD",
        notes="Balance correction",
    )
    monkeypatch.setattr(service, "_load_user_account", AsyncMock(return_value=account))
    monkeypatch.setattr(
        service,
        "_load_idempotent_reconciliation",
        AsyncMock(return_value=existing),
    )

    result = await service._apply_target_balance_in_session(
        session=object(),
        account_id=str(account.id),
        target_balance="100.123",
        currency="kwd",
        expected_current_balance="90.123",
        idempotency_key=" reconcile-0001 ",
        notes=" Balance correction ",
        trigger_source=" account_detail_inline_edit ",
    )

    assert result["idempotent_retry"] is True
    assert result["reconciliation"]["id"] == str(existing.id)


@pytest.mark.asyncio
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
async def test_reconciliation_rejects_same_key_with_different_payload(
    monkeypatch,
    changed: str,
    value: str,
) -> None:
    service = AccountReconciliationService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    account = _account()
    request_account = account
    existing = _reconciliation_row(account)
    kwargs = {
        "account_id": str(account.id),
        "target_balance": "100.00",
        "currency": "HKD",
        "expected_current_balance": "90.00",
        "idempotency_key": "reconcile-0001",
        "notes": "Balance correction",
        "trigger_source": "account_detail_inline_edit",
    }
    if changed == "account_id":
        request_account = _account()
        request_account.ledger_id = account.ledger_id
        kwargs[changed] = str(request_account.id)
    else:
        kwargs[changed] = value
    monkeypatch.setattr(
        service,
        "_load_user_account",
        AsyncMock(return_value=request_account),
    )
    monkeypatch.setattr(
        service,
        "_load_idempotent_reconciliation",
        AsyncMock(return_value=existing),
    )

    with pytest.raises(
        ReconciliationIdempotencyConflictError,
        match="different payload",
    ):
        await service._apply_target_balance_in_session(session=object(), **kwargs)


@pytest.mark.asyncio
async def test_reconciliation_rejects_cross_intent_idempotency_replay(
    monkeypatch,
) -> None:
    service = AccountReconciliationService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    account = _account()
    existing = _reconciliation_row(account)
    monkeypatch.setattr(service, "_load_user_account", AsyncMock(return_value=account))
    monkeypatch.setattr(
        service,
        "_load_idempotent_reconciliation",
        AsyncMock(return_value=existing),
    )

    with pytest.raises(ReconciliationIdempotencyConflictError):
        await service._apply_balance_correction_in_session(
            session=object(),
            account_id=str(account.id),
            difference_amount="10.00",
            currency="HKD",
            idempotency_key="reconcile-0001",
            transaction_date=None,
            notes="Balance correction",
            trigger_source="account_detail_inline_edit",
        )


@pytest.mark.asyncio
async def test_reconciliation_rejects_invalid_service_currency_precision(
    monkeypatch,
) -> None:
    service = AccountReconciliationService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    account = _account(currency="JPY")
    monkeypatch.setattr(service, "_load_user_account", AsyncMock(return_value=account))

    with pytest.raises(ReconciliationError, match="JPY supports 0 minor units"):
        await service._apply_target_balance_in_session(
            session=object(),
            account_id=str(account.id),
            target_balance="100.1",
            currency="JPY",
            expected_current_balance="90",
            idempotency_key="reconcile-0001",
            notes=None,
            trigger_source="account_detail_inline_edit",
        )


@pytest.mark.asyncio
async def test_reconciliation_unique_race_reloads_and_compares_the_winner(
    monkeypatch,
) -> None:
    service = AccountReconciliationService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    account = _account()
    winner = _reconciliation_row(account)
    monkeypatch.setattr(service, "_load_user_account", AsyncMock(return_value=account))
    monkeypatch.setattr(
        service,
        "_effective_current_balance",
        AsyncMock(return_value=Decimal("90.00")),
    )
    load_existing = AsyncMock(side_effect=[None, winner])
    monkeypatch.setattr(service, "_load_idempotent_reconciliation", load_existing)
    monkeypatch.setattr(
        service,
        "_post_reconciliation",
        AsyncMock(
            side_effect=IntegrityError(
                "INSERT INTO account_reconciliations",
                {},
                RuntimeError("unique violation"),
            )
        ),
    )

    result = await service._apply_target_balance_in_session(
        session=_SessionWithSavepoint(),
        account_id=str(account.id),
        target_balance="100.00",
        currency="HKD",
        expected_current_balance="90.00",
        idempotency_key="reconcile-0001",
        notes="Balance correction",
        trigger_source="account_detail_inline_edit",
    )

    assert result["idempotent_retry"] is True
    assert result["reconciliation"]["id"] == str(winner.id)
    assert load_existing.await_count == 2


@pytest.mark.asyncio
async def test_reconciliation_fails_closed_when_correction_misses_target(
    monkeypatch,
) -> None:
    account = _account()
    account.type = "asset"
    service = AccountReconciliationService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    session = SimpleNamespace(add=lambda _row: None, flush=AsyncMock())
    transaction_module = SimpleNamespace(
        create=AsyncMock(
            return_value={
                "success": True,
                "transaction": {"id": str(uuid4())},
            }
        )
    )
    monkeypatch.setattr(
        service,
        "_effective_current_balance",
        AsyncMock(side_effect=[Decimal("90.00"), Decimal("99.00")]),
    )
    monkeypatch.setattr(
        "vestry.application.services.reconciliation.ensure_reconciliation_contra_account",
        AsyncMock(return_value=SimpleNamespace(id=uuid4())),
    )
    monkeypatch.setattr(
        "vestry.application.services.reconciliation.LedgerTransactionModule",
        lambda **_kwargs: transaction_module,
    )
    canonical = service._canonicalize_target_balance_request(
        account=account,
        target_balance="100.00",
        currency="HKD",
        expected_current_balance="90.00",
        idempotency_key="reconcile-0001",
        notes=None,
        trigger_source="account_detail_inline_edit",
    )
    monkeypatch.setattr(
        service,
        "_load_idempotent_reconciliation",
        AsyncMock(return_value=None),
    )

    with pytest.raises(ReconciliationError, match="did not reach"):
        await service._execute_reconciliation(
            session=session,
            account=account,
            canonical=canonical,
        )

    session.flush.assert_not_awaited()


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
