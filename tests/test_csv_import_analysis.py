from __future__ import annotations

import base64
import json
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from vestry.imports.ai_mapping import CsvMappingResult
from vestry.imports.analysis import (
    CsvImportAnalysisContext,
    CsvImportAnalysisService,
    _infer_complete_direction_values,
    category_proposal_key,
    detect_category_hierarchy_pair,
)
from vestry.imports.contracts import (
    CsvImportProgress,
    CsvImportRow,
    CsvImportSession,
    CsvImportStatus,
)
from vestry.imports.fx_preflight import apply_historical_fx_preflight
from vestry.imports.matching import (
    ExistingAccount,
    ExistingCategory,
    ExistingTransaction,
)
from vestry.imports.parser import parse_csv
from vestry.imports.semantic_analysis import (
    CsvSemanticBatchResult,
    CsvSemanticClassification,
    CsvSemanticDecision,
)
from vestry.imports.store import InMemoryCsvImportStore
from vestry.ledger.currencies import supported_currency_codes
from vestry.presentation.schemas.csv_imports import CsvImportSessionResponse


async def _seed_import(
    raw_bytes: bytes,
    *,
    filename: str = "statement.csv",
    session_id: UUID = UUID("00000000-0000-0000-0000-000000000111"),
    ai_enabled: bool = False,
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
        mapping={"ai_enabled": ai_enabled},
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


def _context_provider_for(
    *accounts: ExistingAccount,
    default_currency: str = "HKD",
) -> Callable[[str, UUID], Awaitable[CsvImportAnalysisContext]]:
    async def provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=accounts,
            default_currency=default_currency,
        )

    return provider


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
            b"Date,Description,Amount,Currency,Account,Category,Tag\n"
            b"2026-07-01,Coffee,-42.50,HKD,Daily card,Food / Dining,Daily Expenses\n"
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


async def test_analysis_uses_ledger_reporting_currency_for_cash_flow_summary() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Currency\n"
        b"2026-01-01,Salary,12000,HKD\n"
        b"2026-01-02,Rent,-6000,HKD\n"
        b"2026-02-01,Salary,12000,HKD\n"
        b"2026-02-28,Rent,-6000,HKD\n"
    )

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=_context_provider_for(default_currency="HKD"),
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )

    summary = analyzed.mapping["cash_flow_summary"]
    assert analyzed.mapping["default_currency"] == "HKD"
    assert summary["reporting_currency"] == "HKD"
    assert summary["complete_months"] == ["2026-01", "2026-02"]
    assert summary["average_monthly_income"] == "12000.00"
    assert summary["average_monthly_spending"] == "6000.00"
    assert summary["income_stability"] == "stable"
    public = CsvImportSessionResponse.from_domain(analyzed)
    assert public.cash_flow_summary is not None
    assert public.cash_flow_summary.average_monthly_income == "12000.00"


async def test_analysis_blocks_foreign_purchase_when_historical_fx_is_missing() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Currency,Account\n"
        b"2026-07-01,Foreign purchase,-10.00,USD,Daily card\n"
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

    async def historical_rates(_owner, _ledger, _requests):
        return {}

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
        historical_fx_rate_provider=historical_rates,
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
    assert analyzed.mapping["fx_preflight"]["missing_rows"] == 1
    assert analyzed.mapping["requires_historical_fx_input"] is True
    assert rows is not None
    assert rows.items[0].decision == "include"
    assert {issue["code"] for issue in rows.items[0].issues} >= {
        "missing_historical_fx_rate"
    }


async def test_analysis_marks_row_pending_when_account_cannot_be_materialized(
    monkeypatch,
) -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Currency,Account\n"
        b"2026-07-01,Coffee,-42.50,HKD,Daily card\n"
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

    async def orphan_account_after_analysis(rows, **_kwargs):
        return tuple(
            replace(
                row,
                normalized_data={
                    **row.normalized_data,
                    "account": {
                        "id": None,
                        "name": "Daily card",
                        "proposal_key": "orphan-account-proposal",
                    },
                },
            )
            for row in rows
        )

    monkeypatch.setattr(
        "vestry.imports.analysis.apply_historical_fx_preflight",
        orphan_account_after_analysis,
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
    # Proposal present but not approved → unapproved only (not unresolved).
    assert {issue["code"] for issue in rows.items[0].issues} >= {"unapproved_account"}
    assert "unresolved_account" not in {issue["code"] for issue in rows.items[0].issues}


async def test_analysis_uses_persisted_historical_fx_preflight_rate() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Currency,Account\n"
        b"2026-07-01,Foreign purchase,-10.00,USD,Daily card\n"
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

    async def historical_rates(_owner, _ledger, requests):
        return {request: Decimal("7.8") for request in requests}

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
        historical_fx_rate_provider=historical_rates,
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )

    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert analyzed.mapping["fx_preflight"] == {
        "required_rows": 1,
        "available_rows": 1,
        "actual_settlement_rows": 0,
        "executed_rate_rows": 0,
        "assumed_same_currency_transfer_rows": 0,
        "missing_rows": 0,
        "missing_historical_rate_rows": 0,
        "missing_transfer_settlement_rows": 0,
    }
    assert analyzed.mapping["requires_historical_fx_input"] is False


async def test_analysis_prefers_statement_settlement_over_historical_fx() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Currency,Account,Settled Amount,Settled Currency\n"
        b"2026-07-01,Foreign purchase,-10.00,USD,Daily card,78.25,HKD\n"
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

    async def historical_rates(_owner, _ledger, _requests):
        raise AssertionError("an actual statement settlement must win")

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
        historical_fx_rate_provider=historical_rates,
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
    assert analyzed.mapping["fx_preflight"]["actual_settlement_rows"] == 1
    assert rows is not None
    assert rows.items[0].normalized_data["settled_amount"] == 78.25
    assert rows.items[0].normalized_data["settled_currency"] == "HKD"


async def test_analysis_materializes_mapped_executed_fx_rate() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Currency,Account,Executed FX Rate\n"
        b"2026-07-01,Foreign purchase,-10.00,USD,Daily card,7.825\n"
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

    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert analyzed.mapping["fx_preflight"]["executed_rate_rows"] == 1
    assert rows is not None
    assert rows.items[0].normalized_data["settled_amount"] == "78.25"
    assert rows.items[0].normalized_data["settled_currency"] == "HKD"


async def test_cross_currency_transfer_requires_actual_settlement() -> None:
    source_id = "00000000-0000-0000-0000-000000000333"
    destination_id = "00000000-0000-0000-0000-000000000444"
    row = CsvImportRow(
        id=UUID("00000000-0000-0000-0000-000000000555"),
        row_number=1,
        raw_data={},
        normalized_data={
            "date": "2026-07-01",
            "amount": 100,
            "currency": "USD",
            "transaction_type": "transfer",
            "account": {"id": source_id, "name": "Source"},
            "counter_account": {"id": destination_id, "name": "Destination"},
        },
        confidence=1,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )

    async def historical_rates(_owner, _ledger, _requests):
        raise AssertionError("a market rate cannot invent a transfer settlement")

    mapping = {}
    result = await apply_historical_fx_preflight(
        (row,),
        owner_user_id="owner-1",
        ledger_id=UUID("00000000-0000-0000-0000-000000000222"),
        accounts=(
            ExistingAccount(source_id, "Source", "HKD"),
            ExistingAccount(destination_id, "Destination", "JPY"),
        ),
        account_matches=(),
        mapping=mapping,
        rate_provider=historical_rates,
    )

    assert result[0].decision == "include"
    assert result[0].issues[0]["code"] == ("cross_currency_transfer_missing_settlement")
    # Booked row currency (USD), not the source account native (HKD).
    assert "from USD to JPY" in result[0].issues[0]["message"]
    assert mapping["requires_historical_fx_input"] is True


async def test_transfer_to_unknown_currency_account_assumes_same_currency() -> None:
    """A transfer into a new account inherits the row currency as settlement."""

    source_id = "00000000-0000-0000-0000-000000000333"
    row = CsvImportRow(
        id=UUID("00000000-0000-0000-0000-000000000555"),
        row_number=1,
        raw_data={},
        normalized_data={
            "date": "2026-05-24",
            "amount": 1000,
            "currency": "CNY",
            "transaction_type": "transfer",
            "account": {"id": source_id, "name": "招商银行"},
            "counter_account": {"name": "工商银行"},
        },
        confidence=1,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )

    async def historical_rates(_owner, _ledger, _requests):
        raise AssertionError("a same-currency transfer needs no market rate")

    mapping = {}
    result = await apply_historical_fx_preflight(
        (row,),
        owner_user_id="owner-1",
        ledger_id=UUID("00000000-0000-0000-0000-000000000222"),
        accounts=(ExistingAccount(source_id, "招商银行", "CNY"),),
        account_matches=(),
        mapping=mapping,
        rate_provider=historical_rates,
    )

    assert result[0].decision == "include"
    assert result[0].issues == ()
    assert result[0].normalized_data["settled_amount"] == "1000.00"
    assert result[0].normalized_data["settled_currency"] == "CNY"
    assert result[0].normalized_data["settlement_confirmed"] is False
    assert mapping["fx_preflight"]["assumed_same_currency_transfer_rows"] == 1
    assert mapping["requires_historical_fx_input"] is False


async def test_complete_structural_mapping_skips_file_schema_ai() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Account\n"
        b"2026-07-01,Coffee,-42.50,Wallet\n"
        b"2026-07-02,Salary,2500.00,Wallet\n"
    )
    calls = 0

    async def ai_analyzer(_profile, _mapping):
        nonlocal calls
        calls += 1
        raise AssertionError("a complete deterministic schema must not call AI")

    analyzed = await CsvImportAnalysisService(
        store=store,
        ai_mapping_analyzer=ai_analyzer,
        context_provider=_context_provider_for(
            ExistingAccount(
                "00000000-0000-0000-0000-000000000333",
                "Wallet",
                "HKD",
            )
        ),
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )

    assert calls == 0
    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert analyzed.mapping["analysis_strategy"] == {
        "schema": "deterministic",
        "ai_enabled": False,
        "ai_attempted": False,
        "ai_used": False,
        "reasons": [],
    }


async def test_disabled_ai_never_invokes_schema_or_semantic_analyzers() -> None:
    store, session = await _seed_import(
        b"Date,Amount,Description\n2026-07-01,42.50,Transfer to Alice\n"
    )

    async def ai_analyzer(_profile, _mapping):
        raise AssertionError("schema AI must remain disabled")

    async def semantic_analyzer(_rows, _mapping, _context):
        raise AssertionError("semantic AI must remain disabled")

    analyzed = await CsvImportAnalysisService(
        store=store,
        ai_mapping_analyzer=ai_analyzer,
        semantic_analyzer=semantic_analyzer,
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )

    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert analyzed.mapping["analysis_strategy"]["ai_enabled"] is False
    assert analyzed.mapping["analysis_strategy"]["ai_attempted"] is False
    assert analyzed.mapping["analysis_strategy"]["ai_used"] is False


async def test_new_user_confirms_default_account_currency_before_proposal() -> None:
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

    currency_question = next(
        question
        for question in analyzed.mapping["questions"]
        if question.get("id") == "default_account_currency"
    )
    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert {option["value"] for option in currency_question["options"]} == set(
        supported_currency_codes()
    )
    assert rows is not None
    assert rows.items[0].decision == "include"

    saved = await store.update_mapping(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=analyzed.version,
        mapping={
            **analyzed.mapping,
            "clarification_answers": {"default_account_currency": "HKD"},
        },
    )
    queued = await store.queue_analysis(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=saved.version,
    )
    reanalyzed = await CsvImportAnalysisService(store=store).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=queued.version,
    )
    rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert reanalyzed.status is CsvImportStatus.NEEDS_INPUT
    assert reanalyzed.account_matches == (
        {
            "source_value": "HSBC current account",
            "entity_id": None,
            "entity_name": "HSBC current account",
            "resolution": "create",
            "confidence": 1.0,
            "currency": "HKD",
            "account_type": "asset",
            "card_last4": None,
            "proposal_key": "default-account",
            "transaction_count": 1,
        },
    )
    assert reanalyzed.mapping["default_account_proposal"]["opening_balance"] == 0
    assert rows is not None
    assert rows.items[0].decision == "include"
    assert rows.items[0].normalized_data["account"]["proposal_key"] == "default-account"


async def test_analysis_detects_base64_json_source_ids_deterministically() -> None:
    metadata = base64.b64encode(
        json.dumps({"id": "cookie-transaction-1"}).encode()
    ).decode()
    store, session = await _seed_import(
        (
            f"Date,Description,Amount,Other\n2026-07-01,Coffee,-42.50,{metadata}\n"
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


def test_detect_category_hierarchy_pair_is_source_agnostic() -> None:
    assert detect_category_hierarchy_pair(
        ["Date", "Amount", "一级分类", "二级分类"]
    ) == ("一级分类", "二级分类")
    assert detect_category_hierarchy_pair(
        ["Date", "Category", "Subcategory", "Amount"]
    ) == ("Category", "Subcategory")
    assert detect_category_hierarchy_pair(
        ["Parent Category", "Child Category", "Memo"]
    ) == ("Parent Category", "Child Category")
    assert detect_category_hierarchy_pair(
        ["Primary Category", "Secondary Category"]
    ) == ("Primary Category", "Secondary Category")
    assert detect_category_hierarchy_pair(["Category 1", "Category 2", "Amount"]) == (
        "Category 1",
        "Category 2",
    )
    assert detect_category_hierarchy_pair(["主分类", "子分类"]) == ("主分类", "子分类")
    # Single category column or unrelated headers → no pair.
    assert detect_category_hierarchy_pair(["Date", "Category", "Amount"]) == (
        None,
        None,
    )
    assert detect_category_hierarchy_pair(["电子分类", "金额"]) == (None, None)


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


async def test_analysis_combines_english_category_subcategory_columns() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Category,Subcategory\n"
        b"2026-07-01,Spotify,-19.41,Subscriptions,Streaming\n"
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

    assert analyzed.mapping["category"]["strategy"] == "combine"
    assert analyzed.mapping["category"]["source_columns"] == [
        "Category",
        "Subcategory",
    ]
    assert rows is not None
    assert rows.items[0].normalized_data["category"]["path"] == [
        "Subscriptions",
        "Streaming",
    ]


async def test_analysis_counts_rows_per_category_match() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Category,Subcategory\n"
        b"2026-07-01,Spotify,-19.41,Subscriptions,Streaming\n"
        b"2026-07-02,Netflix,-15.00,Subscriptions,Streaming\n"
        b"2026-07-03,Bus,-3.00,Transport,\n"
    )

    analyzed = await CsvImportAnalysisService(store=store).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )

    counts_by_path = {
        tuple(match.get("path") or []): match.get("transaction_count")
        for match in analyzed.category_matches
    }
    assert counts_by_path[("Subscriptions", "Streaming")] == 2
    assert counts_by_path[("Transport",)] == 1


async def test_analysis_keeps_parent_category_source_paths_without_leaf_issue() -> None:
    """Source paths stay verbatim and parent rows do not gain a leaf-only issue."""

    store, session = await _seed_import(
        (
            "Date,Description,Amount,一级分类,二级分类\n"
            "2026-07-01,iCloud+,-68.00,App 订阅,\n"
            "2026-07-02,Linear,-18.00,App 订阅,\n"
            "2026-07-03,Linear,-18.00,App 订阅,效率\n"
            "2026-07-04,Spotify Premium,-19.41,App 订阅,影音娱乐\n"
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
    paths_by_description: dict[str, list[list[str]]] = {}
    for row in rows.items:
        paths_by_description.setdefault(
            str(row.normalized_data["description"]), []
        ).append(row.normalized_data["category"]["path"])
    assert paths_by_description["iCloud+"] == [["App 订阅"]]
    assert paths_by_description["Linear"] == [
        ["App 订阅"],
        ["App 订阅", "效率"],
    ]
    assert paths_by_description["Spotify Premium"] == [["App 订阅", "影音娱乐"]]
    parent_only_rows = [
        row
        for row in rows.items
        if row.normalized_data["category"]["path"] == ["App 订阅"]
    ]
    assert len(parent_only_rows) == 2
    assert all(
        "source_parent_category_requires_leaf"
        not in {str(issue.get("code") or "") for issue in row.issues}
        for row in parent_only_rows
    )


async def test_analysis_does_not_infer_categories_for_uncategorized_rows() -> None:
    """Without a CSV category column, rows stay uncategorized for the wizard."""

    store, session = await _seed_import(
        b"Date,Description,Amount\n"
        b"2026-07-01,Starbucks Coffee,-42.00\n"
        b"2026-07-02,MTR fare,-11.50\n"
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

    assert rows is not None
    assert all("category" not in row.normalized_data for row in rows.items)
    assert analyzed.category_matches == ()


def test_category_proposal_keys_distinguish_separator_containing_leaves() -> None:
    assert category_proposal_key("expense", ("A", "B/C")) != (
        category_proposal_key("expense", ("A", "B", "C"))
    )


async def test_cookie_export_maps_schema_without_ai_and_keeps_parent_category() -> None:
    store, session = await _seed_import(
        (
            "Cookie 账单,,,,,,,,,,\n"
            "时间,收支,一级分类,二级分类,金额,币种,备注,卡包,账本标签,普通标签,其他\n"
            "2026-01-01 08:00,支出,餐饮,咖啡,CN¥42,CNY,,工商银行,日常开支,,eDE=\n"
            "2026-01-02 09:00,收入,工资,,HK$25000,HKD,Salary,"
            "汇丰One(3197),固定收入,,eDI=\n"
            "2026-01-03 10:00,支出,App 订阅,影音娱乐,CN¥19.41,CNY,Spotify,"
            "工商银行,固定支出,,eDM=\n"
            "2026-01-04 11:00,支出,App 订阅,,CN¥68,CNY,iCloud+,工商银行,"
            "固定支出,,eDQ=\n"
        ).encode(),
        filename="Cookie账单.csv",
    )

    async def ai_analyzer(_profile, _mapping):
        raise AssertionError("the Cookie schema is deterministic")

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

    assert analyzed.mapping["analysis_strategy"]["schema"] == "deterministic"
    assert analyzed.mapping["amount"]["mode"] == "absolute_with_direction"
    assert analyzed.mapping["direction"]["values"] == {
        "支出": "expense",
        "收入": "income",
    }
    assert analyzed.mapping["category"]["strategy"] == "combine"
    assert analyzed.mapping["category"]["source_columns"] == ["一级分类", "二级分类"]
    assert analyzed.mapping["tags_source"]["column"] == "账本标签"
    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert len(analyzed.account_matches) == 2
    paths = {tuple(match.get("path") or []) for match in analyzed.category_matches}
    assert paths == {
        ("App 订阅",),
        ("App 订阅", "影音娱乐"),
        ("餐饮", "咖啡"),
        ("工资",),
    }
    assert rows is not None
    assert [row.normalized_data["transaction_type"] for row in rows.items] == [
        "expense",
        "income",
        "expense",
        "expense",
    ]
    assert rows.items[0].normalized_data["description"] == "咖啡"
    assert rows.items[2].normalized_data["category"]["path"] == ["App 订阅", "影音娱乐"]
    assert {str(issue.get("code") or "") for issue in rows.items[3].issues}.isdisjoint(
        {"source_parent_category_requires_leaf"}
    )


def test_direction_alias_inference_supports_english_and_chinese_transfer() -> None:
    profile = parse_csv(
        (
            "Date,Amount,Transaction type\n"
            "2026-07-01,10,Expense\n"
            "2026-07-02,20,收入\n"
            "2026-07-03,30,Transfer\n"
            "2026-07-04,40,轉賬\n"
        ).encode(),
        "directions.csv",
    )

    assert _infer_complete_direction_values(
        profile,
        {"column": "Transaction type"},
    ) == {
        "Expense": "expense",
        "收入": "income",
        "Transfer": "transfer",
        "轉賬": "transfer",
    }


async def test_transaction_currency_mix_uses_most_frequent_native_currency() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Currency,Account\n"
        b"2026-07-01,Coffee,-42.50,HKD,Wallet\n"
        b"2026-07-02,Book,-12.00,USD,Wallet\n"
        b"2026-07-03,Lunch,-55.00,HKD,Wallet\n"
    )

    async def historical_rates(_owner, _ledger, requests):
        return {request: Decimal("7.8") for request in requests}

    analyzed = await CsvImportAnalysisService(
        store=store,
        historical_fx_rate_provider=historical_rates,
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

    assert rows is not None
    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert [question["field"] for question in analyzed.mapping["questions"]] == ["rows"]
    assert [
        (match["source_value"], match["currency"]) for match in analyzed.account_matches
    ] == [("Wallet", "HKD")]
    assert (
        len({row.normalized_data["account"]["proposal_key"] for row in rows.items}) == 1
    )
    assert analyzed.mapping["fx_preflight"] == {
        "required_rows": 1,
        "available_rows": 1,
        "actual_settlement_rows": 0,
        "executed_rate_rows": 0,
        "assumed_same_currency_transfer_rows": 0,
        "missing_rows": 0,
        "missing_historical_rate_rows": 0,
        "missing_transfer_settlement_rows": 0,
    }


async def test_multicurrency_source_alias_reuses_one_fuzzy_ledger_account() -> None:
    store, session = await _seed_import(
        (
            "Date,Description,Amount,Currency,Account\n"
            "2026-07-01,iCloud+,-68.00,CNY,工商银行\n"
            "2026-07-02,Restaurant,-107.20,HKD,工商银行\n"
            "2026-07-03,YouTube,-19.72,CNY,工商银行\n"
        ).encode()
    )
    account_id = "00000000-0000-0000-0000-000000000333"

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(
                ExistingAccount(
                    account_id=account_id,
                    name="工商银行储蓄卡(3423)",
                    currency="CNY",
                    card_last4="3423",
                ),
            ),
            default_currency="CNY",
        )

    async def historical_rates(_owner, _ledger, requests):
        return {request: Decimal("0.92") for request in requests}

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
        historical_fx_rate_provider=historical_rates,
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
    assert not any(
        str(question.get("id") or "").startswith("account_")
        for question in analyzed.mapping["questions"]
    )
    assert rows is not None
    assert {row.normalized_data["account"]["id"] for row in rows.items} == {account_id}


async def test_ambiguous_multi_currency_account_asks_in_file_setup() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Currency,Account\n"
        b"2026-07-01,Coffee,-42.50,HKD,Wallet\n"
        b"2026-07-02,Book,-12.00,USD,Wallet\n"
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

    currency_question = next(
        question
        for question in analyzed.mapping["questions"]
        if str(question.get("id") or "").startswith("account_currency:")
    )
    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert currency_question["question"] == "What is the native currency of Wallet?"
    assert {option["value"] for option in currency_question["options"]} == set(
        supported_currency_codes()
    )
    assert rows is not None
    assert all(row.decision == "include" for row in rows.items)
    assert all(
        row.issues[0]["code"] == "unresolved_account_currency" for row in rows.items
    )

    saved = await store.update_mapping(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=analyzed.version,
        mapping={
            **analyzed.mapping,
            "clarification_answers": {currency_question["id"]: "HKD"},
        },
    )
    queued = await store.queue_analysis(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=saved.version,
    )
    assert saved is not None
    reanalyzed = await CsvImportAnalysisService(store=store).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=queued.version,
    )
    rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert not any(
        str(question.get("id") or "").startswith("account_currency:")
        for question in reanalyzed.mapping["questions"]
    )
    assert [
        (match["source_value"], match["currency"])
        for match in reanalyzed.account_matches
    ] == [("Wallet", "HKD")]
    assert rows is not None
    assert all(
        row.normalized_data["account"]["proposal_key"] == "account-127f5fb7cb571167"
        for row in rows.items
    )
    assert all(
        all(issue.get("code") != "unresolved_account_currency" for issue in row.issues)
        for row in rows.items
    )


async def test_single_currency_source_uses_that_currency_as_native() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Currency,Account\n"
        b"2026-07-01,Book,-12.00,USD,Travel card\n"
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

    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert [question["field"] for question in analyzed.mapping["questions"]] == ["rows"]
    assert [
        (match["source_value"], match["currency"]) for match in analyzed.account_matches
    ] == [("Travel card", "USD")]
    assert rows is not None
    assert rows.items[0].normalized_data["account"]["proposal_key"] == (
        "account-816464282e17cdb7"
    )


async def test_account_confirmation_preserves_csv_amount_currency() -> None:
    store, session = await _seed_import(
        (
            "交易时间,商品,收/支,金额,币种,支付方式\n"
            "2026-07-01 10:00:00,咖啡,支出,24.90,,零钱\n"
            "2026-07-01 11:00:00,车票,支出,20.00 US$,,旅行卡\n"
            "2026-07-01 12:00:00,午餐,支出,10.00,N/A,\n"
            "2026-07-01 13:00:00,酒店,支出,30.00,EUR,旅行卡\n"
        ).encode()
    )

    analyzed = await CsvImportAnalysisService(store=store).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )
    before = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )
    assert before is not None
    assert [row.normalized_data["_currency_provenance"] for row in before.items] == [
        "fallback",
        "csv_amount",
        "fallback",
        "csv_column",
    ]

    assignments = [
        {
            "source_value": match["source_value"],
            "proposal_key": match["proposal_key"],
            "name": match["entity_name"],
            "account_type": "asset",
            "currency": "CNY",
        }
        for match in analyzed.account_matches
    ]
    confirmed = await store.confirm_accounts(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=analyzed.version,
        assignments=assignments,
    )
    after = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert after is not None
    assert [row.normalized_data["currency"] for row in after.items] == [
        "CNY",
        "USD",
        "HKD",
        "EUR",
    ]
    assert [row.normalized_data["_currency_provenance"] for row in after.items] == [
        "account",
        "csv_amount",
        "fallback",
        "csv_column",
    ]

    assigned = await store.assign_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=confirmed.version,
        row_ids={after.items[2].id},
        field="account",
        entity=dict(after.items[0].normalized_data["account"]),
    )
    assigned_row = await store.get_row(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        row_id=after.items[2].id,
    )
    assert assigned.version > confirmed.version
    assert assigned_row is not None
    assert assigned_row.normalized_data["currency"] == "CNY"
    assert assigned_row.normalized_data["_currency_provenance"] == "account"

    # Open imports created before provenance tracking hydrate by the same
    # mapping/account contract instead of retaining their reporting fallback.
    legacy_data = dict(store._rows[session.id][0].normalized_data)
    legacy_data.pop("_currency_provenance")
    legacy_data["currency"] = "HKD"
    store._rows[session.id][0] = replace(
        store._rows[session.id][0],
        normalized_data=legacy_data,
    )
    legacy = await store.get_row(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        row_id=store._rows[session.id][0].id,
    )
    assert legacy is not None
    assert legacy.normalized_data["currency"] == "CNY"
    assert legacy.normalized_data["_currency_provenance"] == "account"


async def test_same_name_ledger_accounts_require_one_file_setup_choice() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Currency,Account\n"
        b"2026-07-01,Coffee,-42.50,HKD,Daily card\n"
        b"2026-07-02,Book,-12.00,USD,Daily card\n"
    )
    hkd_account_id = "00000000-0000-0000-0000-000000000333"
    usd_account_id = "00000000-0000-0000-0000-000000000444"

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(
                ExistingAccount(hkd_account_id, "Daily card", "HKD", card_last4="1111"),
                ExistingAccount(usd_account_id, "Daily card", "USD", card_last4="2222"),
            ),
            default_currency="HKD",
        )

    service = CsvImportAnalysisService(store=store, context_provider=context_provider)
    analyzed = await service.analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )
    question = next(
        question
        for question in analyzed.mapping["questions"]
        if str(question.get("id") or "").startswith("account_match:")
    )
    rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert question["options"] == [
        {
            "value": hkd_account_id,
            "label": "Daily card · •••• 1111 · HKD",
            "account_id": hkd_account_id,
            "name": "Daily card",
            "currency": "HKD",
        },
        {
            "value": usd_account_id,
            "label": "Daily card · •••• 2222 · USD",
            "account_id": usd_account_id,
            "name": "Daily card",
            "currency": "USD",
        },
    ]
    assert rows is not None
    assert all(row.decision == "include" for row in rows.items)

    saved = await store.update_mapping(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=analyzed.version,
        mapping={
            **analyzed.mapping,
            "clarification_answers": {question["id"]: hkd_account_id},
        },
    )
    queued = await store.queue_analysis(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=saved.version,
    )
    reanalyzed = await service.analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=queued.version,
    )
    rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert not any(
        str(item.get("id") or "").startswith("account_match:")
        for item in reanalyzed.mapping["questions"]
    )
    assert rows is not None
    assert {row.normalized_data["account"]["id"] for row in rows.items} == {
        hkd_account_id
    }
    assert reanalyzed.account_matches[0]["matched_via"] == "file_setup"


async def test_foreign_currency_row_reuses_unique_named_ledger_account() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Currency,Account\n"
        b"2026-07-01,Book,-12.00,USD,Daily card\n"
    )
    account_id = "00000000-0000-0000-0000-000000000333"

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(
                ExistingAccount(
                    account_id=account_id,
                    name="Daily card",
                    currency="HKD",
                ),
            ),
            default_currency="HKD",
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

    assert analyzed.account_matches == (
        {
            "source_value": "Daily card",
            "entity_id": account_id,
            "entity_name": "Daily card",
            "resolution": "reuse",
            "confidence": 1.0,
            "currency": "HKD",
            "account_type": None,
            "matched_via": "ledger_name",
            "transaction_count": 1,
        },
    )
    assert rows is not None
    assert rows.items[0].normalized_data["account"]["id"] == account_id


async def test_analysis_adds_deterministic_subscription_candidate() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Currency,Account\n"
        b"2026-01-12,Netflix Premium,-88.00,HKD,Daily card\n"
        b"2026-02-12,Netflix Premium,-88.00,HKD,Daily card\n"
        b"2026-03-12,Netflix Premium,-88.00,HKD,Daily card\n"
    )

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=_context_provider_for(
            ExistingAccount(
                "00000000-0000-0000-0000-000000000333",
                "Daily card",
                "HKD",
            )
        ),
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )

    subscriptions = analyzed.mapping["candidate_proposals"]["subscriptions"]
    assert len(subscriptions) == 1
    assert subscriptions[0]["merchant"] == "Netflix Premium"
    assert subscriptions[0]["cadence"] == "monthly"
    assert subscriptions[0]["evidence"]["deterministic"] is True


async def test_wechat_export_is_fully_mapped_without_ai() -> None:
    store, session = await _seed_import(
        (
            "微信支付账单明细,,,,,,,,,,\n"
            "交易时间,交易类型,交易对方,商品,收/支,金额(元),支付方式,"
            "当前状态,交易单号,商户单号,备注\n"
            "2026-07-01 10:00:00,商户消费,咖啡店,拿铁,支出,¥24.90,零钱,"
            "支付成功,wx-1,merchant-1,/\n"
            "2026-07-01 11:00:00,转账,Alice,转账备注:午餐,收入,¥50.00,/ ,"
            "已存入零钱,wx-2,/,/\n"
            "2026-07-01 12:00:00,零钱提现,/,零钱提现,/,¥100.00,"
            "工商银行储蓄卡(3423),提现已到账,wx-3,/,/\n"
            "2026-07-01 13:00:00,咖啡店-退款,咖啡店,拿铁,收入,¥24.90,零钱,"
            "已全额退款,wx-4,refund-1,/\n"
        ).encode(),
        filename="微信支付账单流水.csv",
    )

    async def ai_analyzer(_profile, _mapping):
        raise AssertionError("the WeChat schema is deterministic")

    analyzed = await CsvImportAnalysisService(
        store=store,
        ai_mapping_analyzer=ai_analyzer,
        context_provider=_context_provider_for(
            ExistingAccount(
                "00000000-0000-0000-0000-000000000333",
                "零钱",
                "CNY",
            ),
            ExistingAccount(
                "00000000-0000-0000-0000-000000000444",
                "工商银行储蓄卡(3423)",
                "CNY",
            ),
            default_currency="CNY",
        ),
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
    assert "source_format" not in analyzed.mapping
    assert analyzed.mapping["analysis_strategy"]["schema"] == "deterministic"
    assert {match["source_value"] for match in analyzed.account_matches} == {
        "零钱",
        "工商银行储蓄卡(3423)",
    }
    assert rows is not None
    assert [row.normalized_data["transaction_type"] for row in rows.items] == [
        "expense",
        "income",
        "transfer",
        "income",
    ]
    assert rows.items[0].normalized_data["description"] == "拿铁"
    assert rows.items[2].normalized_data["account"]["name"] == "零钱"
    assert rows.items[2].normalized_data["counter_account"]["name"] == (
        "工商银行储蓄卡(3423)"
    )
    assert rows.items[3].relationship["classification"] == "refund"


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
        b"2026-07-03,Credit card repayment,-500.00,Wallet\n",
        ai_enabled=True,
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
        context_provider=_context_provider_for(
            ExistingAccount(
                "00000000-0000-0000-0000-000000000333",
                "Wallet",
                "HKD",
            )
        ),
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
    assert rows.items[2].decision == "include"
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
        ("Date,Description,Amount,Account\n" + csv_rows).encode(),
        ai_enabled=True,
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
        context_provider=_context_provider_for(
            ExistingAccount(
                "00000000-0000-0000-0000-000000000333",
                "Wallet",
                "HKD",
            )
        ),
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )

    assert calls == [(2, 101), (3, 101)]
    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert analyzed.mapping["semantic_analysis"]["deep_review_triggered"] is True
    assert analyzed.mapping["semantic_analysis"]["manual_confirmation"] == 0


async def test_high_confidence_card_payment_becomes_deterministic_transfer() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Account,Category\n"
        b"2026-07-03,Credit card repayment,-500.00,Wallet,Debt payment\n",
        ai_enabled=True,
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

    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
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
        ).encode(),
        ai_enabled=True,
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

    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert rows is not None
    assert rows.items[0].decision == "include"
    assert rows.items[0].normalized_data["transaction_type"] == "transfer"
    assert rows.items[0].normalized_data["account"]["id"] == wallet_id
    assert rows.items[0].normalized_data["counter_account"]["id"] == card_id
    assert rows.items[1].decision == "exclude"
    assert rows.items[1].relationship["status"] == "mirrored_row_excluded"


async def test_cookie_cross_currency_link_collapses_to_bilateral_transfer() -> None:
    destination_metadata = base64.b64encode(
        json.dumps(
            {
                "id": "destination-id",
                "transferBillsId": ["source-id"],
                "typeIsSystem": True,
                "onlyCard": True,
            }
        ).encode()
    ).decode()
    source_metadata = base64.b64encode(
        json.dumps(
            {
                "id": "source-id",
                "transferBillsId": ["destination-id"],
                "typeIsSystem": True,
                "onlyCard": True,
            }
        ).encode()
    ).decode()
    store, session = await _seed_import(
        (
            "Cookie账单(1月1日-12月31日)\n"
            "时间,收支,一级分类,二级分类,金额,币种,备注,卡包,账本标签,普通标签,其他\n"
            '2026-03-08 21:37,收入,转入,,"¥49,999.99",JPY,从「汇丰One」转入,现金,,,'
            f"{destination_metadata}\n"
            '2026-03-08 21:37,支出,转出,,"HK$2,477.4",HKD,'
            "转出到「现金」,汇丰One(3197),,,"
            f"{source_metadata}\n"
        ).encode(),
        filename="Cookie账单.csv",
    )
    cash_id = "00000000-0000-0000-0000-000000000333"
    hsbc_id = "00000000-0000-0000-0000-000000000444"

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(
                ExistingAccount(cash_id, "现金", "JPY"),
                ExistingAccount(hsbc_id, "汇丰One(3197)", "HKD"),
            )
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

    assert rows is not None
    destination, source = rows.items
    assert source.normalized_data["transaction_type"] == "transfer"
    assert source.normalized_data["account"]["id"] == hsbc_id
    assert source.normalized_data["counter_account"]["id"] == cash_id
    assert source.normalized_data["amount"] == 2477.4
    assert source.normalized_data["currency"] == "HKD"
    assert source.normalized_data["settled_amount"] == 49999.99
    assert source.normalized_data["settled_currency"] == "JPY"
    assert "category" not in source.normalized_data
    assert source.relationship["source_account"] == "汇丰One(3197)"
    assert source.relationship["destination_account"] == "现金"
    assert destination.decision == "exclude"
    assert destination.relationship["status"] == "mirrored_row_excluded"
    assert source.decision == "include"
    issue_codes = {
        issue.get("code") for issue in source.issues if isinstance(issue, dict)
    }
    assert "settlement_confirmation_required" in issue_codes
    assert "amount_precision" in issue_codes
    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert analyzed.category_matches == ()

    corrected = await store.update_row_settlement(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=analyzed.version,
        row_id=source.id,
        settled_amount=50_000,
        settled_currency="JPY",
    )
    corrected_rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )

    assert corrected.status is CsvImportStatus.READY
    assert corrected.counts["to_review"] == 0
    assert corrected_rows is not None
    corrected_source = corrected_rows.items[1]
    assert corrected_source.normalized_data["settled_amount"] == "50000"
    assert corrected_source.normalized_data["settlement_confirmed"] is True
    assert corrected_source.issues == ()


async def test_cookie_unlinked_transfer_named_rows_stay_income() -> None:
    """Cookie's “转账” category name is not transfer-pair evidence by itself."""

    metadata_451 = base64.b64encode(
        json.dumps(
            {
                "id": "FCB8326D-EC84-4FC0-A809-F7522EF7F2E5",
                "transferBillsId": [],
                "typeIsSystem": False,
                "onlyCard": False,
                "firstTypeEmoji": "transfer_income",
            }
        ).encode()
    ).decode()
    metadata_560 = base64.b64encode(
        json.dumps(
            {
                "id": "E152A056-41C8-445E-BCD5-3AEBE089E285",
                "transferBillsId": [],
                "typeIsSystem": False,
                "onlyCard": False,
                "firstTypeEmoji": "transfer_income",
            }
        ).encode()
    ).decode()
    store, session = await _seed_import(
        (
            "Cookie账单(1月1日-12月31日)\n"
            "时间,收支,一级分类,二级分类,金额,币种,备注,卡包,账本标签,普通标签,其他\n"
            "2026-03-03 21:46,收入,转账,,CN¥60,CNY,,工商银行,,,"
            f"{metadata_451}\n"
            "2026-02-09 22:19,收入,转账,,CN¥249,CNY,,工商银行,,,"
            f"{metadata_560}\n"
        ).encode(),
        filename="Cookie账单.csv",
    )
    account_id = "00000000-0000-0000-0000-000000000555"
    expense_category_id = "00000000-0000-0000-0000-000000000556"

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(ExistingAccount(account_id, "工商银行", "CNY"),),
            categories=(
                ExistingCategory(
                    expense_category_id,
                    "转账",
                    "expense",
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
    assert rows is not None
    assert [row.normalized_data["transaction_type"] for row in rows.items] == [
        "income",
        "income",
    ]
    assert all("counter_account" not in row.normalized_data for row in rows.items)
    assert all(row.relationship is None for row in rows.items)
    assert all(row.issues == () for row in rows.items)
    assert all(
        row.normalized_data["category"]["type"] == "income" for row in rows.items
    )
    assert len(analyzed.category_matches) == 1
    category_match = analyzed.category_matches[0]
    assert category_match["resolution"] == "create"
    assert category_match["category_type"] == "income"
    assert category_match["entity_id"] is None
    assert category_match["transaction_count"] == 2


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
    queued = await store.queue_analysis(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=corrected.version,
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
        version=queued.version,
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
        b"Date,Description,Amount,Account,Category,Tag\n"
        b"2026-07-01,Coffee,-42.50,Daily card,Food / Cafes,Daily Expenses\n"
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


async def test_fingerprint_duplicates_require_user_decision() -> None:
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

    assert analyzed.status is CsvImportStatus.NEEDS_INPUT
    assert analyzed.counts["duplicates"] == 1
    assert analyzed.counts["included"] == 1
    assert analyzed.counts["excluded"] == 0
    assert rows is not None
    assert rows.items[0].decision == "include"
    assert rows.items[0].duplicate["status"] == "possible"


async def test_distinct_source_ids_avoid_same_file_false_duplicates() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Account,ID\n"
        b"2026-07-01,Coffee,-42.50,Daily card,source-1\n"
        b"2026-07-01,Coffee,-42.50,Daily card,source-2\n"
    )

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=_context_provider_for(
            ExistingAccount(
                "00000000-0000-0000-0000-000000000333",
                "Daily card",
                "HKD",
            )
        ),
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

    assert analyzed.counts["duplicates"] == 0
    assert rows is not None
    assert [row.decision for row in rows.items] == ["include", "include"]


async def test_source_excluded_rows_do_not_create_duplicate_candidates() -> None:
    store, session = await _seed_import(
        b"Date,Description,Amount,Account,Status\n"
        b"2026-07-01,Coffee,-42.50,Daily card,closed\n"
        b"2026-07-01,Coffee,-42.50,Daily card,completed\n"
    )
    account_id = "00000000-0000-0000-0000-000000000333"

    async def context_provider(_owner: str, _ledger: UUID) -> CsvImportAnalysisContext:
        return CsvImportAnalysisContext(
            accounts=(ExistingAccount(account_id, "Daily card", "HKD"),),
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

    assert rows is not None
    assert [row.decision for row in rows.items] == ["exclude", "include"]
    assert all(row.duplicate is None for row in rows.items)
    assert analyzed.counts["duplicates"] == 0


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
    assert rows.items[0].decision == "include"
    assert rows.items[0].duplicate["status"] == "possible"

    resolved = await store.apply_duplicate_decisions(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=analyzed.version,
        row_ids={rows.items[0].id},
        decision="not_duplicate",
    )
    resolved_rows = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=10,
    )
    assert resolved.status is CsvImportStatus.NEEDS_INPUT
    assert resolved_rows is not None
    assert resolved_rows.items[0].duplicate["matches"][0]["decision"] == (
        "not_duplicate"
    )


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

    requested = await store.update_mapping(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
        mapping={
            "ai_enabled": True,
            "ai_enrichment_requested": True,
            "clarification_answers": {"default_account_currency": "HKD"},
        },
    )
    queued = await store.queue_analysis(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=requested.version,
    )
    analyzed = await CsvImportAnalysisService(
        store=store,
        ai_mapping_analyzer=ai_analyzer,
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=queued.version,
    )

    assert analyzed.account_matches[0]["entity_name"] == "BOC Credit Card"
    assert analyzed.account_matches[0]["account_type"] == "credit_card"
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

    requested = await store.update_mapping(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
        mapping={
            "ai_enabled": True,
            "ai_enrichment_requested": True,
            "clarification_answers": {"default_account_currency": "USD"},
        },
    )
    queued = await store.queue_analysis(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=requested.version,
    )
    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
        ai_mapping_analyzer=ai_analyzer,
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=queued.version,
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
        ai_enabled=True,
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
        context_provider=_context_provider_for(
            ExistingAccount(
                "00000000-0000-0000-0000-000000000333",
                "wechat",
                "CNY",
            ),
            default_currency="CNY",
        ),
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
    assert analyzed.counts["included"] == 3
    assert rows is not None
    assert all(row.decision == "include" for row in rows.items)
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
        b"Date,Amount,Kind\n2026-07-01,42.50,out\n2026-07-02,10.00,in\n",
        ai_enabled=True,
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
    assert analyzed.counts["included"] == 2
    assert analyzed.mapping["execution_blocked"] is True
    assert rows is not None
    assert all(row.decision == "include" for row in rows.items)
    assert all(row.normalized_data == {} for row in rows.items)
    assert all(row.issues[0]["code"] == "incomplete_schema_plan" for row in rows.items)
