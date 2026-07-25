from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from alembic.util.pyfiles import load_python_file

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "alembic/versions/20260725_0068_deepseek_credit_accounting.py"


def test_deepseek_credit_migration_rebuilds_every_provider_constraint(
    monkeypatch,
) -> None:
    migration = load_python_file(MIGRATION.parent, MIGRATION.name)
    dropped: list[tuple[str, str, str]] = []
    created: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        migration,
        "op",
        SimpleNamespace(
            drop_constraint=lambda constraint, table, type_: dropped.append(
                (table, constraint, type_)
            ),
            create_check_constraint=lambda constraint, table, condition: (
                created.append((table, constraint, condition))
            ),
        ),
    )

    migration.upgrade()

    expected = {
        ("provider_usage_attempts", "ck_provider_attempt_provider"),
        ("credit_cost_receipts", "ck_credit_receipt_provider"),
        ("provider_billing_statements", "ck_provider_statement_provider"),
    }
    assert {(table, constraint) for table, constraint, _ in dropped} == expected
    assert {(table, constraint) for table, constraint, _ in created} == expected
    assert {condition for _, _, condition in created} == {
        "provider IN ('deepseek', 'glm', 'voyage')"
    }
