from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import select

from vestry.application.services.transaction_write import TransactionWriteService
from vestry.imports.analysis import CsvImportAnalysisService
from vestry.imports.commit import CsvImportCommitService
from vestry.imports.context import load_csv_import_analysis_context
from vestry.imports.models import CsvImportProfileModel, CsvImportSessionModel
from vestry.imports.service import CsvImportService
from vestry.imports.store import PostgresCsvImportStore
from vestry.ledger.db import session_scope
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Set VESTRY_TEST_POSTGRES_DSN to run PostgreSQL CSV import integration.",
)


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
        )
        created = await service.create_import(
            owner_user_id=owner_user_id,
            filename="Integration current account.csv",
            content_type="text/csv",
            raw_bytes=(
                b"Date,Description,Amount,Currency\n2026-07-01,Coffee,-42.50,HKD\n"
            ),
        )
        analyzed = await CsvImportAnalysisService(
            store=store,
            context_provider=load_csv_import_analysis_context,
        ).analyze_import(
            session_id=created.id,
            owner_user_id=owner_user_id,
            version=created.version,
        )
        committing = await service.approve(
            owner_user_id=owner_user_id,
            session_id=created.id,
            version=analyzed.version,
            idempotency_key="integration-approval-key",
        )
        committed = await CsvImportCommitService(
            store=store,
            transaction_writer=TransactionWriteService(
                owner_user_id=owner_user_id,
                profile_user_id=owner_user_id,
            ),
        ).commit_import(
            session_id=created.id,
            owner_user_id=owner_user_id,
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

    assert analyzed.status.value == "ready"
    assert analyzed.account_matches[0]["resolution"] == "create"
    assert committing.status.value == "committing"
    assert committed.status.value == "committed"
    assert committed.counts["committed"] == 1
    assert committed.mapping["reconciliation_accounts"][0]["name"] == (
        "Integration current account"
    )
    assert rows[1].transaction_id is not None
    assert len(context.accounts) == 1
    assert context.accounts[0].name == "Integration current account"
    assert len(context.transactions) == 1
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
