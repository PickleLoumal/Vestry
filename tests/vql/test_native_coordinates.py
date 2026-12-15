"""One public value shape, tested across code, context, answer and durable proof."""

import asyncio
import json
from copy import deepcopy
from dataclasses import replace

import pytest

from tests.support.vql_projection import runtime_datasets
from tests.vql.test_domain_protocol import engine, materialize
from tests.vql.test_null_values import nullable_engine
from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
from vestry.attribution.anchors import result_anchor, value_anchor
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.references import (
    ModelEvidenceReferenceIndex,
    model_references_in,
    rebind_model_references,
)
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.query_session import QuerySession, query_session_scope
from vestry.runtime.chat_run_events import ChatRunEventRecord
from vestry.runtime.loop.context_assembly import CanonicalChatTranscriptStore
from vestry.runtime.loop.execution import _compile_answer_for_delivery
from vestry.runtime.transcript_items import (
    model_visible_answer_text,
    response_item_from_function_call,
    response_item_from_function_call_output,
    response_item_from_message,
)
from vestry.vql.catalog import Catalog
from vestry.vql.coordinates import field_reference, result_reference
from vestry.vql.sdk.ledger_client import RuntimeMissingCell, query


@pytest.mark.asyncio
@pytest.mark.parametrize("nullable", [False, True])
async def test_public_fields_keep_original_source_paths_without_alias_entries(nullable):
    service = nullable_engine() if nullable else engine()[0]
    read = service.catalog.resolve("transaction")
    paths = {"reported_amount": "amount"}
    if nullable:
        paths["plan_end"] = "plan.end"
    service.catalog = Catalog(
        [
            replace(
                read,
                columns={name: read.columns[path] for name, path in paths.items()},
                column_paths=paths,
                default_columns=tuple(paths),
            )
        ]
    )
    bundle = await service.execute(
        {"queries": [{"name": "records", "domain": "transaction"}]}
    )
    table = runtime_datasets(bundle)["records"]
    assert set(table["columns"]) == set(paths)
    assert all("amount" not in row and "plan.end" not in row for row in table["rows"])
    if nullable:
        assert table["rows"][0]["reported_amount"]["value"] is None
        assert table["rows"][0]["plan_end"]["value"] is None
        assert table["rows"][1]["reported_amount"]["value"] == "0"
    snapshot, _ = materialize(bundle)
    answer = AnswerAttributor.compile(
        raw_markdown=f"[Result](result:{table['ref']})", evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        run_id="vql-test",
        session_id="vql-session",
        user_id="u",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=bundle,
    )
    assert (
        verify_answer_snapshot(
            answer, interaction_id="vql-test", source_snapshots=(proof,)
        ).status
        == "passed"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("template", "expected_tables"),
    [
        ("Caption\n{marker}\nFollowing text", 1),
        ("- Caption\n  {marker}\n  Following text", 1),
        ("> Caption\n> {marker}\n> Following text", 1),
        ("See {marker} for details.", 1),
        ("```text\n{marker}\n```", 0),
        ("    {marker}", 0),
    ],
)
@pytest.mark.parametrize("label", ["Result", "cashflow"])
async def test_native_result_link_uses_markdown_block_ownership(
    template, expected_tables, label
):
    payload = await engine()[0].execute(
        {"queries": [{"name": "records", "domain": "transaction"}]}
    )
    snapshot, model = materialize(payload)
    marker = result_anchor(model["items"]["records"]["ref"]).replace(
        "[Result]", f"[{label}]"
    )
    answer = AnswerAttributor.compile(
        raw_markdown=template.format(marker=marker), evidence=snapshot
    )

    def tables(node):
        if isinstance(node, dict):
            return int(node.get("type") == "table") + sum(
                tables(v) for v in node.values()
            )
        if isinstance(node, list):
            return sum(tables(v) for v in node)
        return 0

    assert tables(answer.document.model_dump(mode="json")) == expected_tables
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        run_id="vql-test",
        session_id="vql-session",
        user_id="u",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=payload,
    )
    if template.startswith("See"):
        assert not answer.attribution.issues
    assert verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    ).status == ("passed" if expected_tables else "not_applicable")


@pytest.mark.asyncio
@pytest.mark.parametrize("nullable", [False, True])
async def test_bound_cells_and_native_field_reference_end_to_end(monkeypatch, nullable):
    service = nullable_engine() if nullable else engine()[0]
    from tests.support.vql_publication import NativeRuntime

    native = NativeRuntime(service)
    bridge = LedgerExecutionBridge(domain_query=native.query)
    path = await bridge.start()
    monkeypatch.setenv("VESTRY_LEDGER_SOCKET", path)
    program = {
        "queries": [{"name": "records", "domain": "transaction"}],
        "outputs": ["records"],
    }
    try:
        runtime = await asyncio.to_thread(query, program)
        coded = runtime["items"]["records"]
    finally:
        await bridge.close()
    bundle = native.proofs[0].canonical_payload
    original = deepcopy(bundle)
    snapshot = native.run.freeze()
    visible = next(iter(bridge.results[0]["result"]["items"].values()))
    assert coded["result_id"] == visible["result_id"]
    assert coded["ref"] == visible["ref"]
    assert coded["row_count"].ref == visible["row_count"]["ref"]
    references = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    result_identity = references.evidence_for_reference(coded["ref"])
    count = references.evidence_for_reference(
        result_reference(coded["result_id"]) + "#/row_count"
    )
    assert result_identity.literal.datatype == "identifier"
    assert result_identity.literal.lexical_value == coded["result_id"]
    assert result_identity.quantity is None
    assert count.quantity.decimal_value == coded["row_count"].value
    assert count.evidence_id != result_identity.evidence_id
    if nullable:
        # A heterogeneous column retains the numeric cell's unit instead of
        # assigning that currency to the null and missing source values.
        assert coded["cell_evidence"][1]["amount"]["currency"] == "HKD"
    for ordinal, raw in enumerate(coded["rows"]):
        for field, cell in raw.items():
            if cell.datatype == "missing":
                assert cell.ref is None
                assert (
                    references.evidence_for_reference(
                        field_reference(coded["result_id"], ordinal, field)
                    )
                    is None
                )
                continue
            assert references.evidence_for_reference(
                cell.ref
            ) == references.evidence_for_reference(
                field_reference(coded["result_id"], ordinal, field)
            )
            assert references.evidence_for_reference(cell.ref) is not None, (
                ordinal,
                field,
            )
    if nullable:
        assert coded["rows"][0]["amount"].value is None
        assert coded["rows"][1]["amount"].value == 0
        assert coded["rows"][2]["amount"] == RuntimeMissingCell()
        assert coded["rows"][3]["note"].value == "null"

    # Returned field and table handles are usable before the outer tool ends.
    field = "note" if nullable else "amount"
    row = 3 if nullable else 0
    coordinate = coded["rows"][row][field].ref
    root = coded["ref"]
    draft = (
        value_anchor(coordinate)
        + "\n\n"
        + result_anchor(root)
        + "\n\n"
        + " ".join(
            value_anchor(raw[field].ref)
            for ordinal, raw in enumerate(coded["rows"])
            for field in raw
            if raw[field].ref is not None
        )
    )
    restored = AttributionRunSnapshot.model_validate_json(snapshot.model_dump_json())
    answer = AnswerAttributor.compile(raw_markdown=draft, evidence=restored)
    expected = ModelEvidenceReferenceIndex.from_snapshot(
        restored
    ).evidence_for_reference(coordinate)
    inline = answer.document.blocks[0].inlines[0]
    if nullable:
        assert inline.type == "text" and inline.text == expected.display_value
        assert expected.evidence_id in {
            binding.evidence_id
            for edge in answer.attribution.edges
            for binding in edge.bindings
        }
    else:
        assert inline.evidence_id == expected.evidence_id
    assert expected.display_value in answer.document.plain_text
    proof = native.proofs[0]
    replay = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=(proof,)
    )
    assert replay.status == "passed"
    assert bundle == original


def test_native_coordinates_are_escaped_and_historical_refs_rebind_by_identity():
    ref = field_reference("a" * 32, 2, "a/b~收支")
    assert ref.endswith("#/rows/2/a~1b~0%E6%94%B6%E6%94%AF")
    value = {
        "content": [
            {"type": "value", "ref": ref},
            {"type": "cite", "refs": [ref, "v2"]},
        ]
    }
    assert model_references_in(value) == {ref, "v2"}
    rebound = rebind_model_references(value, {ref: "v7", "v2": "v9"})
    assert rebound["content"][0]["ref"] == ref
    assert rebound["content"][1]["refs"] == [ref, "v9"]


@pytest.mark.asyncio
async def test_native_result_address_survives_next_turn_with_reordered_evidence():
    bundle = await engine()[0].execute(
        {
            "queries": [{"name": "records", "domain": "transaction"}],
            "outputs": ["records"],
        }
    )
    origin, output = materialize(bundle)
    root = output["items"]["records"]["ref"]
    coordinate = root + "#/rows/0/account_id"
    draft = value_anchor(coordinate)
    answer = _compile_answer_for_delivery(
        draft=draft, snapshot=origin, visibility="user"
    )
    records = []

    def append(kind, event):
        records.append(
            ChatRunEventRecord(
                global_seq=len(records) + 1,
                seq=len(records),
                run_id=origin.run_id,
                session_id=origin.session_id,
                user_id="u",
                item_kind=kind,
                event=event,
            )
        )

    for item in (
        response_item_from_message(
            role="user", content="Show transactions", run_id=origin.run_id
        ),
        response_item_from_function_call(
            call_id="query",
            wire_tool_name="vql",
            effective_tool_name="vql",
            tool_ref="vql@1",
            arguments="{}",
            run_id=origin.run_id,
        ),
        response_item_from_function_call_output(
            call_id="query", output=json.dumps(output), run_id=origin.run_id
        ),
        response_item_from_message(
            role="assistant",
            content=model_visible_answer_text(answer.document, answer.attribution),
            phase="final_answer",
            run_id=origin.run_id,
        ),
    ):
        append("response_item", item.model_dump(mode="json"))
    append(
        "attribution_frontier",
        {
            "type": "attribution_frontier",
            "run_id": origin.run_id,
            "snapshot": origin.model_dump(mode="json"),
        },
    )
    append(
        "emitted_event",
        {
            "event": "run_completed",
            "output": {
                "document": answer.document.model_dump(mode="json"),
                "attribution": answer.attribution.model_dump(mode="json"),
            },
        },
    )
    target = AttributionRun.open(run_id="followup", session_id=origin.session_id)
    for item in reversed(origin.evidence):
        target.import_snapshot(origin, evidence_ids=(item.evidence_id,))
    restored = AttributionRunSnapshot.model_validate_json(
        target.freeze().model_dump_json()
    )
    history = CanonicalChatTranscriptStore(
        records=tuple(records)
    ).history_messages_for_attribution(restored)
    historical = json.loads(
        next(
            item["output"]
            for item in history
            if item.get("type") == "function_call_output"
        )
    )
    retained = historical["items"]["records"]["ref"]
    assert retained == root
    current = ModelEvidenceReferenceIndex.from_snapshot(restored)
    previous = ModelEvidenceReferenceIndex.from_snapshot(origin)
    assert (
        current.evidence_for_reference(retained + "#/rows/0/account_id").evidence_id
        == previous.evidence_for_reference(coordinate).evidence_id
    )
    compiled = _compile_answer_for_delivery(
        draft=draft, snapshot=restored, visibility="user"
    )
    assert compiled.document.plain_text == answer.document.plain_text


@pytest.mark.asyncio
async def test_two_thousand_field_addresses_resolve_without_expanding_an_alias_table():
    bundle = await engine(n=2000)[0].execute(
        {"queries": [{"name": "rows", "domain": "transaction"}]}
    )
    snapshot, model = materialize(bundle)
    index = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    size = len(index.evidence_by_reference)
    result_id = model["items"]["rows"]["result_id"]
    assert size == len(snapshot.handles) + 1
    for ordinal in range(2000):
        for field in bundle["items"]["rows"]["rows"][ordinal]["cells"]:
            ref = field_reference(result_id, ordinal, field)
            assert ref not in index.evidence_by_reference
            item = index.evidence_for_reference(ref)
            assert item is not None, (ordinal, field)
            if field == "amount":
                assert item.quantity.decimal_value == ordinal + 1
    assert len(index.evidence_by_reference) == size
    root = result_reference(result_id)
    assert model["items"]["rows"]["ref"] == root
    count = index.evidence_for_reference(root + "#/row_count")
    assert count.quantity.decimal_value == 2000
    # Scalar run ordinals are not a second dataset-address namespace.
    ordinal_ref = index.reference_for_evidence_id(count.evidence_id)
    assert index.evidence_for_reference(ordinal_ref + "#/rows/0/amount") is None
    for fragment in (
        "#/rows/-1/amount",
        "#/rows/01/amount",
        "#/rows/2000/amount",
        "#/rows/0/missing",
    ):
        assert index.evidence_for_reference(root + fragment) is None


@pytest.mark.asyncio
async def test_repeated_capture_reuses_all_field_evidence_before_materialization(
    monkeypatch,
):
    import vestry.orchestrator.tool_evidence_runtime as runtime

    original = runtime.observations_to_evidence
    converted = []

    def measured(values, **kwargs):
        converted.extend(values)
        return original(values, **kwargs)

    monkeypatch.setattr(runtime, "observations_to_evidence", measured)
    service, reads = engine()
    run = AttributionRun.open(run_id="vql-test", session_id="vql-session")
    snapshots = []
    models = []
    with query_session_scope(QuerySession(), "ledger"):
        for ordinal in range(3):
            bundle = await service.execute(
                {"queries": [{"name": "records", "domain": "transaction"}]}
            )
            snapshot, model = materialize(bundle, run=run, call_id=f"call-{ordinal}")
            snapshots.append(snapshot)
            models.append(model)
    assert len(reads) == 1
    # Both fields and their immutable result manifest are captured once.
    assert len(converted) == 4 * 5 + 2  # Fields, result identity and row count.
    assert len(snapshots[-1].evidence) == 4 * 5 + 2
    assert snapshots[-1] == snapshots[0]
    field_ids = []
    for snapshot, model in zip(snapshots, models, strict=True):
        index = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
        root = model["items"]["records"]["ref"]
        field_ids.append(
            index.evidence_for_reference(root + "#/rows/0/account_id").evidence_id
        )
    assert len(set(field_ids)) == 1


@pytest.mark.asyncio
async def test_replaying_same_native_result_keeps_original_graph_and_ordinals():
    bundle = await engine()[0].execute(
        {"queries": [{"name": "records", "domain": "transaction"}]}
    )
    run = AttributionRun.open(run_id="vql-test", session_id="vql-session")
    before, output = materialize(bundle, run=run)
    after, repeated = materialize(bundle, run=run)
    assert after == before
    assert repeated == output


@pytest.mark.asyncio
async def test_native_table_inline_placement_and_followup_keep_one_result_identity():
    bundle = await engine()[0].execute(
        {"queries": [{"name": "records", "domain": "transaction"}]}
    )
    snapshot, model = materialize(bundle)
    ref = model["items"]["records"]["ref"]
    token = result_anchor(model["items"]["records"]["ref"])
    answer = AnswerAttributor.compile(
        raw_markdown=f"**Records**\n\n{token}\n\nEnd of records.", evidence=snapshot
    )
    assert [b.type for b in answer.document.blocks] == [
        "paragraph",
        "table",
        "paragraph",
    ]
    assert len(answer.document.blocks[1].rows) == len(
        bundle["items"]["records"]["rows"]
    )
    replay = model_visible_answer_text(
        answer.document,
        answer.attribution,
        evidence_references=ModelEvidenceReferenceIndex.from_snapshot(
            snapshot
        ).reference_by_evidence_id,
    )
    assert f"[Result](result:{ref})" in replay
    assert "[Result](result:v1)" not in replay
    restored = AnswerAttributor.compile(raw_markdown=replay, evidence=snapshot)
    assert restored.document.plain_text.split() == answer.document.plain_text.split()
    assert not any(
        i.code == "UNKNOWN_EVIDENCE_ALIAS" for i in restored.attribution.issues
    )


@pytest.mark.asyncio
async def test_result_expands_once_in_paragraphs_and_cannot_bind_table_cells():
    bundle = await engine()[0].execute(
        {"queries": [{"name": "records", "domain": "transaction"}]}
    )
    snapshot, model = materialize(bundle)
    token = result_anchor(model["items"]["records"]["ref"])
    answer = AnswerAttributor.compile(
        raw_markdown=(
            f"{token}\n\nRecorded expenses {token}.\n\n"
            f"The same source {token}.\n\n| Source |\n| --- |\n| Records {token} |"
        ),
        evidence=snapshot,
    )
    tables = [b for b in answer.document.blocks if b.type == "table"]
    assert len(tables) == 2
    assert len(tables[0].rows) == len(bundle["items"]["records"]["rows"])
    assert tables[0].result_evidence_id and not tables[1].result_evidence_id
    assert len(tables[1].rows) == 1
    assert "Recorded expenses ." in answer.document.plain_text
    assert "The same source ." in answer.document.plain_text
    issues = [i for i in answer.attribution.issues if i.code == "INVALID_RESULT_POSITION"]
    assert len({issue.claim_id for issue in issues}) == 1
    rejected_claims = {issue.claim_id for issue in issues}
    assert all(rejected_claims.isdisjoint(group.claim_ids) for group in answer.attribution.citation_groups)


@pytest.mark.asyncio
async def test_financial_draft_and_format_followup_publish_the_selected_result():
    from tests.support.vql_publication import NativeRuntime
    from vestry.agents.guardian import GuardianAgent
    from vestry.attribution.verification import check_citation_draft
    from vestry.runtime.loop.source_evidence import TurnEvidenceReview

    native = NativeRuntime(engine()[0])
    receipt = await native.query(
        {"domain": "transaction", "columns": ["description", "amount"]}
    )
    selected = receipt.result["items"]["selected"]
    snapshot = native.run.freeze()
    # The amount is genuine, but citing it cannot turn commentary into a share.
    wrong = (
        "| Description | Share |\n| --- | --- |\n| Meal | Explanation "
        + selected["rows"][0]["amount"]["answer_token"]
        + " |"
    )
    assert check_citation_draft(wrong, snapshot)["status"] == "needs_revision"
    review = await TurnEvidenceReview(native.run, "user", None, native.persist).review(
        wrong, {}, allow_revision=True
    )
    assert review.action == "select_result"
    answer = AnswerAttributor.compile(
        raw_markdown="汇总（" + selected["answer_token"] + "）。", evidence=snapshot
    )
    replay = model_visible_answer_text(answer.document, answer.attribution)
    followup = AttributionRun.open(
        run_id="format-correction", session_id=snapshot.session_id
    )
    followup.import_snapshot(
        snapshot, evidence_ids=tuple(e.evidence_id for e in answer.attribution.evidence)
    )
    corrected = AnswerAttributor.compile(
        raw_markdown=replay, evidence=followup.freeze()
    )
    (first,) = [b for b in answer.document.blocks if b.type == "table"]
    (second,) = [b for b in corrected.document.blocks if b.type == "table"]
    assert first.result_evidence_id == second.result_evidence_id
    assert first.result_columns == second.result_columns == ("description", "amount")
    assert [row[1].inlines[0].evidence_id for row in second.rows] == [
        row[1].inlines[0].evidence_id for row in first.rows
    ]
    assert GuardianAgent().validate(corrected).is_valid


@pytest.mark.asyncio
async def test_imported_ledger_value_keeps_its_producer_and_claim_edit_location():
    from vestry.attribution.verification import check_citation_draft

    bundle = await engine()[0].execute(
        {"queries": [{"name": "records", "domain": "transaction"}]}
    )
    snapshot, _ = materialize(bundle)
    amount = next(item for item in snapshot.evidence if item.quantity)
    later = AttributionRun.open(run_id="reformat", session_id=snapshot.session_id)
    later.import_snapshot(snapshot, evidence_ids=(amount.evidence_id,))
    anchor = value_anchor(later.handle_for_id(amount.evidence_id).model_reference)
    snapshot = later.freeze()
    table = f"| Entry | Observed |\n| --- | --- |\n| Lunch | {anchor} |"
    assert "LEDGER_TABLE_REQUIRES_RESULT" in check_citation_draft(table, snapshot)["issue_counts"]
    draft = f"Balance {anchor} plus 400 HKD.\n\nIndependent note."
    report = check_citation_draft(draft, snapshot)
    assert "BARE_QUANTITY" in report["issue_counts"]
    ((start, end),) = report["edit_ranges"]
    assert draft[start:end] == draft.split("\n\n")[0]


def test_explicit_projection_reads_only_selected_rows_and_validates_source_positions():
    from types import SimpleNamespace

    from vestry.vql.coordinates import result_table_cell_id, selected_row_ordinal
    from vestry.vql.projection import SelectedCell, select_rows

    rid = "b" * 32

    class Rows:
        def __len__(self):
            return 1000000

        def __getitem__(self, i):
            assert i in (999999, 2)
            return {"cells": {"amount": str(i)}}

    root = SimpleNamespace(
        metadata={
            "vql_result": {
                "presentation_id": rid,
                "columns": {"amount": {}},
                "rows": Rows(),
            }
        }
    )

    def resolve(_, path):
        return SimpleNamespace(evidence_id=path, quantity=True)

    authored = [
        [SelectedCell(str(i), "1 HKD", field_reference(rid, i, "amount"))]
        for i in (999999, 2)
    ]
    assert select_rows(authored, [root], resolve) == (root, ("amount",), (999999, 2))
    assert select_rows([authored[0], authored[0]], [root], resolve) is None
    assert (
        selected_row_ordinal("b:0", result_table_cell_id("b:0", 999999, 0), 1000000)
        == 999999
    )
    for invalid in (
        "b:0:cell:02:0",
        "b:0:cell:1000000:0",
        "b:0:cell:" + ("9" * 5000) + ":0",
        "b:1:cell:2:0",
    ):
        assert selected_row_ordinal("b:0", invalid, 1000000) is None
