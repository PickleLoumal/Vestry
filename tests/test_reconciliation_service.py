from contextlib import AbstractAsyncContextManager
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from vestry.application.services.reconciliation import (
    AccountReconciliationService,
    ReconciliationError,
    ReconciliationIdempotencyConflictError,
)
from vestry.presentation.routers.accounts import reconcile_account_target_balance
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


def _reconciliation_row(
    account: SimpleNamespace,
    *,
    target_balance: Decimal = Decimal("100.00"),
    balance_before: Decimal = Decimal("90.00"),
    currency: str | None = None,
    notes: str | None = "Balance correction",
    trigger_source: str = "account_detail_inline_edit",
) -> SimpleNamespace:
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
        status="posted",
        notes=notes,
        trigger_source=trigger_source,
        created_at=datetime.now(timezone.utc),
    )


@pytest.mark.asyncio
async def test_apply_target_balance_reuses_caller_transaction(monkeypatch) -> None:
    service = AccountReconciliationService()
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
async def test_reconciliation_loads_account_with_row_lock() -> None:
    class _Session:
        def __init__(self) -> None:
            self.statement = None

        async def scalar(self, statement):
            self.statement = statement
            return None

    service = AccountReconciliationService()
    session = _Session()

    await service._load_user_account(session, str(uuid4()), for_update=True)

    assert "FOR UPDATE" in str(session.statement)


@pytest.mark.asyncio
async def test_target_balance_snapshot_uses_canonical_effective_balance(
    monkeypatch,
) -> None:
    account = _account(currency="KWD")
    account.name = "Daily account"
    account.type = "asset"
    service = AccountReconciliationService(owner_user_id="actor-1")
    monkeypatch.setattr(service, "_load_user_account", AsyncMock(return_value=account))
    monkeypatch.setattr(
        "vestry.application.services.reconciliation.compute_single_account_balance",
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
    service = AccountReconciliationService(owner_user_id="actor-1")
    monkeypatch.setattr(service, "_load_user_account", AsyncMock(return_value=account))
    monkeypatch.setattr(
        service,
        "_load_idempotent_reconciliation",
        AsyncMock(return_value=None),
    )
    monkeypatch.setattr(
        "vestry.application.services.reconciliation.compute_single_account_balance",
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
    service = AccountReconciliationService()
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
    ],
)
async def test_reconciliation_rejects_same_key_with_different_payload(
    monkeypatch,
    changed: str,
    value: str,
) -> None:
    service = AccountReconciliationService()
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
async def test_reconciliation_rejects_invalid_service_currency_precision(
    monkeypatch,
) -> None:
    service = AccountReconciliationService()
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
    service = AccountReconciliationService()
    account = _account()
    winner = _reconciliation_row(account)
    monkeypatch.setattr(service, "_load_user_account", AsyncMock(return_value=account))
    load_existing = AsyncMock(side_effect=[None, winner])
    monkeypatch.setattr(service, "_load_idempotent_reconciliation", load_existing)
    monkeypatch.setattr(
        service,
        "_create_reconciliation",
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
    service = AccountReconciliationService()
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
        "vestry.application.services.reconciliation.compute_single_account_balance",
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
    canonical = service._canonicalize_request(
        account=account,
        target_balance="100.00",
        currency="HKD",
        expected_current_balance="90.00",
        idempotency_key="reconcile-0001",
        notes=None,
        trigger_source="account_detail_inline_edit",
    )

    with pytest.raises(ReconciliationError, match="did not reach"):
        await service._create_reconciliation(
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
