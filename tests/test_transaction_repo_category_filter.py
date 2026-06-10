"""Category filtering tests for LedgerTransactionRepository (matrix drill-down)."""

from uuid import uuid4

import pytest

from vestry.ledger.repositories.transaction import LedgerTransactionRepository


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _DummySession:
    def __init__(self, rows):
        self._rows = rows

    async def execute(self, _stmt):
        return _Result(self._rows)


@pytest.mark.asyncio
async def test_resolve_category_filter_ids_includes_descendants():
    repo = LedgerTransactionRepository()
    root = uuid4()
    child = uuid4()
    grandchild = uuid4()
    other = uuid4()
    session = _DummySession(
        [(root, None), (child, root), (grandchild, child), (other, None)]
    )

    ids = await repo._resolve_category_filter_ids(
        session=session,
        ledger_id="ledger-1",
        category_id=str(root),
        include_descendants=True,
    )

    assert ids == {root, child, grandchild}


@pytest.mark.asyncio
async def test_resolve_category_filter_ids_single_when_not_recursive():
    repo = LedgerTransactionRepository()
    root = uuid4()
    child = uuid4()
    session = _DummySession([(root, None), (child, root)])

    ids = await repo._resolve_category_filter_ids(
        session=session,
        ledger_id="ledger-1",
        category_id=str(root),
        include_descendants=False,
    )

    assert ids == {root}


@pytest.mark.asyncio
async def test_resolve_category_filter_ids_none_when_no_category():
    repo = LedgerTransactionRepository()
    session = _DummySession([])

    ids = await repo._resolve_category_filter_ids(
        session=session,
        ledger_id="ledger-1",
        category_id=None,
        include_descendants=True,
    )

    assert ids is None


def test_build_conditions_adds_category_in_clause():
    repo = LedgerTransactionRepository()
    cat_id = uuid4()
    conditions = repo._build_conditions(ledger_id="ledger-1", category_ids={cat_id})
    # ledger filter + category IN filter (no date/tag filters requested).
    rendered = [str(c) for c in conditions]
    assert any("category_id" in r for r in rendered)
