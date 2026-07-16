from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

import vestry.ledger.repositories.goal as goal_repository_module
from vestry.application.services.transaction_write import TransactionWriteService
from vestry.ledger.models import (
    AccountModel,
    GoalFundingSourceModel,
    GoalModel,
    GoalSavingsProfileModel,
    TransactionModel,
)
from vestry.ledger.repositories.goal import LedgerGoalRepository


def _account(
    *,
    ledger_id: UUID,
    name: str,
    currency: str,
    is_system: bool = False,
    system_purpose: str | None = None,
) -> AccountModel:
    return AccountModel(
        id=uuid4(),
        ledger_id=ledger_id,
        name=name,
        type="asset",
        subtype="goal_savings" if is_system else "bank",
        currency=currency,
        opening_balance=Decimal("0"),
        include_in_net_worth=True,
        is_system=is_system,
        system_purpose=system_purpose,
    )


def _savings_goal(*, ledger_id: UUID) -> GoalModel:
    now = datetime(2026, 7, 16, tzinfo=timezone.utc)
    return GoalModel(
        id=uuid4(),
        ledger_id=ledger_id,
        title="Emergency fund",
        template_id="savings_goal",
        kind="savings",
        status="active",
        priority="standard",
        scope_type="ledger",
        scope_ref_id=None,
        scope_value=None,
        primary_metric=None,
        guardrails=[],
        target_date=None,
        metadata_json={},
        created_at=now,
        updated_at=now,
    )


class _NoFxService:
    async def get_rate(self, *_args, **_kwargs):
        raise AssertionError("an explicit or same-currency transfer must not quote FX")


class _ScalarRows:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def scalars(self) -> _ScalarRows:
        return self

    def all(self) -> list[object]:
        return self._rows


@pytest.mark.parametrize(
    "payload",
    [
        {"fx_fee_amount": Decimal("1.00")},
        {"fx_fee_currency": "HKD"},
    ],
)
def test_goal_repository_requires_complete_fx_fee_money_pair(
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValueError, match="must be provided together"):
        LedgerGoalRepository()._validate_fx_fee_pair(payload)


@pytest.mark.asyncio
async def test_transfer_settlement_same_currency_does_not_quote_fx(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    source = _account(
        ledger_id=ledger_id,
        name="Main account",
        currency="HKD",
    )
    destination = _account(
        ledger_id=ledger_id,
        name="Emergency fund",
        currency="HKD",
        is_system=True,
        system_purpose="goal_savings",
    )
    monkeypatch.setattr(
        goal_repository_module,
        "LedgerFxService",
        _NoFxService,
    )

    result = await LedgerGoalRepository()._with_transfer_settlement(
        session=object(),
        ledger_id=ledger_id,
        payload={
            "amount": Decimal("1000.00"),
            "currency": "USD",
            "date": "2026-07-16",
        },
        source_account=source,
        destination_account=destination,
    )

    assert result["currency"] == "HKD"
    assert "settled_amount" not in result
    assert "settled_currency" not in result
    assert "executed_fx_rate" not in result


@pytest.mark.asyncio
async def test_archive_transfer_settlement_uses_system_rate_for_destination_amount(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    source = _account(
        ledger_id=ledger_id,
        name="Main account",
        currency="HKD",
    )
    destination = _account(
        ledger_id=ledger_id,
        name="USD Goal",
        currency="USD",
        is_system=True,
        system_purpose="goal_savings",
    )
    calls: list[tuple[str, str, date, object, UUID]] = []

    class _SystemFxService:
        async def get_rate(
            self,
            source_currency,
            destination_currency,
            *,
            as_of,
            session,
            ledger_id,
        ):
            calls.append(
                (
                    source_currency,
                    destination_currency,
                    as_of,
                    session,
                    ledger_id,
                )
            )
            return Decimal("0.12855")

    monkeypatch.setattr(
        goal_repository_module,
        "LedgerFxService",
        _SystemFxService,
    )
    session = object()

    result = await LedgerGoalRepository()._with_transfer_settlement(
        session=session,
        ledger_id=ledger_id,
        payload={
            "amount": Decimal("1000.00"),
            "date": "2026-07-16",
        },
        source_account=source,
        destination_account=destination,
        allow_system_quote=True,
    )

    assert calls == [("HKD", "USD", date(2026, 7, 16), session, ledger_id)]
    assert result["currency"] == "HKD"
    assert result["settled_amount"] == Decimal("128.55")
    assert result["settled_currency"] == "USD"
    assert result["executed_fx_rate"] == Decimal("0.12855")
    assert result["fx_rate_source"] == "fx_rates"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("override", "expected_settled", "expected_rate", "expected_source"),
    [
        (
            {
                "settled_amount": Decimal("130.00"),
                "executed_fx_rate": Decimal("0.13"),
            },
            Decimal("130.00"),
            Decimal("0.13"),
            "actual_received_amount",
        ),
        (
            {"settled_amount": Decimal("127.89")},
            Decimal("127.89"),
            None,
            "actual_received_amount",
        ),
    ],
)
async def test_transfer_settlement_honors_explicit_fx_override_without_quote(
    monkeypatch,
    override: dict[str, Decimal],
    expected_settled: Decimal,
    expected_rate: Decimal | None,
    expected_source: str,
) -> None:
    ledger_id = uuid4()
    source = _account(
        ledger_id=ledger_id,
        name="Main account",
        currency="HKD",
    )
    destination = _account(
        ledger_id=ledger_id,
        name="USD Goal",
        currency="USD",
        is_system=True,
        system_purpose="goal_savings",
    )
    monkeypatch.setattr(
        goal_repository_module,
        "LedgerFxService",
        _NoFxService,
    )

    result = await LedgerGoalRepository()._with_transfer_settlement(
        session=object(),
        ledger_id=ledger_id,
        payload={
            "amount": Decimal("1000.00"),
            "date": "2026-07-16",
            **override,
        },
        source_account=source,
        destination_account=destination,
    )

    assert result["settled_amount"] == expected_settled
    assert result.get("executed_fx_rate") == expected_rate
    assert result["settled_currency"] == "USD"
    assert result["fx_rate_source"] == expected_source


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"amount": Decimal("1000.00"), "date": "2026-07-16"},
        {
            "amount": Decimal("1000.00"),
            "date": "2026-07-16",
            "executed_fx_rate": Decimal("0.13"),
        },
    ],
)
async def test_cross_currency_goal_write_requires_explicit_settled_amount(
    payload: dict[str, Decimal | str],
) -> None:
    ledger_id = uuid4()
    source = _account(ledger_id=ledger_id, name="Main account", currency="HKD")
    destination = _account(
        ledger_id=ledger_id,
        name="USD Goal",
        currency="USD",
        is_system=True,
        system_purpose="goal_savings",
    )

    with pytest.raises(ValueError, match="explicit settled_amount"):
        await LedgerGoalRepository()._with_transfer_settlement(
            session=object(),
            ledger_id=ledger_id,
            payload=payload,
            source_account=source,
            destination_account=destination,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("destination_currency", "settled_amount", "error"),
    [
        ("JPY", Decimal("19.5"), "JPY supports 0 minor units"),
        ("KWD", Decimal("1.2345"), "KWD supports 3 minor units"),
    ],
)
async def test_goal_settlement_enforces_destination_currency_precision(
    destination_currency: str,
    settled_amount: Decimal,
    error: str,
) -> None:
    ledger_id = uuid4()
    source = _account(ledger_id=ledger_id, name="Main account", currency="HKD")
    destination = _account(
        ledger_id=ledger_id,
        name="FX Goal",
        currency=destination_currency,
        is_system=True,
        system_purpose="goal_savings",
    )

    with pytest.raises(ValueError, match=error):
        await LedgerGoalRepository()._with_transfer_settlement(
            session=object(),
            ledger_id=ledger_id,
            payload={
                "amount": Decimal("1000.00"),
                "settled_amount": settled_amount,
            },
            source_account=source,
            destination_account=destination,
        )


@pytest.mark.asyncio
async def test_goal_transfer_replay_uses_posted_result_before_date_or_fx_regeneration(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    goal = _savings_goal(ledger_id=ledger_id)
    source_id = uuid4()
    destination_id = uuid4()
    row = TransactionModel(
        id=uuid4(),
        ledger_id=ledger_id,
        account_id=source_id,
        counter_account_id=destination_id,
        amount=Decimal("1000.00"),
        currency="HKD",
        type="transfer",
        date=date(2026, 7, 15),
        description="Contribution to Goal",
        tags=[],
        source_type="goal",
        source_id=str(goal.id),
        idempotency_key="goal-replay-stable-1",
        exclude_from_budget=True,
        exclude_from_ei=True,
    )

    class _Session:
        async def scalar(self, _statement):
            return row

    posted = {
        "settled_amount": 128.55,
        "executed_fx_rate": 0.12855,
        "fx_fee_amount": None,
        "fx_fee_currency": None,
    }
    build_response = AsyncMock(
        return_value={"success": True, "transaction": posted}
    )
    monkeypatch.setattr(TransactionWriteService, "_build_response", build_response)

    result = await LedgerGoalRepository()._replay_goal_transfer_if_exists(
        session=_Session(),
        ledger_id=ledger_id,
        idempotency_key="goal-replay-stable-1",
        goal=goal,
        source_account_id=str(source_id),
        destination_account_id=str(destination_id),
        amount=Decimal("1000.00"),
        payload={
            "amount": Decimal("1000.00"),
            "settled_amount": Decimal("128.55"),
        },
    )

    assert result is not None
    assert result["idempotent_replay"] is True
    assert result["transaction"] == posted
    build_response.assert_awaited_once()


@pytest.mark.asyncio
async def test_goal_transfer_replay_rejects_changed_fx_fee_presence(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    goal = _savings_goal(ledger_id=ledger_id)
    source_id = uuid4()
    destination_id = uuid4()
    row = TransactionModel(
        id=uuid4(),
        ledger_id=ledger_id,
        account_id=source_id,
        counter_account_id=destination_id,
        amount=Decimal("1000.00"),
        currency="HKD",
        type="transfer",
        date=date(2026, 7, 15),
        description="Contribution to Goal",
        tags=[],
        source_type="goal",
        source_id=str(goal.id),
        idempotency_key="goal-replay-fee-stable-1",
        exclude_from_budget=True,
        exclude_from_ei=True,
    )

    class _Session:
        async def scalar(self, _statement):
            return row

    monkeypatch.setattr(
        TransactionWriteService,
        "_build_response",
        AsyncMock(
            return_value={
                "transaction": {
                    "settled_amount": 128.55,
                    "executed_fx_rate": 0.12855,
                    "fx_fee_amount": 1.0,
                    "fx_fee_currency": "HKD",
                }
            }
        ),
    )

    with pytest.raises(ValueError, match="different FX fee"):
        await LedgerGoalRepository()._replay_goal_transfer_if_exists(
            session=_Session(),
            ledger_id=ledger_id,
            idempotency_key="goal-replay-fee-stable-1",
            goal=goal,
            source_account_id=str(source_id),
            destination_account_id=str(destination_id),
            amount=Decimal("1000.00"),
            payload={
                "amount": Decimal("1000.00"),
                "settled_amount": Decimal("128.55"),
            },
        )


@pytest.mark.asyncio
async def test_virtual_contribution_tracks_settled_provenance_once_on_replay(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    goal = _savings_goal(ledger_id=ledger_id)
    source = _account(
        ledger_id=ledger_id,
        name="Main account",
        currency="HKD",
    )
    funding_account = _account(
        ledger_id=ledger_id,
        name="USD Goal",
        currency="USD",
        is_system=True,
        system_purpose="goal_savings",
    )

    class _Session:
        def __init__(self) -> None:
            self.source_row: GoalFundingSourceModel | None = None
            self.added: list[GoalFundingSourceModel] = []

        async def get(self, model, row_id, **kwargs):
            assert model is AccountModel
            assert row_id == source.id
            assert kwargs == {"with_for_update": True}
            return source

        async def scalar(self, _statement):
            return self.source_row

        def add(self, row) -> None:
            assert isinstance(row, GoalFundingSourceModel)
            row.id = uuid4()
            self.source_row = row
            self.added.append(row)

        async def flush(self) -> None:
            return None

    session = _Session()
    write_results = iter(
        [
            {
                "transaction": {
                    "id": str(uuid4()),
                    "settled_amount": Decimal("128.55"),
                }
            },
            {
                "idempotent_replay": True,
                "transaction": {
                    "id": str(uuid4()),
                    "settled_amount": Decimal("128.55"),
                },
            },
        ]
    )

    async def _create_transaction(_self, _payload, *, session, ledger_id):
        assert session is not None
        assert ledger_id == goal.ledger_id
        return next(write_results)

    monkeypatch.setattr(
        TransactionWriteService,
        "create_transaction",
        _create_transaction,
    )
    monkeypatch.setattr(
        goal_repository_module,
        "LedgerFxService",
        _NoFxService,
    )
    monkeypatch.setattr(
        goal_repository_module,
        "compute_account_balances",
        AsyncMock(return_value={source.id: Decimal("5000.00")}),
    )
    repo = LedgerGoalRepository()
    payload = {
        "source_account_id": str(source.id),
        "amount": Decimal("1000.00"),
        "settled_amount": Decimal("128.55"),
    }

    await repo._post_contribution_in_session(
        session=session,
        ledger_id=ledger_id,
        goal=goal,
        funding_account=funding_account,
        payload=payload,
        idempotency_key="goal-contribution-1",
    )
    await repo._post_contribution_in_session(
        session=session,
        ledger_id=ledger_id,
        goal=goal,
        funding_account=funding_account,
        payload=payload,
        idempotency_key="goal-contribution-1",
    )

    assert len(session.added) == 1
    assert session.source_row is not None
    assert session.source_row.source_account_id == source.id
    assert session.source_row.contributed_amount == Decimal("128.55")
    assert session.source_row.outstanding_amount == Decimal("128.55")


@pytest.mark.asyncio
async def test_existing_account_contribution_does_not_create_provenance(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    goal = _savings_goal(ledger_id=ledger_id)
    source = _account(
        ledger_id=ledger_id,
        name="Main account",
        currency="HKD",
    )
    existing_funding_account = _account(
        ledger_id=ledger_id,
        name="HSBC Savings",
        currency="HKD",
    )

    class _Session:
        async def get(self, model, row_id, **kwargs):
            assert model is AccountModel
            assert row_id == source.id
            assert kwargs == {"with_for_update": True}
            return source

        async def scalar(self, _statement):
            raise AssertionError("existing-account Goals must not query provenance")

        def add(self, _row) -> None:
            raise AssertionError("existing-account Goals must not add provenance")

    async def _create_transaction(_self, _payload, *, session, ledger_id):
        assert session is not None
        assert ledger_id == goal.ledger_id
        return {"transaction": {"id": str(uuid4())}}

    monkeypatch.setattr(
        TransactionWriteService,
        "create_transaction",
        _create_transaction,
    )
    monkeypatch.setattr(
        goal_repository_module,
        "compute_account_balances",
        AsyncMock(return_value={source.id: Decimal("1000.00")}),
    )

    await LedgerGoalRepository()._post_contribution_in_session(
        session=_Session(),
        ledger_id=ledger_id,
        goal=goal,
        funding_account=existing_funding_account,
        payload={
            "source_account_id": str(source.id),
            "amount": Decimal("1000.00"),
        },
        idempotency_key="goal-existing-contribution-1",
    )


@pytest.mark.asyncio
async def test_contribution_requires_real_source_balance_including_fee(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    goal = _savings_goal(ledger_id=ledger_id)
    source = _account(
        ledger_id=ledger_id,
        name="HSBC Savings",
        currency="HKD",
    )
    funding_account = _account(
        ledger_id=ledger_id,
        name="Emergency Goal",
        currency="HKD",
        is_system=True,
        system_purpose="goal_savings",
    )

    class _Session:
        async def get(self, model, row_id, **kwargs):
            assert model is AccountModel
            assert row_id == source.id
            assert kwargs == {"with_for_update": True}
            return source

    monkeypatch.setattr(
        goal_repository_module,
        "compute_account_balances",
        AsyncMock(return_value={source.id: Decimal("3000.00")}),
    )
    create_transaction = AsyncMock()
    monkeypatch.setattr(
        TransactionWriteService,
        "create_transaction",
        create_transaction,
    )

    with pytest.raises(ValueError, match="source account balance"):
        await LedgerGoalRepository()._post_contribution_in_session(
            session=_Session(),
            ledger_id=ledger_id,
            goal=goal,
            funding_account=funding_account,
            payload={
                "source_account_id": str(source.id),
                "amount": Decimal("3000.00"),
                "fx_fee_amount": Decimal("1.00"),
                "fx_fee_currency": "HKD",
            },
            idempotency_key="goal-insufficient-source-1",
        )

    create_transaction.assert_not_awaited()


@pytest.mark.asyncio
async def test_virtual_release_allocates_source_currency_fee_once_on_replay(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    goal = _savings_goal(ledger_id=ledger_id)
    funding_account = _account(
        ledger_id=ledger_id,
        name="USD Goal",
        currency="USD",
        is_system=True,
        system_purpose="goal_savings",
    )
    destination = _account(
        ledger_id=ledger_id,
        name="Main account",
        currency="HKD",
    )
    profile = GoalSavingsProfileModel(
        goal_id=goal.id,
        ledger_id=ledger_id,
        funding_account_id=funding_account.id,
        funding_mode="virtual",
        target_amount=Decimal("1000.00"),
        currency="USD",
        active_binding=True,
    )
    source_a = GoalFundingSourceModel(
        id=uuid4(),
        ledger_id=ledger_id,
        goal_id=goal.id,
        source_account_id=uuid4(),
        source_account_name="Account A",
        contributed_amount=Decimal("60.00"),
        outstanding_amount=Decimal("60.00"),
    )
    source_b = GoalFundingSourceModel(
        id=uuid4(),
        ledger_id=ledger_id,
        goal_id=goal.id,
        source_account_id=uuid4(),
        source_account_name="Account B",
        contributed_amount=Decimal("40.00"),
        outstanding_amount=Decimal("40.00"),
    )

    class _Session:
        def __init__(self) -> None:
            self.execute_calls = 0

        async def get(self, model, row_id, **_kwargs):
            if model is GoalModel:
                assert row_id == goal.id
                return goal
            if model is GoalSavingsProfileModel:
                assert row_id == goal.id
                return profile
            if model is AccountModel and row_id == funding_account.id:
                return funding_account
            if model is AccountModel and row_id == destination.id:
                return destination
            raise AssertionError(f"unexpected get: {model} {row_id}")

        async def execute(self, _statement):
            self.execute_calls += 1
            return _ScalarRows([source_a, source_b])

        async def flush(self) -> None:
            return None

    session = _Session()

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    written_payloads: list[dict[str, object]] = []
    write_results = iter([{"transaction": {"id": str(uuid4())}}])

    async def _create_transaction(_self, payload, *, session, ledger_id):
        assert session is not None
        assert ledger_id == goal.ledger_id
        written_payloads.append(payload)
        return next(write_results)

    balance_lookup = AsyncMock(
        return_value={funding_account.id: Decimal("100.00")}
    )
    repo = LedgerGoalRepository()
    monkeypatch.setattr(
        goal_repository_module,
        "session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(
        goal_repository_module,
        "compute_account_balances",
        balance_lookup,
    )
    monkeypatch.setattr(
        TransactionWriteService,
        "create_transaction",
        _create_transaction,
    )
    monkeypatch.setattr(
        goal_repository_module,
        "LedgerFxService",
        _NoFxService,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(
        repo,
        "_replay_goal_transfer_if_exists",
        AsyncMock(
            side_effect=[
                None,
                {
                    "idempotent_replay": True,
                    "transaction": {"id": str(uuid4())},
                },
            ]
        ),
    )
    monkeypatch.setattr(
        repo,
        "_savings_by_goal_id",
        AsyncMock(return_value={str(goal.id): {"funding_mode": "virtual"}}),
    )
    payload = {
        "destination_account_id": str(destination.id),
        "amount": Decimal("20.00"),
        "settled_amount": Decimal("156.00"),
        "fx_fee_amount": Decimal("2.00"),
        "fx_fee_currency": "USD",
        "idempotency_key": "goal-release-1",
    }

    await repo.release(str(goal.id), payload)

    assert source_a.outstanding_amount == Decimal("46.80")
    assert source_b.outstanding_amount == Decimal("31.20")
    assert written_payloads[0]["fx_fee_amount"] == Decimal("2.00")
    assert written_payloads[0]["fx_fee_currency"] == "USD"

    await repo.release(str(goal.id), payload)

    assert source_a.outstanding_amount == Decimal("46.80")
    assert source_b.outstanding_amount == Decimal("31.20")
    assert session.execute_calls == 1
    balance_lookup.assert_awaited_once()


@pytest.mark.asyncio
async def test_savings_source_breakdown_includes_stable_source_id(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    goal = _savings_goal(ledger_id=ledger_id)
    funding_account = _account(
        ledger_id=ledger_id,
        name="Emergency fund",
        currency="HKD",
        is_system=True,
        system_purpose="goal_savings",
    )
    profile = GoalSavingsProfileModel(
        goal_id=goal.id,
        ledger_id=ledger_id,
        funding_account_id=funding_account.id,
        funding_mode="virtual",
        target_amount=Decimal("200.00"),
        currency="HKD",
        active_binding=True,
    )
    source = GoalFundingSourceModel(
        id=uuid4(),
        ledger_id=ledger_id,
        goal_id=goal.id,
        source_account_id=uuid4(),
        source_account_name="Main account",
        contributed_amount=Decimal("120.00"),
        outstanding_amount=Decimal("120.00"),
    )

    class _Session:
        def __init__(self) -> None:
            self._rows = iter(
                [
                    [profile],
                    [funding_account],
                    [source],
                ]
            )

        async def execute(self, _statement):
            return _ScalarRows(next(self._rows))

    monkeypatch.setattr(
        goal_repository_module,
        "compute_account_balances",
        AsyncMock(return_value={funding_account.id: Decimal("120.00")}),
    )

    result = await LedgerGoalRepository()._savings_by_goal_id(
        _Session(),
        ledger_id,
        [goal],
    )

    breakdown = result[str(goal.id)]["source_breakdown"]
    assert breakdown == [
        {
            "source_id": str(source.id),
            "account_id": str(source.source_account_id),
            "account_name": "Main account",
            "contributed_amount": 120.0,
            "outstanding_amount": 120.0,
        }
    ]
