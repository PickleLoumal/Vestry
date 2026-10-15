from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.transaction_write import (
    LedgerTransactionModule,
    _source_identity_from_payload,
)
from vestry.ledger.models import (
    AutomationEventOutboxModel,
    CategoryModel,
    CurrentTransactionModel,
    JournalEntryModel,
    PostingModel,
    TransactionAggregateModel,
    TransactionSourceIdentityModel,
)


def test_aggregate_root_contains_identity_not_mutable_economics() -> None:
    root_fields = TransactionAggregateModel.__dict__
    revision_fields = JournalEntryModel.__dict__

    assert {"id", "ledger_id", "idempotency_key", "request_fingerprint"} <= set(
        root_fields
    )
    assert not {
        "amount",
        "description",
        "tags",
        "exclude_from_budget",
        "exclude_from_ei",
    } & set(root_fields)
    assert {
        "description",
        "tags",
        "exclude_from_budget",
        "exclude_from_ei",
        "supersedes_journal_entry_id",
    } <= set(revision_fields)
    assert CurrentTransactionModel.journal_entry_id.nullable is False


def test_immutable_navigation_has_no_delete_orphan_cascade() -> None:
    assert TransactionAggregateModel.source_identities.property.viewonly is True
    assert JournalEntryModel.postings.property.viewonly is True
    assert JournalEntryModel.fx_execution_context.property.viewonly is True
    assert PostingModel.journal_entry.property.viewonly is True


def test_source_identity_separates_entity_from_occurrence() -> None:
    account_id = uuid4()

    assert _source_identity_from_payload(
        {
            "source_type": " Subscription ",
            "source_id": "sub-1",
            "source_occurrence_id": "2026-08",
        },
        source_account_id=account_id,
    ) == {
        "provider": "subscription",
        "source_account_id": account_id,
        "record_kind": "transaction",
        "entity_id": "sub-1",
        "external_id": "2026-08",
    }


def test_manual_external_reference_is_not_an_idempotency_claim() -> None:
    assert (
        _source_identity_from_payload(
            {
                "source_type": "transaction",
                "external_ref": "human-reference-42",
            },
            source_account_id=uuid4(),
        )
        is None
    )


def test_domain_external_reference_never_overrides_occurrence_identity() -> None:
    account_id = uuid4()

    identity = _source_identity_from_payload(
        {
            "source_type": "subscription",
            "source_id": "sub-1",
            "source_occurrence_id": "occurrence-1",
            "source_event_id": "event-1",
            "idempotency_key": "idempotency-1",
            "external_ref": "human-note",
        },
        source_account_id=account_id,
    )

    assert identity == {
        "provider": "subscription",
        "source_account_id": account_id,
        "record_kind": "transaction",
        "entity_id": "sub-1",
        "external_id": "occurrence-1",
    }


def test_domain_identity_uses_idempotency_before_aggregate_fallback() -> None:
    account_id = uuid4()

    identity = _source_identity_from_payload(
        {
            "source_type": "subscription",
            "source_id": "sub-1",
            "external_ref": "human-note",
            "idempotency_key": "idempotency-1",
        },
        source_account_id=account_id,
        fallback_external_id="aggregate-1",
    )

    assert identity is not None
    assert identity["external_id"] == "idempotency-1"


def test_domain_source_gets_stable_fallback_identity() -> None:
    account_id = uuid4()

    identity = _source_identity_from_payload(
        {"source_type": "goal", "source_id": "goal-1"},
        source_account_id=account_id,
        fallback_external_id="transaction-root-id",
    )

    assert identity == {
        "provider": "goal",
        "source_account_id": account_id,
        "record_kind": "transaction",
        "entity_id": "goal-1",
        "external_id": "transaction-root-id",
    }


def test_goal_source_identity_uses_the_goal_command_occurrence() -> None:
    account_id = uuid4()

    identity = _source_identity_from_payload(
        {
            "source_type": "goal",
            "source_id": "goal-1",
            "source_occurrence_id": "goal-transfer-20260808",
            "idempotency_key": "goal-transfer-20260808",
        },
        source_account_id=account_id,
    )

    assert identity == {
        "provider": "goal",
        "source_account_id": account_id,
        "record_kind": "transaction",
        "entity_id": "goal-1",
        "external_id": "goal-transfer-20260808",
    }


@pytest.mark.asyncio
async def test_outbox_event_is_staged_in_the_writer_session() -> None:
    ledger_id = uuid4()

    class Session:
        def __init__(self) -> None:
            self.added: list[object] = []

        def add(self, row: object) -> None:
            self.added.append(row)

        async def flush(self) -> None:
            return None

    session = Session()
    module = LedgerTransactionModule(
        ledger_id=str(ledger_id),
        owner_user_id="user-1",
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    await module._record_automation_event(
        session,
        event_type="ledger.transaction.created",
        transaction={
            "id": str(uuid4()),
            "ledger_id": str(ledger_id),
            "amount": 100,
            "currency": "CNY",
            "date": "2025-07-04",
        },
    )

    assert len(session.added) == 1
    row = session.added[0]
    assert isinstance(row, AutomationEventOutboxModel)
    assert row.user_id == "user-1"
    assert row.payload["amount"] == 100
    assert row.payload["currency"] == "CNY"
    assert "reporting_amount" not in row.payload


@pytest.mark.asyncio
async def test_matching_idempotency_key_replays_current_revision(monkeypatch) -> None:
    ledger_id = uuid4()
    payload = {
        "type": "expense",
        "amount": Decimal("10.00"),
        "date": date(2026, 8, 7),
        "description": "Lunch",
        "source_account_id": str(uuid4()),
        "idempotency_key": "manual-entry-20260807",
    }
    module = LedgerTransactionModule(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    aggregate = SimpleNamespace(
        id=uuid4(),
        request_fingerprint=module._request_fingerprint(payload),
    )

    class Session:
        async def scalar(self, _statement):
            return aggregate

    current = SimpleNamespace(id=uuid4())
    monkeypatch.setattr(
        module,
        "_load_current_transaction",
        AsyncMock(return_value=current),
    )
    monkeypatch.setattr(
        module,
        "_build_response",
        AsyncMock(return_value={"success": True, "transaction": {"id": "tx-1"}}),
    )
    monkeypatch.setattr(
        module,
        "_create_transaction_in_session",
        AsyncMock(side_effect=AssertionError("duplicate write")),
    )

    result = await module.create(payload, session=Session(), ledger_id=ledger_id)

    assert result["transaction"]["id"] == "tx-1"
    assert result["idempotent_replay"] is True


@pytest.mark.asyncio
async def test_public_idempotency_lookup_returns_canonical_current_projection(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    aggregate = SimpleNamespace(id=uuid4())
    current = SimpleNamespace(id=aggregate.id, ledger_id=ledger_id)
    module = LedgerTransactionModule(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    class Session:
        async def scalar(self, _statement):
            return aggregate

    monkeypatch.setattr(
        module,
        "_load_current_transaction",
        AsyncMock(return_value=current),
    )
    monkeypatch.setattr(
        module,
        "_build_response",
        AsyncMock(return_value={"success": True, "transaction": {"id": "tx-1"}}),
    )

    result = await module.get_by_idempotency_key(
        "goal-transfer-20260808",
        session=Session(),
        ledger_id=ledger_id,
    )

    assert result == {
        "success": True,
        "transaction": {"id": "tx-1"},
        "idempotent_replay": True,
    }


@pytest.mark.asyncio
async def test_idempotency_key_rejects_a_different_payload() -> None:
    ledger_id = uuid4()
    module = LedgerTransactionModule(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    first = {
        "type": "expense",
        "amount": Decimal("10.00"),
        "date": date(2026, 8, 7),
        "description": "Lunch",
        "source_account_id": str(uuid4()),
        "idempotency_key": "manual-entry-20260808",
    }
    aggregate = SimpleNamespace(request_fingerprint=module._request_fingerprint(first))

    class Session:
        async def scalar(self, _statement):
            return aggregate

    with pytest.raises(ValueError, match="different payload"):
        await module.create(
            {**first, "amount": Decimal("20.00")},
            session=Session(),
            ledger_id=ledger_id,
        )


@pytest.mark.parametrize("retired_type", [None, "", "withdrawal", "deposit", "other"])
def test_transaction_type_contract_has_no_legacy_fallback(retired_type) -> None:
    with pytest.raises(ValueError, match="expense, income, or transfer"):
        LedgerTransactionModule(
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
        )._normalize_transaction_type(retired_type)


@pytest.mark.parametrize("transaction_type", ["expense", "income", "transfer"])
def test_transaction_type_contract_accepts_only_canonical_values(
    transaction_type: str,
) -> None:
    assert (
        LedgerTransactionModule(
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
        )._normalize_transaction_type(transaction_type)
        == transaction_type
    )


def test_cross_currency_transfer_requires_explicit_settlement() -> None:
    module = LedgerTransactionModule(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    source = SimpleNamespace(currency="HKD")
    destination = SimpleNamespace(currency="USD")

    with pytest.raises(ValueError, match="explicit settlement"):
        module._resolve_settled_money(
            payload={},
            transaction_type="transfer",
            source_row=source,
            destination_row=destination,
            amount=Decimal("100.00"),
            original_money=SimpleNamespace(amount=Decimal("100.00")),
            entry_kind="transfer",
        )


def test_same_currency_transfer_rejects_a_hidden_amount_difference() -> None:
    module = LedgerTransactionModule(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    source = SimpleNamespace(currency="HKD")
    destination = SimpleNamespace(currency="HKD")

    with pytest.raises(ValueError, match="record fees separately"):
        module._resolve_settled_money(
            payload={"settled_amount": Decimal("99.00")},
            transaction_type="transfer",
            source_row=source,
            destination_row=destination,
            amount=Decimal("100.00"),
            original_money=SimpleNamespace(amount=Decimal("100.00")),
            entry_kind="transfer",
        )


@pytest.mark.asyncio
async def test_category_writer_accepts_a_parent_category() -> None:
    ledger_id = uuid4()
    category_id = uuid4()

    class Session:
        async def get(self, model, key, **kwargs):
            if model is not CategoryModel:
                assert key == ledger_id
                assert kwargs == {"with_for_update": {"read": True}}
                return SimpleNamespace(id=key)
            assert key == category_id
            return SimpleNamespace(
                id=key, ledger_id=ledger_id, type="expense", archived_at=None
            )

    resolved = await LedgerTransactionModule(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._resolve_category_id(
        session=Session(),
        ledger_id=ledger_id,
        transaction_type="expense",
        category_id=str(category_id),
    )

    assert resolved == str(category_id)


@pytest.mark.asyncio
async def test_source_identity_cannot_change_during_revision() -> None:
    aggregate = SimpleNamespace(id=uuid4())
    existing = SimpleNamespace(provider="subscription", entity_id="sub-1")

    class Session:
        async def scalar(self, _statement):
            return existing

    with pytest.raises(ValueError, match="source identity is immutable"):
        await LedgerTransactionModule(
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
        )._assert_primary_source_identity_unchanged(
            session=Session(),
            aggregate=aggregate,
            payload={"source_type": "goal", "source_id": "goal-1"},
            source_account_id=uuid4(),
        )


@pytest.mark.parametrize(
    ("source_type", "entry_kind"),
    [
        ("installment", "installment_charge"),
        ("goal", "transfer"),
    ],
)
def test_domain_owned_transactions_require_their_workflow(
    source_type: str,
    entry_kind: str,
) -> None:
    with pytest.raises(ValueError, match="managed by a domain workflow"):
        LedgerTransactionModule(
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
        )._assert_transaction_user_revisable(
            SimpleNamespace(source_type=source_type, entry_kind=entry_kind),
            {"description": "Updated"},
        )


def test_reconciliation_can_be_deleted_but_not_revised() -> None:
    transaction = SimpleNamespace(
        source_type="transaction", entry_kind="reconciliation"
    )
    module = LedgerTransactionModule(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    module._assert_transaction_user_deletable(transaction)
    with pytest.raises(ValueError, match="cannot be edited directly"):
        module._assert_transaction_user_revisable(transaction, {"amount": "20.00"})


def test_posted_subscription_allows_only_metadata_revision() -> None:
    transaction = SimpleNamespace(source_type="subscription", entry_kind="expense")
    module = LedgerTransactionModule(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    module._assert_transaction_user_deletable(transaction)
    module._assert_transaction_user_revisable(
        transaction,
        {
            "description": "Spotify Premium",
            "expected_journal_entry_id": str(uuid4()),
            "category_id": str(uuid4()),
            "tags": ["Fixed Expenses"],
            "exclude_from_budget": False,
            "exclude_from_ei": False,
        },
    )

    with pytest.raises(ValueError, match="accounting fields"):
        module._assert_transaction_user_revisable(
            transaction,
            {"amount": Decimal("20.00")},
        )


def test_source_claim_uniqueness_is_account_scoped() -> None:
    index = next(
        item
        for item in TransactionSourceIdentityModel.__table__.indexes
        if item.name == "ux_transaction_source_scope"
    )
    assert [column.name for column in index.columns] == [
        "ledger_id",
        "provider",
        "source_account_id",
        "external_id",
    ]
    assert index.dialect_options["postgresql"]["nulls_not_distinct"] is True


async def test_revision_write_preserves_reviewed_fx_rate_after_rounding(monkeypatch):
    from unittest.mock import AsyncMock

    module = LedgerTransactionModule(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        module._fx_service, "get_rate", AsyncMock(return_value=Decimal("8"))
    )
    payload = {
        "amount": "17.74",
        "currency": "USD",
        "date": "2026-09-22",
        "original_amount": "17.74",
        "original_currency": "USD",
        "settled_amount": "138.37",
        "settled_currency": "HKD",
        "executed_fx_rate": "7.8",
        "fx_rate_source": "fx_rates",
    }
    normalized = await module._payload_with_automatic_fx(
        session=object(),
        ledger_id=uuid4(),
        payload=payload,
        transaction_type="expense",
        source_row=SimpleNamespace(currency="HKD"),
        destination_row=None,
    )
    assert normalized["executed_fx_rate"] == Decimal("7.8")
    assert normalized["settled_amount"] == Decimal("138.37")
    # A reference rate may change; it must not replace the reviewed posting rate.
    assert normalized["reference_fx_rate"] == Decimal("8")
    with pytest.raises(ValueError, match="Frozen FX quote"):
        await module._payload_with_automatic_fx(
            session=object(),
            ledger_id=uuid4(),
            payload={**payload, "executed_fx_rate": "8"},
            transaction_type="expense",
            source_row=SimpleNamespace(currency="HKD"),
            destination_row=None,
        )
