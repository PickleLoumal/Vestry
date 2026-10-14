"""Native file/lease/wire boundaries; real-service acceptance is in artifacts."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from vestry.memories.citations import split_citation
from vestry.memories.config import MemoryConfig
from vestry.memories.contracts import ListArguments, ReadArguments, SearchArguments
from vestry.memories.local import LocalMemories
from vestry.memories.store import MemoryStore
from vestry.memories.tools import memory_tools
from vestry.orchestrator.tool_pool import ToolRegistry, compile_tool_execution_snapshot
from vestry.runtime.contracts import FinalResponseIdentity


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "image_part",
    [
        {"type": "input_image", "image_url": "data:image/png;base64,historical-image"},
        {
            "type": "input_image_ref",
            "sourceId": "image",
            "mediaType": "image/png",
            "sha256": "a" * 64,
            "byteLength": 30,
        },
    ],
)
async def test_history_preserves_image_source_without_replaying_current_input_schema(
    tmp_path, image_part
):
    from vestry.memories.history import MemoryHistory
    from vestry.memories.rollout import serialize_tiered_input

    original = {
        "type": "message",
        "role": "user",
        "content": [
            {"type": "input_text", "text": "I prefer concise writing."},
            image_part,
        ],
    }

    async def protocol_records(**_kwargs):
        return [
            SimpleNamespace(
                record_kind="context_marker",
                payload={"markerKind": "response_item", "item": original},
                created_at=datetime(2026, 10, 1, tzinfo=UTC),
            )
        ]

    history = MemoryHistory(
        None, SimpleNamespace(protocol_records=protocol_records), "actor", tmp_path
    )
    items = await history.export("history")
    source = json.loads(
        (tmp_path / "rollouts/history.jsonl").read_text().splitlines()[-1]
    )
    assert source["payload"] == original
    assert items[0]["source_line"] == 2
    assert "source_line" not in source["payload"]
    context = serialize_tiered_input(items, 1000)
    assert "I prefer concise writing." in context
    assert '"source_line":2' in context
    assert "[image omitted]" in context
    assert "historical-image" not in context
    assert "sourceId" not in context
    assert original["content"][1] == image_part


@pytest.mark.asyncio
@pytest.mark.parametrize("marker_form", ["complete", "reference_only", "stale_display"])
async def test_memory_omits_financial_tool_trace_but_retains_exact_source(
    tmp_path, marker_form
):
    from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
    from vestry.attribution.run import AttributionRun
    from vestry.memories.history import MemoryHistory

    output = {
        "result": {
            "values": [
                {
                    "ref": "v2",
                    "label": "Monthly Income: 2026-07",
                    "value": "33038.000000",
                    "formula_value": "33038.000000",
                    "value_marker": "[33,038.00 HKD](value:v2)",
                    "temporal_scope": "2026-07",
                },
                {
                    "evidence_ref": "v3",
                    "label": "Income difference",
                    "currency": "HKD",
                    "value": "-30715.600000",
                    "formula_value": "-30715.600000",
                    "value_marker": "[-30,715.60 HKD](value:v3)",
                    "calculation": {
                        "expression": "x0 - x1",
                        "inputs": [{"evidence_ref": "v2"}],
                        "operands": [
                            {
                                "evidence_ref": "v2",
                                "decimal_value": "33038.000000",
                                "canonical_unit": "HKD",
                                "per_unit": "month",
                                "temporal_scope": "2026-07",
                            }
                        ],
                    },
                },
            ]
        },
        "description": "GPT v2; API v3",
        "business": {"value": "invoice amount", "decimal_value": "1.2345"},
    }
    run = AttributionRun.open(run_id="turn-1", session_id="thread")
    run.ingest_tool_result(
        call_id="source",
        tool_name="ledger_read",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label=label,
                display_value=display,
                source_revision="snapshot",
                locator=field,
                quantity=CanonicalQuantity(
                    decimal_value=Decimal(amount),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
            )
            for field, label, display, amount in (
                ("unused", "Unused value", "0.00 HKD", "0"),
                ("income", "Monthly Income: 2026-07", "33,038.00 HKD", "33038.000000"),
                ("difference", "Income difference", "-30,715.60 HKD", "-30715.600000"),
            )
        ],
    )
    if marker_form != "complete":
        for cell in output["result"]["values"]:
            reference = cell.get("ref", cell.get("evidence_ref"))
            cell["value_marker"] = (
                f"[value:{reference}]"
                if marker_form == "reference_only"
                else f"[999.00 HKD](value:{reference})"
            )
            cell["formula_value"] = "888.000000"
    original = json.dumps(output)
    wire = {"type": "function_call_output", "call_id": "analysis", "output": original}
    records = [
        SimpleNamespace(
            record_kind="context_marker",
            turn_id="turn-1",
            payload={
                "markerKind": "attribution_frontier",
                "item": {
                    "type": "attribution_frontier",
                    "run_id": "turn-1",
                    "snapshot": run.freeze().model_dump(mode="json"),
                },
            },
            created_at=datetime(2026, 10, 1, tzinfo=UTC),
        ),
        SimpleNamespace(
            record_kind="context_marker",
            turn_id="turn-1",
            payload={"markerKind": "response_item", "item": wire},
            created_at=datetime(2026, 10, 1, tzinfo=UTC),
        ),
    ]

    async def protocol_records(**_kwargs):
        return records

    history = MemoryHistory(
        runtime=None,
        control=SimpleNamespace(protocol_records=protocol_records),
        user_id="user",
        home=tmp_path,
    )
    items = await history.export("thread")
    assert items == [], (
        "Financial tool outputs belong in exact sources, not extraction context"
    )
    assert json.dumps(output) == original
    assert records[1].payload["item"]["output"] == original
    rollout = [
        json.loads(line)
        for line in (tmp_path / "rollouts/thread.jsonl").read_text().splitlines()
    ]
    assert rollout[-1]["payload"]["output"] == original


def test_citation_json_round_trip_survives_strict_final_identity():
    visible, citation = split_citation(
        "Answer<oai-mem-citation><citation_entries>MEMORY.md:1-3|note=[source]</citation_entries><rollout_ids>1064d103-652f-4340-b38a-0b390b10a71e</rollout_ids></oai-mem-citation>"
    )
    assert visible == "Answer"
    wire = {
        "response_id": None,
        "item_id": "a",
        "output_index": 0,
        "provider_turn": 0,
        "phase": "final_answer",
        "memory_citation": citation.model_dump(mode="json"),
    }
    identity = FinalResponseIdentity.model_validate(
        json.loads(json.dumps(wire)), strict=True
    )
    assert identity.memory_citation == citation
    assert identity.memory_citation.thread_ids() == [
        "1064d103-652f-4340-b38a-0b390b10a71e"
    ]


def test_native_read_preserves_crlf_and_search_range(tmp_path):
    path = "sessions/source.jsonl"
    source = tmp_path / path
    source.parent.mkdir()
    source.write_bytes(b"root cause\r\ne2e first\r\n")
    files = LocalMemories(tmp_path)
    assert files.read(ReadArguments(path=path, line_offset=2, max_lines=1)) == {
        "path": path,
        "start_line_number": 2,
        "content": "e2e first\r\n",
        "truncated": False,
    }
    assert files.search(
        SearchArguments(
            path="sessions",
            queries=["root", "first"],
            match_mode={
                "type": "all_within_lines",
                "line_count": 2,
            },
        )
    )["matches"][0]["matched_queries"] == ["root", "first"]
    assert (
        files.list(ListArguments(path="sessions", max_results=0))["entries"][0]["path"]
        == path
    )


def test_large_memory_read_preserves_source_coordinates(tmp_path):
    from vestry.memories.tools import _read_for_model

    lines = [f"original-{number} " + "x" * 185 for number in range(1, 1001)]
    (tmp_path / "source.txt").write_text("\n".join(lines))
    files = LocalMemories(tmp_path)
    full = files.read(ReadArguments(path="source.txt"))
    assert not full["truncated"]
    assert _read_for_model(full)["content"].splitlines()[-1] == "L1000: " + lines[-1]
    excerpt = files.read(ReadArguments(path="source.txt", line_offset=990, max_lines=5))
    assert excerpt["truncated"]
    assert _read_for_model(excerpt)["content"].splitlines()[-1] == "L994: " + lines[993]


def test_model_read_does_not_leak_page_local_citation_aliases():
    from vestry.memories.tools import _read_for_model

    sources = [{"path": "sessions/original.jsonl", "line_start": 2, "line_end": 4}]
    content = (
        "---\n" + json.dumps({"sources": sources}) + "\n---\nFact. [cite:1]\nNext.\n"
    )
    raw = {
        "path": "knowledge/preferences/example.md",
        "start_line_number": 1,
        "content": content,
        "truncated": False,
    }
    projected = _read_for_model(raw)
    assert projected["sources"] == sources
    assert projected["content"] == "L4: Fact. \nL5: Next."
    assert raw["content"] == content
    excerpt = _read_for_model(
        {**raw, "start_line_number": 4, "content": "Fact. [cite:1]\nNext.\n"}
    )
    assert excerpt["content"] == projected["content"]


def test_native_output_schema_is_declarative_without_second_validator(tmp_path):
    service = SimpleNamespace(
        config=MemoryConfig(), files=lambda _: LocalMemories(tmp_path)
    )
    definitions = memory_tools(service)
    compiled = compile_tool_execution_snapshot(ToolRegistry(tool_defs=definitions))
    assert len(compiled.provider_tools()) == 5
    note = next(tool for tool in definitions if tool.name == "memories_delete_page")
    assert note.results.validate_output is None
    Draft202012Validator(dict(note.results.output_schema)).validate({})
    # Codex keeps output_schema internal; it is not sent as a function field.
    assert "output_schema" not in note.render_tool()


def test_model_only_configuration_keeps_the_host_memory_tools_available(tmp_path):
    from vestry.config import Settings

    config = Settings(
        memories={
            "extract_model": "deepseek-flash",
            "consolidation_model": "deepseek-flash",
        }
    ).memories
    service = SimpleNamespace(config=config, files=lambda _: LocalMemories(tmp_path))
    definitions = memory_tools(service)
    snapshot = compile_tool_execution_snapshot(ToolRegistry(tool_defs=definitions))
    assert {tool["name"] for tool in snapshot.provider_tools()} == {
        "memories_list",
        "memories_read",
        "memories_search",
        "memories_save_page",
        "memories_delete_page",
    }


@pytest.mark.asyncio
async def test_native_handlers_accept_executor_call_identity(tmp_path):
    from vestry.memories import wiki
    from vestry.memories.workspace import ensure_layout
    from vestry.orchestrator.runtime_context import set_runtime_identity

    ensure_layout(tmp_path)

    async def edit_page(_user_id, request, *, page_id=None):
        return wiki.save_page(tmp_path, request, page_id)

    service = SimpleNamespace(
        config=MemoryConfig(),
        files=lambda _: LocalMemories(tmp_path),
        edit_page=edit_page,
    )
    definitions = {tool.name: tool for tool in memory_tools(service)}
    with set_runtime_identity(user_id="owner", session_id="thread"):
        saved = await definitions["memories_save_page"].custom_handler(
            {
                "title": "E2E preference",
                "summary": "E2E first",
                "group": "preferences",
                "body": "E2E first",
            },
            call_id="note-call",
        )
        assert saved["body"].startswith("E2E first")
        result = await definitions["memories_search"].custom_handler(
            {"queries": ["E2E"]},
            call_id="read-call",
        )
    assert any("E2E first" in match["content"] for match in result["matches"])


def test_durable_lease_reclaim_rejects_old_worker_and_preserves_cooldown(tmp_path):
    now = [100000]
    path = tmp_path / "memory.sqlite"
    first = MemoryStore(path, clock=lambda: now[0])
    claim = first.claim_stage1("thread", "worker-a", 90000, max_running_jobs=2)
    assert claim.status == "claimed"
    restarted = MemoryStore(path, clock=lambda: now[0])
    assert (
        restarted.claim_stage1("thread", "worker-b", 90000, max_running_jobs=2).status
        == "skipped_running"
    )
    now[0] += 3601
    replacement = restarted.claim_stage1(
        "thread", "worker-b", 90000, max_running_jobs=2
    )
    assert replacement.status == "claimed"
    assert (
        first.finish_stage1(
            "thread", claim.ownership_token, 90000, summary="stale", slug="stale"
        )
        is False
    )
    assert restarted.finish_stage1(
        "thread", replacement.ownership_token, 90000, summary="source", slug="source"
    )
    phase2 = restarted.claim_phase2("consolidator")
    assert phase2.status == "claimed"
    selected = [{"thread_id": "thread", "source_updated_at": 90000}]
    assert restarted.finish_phase2(phase2.ownership_token, 90000, selected)
    restarted.enqueue_consolidation()
    assert restarted.claim_phase2("next-worker").status == "claimed"


def test_explicit_edit_bypasses_success_cooldown_but_not_active_worker(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite", clock=lambda: 100000)
    first = store.claim_phase2("background")
    assert (
        store.claim_phase2("user-edit", user_requested=True).status == "skipped_running"
    )
    assert store.finish_phase2(first.ownership_token, 0, [])
    assert store.claim_phase2("background").status == "skipped_up_to_date"
    edit = store.claim_phase2("user-edit", user_requested=True)
    assert edit.status == "claimed"
    assert (
        store.claim_phase2("second-edit", user_requested=True).status
        == "skipped_running"
    )
    assert store.finish_phase2(edit.ownership_token, 0, [])
    assert store.claim_phase2("background").status == "skipped_up_to_date"
