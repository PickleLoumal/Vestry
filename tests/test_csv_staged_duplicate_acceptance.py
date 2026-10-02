from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests.test_csv_review_resolution_store import (
    LEDGER_ID,
    _action_item,
    _row,
    _seed_store,
    _terminal_run,
)
from vestry.imports.review_actions import DecideDuplicateAction, ReviewScope
from vestry.imports.store import _database_duplicate_candidates_are_current


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        ({"Order": "B"}, True),
        ({"Order": "changed"}, False),
        (None, False),
    ],
)
async def test_staged_duplicate_acceptance_reads_the_same_import_source(
    current, expected
):
    row = _row(1)
    store, session = await _seed_store(row)
    _run, items = await _terminal_run(
        store,
        session,
        selected_rows=(row,),
        item_factory=lambda run: (
            _action_item(
                run=run,
                session=session,
                scope=ReviewScope(
                    kind="duplicate_match", row_ids=(row.id,), target_id="csv-row:2"
                ),
                basis_rows=(row,),
                action=DecideDuplicateAction(
                    kind="decide_duplicate",
                    match_transaction_id="csv-row:2",
                    decision="not_duplicate",
                ),
            ),
        ),
    )
    item = items[0]
    candidate = {"transaction_id": "csv-row:2", "untrusted_source_row": {"Order": "B"}}
    item = replace(
        item,
        basis=item.basis.model_copy(
            update={
                "snapshot": {
                    **item.basis.snapshot,
                    "target": {"duplicate_candidate": candidate},
                }
            }
        ),
    )
    queries = []

    class Database:
        async def execute(self, statement):
            queries.append(statement)
            return SimpleNamespace(all=lambda: [(2, current)] if current else [])

    assert (
        await _database_duplicate_candidates_are_current(
            Database(), ledger_id=LEDGER_ID, items=(item,)
        )
        is expected
    )
    assert queries
    params = queries[0].compile().params
    assert session.id in params.values()
