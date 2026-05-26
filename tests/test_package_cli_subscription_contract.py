from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CLI_SUBSCRIPTION_COMMAND = REPO_ROOT / "packages/cli/src/commands/subscription.ts"
CLI_SCHEMA = REPO_ROOT / "packages/cli/src/api/schema.ts"
CLI_DIST = REPO_ROOT / "packages/cli/dist/vestry.js"


def test_package_cli_subscription_command_uses_billing_anchor_date_contract() -> None:
    source = CLI_SUBSCRIPTION_COMMAND.read_text()

    assert '"billing-anchor-date"' in source
    assert "argv.billingAnchorDate" in source
    assert "billing_anchor_date" in source
    assert "--next-billing-date" not in source
    assert "argv.nextBillingDate" not in source
    assert "next_billing_date" not in source


def test_package_cli_static_schema_uses_subscription_anchor_and_due_fields() -> None:
    schema = CLI_SCHEMA.read_text()

    assert "billing_anchor_date: string;" in schema
    assert "billing_anchor_date?: string | null;" in schema
    assert "next_due_date: string;" in schema
    assert "next_billing_date" not in schema


def test_tracked_cli_dist_matches_subscription_anchor_contract() -> None:
    dist = CLI_DIST.read_text()

    assert '"billing-anchor-date"' in dist
    assert "argv.billingAnchorDate" in dist
    assert "billing_anchor_date" in dist
    assert "--next-billing-date" not in dist
    assert "argv.nextBillingDate" not in dist
    assert "next_billing_date" not in dist
