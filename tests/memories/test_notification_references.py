"""Update references and their excerpts belong to the notification's Git revision."""

import pytest

from vestry.memories.publication import (
    published_revision_changes,
    published_revision_source,
)
from vestry.memories.wiki import WikiMetadata, WikiSource, encode_page
from vestry.memories.workspace import _git


def test_references_include_changed_prose_and_new_mappings_but_not_untouched_citations(
    tmp_path,
):
    _git(tmp_path, "init", "-q")
    page = tmp_path / "knowledge/finance/budget.md"
    page.parent.mkdir(parents=True)
    evidence = tmp_path / "notes/user/evidence.md"
    evidence.parent.mkdir(parents=True)
    evidence.write_text("first source\nsecond source\nthird source\n")
    sources = [
        WikiSource(
            path="notes/user/evidence.md", line_start=i, line_end=i, label=f"Source {i}"
        )
        for i in range(1, 4)
    ]

    def publish(body, refs=sources):
        page.write_text(
            encode_page(
                WikiMetadata(
                    id="finance/budget", title="Budget", summary="Budget", sources=refs
                ),
                body,
            )
        )
        _git(tmp_path, "add", ".")
        _git(tmp_path, "commit", "-qm", "Update")
        return _git(tmp_path, "rev-parse", "HEAD").decode().strip()

    first = publish("Unchanged [cite:1]\n\nOriginal [cite:2]\n")
    current = publish("Unchanged [cite:1]\n\nUpdated [cite:2]\n\nNew [cite:3]\n")
    refs = published_revision_changes(tmp_path, current)[0]["references"]
    assert [r["citation"] for r in refs] == [2, 3]
    assert not any(r["added"] for r in refs)  # existing evidence can be cited again
    assert [
        r["citation"]
        for r in published_revision_changes(tmp_path, first)[0]["references"]
    ] == [1, 2]
    evidence.write_text("later unrelated content\n")
    publish("Another update [cite:1]\n")
    assert (
        published_revision_source(tmp_path, current, "finance/budget", 2)["content"]
        == "second source"
    )
    assert (
        published_revision_source(tmp_path, current, "finance/budget", 3)[
            "start_line_number"
        ]
        == 3
    )
    snapshot = published_revision_changes(tmp_path, current)[0]
    assert (
        snapshot["body_after"]
        == "Unchanged [cite:1]\n\nUpdated [cite:2]\n\nNew [cite:3]"
    )
    assert snapshot["body_before"] == "Unchanged [cite:1]\n\nOriginal [cite:2]"
    assert snapshot["sources_before"] == [s.model_dump() for s in sources]
    assert snapshot["sources_after"] == [s.model_dump() for s in sources]
    assert (
        published_revision_source(tmp_path, current, "finance/budget", 1)["content"]
        == "first source"
    )
    for topic, citation in [
        ("finance/budget", 4),
        ("finance/other", 2),
        ("../private", 2),
    ]:
        with pytest.raises(ValueError):
            published_revision_source(tmp_path, current, topic, citation)

    evidence.write_text("first source\nnew second source\nthird source\n")
    mapped = publish("Another update [cite:1]\n", [sources[1]])
    assert published_revision_changes(tmp_path, mapped)[0]["references"] == [
        {**sources[1].model_dump(), "citation": 1, "added": False}
    ]


def test_deleted_topic_has_no_new_references_and_missing_evidence_does_not_fall_back(
    tmp_path,
):
    _git(tmp_path, "init", "-q")
    page = tmp_path / "knowledge/finance/budget.md"
    page.parent.mkdir(parents=True)
    source = WikiSource(
        path="notes/user/missing.md", line_start=1, line_end=1, label="Missing"
    )
    page.write_text(
        encode_page(
            WikiMetadata(
                id="finance/budget", title="Budget", summary="Budget", sources=[source]
            ),
            "Fact [cite:1]",
        )
    )
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "Added")
    commit = _git(tmp_path, "rev-parse", "HEAD").decode().strip()
    with pytest.raises(ValueError, match="unavailable"):
        published_revision_source(tmp_path, commit, "finance/budget", 1)
    page.unlink()
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "Deleted")
    commit = _git(tmp_path, "rev-parse", "HEAD").decode().strip()
    change = published_revision_changes(tmp_path, commit)[0]
    assert change["kind"] == "deleted" and change["references"] == []
    assert change["body_after"] is None
    assert change["sources_after"] == []


@pytest.mark.asyncio
async def test_notification_source_requires_actor_owned_visible_notification(
    monkeypatch, tmp_path
):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from unittest.mock import Mock

    from fastapi import HTTPException

    from vestry.memories import publication
    from vestry.presentation.dependencies import providers
    from vestry.presentation.routers import notifications

    revision = "a" * 40

    async def fetchval(query, actor, notification_id):
        assert "user_id=$1" in query and "deleted_at IS NULL" in query
        assert "category='memory'" in query
        return (
            f"memory:{revision}" if actor == "owner" and notification_id == 7 else None
        )

    @asynccontextmanager
    async def connection():
        yield SimpleNamespace(fetchval=fetchval)

    monkeypatch.setattr(
        notifications,
        "get_runtime_store",
        lambda: SimpleNamespace(_connection=connection),
    )
    monkeypatch.setattr(
        providers,
        "get_memories",
        lambda: SimpleNamespace(home=lambda actor: tmp_path / actor),
    )
    read = Mock(
        return_value={
            "content": "original",
            "path": "notes/user/a.md",
            "start_line_number": 1,
            "truncated": False,
        }
    )
    monkeypatch.setattr(publication, "published_revision_source", read)
    result = await notifications.notification_memory_source(
        7, "finance/budget", 2, SimpleNamespace(actor="owner")
    )
    assert result["content"] == "original"
    read.assert_called_once_with(
        tmp_path / "owner/memories", revision, "finance/budget", 2
    )
    for actor, notification_id in [("other", 7), ("owner", 8)]:
        with pytest.raises(HTTPException) as denied:
            await notifications.notification_memory_source(
                notification_id, "finance/budget", 2, SimpleNamespace(actor=actor)
            )
        assert denied.value.status_code == 404
    assert read.call_count == 1
