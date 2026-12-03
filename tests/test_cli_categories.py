import asyncio
from unittest.mock import AsyncMock

import pytest
from typer.testing import CliRunner

from vestry.cli import categories
from vestry.ledger.repositories.category import LedgerCategoryRepository


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        (["--name", "Lunch"], {"name": "Lunch"}),
        (["--notes", ""], {"notes": ""}),
        (
            ["--parent-id", "parent", "--notes", "Budget"],
            {"parent_id": "parent", "notes": "Budget"},
        ),
    ],
)
def test_update_persists_only_supplied_category_fields(monkeypatch, options, expected):
    write = AsyncMock(return_value=[{"id": "food"}])
    monkeypatch.setattr(LedgerCategoryRepository, "apply_changes", write)
    monkeypatch.setattr(categories, "run", asyncio.run)

    result = CliRunner().invoke(categories.app, ["update", "food", *options])

    assert result.exit_code == 0, result.output
    write.assert_awaited_once_with(
        [{"action": "update", "category_id": "food", **expected}]
    )
