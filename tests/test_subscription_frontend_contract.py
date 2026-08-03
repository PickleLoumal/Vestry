from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOL_PERMISSION_FIELDS = (
    REPO_ROOT
    / "frontend/src/components/tool-permission/ToolPermissionCard/shared/fieldConfig.ts"
)
SUBSCRIPTION_RESPONSE_MODEL = (
    REPO_ROOT / "frontend/src/shared/api/generated/model/subscriptionResponse.ts"
)


def test_subscription_proposal_ui_does_not_edit_computed_next_due_date() -> None:
    source = TOOL_PERMISSION_FIELDS.read_text()
    create_subscription_block = source.split("create_subscription:", 1)[1].split(
        "update_subscription:", 1
    )[0]

    assert "schedule" in create_subscription_block
    assert "as_of" in create_subscription_block
    assert "billing_anchor_date" not in create_subscription_block
    assert "next_due_date" not in create_subscription_block


def test_frontend_subscription_response_exposes_created_at() -> None:
    source = SUBSCRIPTION_RESPONSE_MODEL.read_text()

    assert "created_at: string" in source
    assert "source_url?" in source
    assert "icon_key?" in source
    assert "icon_url?" in source
