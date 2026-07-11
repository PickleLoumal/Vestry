from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from vestry.imports.ai_mapping import CsvMappingResult
from vestry.imports.analysis import CsvImportAnalysisContext, CsvImportAnalysisService
from vestry.imports.contracts import (
    CsvImportProgress,
    CsvImportSession,
    CsvImportStatus,
)
from vestry.imports.matching import (
    ExistingAccount,
    ExistingCategory,
    ExistingTransaction,
)
from vestry.imports.store import InMemoryCsvImportStore


async def _seed_import(
    raw_bytes: bytes,
    *,
    filename: str = "statement.csv",
    session_id: UUID = UUID("00000000-0000-0000-0000-000000000111"),
) -> tuple[InMemoryCsvImportStore, CsvImportSession]:
    store = InMemoryCsvImportStore()
    now = datetime.now(timezone.utc)
    session = CsvImportSession(
        id=session_id,
        owner_user_id="owner-1",
        ledger_id=UUID("00000000-0000-0000-0000-000000000222"),
        status=CsvImportStatus.QUEUED,
        filename=filename,
        content_type="text/csv",
        file_size_bytes=len(raw_bytes),
        file_sha256="a" * 64,
        schema_fingerprint=None,
        encoding=None,
        delimiter=None,
        header_row=None,
        version=1,
        progress=CsvImportProgress(stage="queued", completed=0, total=4),
        task_id=None,
        counts={},
        mapping={},
        account_matches=(),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
    )
    await store.create_session(session, raw_bytes=raw_bytes)
    return store, session


async def test_analysis_normalizes_rows_and_resolves_ledger_entities() -> None:
    store = InMemoryCsvImportStore()
    session_id = UUID("00000000-0000-0000-0000-000000000111")
    ledger_id = UUID("00000000-0000-0000-0000-000000000222")
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    session = CsvImportSession(
        id=session_id,
        owner_user_id="owner-1",
        ledger_id=ledger_id,
        status=CsvImportStatus.QUEUED,
        filename="statement.csv",
        content_type="text/csv",
        file_size_bytes=1,
        file_sha256="a" * 64,
        schema_fingerprint=None,
        encoding=None,
        delimiter=None,
        header_row=None,
        version=1,
        progress=CsvImportProgress(stage="queued", completed=0, total=4),
        task_id=None,
        counts={},
        mapping={},
        account_matches=(),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
    )
    await store.create_session(
        session,
        raw_bytes=(
            b"Date,Description,Amount,Currency,Account,Category\n"
            b"2026-07-01,Coffee,-42.50,HKD,Daily card,Food / Dining\n"
        ),
    )

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(
                ExistingAccount(
                    account_id="00000000-0000-0000-0000-000000000333",
                    name="Daily card",
                    currency="HKD",
                ),
            ),
            categories=(
                ExistingCategory(
                    category_id="00000000-0000-0000-0000-000000000444",
                    name="Food",
                    category_type="expense",
                ),
                ExistingCategory(
                    category_id="00000000-0000-0000-0000-000000000555",
                    name="Dining",
                    category_type="expense",
                    parent_id="00000000-0000-0000-0000-000000000444",
                ),
            ),
        )

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
    ).analyze_import(
        session_id=session_id,
        owner_user_id="owner-1",
        version=1,
    )
    rows = await store.list_rows(
        session_id=session_id,
        owner_user_id="owner-1",
        page=1,
        page_size=10,
    )

    assert analyzed.status is CsvImportStatus.READY
    assert analyzed.account_matches[0]["entity_id"].endswith("333")
    assert analyzed.category_matches[0]["entity_id"].endswith("555")
    assert rows is not None
    assert rows.items[0].normalized_data["amount"] == 42.5
    assert rows.items[0].normalized_data["account"]["id"].endswith("333")
    assert rows.items[0].decision == "include"


async def test_new_user_gets_one_reviewable_default_account_proposal() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount\n2026-07-01,Coffee,-42.50\n",
        filename="HSBC current account.csv",
    )

    analyzed = await CsvImportAnalysisService(store=store).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )
    rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert analyzed.status is CsvImportStatus.READY
    assert analyzed.account_matches == (
        {
            "source_value": "HSBC current account",
            "entity_id": None,
            "entity_name": "HSBC current account",
            "resolution": "create",
            "confidence": 1.0,
            "currency": "HKD",
            "account_type": "asset",
            "subtype": None,
            "card_last4": None,
            "proposal_key": "default-account",
        },
    )
    assert analyzed.mapping["default_account_proposal"]["opening_balance"] == 0
    assert rows is not None
    assert rows.items[0].decision == "include"
    assert rows.items[0].normalized_data["account"]["proposal_key"] == "default-account"


async def test_user_selected_defaults_survive_reanalysis() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount\n2026-07-01,Coffee,-42.50\n",
        filename="mystery.csv",
    )
    account_id = "00000000-0000-0000-0000-000000000333"
    corrected = await store.update_mapping(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
        mapping={
            "date": {"column": "Date", "confidence": 1.0, "confirmed": True},
            "description": {
                "column": "Description",
                "confidence": 1.0,
                "confirmed": True,
            },
            "amount": {
                "column": "Amount",
                "mode": "signed",
                "confidence": 1.0,
                "confirmed": True,
            },
            "date_format": "YYYY-MM-DD",
            "default_currency": "USD",
            "default_account_id": account_id,
            "questions": [],
        },
    )

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(ExistingAccount(account_id, "Travel wallet", "USD"),),
            default_currency="HKD",
        )

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=corrected.version,
    )
    rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert analyzed.mapping["default_account_id"] == account_id
    assert analyzed.mapping["default_currency"] == "USD"
    assert analyzed.mapping["date_format"] == "YYYY-MM-DD"
    assert rows is not None
    assert rows.items[0].normalized_data["currency"] == "USD"
    assert rows.items[0].normalized_data["account"]["id"] == account_id


async def test_unmatched_category_becomes_a_reviewable_tree_proposal() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Account,Category\n"
        b"2026-07-01,Coffee,-42.50,Daily card,Food / Cafes\n"
    )

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(
                ExistingAccount(
                    account_id="00000000-0000-0000-0000-000000000333",
                    name="Daily card",
                    currency="HKD",
                ),
            ),
        )

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )
    rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert analyzed.status is CsvImportStatus.READY
    assert analyzed.category_matches[0]["resolution"] == "create"
    assert analyzed.category_matches[0]["path"] == ["Food", "Cafes"]
    assert rows is not None
    assert rows.items[0].normalized_data["category"]["path"] == ["Food", "Cafes"]
    assert rows.items[0].decision == "include"


async def test_exact_duplicates_are_excluded_by_default() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Account\n2026-07-01,Coffee,-42.50,Daily card\n"
    )
    account_id = "00000000-0000-0000-0000-000000000333"

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(ExistingAccount(account_id, "Daily card", "HKD"),),
            transactions=(
                ExistingTransaction(
                    transaction_id="00000000-0000-0000-0000-000000000777",
                    account_id=account_id,
                    booked_on=date(2026, 7, 1),
                    amount=Decimal("42.50"),
                    currency="HKD",
                    description="Coffee",
                ),
            ),
        )

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )
    rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert analyzed.status is CsvImportStatus.READY
    assert analyzed.counts["duplicates"] == 1
    assert analyzed.counts["included"] == 0
    assert analyzed.counts["excluded"] == 1
    assert rows is not None
    assert rows.items[0].decision == "exclude"
    assert rows.items[0].duplicate["status"] == "exact"


async def test_possible_duplicates_wait_for_user_decision() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Account\n"
        b"2026-07-02,The Coffee House Central,-42.50,Daily card\n"
    )
    account_id = "00000000-0000-0000-0000-000000000333"

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(ExistingAccount(account_id, "Daily card", "HKD"),),
            transactions=(
                ExistingTransaction(
                    transaction_id="00000000-0000-0000-0000-000000000777",
                    account_id=account_id,
                    booked_on=date(2026, 7, 1),
                    amount=Decimal("42.50"),
                    currency="HKD",
                    description="Coffee House Central",
                ),
            ),
        )

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )
    rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert rows is not None
    assert rows.items[0].decision == "pending"
    assert rows.items[0].duplicate["status"] == "possible"

    resolved = await store.apply_row_decisions(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=analyzed.version,
        decisions={rows.items[0].id: "include"},
    )
    assert resolved.status is CsvImportStatus.READY
    assert "approve" in resolved.allowed_actions


async def test_ai_candidates_refine_new_entities_and_persist_recurring_hints() -> None:
    store, session = await _seed_import(
        (b"Date,Description,Amount,Category\n2026-07-01,Netflix,-88,Dining\n"),
        filename="中银信用卡.csv",
    )
    evidence = {
        "source_headers": ["Description"],
        "source_values": ["Netflix"],
        "row_indexes": [0],
        "explanation": "The row contains a recurring merchant.",
    }
    ai_result = CsvMappingResult.model_validate(
        {
            "status": "ready",
            "plan": {
                "account_candidates": [
                    {
                        "source_name": "中银信用卡",
                        "suggested_name": "BOC Credit Card",
                        "account_type": "credit_card",
                        "currency": "HKD",
                        "confidence": 0.96,
                        "evidence": evidence,
                    }
                ],
                "category_candidates": [
                    {
                        "source_name": "Dining",
                        "suggested_name": "Streaming",
                        "suggested_path": ["Subscriptions", "Streaming"],
                        "transaction_type": "expense",
                        "confidence": 0.91,
                        "evidence": evidence,
                    }
                ],
                "subscription_candidates": [
                    {
                        "merchant": "Netflix",
                        "cadence": "monthly",
                        "amount": "88",
                        "currency": "HKD",
                        "row_indexes": [0],
                        "confidence": 0.9,
                        "evidence": evidence,
                    }
                ],
            },
        }
    )

    async def ai_analyzer(_profile, _mapping: dict) -> CsvMappingResult:
        return ai_result

    analyzed = await CsvImportAnalysisService(
        store=store,
        ai_mapping_analyzer=ai_analyzer,
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )

    assert analyzed.account_matches[0]["entity_name"] == "BOC Credit Card"
    assert analyzed.account_matches[0]["account_type"] == "liability"
    assert analyzed.category_matches[0]["path"] == ["Subscriptions", "Streaming"]
    assert (
        analyzed.mapping["candidate_proposals"]["subscriptions"][0]["merchant"]
        == "Netflix"
    )
    assert "all transaction rows" in analyzed.mapping["ai_privacy_notice"]


async def test_ai_suggested_entities_reuse_existing_ledger_matches() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Category\n2026-07-01,Netflix,-88,Dining\n",
        filename="opaque-source.csv",
    )
    evidence = {
        "source_headers": ["Description"],
        "source_values": ["Netflix"],
        "row_indexes": [0],
        "explanation": "The source label maps to a known ledger entity.",
    }
    ai_result = CsvMappingResult.model_validate(
        {
            "status": "ready",
            "plan": {
                "account_candidates": [
                    {
                        "source_name": "opaque source",
                        "suggested_name": "Travel wallet",
                        "account_type": "asset",
                        "currency": "USD",
                        "confidence": 0.94,
                        "evidence": evidence,
                    }
                ],
                "category_candidates": [
                    {
                        "source_name": "Dining",
                        "suggested_name": "Streaming",
                        "suggested_path": ["Subscriptions", "Streaming"],
                        "transaction_type": "expense",
                        "confidence": 0.92,
                        "evidence": evidence,
                    }
                ],
            },
        }
    )
    account_id = "00000000-0000-0000-0000-000000000333"
    category_root_id = "00000000-0000-0000-0000-000000000444"
    category_id = "00000000-0000-0000-0000-000000000555"

    async def ai_analyzer(_profile, _mapping: dict) -> CsvMappingResult:
        return ai_result

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(ExistingAccount(account_id, "Travel wallet", "USD"),),
            categories=(
                ExistingCategory(
                    category_root_id,
                    "Subscriptions",
                    "expense",
                ),
                ExistingCategory(
                    category_id,
                    "Streaming",
                    "expense",
                    parent_id=category_root_id,
                ),
            ),
            default_currency="USD",
        )

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
        ai_mapping_analyzer=ai_analyzer,
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )
    rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert analyzed.account_matches[0]["resolution"] == "reuse"
    assert analyzed.account_matches[0]["entity_id"] == account_id
    assert analyzed.category_matches[0]["resolution"] == "reuse"
    assert analyzed.category_matches[0]["entity_id"] == category_id
    assert rows is not None
    assert rows.items[0].normalized_data["account"]["id"] == account_id
    assert rows.items[0].normalized_data["category"]["id"] == category_id
