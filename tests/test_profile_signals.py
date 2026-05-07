from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

import pytest

from vestry.application.services.transaction_write import TransactionWriteService
from vestry.infrastructure.rag.memory import MemoryService
from vestry.infrastructure.rag.models import Interaction
from vestry.infrastructure.rag.profile_signals import (
    ProfileSignalInput,
    ProfileSignalService,
    build_profile_claim_candidates,
    extract_session_profile_signals,
    extract_transaction_profile_signals,
)
from vestry.ledger.tenancy import set_ledger_owner_user_id


def test_transaction_extractor_records_mcdonalds_breakfast_signal() -> None:
    signals = extract_transaction_profile_signals(
        user_id="u-1",
        transaction_id="tx-1",
        description="早餐 麦当劳 McDonald 42",
        transaction_type="expense",
        transaction_date=date(2026, 4, 30),
        category_label="Dining / Breakfast",
        tags=["breakfast"],
    )

    keys = {signal.signal_key for signal in signals}
    assert "merchant:mcdonalds" in keys
    assert "meal:breakfast:mcdonalds" in keys
    assert "category:dining_out" in keys
    breakfast = next(s for s in signals if s.signal_key == "meal:breakfast:mcdonalds")
    assert breakfast.source_kind == "transaction"
    assert breakfast.source_id == "tx-1"
    assert breakfast.metadata["merchant"] == "mcdonalds"


def test_session_extractor_accepts_only_explicit_self_disclosure() -> None:
    accepted = extract_session_profile_signals(
        user_id="u-1",
        session_id="s-1",
        interaction_id="i-1",
        query="我通常早餐吃麦当劳, 赶时间的时候也是这样。",
        created_at=datetime(2026, 4, 30, tzinfo=timezone.utc),
    )
    rejected = extract_session_profile_signals(
        user_id="u-1",
        session_id="s-2",
        interaction_id="i-2",
        query="如果我明天早餐吃麦当劳, 会不会超预算?",
        created_at=datetime(2026, 4, 30, tzinfo=timezone.utc),
    )

    assert {signal.signal_key for signal in accepted} >= {
        "merchant:mcdonalds",
        "meal:breakfast:mcdonalds",
    }
    assert rejected == []


def test_profile_claim_candidates_require_conservative_evidence() -> None:
    now = datetime(2026, 4, 30, tzinfo=timezone.utc)
    weak = [
        ProfileSignalInput(
            user_id="u-1",
            signal_key="meal:breakfast:mcdonalds",
            signal_type="preference",
            source_kind="transaction",
            source_id=f"weak-{idx}",
            observed_at=now,
            label="早餐麦当劳",
            metadata={"merchant": "mcdonalds"},
            confidence=0.74,
        )
        for idx in range(2)
    ]
    strong = [
        *weak,
        ProfileSignalInput(
            user_id="u-1",
            signal_key="meal:breakfast:mcdonalds",
            signal_type="preference",
            source_kind="session",
            source_id="s-1:i-1",
            observed_at=now,
            label="早餐麦当劳",
            metadata={"merchant": "mcdonalds"},
            confidence=0.82,
        ),
    ]

    assert build_profile_claim_candidates(weak) == []

    candidates = build_profile_claim_candidates(strong)
    assert len(candidates) == 1
    assert candidates[0].signal_key == "meal:breakfast:mcdonalds"
    assert candidates[0].evidence_count == 3
    assert candidates[0].source_scope == "mixed"
    assert "麦当劳" in candidates[0].wording


@pytest.mark.asyncio
async def test_curated_bootstrap_creates_profile_signal_table() -> None:
    class FakeConn:
        def __init__(self) -> None:
            self.statements: list[str] = []

        def transaction(self):
            class FakeTransaction:
                async def __aenter__(self):
                    return self

                async def __aexit__(self, exc_type, exc, tb):
                    return False

            return FakeTransaction()

        async def execute(self, statement: str, *args: object) -> str:
            _ = args
            self.statements.append(statement)
            return "OK"

    conn = FakeConn()
    memory = MemoryService(use_voyage_embeddings=False, use_curated_memory=True)

    await memory._create_curated_table_if_needed(conn)

    ddl = "\n".join(conn.statements)
    assert "CREATE TABLE IF NOT EXISTS rag_profile_signals" in ddl
    assert "ON rag_profile_signals (user_id, signal_key, source_kind, source_id)" in ddl


@pytest.mark.asyncio
async def test_transaction_write_service_records_profile_signals_best_effort() -> None:
    class FakeProfileSignals:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        async def record_transaction_signal(self, **kwargs):
            self.calls.append(kwargs)
            return []

    profile = FakeProfileSignals()
    service = TransactionWriteService(
        profile_signals=profile,
        profile_user_id="profile-user",
    )
    tx_row = SimpleNamespace(
        id="tx-1",
        description="早餐 麦当劳",
        type="expense",
        date=date(2026, 4, 30),
        tags=["breakfast"],
        amount=Decimal("42.00"),
        currency="HKD",
        category=SimpleNamespace(name="Dining"),
    )

    await service._record_transaction_profile_signals_best_effort(tx_row)

    assert profile.calls == [
        {
            "user_id": "profile-user",
            "transaction_id": "tx-1",
            "description": "早餐 麦当劳",
            "transaction_type": "expense",
            "transaction_date": date(2026, 4, 30),
            "category_label": "Dining",
            "tags": ["breakfast"],
            "amount": Decimal("42.00"),
            "currency": "HKD",
        }
    ]


def test_transaction_write_service_uses_ledger_owner_for_profile_signal_user() -> None:
    set_ledger_owner_user_id("ledger-owner")
    try:
        service = TransactionWriteService(profile_signals=None)
        assert service._resolved_profile_user_id() == "ledger-owner"
    finally:
        set_ledger_owner_user_id(None)


@pytest.mark.asyncio
async def test_transaction_signal_replacement_deletes_stale_evidence_first() -> None:
    class FakeProfileSignals:
        def __init__(self) -> None:
            self.events: list[tuple[str, dict]] = []

        async def delete_source_signals(self, **kwargs):
            self.events.append(("delete", kwargs))
            return 2

        async def record_transaction_signal(self, **kwargs):
            self.events.append(("record", kwargs))
            return []

    profile = FakeProfileSignals()
    service = TransactionWriteService(
        profile_signals=profile,
        profile_user_id="profile-user",
    )
    tx_row = SimpleNamespace(
        id="tx-1",
        description="房租",
        type="expense",
        date=date(2026, 4, 30),
        tags=[],
        amount=Decimal("10000.00"),
        currency="HKD",
        category=SimpleNamespace(name="Rent"),
    )

    await service._record_transaction_profile_signals_best_effort(
        tx_row,
        replace_existing=True,
    )

    assert profile.events[0] == (
        "delete",
        {
            "user_id": "profile-user",
            "source_kind": "transaction",
            "source_id": "tx-1",
        },
    )
    assert profile.events[1][0] == "record"


@pytest.mark.asyncio
async def test_profile_signal_mark_consolidated_is_user_scoped() -> None:
    class FakeConn:
        def __init__(self) -> None:
            self.calls: list[tuple[str, tuple[object, ...]]] = []

        async def execute(self, statement: str, *args: object) -> str:
            self.calls.append((statement, args))
            return "UPDATE 1"

    conn = FakeConn()
    evidence_id = UUID("00000000-0000-0000-0000-000000000001")

    marked = await ProfileSignalService._mark_consolidated(
        conn,
        user_id="u-1",
        ids=[evidence_id],
    )

    assert marked == 1
    statement, args = conn.calls[0]
    assert "AND user_id = $2" in statement
    assert args[1] == "u-1"


@pytest.mark.asyncio
async def test_memory_service_records_session_profile_signals_best_effort() -> None:
    class FakeProfileSignals:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        async def record_session_signal(self, **kwargs):
            self.calls.append(kwargs)
            return []

    profile = FakeProfileSignals()
    memory = MemoryService(use_voyage_embeddings=False, use_curated_memory=True)
    memory._profile_signals = profile
    interaction = Interaction(
        interaction_id="i-1",
        session_id="s-1",
        query="我通常早餐吃麦当劳。",
        response_summary="not used",
        created_at=datetime(2026, 4, 30, tzinfo=timezone.utc),
    )

    await memory._record_session_profile_signals_best_effort(
        interaction,
        user_id="profile-user",
    )

    assert profile.calls == [
        {
            "user_id": "profile-user",
            "session_id": "s-1",
            "interaction_id": "i-1",
            "query": "我通常早餐吃麦当劳。",
            "created_at": datetime(2026, 4, 30, tzinfo=timezone.utc),
        }
    ]
