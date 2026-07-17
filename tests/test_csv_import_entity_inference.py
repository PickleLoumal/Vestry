from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from vestry.imports.analysis import (
    CsvImportAnalysisContext,
    CsvImportAnalysisService,
)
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

_SESSION_ID = UUID("00000000-0000-0000-0000-000000000111")
_LEDGER_ID = UUID("00000000-0000-0000-0000-000000000222")
_ACCOUNT_ID = "00000000-0000-0000-0000-000000000333"
_FOOD_ID = "00000000-0000-0000-0000-000000000444"
_DINING_ID = "00000000-0000-0000-0000-000000000555"


async def _analyze(
    raw_bytes: bytes,
    *,
    context: CsvImportAnalysisContext,
) -> tuple[CsvImportSession, tuple]:
    now = datetime.now(timezone.utc)
    store = InMemoryCsvImportStore()
    session = CsvImportSession(
        id=_SESSION_ID,
        owner_user_id="owner-1",
        ledger_id=_LEDGER_ID,
        status=CsvImportStatus.QUEUED,
        filename="statement.csv",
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
        mapping={"ai_enabled": False},
        account_matches=(),
        category_matches=(),
        allowed_actions=("view",),
        last_error=None,
        raw_expires_at=now + timedelta(days=7),
        created_at=now,
        updated_at=now,
    )
    await store.create_session(session, raw_bytes=raw_bytes)

    async def context_provider(
        _owner_user_id: str,
        _ledger_id: UUID,
    ) -> CsvImportAnalysisContext:
        return context

    analyzed = await CsvImportAnalysisService(
        store=store,
        context_provider=context_provider,
    ).analyze_import(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        version=session.version,
    )
    page = await store.list_rows(
        session_id=session.id,
        owner_user_id=session.owner_user_id,
        page=1,
        page_size=20,
    )
    assert page is not None
    return analyzed, page.items


def _ledger_context(
    *,
    transactions: tuple[ExistingTransaction, ...] = (),
    categories: tuple[ExistingCategory, ...] | None = None,
) -> CsvImportAnalysisContext:
    return CsvImportAnalysisContext(
        accounts=(ExistingAccount(_ACCOUNT_ID, "Daily card", "HKD"),),
        categories=(
            categories
            if categories is not None
            else (
                ExistingCategory(_FOOD_ID, "Food", "expense"),
                ExistingCategory(
                    _DINING_ID,
                    "Dining out",
                    "expense",
                    parent_id=_FOOD_ID,
                ),
            )
        ),
        transactions=transactions,
        default_currency="HKD",
    )


async def test_exact_ledger_description_reuses_historical_leaf_category() -> None:
    analyzed, rows = await _analyze(
        b"Date,Description,Amount,Account\n"
        b"2026-07-01,NETFLIX.COM,-88.00,Daily card\n",
        context=_ledger_context(
            transactions=(
                ExistingTransaction(
                    transaction_id="history-1",
                    account_id=_ACCOUNT_ID,
                    booked_on=date(2026, 6, 1),
                    amount=Decimal("88.00"),
                    currency="HKD",
                    description="Netflix.com monthly",
                    category_id=_DINING_ID,
                    transaction_type="expense",
                ),
            ),
        ),
    )

    assert rows[0].normalized_data["category"]["id"] == _DINING_ID
    assert rows[0].normalized_data["category"]["path"] == ["Food", "Dining out"]
    assert analyzed.category_matches == (
        {
            "source_value": "NETFLIX.COM",
            "entity_id": _DINING_ID,
            "entity_name": "Dining out",
            "path": ["Food", "Dining out"],
            "resolution": "reuse",
            "confidence": 0.97,
            "category_type": "expense",
            "matched_via": "ledger_history",
            "evidence": {
                "description_signature": "netflix com",
                "history_matches": 1,
            },
        },
    )
    assert analyzed.mapping["deterministic_entity_inference"]["ai_used"] is False
    assert analyzed.mapping["deterministic_entity_inference"]["history_matches"] == 1


async def test_ambiguous_history_does_not_guess_a_category() -> None:
    other_id = "00000000-0000-0000-0000-000000000666"
    analyzed, rows = await _analyze(
        b"Date,Description,Amount,Account\n"
        b"2026-07-01,Acme Store,-50.00,Daily card\n",
        context=_ledger_context(
            categories=(
                ExistingCategory(_FOOD_ID, "Food", "expense"),
                ExistingCategory(_DINING_ID, "Dining out", "expense"),
                ExistingCategory(other_id, "Shopping", "expense"),
            ),
            transactions=(
                ExistingTransaction(
                    "history-1",
                    _ACCOUNT_ID,
                    date(2026, 5, 1),
                    Decimal("50"),
                    "HKD",
                    "Acme Store",
                    category_id=_DINING_ID,
                    transaction_type="expense",
                ),
                ExistingTransaction(
                    "history-2",
                    _ACCOUNT_ID,
                    date(2026, 6, 1),
                    Decimal("50"),
                    "HKD",
                    "Acme Store",
                    category_id=other_id,
                    transaction_type="expense",
                ),
            ),
        ),
    )

    assert "category" not in rows[0].normalized_data
    assert analyzed.category_matches == ()
    assert analyzed.mapping["deterministic_entity_inference"]["history_matches"] == 0


async def test_description_semantics_reuse_an_existing_category_path() -> None:
    analyzed, rows = await _analyze(
        b"Date,Description,Amount,Account\n"
        b"2026-07-01,McDonald's Central,-42.50,Daily card\n",
        context=_ledger_context(),
    )

    assert rows[0].normalized_data["category"]["id"] == _DINING_ID
    assert analyzed.category_matches[0]["resolution"] == "reuse"
    assert analyzed.category_matches[0]["matched_via"] == "description_semantics"
    assert analyzed.mapping["deterministic_entity_inference"]["semantic_matches"] == 1


async def test_repeated_unknown_merchant_stays_uncategorized() -> None:
    analyzed, rows = await _analyze(
        b"Date,Description,Amount,Account\n"
        b"2026-05-01,Acme Cloud,-40.00,Daily card\n"
        b"2026-06-01,ACME CLOUD 829104,-40.00,Daily card\n"
        b"2026-07-01,Acme Cloud,-40.00,Daily card\n",
        context=_ledger_context(categories=()),
    )

    assert analyzed.category_matches == ()
    assert all("category" not in row.normalized_data for row in rows)


async def test_keyword_match_on_new_ledger_proposes_canonical_taxonomy_path() -> None:
    analyzed, rows = await _analyze(
        b"Date,Description,Amount,Account\n"
        b"2026-07-01,McDonald's Central,-42.50,Daily card\n",
        context=_ledger_context(categories=()),
    )

    assert len(analyzed.category_matches) == 1
    match = analyzed.category_matches[0]
    assert match["resolution"] == "create"
    assert match["path"] == ["Food", "Dining out"]
    assert match["matched_via"] == "description_semantics"
    assert rows[0].normalized_data["category"]["proposal_key"] == (
        match["proposal_key"]
    )
    assert analyzed.mapping["deterministic_entity_inference"]["semantic_matches"] == 1


async def test_chinese_signal_on_new_ledger_prefers_localized_taxonomy_path() -> None:
    analyzed, rows = await _analyze(
        "Date,Description,Amount,Account\n"
        "2026-07-01,美团外卖订单,-42.50,Daily card\n".encode(),
        context=_ledger_context(categories=()),
    )

    assert len(analyzed.category_matches) == 1
    match = analyzed.category_matches[0]
    assert match["resolution"] == "create"
    assert match["path"] == ["餐饮", "外出就餐"]
    assert rows[0].normalized_data["category"]["path"] == ["餐饮", "外出就餐"]


async def test_counterparty_signal_matches_when_description_is_boilerplate() -> None:
    analyzed, rows = await _analyze(
        "Date,Description,Payee,Amount,Account\n"
        "2026-07-01,收款方备注:二维码收款,美团点餐订单,-42.50,Daily card\n".encode(),
        context=_ledger_context(),
    )

    assert rows[0].normalized_data["counterparty"] == "美团点餐订单"
    assert rows[0].normalized_data["category"]["id"] == _DINING_ID
    assert analyzed.category_matches[0]["matched_via"] == "description_semantics"
    assert analyzed.category_matches[0]["resolution"] == "reuse"


async def test_history_parent_category_is_never_used_as_a_posting_category() -> None:
    analyzed, rows = await _analyze(
        b"Date,Description,Amount,Account\n"
        b"2026-07-01,Unmapped merchant,-50.00,Daily card\n",
        context=_ledger_context(
            transactions=(
                ExistingTransaction(
                    "history-1",
                    _ACCOUNT_ID,
                    date(2026, 6, 1),
                    Decimal("50"),
                    "HKD",
                    "Unmapped merchant",
                    category_id=_FOOD_ID,
                    transaction_type="expense",
                ),
            ),
        ),
    )

    assert "category" not in rows[0].normalized_data
    assert analyzed.category_matches == ()


async def test_source_parent_category_never_gains_an_invented_merchant_leaf() -> None:
    analyzed, rows = await _analyze(
        b"Date,Description,Amount,Account,Category\n"
        b"2026-07-01,Acme Store,-50.00,Daily card,Food\n",
        context=_ledger_context(),
    )

    category = rows[0].normalized_data.get("category")
    if isinstance(category, dict):
        assert "Acme Store" not in list(category.get("path") or [])
    assert rows[0].decision == "pending"
    assert rows[0].issues[0]["code"] == "source_parent_category_requires_leaf"
    assert all(
        "Acme Store" not in list(match.get("path") or [])
        for match in analyzed.category_matches
    )


async def test_source_parent_keyword_match_resolves_to_leaf_under_parent() -> None:
    analyzed, rows = await _analyze(
        b"Date,Description,Amount,Account,Category\n"
        b"2026-07-01,McDonald's Central,-50.00,Daily card,Food\n",
        context=_ledger_context(),
    )

    assert rows[0].normalized_data["category"]["id"] == _DINING_ID
    assert analyzed.category_matches[0]["matched_via"] == "description_semantics"


async def test_same_source_category_keeps_distinct_direction_proposals() -> None:
    analyzed, rows = await _analyze(
        b"Date,Description,Amount,Account,Category\n"
        b"2026-07-01,Expense,-50.00,Daily card,Other\n"
        b"2026-07-02,Income,50.00,Daily card,Other\n",
        context=_ledger_context(categories=()),
    )

    assert len(analyzed.category_matches) == 2
    assert {match["category_type"] for match in analyzed.category_matches} == {
        "expense",
        "income",
    }
    assert len(
        {match["proposal_key"] for match in analyzed.category_matches}
    ) == 2
    assert {
        row.normalized_data["category"]["proposal_key"] for row in rows
    } == {match["proposal_key"] for match in analyzed.category_matches}
