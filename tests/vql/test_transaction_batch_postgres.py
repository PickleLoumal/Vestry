"""Set writes against the real journal, provenance and account constraints."""

import asyncio
import json
import os
import time
from collections import Counter
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import event, func, select, text, update
from sqlalchemy.exc import DBAPIError

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountBalanceObservationModel,
    AccountModel,
    AutomationEventOutboxModel,
    CurrentTransactionModel,
    JournalEntryModel,
    TransactionAggregateModel,
    TransactionSourceIdentityModel,
)
from vestry.ledger.services.account_balance import compute_account_balances
from vestry.market.models import DatedFxRate
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.vql.results import result_observations

card_case = _card_case

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


def payload(case, index=0, **changes):
    return {
        "type": "expense",
        "source_account_id": case["cash"],
        "category_id": case["expense_category"],
        "tags": ["Daily Expenses"],
        "amount": "1.23",
        "currency": "HKD",
        "date": "2026-09-21",
        "description": f"Source row {index}",
        "sources": [{"provider": "statement", "external_id": f"row-{index}"}],
        **changes,
    }


async def write(case, rows):
    async with session_scope() as session:
        return (
            await case["transactions"].create_many(
                rows, session=session, ledger_id=case["ledger"]
            )
        ).rows


async def test_business_tag_counts_ignore_user_labels_and_untagged_income(card_case):
    from vestry.ledger.repositories.transaction import LedgerTransactionRepository

    repo = LedgerTransactionRepository(
        ledger_id=card_case["ledger"],
        market_data_provider=card_case["transactions"]._market_data_provider,
    )
    before = await repo.list_business_tag_counts()
    await write(
        card_case,
        [
            payload(card_case, 1, tags=["Trip", "Daily Expenses"]),
            payload(card_case, 2, tags=["Fixed Expenses"]),
            payload(
                card_case,
                3,
                type="income",
                category_id=card_case["income_category"],
                tags=["Trip"],
            ),
        ],
    )
    after = await repo.list_business_tag_counts()
    counts = {row["tag"]: row["count"] for row in before["tags"]}
    for tag in ("Daily Expenses", "Fixed Expenses"):
        counts[tag] = counts.get(tag, 0) + 1
    assert after["tags"] == [
        {"tag": tag, "count": count}
        for tag, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    assert (
        after["total_transactions_with_business_tag"]
        == before["total_transactions_with_business_tag"] + 2
    )


async def test_two_thousand_sources_use_set_io_and_replay_without_new_postings(
    card_case,
):
    case = card_case
    engine = await initialize_ledger_engine()
    statements = []

    def observed(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement.split()[0].upper())

    rows = [payload(case, i) for i in range(2000)]
    event.listen(engine.sync_engine, "before_cursor_execute", observed)
    started = time.perf_counter()
    try:
        async with session_scope() as session:
            await session.execute(text("SET LOCAL track_functions = 'all'"))
            first = (
                await case["transactions"].create_many(
                    rows, session=session, ledger_id=case["ledger"]
                )
            ).rows
            function_calls = dict(
                (
                    await session.execute(
                        text("SELECT funcname,calls FROM pg_stat_xact_user_functions")
                    )
                ).all()
            )
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", observed)
    print(
        {
            "rows": len(first),
            "commit_ms": round((time.perf_counter() - started) * 1000),
            "sql": dict(Counter(statements)),
        }
    )
    assert len(first) == 2000
    # ORM executemany can conceal thousands of individual server statements.
    # Database function calls measure the physical statement boundary.
    assert function_calls["vestry_capture_financial_mutation_set"] < 20
    assert function_calls["vestry_record_financial_mutation"] < 20
    assert Counter(statements)["SELECT"] < 15
    assert Counter(statements)["INSERT"] < 25
    assert "SAVEPOINT" not in statements
    second = await write(case, rows)
    assert [row.id for row in second] == [row.id for row in first]
    async with session_scope() as session:
        for model in (
            CurrentTransactionModel,
            TransactionAggregateModel,
            TransactionSourceIdentityModel,
        ):
            assert (
                await session.scalar(
                    select(func.count())
                    .select_from(model)
                    .where(model.ledger_id == case["ledger"])
                )
                == 2000
            )
        assert (
            await session.scalar(
                select(func.count())
                .select_from(TransactionAggregateModel)
                .where(
                    TransactionAggregateModel.ledger_id == case["ledger"],
                    TransactionAggregateModel.idempotency_key.is_not(None),
                )
            )
            == 0
        )
        assert await session.scalar(
            select(func.sum(CurrentTransactionModel.amount)).where(
                CurrentTransactionModel.ledger_id == case["ledger"]
            )
        ) == Decimal("2460")
        assert (
            await session.scalar(
                select(func.count())
                .select_from(AutomationEventOutboxModel)
                .where(
                    AutomationEventOutboxModel.user_id == case["owner"],
                    AutomationEventOutboxModel.event_type
                    == "ledger.transaction.created",
                )
            )
            == 2000
        )


async def test_source_replay_single_batch_and_concurrent_calls_share_one_identity(
    card_case,
):
    case = card_case
    row = payload(case)
    first, second = await asyncio.gather(write(case, [row, row]), write(case, [row]))
    assert len(first) == len(second) == 1
    assert first[0].id == second[0].id
    replay = await case["transactions"].create(row)
    assert replay["idempotent_replay"] is True
    assert UUID(replay["transaction"]["id"]) == first[0].id
    with pytest.raises(ValueError, match="different payload"):
        await write(case, [payload(case, amount="5")])


async def test_expense_classification_survives_batch_rejection_edits_and_replay(
    card_case,
):
    case = card_case
    original = payload(case, 1)
    for changes, expected in (
        ({"category_id": None}, "category_id"),
        ({"tags": ["Personal"]}, "budget tag"),
    ):
        with pytest.raises(ValueError, match=expected):
            await write(case, [original, payload(case, 2, **changes)])
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(CurrentTransactionModel)
                .where(CurrentTransactionModel.ledger_id == case["ledger"])
            )
            == 0
        )
    transaction = (await write(case, [original]))[0]
    writer = case["transactions"]
    for patch, expected in (
        ({"category_id": None}, "category_id"),
        ({"tags": []}, "budget tag"),
    ):
        with pytest.raises(ValueError, match=expected):
            await writer.revise(str(transaction.id), patch)
    revised = await writer.revise(
        str(transaction.id), {"tags": ["Fixed Expenses", "Personal"]}
    )
    assert revised["transaction"]["category_id"] == case["expense_category"]
    assert revised["transaction"]["tags"] == ["Fixed Expenses", "Personal"]
    replay = await writer.create(original)
    assert replay["idempotent_replay"]
    assert (
        replay["transaction"]["journal_entry_id"]
        == revised["transaction"]["journal_entry_id"]
    )
    assert replay["transaction"]["tags"] == revised["transaction"]["tags"]


async def test_source_content_has_one_owner_and_replay_compares_original_data(
    card_case,
):
    case = card_case
    row = payload(
        case,
        sources=[
            {
                "provider": "statement",
                "external_id": "original-1",
                "data": {
                    "description": "Original record",
                    "amount": "1.23",
                    "nested": [1, None],
                },
            }
        ],
    )
    first = (await write(case, [row]))[0]
    async with session_scope() as session:
        aggregate = await session.get(TransactionAggregateModel, first.id)
        assert "data" not in aggregate.request_payload["sources"][0]
        source = await session.scalar(
            select(TransactionSourceIdentityModel).where(
                TransactionSourceIdentityModel.transaction_id == first.id,
            )
        )
        assert json.loads(source.source_data_json) == row["sources"][0]["data"]
    assert (await write(case, [row]))[0].id == first.id
    changed_source = {**row["sources"][0], "data": {"description": "Changed record"}}
    with pytest.raises(ValueError, match="different data"):
        await write(case, [{**row, "sources": [changed_source]}])


async def test_revision_replay_uses_immutable_patch_content(card_case):
    case = card_case
    first = (await write(case, [payload(case, sources=[])]))[0]
    patch = {
        "expected_journal_entry_id": str(first.journal_entry_id),
        "notes": "Revised",
    }
    revised = await case["transactions"].revise(str(first.id), patch)
    replay = await case["transactions"].revise(str(first.id), patch)
    assert (
        revised["transaction"]["journal_entry_id"]
        == replay["transaction"]["journal_entry_id"]
    )
    async with session_scope() as session:
        journal = await session.get(
            JournalEntryModel, UUID(revised["transaction"]["journal_entry_id"])
        )
        assert journal.mutation_payload == patch
        with pytest.raises(DBAPIError, match="immutable"):
            await session.execute(
                update(JournalEntryModel)
                .where(
                    JournalEntryModel.id == journal.id,
                )
                .values(mutation_payload={"notes": "Overwritten"})
            )
    with pytest.raises(ValueError, match="revision conflict"):
        await case["transactions"].revise(
            str(first.id), {**patch, "notes": "Different"}
        )


async def test_invalid_last_row_rolls_back_whole_batch(card_case):
    case = card_case
    with pytest.raises(DBAPIError, match="expense Posting must be negative"):
        await write(
            case,
            [payload(case, i) for i in range(20)] + [payload(case, 21, amount="-1")],
        )
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(TransactionAggregateModel)
                .where(TransactionAggregateModel.ledger_id == case["ledger"])
            )
            == 0
        )


async def test_manual_identity_and_unidentified_rows_share_native_writer(card_case):
    case = card_case
    row = payload(case, sources=[], idempotency_key="manual-test-entry")
    first = await case["transactions"].create(row)
    replay = await write(case, [row])
    assert str(replay[0].id) == first["transaction"]["id"]
    with pytest.raises(ValueError, match="different payload"):
        await write(case, [{**row, "amount": "2"}])
    normal = await write(case, [payload(case, sources=[])])
    async with session_scope() as session:
        aggregate = await session.get(TransactionAggregateModel, normal[0].id)
        assert aggregate.request_payload is None


@pytest.mark.parametrize("changed_field", [None, "amount", "source_account_id"])
async def test_pre_upgrade_manual_replay_requires_verifiable_request(
    card_case, changed_field, monkeypatch
):
    case = card_case
    row = payload(case, sources=[], idempotency_key="pre-upgrade-manual-entry")
    # Seed the exact post-0127 legacy state without modifying immutable rows:
    # old aggregates have no request payload after their fingerprints are removed.
    with monkeypatch.context() as legacy:
        legacy.setattr(case["transactions"], "_request_payload", lambda _: None)
        first = await case["transactions"].create(row)
    transaction_id = UUID(first["transaction"]["id"])
    retry = dict(row)
    if changed_field == "amount":
        retry[changed_field] = "999"
    elif changed_field == "source_account_id":
        retry[changed_field] = case["card"]
    with pytest.raises(ValueError, match=r"original request.*unavailable"):
        await case["transactions"].create(retry)
    async with session_scope() as session:
        current = await session.get(CurrentTransactionModel, transaction_id)
        assert current.amount == Decimal("1.23")
        assert str(current.account_id) == case["cash"]
        assert (
            await session.scalar(
                select(func.count())
                .select_from(TransactionAggregateModel)
                .where(TransactionAggregateModel.ledger_id == case["ledger"])
            )
            == 1
        )


async def test_batch_preserves_dated_balance_with_one_shared_observation(card_case):
    case = card_case
    async with session_scope() as session:
        cash = await session.get(AccountModel, UUID(case["cash"]))
        cash.opening_balance_recorded_at = datetime(2026, 9, 20, tzinfo=UTC)
    rows = [
        payload(
            case,
            i,
            date=f"2026-09-{i + 1:02d}",
            balance_effect="backfill",
            sources=[
                {
                    "provider": "statement",
                    "external_id": f"row-{i}",
                }
            ],
        )
        for i in range(15)
    ]
    written = await write(case, rows)
    assert len(written) == 15
    async with session_scope() as session:
        cash = await session.get(AccountModel, UUID(case["cash"]))
        balance = await compute_account_balances(
            session=session,
            ledger_id=case["ledger"],
            accounts=[cash],
            as_of=date(2026, 9, 20),
        )
        assert balance[cash.id] == Decimal("5000")
        observations = list(
            await session.scalars(
                select(AccountBalanceObservationModel).where(
                    AccountBalanceObservationModel.account_id == cash.id
                )
            )
        )
        assert len(observations) == 2
        imported = next(o for o in observations if o.source == "historical_import")
        assert set(imported.details["transaction_ids"]) == {str(r.id) for r in written}
    await write(case, rows)
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(AccountBalanceObservationModel)
                .where(AccountBalanceObservationModel.ledger_id == case["ledger"])
            )
            == 2
        )


@pytest.mark.parametrize("row_count", [10, 200])
async def test_multicurrency_batch_resolves_dates_once_without_per_row_reads(
    card_case, monkeypatch, row_count
):
    from unittest.mock import AsyncMock

    case = card_case
    days = tuple(date(2026, 9, day) for day in range(21, 31))
    provider = case["transactions"]._fx_service._market_data_provider
    fetch = AsyncMock(return_value={day: DatedFxRate(day, 7.8) for day in days})
    monkeypatch.setattr(provider, "get_historical_fx_pair_rates", fetch)
    rows = [
        payload(case, i, amount="2", currency="USD", date=days[i % 10].isoformat())
        for i in range(row_count)
    ]
    engine = await initialize_ledger_engine()
    statements = []

    def observed(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", observed)
    try:
        committed = await write(case, rows)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", observed)
    fetch.assert_awaited_once_with("USD", "HKD", as_of_dates=days, max_lookback_days=7)
    assert len(committed) == row_count
    assert {row.amount for row in committed} == {Decimal("15.60")}
    assert {row.currency for row in committed} == {"HKD"}
    kinds = Counter(sql.split()[0].upper() for sql in statements)
    # Classified expenses additionally read the assigned category set and its history snapshot.
    category_reads = sum(
        "FROM categories" in sql for sql in statements if sql.startswith("SELECT")
    )
    assert category_reads <= 2
    assert kinds["SELECT"] - category_reads < 12
    assert "SAVEPOINT" not in kinds
    print({"multicurrency_rows": row_count, "sql": dict(kinds)})


async def test_category_and_fee_resolution_are_set_reads(card_case, monkeypatch):
    from unittest.mock import AsyncMock

    from vestry.ledger.repositories.category import LedgerCategoryRepository

    case = card_case
    categories = await LedgerCategoryRepository(str(case["ledger"])).create_many(
        [{"name": f"Source category {i}"} for i in range(100)]
    )
    day = date(2026, 9, 21)
    provider = case["transactions"]._fx_service._market_data_provider
    fetch = AsyncMock(return_value={day: DatedFxRate(day, 7.8)})
    monkeypatch.setattr(provider, "get_historical_fx_pair_rates", fetch)
    rows = [
        payload(
            case,
            i,
            category_id=categories[i % 100]["id"],
            amount="2",
            currency="USD",
            fx_fee_amount="0.10",
            fx_fee_currency="HKD",
        )
        for i in range(2000)
    ]
    engine = await initialize_ledger_engine()
    statements = []

    def observed(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement.split()[0].upper())

    event.listen(engine.sync_engine, "before_cursor_execute", observed)
    start = time.perf_counter()
    try:
        committed = await write(case, rows)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", observed)
    assert len(committed) == 2000
    assert Counter(statements)["SELECT"] < 15, Counter(statements)
    assert Counter(statements)["INSERT"] < 30, Counter(statements)
    fetch.assert_awaited_once()
    assert {row.category_id for row in committed} == {UUID(c["id"]) for c in categories}
    print(
        {
            "rows": 2000,
            "categories": 100,
            "commit_ms": round((time.perf_counter() - start) * 1000),
            "sql": dict(Counter(statements)),
        }
    )


async def test_fx_receipt_and_read_bind_both_amounts_to_the_journal(
    card_case, monkeypatch
):
    from unittest.mock import AsyncMock

    from tests.support.vql_publication import NativeRuntime
    from vestry.application.services.vql import build_domain_engine
    from vestry.application.services.vql_commands import build_command_executor
    from vestry.attribution.compiler import AnswerAttributor

    provider = card_case["transactions"]._market_data_provider
    day = date(2026, 9, 21)
    fetch = AsyncMock(return_value={day: DatedFxRate(day, 7.8)})
    monkeypatch.setattr(provider, "get_historical_fx_pair_rates", fetch)
    native = NativeRuntime(build_domain_engine(provider))
    row = payload(
        card_case, amount="100", currency="USD", source_account_id=card_case["card"]
    )
    command = {
        "name": "posted",
        "domain": "transaction",
        "action": "insert",
        "parameters": {"rows": [row]},
    }
    write = await native.write(
        {"commands": [command]}, build_command_executor(provider)
    )
    receipt = write["items"]["posted"]["rows"][0]
    read = await native.query(
        {
            "domain": "transaction",
            "parameters": {"as_of": day.isoformat()},
            "columns": ["original_amount", "original_currency", "amount", "currency"],
            "where": [
                {"field": "description", "op": "eq", "value": row["description"]}
            ],
        }
    )
    for fields in (receipt, read.result["items"]["selected"]["rows"][0]):
        original, posted = fields["original_amount"], fields["amount"]
        assert original["answer_token"] != posted["answer_token"]
        answer = AnswerAttributor.compile(
            raw_markdown=f"{original['answer_token']} → {posted['answer_token']}",
            evidence=native.run.freeze(),
        )
        assert not answer.attribution.issues
        assert "100.00 USD" in answer.document.plain_text
        assert "780.00 HKD" in answer.document.plain_text
    fetch.assert_awaited_once()


async def test_notes_survive_native_write_read_revision_restore_and_evidence(card_case):
    from tests.vql.test_domain_protocol import materialize
    from vestry.application.services.vql import build_domain_engine
    from vestry.application.services.vql_commands import build_command_executor
    from vestry.attribution.anchors import result_anchor
    from vestry.runtime.loop.execution import _compile_answer_for_delivery

    case = card_case
    provider = case["transactions"]._market_data_provider
    notes = "Original source notes\n" + "保留原始内容及关联记录;" * 150
    output = await build_command_executor(provider).execute(
        {
            "commands": [
                {
                    "domain": "transaction",
                    "action": "insert",
                    "parameters": {"rows": [payload(case, notes=notes)]},
                }
            ]
        }
    )
    committed = output["sources"][0]["data"]["items"][0]
    assert committed["notes"] == notes
    tx_id = committed["transaction_id"]
    with pytest.raises(DBAPIError, match="immutable"):
        async with session_scope() as db:
            await db.execute(
                update(JournalEntryModel)
                .where(JournalEntryModel.id == UUID(committed["journal_entry_id"]))
                .values(notes="Overwritten in place")
            )
    writer = case["transactions"]
    revised = await writer.revise(
        tx_id,
        {
            "expected_journal_entry_id": committed["journal_entry_id"],
            "description": "Edited short title",
        },
    )
    assert revised["transaction"]["notes"] == notes
    current_id = revised["transaction"]["journal_entry_id"]
    await writer.void(tx_id, expected_journal_entry_id=current_id)
    restored = await writer.restore(tx_id, expected_journal_entry_id=current_id)
    assert restored["transaction"]["notes"] == notes
    async with session_scope() as db:
        source = await db.scalar(
            select(TransactionSourceIdentityModel).where(
                TransactionSourceIdentityModel.transaction_id == UUID(tx_id)
            )
        )
        assert source.provider == "statement"
        assert source.external_id == "row-0"
        assert source.entity_id is None
    read = await build_domain_engine(provider).execute(
        {
            "queries": [
                {
                    "name": "entries",
                    "domain": "transaction",
                    "parameters": {"as_of": "2026-10-03"},
                }
            ],
            "views": [
                {
                    "name": "source_notes",
                    "source": "entries",
                    "columns": ["description", "notes"],
                }
            ],
            "outputs": ["source_notes"],
        }
    )
    snapshot, model = materialize(read)
    answer = _compile_answer_for_delivery(
        draft=result_anchor(model["items"]["source_notes"]["ref"]),
        snapshot=snapshot,
        visibility="user",
    )
    assert notes in answer.document.plain_text
    assert (
        len({b.evidence_id for e in answer.attribution.edges for b in e.bindings}) == 2
    )


async def test_multiple_sources_commit_and_return_bound_evidence_in_one_batch(
    card_case,
):
    from tests.support.vql_projection import scalar_datasets
    from tests.vql.test_domain_protocol import materialize
    from vestry.application.services.vql import build_domain_engine
    from vestry.application.services.vql_commands import build_command_executor
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.references import ModelEvidenceReferenceIndex
    from vestry.attribution.source_snapshot import ToolResultSnapshot
    from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence

    case = card_case
    provider = case["transactions"]._market_data_provider
    rows = [
        payload(
            case,
            i,
            type="transfer",
            category_id=None,
            destination_account_id=case["card"],
            notes=f"Original note {i}",
            tags=["Daily Expenses"],
            exclude_from_budget=True,
            exclude_from_ei=True,
            sources=[
                {
                    "provider": "bank:statement",
                    "external_id": f"event-{i}",
                    "account_id": account,
                    "data": {
                        "side": side,
                        "original": "原始字段\n\x00\\u0000",
                        "index": i,
                    },
                }
                for account, side in [(case["cash"], "debit"), (case["card"], "credit")]
            ],
        )
        for i in range(24)
    ]
    executor = build_command_executor(provider)
    arguments = {
        "commands": [
            {
                "domain": "transaction",
                "action": "insert",
                "name": "posted",
                "parameters": {"rows": rows},
            }
        ]
    }
    first = await executor.execute(arguments)
    second = await executor.execute(arguments)
    posted = scalar_datasets(first)["posted"]["rows"]
    assert len(posted) == 24
    for i, row in enumerate(posted):
        assert row["transaction_type"] == "transfer"
        assert row["entry_kind"] == "transfer"
        assert row["destination_account_id"] == case["card"]
        assert row["notes"] == f"Original note {i}"
        assert row["exclude_from_budget"] is True
        assert row["exclude_from_ei"] is True
    tags = scalar_datasets(first)["posted_tags"]["rows"]
    assert tags == [
        {"tag": "Daily Expenses", "transaction_id": row["transaction_id"]}
        for row in posted
    ]
    sources = scalar_datasets(first)["posted_sources"]["rows"]
    assert len(sources) == 48
    assert {json.loads(row["data_json"])["original"] for row in sources} == {
        "原始字段\n\x00\\u0000"
    }
    assert {row["transaction_id"] for row in sources} == {
        row["transaction_id"] for row in scalar_datasets(first)["posted"]["rows"]
    }
    assert {(r["account_id"], json.loads(r["data_json"])["side"]) for r in sources} == {
        (case["cash"], "debit"),
        (case["card"], "credit"),
    }

    def identity(rows):
        return sorted(
            (r["transaction_id"], r["account_id"], r["external_id"], r["data_json"])
            for r in rows
        )

    assert identity(sources) == identity(
        scalar_datasets(second)["posted_sources"]["rows"]
    )
    read = await build_domain_engine(provider).execute(
        {
            "queries": [
                {"name": "sources", "domain": "transaction", "view": "sources"}
            ],
            "outputs": ["sources"],
        }
    )
    assert identity(sources) == identity(scalar_datasets(read)["sources"]["rows"])
    snapshot, model = materialize(first, tool_name="vql_write", call_id="write")
    from vestry.vql.coordinates import field_reference

    references = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    for dataset in scalar_datasets(first).values():
        for ordinal, row in enumerate(dataset["rows"]):
            for field in row:
                ref = field_reference(dataset["result_id"], ordinal, field)
                assert references.evidence_for_reference(ref) is not None, ref
    answer = AnswerAttributor.compile_results(
        references=(
            model["items"]["posted_sources"]["ref"],
            model["items"]["posted_tags"]["ref"],
        ),
        evidence=snapshot,
    )
    proof = ToolResultSnapshot.capture(
        interaction_id=snapshot.run_id,
        user_id=case["owner"],
        session_id=snapshot.session_id,
        run_id=snapshot.run_id,
        call_id="write",
        tool_name="vql_write",
        arguments=arguments,
        payload=materialize_tool_evidence(
            "vql_write", first, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
    )
    audit = verify_answer_snapshot(
        answer, interaction_id=snapshot.run_id, source_snapshots=(proof,)
    )
    assert audit.status == "passed", [
        (e.evidence_id, e.reason_codes) for e in audit.evidence if e.status != "passed"
    ]
    assert len(answer.document.blocks[0].rows) == 48
    assert len(answer.document.blocks[1].rows) == 24


async def test_source_identity_set_exceeds_expanded_bind_limit(card_case):
    case = card_case
    sources = [
        {"provider": "statement", "external_id": f"source-{i}"} for i in range(12000)
    ]
    rows = [payload(case, sources=sources)]
    first = await write(case, rows)
    replay = await write(case, rows)
    assert len(first) == len(replay) == 1
    assert first[0].id == replay[0].id
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(TransactionSourceIdentityModel)
                .where(TransactionSourceIdentityModel.transaction_id == first[0].id)
            )
            == 12000
        )


async def test_native_set_write_receipt_survives_a_failed_followup(card_case):
    from tests.support.vql_publication import NativeRuntime
    from tests.test_credit_card_lifecycle_postgres import PROVIDER
    from vestry.application.services.vql_commands import build_command_executor
    from vestry.orchestrator.vql_runtime import restore_vql_proofs

    executor = build_command_executor(PROVIDER)
    runtime = NativeRuntime()
    ledger = str(card_case["ledger"])
    account = await runtime.write(
        {
            "commands": [
                {
                    "domain": "account",
                    "action": "insert",
                    "parameters": {
                        "ledger_id": ledger,
                        "rows": [
                            {
                                "name": "Runtime asset",
                                "account_type": "asset",
                                "is_liquid": True,
                                "currency_code": "HKD",
                            }
                        ],
                    },
                }
            ]
        },
        executor,
    )
    category = await runtime.write(
        {
            "commands": [
                {
                    "domain": "category",
                    "action": "insert",
                    "parameters": {
                        "ledger_id": ledger,
                        "rows": [
                            {"name": "Runtime category", "category_type": "expense"}
                        ],
                    },
                }
            ]
        },
        executor,
    )
    foreign_keys = {
        "source_account_id": account["items"]["written"]["rows"][0]["id"]["ref"],
        "category_id": category["items"]["written"]["rows"][0]["category_id"]["ref"],
    }
    receipt = await runtime.write(
        {
            "commands": [
                {
                    "domain": "transaction",
                    "action": "insert",
                    "bindings": {
                        f"/rows/{i}/{key}": ref
                        for i in range(2000)
                        for key, ref in foreign_keys.items()
                    },
                    "parameters": {
                        "ledger_id": ledger,
                        "rows": [
                            {
                                "type": "expense",
                                "tags": ["Daily Expenses"],
                                "amount": "1.23",
                                "currency": "HKD",
                                "date": "2026-09-21",
                                "description": f"Native row {i}",
                                "sources": [
                                    {"provider": "runtime", "external_id": str(i)}
                                ],
                            }
                            for i in range(2000)
                        ],
                    },
                }
            ]
        },
        executor,
    )
    assert receipt["committed"]
    assert int(receipt["items"]["written"]["row_count"]["value"]) == 2000
    assert len(receipt["items"]["written"]["rows"]) < 2000
    # A subsequent invalid invocation cannot erase the prior committed proof.
    with pytest.raises(ValueError):
        await runtime.write(
            {"commands": [{"domain": "unknown", "action": "broken", "parameters": {}}]}, executor
        )
    assert len(runtime.proofs) == 3
    recovered = NativeRuntime()
    recovered.proofs = runtime.proofs
    await restore_vql_proofs(receipt["proof_refs"], recovered.context)
    bundle = recovered.proofs[-1].canonical_payload
    assert bundle["committed"]
    assert len(bundle["items"]["written"]["rows"]) == 2000
    assert (
        len(
            [
                e
                for e in recovered.run.freeze().evidence
                if e.quantity and e.quantity.measure == "cash_flow_amount"
            ]
        )
        == 2000
    )
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(CurrentTransactionModel)
                .where(CurrentTransactionModel.ledger_id == card_case["ledger"])
            )
            == 2000
        )


async def test_category_history_is_captured_per_set_and_preserved_on_revision(
    card_case,
):
    from vestry.ledger.repositories.category import LedgerCategoryRepository

    case = card_case
    categories = LedgerCategoryRepository(str(case["ledger"]))
    root = await categories.create(name="Dining")
    leaf = await categories.create(name="Meals", parent_id=root["id"])
    async with session_scope() as session:
        await session.execute(text("SET LOCAL track_functions = 'all'"))
        first = (
            await case["transactions"].create_many(
                [payload(case, i, category_id=leaf["id"]) for i in range(2000)],
                session=session,
                ledger_id=case["ledger"],
            )
        ).rows
        calls = dict(
            (
                await session.execute(
                    text("SELECT funcname,calls FROM pg_stat_xact_user_functions")
                )
            ).all()
        )
    assert calls.get("capture_vestry_category_snapshot", 0) == 0, calls
    assert calls["vestry_category_snapshot"] == 1, calls
    assert all(row.category_snapshot["path"] == "Dining / Meals" for row in first)
    transaction_id = str(first[0].id)
    await categories.update(leaf["id"], name="New meal name")
    revised = await case["transactions"].revise(transaction_id, {"amount": "2.34"})
    assert revised["transaction"]["category_path"] == "Dining / Meals"
    await categories.delete(leaf["id"])
    revised = await case["transactions"].revise(
        transaction_id, {"notes": "Retained source history"}
    )
    assert revised["transaction"]["category_path"] == "Dining / Meals"
    journal = revised["transaction"]["journal_entry_id"]
    await case["transactions"].void(transaction_id)
    restored = await case["transactions"].restore(
        transaction_id, expected_journal_entry_id=journal
    )
    assert restored["transaction"]["category_path"] == "Dining / Meals"
