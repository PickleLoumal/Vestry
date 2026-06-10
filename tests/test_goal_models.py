from __future__ import annotations

from pathlib import Path

from sqlalchemy.dialects.postgresql import JSONB, UUID

from vestry.ledger.models import GoalEvaluationSnapshotModel, GoalModel

ROOT = Path(__file__).resolve().parents[1]


def test_goal_model_exposes_quantified_guardrail_columns() -> None:
    columns = GoalModel.__table__.c

    assert str(GoalModel.__table__.name) == "goals"
    assert isinstance(columns.id.type, UUID)
    assert str(columns.status.type.length) == "32"
    assert isinstance(columns.primary_metric.type, JSONB)
    assert isinstance(columns.guardrails.type, JSONB)
    metadata_column = GoalModel.metadata_json.property.columns[0]
    assert metadata_column.name == "metadata"
    assert isinstance(metadata_column.type, JSONB)


def test_goal_snapshot_model_links_back_to_goal() -> None:
    columns = GoalEvaluationSnapshotModel.__table__.c
    foreign_keys = {fk.target_fullname for fk in columns.goal_id.foreign_keys}

    assert (
        str(GoalEvaluationSnapshotModel.__table__.name)
        == "goal_evaluation_snapshots"
    )
    assert "goals.id" in foreign_keys
    assert isinstance(columns.primary_metric_value.type, JSONB)
    assert isinstance(columns.guardrail_values.type, JSONB)
    assert isinstance(columns.quant_meta.type, JSONB)


def test_goal_migration_creates_goal_tables_with_owner_rls() -> None:
    migration = ROOT / "alembic/versions/20260606_0035_ai_quantified_goals.py"
    text = migration.read_text()

    assert 'down_revision = "20260531_0034"' in text
    assert 'op.create_table("goals"' in text
    assert 'op.create_table("goal_evaluation_snapshots"' in text
    assert "current_user_owns_ledger(ledger_id)" in text
    assert '_enable_all_policy("goals", "current_user_owns_ledger(ledger_id)")' in text
    assert '"goal_evaluation_snapshots",' in text
