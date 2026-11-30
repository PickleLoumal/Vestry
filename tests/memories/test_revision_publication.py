"""Behavior at the durable ref, source cursor and concurrent edit boundaries."""

import asyncio
from types import SimpleNamespace

import pytest

from vestry.memories import publication, wiki
from vestry.memories.config import MemoryConfig
from vestry.memories.contracts import ReadArguments
from vestry.memories.service import Memories
from vestry.memories.store import STAGE1, MemoryStore


def test_manual_extraction_retries_failed_source_without_resetting_completed_sources(
    tmp_path,
):
    store = MemoryStore(tmp_path / "memory.sqlite", clock=lambda: 100)
    claim = store.claim_stage1("thread", "worker", 1, max_running_jobs=2)
    assert store.fail_stage1("thread", claim.ownership_token, "provider unavailable")
    assert (
        store.claim_stage1("thread", "worker", 1, max_running_jobs=2).status
        == "skipped_retry_backoff"
    )
    with store.transaction() as db:
        db.execute("UPDATE jobs SET retry_remaining=0 WHERE kind=?", (STAGE1,))
    claim = store.claim_stage1(
        "thread", "manual", 1, max_running_jobs=8, user_requested=True
    )
    assert claim.status == "claimed"
    assert (
        store.claim_stage1(
            "thread", "duplicate", 1, max_running_jobs=8, user_requested=True
        ).status
        == "skipped_running"
    )
    assert store.finish_stage1("thread", claim.ownership_token, 1, summary="", slug="")
    assert (
        store.claim_stage1(
            "thread", "manual", 1, max_running_jobs=8, user_requested=True
        ).status
        == "skipped_up_to_date"
    )
    assert (
        store.claim_stage1(
            "thread", "manual", 2, max_running_jobs=8, user_requested=True
        ).status
        == "claimed"
    )


def request(title="Writing", body="The user prefers concise prose."):
    return wiki.WikiWrite(title=title, summary=title, group="preferences", body=body)


@pytest.fixture
def service(tmp_path):
    return Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )


@pytest.mark.asyncio
async def test_edit_tools_keep_their_published_diff_out_of_model_context(service):
    from vestry.memories.tools import memory_tools
    from vestry.orchestrator.runtime_context import set_runtime_identity

    tools = {tool.name: tool for tool in memory_tools(service)}
    save = tools["memories_save_page"]
    delete = tools["memories_delete_page"]
    with set_runtime_identity(user_id="actor", session_id="thread"):
        created = await save.custom_handler(
            request(body="Original preference.").model_dump()
        )
        assert created["changes"][0]["kind"] == "added"
        edited = await save.custom_handler(
            {
                **request(body="Corrected preference.").model_dump(),
                "page_id": created["id"],
            }
        )
        change = edited["changes"][0]
        assert change["id"] == created["id"]
        assert change["kind"] == "updated"
        assert "-Original preference." in change["diff"]
        assert "+Corrected preference." in change["diff"]
        assert "Original preference." in change["body_before"]
        assert "Corrected preference." in change["body_after"]
        assert "changes" not in save.results.model_projector(edited)
        citation = edited["citation"]
        raw = service.files("actor").read(ReadArguments(path=citation["path"]))[
            "content"
        ]
        assert (
            "\n".join(
                raw.splitlines()[citation["line_start"] - 1 : citation["line_end"]]
            ).strip()
            == edited["body"]
        )
        assert save.results.model_projector(edited)["body"].startswith(
            f"L{citation['line_start']}: Corrected preference."
        )
        removed = await delete.custom_handler({"page_id": created["id"]})
        assert removed["title"] == created["title"]
        assert removed["changes"][0]["kind"] == "deleted"
        assert "-Corrected preference." in removed["changes"][0]["diff"]
        assert "changes" not in delete.results.model_projector(removed)
        # Replay uses the captured revision even after the page is deleted.
        assert edited["changes"] == [change]
        assert change["kind"] == "updated"


@pytest.mark.asyncio
async def test_read_pins_revision_and_untouched_blobs_are_reused(service):
    page = await service.edit_page("actor", request())
    untouched = await service.edit_page(
        "actor", request("Language", "The user writes in Chinese.")
    )
    repository = service.home("actor") / "memories"
    before = publication.entries(repository)
    old = service.files("actor")
    old_stamp = wiki.page(old.root, untouched.id).updated_at
    await service.edit_page(
        "actor", request(body="The user prefers detailed prose."), page_id=page.id
    )
    assert (
        "concise" in old.read(ReadArguments(path=f"knowledge/{page.id}.md"))["content"]
    )
    assert (
        "detailed"
        in service.files("actor").read(ReadArguments(path=f"knowledge/{page.id}.md"))[
            "content"
        ]
    )
    assert (
        before[f"knowledge/{untouched.id}.md"]
        == publication.entries(repository)[f"knowledge/{untouched.id}.md"]
    )
    assert wiki.page(service.files("actor").root, untouched.id).updated_at == old_stamp


@pytest.mark.asyncio
async def test_background_lease_cannot_block_foreground(service):
    claim = service.store("actor").claim_phase2("background")
    page = await asyncio.wait_for(service.edit_page("actor", request()), 5)
    assert page.title == "Writing"
    assert service.store("actor").heartbeat_phase2(claim.ownership_token)


@pytest.mark.asyncio
async def test_disjoint_writes_merge_but_overlap_and_forgetting_reject(
    service, tmp_path
):
    page = await service.edit_page("actor", request())
    repository = service.home("actor") / "memories"
    staged = tmp_path / "candidate"
    base = publication.checkout(repository, staged)
    wiki.save_page(staged, request("Background"))
    await service.edit_page("actor", request("Foreground"))
    publication.publish(repository, staged, base)
    assert {p.title for p in wiki.pages(service.files("actor").root)} == {
        "Writing",
        "Background",
        "Foreground",
    }
    overlap = tmp_path / "overlap"
    base = publication.checkout(repository, overlap)
    wiki.save_page(overlap, request(body="Stale background body"), page.id)
    await service.edit_page(
        "actor", request(body="Latest human correction"), page_id=page.id
    )
    with pytest.raises(publication.PublicationConflict, match="writing"):
        publication.publish(repository, overlap, base)
    await service.edit_page("actor", None, page_id=page.id)
    with pytest.raises(publication.PublicationConflict):
        publication.publish(repository, overlap, base)
    assert page.id not in {p.id for p in wiki.pages(service.files("actor").root)}


@pytest.mark.asyncio
async def test_linked_pages_publish_individually_and_resolve_after_target_publication(
    service, tmp_path
):
    repository = service.home("actor") / "memories"
    repository.parent.mkdir(parents=True)
    staged = tmp_path / "candidate"
    base = publication.checkout(repository, staged)
    wiki.save_page(staged, request("Writing", "Uses [[preferences/language|Chinese]]."))
    wiki.save_page(
        staged, request("Language", "Shapes [[preferences/writing|writing]].")
    )
    assert not wiki.pages(service.files("actor").root)
    publication.publish(
        repository,
        staged,
        base,
        paths={
            "knowledge/preferences/writing.md",
            *(
                source.path
                for source in wiki.page(staged, "preferences/writing").sources
            ),
        },
    )
    first = wiki.pages(service.files("actor").root)
    assert len(first) == 1
    assert first[0].links == []
    publication.publish(
        repository,
        staged,
        base,
        paths={
            "knowledge/preferences/language.md",
            *(
                source.path
                for source in wiki.page(staged, "preferences/language").sources
            ),
        },
    )
    final = wiki.pages(service.files("actor").root)
    assert len(final) == 2
    assert wiki.page(service.files("actor").root, "preferences/writing").links == [
        "preferences/language"
    ]
    assert wiki.page(service.files("actor").root, "preferences/language").backlinks == [
        "preferences/writing"
    ]


def test_source_cursor_is_per_version_and_recovers_from_published_manifest(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite")
    for thread in ("first", "second"):
        claim = store.claim_stage1(thread, "worker", 10, max_running_jobs=2)
        store.finish_stage1(
            thread,
            claim.ownership_token,
            10,
            summary="Durable preference",
            slug="preference",
        )
    enabled = {"first": {}, "second": {}}
    first = store.phase2_inputs(limit=1, enabled_threads=enabled)
    claim = store.claim_phase2("worker")
    assert store.finish_phase2(claim.ownership_token, claim.input_watermark, first)
    assert [
        r["thread_id"] for r in store.phase2_inputs(limit=1, enabled_threads=enabled)
    ] == ["second"]
    store.acknowledge_sources({"first": 10, "second": 10})
    assert store.phase2_inputs(limit=10, enabled_threads=enabled) == []
    claim = store.claim_stage1("first", "worker", 11, max_running_jobs=2)
    store.finish_stage1(
        "first",
        claim.ownership_token,
        11,
        summary="Corrected preference",
        slug="preference",
    )
    store.acknowledge_sources({"first": 10, "second": 10})
    assert [
        (r["thread_id"], r["source_updated_at"])
        for r in store.phase2_inputs(limit=10, enabled_threads=enabled)
    ] == [("first", 11)]


@pytest.mark.asyncio
async def test_crash_before_and_after_ref_update(service, tmp_path, monkeypatch):
    page = await service.edit_page("actor", request())
    repository = service.home("actor") / "memories"
    staged = tmp_path / "candidate"
    base = publication.checkout(repository, staged)
    wiki.save_page(staged, request(body="Reviewed new prose"), page.id)
    publication.mark_sources(
        staged,
        [{"thread_id": "thread", "source_updated_at": 42}],
        {"thread": {}},
        content_version=1,
    )
    original = publication._git

    def crash(root, *args, **_kwargs):
        if root == repository and args[:2] == ("update-ref", "HEAD"):
            raise OSError("process died before ref update")
        return original(root, *args, **_kwargs)

    monkeypatch.setattr(publication, "_git", crash)
    with pytest.raises(OSError):
        publication.publish(repository, staged, base)
    assert "concise" in wiki.page(service.files("actor").root, page.id).body
    monkeypatch.setattr(publication, "_git", original)
    publication.publish(repository, staged, base)
    # Simulate process exit before any SQLite acknowledgement. Reopen from Git.
    reopened = Memories(
        root=service.root,
        runtime=None,
        control=None,
        providers=None,
        config=MemoryConfig(),
    )
    assert "Reviewed new prose" in wiki.page(reopened.files("actor").root, page.id).body
    assert publication.progress(reopened.files("actor").root)["sources"] == {
        "thread": 42
    }


@pytest.mark.asyncio
async def test_evidence_is_loaded_only_on_request_and_is_actor_scoped(service):
    page = await service.edit_page("actor", request())
    view = service.files("actor")
    source = page.sources[0].path
    assert not (view.root / source).exists()
    assert "concise" in view.read(ReadArguments(path=source))["content"]
    with pytest.raises(FileNotFoundError):
        service.files("other").read(ReadArguments(path=source))
    with pytest.raises(ValueError):
        view.read(ReadArguments(path="../memories.sqlite"))


@pytest.mark.asyncio
async def test_manual_organize_extracts_sources_before_consolidating(
    service, monkeypatch
):
    calls = []
    row = {"thread_id": "new-conversation", "source_updated_at": 5}

    async def enabled_threads(**_kwargs):
        # A manual full scan must include older, archived and newly active
        # sources when their memory permission remains enabled.
        assert not _kwargs
        return {"new-conversation": row}

    monkeypatch.setattr(
        service, "history", lambda _: SimpleNamespace(enabled_threads=enabled_threads)
    )

    async def extract(actor, source, token, **_kwargs):
        calls.append("extract")
        service.store(actor).finish_stage1(
            source["thread_id"],
            token,
            5,
            summary="A durable preference",
            slug="preference",
        )

    async def consolidate(actor, *, organization, **_kwargs):
        assert calls == ["extract"]
        assert service.store(actor).phase2_inputs(
            limit=1, enabled_threads={"new-conversation": {}}
        )
        calls.append("consolidate")
        organization.stage = "completed"
        return "succeeded"

    monkeypatch.setattr(service, "_extract", extract)
    monkeypatch.setattr(service, "consolidate", consolidate)
    assert (await service.start_organization("actor")).stage == "completed"
    assert calls == ["extract", "consolidate"]


@pytest.mark.asyncio
async def test_empty_manual_organize_has_truthful_result_and_no_model_call(
    service, monkeypatch
):
    async def enabled_threads(**_kwargs):
        return {}

    monkeypatch.setattr(
        service, "history", lambda _: SimpleNamespace(enabled_threads=enabled_threads)
    )
    status = await service.start_organization("actor")
    assert status.stage == "completed"
    assert status.model_responses == 0
    assert status.detail == "No new conversation details to organize"
    assert not wiki.pages(service.files("actor").root)


@pytest.mark.asyncio
async def test_manual_extraction_uses_each_source_version_including_empty_results(
    service, monkeypatch
):
    rows = {
        thread: {"thread_id": thread, "source_updated_at": 1.125}
        for thread in ("durable", "empty")
    }
    extracted = []

    async def enabled_threads(**_kwargs):
        return rows

    async def extract(actor, row, token, **_kwargs):
        extracted.append((row["thread_id"], row["source_updated_at"]))
        service.store(actor).finish_stage1(
            row["thread_id"],
            token,
            row["source_updated_at"],
            summary="A preference" if row["thread_id"] == "durable" else "",
            slug="preference",
        )

    async def consolidate(*_args, organization, **_kwargs):
        organization.stage = "completed"
        return "succeeded"

    monkeypatch.setattr(
        service, "history", lambda _: SimpleNamespace(enabled_threads=enabled_threads)
    )
    monkeypatch.setattr(service, "_extract", extract)
    monkeypatch.setattr(service, "consolidate", consolidate)
    for _ in range(2):
        assert (await service.start_organization("actor")).stage == "completed"
    assert sorted(extracted) == [("durable", 1.125), ("empty", 1.125)]
    rows["empty"]["source_updated_at"] = 1.625
    await service.start_organization("actor")
    assert extracted[-1] == ("empty", 1.625)
    assert len(extracted) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("manual", [True, False])
async def test_extraction_failure_cannot_report_completed(service, monkeypatch, manual):
    async def enabled_threads(**_kwargs):
        return {"source": {"thread_id": "source", "source_updated_at": 1}}

    async def extract(actor, row, token, **_kwargs):
        service.store(actor).fail_stage1(row["thread_id"], token, "Provider rejected")

    monkeypatch.setattr(
        service, "history", lambda _: SimpleNamespace(enabled_threads=enabled_threads)
    )
    monkeypatch.setattr(service, "_extract", extract)
    if manual:
        status = await service.start_organization("actor")
        assert status.stage == "failed"
        assert status.detail == (
            "Processed available conversations; 1 conversation pending"
        )
    else:
        service._online_user_ids = lambda: ("actor",)
        await service.run_startup("actor", "current")
        # No successful extraction means consolidation never starts. Its status
        # must not be fabricated; the extraction job owns the durable failure.
        assert service.organization("actor") is None
    job = next(
        row for row in service.store("actor").status()["jobs"]
        if row["job_key"] == "source"
    )
    assert job["last_error"] == "Provider rejected"
    assert job["last_success_watermark"] is None
    assert job["status"] != "done"
    assert not wiki.pages(service.files("actor").root)


@pytest.mark.asyncio
async def test_failed_extraction_does_not_block_other_sources(service, monkeypatch):
    rows = {key: {"thread_id": key, "source_updated_at": 1} for key in ("good", "bad")}

    async def enabled_threads(**_kwargs):
        return rows

    async def extract(actor, row, token, **_kwargs):
        store = service.store(actor)
        if row["thread_id"] == "bad":
            store.fail_stage1("bad", token, "Provider rejected")
        else:
            store.finish_stage1(
                "good", token, 1, summary="Concise writing", slug="writing"
            )

    async def consolidate(actor, *, organization, **_kwargs):
        selected = service.store(actor).phase2_inputs(limit=256, enabled_threads=rows)
        assert [row["thread_id"] for row in selected] == ["good"]
        page = await service.edit_page(actor, request())
        organization.updated_topics.append(page.title)
        organization.stage = "completed"
        return "succeeded"

    monkeypatch.setattr(
        service, "history", lambda _: SimpleNamespace(enabled_threads=enabled_threads)
    )
    monkeypatch.setattr(service, "_extract", extract)
    monkeypatch.setattr(service, "consolidate", consolidate)
    status = await service.start_organization("actor")
    assert status.stage == "failed"
    assert status.updated_topics == ["Writing"]
    assert len(wiki.pages(service.files("actor").root)) == 1
    failed = next(
        row
        for row in service.store("actor").status()["jobs"]
        if row["job_key"] == "bad"
    )
    assert failed["last_success_watermark"] is None


@pytest.mark.asyncio
async def test_manual_request_supersedes_background_scan_and_keeps_its_identity(
    service, monkeypatch
):
    entered, released = asyncio.Event(), asyncio.Event()
    service._online_user_ids = lambda: ("actor",)

    async def background(*_args):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            released.set()

    async def enabled_threads(**kwargs):
        assert released.is_set()
        assert kwargs == {}
        return {}

    async def consolidate(_actor, *, organization, **_kwargs):
        assert released.is_set()
        organization.stage = "completed"
        return "succeeded"

    monkeypatch.setattr(service, "run_startup", background)
    monkeypatch.setattr(
        service, "history", lambda _: SimpleNamespace(enabled_threads=enabled_threads)
    )
    monkeypatch.setattr(service, "consolidate", consolidate)
    service.start("actor", "background")
    await entered.wait()
    task = service.start_organization("actor")
    assert service.start_organization("actor") is task
    status = await task
    assert service.organization("actor") is status
    assert status.stage == "completed"
    await service.close()


@pytest.mark.asyncio
async def test_one_corrupt_memory_database_does_not_end_global_maintenance(
    service, monkeypatch
):
    import asyncio
    from unittest.mock import Mock

    owners = ("damaged", "healthy")
    service._online_user_ids = lambda: owners
    service.home("damaged").mkdir(parents=True)
    (service.home("damaged") / "memories.sqlite").write_bytes(
        b"corrupt SQLite database"
    )
    stop = asyncio.Event()
    worked = []

    def start(owner, _thread):
        worked.append(owner)
        if len(worked) == 2:
            stop.set()

    monkeypatch.setattr(service, "start", start)
    log = Mock()
    monkeypatch.setattr("vestry.memories.service.logger", log)
    await asyncio.wait_for(
        service.run_forever(stop=stop, poll_interval_seconds=0.001), 2
    )
    assert worked == ["healthy", "healthy"]
    assert log.exception.call_count == 2


@pytest.mark.asyncio
async def test_memory_backoff_does_not_start_another_consolidation_transaction(
    service, monkeypatch
):
    from unittest.mock import AsyncMock

    store = service.store("actor")
    store.enqueue_consolidation()
    claim = store.claim_phase2("worker")
    assert store.fail_phase2(claim.ownership_token, "storage unavailable")
    monkeypatch.setattr(
        service,
        "history",
        lambda _: SimpleNamespace(enabled_threads=AsyncMock(return_value={})),
    )
    consolidate = AsyncMock()
    monkeypatch.setattr(service, "consolidate", consolidate)
    for _ in range(3):
        await service.run_startup("actor", "maintenance")
    consolidate.assert_not_awaited()
