from __future__ import annotations

import hashlib
import io
import json
from functools import partial
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.agents.ledger import tools
from vestry.analysis_runtime import analysis_session_scope_id
from vestry.application.services.proposals import ProposalService
from vestry.application.services.proposals_store import InMemoryProposalStore

ACCOUNT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
CATEGORY = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
REF = {
    "workspace_id": "workspace",
    "execution_id": "execution",
    "artifact_id": "transactions",
}


def row(**changes):
    return {
        "type": "expense",
        "amount": "17.74",
        "currency": "CNY",
        "description": "CSV purchase",
        "date": "2026-07-18",
        "source_account_id": ACCOUNT,
        "category_id": CATEGORY,
        "tags": ["Daily Expenses"],
        "import_source": {
            "provider": "wechat",
            "external_id": changes.get("description", "source-001"),
        },
        **changes,
    }


@pytest.fixture
def runtime(monkeypatch):
    state = SimpleNamespace(
        content=b"",
        scope=analysis_session_scope_id(owner_id="actor", session_id="chat"),
    )

    class Workspace:
        def resolve_artifact(self, **kwargs):
            if kwargs["expected_session_scope_id"] != state.scope:
                raise PermissionError("analysis artifact belongs to another session")
            return SimpleNamespace(
                mime_type="application/json",
                byte_length=len(state.content),
                sha256=getattr(
                    state, "sha256", hashlib.sha256(state.content).hexdigest()
                ),
            ), io.BytesIO(state.content)

    repo = SimpleNamespace(
        get_account_identities=AsyncMock(
            return_value=[{"id": ACCOUNT, "name": "Cash", "currency_code": "CNY"}]
        ),
        get_categories=AsyncMock(
            return_value=[{"id": CATEGORY, "name": "Food", "type": "expense"}]
        ),
    )
    monkeypatch.setattr(tools, "LedgerTransactionRepository", lambda **_kw: repo)
    state.account_guard = AsyncMock()
    state.category_guard = AsyncMock()
    monkeypatch.setattr(tools, "_assert_account_exists", state.account_guard)
    monkeypatch.setattr(tools, "_assert_category_exists", state.category_guard)
    state.writer = AsyncMock(return_value={"success": True})
    state.service = ProposalService(
        store=InMemoryProposalStore(), executors={"create_transaction": state.writer}
    )
    _, handlers = tools.create_ledger_proposal_tools(
        state.service,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        analysis_workspace_service=Workspace(),
    )
    state.propose = handlers["propose_transactions"]
    state.repo = repo
    return state


async def test_1457_rows_use_one_catalog_and_existing_approval_gate(runtime):
    runtime.content = json.dumps(
        {"items": [row(description=f"CSV row {i}") for i in range(1457)]}
    ).encode()
    result = await runtime.propose(
        {"items_artifact": REF}, session_id="chat", actor="actor"
    )
    group = result["proposal_group"]
    assert len(group["items"]) == 1457
    runtime.repo.get_account_identities.assert_awaited_once()
    runtime.repo.get_categories.assert_awaited_once()
    runtime.account_guard.assert_awaited_once()
    runtime.category_guard.assert_awaited_once()
    runtime.writer.assert_not_awaited()
    approved = await runtime.service.approve_all(
        group["group_id"], actor="actor", expected_version=group["version"]
    )
    assert approved.status == "approved"
    assert runtime.writer.await_count == 1457
    assert runtime.writer.call_args.args[0]["amount"] == "17.74"
    await runtime.service.approve_all(
        group["group_id"], actor="actor", expected_version=group["version"]
    )
    assert runtime.writer.await_count == 1457


async def test_adjustment_artifact_preserves_semantics_without_posting(runtime):
    item = row(
        category_id=None,
        tags=[],
        exclude_from_budget=True,
        exclude_from_ei=True,
        import_source={
            "provider": "bank",
            "external_id": "balance-1",
            "record_kind": "balance_adjustment",
        },
    )
    runtime.content = json.dumps({"items": [item]}).encode()
    result = await runtime.propose(
        {"items_artifact": REF}, session_id="chat", actor="actor"
    )
    payload = result["proposal_group"]["items"][0]["current_revision"]["payload"]
    assert payload["import_source"]["record_kind"] == "balance_adjustment"
    assert payload["category_id"] is None and payload["tags"] == []
    assert payload["exclude_from_budget"] and payload["exclude_from_ei"]
    runtime.writer.assert_not_awaited()


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": "NaN"},
        {"amount": "-1"},
        {"date": "not-a-date"},
        {"description": ""},
        {"idempotency_key": "injected-key"},
        {"unknown": True},
    ],
)
async def test_invalid_last_row_does_not_publish_partial_batch(runtime, changes):
    runtime.content = json.dumps(
        {"items": [row() for _ in range(1000)] + [row(**changes)]}
    ).encode()
    with pytest.raises(ValueError, match="Row 1001"):
        await runtime.propose({"items_artifact": REF}, session_id="chat", actor="actor")
    runtime.writer.assert_not_awaited()


async def test_artifact_rejects_other_actor_session_and_changed_content(runtime):
    runtime.content = json.dumps({"items": [row()]}).encode()
    with pytest.raises(PermissionError):
        await runtime.propose(
            {"items_artifact": REF}, session_id="other-chat", actor="actor"
        )
    with pytest.raises(PermissionError):
        await runtime.propose(
            {"items_artifact": REF}, session_id="chat", actor="other-actor"
        )
    runtime.sha256 = "0" * 64
    with pytest.raises(ValueError, match="changed"):
        await runtime.propose({"items_artifact": REF}, session_id="chat", actor="actor")
    runtime.writer.assert_not_awaited()


async def test_explicit_inputs_and_batch_limit(runtime):
    with pytest.raises(ValueError, match="exactly one"):
        await runtime.propose(
            {"items": [row()], "items_artifact": REF}, session_id="chat", actor="actor"
        )
    runtime.content = json.dumps({"items": [row()] * 10001}).encode()
    with pytest.raises(ValueError, match="10000"):
        await runtime.propose({"items_artifact": REF}, session_id="chat", actor="actor")
    runtime.repo.get_account_identities.assert_not_awaited()


async def test_import_identity_survives_new_batches_and_missing_identity_fails(runtime):
    runtime.content = json.dumps({"items": [row()]}).encode()
    first = await runtime.propose(
        {"items_artifact": REF}, session_id="chat", actor="actor"
    )
    second = await runtime.propose(
        {"items_artifact": REF}, session_id="chat", actor="actor"
    )
    a = first["proposal_group"]["items"][0]["current_revision"]["payload"]
    b = second["proposal_group"]["items"][0]["current_revision"]["payload"]
    assert a["idempotency_key"] == b["idempotency_key"]
    assert a["import_source"] == {"provider": "wechat", "external_id": "source-001"}
    missing = row()
    missing.pop("import_source")
    runtime.content = json.dumps({"items": [missing]}).encode()
    with pytest.raises(ValueError, match="Row 1"):
        await runtime.propose({"items_artifact": REF}, session_id="chat", actor="actor")


async def test_approval_reuses_reference_reads_but_next_request_revalidates(runtime):
    normalizer = partial(
        tools._normalize_transaction_payload,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
    )
    runtime.service._payload_normalizers["create_transaction"] = normalizer
    runtime.content = json.dumps(
        {"items": [row(description=f"row-{i}") for i in range(100)]}
    ).encode()
    result = await runtime.propose(
        {"items_artifact": REF}, session_id="chat", actor="actor"
    )
    group = result["proposal_group"]
    runtime.repo.get_account_identities.reset_mock()
    runtime.repo.get_categories.reset_mock()
    runtime.account_guard.reset_mock()
    runtime.category_guard.reset_mock()
    await runtime.service.approve_all(
        group["group_id"], actor="actor", expected_version=group["version"]
    )
    runtime.repo.get_account_identities.assert_awaited_once()
    runtime.repo.get_categories.assert_awaited_once()
    runtime.account_guard.assert_awaited_once()
    runtime.category_guard.assert_awaited_once()
    await normalizer(group["items"][0]["current_revision"]["payload"])
    assert runtime.repo.get_account_identities.await_count == 2
    assert runtime.account_guard.await_count == 2


async def test_unresolved_optional_classification_does_not_block_draft(
    runtime, monkeypatch
):
    from vestry.application.services.transaction_artifact import transaction_items_hash

    items = [row(category_id=None, tags=[])]
    runtime.content = json.dumps({"items": items}).encode()
    classified = {
        "input_sha256": transaction_items_hash(items),
        "status": "needs_review",
        "unresolved": [{"rows": [1], "fields": ["category_id", "tags"]}],
        "suggestions": [],
        "selected_rows": [1],
    }
    monkeypatch.setattr(
        tools,
        "FileToolResultStore",
        lambda: SimpleNamespace(fetch=lambda **_kw: {"value": classified}),
    )
    result = await runtime.propose(
        {"items_artifact": REF, "classification_ref": "tr_review"},
        session_id="chat",
        actor="actor",
    )
    payload = result["proposal_group"]["items"][0]["current_revision"]["payload"]
    assert payload.get("category_id") is None
    assert payload["tags"] == []
    runtime.writer.assert_not_awaited()


async def test_classification_reference_flows_through_existing_approval(
    runtime, monkeypatch
):
    from vestry.application.services.transaction_artifact import transaction_items_hash

    items = [row(category_id=None, tags=[], notes="Original source purpose")]
    runtime.content = json.dumps({"items": items}).encode()
    classified = {
        "input_sha256": transaction_items_hash(items),
        "status": "classified",
        "unresolved": [],
        "suggestions": [
            {"rows": [1], "category_id": CATEGORY, "tags": ["Daily Expenses"]}
        ],
    }
    monkeypatch.setattr(
        tools,
        "FileToolResultStore",
        lambda: SimpleNamespace(fetch=lambda **_kw: {"value": classified}),
    )
    result = await runtime.propose(
        {"items_artifact": REF, "classification_ref": "tr_classified"},
        session_id="chat",
        actor="actor",
    )
    group = result["proposal_group"]
    payload = group["items"][0]["current_revision"]["payload"]
    assert payload["category_id"] == CATEGORY
    assert payload["tags"] == ["Daily Expenses"]
    assert payload["notes"] == items[0]["notes"]
    assert payload["import_source"] == items[0]["import_source"]
    runtime.writer.assert_not_awaited()
    await runtime.service.approve_all(
        group["group_id"], actor="actor", expected_version=group["version"]
    )
    runtime.writer.assert_awaited_once()
    items[0]["amount"] = "99"
    runtime.content = json.dumps({"items": items}).encode()
    with pytest.raises(ValueError, match="different transaction artifact"):
        await runtime.propose(
            {"items_artifact": REF, "classification_ref": "tr_classified"},
            session_id="chat",
            actor="actor",
        )
