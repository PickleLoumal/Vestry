from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event

from vestry.imports.models import (
    CsvImportRowModel,
    CsvImportSessionModel,
    CsvReviewResolutionRowModel,
    CsvReviewResolutionRunModel,
)
from vestry.imports.store import PostgresCsvImportStore
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Set VESTRY_TEST_POSTGRES_DSN to run PostgreSQL CSV integration.",
)


async def _seed_resolution_run(
    *,
    owner_user_id: str,
    row_count: int,
) -> tuple[uuid.UUID, tuple[uuid.UUID, ...]]:
    ledger_id = await LedgerRepository(
        owner_user_id=owner_user_id
    ).ensure_primary_ledger()
    session_id = uuid.uuid4()
    run_id = uuid.uuid4()
    row_ids = tuple(uuid.uuid4() for _ in range(row_count))
    now = datetime.now(UTC)
    async with session_scope() as db:
        db.add(
            CsvImportSessionModel(
                id=session_id,
                owner_user_id=owner_user_id,
                ledger_id=ledger_id,
                status="needs_input",
                filename=f"query-count-{row_count}.csv",
                content_type="text/csv",
                file_size_bytes=1,
                file_sha256=uuid.uuid4().hex * 2,
                mapping={},
                source_profile={},
                counts={"total": row_count},
                account_matches=[],
                category_matches=[],
                entity_setup={},
                allowed_actions=["view"],
                progress_stage="needs_input",
                progress_completed=4,
                progress_total=4,
                version=1,
                raw_expires_at=now + timedelta(days=1),
            )
        )
        # These models intentionally do not expose ORM relationships. Persist
        # the parent explicitly so SQLAlchemy cannot order the bulk row insert
        # ahead of its session foreign key.
        await db.flush()
        rows = [
            CsvImportRowModel(
                id=row_id,
                session_id=session_id,
                row_number=index,
                raw_data={},
                normalized_data={},
                decision="include",
                issues=[],
                fingerprint=f"{index:064x}",
                ai_resolution_status="working",
            )
            for index, row_id in enumerate(row_ids, start=1)
        ]
        db.add_all(rows)
        await db.flush()
        db.add(
            CsvReviewResolutionRunModel(
                id=run_id,
                session_id=session_id,
                owner_user_id=owner_user_id,
                base_session_version=1,
                selection_hash=uuid.uuid4().hex * 2,
                status="working",
                provider="deepseek",
                model="deepseek-chat",
                provider_mode="direct",
                stage="model",
                lease_owner="query-count-test",
                lease_expires_at=now + timedelta(minutes=2),
                heartbeat_at=now,
                token_usage={},
                resolution_status_counts={
                    "unprocessed": row_count,
                    "resolved": 0,
                    "applied": 0,
                    "needs_user": 0,
                    "failed": 0,
                },
                trajectory=[],
                prompt_version="csv-review-v1",
            )
        )
        await db.flush()
        for row in rows:
            row.ai_resolution_run_id = run_id
        db.add_all(
            [
                CsvReviewResolutionRowModel(
                    run_id=run_id,
                    row_id=row_id,
                    session_id=session_id,
                    owner_user_id=owner_user_id,
                    position=position,
                    status="working",
                )
                for position, row_id in enumerate(row_ids)
            ]
        )
    return run_id, row_ids


async def _record_all_rows_and_count_queries(
    *,
    store: PostgresCsvImportStore,
    owner_user_id: str,
    run_id: uuid.UUID,
    row_ids: tuple[uuid.UUID, ...],
) -> tuple[int, set[int]]:
    engine = await initialize_ledger_engine()
    statement_count = 0
    per_event_counts: set[int] = set()

    def count_statement(*_args, **_kwargs) -> None:
        nonlocal statement_count
        statement_count += 1

    event.listen(engine.sync_engine, "before_cursor_execute", count_statement)
    try:
        for row_id in row_ids:
            before = statement_count
            await store.record_review_resolution_result(
                run_id=run_id,
                owner_user_id=owner_user_id,
                affected_row_ids=(row_id,),
                items=(),
                row_statuses={str(row_id): "ready"},
            )
            per_event_counts.add(statement_count - before)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count_statement)
    return statement_count, per_event_counts


async def test_record_resolution_result_query_count_is_linear_for_50_and_500() -> None:
    totals: dict[int, int] = {}
    store = PostgresCsvImportStore()
    for row_count in (50, 500):
        owner_user_id = f"csv-resolution-query-{row_count}-{uuid.uuid4().hex[:8]}"
        with ledger_owner_scope(owner_user_id):
            run_id, row_ids = await _seed_resolution_run(
                owner_user_id=owner_user_id,
                row_count=row_count,
            )
            total, per_event = await _record_all_rows_and_count_queries(
                store=store,
                owner_user_id=owner_user_id,
                run_id=run_id,
                row_ids=row_ids,
            )
        assert len(per_event) == 1
        totals[row_count] = total

    assert totals[500] == totals[50] * 10
