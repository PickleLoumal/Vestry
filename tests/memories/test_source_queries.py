import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from vestry.memories.config import MemoryConfig
from vestry.memories.contracts import (
    ListArguments,
    ListOutput,
    SearchArguments,
    SearchOutput,
)
from vestry.memories.local import LocalMemories
from vestry.memories.service import Memories
from vestry.memories.tools import _search_for_model, memory_tools
from vestry.orchestrator.runtime_context import set_runtime_identity
from vestry.orchestrator.tool_contract import ToolInputRepairError


def write_session(root, name, messages):
    directory = root / "sessions"
    directory.mkdir(exist_ok=True)
    path = directory / f"{name}.jsonl"
    records = [{"type": "session_meta", "payload": {"timestamp": "2020-01-01"}}]
    records += [
        {
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": role,
                "content": [{"type": "input_text", "text": text}],
            },
        }
        for role, text in messages
    ]
    path.write_text("\n".join(json.dumps(row) for row in records) + "\n")
    return f"sessions/{name}.jsonl"


def test_recent_sources_use_published_update_order_before_pagination(tmp_path):
    for name in ("a-old", "z-recent", "unknown"):
        write_session(tmp_path, name, [("user", name)])
    (tmp_path / ".memory-progress.json").write_text(
        json.dumps(
            {
                "sources": {"a-old": 100, "z-recent": 200},
                "content_version": 1,
            }
        )
    )
    files = LocalMemories(tmp_path)
    first = files.list(ListArguments(path="sessions/", max_results=1))
    assert first["entries"][0]["path"] == "sessions/z-recent.jsonl"
    assert (
        first["entries"][0]["updated_at"]
        == datetime.fromtimestamp(200, UTC).isoformat()
    )
    rest = files.list(ListArguments(path="sessions/", cursor=first["next_cursor"]))
    assert [row["path"] for row in rest["entries"]] == [
        "sessions/a-old.jsonl",
        "sessions/unknown.jsonl",
    ]
    assert rest["entries"][-1]["updated_at"] is None


def test_one_search_selects_user_messages_across_sources_with_exact_line_coordinates(
    tmp_path,
):
    first = write_session(
        tmp_path,
        "first",
        [("assistant", 'quoted "role": "user"'), ("user", "First preference.")],
    )
    second = write_session(
        tmp_path,
        "second",
        [("user", "Second preference."), ("assistant", "Speculation.")],
    )
    files = LocalMemories(tmp_path)
    arguments = SearchArguments(path=[first, second, first], role="user", max_results=1)
    result = files.search(arguments)
    SearchOutput.model_validate(result)
    assert [(m["path"], m["match_line_number"]) for m in result["matches"]] == [
        (first, 3)
    ]
    assert result["truncated"]
    projected = _search_for_model(result)
    assert projected["matches"][0]["content"] == "L3: First preference."
    assert '"payload"' in result["matches"][0]["content"]
    remaining = files.search(
        arguments.model_copy(update={"cursor": result["next_cursor"]})
    )
    assert [(m["path"], m["match_line_number"]) for m in remaining["matches"]] == [
        (second, 2)
    ]
    assert not remaining["truncated"]
    filtered = files.search(
        SearchArguments(path=[first, second], role="user", queries=["Second"])
    )
    assert [m["path"] for m in filtered["matches"]] == [second]
    with pytest.raises(ValueError, match="role is only"):
        files.search(SearchArguments(path="knowledge/", role="user"))


@pytest.mark.asyncio
async def test_query_batches_titles_once_for_the_authenticated_actor(tmp_path):
    first = write_session(
        tmp_path, "first", [("user", "Preference."), ("user", "Another.")]
    )
    second = write_session(tmp_path, "second", [("user", "Preference.")])
    calls = []

    async def titles(ids, *, user_id):
        calls.append((ids, user_id))
        return {"first": "First conversation", "second": "Second conversation"}

    service = Memories(
        root=tmp_path,
        runtime=SimpleNamespace(get_session_titles_for_ids=titles),
        control=None,
        providers=None,
        config=MemoryConfig(),
    )
    service.files = lambda _: LocalMemories(tmp_path)
    result = await service.query(
        "owner", SearchArguments(path=[first, second], role="user")
    )
    assert calls == [(["first", "second"], "owner")]
    assert [row["title"] for row in result["matches"]] == [
        "First conversation",
        "First conversation",
        "Second conversation",
    ]
    listed = await service.query("owner", ListArguments(path=first))
    ListOutput.model_validate(listed)
    assert listed["entries"][0]["title"] == "First conversation"


@pytest.mark.asyncio
async def test_batched_conversation_paths_keep_suggestion_source_exclusion(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        "vestry.memories.tools.get_suggestion_sources", lambda: {"ledger"}
    )
    service = Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )
    tool = next(
        tool for tool in memory_tools(service) if tool.name == "memories_search"
    )
    with (
        set_runtime_identity(user_id="owner", session_id="thread"),
        pytest.raises(ToolInputRepairError, match="excluded"),
    ):
        await tool.custom_handler({"path": ["sessions/first.jsonl"], "role": "user"})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stale_stage,cancel_first",
    [
        (None, True),
        (None, False),
        ("queued", False),
        ("preparing", False),
        ("publishing", False),
    ],
)
async def test_chat_organization_joins_the_settings_job_and_waits_for_its_result(
    tmp_path,
    monkeypatch,
    stale_stage,
    cancel_first,
):
    from vestry.memories.wiki import WikiOrganization

    service = Memories(
        root=tmp_path,
        runtime=None,
        control=None,
        providers=None,
        config=MemoryConfig(),
        online_user_ids=lambda: (),
    )
    entered, finish = asyncio.Event(), asyncio.Event()
    if stale_stage:
        service._organizations["owner"] = WikiOrganization(
            id="stale", stage=stale_stage
        )

    async def organize(_owner, organization):
        entered.set()
        await finish.wait()
        organization.stage = "completed"
        organization.updated_topics = ["Writing preferences"]
        return organization

    monkeypatch.setattr(service, "_organize", organize)
    settings_task = service.start_organization("owner")
    tool = next(
        tool for tool in memory_tools(service) if tool.name == "memories_organize"
    )
    with set_runtime_identity(user_id="owner", session_id="thread"):
        first_call = asyncio.create_task(tool.custom_handler({}))
        second_call = asyncio.create_task(tool.custom_handler({}))
    try:
        await asyncio.wait_for(entered.wait(), 1)
        await asyncio.sleep(0)
        assert not first_call.done()
        assert not second_call.done()
        if cancel_first:
            first_call.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first_call
            assert not settings_task.done()
        finish.set()
        second = await second_call
        if not cancel_first:
            assert await first_call == second
    finally:
        finish.set()
        await service.close()
        await asyncio.gather(first_call, second_call, return_exceptions=True)
    assert second["id"] == settings_task.result().id
    assert second["id"] != "stale"
    assert second["stage"] == "completed"
    assert second["updated_topics"] == ["Writing preferences"]
    assert len(service.store("owner").status()["jobs"]) == 1
