from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest
from typer.testing import CliRunner

from vestry.cli import categories
from vestry.ledger.repositories.category import LedgerCategoryRepository


@pytest.mark.parametrize(
    ("options", "expected_fields"),
    [
        (["--notes", "Updated notes"], {"notes": "Updated notes"}),
        (["--notes", ""], {"notes": ""}),
        (
            ["--parent-id", "00000000-0000-0000-0000-000000000002"],
            {"parent_id": "00000000-0000-0000-0000-000000000002"},
        ),
        (["--name", "Renamed"], {"name": "Renamed"}),
    ],
)
def test_category_cli_updates_only_supplied_fields(
    monkeypatch, options, expected_fields
) -> None:
    category_id = "00000000-0000-0000-0000-000000000001"
    existing = {"id": category_id, "name": "Original", "notes": "Keep notes"}

    async def apply_changes(changes):
        change = changes[0]
        return [
            {
                **existing,
                **{
                    key: value
                    for key, value in change.items()
                    if key not in {"action", "category_id"}
                },
            }
        ]

    mutation = AsyncMock(side_effect=apply_changes)
    monkeypatch.setattr(LedgerCategoryRepository, "apply_changes", mutation)
    monkeypatch.setattr("vestry.cli._runner.initialize_ledger_engine", AsyncMock())

    result = CliRunner().invoke(categories.app, ["update", category_id, *options])

    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == {**existing, **expected_fields}
    mutation.assert_awaited_once_with(
        [{"action": "update", "category_id": category_id, **expected_fields}]
    )
