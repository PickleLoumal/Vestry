from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_SUBSCRIPTION_COMMAND = REPO_ROOT / "packages/cli/src/commands/subscription.ts"
CLI_SCHEMA = REPO_ROOT / "packages/cli/src/api/schema.ts"


def test_package_cli_subscription_command_uses_versioned_schedule_contract() -> None:
    source = CLI_SUBSCRIPTION_COMMAND.read_text()

    assert '"effective-from"' in source
    assert '"day-of-month"' not in source
    assert '"expected-version"' in source
    assert '"as-of"' in source
    assert "schedule_change" in source
    assert "billing_anchor_date" not in source
    assert "--next-billing-date" not in source
    assert "argv.nextBillingDate" not in source
    assert "next_billing_date" not in source


def test_package_cli_static_schema_uses_schedule_and_occurrence_fields() -> None:
    schema = CLI_SCHEMA.read_text()

    assert 'schedule: components["schemas"]["WeeklyScheduleInput"]' in schema
    assert 'components["schemas"]["MonthlyScheduleInput"]' in schema
    assert "schedule_change?:" in schema
    assert "next_due_occurrence_key" in schema
    assert "day_of_month" not in schema
    assert "day_mode" not in schema
    assert "billing_anchor_date" not in schema
    assert "next_billing_date" not in schema
