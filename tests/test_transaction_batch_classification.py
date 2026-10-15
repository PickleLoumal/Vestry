from __future__ import annotations

import asyncio
import hashlib
import io
import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.test_csv_review_resolution_agent import JevFixture
from vestry.application.services.transaction_batch_classification import classify_batch
from vestry.infrastructure.choice_batch import fits, pack_choices
from vestry.infrastructure.clients.typesafe import ChoiceQuestion, TypeSafeError
from vestry.orchestrator.tool_result_store import FileToolResultStore
from vestry.orchestrator.tool_runtime_context import (
    ToolInvocationContext,
    reset_active_tool_invocation_context,
    set_active_tool_invocation_context,
)
from vestry.orchestrator.tools import transaction_batch as tools

CATEGORIES = [
    {
        "id": "food",
        "name": "Meals",
        "full_path": "Living > Meals",
        "type": "expense",
        "is_leaf": True,
    }
]


def item(**kwargs):
    return {
        "type": "expense",
        "source_account_id": "account",
        "date": "2026-01-01",
        "description": "Lunch",
        "amount": "12.50",
        "currency": "CNY",
        "import_source": {"provider": "test", "external_id": "1"},
        **kwargs,
    }


async def test_thousand_occurrences_share_judgment_without_collapsing_rows():
    jev = JevFixture()
    rows = [
        item(import_source={"provider": "test", "external_id": str(i)})
        for i in range(1000)
    ]
    result = await classify_batch(rows, CATEGORIES, jev=jev, model="jev-1.13.0")
    assert len(jev.calls) == 1
    assert len(jev.calls[0]["questions"]) == 2
    assert result["row_count"] == 1000
    assert result["suggestions"][0]["rows"] == list(range(1, 1001))
    assert result["unresolved"] == []
    assert all(r["import_source"]["external_id"] == str(i) for i, r in enumerate(rows))


async def test_distinct_contexts_not_merged_and_confirmed_values_not_reclassified():
    jev = JevFixture()
    result = await classify_batch(
        [
            item(notes="Lunch"),
            item(notes="Emergency"),
            item(category_id="food", tags=["Daily Expenses"]),
        ],
        CATEGORIES,
        jev=jev,
        model="jev-1.13.0",
    )
    assert len(jev.calls) == 1
    assert len(jev.calls[0]["questions"]) == 4
    assert result["suggestions"][-1]["tags"] == ["Daily Expenses"]


async def test_all_thousand_unique_rows_are_classified_without_cost_admission():
    jev = JevFixture()
    rows = [
        item(description=f"Synthetic purchase {i}", amount=Decimal("12.50"))
        for i in range(1000)
    ]
    result = await classify_batch(rows, CATEGORIES, jev=jev, model="jev-1.13.0")
    covered = {
        i
        for group in result["suggestions"] + result["unresolved"]
        for i in group["rows"]
    }
    assert covered == set(range(1, 1001))
    assert "cost" not in result
    assert len(jev.calls) < 1000
    assert result["unresolved"] == []


async def test_free_form_tags_are_preserved_while_missing_budget_tag_is_classified():
    jev = JevFixture()
    result = await classify_batch(
        [item(tags=["Travel"]), item(tags=["Fixed Expenses", "Travel"])],
        CATEGORIES,
        jev=jev,
        model="jev-1.13.0",
    )
    assert "r0:tag" in jev.calls[0]["questions"]
    assert "r1:tag" not in jev.calls[0]["questions"]
    assert "Travel" in result["suggestions"][0]["tags"]
    assert len(result["suggestions"][0]["tags"]) == 2
    assert result["suggestions"][1]["tags"] == ["Fixed Expenses", "Travel"]


async def test_disabled_jev_returns_unresolved_without_requests():
    result = await classify_batch(
        [item()],
        CATEGORIES,
        jev=None,
        model="jev-1.13.0",
    )
    assert result["status"] == "needs_review"
    assert result["usage"]["jev_requests"] == 0
    assert "cost" not in result


async def test_income_needs_no_expense_tag_and_confirmed_refund_tag_survives():
    jev = JevFixture()
    categories = [{**CATEGORIES[0], "type": "income"}]
    result = await classify_batch(
        [item(type="income"), item(type="income", tags=["Daily Expenses"])],
        categories,
        jev=jev,
        model="jev-1.13.0",
    )
    assert result["status"] == "classified"
    assert all(not key.endswith(":tag") for key in jev.calls[0]["questions"])
    assert result["suggestions"][0]["tags"] == []
    assert result["suggestions"][1]["tags"] == ["Daily Expenses"]


async def test_unavailable_jev_stops_remaining_provider_attempts():
    jev = SimpleNamespace(evaluate=AsyncMock(side_effect=TypeSafeError("offline")))
    result = await classify_batch(
        [item(description=f"Purchase {i}") for i in range(100)],
        CATEGORIES,
        jev=jev,
        model="jev-1.13.0",
    )
    assert jev.evaluate.await_count == 1
    assert len(result["unresolved"]) == 100


async def test_fallback_asks_all_unresolved_questions_without_output_cap():
    jev = JevFixture(lambda _key, _options: "unknown")
    fallback = SimpleNamespace(chat=AsyncMock(return_value='{"choices":{}}'))
    result = await classify_batch(
        [item(description=f"Purchase {i}") for i in range(100)],
        CATEGORIES,
        jev=jev,
        model="jev-1.13.0",
        fallback=fallback,
        fallback_model="deepseek-flash",
    )
    assert fallback.chat.await_count > 1
    asked = []
    for call in fallback.chat.call_args_list:
        payload = json.loads(call.kwargs["messages"][1]["content"])
        asked.extend(payload["questions"])
        assert call.kwargs["max_tokens"] is None
    assert len(asked) == len(set(asked)) == 200
    assert len(result["unresolved"]) == 100


async def test_failed_jev_does_not_block_fallback():
    jev = SimpleNamespace(evaluate=AsyncMock(side_effect=TypeSafeError("timeout")))
    fallback = SimpleNamespace(chat=AsyncMock(return_value='{"choices":{}}'))
    result = await classify_batch(
        [item()],
        CATEGORIES,
        jev=jev,
        model="jev-1.13.0",
        fallback=fallback,
        fallback_model="deepseek-flash",
    )
    assert jev.evaluate.await_count == 1
    fallback.chat.assert_awaited_once()
    assert result["status"] == "needs_review"


async def test_fallback_receives_only_unknown_questions_and_rejects_invented_values():
    jev = JevFixture(
        lambda key, opts: "unknown" if key.endswith("category_id") else next(iter(opts))
    )
    fallback = SimpleNamespace(
        chat=AsyncMock(
            return_value=json.dumps(
                {
                    "choices": {
                        "r0:category_id": "invented",
                        "r0:tag": "Unexpected Expenses",
                    }
                }
            )
        )
    )
    result = await classify_batch(
        [item()],
        CATEGORIES,
        jev=jev,
        model="jev-1.13.0",
        fallback=fallback,
        fallback_model="deepseek-flash",
    )
    payload = json.loads(fallback.chat.call_args.kwargs["messages"][1]["content"])
    assert list(payload["questions"]) == ["r0:category_id"]
    assert result["unresolved"][0]["fields"] == ["category_id"]
    assert result["suggestions"][0]["tags"] == ["Fixed Expenses"]
    assert result["usage"]["fallback_requests"] == 1
    assert fallback.chat.call_args.kwargs["provider_options"] == {"thinking": False}
    assert fallback.chat.call_args.kwargs["max_tokens"] is None


async def test_missing_catalog_not_fabricated_and_oversize_never_truncated():
    jev = JevFixture()
    result = await classify_batch(
        [item(description="x" * 70000)], CATEGORIES, jev=jev, model="jev-1.13.0"
    )
    assert jev.calls == []
    assert result["unresolved"][0]["rows"] == [1]
    assert "context_limit" in result["reasons"]
    empty = await classify_batch([item(type="income")], [], jev=jev, model="jev-1.13.0")
    assert empty["unresolved"][0]["fields"] == ["category_id"]
    assert jev.calls == []


def test_packing_keeps_all_questions_and_respects_both_limits():
    units = []
    for i in range(100):
        units.append(
            (
                {str(i): {"description": "x" * 1000}},
                {
                    str(i): ChoiceQuestion(
                        instructions=f"Which choice for rows.{i}?",
                        criteria={"a": "A", "b": "B"},
                    )
                },
            )
        )
    batches = list(pack_choices(units, shared={"catalog": "shared"}))
    assert 1 < len(batches) < 10
    assert all(fits(state, questions) for state, questions in batches)
    assert sum(len(questions) for _, questions in batches) == 100


@pytest.fixture
def handler_setup(monkeypatch, tmp_path):
    content = json.dumps(
        {
            "items": [
                item(import_source={"provider": "test", "external_id": str(i)})
                for i in range(101)
            ]
        }
    ).encode()

    def resolve_artifact(**kwargs):
        assert kwargs["expected_session_scope_id"]
        return SimpleNamespace(
            mime_type="application/json",
            byte_length=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        ), io.BytesIO(content)

    workspace = SimpleNamespace(resolve_artifact=resolve_artifact)
    monkeypatch.setattr(
        tools,
        "LedgerTransactionRepository",
        lambda **_kw: SimpleNamespace(
            get_categories=AsyncMock(return_value=CATEGORIES),
            import_source_snapshot=AsyncMock(return_value=[]),
        ),
    )
    monkeypatch.setattr(
        tools,
        "resolve_binding",
        lambda _slot: SimpleNamespace(
            model="jev-1.13.0", provider="typesafe", enabled=True
        ),
    )
    call = AsyncMock(
        return_value={
            "status": "classified",
            "row_count": 101,
            "suggestions": [],
            "unresolved": [],
            "reasons": [],
            "usage": {},
        }
    )
    monkeypatch.setattr(tools, "classify_batch", call)
    store = FileToolResultStore(base_dir=tmp_path)
    return workspace, store, call


async def test_concurrent_and_restarted_tool_reuses_durable_result(handler_setup):
    workspace, store, call = handler_setup
    args = {
        "items_artifact": {"workspace_id": "w", "execution_id": "e", "artifact_id": "a"}
    }
    td = tools.make_transaction_batch_tool(workspace, None, store=store)
    results = await asyncio.gather(
        *(td.handler(args, actor="actor", session_id="chat") for _ in range(5))
    )
    restarted = tools.make_transaction_batch_tool(workspace, None, store=store)
    cached = await restarted.handler(args, actor="actor", session_id="chat")
    assert cached["reused"]
    assert cached["suggestions"] == results[0]["suggestions"]
    call.assert_awaited_once()
    await restarted.handler(args, actor="other", session_id="chat")
    assert call.await_count == 2


@pytest.mark.parametrize("count,limit", [(100, None), (101, 100), (101, None)])
async def test_classifier_threshold_uses_selected_records_before_provider_requests(
    handler_setup,
    count,
    limit,
):
    workspace, store, call = handler_setup
    rows = [
        item(import_source={"provider": "test", "external_id": str(i)})
        for i in range(count)
    ]
    content = json.dumps({"items": rows}).encode()
    workspace.resolve_artifact = lambda **_: (
        SimpleNamespace(
            mime_type="application/json",
            byte_length=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        ),
        io.BytesIO(content),
    )
    td = tools.make_transaction_batch_tool(workspace, None, store=store)
    args = {
        "items_artifact": {"workspace_id": "w", "execution_id": "e", "artifact_id": "a"}
    }
    if limit is not None:
        args["limit"] = limit
    if min(count, limit or count) <= 100:
        with pytest.raises(ValueError, match="more than 100 selected"):
            await td.handler(args, actor="actor", session_id="chat")
        call.assert_not_awaited()
    else:
        await td.handler(args, actor="actor", session_id="chat")
        assert len(call.call_args.args[0]) == 101


async def test_source_matching_selects_101_and_preserves_artifact_rows(
    handler_setup, monkeypatch
):
    from vestry.application.services.transaction_artifact import apply_classification

    workspace, store, call = handler_setup
    rows = [
        item(import_source={"provider": "bank", "external_id": str(i)})
        for i in [0, 0, *range(1, 106)]
    ]
    content = json.dumps({"items": rows}).encode()
    workspace.resolve_artifact = lambda **_: (
        SimpleNamespace(
            mime_type="application/json",
            byte_length=len(content),
            sha256=hashlib.sha256(content).hexdigest(),
        ),
        io.BytesIO(content),
    )
    repository = SimpleNamespace(
        get_categories=AsyncMock(return_value=CATEGORIES),
        import_source_snapshot=AsyncMock(
            return_value=[
                {
                    "id": "posted",
                    "account_id": "account",
                    "date": "2026-01-01",
                    "type": "expense",
                    "entry_kind": "expense",
                    "amount": "12.50",
                    "currency": "CNY",
                    "source_identities": [{"provider": "csv:bank", "external_id": "0"}],
                }
            ]
        ),
    )
    monkeypatch.setattr(tools, "LedgerTransactionRepository", lambda **_: repository)
    call.return_value = {
        "status": "classified",
        "row_count": 101,
        "suggestions": [
            {
                "rows": list(range(1, 102)),
                "category_id": "food",
                "tags": ["Daily Expenses"],
            }
        ],
        "unresolved": [],
        "reasons": [],
        "usage": {},
    }
    td = tools.make_transaction_batch_tool(workspace, None, store=store)
    result = await td.handler(
        {
            "items_artifact": {
                "workspace_id": "w",
                "execution_id": "e",
                "artifact_id": "a",
            },
            "limit": 101,
        },
        actor="actor",
        session_id="chat",
    )
    assert result["selected_rows"] == list(range(3, 104))
    assert result["excluded_rows"] == [1, 2]
    assert len(call.call_args.args[0]) == 101
    stored = store.fetch(
        session_id="chat", reference_id=result["classification_ref"], view="full"
    )["value"]
    selected = apply_classification(rows, stored)
    assert len(selected) == 101
    assert selected[0]["import_source"]["external_id"] == "1"
    assert selected[-1]["import_source"]["external_id"] == "101"
    assert all(row["category_id"] == "food" for row in selected)


async def test_interrupted_request_not_silently_recharged(handler_setup):
    workspace, store, call = handler_setup
    call.side_effect = RuntimeError("process interrupted")
    args = {
        "items_artifact": {"workspace_id": "w", "execution_id": "e", "artifact_id": "a"}
    }
    td = tools.make_transaction_batch_tool(workspace, None, store=store)
    with pytest.raises(RuntimeError):
        await td.handler(args, actor="actor", session_id="chat")
    result = await td.handler(args, actor="actor", session_id="chat")
    assert result["status"] == "interrupted"
    call.assert_awaited_once()


async def test_disabled_binding_does_not_pass_live_client(handler_setup, monkeypatch):
    workspace, store, call = handler_setup
    monkeypatch.setattr(
        tools,
        "resolve_binding",
        lambda _slot: SimpleNamespace(
            model="jev-1.13.0",
            provider="typesafe",
            enabled=False,
        ),
    )
    td = tools.make_transaction_batch_tool(workspace, None, store=store)
    await td.handler(
        {
            "items_artifact": {
                "workspace_id": "w",
                "execution_id": "e",
                "artifact_id": "a",
            }
        },
        actor="actor",
        session_id="chat",
    )
    assert call.call_args.kwargs["jev"] is None


async def test_scheduler_identity_is_used_without_explicit_actor_kwargs(handler_setup):
    workspace, store, call = handler_setup
    args = {
        "items_artifact": {"workspace_id": "w", "execution_id": "e", "artifact_id": "a"}
    }
    td = tools.make_transaction_batch_tool(workspace, None, store=store)
    token = set_active_tool_invocation_context(
        ToolInvocationContext(
            actor_id="trusted",
            user_id="trusted",
            session_id="chat",
            run_id="run",
            canonical_call_id="call",
            provider_call_id="provider",
            provider_turn=1,
            tool_ref=td.tool_ref,
            tool_snapshot_id=None,
            ledger_id="ledger",
        )
    )
    try:
        result = await td.handler(args, call_id="call")
        assert result["status"] == "classified"
        cached = await td.handler(args, actor="untrusted", session_id="other")
        assert cached["reused"]
        call.assert_awaited_once()
    finally:
        reset_active_tool_invocation_context(token)


def test_artifact_rejects_hash_mismatch():
    workspace = SimpleNamespace(
        resolve_artifact=lambda **_kw: (
            SimpleNamespace(mime_type="application/json", byte_length=12, sha256="bad"),
            io.BytesIO(b'{"items":[]}'),
        )
    )
    with pytest.raises(ValueError, match="changed"):
        tools.read_items(workspace, {}, "actor-scope")


async def test_draft_candidate_keeps_probability_without_arbitrary_acceptance_gate():
    jev = JevFixture(confidence=0.4)
    result = await classify_batch([item()], CATEGORIES, jev=jev, model="jev-1.13.0")
    assert result["suggestions"][0]["category_id"] == "food"
    assert result["unresolved"] == []
    assert result["judgments"]["r0:category_id"]["confidence"] == 0.4
    assert result["judgments"]["r0:category_id"]["probabilities"]


async def test_editing_one_semantic_row_reuses_unchanged_judgments_after_restart():
    rows = [item(description=f"Synthetic item {i}") for i in range(3)]
    cache = {}
    jev = JevFixture()
    await classify_batch(rows, CATEGORIES, jev=jev, model="jev-1.13.0", judgments=cache)
    restored = json.loads(json.dumps(cache))
    rows[1] = item(description="Synthetic item 1", notes="Confirmed service purpose")
    result = await classify_batch(
        rows, CATEGORIES, jev=jev, model="jev-1.13.0", judgments=restored
    )
    assert result["reused_judgments"] == 2
    assert len(jev.calls) == 2
    assert len(jev.calls[-1]["questions"]) == 2
    assert jev.calls[-1]["state"]["rows"]["r1"]["notes"] == "Confirmed service purpose"


async def test_unknown_fallback_is_not_replayed_when_artifact_changes_elsewhere():
    jev = JevFixture(lambda _key, _options: "unknown")
    fallback = SimpleNamespace(chat=AsyncMock(return_value='{"choices":{}}'))
    cache = {}
    rows = [item(description="One"), item(description="Two")]
    await classify_batch(
        rows,
        CATEGORIES,
        jev=jev,
        model="jev-1.13.0",
        judgments=cache,
        fallback=fallback,
        fallback_model="deepseek-flash",
    )
    fallback.chat.reset_mock()
    rows[1] = item(description="Two", category_id="food", tags=["Daily Expenses"])
    result = await classify_batch(
        rows,
        CATEGORIES,
        jev=jev,
        model="jev-1.13.0",
        judgments=cache,
        fallback=fallback,
        fallback_model="deepseek-flash",
    )
    fallback.chat.assert_not_awaited()
    assert len(jev.calls) == 1
    assert result["unresolved"][0]["reasons"]["category_id"] == "model_unknown"


async def test_fallback_after_failed_requests_still_covers_every_field():
    jev = SimpleNamespace(evaluate=AsyncMock(side_effect=TypeSafeError("timeout")))
    fallback = SimpleNamespace(chat=AsyncMock(return_value='{"choices":{}}'))
    result = await classify_batch(
        [item(description=f"Item {i}") for i in range(100)],
        CATEGORIES,
        jev=jev,
        model="jev-1.13.0",
        fallback=fallback,
        fallback_model="deepseek-flash",
    )
    assert fallback.chat.await_count > 0
    asked = [
        key
        for call in fallback.chat.call_args_list
        for key in json.loads(call.kwargs["messages"][1]["content"])["questions"]
    ]
    assert len(asked) == len(set(asked)) == 200
    assert "budget_limit" not in result["reasons"]
    assert "cost" not in result


async def test_category_notes_and_source_purpose_reach_the_same_judgment():
    jev = JevFixture()
    categories = [{**CATEGORIES[0], "notes": "Meals only; excludes groceries"}]
    await classify_batch(
        [item(notes="Original source purpose and occasion")],
        categories,
        jev=jev,
        model="jev-1.13.0",
    )
    call = jev.calls[0]
    assert (
        call["state"]["rows"]["r0"]["notes"] == "Original source purpose and occasion"
    )
    assert "excludes groceries" in call["questions"]["r0:category_id"].criteria["c0"]
    assert "category_options" not in call["state"]["rows"]["r0"]


def test_proposal_applies_bound_suggestions_without_rewriting_other_fields():
    from vestry.application.services.transaction_artifact import (
        apply_classification,
        transaction_items_hash,
    )

    rows = [item(tags=["Custom"], notes="Keep original evidence")]
    result = {
        "status": "classified",
        "input_sha256": transaction_items_hash(rows),
        "unresolved": [],
        "suggestions": [
            {"rows": [1], "category_id": "food", "tags": ["Custom", "Daily Expenses"]}
        ],
    }
    updated = apply_classification(rows, result)
    assert updated[0] == {
        **rows[0],
        "category_id": "food",
        "tags": ["Custom", "Daily Expenses"],
    }
    assert "category_id" not in rows[0]
    with pytest.raises(ValueError, match="different"):
        apply_classification([item(amount="999")], result)
    assert (
        apply_classification(
            rows,
            {
                **result,
                "status": "needs_review",
                "unresolved": [{"rows": [1], "fields": ["tags"]}],
            },
        )
        == updated
    )


async def test_user_answers_reuse_same_artifact_and_do_not_repay_resolved_rows(
    handler_setup, monkeypatch
):
    from vestry.application.services.transaction_artifact import apply_classification

    workspace, store, _call = handler_setup
    jev = JevFixture(
        lambda key, options: "unknown" if key.endswith(":tag") else next(iter(options))
    )
    jev.aclose = AsyncMock()
    monkeypatch.setattr(tools, "TypeSafeClient", lambda **_kw: jev)
    monkeypatch.setattr(tools, "classify_batch", classify_batch)
    td = tools.make_transaction_batch_tool(workspace, None, store=store)
    args = {
        "items_artifact": {"workspace_id": "w", "execution_id": "e", "artifact_id": "a"}
    }
    first = await td.handler(args, actor="actor", session_id="chat")
    assert first["unresolved"][0]["context"]["description"] == "Lunch"
    confirmed = {
        **args,
        "classification_ref": first["classification_ref"],
        "resolutions": [{"rows": list(range(1, 102)), "tags": ["Daily Expenses"]}],
    }
    second = await td.handler(confirmed, actor="actor", session_id="chat")
    assert second["status"] == "classified"
    assert len(jev.calls) == 1
    saved = store.fetch(
        session_id="chat", reference_id=second["classification_ref"], view="full"
    )["value"]
    rows = apply_classification(
        [
            item(import_source={"provider": "test", "external_id": str(i)})
            for i in range(101)
        ],
        saved,
    )
    assert rows[0]["category_id"] == "food"
    assert rows[0]["tags"] == ["Daily Expenses"]
    assert rows[0]["import_source"] == {"provider": "test", "external_id": "0"}
    assert (await td.handler(confirmed, actor="actor", session_id="chat"))["reused"]
    assert len(jev.calls) == 1


def test_resolutions_cannot_modify_source_fields_or_address_other_rows():
    from vestry.application.services.transaction_artifact import apply_resolutions

    rows = [item(tags=["Travel", "Daily Expenses"]), item(tags=["Work"])]
    updated = apply_resolutions(rows, [{"rows": [1, 2], "tags": ["Fixed Expenses"]}])
    assert updated[0]["tags"] == ["Travel", "Fixed Expenses"]
    assert updated[1]["tags"] == ["Work", "Fixed Expenses"]
    assert rows[0]["tags"] == ["Travel", "Daily Expenses"]
    with pytest.raises(ValueError, match="Only category_id and tags"):
        apply_resolutions([item()], [{"rows": [1], "amount": "0"}])
    with pytest.raises(ValueError, match="outside"):
        apply_resolutions([item()], [{"rows": [2], "tags": ["Daily Expenses"]}])
    with pytest.raises(ValueError, match="Duplicate"):
        apply_resolutions([item()], [{"rows": [1, 1], "category_id": "food"}])


async def test_parent_category_is_available_to_batch_classification():
    jev = JevFixture()
    categories = [{**CATEGORIES[0], "is_leaf": False}]
    result = await classify_batch([item()], categories, jev=jev, model="jev-1.13.0")
    assert result["suggestions"][0]["category_id"] == "food"
    assert result["unresolved"] == []
