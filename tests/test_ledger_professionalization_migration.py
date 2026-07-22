from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = (
    ROOT
    / "alembic/versions/20260716_0049_ledger_professionalization.py"
)
GOAL_SAVINGS_SUBTYPE_MIGRATION = (
    ROOT
    / "alembic/versions/20260716_0051_allow_goal_savings_account_subtype.py"
)
OVERDUE_STATEMENT_MIGRATION = (
    ROOT
    / "alembic/versions/20260716_0052_allow_overdue_card_statement_status.py"
)
CARD_GRACE_PERIOD_MIGRATION = (
    ROOT
    / "alembic/versions/20260716_0053_remove_card_minimum_grace_period.py"
)
REMOVE_ACCOUNT_SUBTYPES_MIGRATION = (
    ROOT / "alembic/versions/20260722_0063_remove_account_subtypes.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location(
        "migration_20260716_0049_ledger_professionalization",
        MIGRATION,
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_professionalization_migration_follows_goal_savings_head() -> None:
    migration = _load_migration()

    assert migration.revision == "20260716_0049"
    assert migration.down_revision == "20260716_0048"


def test_professionalization_migration_preserves_legacy_ambiguity_for_audit() -> None:
    text = MIGRATION.read_text(encoding="utf-8")

    assert "cash_paid_amount = paid_amount" in text
    assert "original_amount = total_amount - COALESCE(fee_total, 0)" in text
    assert "ck_installments_contract_total" in text
    assert "NOT VALID" in text
    assert "legacy rows remain visible to the integrity audit" in text


def test_professionalization_migration_enforces_normalized_category_identity() -> None:
    text = MIGRATION.read_text(encoding="utf-8")

    assert "lower(btrim(name))" in text
    assert "ck_categories_name_not_blank" in text
    assert "Cannot normalize category names" in text


def test_professionalization_migration_supports_iso_minor_units() -> None:
    migration = _load_migration()

    assert ("transactions", "amount") in migration.MONEY_COLUMNS
    assert ("postings", "amount_signed") in migration.MONEY_COLUMNS
    assert ("goal_savings_profiles", "target_amount") in migration.MONEY_COLUMNS
    assert migration.MONEY_TYPE.precision == 24
    assert migration.MONEY_TYPE.scale == 4


def test_professionalization_migration_accepts_existing_overdue_statements() -> None:
    text = MIGRATION.read_text(encoding="utf-8")

    constraint_start = text.index('"ck_credit_card_statements_status_valid"')
    constraint_block = text[constraint_start : constraint_start + 300]

    assert "'overdue'" in constraint_block


def test_goal_savings_subtype_constraint_is_forward_migrated() -> None:
    text = GOAL_SAVINGS_SUBTYPE_MIGRATION.read_text(encoding="utf-8")

    assert 'down_revision = "20260716_0050"' in text
    assert '"ck_accounts_subtype_matches_type"' in text
    assert "'goal_savings'" in text
    assert "raise RuntimeError" in text


def test_overdue_statement_status_is_forward_migrated() -> None:
    text = OVERDUE_STATEMENT_MIGRATION.read_text(encoding="utf-8")

    assert 'down_revision = "20260716_0051"' in text
    assert '"ck_credit_card_statements_status_valid"' in text
    assert "'overdue'" in text
    assert "Cannot remove the overdue status" in text


def test_card_minimum_grace_period_is_replaced_with_date_ordering() -> None:
    text = CARD_GRACE_PERIOD_MIGRATION.read_text(encoding="utf-8")

    assert 'down_revision = "20260716_0052"' in text
    assert "ck_credit_card_statements_minimum_grace_period" in text
    assert "ck_credit_card_statements_due_after_close" in text
    assert "due_date > closing_date" in text
    assert "DROP CONSTRAINT IF EXISTS" in text
    assert "NOT VALID" in text


def test_account_subtypes_are_removed_and_cards_are_promoted_to_primary_type() -> None:
    text = REMOVE_ACCOUNT_SUBTYPES_MIGRATION.read_text(encoding="utf-8")

    assert 'down_revision = "20260721_0062"' in text
    assert 'op.drop_column("accounts", "subtype")' in text
    assert "type IN ('asset', 'liability', 'credit_card')" in text
    assert "subtype = 'credit_card'" in text
    assert "credit_card_profiles" in text
