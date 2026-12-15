"""Draft checks, authoring recovery and final publication agree on financial cells."""

import json
from unittest.mock import AsyncMock

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.run import AttributionRun
from vestry.attribution.verification import check_citation_draft
from vestry.runtime.loop.execution import (
    _compile_answer_for_delivery,
    _verify_compiled_answer,
)
from vestry.runtime.loop.source_evidence import TurnEvidenceReview
from vestry.runtime.loop_state import CitationRevision


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("header", "cell"),
    [
        ("金额 (HKD)", ""),
        ("占比", "说明文字"),
        ("笔数", "资料不足"),
        ("Balance", "—"),
        ("支出额", "待核对"),
    ],
)
async def test_missing_financial_cells_return_to_research_before_publication(
    header, cell
):
    run = AttributionRun.open(run_id="monthly-report", session_id="ledger")
    draft = f"| 分类 | {header} |\n| --- | --- |\n| 餐饮 | {cell} |"
    snapshot = run.freeze()
    check = check_citation_draft(draft, snapshot)
    assert check["status"] == "needs_revision"
    review = await TurnEvidenceReview(run, None, None, AsyncMock()).review(
        draft,
        {},
        allow_revision=True,
    )
    assert review.action == "select_result" and review.revision is None
    assert review.feedback == next(
        issue["detail"]
        for issue in check["issues"]
        if issue["code"] == "LEDGER_TABLE_REQUIRES_RESULT"
    )
    exhausted = await TurnEvidenceReview(run, None, None, AsyncMock()).review(
        draft,
        {},
        allow_revision=False,
    )
    assert exhausted.action == "finalize"
    answer = _compile_answer_for_delivery(
        draft=exhausted.markdown,
        snapshot=snapshot,
        visibility="user",
    )
    checked = _verify_compiled_answer(
        guardian_agent=GuardianAgent(),
        answer=answer,
        authoring_issues=(),
        run_id=run.run_id,
    )
    assert checked.record.status == "flagged"
    assert "LEDGER_TABLE_REQUIRES_RESULT" in {
        issue.code for issue in checked.record.issues
    }
    assert answer.document.plain_text.strip()
    assert all(block.type != "table" for block in answer.document.blocks)
    assert not answer.attribution.answer_spans


def test_explanatory_table_can_publish():
    snapshot = AttributionRun.open(run_id="notes", session_id="ledger").freeze()
    draft = "| 分类 | 备注 |\n| --- | --- |\n| 餐饮 | 包含外卖 |"
    answer = AnswerAttributor.compile(raw_markdown=draft, evidence=snapshot)
    assert not answer.attribution.issues


@pytest.mark.parametrize(
    "replacement",
    ["解释\n\n| 分类 | 金额 |", "[Result](result:v2)", "餐饮 | 请见下文"],
)
def test_citation_editor_cannot_insert_another_table_into_a_claim(replacement):
    draft = "分类汇总。 [Result](result:v1)\n\n待核对。其余内容。"
    start = draft.index("待核对")
    revision = CitationRevision(draft=draft, ranges=((start, start + 3),))
    assert revision.apply({"claim_1": replacement}) == draft
    assert revision.apply({"claim_1": "[12.00 HKD](value:v2)"}) == draft.replace(
        "待核对", "[12.00 HKD](value:v2)"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("currencies", "statement", "exception_index"),
    [
        (["HKD", "HKD", "HKD"], "都是港币。", None),
        (["HKD", "EUR", "HKD"], "只有 Meal 1 是欧元。", 1),
    ],
)
async def test_ledger_conclusion_cites_its_fields_without_materializing_amounts(
    currencies, statement, exception_index
):
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.attribution.anchors import citation_anchor

    native = NativeRuntime(engine(n=3, currencies=currencies)[0])
    receipt = await native.query(
        {"domain": "transaction", "columns": ["description", "currency", "amount"]}
    )
    rows = receipt.result["items"]["selected"]["rows"]
    refs = [row["currency"]["ref"] for row in rows]
    if exception_index is not None:
        refs.append(rows[exception_index]["description"]["ref"])
    answer = AnswerAttributor.compile(
        raw_markdown=statement + citation_anchor(tuple(refs)),
        evidence=native.run.freeze(),
    )

    assert answer.document.plain_text == statement
    assert [block.type for block in answer.document.blocks] == ["paragraph"]
    actual = {b.evidence_id for e in answer.attribution.edges for b in e.bindings}
    index = native.run.reference_index()
    assert actual == {index.evidence_for_reference(ref).evidence_id for ref in refs}
    assert GuardianAgent().validate(answer).is_valid


@pytest.mark.asyncio
async def test_evidence_catalog_supplements_only_cells_missing_from_replay():
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.orchestrator.tools.vql import native_vql_model_output
    from vestry.runtime.loop.evidence_catalog import project_evidence_catalog

    native = NativeRuntime(engine(n=3)[0])
    receipt = await native.query({"domain": "transaction", "columns": ["amount"]})
    preview = native_vql_model_output(receipt.preview(1))
    rows = receipt.result["items"]["selected"]["rows"]
    index = native.run.reference_index()
    selected = {
        index.evidence_for_reference(row["amount"]["ref"]).evidence_id for row in rows
    }
    history = [
        {"type": "function_call", "name": "vql_query", "call_id": "read"},
        {
            "type": "function_call_output",
            "call_id": "read",
            "output": json.dumps(preview),
        },
    ]
    snapshot = native.run.freeze()
    with_receipt = project_evidence_catalog(
        snapshot, evidence_ids=selected, provider_input=history
    )
    compacted = project_evidence_catalog(snapshot, evidence_ids=selected)
    assert with_receipt.evidence_ids == compacted.evidence_ids == selected
    token = rows[0]["amount"]["answer_token"]
    assert token in compacted.text and token not in with_receipt.text
    first = index.evidence_for_reference(rows[0]["amount"]["ref"])
    assert f"ref={rows[0]['amount']['ref']}; field={first.locator}" in with_receipt.text
    assert f"unit={first.quantity.canonical_unit}" in with_receipt.text
    for row in rows[1:]:
        assert row["amount"]["answer_token"] in with_receipt.text
    preview["items"]["selected"]["rows"][0]["amount"].pop("answer_token")
    history[1]["output"] = json.dumps(preview)
    incomplete = project_evidence_catalog(
        snapshot, evidence_ids=selected, provider_input=history
    )
    assert token in incomplete.text


@pytest.mark.asyncio
async def test_source_owned_cells_survive_selection_publication_and_format_followup():
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.attribution.anchors import result_anchor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.runtime.transcript_items import model_visible_answer_text
    from vestry.vql.coordinates import result_reference

    native = NativeRuntime(engine()[0])
    receipt = await native.query(
        {"domain": "transaction", "columns": ["description", "amount"]}
    )
    selected = receipt.result["items"]["selected"]
    rows = selected["rows"]
    snapshot = native.run.freeze()
    fields = ("description", "amount")

    def table(indices):
        return "| Description | Amount |\n| --- | --- |\n" + "\n".join(
            "| " + " | ".join(rows[i][col]["answer_token"] for col in fields) + " |"
            for i in indices
        )

    # Two spellings of precisely the same immutable selection publish only once.
    full = table(range(len(rows)))
    for draft in (
        full + "\n\n" + selected["answer_token"],
        selected["answer_token"] + "\n\n" + full,
    ):
        answer = _compile_answer_for_delivery(
            draft=draft, snapshot=snapshot, visibility="user"
        )
        assert [block.type for block in answer.document.blocks] == ["table"]
        assert model_visible_answer_text(
            answer.document, answer.attribution
        ) == result_anchor(result_reference(selected["result_id"]))
        assert GuardianAgent().validate(answer).is_valid

    # A format correction cannot widen, reorder or silently requery a projection.
    answer = _compile_answer_for_delivery(
        draft=table((2, 0)), snapshot=snapshot, visibility="user"
    )
    (block,) = answer.document.blocks
    assert [row[1].inlines[0].evidence_id for row in block.rows] == [
        native.run.reference_index()
        .evidence_for_reference(rows[i]["amount"]["ref"])
        .evidence_id
        for i in (2, 0)
    ]
    assert block.result_columns == fields
    assert check_citation_draft(table((2, 0)), snapshot)["status"] == "passed"
    history = model_visible_answer_text(answer.document, answer.attribution)
    later = AttributionRun.open(run_id="format", session_id=snapshot.session_id)
    later.import_snapshot(
        snapshot, evidence_ids=[e.evidence_id for e in answer.attribution.evidence]
    )
    rebuilt = _compile_answer_for_delivery(
        draft=history, snapshot=later.freeze(), visibility="user"
    )
    (restored,) = rebuilt.document.blocks
    assert restored.result_evidence_id == block.result_evidence_id
    assert restored.result_columns == block.result_columns
    assert rebuilt.document.plain_text == answer.document.plain_text
    assert (
        verify_answer_snapshot(
            rebuilt, interaction_id="format", source_snapshots=tuple(native.proofs)
        ).status
        == "passed"
    )

    # Genuine scalar proofs can still be paired with the wrong row. Preserve
    # the independent, valid result and expose the omission in verification.
    corrupt = table((0,)).replace(
        rows[0]["amount"]["answer_token"], rows[1]["amount"]["answer_token"]
    )
    draft = selected["answer_token"] + "\n\n" + corrupt
    checked = _verify_compiled_answer(
        guardian_agent=GuardianAgent(),
        answer=_compile_answer_for_delivery(
            draft=draft, snapshot=snapshot, visibility="user"
        ),
        authoring_issues=(),
        run_id=snapshot.run_id,
    )
    assert checked.record.status == "flagged"
    assert [b.type for b in checked.answer.document.blocks] == ["table", "paragraph"]
    assert (
        checked.answer.document.blocks[0].result_evidence_id == block.result_evidence_id
    )


@pytest.mark.asyncio
async def test_exhausted_table_review_completes_turn_with_verified_result():
    from tests.support.responses import assistant_message_events
    from tests.support.vql_publication import NativeRuntime
    from tests.test_model_tool_loop import _FakeResponsesClient
    from tests.test_vestry_loop_engine import _ProviderRegistry, _tool_pool
    from tests.vql.test_domain_protocol import engine
    from vestry.infrastructure.clients.responses_types import ResponseCompleted
    from vestry.runtime.loop.engine import VestryLoop
    from vestry.runtime.loop.execution import AnswerVerifier
    from vestry.runtime.loop.model_loop import (
        LoopProgressPolicy,
        ModelToolLoop,
        RuntimeTextDelta,
    )
    from vestry.runtime.loop.models import (
        AgentOutcome,
        TurnRequest,
        TurnStatus,
        VestryLoopServices,
    )

    native = NativeRuntime(engine()[0])
    receipt = await native.query(
        {"domain": "transaction", "columns": ["description", "amount"]}
    )
    source = receipt.result["items"]["selected"]["answer_token"]
    draft = f"{source}\n\n| 分类 | 占比 |\n| --- | --- |\n| 餐饮 | 说明文字 |"
    client = _FakeResponsesClient(
        [
            [
                *assistant_message_events(
                    draft, phase="final_answer", item_id=f"draft-{i}"
                ),
                ResponseCompleted(response_id=f"response-{i}", usage={}),
            ]
            for i in range(2)
        ]
    )

    async def agent(context):
        loop = ModelToolLoop(
            client=client,
            progress_policy=LoopProgressPolicy(max_citation_revisions=1),
            evidence_review=TurnEvidenceReview(
                native.run,
                "user",
                None,
                native.persist,
                start_checking=context.start_evidence_checking,
            ),
        )
        events = [
            event async for event in loop.run(model="test", input=context.request.query)
        ]
        (final,) = [event for event in events if isinstance(event, RuntimeTextDelta)]
        return AgentOutcome(
            draft_markdown=final.text,
            draft_visibility="user",
            attribution_snapshot=native.run.freeze(),
            final_response_identity={
                "response_id": "response-1",
                "item_id": "draft-1",
                "output_index": 0,
                "provider_turn": 1,
                "phase": "final_answer",
            },
        )

    turn = await VestryLoop(
        services=VestryLoopServices(
            tool_pool=_tool_pool,
            agent=agent,
            verification=AnswerVerifier(guardian_agent=GuardianAgent()),
        ),
        provider_registry=_ProviderRegistry(),
    ).invoke(
        TurnRequest(
            run_id=native.run.run_id,
            session_id=native.run.session_id,
            provider="glm",
            query="你格式全乱了",
        )
    )
    assert len(client.create_calls) == 2
    assert turn.status == TurnStatus.COMPLETED
    (event,) = [event for event in turn.events if event.event == "answer_document"]
    assert [b.type for b in event.document.blocks] == ["table", "paragraph"]
    assert "说明文字" not in event.document.plain_text


@pytest.mark.asyncio
async def test_equal_values_in_different_selections_cannot_substitute_for_coordinates():
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.attribution.anchors import value_anchor
    from vestry.vql.coordinates import field_reference

    native = NativeRuntime(engine()[0])
    args = {"domain": "transaction", "columns": ["description", "amount"]}
    full = (await native.query(args)).result["items"]["selected"]
    first = (await native.query({**args, "limit": 1})).result["items"]["selected"]
    assert full["result_id"] != first["result_id"]
    assert full["rows"][0]["amount"]["value"] == first["rows"][0]["amount"]["value"]
    left = value_anchor(field_reference(full["result_id"], 0, "description"))
    right = value_anchor(field_reference(first["result_id"], 0, "amount"))
    draft = f"| Item | Amount |\n| --- | --- |\n| {left} | {right} |"
    checked = _compile_answer_for_delivery(
        draft=draft, snapshot=native.run.freeze(), visibility="user"
    )
    assert [block.type for block in checked.document.blocks] == ["paragraph"]
    assert [issue.code for issue in checked.attribution.issues] == [
        "LEDGER_TABLE_REQUIRES_RESULT"
    ]


@pytest.fixture
async def forecast():
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine

    native = NativeRuntime(engine()[0])
    selected = await native.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "metrics": [
                {"name": "收入", "expression": "sum(tx.amount) * 150"},
                {"name": "支出", "expression": "sum(tx.amount) * 120"},
                {
                    "name": "差额",
                    "expression": "收入 - 支出",
                },
            ],
            "outputs": ["收入", "支出", "差额"],
            "publish": {"差额": "预计结余"},
        }
    )
    return native, selected.result["items"]


def publication_fields(native):
    receipt = native.publications[-1]
    return receipt.publication_fields(receipt.result["items"])


async def test_query_receipt_does_not_replace_a_later_explanation(forecast):
    native, items = forecast
    review = TurnEvidenceReview(native.run, None, None, native.persist)
    income, expense, net = (
        item["rows"][0]["value"]["answer_token"] for item in items.values()
    )
    assert items["差额"]["fact_token"] == review.selected_answer(
        publication_fields(native)
    )
    draft = f"收入为 {income}。支出为 {expense}。预计结余为 {net}。"
    for allow_revision in (True, False):
        last = await review.review(draft, {}, allow_revision=allow_revision)
        assert last.markdown == draft
        answer = _compile_answer_for_delivery(
            draft=last.markdown, snapshot=native.run.freeze(), visibility="user"
        )
        assert GuardianAgent().validate(answer).checked_mention_count == 3

    # Reading the previous turn's answers does not impose its question on a follow-up.
    later = AttributionRun.open(run_id="another-turn", session_id=native.run.session_id)
    snapshot = native.run.freeze()
    later.import_snapshot(
        snapshot, evidence_ids=tuple(e.evidence_id for e in snapshot.evidence)
    )
    request = "以前的预算采用了当时的汇率。"
    followup = await TurnEvidenceReview(later, None, None, native.persist).review(
        request,
        {},
        allow_revision=True,
        visible_evidence_ids=tuple(e.evidence_id for e in later.freeze().evidence),
    )
    assert (followup.action, followup.markdown) == ("finalize", request)


async def test_exploration_cannot_extend_a_published_projection(forecast):
    native, _ = forecast
    review = TurnEvidenceReview(native.run, None, None, native.persist)
    fields = publication_fields(native)
    original = review.selected_answer(fields)
    metrics = [
        {"name": "income", "expression": "sum(tx.amount) * 150"},
        {"name": "outlay", "expression": "sum(tx.amount) * 120"},
    ]
    queries = [{"name": "tx", "domain": "transaction"}]
    await native.query(
        {"queries": queries, "metrics": metrics, "outputs": ["income", "outlay"]}
    )
    assert not publication_fields(native)
    assert review.selected_answer(fields) == original
    await native.query(
        {
            "queries": queries,
            "metrics": metrics,
            "publish": {"income": "预计收入", "outlay": "预计支出"},
        }
    )
    answer = _compile_answer_for_delivery(
        draft=review.selected_answer(publication_fields(native)),
        snapshot=native.run.freeze(),
        visibility="user",
    )
    assert answer.document.plain_text.splitlines() == [
        "预计收入: 1,500.00 HKD",
        "",
        "预计支出: 1,200.00 HKD",
    ]
    assert GuardianAgent().validate(answer).checked_mention_count == 2


async def test_review_keeps_unverified_claim_local_after_numeric_query(forecast):
    native, items = forecast
    review = TurnEvidenceReview(native.run, None, None, native.persist)
    net = items["差额"]["rows"][0]["value"]["answer_token"]
    draft = f"预计结余为 {net}。\n\n另有 9,999.00 HKD。"
    revised = await review.review(draft, {}, allow_revision=True)
    assert revised.action == "revise"
    assert revised.revision.claims == {"claim_1": "另有 9,999.00 HKD。"}
    assert revised.revision.apply({"claim_1": ""}).strip() == f"预计结余为 {net}。"


async def test_history_keeps_authored_provider_text_after_prior_query(
    forecast,
):
    from tests.test_model_tool_loop import _FakeResponsesClient
    from vestry.infrastructure.clients.responses_types import (
        ResponseAssistantMessageDone,
        ResponseCompleted,
    )
    from vestry.runtime.loop.model_loop import (
        LoopProgressPolicy,
        ModelToolLoop,
        RuntimeCompleted,
    )
    from vestry.runtime.transcript_items import model_visible_answer_text

    native, _ = forecast
    draft = "结余为正。"
    raw = {
        "type": "message",
        "id": "answer",
        "role": "assistant",
        "phase": "final_answer",
        "status": "completed",
        "content": [{"type": "output_text", "text": draft, "annotations": []}],
    }
    client = _FakeResponsesClient(
        [
            [
                ResponseAssistantMessageDone("answer", "final_answer", draft, 0),
                ResponseCompleted(response_id="r", usage={}, provider_output=(raw,)),
            ]
        ]
    )
    review = TurnEvidenceReview(native.run, None, None, native.persist)
    loop = ModelToolLoop(
        client=client,
        evidence_review=review,
        progress_policy=LoopProgressPolicy(max_citation_revisions=0),
    )
    events = [
        e
        async for e in loop.run(
            model="test", input="本月预计结余", metadata={"provider": "deepseek"}
        )
    ]
    terminal = next(e for e in events if isinstance(e, RuntimeCompleted))
    assert terminal.final_response_identity["provider_item"] == raw
    assert terminal.final_response_identity["item_id"] == "answer"
    answer = _compile_answer_for_delivery(
        draft=review.selected_answer(publication_fields(native)),
        snapshot=native.run.freeze(),
        visibility="user",
    )
    replay = model_visible_answer_text(answer.document, answer.attribution)
    restored = _compile_answer_for_delivery(
        draft=replay, snapshot=native.run.freeze(), visibility="user"
    )
    assert restored.document.plain_text == answer.document.plain_text
    assert GuardianAgent().validate(restored).checked_mention_count == 1


async def test_zero_and_empty_recalculations_supersede_an_old_estimate(forecast):
    native, _ = forecast
    await native.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "metrics": [
                {
                    "name": "net",
                    "expression": "sum(tx.amount) - sum(tx.amount)",
                },
            ],
            "publish": {"net": "预计结余"},
        }
    )
    review = TurnEvidenceReview(native.run, None, None, native.persist)
    answer = _compile_answer_for_delivery(
        draft=review.selected_answer(publication_fields(native)),
        snapshot=native.run.freeze(),
        visibility="user",
    )
    assert answer.document.plain_text == "预计结余: 0.00 HKD"

    await native.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "absent",
                    "source": "tx",
                    "where": [
                        {"field": "description", "op": "eq", "value": "missing-row"}
                    ],
                }
            ],
            "metrics": [
                {
                    "name": "net",
                    "expression": "absent.amount",
                },
            ],
            "publish": {"net": "预计结余"},
        }
    )
    assert publication_fields(native) == ()


async def test_scalar_comparison_keeps_source_fields_in_history(forecast):
    from vestry.runtime.transcript_items import model_visible_answer_text

    native, items = forecast
    cells = [item["rows"][0]["value"]["answer_token"] for item in items.values()]
    draft = "| A | B | C |\n| --- | --- | --- |\n| " + " | ".join(cells) + " |"
    for _ in range(2):
        result = _compile_answer_for_delivery(
            draft=draft, snapshot=native.run.freeze(), visibility="user"
        )
        report = GuardianAgent().validate(result)
        assert report.is_valid and report.checked_mention_count == 3
        assert result.document.plain_text.splitlines() == [
            "收入",
            "支出",
            "预计结余",
            "1,500.00 HKD",
            "1,200.00 HKD",
            "300.00 HKD",
        ]
        draft = model_visible_answer_text(result.document, result.attribution)
        assert draft.count("vql://results/") == 3


async def test_numeric_binding_edit_preserves_the_claim_on_resume(forecast):
    native, items = forecast
    token = items["差额"]["rows"][0]["value"]["answer_token"]
    # When a follow-up requests an explanation, earlier evidence supports its
    # narrative without selecting the previous question's scalar-only format.
    reviewer = TurnEvidenceReview(native.run, None, None, native.persist)
    reviewer.request_evidence_offset = native.run.evidence_count
    original = f"预计结余为 {token}。\n\n收入为 1,500.00 HKD。"
    review = await reviewer.review(original, {}, allow_revision=True)
    candidates = json.loads(review.feedback)["evidence"]
    assert any("answer_token" in cell for cell in candidates)
    assert all(
        "table_token" not in cell and not cell["field"].endswith(".result_id")
        for cell in candidates
    )
    scope = CitationRevision.model_validate_json(review.revision.model_dump_json())
    assert tuple(scope.bindings) == ("claim_1",)
    for bad in ("", "收入为正。", f"预计支出为 {token}。"):
        assert scope.apply({"claim_1": bad}) == original
    bound = items["收入"]["rows"][0]["value"]["answer_token"]
    reference = items["收入"]["rows"][0]["value"]["ref"]
    assert scope.response_format()["format"]["schema"]["properties"]["claim_1"][
        "enum"
    ] == [reference, ""]
    fixed = scope.apply({"claim_1": reference})
    assert (
        bound in fixed
        and check_citation_draft(fixed, native.run.freeze())["status"] == "passed"
    )

    for unsupported in ("收入为 1,500.00 USD。", "运费为 1,500.00 HKD。"):
        other = await reviewer.review(
            f"预计结余为 {token}。\n\n{unsupported}", {}, allow_revision=True
        )
        assert not other.revision.bindings


@pytest.mark.parametrize(
    ("turns", "empty_limit", "error"),
    [(4, 1, "no complete action or answer"), (1, 3, "provider turn budget")],
)
async def test_stalled_provider_cannot_publish_an_unrelated_query(
    forecast, turns, empty_limit, error
):
    from tests.test_model_tool_loop import _FakeResponsesClient
    from vestry.infrastructure.clients.responses_types import ResponseCompleted
    from vestry.runtime.loop.model_loop import (
        LoopProgressPolicy,
        ModelToolLoop,
        RuntimeTextDelta,
    )

    native, _ = forecast
    review = TurnEvidenceReview(native.run, None, None, native.persist)

    async def finish():
        loop = ModelToolLoop(
            client=_FakeResponsesClient(
                [[ResponseCompleted(response_id="empty", usage={})]]
            ),
            evidence_review=review,
            progress_policy=LoopProgressPolicy(
                max_provider_turns=turns, max_empty_responses=empty_limit
            ),
        )
        return [
            event
            async for event in loop.run(model="test", input="本月预计结余")
            if isinstance(event, RuntimeTextDelta)
        ]

    with pytest.raises(RuntimeError, match=error):
        await finish()
    fields = publication_fields(native)
    review.request_evidence_offset = native.run.evidence_count
    assert not review.selected_answer(fields)
    with pytest.raises(RuntimeError, match=error):
        await finish()


@pytest.mark.parametrize(
    "mode",
    ["numbers", "explain", "write", "mixed", "automation", "blocked", "indirect"],
)
async def test_only_exclusive_native_publication_can_close_a_committed_turn(mode):
    from tests.support.vql_publication import NativeRuntime
    from tests.test_model_tool_loop import (
        ResponseCompleted,
        ResponseToolCall,
        _FakeResponsesClient,
        _runtime_tool_handler,
        _tool_snapshot,
        assistant_message_events,
    )
    from tests.vql.test_domain_protocol import engine
    from vestry.orchestrator.tool_pool import ToolPoolRequest
    from vestry.orchestrator.tools.vql import make_vql_read_tools
    from vestry.runtime.loop.model_loop import ModelToolLoop, RuntimeTextDelta
    from vestry.runtime.loop_state import ResponsesLoopState

    native = NativeRuntime(engine()[0])
    tool, _ = make_vql_read_tools(native.engine, None)
    review = TurnEvidenceReview(native.run, None, None, native.persist)
    program = {
        "queries": [{"name": "tx", "domain": "transaction"}],
        "metrics": [{"name": "net", "expression": "sum(tx.amount) - sum(tx.amount)"}],
        "publish": {"net": "预计结余"},
    }

    @_runtime_tool_handler
    async def query(args):
        prepared = tool.runtime.prepare_arguments(args, native.context)
        return await tool.handler(prepared.handler_arguments)

    @_runtime_tool_handler
    async def lookup(_):
        return {"status": "ok"}

    writes = []

    @_runtime_tool_handler
    async def write(args):
        writes.append(args)
        return {"committed": True}

    name = "lookup_via_sdk" if mode == "indirect" else "vql_query"
    mixed_requests = {
        "explain": "预计结余并解释为什么。给我计算过程",
        "write": "先算预计结余再帮我记一笔早餐",
    }
    arguments = {"program": program}
    if mode not in mixed_requests:
        arguments["final_answer"] = True
    calls = [
        ResponseToolCall(
            call_id="query", tool_name=name, arguments=json.dumps(arguments)
        )
    ]
    if mode == "mixed":
        calls.append(
            ResponseToolCall(call_id="other", tool_name="lookup", arguments="{}")
        )
    responses = [[*calls, ResponseCompleted(response_id="tools", usage={})]]
    if mode == "write":
        responses.append(
            [
                ResponseToolCall(call_id="save", tool_name="vql_write", arguments="{}"),
                ResponseCompleted(response_id="saved", usage={}),
            ]
        )
    responses.append(
        [
            *assistant_message_events(
                "补充解释。", phase="final_answer", item_id="explanation"
            ),
            ResponseCompleted(response_id="answer", usage={}),
        ]
    )
    client = _FakeResponsesClient(responses)
    checkpoints = []

    async def compact(state):
        checkpoints.append(state)
        return None

    request = (
        ToolPoolRequest(mode="automation", enabled_tool_names=frozenset({name}))
        if mode == "automation"
        else ToolPoolRequest()
    )
    loop = ModelToolLoop(
        client=client,
        evidence_review=review,
        tool_registry=_tool_snapshot(
            {name: query, "lookup": lookup, "vql_write": write}, request=request
        ),
    )
    committed = []

    async def checkpoint(state):
        committed.append(
            ResponsesLoopState.model_validate_json(state.loop_state.model_dump_json())
        )

    async def finish():
        return [
            event.text
            async for event in loop.run(
                model="test",
                input=mixed_requests.get(mode, "预计结余"),
                frontier_checkpoint_sink=checkpoint,
                frontier_compactor=compact,
                block_final_until_planning_complete=mode == "blocked",
                planning_gate_binding=lambda: (
                    object() if len(client.create_calls) > 1 else None
                ),
            )
            if isinstance(event, RuntimeTextDelta)
        ]

    output = "".join(await finish())
    if mode == "numbers":
        assert not checkpoints and len(client.create_calls) == 1
        assert committed[-1].published_fields
        assert output == review.selected_answer(committed[-1].published_fields)
        answer = _compile_answer_for_delivery(
            draft=output, snapshot=native.run.freeze(), visibility="user"
        )
        assert answer.document.plain_text == "预计结余: 0.00 HKD"
        assert GuardianAgent().validate(answer).is_valid
    else:
        assert len(client.create_calls) == (3 if mode == "write" else 2)
        assert writes == ([{}] if mode == "write" else [])
        assert "补充解释" in output
        assert not committed[0].published_fields


@pytest.mark.parametrize("kind", ["missing", "null", "zero"])
async def test_missing_and_null_do_not_publish_a_partial_vector(kind):
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_null_values import nullable_engine

    native = NativeRuntime(nullable_engine())
    publication = await native.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "zero",
                    "source": "tx",
                    "where": [{"field": "transaction_id", "op": "eq", "value": "zero"}],
                },
                {
                    "name": "one",
                    "source": "tx",
                    "where": [{"field": "transaction_id", "op": "eq", "value": kind}],
                },
            ],
            "metrics": [
                {"name": "known", "expression": "zero.amount"},
                {"name": "total", "expression": "one.amount"},
            ],
            "publish": {"known": "固定金额", "total": "实际金额"},
        }
    )
    assert bool(publication_fields(native)) == (kind == "zero")
    assert ("fact_token" in publication.result["items"]["total"]) == (kind == "zero")
    assert publication.result["items"]["total"]["rows"][0]["value"]["datatype"] == (
        "decimal" if kind == "zero" else kind
    )


@pytest.mark.parametrize(
    "status",
    [{"availability": "partial"}, {"availability": "unavailable"}, {"has_more": True}],
)
async def test_incomplete_aggregate_keeps_data_without_publishing_total(status):
    from dataclasses import replace

    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.vql.catalog import Catalog
    from vestry.vql.coordinates import field_reference

    service = engine(n=1)[0]
    read = service.catalog.resolve("transaction")

    async def partial(args):
        return {**(await read.execute(args)), **status}

    service.catalog = Catalog([replace(read, execute=partial)])
    native = NativeRuntime(service)
    publication = await native.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "metrics": [{"name": "total", "expression": "sum(tx.amount)"}],
            "publish": {"total": "月度总支出"},
        }
    )
    total = publication.result["items"]["total"]
    assert total["rows"][0]["value"]["datatype"] == "decimal"
    assert not publication_fields(native) and "fact_token" not in total
    review = TurnEvidenceReview(native.run, None, None, native.persist)
    assert not review.selected_answer(
        (field_reference(total["result_id"], 0, "value"),)
    )


async def test_equal_amounts_cannot_swap_a_binding_during_revision():
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine

    native = NativeRuntime(engine()[0])
    result = await native.query(
        {
            "metrics": [
                {"name": label, "expression": "quantity(1500, 'HKD')"}
                for label in ("收入", "支出")
            ]
        }
    )
    review = TurnEvidenceReview(native.run, None, None, native.persist)
    income, expense = (
        result.result["items"][label]["rows"][0]["value"] for label in ("收入", "支出")
    )
    draft = "收入为 1,500.00 HKD。"
    revision = (await review.review(draft, {}, allow_revision=True)).revision
    restored = CitationRevision.model_validate_json(revision.model_dump_json())
    for bad in (expense["ref"], "收入为 " + expense["answer_token"] + "。", ""):
        assert restored.apply({"claim_1": bad}) == draft
    assert (
        restored.apply({"claim_1": income["ref"]})
        == "收入为 " + income["answer_token"] + "。"
    )
    for other in ("净收入为 1,500.00 HKD。", "支出为 1,500.00 USD。"):
        assert not (
            await review.review(other, {}, allow_revision=True)
        ).revision.bindings
