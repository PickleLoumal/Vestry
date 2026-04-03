from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _load_migration_module():
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic/versions/20260402_0007_hierarchical_categories.py"
    )
    spec = importlib.util.spec_from_file_location(
        "migration_20260402_0007_hierarchical_categories",
        migration_path,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_split_hierarchical_category_label_supports_existing_delimiters() -> None:
    migration = _load_migration_module()

    assert migration._split_hierarchical_category_label("身体 / 运动与健身") == (
        "身体",
        "运动与健身",
    )
    assert migration._split_hierarchical_category_label("身体-运动与健身") == (
        "身体",
        "运动与健身",
    )
    assert migration._split_hierarchical_category_label("交通") is None


def test_build_category_hierarchy_plan_reuses_existing_parent_and_preserves_leaf_row() -> None:
    migration = _load_migration_module()

    plan = migration._build_category_hierarchy_plan(
        [
            {
                "id": "parent-existing",
                "ledger_id": "ledger-1",
                "type": "expense",
                "parent_id": None,
                "name": "身体",
            },
            {
                "id": "leaf-1",
                "ledger_id": "ledger-1",
                "type": "expense",
                "parent_id": None,
                "name": "身体 / 运动与健身",
            },
            {
                "id": "leaf-2",
                "ledger_id": "ledger-1",
                "type": "expense",
                "parent_id": None,
                "name": "购物 / 学习",
            },
        ]
    )

    assert plan["parents_to_create"] == [
        {
            "ledger_id": "ledger-1",
            "type": "expense",
            "name": "购物",
        }
    ]
    assert plan["leaf_updates"] == [
        {
            "category_id": "leaf-1",
            "ledger_id": "ledger-1",
            "type": "expense",
            "old_name": "身体 / 运动与健身",
            "new_name": "运动与健身",
            "parent_name": "身体",
        },
        {
            "category_id": "leaf-2",
            "ledger_id": "ledger-1",
            "type": "expense",
            "old_name": "购物 / 学习",
            "new_name": "学习",
            "parent_name": "购物",
        },
    ]
