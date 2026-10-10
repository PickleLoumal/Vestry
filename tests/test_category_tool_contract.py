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
    command = CategoryProposalArguments.model_validate({"changes": [change]})
    assert command.changes[0].model_dump(mode="json", exclude_unset=True) == change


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
        CategoryProposalArguments.model_validate({"changes": [change]})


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
        {"changes": [change]}, session_id="category-review", actor="test-user"
    )
    group = result["proposal_group"]
    assert group["summary"] == ""
    assert group["items"][0]["current_revision"]["payload"] == payload
    schema = next(tool for tool in schemas if tool["name"] == "propose_category_change")
    assert set(schema["parameters"]["properties"]) == {"changes"}


async def test_category_batch_uses_one_group_and_one_approval(monkeypatch):
    from unittest.mock import AsyncMock

    from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    from vestry.agents.ledger.tools import create_ledger_proposal_tools
    from vestry.application.services.proposals import ProposalService
    from vestry.application.services.proposals_store import InMemoryProposalStore

    async def prepare(change):
        return {
            "change": change,
            "_state_revision": "reviewed",
            "_budget_month": "2026-10",
            "_details": {
                "before": None,
                "after": change,
                "affected_categories": [],
                "budget_reset_from": None,
            },
        }

    monkeypatch.setattr("vestry.agents.ledger.tools.prepare_category_change", prepare)
    execute = AsyncMock(side_effect=lambda payload: {"category": payload["change"]})
    service = ProposalService(
        store=InMemoryProposalStore(), executors={"category_change": execute}
    )
    _, handlers = create_ledger_proposal_tools(
        service, market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    changes = [
        {"action": "create", "name": name} for name in ["餐饮", "交通", "转账支出"]
    ]
    result = await handlers["propose_category_change"](
        {"changes": changes},
        session_id="batch",
        actor="actor",
    )
    group = result["proposal_group"]
    assert len(group["items"]) == 3
    execute.assert_not_awaited()
    approved = await service.approve_all(
        group["group_id"], actor="actor", expected_version=group["version"]
    )
    assert approved.status == "approved"
    assert execute.await_count == 3
    assert [c.args[0]["change"] for c in execute.await_args_list] == changes


@pytest.mark.parametrize(
    "changes", [[], [{"action": "create", "name": "valid"}, {"action": "invalid"}]]
)
def test_category_batch_rejects_invalid_input_as_a_whole(changes):
    with pytest.raises(ValidationError):
        CategoryProposalArguments.model_validate({"changes": changes})
