from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path


def _load_migration_module():
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic/versions/20260408_0022_cleanup_orphaned_opposite_root_categories.py"
    )
    spec = importlib.util.spec_from_file_location(
        "migration_20260408_0022_cleanup_orphaned_opposite_root_categories",
        migration_path,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_build_cleanup_plan_deletes_older_unused_root_when_opposite_type_is_in_use() -> None:
    migration = _load_migration_module()

    plan = migration._build_cleanup_plan(
        [
            {
                "id": "expense-ghost",
                "ledger_id": "ledger-1",
                "name": "工资",
                "type": "expense",
                "parent_id": None,
                "created_at": datetime(2026, 2, 13, tzinfo=timezone.utc),
                "has_tx": False,
                "has_budget": False,
                "has_subscription": False,
                "has_installment": False,
                "has_child": False,
            },
            {
                "id": "income-live",
                "ledger_id": "ledger-1",
                "name": "工资",
                "type": "income",
                "parent_id": None,
                "created_at": datetime(2026, 3, 20, tzinfo=timezone.utc),
                "has_tx": True,
                "has_budget": False,
                "has_subscription": False,
                "has_installment": False,
                "has_child": False,
            },
        ]
    )

    assert plan == ["expense-ghost"]


def test_build_cleanup_plan_keeps_newer_unused_duplicate_root() -> None:
    migration = _load_migration_module()

    plan = migration._build_cleanup_plan(
        [
            {
                "id": "income-live",
                "ledger_id": "ledger-1",
                "name": "红包",
                "type": "income",
                "parent_id": None,
                "created_at": datetime(2026, 2, 13, tzinfo=timezone.utc),
                "has_tx": True,
                "has_budget": False,
                "has_subscription": False,
                "has_installment": False,
                "has_child": False,
            },
            {
                "id": "expense-future",
                "ledger_id": "ledger-1",
                "name": "红包",
                "type": "expense",
                "parent_id": None,
                "created_at": datetime(2026, 3, 20, tzinfo=timezone.utc),
                "has_tx": False,
                "has_budget": False,
                "has_subscription": False,
                "has_installment": False,
                "has_child": False,
            },
        ]
    )

    assert plan == []
