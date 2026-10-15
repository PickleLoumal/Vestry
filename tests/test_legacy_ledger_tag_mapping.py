from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from alembic.util.pyfiles import load_python_file


def _load_single_ledger_migration_module():
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic/versions/20260316_0003_consolidate_single_ledger.py"
    )
    spec = importlib.util.spec_from_file_location(
        "migration_20260316_0003_consolidate_single_ledger", migration_path
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_migration_script_loads_via_alembic_loader():
    migration_dir = Path(__file__).resolve().parents[1] / "alembic/versions"
    module = load_python_file(
        str(migration_dir), "20260316_0003_consolidate_single_ledger.py"
    )

    assert module.revision == "20260316_0003"


def test_migration_backfill_uses_legacy_ledger_name_as_transaction_tag():
    migration = _load_single_ledger_migration_module()

    assert migration._semantic_tag_for_ledger("日常开支") == "日常开支"
    assert migration._semantic_tag_for_ledger(" 固定支出 ") == "固定支出"
    assert migration._semantic_tag_for_ledger("意外支出") == "意外支出"
