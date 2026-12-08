"""Memory citations share immutable proof capture, without acquiring live authority."""

import json
from types import SimpleNamespace

import pytest

from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.attribution.tool_evidence import MaterializedToolEvidence
from vestry.memories.tools import memory_tools
from vestry.orchestrator.tool_contract import ToolResultSnapshotPolicy
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.runtime.loop.execution import _compile_answer_for_delivery


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_read_exposes_one_inline_source_and_preserves_memory_line_contract(newline):
    tool = next(
        t
        for t in memory_tools(
            SimpleNamespace(config=SimpleNamespace(use_memories=True))
        )
        if t.name == "memories_read"
    )
    payload = {
        "path": "knowledge/finance/preferences.md",
        "start_line_number": 9,
        "content": (
            f"The user excludes this service from cuts.  {newline}"
            f"The previous goal status was below target.{newline}"
        ),
        "truncated": False,
    }
    output = materialize_tool_evidence(tool.name, payload, tool.evidence).payload
    proof = ToolResultSnapshot.capture(
        interaction_id="r",
        user_id="u",
        session_id="s",
        run_id="r",
        call_id="read",
        tool_name=tool.name,
        arguments={"path": payload["path"]},
        payload=output,
    )
    assert tool.results.snapshot_policy is ToolResultSnapshotPolicy.REQUIRED
    assert proof.canonical_payload["content"] == payload["content"]
    run = AttributionRun.open(run_id="r", session_id="s")
    handles = run.ingest_tool_result(
        call_id="read",
        tool_name=tool.name,
        drafts=tuple(
            EvidenceDraft.model_validate_json(json.dumps(d)) for d in output["evidence"]
        ),
    )
    snapshot = run.freeze()
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    item = snapshot.evidence[0]
    assert item.source_authority == "historical_profile" and item.quantity is None
    assert item.literal.lexical_value == payload["content"]
    output["evidence"] = [
        MaterializedToolEvidence(
            model_ref=refs.reference_for_evidence_id(item.evidence_id),
            item=item,
            handle=handles[0],
        ).model_dump(mode="json")
    ]
    projected = tool.results.model_projector(output)
    assert projected["content"].startswith("L9: The user")
    assert projected["citations"] == [
        {"path": payload["path"], "lines": [9, 10], "citation_marker": "[cite:v1]"}
    ]
    assert "evidence" not in projected
    answer = _compile_answer_for_delivery(
        draft="The saved preference excludes this service from cuts. [cite:v1]",
        snapshot=snapshot,
        visibility="user",
    )
    assert {b.evidence_id for e in answer.attribution.edges for b in e.bindings} == {
        item.evidence_id
    }
    assert not any(
        i.code == "UNKNOWN_EVIDENCE_ALIAS" for i in answer.attribution.issues
    )
    verified = verify_answer_snapshot(
        answer, interaction_id="r", source_snapshots=(proof,)
    )
    assert len(verified.evidence) == 1
    assert verified.evidence[0].status == "passed"


@pytest.mark.parametrize("operation", ["read", "partial", "search", "save"])
@pytest.mark.parametrize("fact", ["First", "Second", "Direct"])
async def test_published_citation_uses_the_selected_captured_passage(
    tmp_path, operation, fact
):
    from unittest.mock import AsyncMock

    from tests.test_vestry_loop_engine import (
        _Agent,
        _ProviderRegistry,
        _tool_pool,
        _Verifier,
    )
    from vestry.memories import wiki
    from vestry.memories.contracts import ReadArguments, SearchArguments
    from vestry.memories.local import LocalMemories
    from vestry.runtime.loop.engine import VestryLoop
    from vestry.runtime.loop.models import TurnRequest, VestryLoopServices

    threads = [
        "00000000-0000-4000-a000-000000000001",
        "00000000-0000-4000-a000-000000000002",
    ]
    metadata = wiki.WikiMetadata(
        id="preferences/ledger",
        title="Ledger",
        summary="Facts",
        sources=[
            wiki.WikiSource(
                path=f"sessions/{id_}.jsonl", line_start=2, line_end=2, label="Chat"
            )
            for id_ in threads
        ],
    )
    raw_body = (
        "First 中文 preference. [cite:1]\nSecond preference. [cite:2]\n"
        "Direct preference."
    )
    document = wiki.encode_page(metadata, raw_body)
    path = "knowledge/preferences/ledger.md"
    target = tmp_path / path
    target.parent.mkdir(parents=True)
    target.write_bytes(document.replace("\n", "\r\n").encode())
    first = next(
        i for i, text in enumerate(document.splitlines(), 1) if text.startswith("First")
    )
    line = first + ["First", "Second", "Direct"].index(fact)
    files = LocalMemories(tmp_path)
    if operation == "search":
        tool_name = "memories_search"
        payload = files.search(SearchArguments(queries=[fact], context_lines=2))
    elif operation == "save":
        tool_name = "memories_save_page"
        payload = {
            **metadata.model_dump(),
            "body": raw_body,
            "citation": {"path": path, "line_start": first, "line_end": first + 2},
            "changes": [],
        }
    else:
        tool_name = "memories_read"
        payload = files.read(
            ReadArguments(
                path=path,
                line_offset=line if operation == "partial" else 1,
                max_lines=1 if operation == "partial" else None,
            )
        )
    # The page can change between the read and publication.
    target.write_text(
        wiki.encode_page(
            metadata.model_copy(update={"sources": list(reversed(metadata.sources))}),
            raw_body,
        )
    )
    tool = next(
        t
        for t in memory_tools(
            SimpleNamespace(config=SimpleNamespace(use_memories=True))
        )
        if t.name == tool_name
    )
    output = materialize_tool_evidence(tool.name, payload, tool.evidence).payload
    proof = ToolResultSnapshot.capture(
        interaction_id="r",
        user_id="u",
        session_id="s",
        run_id="r",
        call_id="capture",
        tool_name=tool.name,
        arguments={},
        payload=output,
    )
    run = AttributionRun.open(run_id="r", session_id="s")
    handles = run.ingest_tool_result(
        call_id="capture",
        tool_name=tool.name,
        drafts=tuple(
            EvidenceDraft.model_validate_json(json.dumps(d)) for d in output["evidence"]
        ),
    )
    snapshot = run.freeze()
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    selected = next(
        item for item in snapshot.evidence if fact in item.literal.lexical_value
    )
    output["evidence"] = [
        MaterializedToolEvidence(
            model_ref=handle.model_reference,
            handle=handle,
            item=refs.evidence_by_id[handle.evidence_id],
        ).model_dump(mode="json")
        for handle in handles
    ]
    model_view = tool.results.model_projector(output)
    marker = next(
        reference["citation_marker"]
        for reference in model_view["citations"]
        if reference["lines"] == [line, line]
    )
    agent = _Agent("r")
    agent.snapshot = snapshot
    agent.answer = _compile_answer_for_delivery(
        draft=f"{fact} preference. {marker}",
        snapshot=snapshot,
        visibility="user",
    )
    verified = verify_answer_snapshot(
        agent.answer, interaction_id="r", source_snapshots=(proof,)
    )
    assert all(item.status == "passed" for item in verified.evidence)
    record = AsyncMock()
    loop = VestryLoop(
        services=VestryLoopServices(
            tool_pool=_tool_pool,
            agent=agent,
            verification=_Verifier(agent),
            record_memory_usage=record,
        ),
        provider_registry=_ProviderRegistry(),
    )
    result = await loop.invoke(
        TurnRequest(
            query="What did I prefer?",
            provider="glm",
            run_id="r",
            session_id="s",
            metadata={"user_id": "u"},
        )
    )
    citation = result.final_response_identity.memory_citation
    [entry] = citation.entries
    assert (entry.path, entry.line_start, entry.line_end, entry.evidence_id) == (
        path,
        line,
        line,
        selected.evidence_id,
    )
    expected = {"First": threads[:1], "Second": threads[1:], "Direct": []}
    assert citation.rollout_ids == expected[fact]
    if citation.rollout_ids:
        record.assert_awaited_once_with("u", citation)
    else:
        record.assert_not_awaited()


def test_role_filtered_search_proves_only_delivered_source_lines(tmp_path):
    from vestry.memories.contracts import SearchArguments
    from vestry.memories.local import LocalMemories

    session = "original-session"
    path = f"sessions/{session}.jsonl"
    file = tmp_path / path
    file.parent.mkdir()
    file.write_text(
        "\n".join(
            json.dumps({"payload": {"role": role, "content": text}})
            for role, text in [
                ("user", "first"),
                ("assistant", "hidden"),
                ("user", "last"),
            ]
        )
    )
    results = LocalMemories(tmp_path).search(
        SearchArguments(path=path, role="user", queries=["first"], context_lines=2)
    )
    tool = next(
        t
        for t in memory_tools(
            SimpleNamespace(config=SimpleNamespace(use_memories=True))
        )
        if t.name == "memories_search"
    )
    observations = list(tool.evidence.extractors[0](results))
    assert [row.metadata["start_line_number"] for row in observations] == [1, 3]
    assert all(row.metadata["rollout_ids"] == [session] for row in observations)
    assert all("hidden" not in row.literal.lexical_value for row in observations)


@pytest.mark.parametrize(
    "kind", ["quote", "fact"], ids=["current", "saved-before-upgrade"]
)
def test_captured_wiki_excerpt_has_one_authoring_role_after_compaction(kind):
    from vestry.attribution.references import model_evidence_cell
    from vestry.runtime.loop.evidence_catalog import format_evidence_catalog

    tool = next(
        t
        for t in memory_tools(
            SimpleNamespace(config=SimpleNamespace(use_memories=True))
        )
        if t.name == "memories_read"
    )
    raw = {
        "path": "knowledge/trips/seats.md",
        "start_line_number": 18,
        "content": "Prefers window seats. [cite:1]",
        "truncated": False,
    }
    materialized = materialize_tool_evidence(tool.name, raw, tool.evidence)
    (draft,) = materialized.drafts
    assert draft.kind == "quote"
    run = AttributionRun.open(run_id="read", session_id="trips")
    (handle,) = run.ingest_tool_result(
        call_id="capture",
        tool_name=tool.name,
        drafts=(draft.model_copy(update={"kind": kind}),),
    )
    (item,) = run.freeze().evidence
    cell = model_evidence_cell(handle.model_reference, item.model_dump(mode="json"))
    assert cell["value"] == "Prefers window seats. "
    assert "value_marker" not in cell
    catalog = format_evidence_catalog(run.freeze())
    assert cell["citation_marker"] in catalog and "[cite:1]" not in catalog
    assert item.literal.lexical_value == raw["content"]


async def test_follow_up_revision_uses_only_retained_passages():
    from unittest.mock import AsyncMock

    from vestry.runtime.loop.source_evidence import TurnEvidenceReview

    previous = AttributionRun.open(run_id="old", session_id="session")
    old_handles = previous.ingest_tool_result(
        call_id="read",
        tool_name="document",
        drafts=tuple(
            EvidenceDraft(
                source="document",
                kind="observation",
                label=subject,
                display_value=subject * size,
                source_revision="revision",
                locator=subject,
            )
            for subject, size in [("meeting", 2500), ("unrelated", 1)]
        ),
    )
    run = AttributionRun.open(run_id="new", session_id="session")
    retained, _ = run.import_snapshot(
        previous.freeze(), evidence_ids=tuple(h.evidence_id for h in old_handles)
    )
    result = await TurnEvidenceReview(run, "reader", None, AsyncMock()).review(
        f"碰面地点见通知。【{retained.model_reference}】",
        {},
        allow_revision=True,
        visible_evidence_ids={retained.evidence_id},
    )
    assert result.action == "revise"
    (cell,) = json.loads(result.feedback)["evidence"]
    assert cell["ref"] == retained.model_reference
    assert cell["truncated"] and cell["value"].startswith("meeting")
    assert "unrelated" not in result.feedback
