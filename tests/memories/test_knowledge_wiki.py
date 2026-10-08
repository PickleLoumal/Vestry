"""Maintained subjects, source edges, deletion and publishing on real files."""

import asyncio
from types import SimpleNamespace

import pytest

from vestry.memories import wiki
from vestry.memories.config import MemoryConfig
from vestry.memories.contracts import ReadArguments, SearchArguments
from vestry.memories.local import LocalMemories
from vestry.memories.service import Memories
from vestry.memories.workspace import (
    ensure_layout,
    migrate_workspace,
    validate_artifacts,
)


def write(root, title, group="topics", body=None):
    return wiki.save_page(
        root,
        wiki.WikiWrite(title=title, summary=title, group=group, body=body or title),
    )


def test_many_independent_subjects_and_bidirectional_links(tmp_path):
    ensure_layout(tmp_path)
    person = write(tmp_path, "江佳骏", "entities")
    project = write(
        tmp_path, "Research", "projects", f"Research with [[{person.id}|江佳骏]]."
    )
    preference = write(
        tmp_path,
        "Readable evidence",
        "preferences",
        f"Used in [[{project.id}|Research]].",
    )
    domain = write(tmp_path, "Semiconductor cycle", "industry-research")
    assert len(wiki.pages(tmp_path)) == 4
    assert wiki.page(tmp_path, person.id).backlinks == [project.id]
    assert wiki.page(tmp_path, project.id).backlinks == [preference.id]
    assert wiki.page(tmp_path, domain.id).links == []
    validate_artifacts(tmp_path)


def test_index_links_can_be_read_without_search_or_path_translation(tmp_path):
    import re

    ensure_layout(tmp_path)
    topic = write(tmp_path, "Settlement terms", "projects", "Payment on the 25th.")
    index = (tmp_path / "memory_summary.md").read_text()
    (path,) = re.findall(r"\]\((knowledge/[^)]+)\)", index)
    result = LocalMemories(tmp_path).read(ReadArguments(path=path))
    assert result["path"] == f"knowledge/{topic.id}.md"
    assert topic.body in result["content"]


def test_topic_edit_and_forget_need_no_hash_or_revision_handshake(tmp_path):
    ensure_layout(tmp_path)
    original = write(tmp_path, "Test project", "projects", "Old marker")
    read = LocalMemories(tmp_path).read(
        ReadArguments(
            path=f"knowledge/{original.id}.md",
            line_offset=2,
            max_lines=1,
        )
    )
    assert "revision" not in read
    updated = wiki.save_page(
        tmp_path,
        wiki.WikiWrite(
            title=original.title,
            summary="New marker",
            group="projects",
            body="New marker",
        ),
        original.id,
    )
    assert updated.body.startswith("New marker")
    assert "Old marker" not in updated.body
    wiki.delete_page(tmp_path, updated.id)
    assert not wiki.pages(tmp_path)


def test_edit_replaces_effective_claim_and_history_is_not_default_search(tmp_path):
    ensure_layout(tmp_path)
    original = write(tmp_path, "Person", "entities", "Wrong name: 蒋家骏")
    wiki.save_page(
        tmp_path,
        wiki.WikiWrite(
            title="Person",
            summary="Correct name",
            group="entities",
            body="Correct name: 江佳骏",
        ),
        original.id,
    )
    files = LocalMemories(tmp_path)
    assert not files.search(SearchArguments(queries=["蒋家骏"]))["matches"]
    assert files.search(SearchArguments(queries=["江佳骏"]))["matches"]
    assert files.search(SearchArguments(path="notes/user", queries=["蒋家骏"]))[
        "matches"
    ]
    assert any(
        s.path.startswith("notes/user/")
        for s in wiki.page(tmp_path, original.id).sources
    )


def test_regrouping_a_topic_moves_its_links_without_another_registry(tmp_path):
    ensure_layout(tmp_path)
    original = write(tmp_path, "Person", "entities")
    linked = write(tmp_path, "Project", "projects", f"Works with [[{original.id}]].")
    moved = wiki.save_page(
        tmp_path,
        wiki.WikiWrite(
            title=original.title,
            summary=original.summary,
            group="people",
            body=original.body,
        ),
        original.id,
    )
    assert moved.id == "people/person"
    assert moved.backlinks == [linked.id]
    assert wiki.page(tmp_path, linked.id).links == [moved.id]
    assert not wiki.page_path(tmp_path, original.id).exists()
    validate_artifacts(tmp_path)


def test_deleted_source_is_removed_but_selection_limit_does_not_erase_history(tmp_path):
    from vestry.memories.workspace import sync_summaries

    ensure_layout(tmp_path)
    for thread_id in ("kept", "deleted"):
        (tmp_path / "sessions" / f"{thread_id}.jsonl").write_text("Source\n")
        (tmp_path / "notes/sessions" / f"{thread_id}.md").write_text("Hint\n")
    sync_summaries(tmp_path, [], enabled_threads={"kept": {}})
    assert (tmp_path / "sessions/kept.jsonl").exists()
    assert not (tmp_path / "sessions/deleted.jsonl").exists()
    assert not (tmp_path / "notes/sessions/deleted.md").exists()


def test_undo_delete_preserves_sources_links_and_later_edits(tmp_path):
    ensure_layout(tmp_path)
    original = write(tmp_path, "Person", "entities")
    linked = write(
        tmp_path, "Project", "projects", f"Works with [[{original.id}|Person]]."
    )
    edited = write(tmp_path, "Other", "projects", f"Knows [[{original.id}|Person]].")
    snapshot = wiki.delete_page(tmp_path, original.id)
    wiki.save_page(
        tmp_path,
        wiki.WikiWrite(
            title=edited.title,
            summary=edited.summary,
            group="projects",
            body="Later edit",
        ),
        edited.id,
    )
    restored = wiki.restore_page(tmp_path, snapshot)
    assert restored.body == original.body
    assert restored.sources == original.sources
    assert original.id not in wiki.read_control(tmp_path)["deleted"]
    assert wiki.page(tmp_path, linked.id).links == [original.id]
    assert "Later edit" in wiki.page(tmp_path, edited.id).body
    validate_artifacts(tmp_path)
    with pytest.raises(wiki.WikiConflict):
        wiki.restore_page(tmp_path, snapshot)


def test_forget_removes_links_and_prevents_recreation(tmp_path):
    ensure_layout(tmp_path)
    original = write(tmp_path, "Person", "entities")
    linked = write(
        tmp_path, "Project", "projects", f"Works with [[{original.id}|Person]]."
    )
    wiki.delete_page(tmp_path, original.id)
    assert wiki.page(tmp_path, linked.id).links == []
    assert "Person" in wiki.page(tmp_path, linked.id).body
    controls = wiki.read_control(tmp_path)
    path = wiki.page_path(tmp_path, original.id)
    path.write_text(
        wiki.encode_page(
            wiki.WikiMetadata(
                **original.model_dump(include=set(wiki.WikiMetadata.model_fields))
            ),
            original.body,
        )
    )
    wiki.enforce_controls(tmp_path, controls)
    assert not path.exists(), "Background generation cannot reverse a forget request"
    restored = write(tmp_path, "Person", "entities", "New explicit user statement")
    assert restored.body.startswith("New explicit user statement")
    assert restored.id not in wiki.read_control(tmp_path)["deleted"]
    validate_artifacts(tmp_path)


def test_duplicate_destination_rejects_but_pending_navigation_does_not_block(tmp_path):
    ensure_layout(tmp_path)
    write(tmp_path, "Person")
    with pytest.raises(wiki.WikiConflict, match="already exists"):
        write(tmp_path, "Person")
    write(tmp_path, "Broken", body="[[projects/missing|Missing]]")
    validate_artifacts(tmp_path)
    assert wiki.page(tmp_path, "topics/broken").links == []


def test_source_ranges_and_generated_citations_are_verified(tmp_path):
    ensure_layout(tmp_path)
    target = tmp_path / "knowledge/concepts/example.md"
    target.parent.mkdir(parents=True)
    meta = wiki.WikiMetadata(
        id="concepts/example", title="Concept", summary="A concept"
    )
    target.write_text(wiki.encode_page(meta, "A claim."))
    with pytest.raises(ValueError, match="requires evidence"):
        wiki.validate_wiki(tmp_path)
    (tmp_path / "sessions/source.jsonl").write_text("Evidence\n")
    meta.sources = [
        wiki.WikiSource(
            path="sessions/source.jsonl", line_start=1, line_end=2, label="Source"
        )
    ]
    target.write_text(wiki.encode_page(meta, "A claim. [cite:1]"))
    with pytest.raises(ValueError, match="unresolved evidence"):
        wiki.validate_wiki(tmp_path)


def test_migration_keeps_inputs_but_retires_conversation_cards(tmp_path):
    (tmp_path / "rollout_summaries").mkdir()
    (tmp_path / "rollout_summaries/old.md").write_text("Old task recap")
    (tmp_path / "memory_summary.md").write_text("v1\nOld profile")
    migrate_workspace(tmp_path)
    assert not (tmp_path / "rollout_summaries").exists()
    assert not (tmp_path / "memory_summary.md").exists()
    assert (tmp_path / "notes/sessions/old.md").read_text() == "Old task recap"
    assert (tmp_path / "notes/legacy-overview.md").read_text() == "v1\nOld profile"


@pytest.mark.asyncio
async def test_actor_scope_and_foreground_edits_publish_without_model(tmp_path):
    service = Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )
    request = wiki.WikiWrite(
        title="Human knowledge",
        summary="A clear preference",
        group="preferences",
        body="Use readable Chinese.",
    )
    saved = await service.edit_page("alice", request)
    assert len(wiki.pages(service.files("alice").root)) == 1
    assert not wiki.pages(service.files("bob").root)
    prefs = wiki.WikiPreferences(learn_from_conversations=False, use_in_answers=False)
    await service.edit_page("alice", None, preferences=prefs)
    assert service.context("alice") == []
    service.start("alice", "thread")
    assert not service._tasks
    await service.edit_page("alice", None, page_id=saved.id)
    assert not wiki.pages(service.files("alice").root)


def test_ablation_no_fixed_ontology_no_backlink_store_no_page_lock(tmp_path):
    ensure_layout(tmp_path)
    original = write(tmp_path, "Custom topic", "custom-domain")
    text = wiki.page_path(tmp_path, original.id).read_text()
    assert "backlinks" not in text
    assert "edits" not in wiki.read_control(tmp_path)
    # Later synthesis can update a human-edited page without an override registry.
    meta, _ = wiki.decode_page(text)
    wiki.page_path(tmp_path, original.id).write_text(
        wiki.encode_page(meta, "Later context [cite:1]")
    )
    wiki.enforce_controls(tmp_path, wiki.read_control(tmp_path))
    assert wiki.page(tmp_path, original.id).body == "Later context [cite:1]"


@pytest.mark.asyncio
async def test_semantic_review_rejects_unsupported_changed_knowledge(tmp_path):
    from vestry.infrastructure.clients.responses_types import (
        ResponseAssistantMessageDelta,
        ResponseCompleted,
    )
    from vestry.memories.verification import verify_knowledge

    ensure_layout(tmp_path)
    saved = write(tmp_path, "A topic")
    organization = wiki.WikiOrganization(
        id="review-test", stage="reviewing", progress=50
    )

    class Client:
        async def create(self, **_kwargs):
            async def stream():
                yield ResponseAssistantMessageDelta(
                    "review",
                    "final_answer",
                    '{"commentary":"发现主题中有一处表述与来源不一致。",'
                    '"supported":false,"issues":["A claim contradicts its source"]}',
                    0,
                )
                yield ResponseCompleted("review", {})

            return stream()

    with pytest.raises(ValueError, match="contradicts"):
        await verify_knowledge(
            root=tmp_path,
            pages=[saved],
            client=Client(),
            model="test",
            organization=organization,
        )
    assert organization.model_responses == 1
    assert organization.updated_at is not None
    assert organization.progress == 50
    assert organization.commentary == "发现主题中有一处表述与来源不一致。"


def test_memory_git_preserves_revisions_instead_of_resetting_history(tmp_path):
    import subprocess

    from vestry.memories.workspace import reset_baseline, workspace_diff

    ensure_layout(tmp_path)
    write(tmp_path, "A topic")
    reset_baseline(tmp_path)
    write(tmp_path, "Another topic")
    reset_baseline(tmp_path)
    count = subprocess.check_output(
        ["git", "-C", str(tmp_path), "rev-list", "--count", "HEAD"], text=True
    )
    assert count.strip() == "2"
    assert workspace_diff(tmp_path)[0] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["close", "reset"])
async def test_organization_returns_accepted_and_shutdown_cancels_owned_work(
    tmp_path, monkeypatch, action
):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from vestry.presentation.dependencies import get_current_user, providers
    from vestry.presentation.routers.memory import router

    service = Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )
    started, stopped = asyncio.Event(), asyncio.Event()

    async def organize(*_args, **_kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    monkeypatch.setattr(service, "organize", organize)
    monkeypatch.setattr(providers, "get_memories", lambda: service)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="alice")
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await asyncio.wait_for(
            client.post("/memory/knowledge/rebuild", headers={"x-vestry-user": "1"}), 1
        )
        catalog = (await client.get("/memory/knowledge")).json()
        repeated = await client.post(
            "/memory/knowledge/rebuild", headers={"x-vestry-user": "1"}
        )
    assert response.status_code == 202
    assert response.json() == service.organization("alice").model_dump()
    assert response.json()["stage"] == "queued"
    assert response.json()["progress"] is None
    assert response.json()["model_responses"] == 0
    assert response.json()["started_at"] is None
    assert repeated.json()["id"] == response.json()["id"]
    assert catalog["state"] == "updating"
    assert catalog["organization"] == response.json()
    await started.wait()
    service.start("alice", "background-trigger")
    assert set(service._tasks) == {("alice", "knowledge-organization")}
    if action == "reset":
        await service.reset("alice")
    else:
        await service.close()
    assert stopped.is_set()
    if action == "reset":
        assert service.organization("alice") is None
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            catalog = (await client.get("/memory/knowledge")).json()
        assert catalog["state"] == "empty"
        assert catalog["pages"] == []
        assert service.store("alice").status()["output_count"] == 0
    else:
        assert service.organization("alice").stage == "cancelled"


@pytest.mark.asyncio
async def test_organization_startup_failure_does_not_leave_waiting(
    tmp_path, monkeypatch
):
    service = Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )

    async def unavailable(*_args, **_kwargs):
        raise RuntimeError("Runtime unavailable before the lease was claimed")

    monkeypatch.setattr(service, "organize", unavailable)
    organization = service.schedule_consolidation("alice")
    task = service._tasks[("alice", "knowledge-organization")]
    with pytest.raises(RuntimeError, match="Runtime unavailable"):
        await task
    assert organization.stage == "failed"
    assert organization.detail == "Could not start the memory update"
    assert organization.started_at is None
    assert organization.updated_at is not None
    assert not service._tasks
