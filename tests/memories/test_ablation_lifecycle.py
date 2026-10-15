"""Canonical file/search/publication boundaries after removing duplicate work."""

import json
from unittest.mock import patch

import pytest

from vestry.memories import wiki, workspace
from vestry.memories.config import MemoryConfig
from vestry.memories.contracts import ListArguments, SearchArguments
from vestry.memories.local import LocalMemories
from vestry.memories.service import Memories


def test_model_read_labels_original_lines_without_repeating_page_bookkeeping(tmp_path):
    from vestry.memories.contracts import ReadArguments
    from vestry.memories.tools import memory_tools
    from vestry.orchestrator.tool_pool import (
        ToolRegistry,
        compile_tool_execution_snapshot,
    )
    from vestry.orchestrator.tool_result_store import project_tool_model_output

    service = Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )
    root = service.files("actor").root
    workspace.ensure_layout(root)
    page = wiki.save_page(
        root,
        wiki.WikiWrite(
            title="Current",
            summary="Current",
            group="topics",
            body="The corrected current fact.",
        ),
    )
    path = f"knowledge/{page.id}.md"
    raw = service.files("actor").read(ReadArguments(path=path))
    original = json.loads(json.dumps(raw))
    tool = next(t for t in memory_tools(service) if t.name == "memories_read")
    compile_tool_execution_snapshot(ToolRegistry(tool_defs=memory_tools(service)))
    projected = project_tool_model_output(raw, tool)
    assert raw == original
    assert projected["sources"] == [s.model_dump() for s in page.sources]
    assert '"aliases"' not in projected["content"]
    line = next(
        n
        for n, text in enumerate(raw["content"].splitlines(), 1)
        if text == "The corrected current fact."
    )
    assert f"L{line}: The corrected current fact." in projected["content"]
    excerpt = service.files("actor").read(
        ReadArguments(path=path, line_offset=line, max_lines=1)
    )
    assert (
        project_tool_model_output(excerpt, tool)["content"]
        == f"L{line}: The corrected current fact."
    )
    source = root / "notes/user/physical-lines.md"
    source.write_bytes("First\u2028same physical line\r\nSecond\r\n".encode())
    raw_source = service.files("actor").read(
        ReadArguments(path="notes/user/physical-lines.md")
    )
    assert project_tool_model_output(raw_source, tool)["content"] == (
        "L1: First\u2028same physical line\nL2: Second"
    )


def test_default_search_never_walks_history_even_without_effective_knowledge(tmp_path):
    history = tmp_path / "sessions"
    history.mkdir()
    (history / "old.jsonl").write_text("Superseded name\n")
    files = LocalMemories(tmp_path)
    assert files.list(ListArguments())["entries"] == []
    assert files.search(SearchArguments(queries=["Superseded"]))["matches"] == []
    wiki.save_page(
        tmp_path,
        wiki.WikiWrite(
            title="Current name",
            summary="Corrected name",
            group="people",
            body="Current name",
        ),
    )
    visits = []
    entries = files._entries

    def record(path):
        visits.append(path)
        return entries(path)

    with patch.object(files, "_entries", side_effect=record):
        assert files.search(SearchArguments(queries=["Current"]))["matches"]
    assert visits and all(
        path.is_relative_to(tmp_path / "knowledge") for path in visits
    )
    assert files.search(SearchArguments(path="sessions", queries=["Superseded"]))[
        "matches"
    ]


def test_diff_lists_original_sessions_but_only_embeds_distilled_changes(tmp_path):
    workspace.prepare_workspace(tmp_path)
    source = tmp_path / "sessions/thread.jsonl"
    source.write_text('{"payload":"Original conversation, read on demand"}\n')
    note = tmp_path / "notes/sessions/thread.md"
    note.write_text("Durable observation with source lines\n")
    changes, diff = workspace.workspace_diff(tmp_path)
    assert ("A", "sessions/thread.jsonl") in changes
    assert ("A", "notes/sessions/thread.md") in changes
    assert "Durable observation" in diff
    assert "Original conversation" not in diff
    workspace.write_workspace_diff(tmp_path, changes, diff)
    assert "sessions/thread.jsonl" in (tmp_path / workspace.DIFF_FILE).read_text()
    assert source.read_text() == '{"payload":"Original conversation, read on demand"}\n'


@pytest.mark.asyncio
async def test_pending_link_does_not_block_publication(tmp_path):
    service = Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )
    request = wiki.WikiWrite(
        title="Current", summary="Current", group="topics", body="Original"
    )
    original = await service.edit_page("actor", request)
    with patch.object(wiki, "validate_wiki", wraps=wiki.validate_wiki) as validate:
        await service.edit_page(
            "actor",
            request.model_copy(update={"body": "[[topics/absent]]"}),
            page_id=original.id,
        )
        assert validate.call_count == 1
    current = wiki.page(service.files("actor").root, original.id)
    assert "[[topics/absent]]" in current.body
    assert current.links == []
    await service.edit_page("actor", None, page_id=original.id)
    restored = await service.edit_page(
        "actor", request.model_copy(update={"body": "Explicitly remembered again"})
    )
    assert restored.body.startswith("Explicitly remembered again")
    reopened = Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )
    assert "Explicitly remembered again" in str(
        reopened.files("actor").search(SearchArguments(queries=["remembered"]))
    )


@pytest.mark.asyncio
async def test_review_shares_exact_source_records_without_nested_transport_json(
    tmp_path,
):
    from vestry.infrastructure.clients.responses_types import (
        ResponseAssistantMessageDelta,
        ResponseCompleted,
    )
    from vestry.memories.verification import verify_knowledge

    workspace.ensure_layout(tmp_path)
    output = {"observation": "Current fact", "exact_amount": "1.234567890123456789"}
    record = {
        "type": "response_item",
        "payload": {"type": "function_call_output", "output": json.dumps(output)},
    }
    source = tmp_path / "sessions/thread.jsonl"
    source.write_text(json.dumps(record) + "\n")
    evidence = wiki.WikiSource(
        path="sessions/thread.jsonl",
        line_start=1,
        line_end=1,
        label="Original conversation",
    )
    pages = [
        wiki.WikiPage(
            id=f"topics/{name}",
            title=name,
            summary=name,
            body="Current fact [cite:1]",
            sources=[evidence],
            updated_at="2026-10-04",
        )
        for name in ("one", "two")
    ]

    class Client:
        async def create(self, **kwargs):
            data = json.loads(kwargs["input"][0]["content"][0]["text"])
            assert len(data["source_records_by_path_and_lines"]) == 1
            assert [p["summary"] for p in data["changed_pages"]] == [
                p.summary for p in pages
            ]
            assert [p["aliases"] for p in data["changed_pages"]] == [
                p.aliases for p in pages
            ]
            assert (
                data["source_records_by_path_and_lines"]["sessions/thread.jsonl:1-1"][
                    0
                ]["payload"]["output"]
                == output
            )
            assert all(
                p["sources"] == [evidence.model_dump()] for p in data["changed_pages"]
            )

            async def stream():
                yield ResponseAssistantMessageDelta(
                    "review",
                    "final_answer",
                    '{"commentary":"Needs correction","supported":false,'
                    '"issues":["Unsupported claim"]}',
                    0,
                )
                yield ResponseCompleted("review", {})

            return stream()

    with pytest.raises(ValueError, match="Unsupported claim"):
        await verify_knowledge(
            root=tmp_path, pages=pages, client=Client(), model="test"
        )
    assert json.loads(source.read_text()) == record
