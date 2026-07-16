from __future__ import annotations

import base64
import json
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
from vestry.imports.semantic_analysis import (
    CsvSemanticBatchResult,
    CsvSemanticClassification,
    CsvSemanticDecision,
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


async def test_analysis_detects_base64_json_source_ids_deterministically() -> None:
    metadata = base64.b64encode(
        json.dumps({"id": "cookie-transaction-1"}).encode()
    ).decode()
    store, session = await _seed_import(
        (
            "Date,Description,Amount,Other\n"
            f"2026-07-01,Coffee,-42.50,{metadata}\n"
        ).encode()
    )

    await CsvImportAnalysisService(store=store).analyze_import(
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

    assert rows is not None
    assert rows.items[0].normalized_data["external_id"] == "cookie-transaction-1"


async def test_analysis_preserves_primary_and_secondary_category_columns() -> None:
    store, session = await _seed_import(
        (
            "Date,Description,Amount,一级分类,二级分类\n"
            "2026-07-01,Spotify,-19.41,App 订阅,影音娱乐\n"
        ).encode()
    )

    await CsvImportAnalysisService(store=store).analyze_import(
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

    assert rows is not None
    assert rows.items[0].normalized_data["category"]["path"] == [
        "App 订阅",
        "影音娱乐",
    ]


async def test_analysis_does_not_infer_ids_from_a_mixed_metadata_column() -> None:
    metadata = base64.b64encode(json.dumps({"id": "structured-id"}).encode()).decode()
    store, session = await _seed_import(
        (
            "Date,Description,Amount,Other\n"
            f"2026-07-01,Coffee,-42.50,{metadata}\n"
            "2026-07-02,Lunch,-55.00,plain note\n"
        ).encode()
    )

    await CsvImportAnalysisService(store=store).analyze_import(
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

    assert rows is not None
    assert all(row.normalized_data["external_id"] is None for row in rows.items)


async def test_analysis_routes_complex_rows_through_layer_two_and_layer_three() -> None:
    store, session = await _seed_import(

            b"Date,Description,Amount,Account\n"
            b"2026-07-01,Coffee,-42.50,Wallet\n"
            b"2026-07-02,Transfer to Alice,-100.00,Wallet\n"
            b"2026-07-03,Credit card repayment,-500.00,Wallet\n"

    )
    received_row_numbers: list[int] = []

    async def semantic_analyzer(rows, _mapping, _context):
        received_row_numbers.extend(row.row_number for row in rows)
        return CsvSemanticBatchResult(
            decisions=(
                CsvSemanticDecision(
                    row_number=2,
                    classification=CsvSemanticClassification.EXPENSE,
                    confidence=0.98,
                    reason="Payment to another person, not the user's own account.",
                ),
                CsvSemanticDecision(
                    row_number=3,
                    classification=CsvSemanticClassification.CREDIT_CARD_PAYMENT,
                    confidence=0.72,
                    reason="The destination card is not identifiable from this row.",
                    source_account="Wallet",
                    destination_account=None,
                    requires_user_confirmation=True,
                ),
            ),
            unresolved_row_numbers=(),
        )

    analyzed = await CsvImportAnalysisService(
        store=store,
        semantic_analyzer=semantic_analyzer,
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

    assert received_row_numbers == [2, 3]
    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert rows is not None
    assert rows.items[0].relationship is None
    assert rows.items[1].decision == "include"
    assert rows.items[1].relationship == {
        "layer": 2,
        "status": "auto_resolved",
        "classification": "expense",
        "confidence": 0.98,
        "reason": "Payment to another person, not the user's own account.",
        "related_row_numbers": [],
        "source_account": None,
        "destination_account": None,
    }
    assert rows.items[2].decision == "pending"
    assert rows.items[2].relationship["status"] == "needs_confirmation"
    assert rows.items[2].relationship["classification"] == "credit_card_payment"
    assert any(
        issue["code"] == "semantic_confirmation_required"
        for issue in rows.items[2].issues
    )


async def test_more_than_one_hundred_pending_rows_trigger_deep_review_round() -> None:
    csv_rows = "".join(
        f"2026-07-01,Transfer to person {index},-{index},Wallet\n"
        for index in range(1, 102)
    )
    store, session = await _seed_import(
        ("Date,Description,Amount,Account\n" + csv_rows).encode()
    )
    calls: list[tuple[int, int]] = []

    async def semantic_analyzer(rows, mapping, _context):
        review_round = int(mapping.get("semantic_review_round") or 2)
        calls.append((review_round, len(rows)))
        return CsvSemanticBatchResult(
            decisions=tuple(
                CsvSemanticDecision(
                    row_number=row.row_number,
                    classification=CsvSemanticClassification.EXPENSE,
                    confidence=0.75 if review_round == 2 else 0.98,
                    reason=(
                        "Initial evidence is weak."
                        if review_round == 2
                        else "Deep review confirms a payment to another person."
                    ),
                    requires_user_confirmation=review_round == 2,
                )
                for row in rows
            ),
            unresolved_row_numbers=(),
        )

    analyzed = await CsvImportAnalysisService(
        store=store,
        semantic_analyzer=semantic_analyzer,
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )

    assert calls == [(2, 101), (3, 101)]
    assert analyzed.status is CsvImportStatus.READY
    assert analyzed.mapping["semantic_analysis"]["deep_review_triggered"] is True
    assert analyzed.mapping["semantic_analysis"]["manual_confirmation"] == 0


async def test_high_confidence_card_payment_becomes_deterministic_transfer() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Account,Category\n"
        b"2026-07-03,Credit card repayment,-500.00,Wallet,Debt payment\n"
    )
    wallet_id = "00000000-0000-0000-0000-000000000333"
    card_id = "00000000-0000-0000-0000-000000000444"

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(
                ExistingAccount(wallet_id, "Wallet", "HKD"),
                ExistingAccount(card_id, "Visa 1234", "HKD"),
            )
        )

    async def semantic_analyzer(rows, _mapping, _context):
        return CsvSemanticBatchResult(
            decisions=(
                CsvSemanticDecision(
                    row_number=rows[0].row_number,
                    classification=CsvSemanticClassification.CREDIT_CARD_PAYMENT,
                    confidence=0.98,
                    reason="Payment between two known accounts owned by the user.",
                    source_account="Wallet",
                    destination_account="Visa 1234",
                ),
            ),
            unresolved_row_numbers=(),
        )

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
        semantic_analyzer=semantic_analyzer,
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
    assert rows is not None
    assert rows.items[0].decision == "include"
    assert rows.items[0].normalized_data["transaction_type"] == "transfer"
    assert rows.items[0].normalized_data["account"]["id"] == wallet_id
    assert rows.items[0].normalized_data["counter_account"]["id"] == card_id
    assert "category" not in rows.items[0].normalized_data


async def test_linked_two_sided_payment_collapses_to_one_transfer() -> None:
    source_metadata = base64.b64encode(
        json.dumps({"id": "source-id", "transferBillsId": ["destination-id"]}).encode()
    ).decode()
    destination_metadata = base64.b64encode(
        json.dumps({"id": "destination-id", "transferBillsId": ["source-id"]}).encode()
    ).decode()
    store, session = await _seed_import(
        (
            "Date,Description,Amount,Account,Other\n"
            f"2026-07-03,Repayment from Wallet,-500,Wallet,{source_metadata}\n"
            f"2026-07-03,Card repayment received,500,Visa 1234,{destination_metadata}\n"
        ).encode()
    )
    wallet_id = "00000000-0000-0000-0000-000000000333"
    card_id = "00000000-0000-0000-0000-000000000444"

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(
                ExistingAccount(wallet_id, "Wallet", "HKD"),
                ExistingAccount(card_id, "Visa 1234", "HKD"),
            )
        )

    async def semantic_analyzer(rows, _mapping, _context):
        return CsvSemanticBatchResult(
            decisions=tuple(
                CsvSemanticDecision(
                    row_number=row.row_number,
                    classification=CsvSemanticClassification.CREDIT_CARD_PAYMENT,
                    confidence=0.98,
                    reason="The source metadata links both sides of one payment.",
                    source_account="Translated source name",
                    destination_account="Translated destination name",
                    requires_user_confirmation=True,
                )
                for row in rows
            ),
            unresolved_row_numbers=(),
        )

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
        semantic_analyzer=semantic_analyzer,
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
    assert rows is not None
    assert rows.items[0].decision == "include"
    assert rows.items[0].normalized_data["transaction_type"] == "transfer"
    assert rows.items[0].normalized_data["account"]["id"] == wallet_id
    assert rows.items[0].normalized_data["counter_account"]["id"] == card_id
    assert rows.items[1].decision == "exclude"
    assert rows.items[1].relationship["status"] == "mirrored_row_excluded"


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
                "header_selection": {
                    "header_row_index": 0,
                    "data_start_row_index": 1,
                    "confidence": 0.99,
                    "evidence": evidence,
                },
                "field_mappings": [
                    {
                        "target_field": "transaction_date",
                        "source_headers": ["Date"],
                        "strategy": "date_parse",
                        "confidence": 0.99,
                        "evidence": evidence,
                    },
                    {
                        "target_field": "amount",
                        "source_headers": ["Amount"],
                        "strategy": "signed_amount",
                        "confidence": 0.99,
                        "evidence": evidence,
                    },
                ],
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
    assert "bounded structural sample" in analyzed.mapping["ai_privacy_notice"]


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
                "header_selection": {
                    "header_row_index": 0,
                    "data_start_row_index": 1,
                    "confidence": 0.99,
                    "evidence": evidence,
                },
                "field_mappings": [
                    {
                        "target_field": "transaction_date",
                        "source_headers": ["Date"],
                        "strategy": "date_parse",
                        "confidence": 0.99,
                        "evidence": evidence,
                    },
                    {
                        "target_field": "amount",
                        "source_headers": ["Amount"],
                        "strategy": "signed_amount",
                        "confidence": 0.99,
                        "evidence": evidence,
                    },
                ],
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


async def test_ai_schema_plan_compiles_to_deterministic_rules() -> None:
    store, session = await _seed_import(
        (
            "微信支付账单,,,,,\n"
            "导出时间:2026-07-12,,,,,\n"
            "交易时间,交易对方,商品,收/支,金额(元),交易单号\n"
            "2026-07-01 19:17:16,/,电竞蜂网咖,支出,¥24.90,out-1\n"
            "2026-07-01 19:14:53,Alice,/,收入,¥2500.00,in-1\n"
            "2026-07-01 18:00:00,/,零钱提现,/,¥50.00,neutral-1\n"
        ).encode(),
        filename="wechat.csv",
    )
    evidence = {
        "source_headers": ["收/支", "金额(元)"],
        "source_values": ["收入", "支出", "/", "¥24.90"],
        "row_indexes": [0, 1, 2],
        "explanation": "金额为绝对值, 收/支列决定交易方向。",
    }
    ai_result = CsvMappingResult.model_validate(
        {
            "status": "ready",
            "plan": {
                "header_selection": {
                    "header_row_index": 2,
                    "data_start_row_index": 3,
                    "confidence": 0.99,
                    "evidence": {
                        **evidence,
                        "source_headers": [],
                        "source_values": ["交易时间", "交易对方", "商品", "收/支"],
                        "row_indexes": [2],
                        "explanation": "第 2 行是字段名, 下一行开始是交易记录。",
                    },
                },
                "field_mappings": [
                    {
                        "target_field": "transaction_date",
                        "source_headers": ["交易时间"],
                        "strategy": "date_parse",
                        "confidence": 0.99,
                        "evidence": evidence,
                    },
                    {
                        "target_field": "amount",
                        "source_headers": ["金额(元)"],
                        "strategy": "decimal_parse",
                        "confidence": 0.99,
                        "evidence": evidence,
                    },
                    {
                        "target_field": "source_transaction_id",
                        "source_headers": ["交易单号"],
                        "strategy": "trim",
                        "confidence": 0.99,
                        "evidence": evidence,
                    },
                    {
                        "target_field": "currency",
                        "source_headers": [],
                        "strategy": "constant",
                        "constant_value": "CNY",
                        "confidence": 0.99,
                        "evidence": evidence,
                    },
                ],
                "direction_rule": {
                    "source_header": "收/支",
                    "amount_sign": "absolute",
                    "value_map": {
                        "收入": "income",
                        "支出": "expense",
                        "/": "neutral",
                    },
                    "confidence": 0.99,
                    "evidence": evidence,
                },
                "description_rule": {
                    "source_headers": ["备注", "商品", "交易对方"],
                    "strategy": "first_non_placeholder",
                    "placeholders": ["", "/", "-", "--"],
                    "confidence": 0.97,
                    "evidence": evidence,
                },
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
    rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert analyzed.header_row == 2
    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert analyzed.counts["included"] == 2
    assert rows is not None
    assert sum(row.decision == "pending" for row in rows.items) == 1
    assert [row.normalized_data.get("transaction_type") for row in rows.items] == [
        "expense",
        "income",
        "unknown",
    ]
    assert [row.normalized_data.get("description") for row in rows.items] == [
        "电竞蜂网咖",
        "Alice",
        "零钱提现",
    ]
    assert rows.items[2].issues[0]["code"] == "neutral_transaction"


async def test_unsigned_amounts_fail_closed_without_direction_rule() -> None:
    store, session = await _seed_import(
        b"Date,Amount,Kind\n2026-07-01,42.50,out\n2026-07-02,10.00,in\n"
    )
    evidence = {
        "source_headers": ["Date", "Amount"],
        "source_values": ["2026-07-01", "42.50"],
        "row_indexes": [0],
        "explanation": "The columns contain dates and unsigned amounts.",
    }
    ai_result = CsvMappingResult.model_validate(
        {
            "status": "ready",
            "plan": {
                "header_selection": {
                    "header_row_index": 0,
                    "data_start_row_index": 1,
                    "confidence": 0.99,
                    "evidence": evidence,
                },
                "field_mappings": [
                    {
                        "target_field": "transaction_date",
                        "source_headers": ["Date"],
                        "strategy": "date_parse",
                        "confidence": 0.99,
                        "evidence": evidence,
                    },
                    {
                        "target_field": "amount",
                        "source_headers": ["Amount"],
                        "strategy": "decimal_parse",
                        "confidence": 0.99,
                        "evidence": evidence,
                    },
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
    rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert analyzed.counts["included"] == 0
    assert analyzed.mapping["execution_blocked"] is True
    assert rows is not None
    assert sum(row.decision == "pending" for row in rows.items) == 2
    assert all(row.normalized_data == {} for row in rows.items)
    assert all(row.issues[0]["code"] == "incomplete_schema_plan" for row in rows.items)
