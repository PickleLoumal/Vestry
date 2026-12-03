from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import select

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.support.model_preferences import EMPTY_MODEL_PREFERENCES_REPOSITORY
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.imports.analysis import CsvImportAnalysisService
from vestry.imports.commit import CsvImportCommitService
from vestry.imports.context import load_csv_import_analysis_context
from vestry.imports.models import (
    CsvImportProfileModel,
    CsvImportRowModel,
    CsvImportSessionModel,
)
from vestry.imports.service import CsvImportService
from vestry.imports.store import PostgresCsvImportStore
from vestry.ledger.db import close_ledger_engine, session_scope
from vestry.ledger.models import AccountModel
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Set VESTRY_TEST_POSTGRES_DSN to run PostgreSQL CSV import integration.",
)


@pytest.fixture(autouse=True)
async def dispose_engine():
    yield
    await close_ledger_engine()


class ImmediateRecordingDispatcher:
    async def enqueue_analysis(
        self,
        session_id: str,
        version: int,
        owner_user_id: str,
    ) -> str:
        _ = session_id, version, owner_user_id
        return "analysis-test-task"

    async def enqueue_commit(
        self,
        session_id: str,
        version: int,
        owner_user_id: str,
        idempotency_key: str,
    ) -> str:
        _ = session_id, version, owner_user_id, idempotency_key
        return "commit-test-task"


class RejectUnexpectedWriter:
    async def create(self, *_args, **_kwargs):
        raise AssertionError("commit guard must run before the transaction writer")


async def test_postgres_new_user_import_commits_through_the_journal_writer() -> None:
    owner_user_id = f"csv-integration-{uuid.uuid4().hex[:12]}"
    with ledger_owner_scope(owner_user_id):
        ledger_id = await LedgerRepository(
            owner_user_id=owner_user_id
        ).ensure_primary_ledger()

        async def resolve_ledger(_owner: str):
            return ledger_id

        store = PostgresCsvImportStore()
        service = CsvImportService(
            store=store,
            task_dispatcher=ImmediateRecordingDispatcher(),
            ledger_id_resolver=resolve_ledger,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        )
        created = await service.create_import(
            owner_user_id=owner_user_id,
            filename="Integration current account.csv",
            content_type="text/csv",
            raw_bytes=(
                b"Date,Description,Amount,Currency,Category,Tag\n"
                b"2026-07-01,Coffee,-42.50,HKD,Food,Daily Expenses\n"
            ),
        )
        analyzer = CsvImportAnalysisService(
            store=store, context_provider=load_csv_import_analysis_context
        )
        analyzed = await analyzer.analyze_import(
            session_id=created.id,
            owner_user_id=owner_user_id,
            version=created.version,
        )
        mapped = await service.update_mapping(
            session_id=created.id,
            owner_user_id=owner_user_id,
            version=analyzed.version,
            mapping={
                **analyzed.mapping,
                "clarification_answers": {"default_account_currency": "HKD"},
            },
        )
        queued = await service.reanalyze(
            session_id=created.id, owner_user_id=owner_user_id, version=mapped.version
        )
        remapped = await analyzer.analyze_import(
            session_id=created.id, owner_user_id=owner_user_id, version=queued.version
        )
        accounts = await service.confirm_accounts(
            session_id=created.id,
            owner_user_id=owner_user_id,
            version=remapped.version,
            assignments=[
                {
                    "source_value": m["source_value"],
                    "proposal_key": m["proposal_key"],
                    "name": m["entity_name"],
                    "account_type": "asset",
                    "currency": "HKD",
                }
                for m in remapped.account_matches
            ],
        )
        classified = await service.confirm_categories(
            session_id=created.id,
            owner_user_id=owner_user_id,
            version=accounts.version,
            source="csv",
            strategy_id=None,
            tree=[
                {"name": "Food", "category_type": "expense", "source_values": ["Food"]}
            ],
        )
        committing = await service.approve(
            owner_user_id=owner_user_id,
            session_id=created.id,
            version=classified.version,
            idempotency_key="integration-approval-key",
        )
        committed = await CsvImportCommitService(
            store=store,
            transaction_writer=LedgerTransactionModule(
                owner_user_id=owner_user_id,
                market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            ),
        ).commit_import(
            session_id=created.id,
            owner_user_id=owner_user_id,
            version=committing.version,
            idempotency_key="integration-approval-key",
        )
        rows = await store.get_rows_by_numbers(
            session_id=created.id,
            owner_user_id=owner_user_id,
            row_numbers={1},
        )
        context = await load_csv_import_analysis_context(owner_user_id, ledger_id)
        assert await store.delete_raw_data(
            session_id=created.id,
            owner_user_id=owner_user_id,
        )
        scrubbed_rows = await store.get_rows_by_numbers(
            session_id=created.id,
            owner_user_id=owner_user_id,
            row_numbers={1},
        )
        async with session_scope() as db:
            source_profile = await db.scalar(
                select(CsvImportSessionModel.source_profile).where(
                    CsvImportSessionModel.id == created.id
                )
            )
            learned_profile_mapping = await db.scalar(
                select(CsvImportProfileModel.mapping).where(
                    CsvImportProfileModel.owner_user_id == owner_user_id,
                    CsvImportProfileModel.ledger_id == ledger_id,
                    CsvImportProfileModel.schema_fingerprint
                    == committed.schema_fingerprint,
                )
            )

    assert classified.status.value == "ready"
    assert remapped.account_matches[0]["resolution"] == "create"
    assert committing.status.value == "committing"
    assert committed.status.value == "committed"
    assert committed.counts["committed"] == 1
    assert rows[1].transaction_id is not None
    assert rows[1].normalized_data["tags"] == ["Daily Expenses"]
    assert len(context.accounts) == 1
    assert context.accounts[0].name == "Integration current account"
    assert len(context.transactions) == 1
    assert context.transactions[0].account_id == context.accounts[0].account_id
    assert context.transactions[0].transaction_id == str(rows[1].transaction_id)
    assert scrubbed_rows[1].raw_data == {}
    assert "sampled_rows" not in source_profile
    assert all(
        not {"sample_values", "minimum", "maximum"} & column.keys()
        for column in source_profile["columns"]
    )
    assert "default_account_id" in learned_profile_mapping
    assert "date_range" not in learned_profile_mapping
    assert "default_account_proposal" not in learned_profile_mapping
    assert "reconciliation_accounts" not in learned_profile_mapping


async def test_postgres_commit_guard_loads_existing_account_currencies() -> None:
    owner_user_id = f"csv-fx-guard-{uuid.uuid4().hex[:12]}"
    with ledger_owner_scope(owner_user_id):
        ledger_id = await LedgerRepository(
            owner_user_id=owner_user_id
        ).ensure_primary_ledger()

        async def resolve_ledger(_owner: str):
            return ledger_id

        store = PostgresCsvImportStore()
        service = CsvImportService(
            store=store,
            task_dispatcher=ImmediateRecordingDispatcher(),
            ledger_id_resolver=resolve_ledger,
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
            model_preferences_repository=EMPTY_MODEL_PREFERENCES_REPOSITORY,
        )
        created = await service.create_import(
            owner_user_id=owner_user_id,
            filename="existing-account-transfer.csv",
            content_type="text/csv",
            raw_bytes=b"Date,Description,Amount\n2026-07-01,Transfer,100\n",
        )
        async with session_scope() as db:
            source = AccountModel(
                ledger_id=ledger_id,
                name=f"HKD source {uuid.uuid4().hex[:6]}",
                type="asset",
                currency="HKD",
            )
            destination = AccountModel(
                ledger_id=ledger_id,
                name=f"USD destination {uuid.uuid4().hex[:6]}",
                type="asset",
                currency="USD",
            )
            db.add_all((source, destination))
            await db.flush()
            session_row = await db.get(CsvImportSessionModel, created.id)
            assert session_row is not None
            session_row.status = "committing"
            session_row.version += 1
            session_row.counts = {
                "total": 1,
                "included": 1,
                "excluded": 0,
                "issues": 0,
            }
            session_row.mapping = {"questions": []}
            session_row.commit_idempotency_key = "existing-account-fx-guard"
            session_row.progress_stage = "committing"
            session_row.progress_completed = 0
            session_row.progress_total = 1
            db.add(
                CsvImportRowModel(
                    session_id=created.id,
                    row_number=1,
                    raw_data={},
                    normalized_data={
                        "date": "2026-07-01",
                        "description": "Currency transfer",
                        "amount": 100,
                        "currency": "HKD",
                        "transaction_type": "transfer",
                        "account": {"id": str(source.id), "name": source.name},
                        "counter_account": {
                            "id": str(destination.id),
                            "name": destination.name,
                        },
                    },
                    confidence=1,
                    decision="include",
                    issues=[],
                    fingerprint="f" * 64,
                )
            )
            committing_version = session_row.version

        result = await CsvImportCommitService(
            store=store,
            transaction_writer=RejectUnexpectedWriter(),
        ).commit_import(
            session_id=created.id,
            owner_user_id=owner_user_id,
            version=committing_version,
            idempotency_key="existing-account-fx-guard",
        )
        rows = await store.get_rows_by_numbers(
            session_id=created.id,
            owner_user_id=owner_user_id,
            row_numbers={1},
        )

    assert result.status.value == "needs_input"
    assert rows[1].decision == "include"
    assert result.counts["to_review"] == 1
    assert rows[1].transaction_id is None
    assert rows[1].issues[0]["code"] == ("cross_currency_transfer_missing_settlement")
