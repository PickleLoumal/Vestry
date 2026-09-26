from __future__ import annotations

import pytest
from pydantic import ValidationError

from vestry.application.services.category_tools import (
    CategoryProposalArguments,
    normalize_category_payload,
    patch_category_payload,
)


@pytest.mark.parametrize(
    "change",
    [
        {"action": "create", "name": "Coffee", "parent_id": None},
        {"action": "update", "category_id": "category-id", "name": "Coffee"},
        {"action": "update", "category_id": "category-id", "parent_id": None},
        {"action": "delete", "category_id": "category-id"},
    ],
)
def test_category_commands_preserve_explicit_fields(change):
    command = CategoryProposalArguments.model_validate({"change": change})
    assert command.change.model_dump(mode="json", exclude_unset=True) == change


@pytest.mark.parametrize(
    "change",
    [
        {"action": "create", "name": " "},
        {"action": "delete", "category_id": "id", "parent_id": None},
        {"action": "update", "category_id": "id", "arbitrary": True},
        {"action": "replace", "name": "X"},
    ],
)
def test_category_commands_reject_invalid_or_unadvertised_fields(change):
    with pytest.raises(ValidationError):
        CategoryProposalArguments.model_validate({"change": change})


async def test_category_patch_preserves_action_and_target(monkeypatch):
    from unittest.mock import AsyncMock

    previous = {
        "change": {"action": "update", "category_id": "id", "parent_id": "old"},
        "_state_revision": "before",
    }
    prepare = AsyncMock(return_value={"validated": True})
    monkeypatch.setattr(
        "vestry.application.services.category_tools.prepare_category_change", prepare
    )
    await patch_category_payload(
        {"change": {"parent_id": None}}, previous, {"change": {"parent_id": None}}
    )
    prepare.assert_awaited_once_with(
        {"action": "update", "category_id": "id", "parent_id": None}, previous=previous
    )


async def test_category_approval_requires_reviewed_state():
    with pytest.raises(ValueError, match="reviewed state"):
        await normalize_category_payload(
            {"change": {"action": "create", "name": "Coffee"}}
        )


async def test_category_proposal_needs_no_memo_and_preserves_reviewed_change(
    monkeypatch,
):
    from unittest.mock import AsyncMock

    from tests.support.analysis_runtime import (
        CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        construction_only_proposal_service,
    )
    from vestry.agents.ledger.tools import create_ledger_proposal_tools

    change = {"action": "create", "name": "Coffee", "parent_id": "daily"}
    payload = {
        "change": change,
        "_state_revision": "reviewed",
        "_budget_month": "2026-09",
        "_details": {
            "before": None,
            "after": {
                "name": "Coffee",
                "parent_id": "daily",
                "full_path": "Daily / Coffee",
            },
            "affected_categories": [],
            "budget_reset_from": None,
        },
    }
    monkeypatch.setattr(
        "vestry.agents.ledger.tools.prepare_category_change",
        AsyncMock(return_value=payload),
    )
    schemas, handlers = create_ledger_proposal_tools(
        construction_only_proposal_service(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    result = await handlers["propose_category_change"](
        {"change": change}, session_id="category-review", actor="test-user"
    )
    group = result["proposal_group"]
    assert group["summary"] == ""
    assert group["items"][0]["current_revision"]["payload"] == payload
    schema = next(tool for tool in schemas if tool["name"] == "propose_category_change")
    assert set(schema["parameters"]["properties"]) == {"change"}
