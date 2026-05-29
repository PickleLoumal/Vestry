from __future__ import annotations

from types import SimpleNamespace

from vestry.orchestrator.context_manager import (
    ContextManager,
    ConversationTurn,
    RagRetrievalTranscriptStore,
)


class _FakeStore:
    def __init__(self, turns):
        self._turns = turns

    def history_pairs(self):
        return list(self._turns)


def test_context_manager_assembles_system_history_query():
    cm = ContextManager(
        system_prompt="SYS",
        query="Q",
        transcript_store=_FakeStore([
            ConversationTurn(user="u1", assistant="a1"),
            ConversationTurn(user="u2", assistant="a2"),
        ]),
    )
    li = cm.build_loop_input()
    assert li == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "u1"},
        {"role": "assistant", "content": "a1"},
        {"role": "user", "content": "u2"},
        {"role": "assistant", "content": "a2"},
        {"role": "user", "content": "Q"},
    ]


def test_context_manager_revise_appends_revise_block_and_no_history_dup():
    cm = ContextManager(system_prompt="SYS", query="Q", transcript_store=_FakeStore([]))
    li = cm.build_loop_input(is_revise=True, revise_block="REVISE")
    assert li[0] == {"role": "system", "content": "SYS"}
    assert li[-1] == {"role": "system", "content": "REVISE"}
    # revise 路径不注入历史 pairs(与现状一致)
    assert all(x["role"] != "assistant" for x in li)


def test_reserved_seams_default_none():
    cm = ContextManager(system_prompt="SYS", query="Q", transcript_store=_FakeStore([]))
    assert cm.token_info is None
    assert cm.checkpoint is None


def _mem_item(
    *,
    title,
    content,
    created_at,
    source="memory",
    item_kind="session_interaction",
):
    return SimpleNamespace(
        source=source,
        item_kind=item_kind,
        title=title,
        content=content,
        metadata={"canonical": {"created_at": created_at}},
    )


def test_rag_store_projection_filters_orders_and_drops_incomplete():
    items = (
        # non-memory item -> skipped
        _mem_item(
            title="x",
            content="y",
            created_at="2026-01-01T00:00:00Z",
            source="rag",
        ),
        # non-session_interaction item -> skipped
        _mem_item(
            title="x",
            content="y",
            created_at="2026-01-01T00:00:00Z",
            item_kind="fact",
        ),
        # missing assistant text -> dropped
        _mem_item(title="u-empty", content="   ", created_at="2026-01-01T00:00:00Z"),
        # valid, later timestamp
        _mem_item(title="u2", content="a2", created_at="2026-01-03T00:00:00Z"),
        # valid, earlier timestamp
        _mem_item(title="u1", content="a1", created_at="2026-01-02T00:00:00Z"),
    )
    store = RagRetrievalTranscriptStore(selected_items=items)
    pairs = store.history_pairs()
    assert pairs == [
        ConversationTurn(user="u1", assistant="a1"),
        ConversationTurn(user="u2", assistant="a2"),
    ]
