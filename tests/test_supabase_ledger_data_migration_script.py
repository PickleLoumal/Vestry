from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/supabase_migrate_ledger_data.py"

spec = importlib.util.spec_from_file_location("supabase_migrate_ledger_data", SCRIPT)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


def test_copy_plan_places_self_referenced_tables_before_dependents() -> None:
    plan = list(module.COPY_PLAN)

    assert plan.index("ledgers") < plan.index("accounts")
    assert plan.index("accounts") < plan.index("credit_card_profiles")
    assert plan.index("categories") < plan.index("journal_entries")
    assert plan.index("journal_entries") < plan.index("postings")
    assert plan.index("journal_entries") < plan.index("transactions")
    assert plan.index("transactions") < plan.index("account_reconciliations")
    assert plan.index("piggy_banks") < plan.index("piggy_bank_linked_accounts")


def test_toposort_self_fk_emits_parent_rows_before_children() -> None:
    root_id = uuid4()
    child_id = uuid4()
    grandchild_id = uuid4()
    rows = (
        {"id": grandchild_id, "parent_id": child_id},
        {"id": child_id, "parent_id": root_id},
        {"id": root_id, "parent_id": None},
    )

    sorted_rows = module._toposort_self_fk(
        rows,
        id_column="id",
        parent_column="parent_id",
    )

    assert [row["id"] for row in sorted_rows] == [root_id, child_id, grandchild_id]


def test_direct_ledger_tables_include_core_and_indirect_children() -> None:
    assert "accounts" in module.DIRECT_LEDGER_TABLES
    assert "transactions" in module.DIRECT_LEDGER_TABLES
    assert "postings" in module.DIRECT_LEDGER_TABLES
    assert "piggy_bank_linked_accounts" in module.DIRECT_LEDGER_TABLES
