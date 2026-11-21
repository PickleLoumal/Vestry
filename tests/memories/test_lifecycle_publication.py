"""Memory publication over real temporary files, git baselines and SQLite leases.

The worker is paused/failed at its boundary; no external model or product memory
is used. The complete storage/read path runs rather than mocking file commits.
"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.memories.config import MemoryConfig
from vestry.memories.contracts import ReadArguments
from vestry.memories.service import Memories
from vestry.memories.workspace import prepare_workspace, reset_baseline, workspace_diff

USER = "lifecycle-test-owner"


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True])
async def test_explicit_chat_organization_publishes_without_updates_socket(
    memory, monkeypatch, cancel
):
    from vestry.memories.store import PHASE2
    from vestry.memories.tools import memory_tools
    from vestry.orchestrator.runtime_context import set_runtime_identity

    memory._online_user_ids = lambda: ()
    monkeypatch.setattr(memory, "extract_changes", AsyncMock(return_value=[]))
    entered, finish = asyncio.Event(), asyncio.Event()

    async def worker(*, root, **_kwargs):
        entered.set()
        await finish.wait()
        write_summary(root, "Explicitly updated memory")

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    tool = next(
        tool for tool in memory_tools(memory) if tool.name == "memories_organize"
    )
    with set_runtime_identity(user_id=USER, session_id="chat"):
        call = asyncio.create_task(tool.custom_handler({}))
    try:
        await asyncio.wait_for(entered.wait(), 1)
        assert not call.done()
        assert memory.organization(USER).started_at is not None
        await memory.set_online(USER, False)
        assert not call.done()
        assert (
            "Original memory"
            in (memory.files(USER).root / "memory_summary.md").read_text()
        )
        if cancel:
            job = memory.start_organization(USER)
            call.cancel()
            with pytest.raises(asyncio.CancelledError):
                await call
            assert memory.organization(USER).stage == "organizing"
            assert memory.store(USER).job(PHASE2, "global")["ownership_token"]
            assert memory.start_organization(USER) is job
            finish.set()
            result = (await asyncio.wait_for(job, 5)).model_dump()
        else:
            finish.set()
            result = await asyncio.wait_for(call, 5)
        assert result["stage"] == "completed"
        assert result["updated_topics"] == ["Current memory"]
        assert (
            "Explicitly updated memory"
            in (memory.files(USER).root / "memory_summary.md").read_text()
        )
    finally:
        finish.set()
        await memory.close()
        await asyncio.gather(call, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["sign_in", "connection"])
async def test_explicit_chat_organization_returns_connection_failure_instead_of_queue(
    memory, monkeypatch, failure
):
    import vestry.memories.service as module
    from vestry.memories.store import PHASE2
    from vestry.memories.tools import memory_tools
    from vestry.orchestrator.runtime_context import set_runtime_identity
    from vestry.runtime.online_session import OnlineSessionRequired

    memory._online_user_ids = lambda: ()
    monkeypatch.setattr(memory, "extract_changes", AsyncMock(return_value=[]))

    async def credentials(_owner):
        if failure == "connection":
            raise ConnectionError("Connection unavailable")
        raise OnlineSessionRequired()

    monkeypatch.setattr(module, "load_actor_provider_credentials", credentials)
    tool = next(
        tool for tool in memory_tools(memory) if tool.name == "memories_organize"
    )
    with set_runtime_identity(user_id=USER, session_id="chat"):
        result = await asyncio.wait_for(tool.custom_handler({}), 5)
    assert result["stage"] == "failed"
    assert "connection" in result["detail"]
    assert result["updated_topics"] == []
    assert memory.store(USER).job(PHASE2, "global")["status"] == "error"
    assert (
        "Original memory" in (memory.files(USER).root / "memory_summary.md").read_text()
    )


@pytest.mark.asyncio
async def test_explicit_organization_finishes_publication_conflict_in_same_request(
    memory, monkeypatch
):
    import vestry.memories.service as module

    monkeypatch.setattr(memory, "extract_changes", AsyncMock(return_value=[]))
    original_publish = module.publish
    conflicted = False

    def publish(*args, **kwargs):
        nonlocal conflicted
        if not conflicted and not any(
            path.startswith("knowledge/") for path in kwargs["paths"]
        ):
            conflicted = True
            raise module.PublicationConflict("Source revision changed")
        return original_publish(*args, **kwargs)

    async def worker(*, root, **_kwargs):
        write_summary(root, "Completed after concurrent update")

    monkeypatch.setattr(module, "publish", publish)
    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    result = await asyncio.wait_for(memory.start_organization(USER), 5)
    assert conflicted
    assert result.stage == "completed"
    assert result.updated_topics == ["Current memory"]
    assert (
        "Completed after concurrent update"
        in (memory.files(USER).root / "memory_summary.md").read_text()
    )


@pytest.mark.asyncio
async def test_empty_committed_history_finishes_without_model_call(memory, monkeypatch):
    import vestry.memories.service as module
    from vestry.memories.history import MemoryHistory

    reads = []

    async def records(**kwargs):
        reads.append(kwargs["thread_id"])
        return []

    history = MemoryHistory(
        runtime=None,
        control=SimpleNamespace(protocol_records=records),
        user_id=USER,
        home=memory.home(USER),
    )
    monkeypatch.setattr(memory, "history", lambda _: history)
    credentials = AsyncMock(side_effect=RuntimeError("Credentials unavailable"))
    monkeypatch.setattr(module, "load_actor_provider_credentials", credentials)
    store = memory.store(USER)
    before = store.status()["output_count"]
    claim = store.claim_stage1("empty", "test", 1.5, max_running_jobs=2)
    # The fixture's provider has no create method: an empty-history model call
    # would fail the job, rather than masquerade as successful extraction.
    await memory._extract(
        USER, {"thread_id": "empty", "source_updated_at": 1.5}, claim.ownership_token
    )
    assert reads == ["empty"]
    assert (memory.home(USER) / "rollouts/empty.jsonl").read_text() == ""
    job = next(j for j in store.status()["jobs"] if j["job_key"] == "empty")
    assert job["status"] == "done"
    assert job["last_success_watermark"] == 1.5
    assert store.status()["output_count"] == before
    credentials.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "defect",
    ["unsupported", "malformed", "citation", "interrupted", "early_interrupted"],
)
async def test_one_rejected_topic_does_not_hold_back_an_accepted_page(
    memory, monkeypatch, defect
):
    import vestry.memories.service as module
    from vestry.memories import wiki

    reviewed = []
    organization = wiki.WikiOrganization(id="independent-pages")

    async def worker(**kwargs):
        root = kwargs["root"]
        broken = root / "knowledge/topics/unsupported.md"
        broken.unlink(missing_ok=True)
        write_summary(root, "Reviewed preference")
        meta = wiki.WikiMetadata(
            id="topics/unsupported",
            title="Unsupported topic",
            summary="Unsupported claim",
            sources=[
                wiki.WikiSource(
                    path="sessions/test.jsonl", line_start=1, line_end=1, label="Source"
                )
            ],
        )
        broken.write_text(
            "Malformed front matter"
            if defect == "malformed"
            else wiki.encode_page(
                meta,
                "Unsupported claim [cite:9]"
                if defect == "citation"
                else "Unsupported claim [cite:1]",
            )
        )

    async def review(**kwargs):
        assert len(kwargs["pages"]) == 1
        page = kwargs["pages"][0]
        reviewed.append(page.id)
        if defect == "early_interrupted" and page.id == "topics/current":
            await asyncio.sleep(0.1)
        if page.id == "topics/unsupported":
            if defect == "early_interrupted":
                raise RuntimeError("Provider could not finish the review")

            async def wait_for_publication():
                while True:
                    current = wiki.pages(memory.files(USER).root)
                    if any(
                        p.id == "topics/current" and "Reviewed preference" in p.body
                        for p in current
                    ):
                        return
                    await asyncio.sleep(0.01)

            await asyncio.wait_for(wait_for_publication(), 5)
            if defect == "interrupted":
                raise RuntimeError("Provider could not finish the review")
            raise ValueError("The source does not support this claim")

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    monkeypatch.setattr(module, "verify_knowledge", review)
    assert (
        await memory.consolidate(USER, user_requested=True, organization=organization)
        == "failed"
    )
    assert reviewed.count("topics/current") == 1
    assert (
        "Reviewed preference"
        in wiki.page(memory.files(USER).root, "topics/current").body
    )
    assert all(
        page.id != "topics/unsupported" for page in wiki.pages(memory.files(USER).root)
    )
    assert organization.updated_topics == ["Current memory"]
    assert list(organization.failed_topics) == ["topics/unsupported"]
    assert organization.detail == "Updated 1 topic; 1 still needs review"


@pytest.mark.asyncio
async def test_manual_extraction_retries_invalid_output_and_only_marks_real_success(
    memory, monkeypatch
):
    import vestry.memories.service as module
    from vestry.infrastructure.clients.responses_types import (
        ResponseAssistantMessageDelta,
        ResponseCompleted,
    )
    from vestry.memories.wiki import WikiOrganization

    calls = []

    async def create(**kwargs):
        calls.append(kwargs)

        async def stream():
            text = (
                '{"type":"summary","text":"Wrong fields"}'
                if len(calls) == 1
                else json.dumps(
                    {
                        "rollout_summary": "The user prefers concise prose.",
                        "rollout_slug": "writing",
                        "commentary": "已识别简洁撰写的偏好。",
                    }
                )
            )
            yield ResponseAssistantMessageDelta("extract", "final_answer", text, 0)
            yield ResponseCompleted("extract", {})

        return stream()

    monkeypatch.setattr(
        module,
        "resolve_provider_client",
        lambda *_, **__: (
            SimpleNamespace(create=create),
            SimpleNamespace(provider="deepseek", model="test"),
        ),
    )
    monkeypatch.setattr(
        memory,
        "history",
        lambda _: SimpleNamespace(
            export=AsyncMock(
                return_value=[
                    {
                        "type": "message",
                        "role": "user",
                        "source_line": 2,
                        "content": [
                            {"type": "input_text", "text": "I prefer concise prose."}
                        ],
                    }
                ]
            )
        ),
    )
    rows = {
        "thread": {
            "thread_id": "thread",
            "source_updated_at": 1.5,
            "rollout_path": "sessions/thread.jsonl",
            "cwd": "test",
            "git_branch": None,
        }
    }
    organization = WikiOrganization(id="retry")
    assert await memory.extract_changes(USER, rows, organization=organization) == []
    assert len(calls) == 2
    job = next(
        j for j in memory.store(USER).status()["jobs"] if j["job_key"] == "thread"
    )
    assert job["status"] == "done"
    assert job["last_success_watermark"] == 1.5
    assert organization.commentary == "已识别简洁撰写的偏好。"
    assert await memory.extract_changes(USER, rows, organization=organization) == []
    assert len(calls) == 2


def summary(value):
    return (
        "# Knowledge index\n\n"
        "Open only the pages relevant to the current question. "
        "Follow links and citations when needed.\n\n"
        "## Topics\n\n- [Current memory](knowledge/topics/current.md) — " + value + "\n"
    )


def write_summary(root, value):
    from vestry.memories.wiki import (
        WikiMetadata,
        WikiSource,
        encode_page,
        rebuild_index,
    )

    target = root / "knowledge/topics/current.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    source = root / "sessions/test.jsonl"
    if not source.exists():
        source.write_text("Original fixture evidence\n")
    meta = WikiMetadata(
        id="topics/current",
        title="Current memory",
        summary=value,
        sources=[
            WikiSource(
                path="sessions/test.jsonl",
                line_start=1,
                line_end=1,
                label="Test conversation",
            )
        ],
    )
    target.write_text(encode_page(meta, value + " [cite:1]"))
    rebuild_index(root)


@pytest.fixture
def memory(tmp_path, monkeypatch):
    import vestry.memories.service as module

    async def credentials(_user_id):
        return {}

    monkeypatch.setattr(module, "load_actor_provider_credentials", credentials)

    async def enabled_threads(**kwargs):
        return {} if kwargs.get("candidates") is not None else {"test": {}}

    service = Memories(
        root=tmp_path,
        runtime=None,
        control=None,
        providers=SimpleNamespace(resolve=lambda **_: SimpleNamespace(model_info=None)),
        config=MemoryConfig(),
        parent_policy="disabled",
    )

    async def review(**_kwargs):
        return None

    monkeypatch.setattr(module, "verify_knowledge", review)
    monkeypatch.setattr(
        service, "history", lambda _: SimpleNamespace(enabled_threads=enabled_threads)
    )
    monkeypatch.setattr(
        module,
        "resolve_provider_client",
        lambda *_, **__: (
            object(),
            SimpleNamespace(provider="deepseek", model="lifecycle-test"),
        ),
    )
    root = service.home(USER) / "memories"
    prepare_workspace(root)
    write_summary(root, "Original memory")
    (root / "old-source.md").write_text("Original source")
    reset_baseline(root)
    (root / "incoming.md").write_text("New fixture observation")
    reset_baseline(root)
    return service


@pytest.mark.asyncio
async def test_sandbox_scratch_does_not_enter_evidence_or_publication(
    memory, monkeypatch
):
    import platform

    from vestry.memories import publication
    from vestry.memories.worker import ConsolidationCommands

    if platform.system() != "Darwin":
        pytest.skip("Requires the native macOS sandbox")

    async def worker(**kwargs):
        root = kwargs["root"]
        commands = ConsolidationCommands(root, parent_policy="managed")
        cmd = (
            'printf \'print("temporary helper")\' > "$TMPDIR/scratch.py"; '
            'python "$TMPDIR/scratch.py"'
        )
        try:
            result = await commands.exec(
                {
                    "cmd": cmd,
                    "login": False,
                }
            )
            assert result["exit_code"] == 0
            assert "temporary helper" in result["output"]
        finally:
            await commands.close()
        write_summary(root, "Reviewed knowledge")

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    assert await memory.consolidate(USER, user_requested=True) == "succeeded"
    published = memory.home(USER) / "memories"
    paths = publication.entries(published)
    assert not any(
        "scratch" in name or "memory-command-runtime" in name for name in paths
    )
    assert (
        published / "sessions/test.jsonl"
    ).read_text() == "Original fixture evidence\n"
    assert (
        "Reviewed knowledge"
        in memory.files(USER).read(ReadArguments(path="knowledge/topics/current.md"))[
            "content"
        ]
    )


@pytest.mark.asyncio
async def test_real_source_changes_remain_rejected_with_hash_diagnostics(
    memory, monkeypatch
):
    from vestry.memories import service as module

    failures = []
    monkeypatch.setattr(
        module.logger, "exception", lambda _event, **fields: failures.append(fields)
    )

    async def worker(**kwargs):
        root = kwargs["root"]
        (root / "sessions/test.jsonl").write_text("Changed source\n")
        write_summary(root, "Invalid source replacement")

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    assert await memory.consolidate(USER, user_requested=True) == "failed"
    source_change = next(
        change
        for change in failures[0]["protected_changes"]
        if change["path"] == "sessions/test.jsonl"
    )
    assert source_change["before"] != source_change["after"]
    assert len(source_change["before"]) == len(source_change["after"]) == 40
    assert not failures[0]["controls_changed"]
    published = memory.home(USER) / "memories"
    assert (
        published / "sessions/test.jsonl"
    ).read_text() == "Original fixture evidence\n"
    assert (
        "Original memory"
        in memory.files(USER).read(ReadArguments(path="knowledge/topics/current.md"))[
            "content"
        ]
    )


@pytest.mark.asyncio
async def test_consolidation_is_invisible_until_validated_publication(
    memory, monkeypatch
):
    import vestry.memories.service as module

    published = memory.home(USER) / "memories"
    (published / "sessions/withdrawn.jsonl").write_text("Withdrawn source\n")
    (published / "notes/user").mkdir(parents=True, exist_ok=True)
    (published / "notes/user/correction.md").write_text("A user's correction\n")
    reset_baseline(published)
    written, finish = asyncio.Event(), asyncio.Event()
    from vestry.memories.wiki import WikiOrganization

    organization = WikiOrganization(id="publication-test")
    publish = module.publish

    def publish_at_final_step(*args, **kwargs):
        assert organization.stage == "publishing"
        assert organization.progress is None
        return publish(*args, **kwargs)

    monkeypatch.setattr(module, "publish", publish_at_final_step)

    async def worker(*, root, **_kwargs):
        assert "Original memory" in (root / "knowledge/topics/current.md").read_text()
        assert (root / "sessions/test.jsonl").read_text() == (
            "Original fixture evidence\n"
        )
        assert (root / "notes/user/correction.md").read_text() == (
            "A user's correction\n"
        )
        assert not (root / "sessions/withdrawn.jsonl").exists()
        write_summary(root, "Corrected memory")
        written.set()
        await finish.wait()

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    operation = asyncio.create_task(
        memory.consolidate(USER, user_requested=True, organization=organization)
    )
    try:
        await asyncio.wait_for(written.wait(), 5)
        assert organization.stage == "organizing"
        assert organization.progress is None
        assert memory.files(USER).read(ReadArguments(path="memory_summary.md"))[
            "content"
        ] == summary("Original memory")
        assert memory.files(USER).scoped_path("old-source.md").exists()
        assert not (memory.files(USER).root / "new-source.md").exists()
        assert "Original memory" in str(memory.context(USER))
        finish.set()
        assert await operation == "succeeded"
        assert organization.stage == "completed"
        assert organization.progress == 100
    finally:
        operation.cancel()
        await asyncio.gather(operation, return_exceptions=True)
    assert memory.files(USER).read(ReadArguments(path="memory_summary.md"))[
        "content"
    ] == summary("Corrected memory")
    assert memory.files(USER).scoped_path("old-source.md").exists()
    assert workspace_diff(memory.files(USER).root)[0] == []
    assert memory.store(USER).status()["jobs"][0]["status"] == "done"


@pytest.mark.asyncio
async def test_background_organization_reports_activity_through_the_catalog(
    memory, monkeypatch
):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    import vestry.memories.service as module
    from vestry.presentation.dependencies import get_current_user, providers
    from vestry.presentation.routers.memory import router

    entered, finish = asyncio.Event(), asyncio.Event()

    async def worker(*, root, organization, **_kwargs):
        write_summary(root, "Corrected memory")
        organization.commentary = "正在整理写作偏好。"
        entered.set()
        await finish.wait()

    async def review(*, organization, **_kwargs):
        assert organization.commentary == "正在整理写作偏好。"
        organization.commentary = "写作偏好已与来源核对。"

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    monkeypatch.setattr(module, "verify_knowledge", review)
    monkeypatch.setattr(providers, "get_memories", lambda: memory)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=USER)
    operation = asyncio.create_task(memory.consolidate(USER))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            active = (await client.get("/memory/knowledge")).json()
            assert active["state"] == "updating"
            assert active["organization"]["stage"] == "organizing"
            assert active["organization"]["progress"] is None
            assert active["organization"]["detail"] == "Generating and updating topics"
            assert active["organization"]["started_at"] is not None
            assert active["organization"]["commentary"] == "正在整理写作偏好。"
            finish.set()
            assert await asyncio.wait_for(operation, 5) == "succeeded"
            completed = (await client.get("/memory/knowledge")).json()
            assert completed["state"] == "ready"
            assert completed["organization"]["id"] == active["organization"]["id"]
            assert completed["organization"]["progress"] == 100
            assert completed["organization"]["stage"] == "completed"
            assert completed["organization"]["commentary"] == "写作偏好已与来源核对。"
    finally:
        finish.set()
        await asyncio.gather(operation, return_exceptions=True)


@pytest.mark.asyncio
async def test_open_online_memory_resumes_after_disconnect_without_failed_state(
    memory, monkeypatch
):

    online = [USER]
    memory._online_user_ids = lambda: tuple(online)
    monkeypatch.setattr(memory, "extract_changes", AsyncMock(return_value=[]))
    entered = asyncio.Event()
    calls = []

    async def worker(*, root, **_kwargs):
        calls.append(root)
        write_summary(root, "Corrected memory")
        entered.set()
        if len(calls) == 1:
            await asyncio.Event().wait()

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    memory.store(USER).enqueue_consolidation()
    memory.start(USER, "background-maintenance")
    await asyncio.wait_for(entered.wait(), 5)
    organization = memory.organization(USER)
    online.clear()
    await memory.set_online(USER, False)
    assert organization.stage == "queued"
    job = next(
        j for j in memory.store(USER).status()["jobs"] if j["job_key"] == "global"
    )
    assert job["status"] == "pending"
    assert job["last_error"] is None
    assert job["retry_remaining"] == 3
    assert (memory.files(USER).root / "memory_summary.md").read_text() == summary(
        "Original memory"
    )
    online.append(USER)
    await memory.set_online(USER, True)
    assert set(memory._tasks) == {(USER, "maintenance")}
    await asyncio.wait_for(memory._tasks[(USER, "maintenance")], 5)
    assert memory.organization(USER).stage == "completed"
    assert memory.organization(USER) is not organization
    assert len(calls) == 2
    assert (memory.files(USER).root / "memory_summary.md").read_text() == summary(
        "Corrected memory"
    )
    assert await memory.consolidate(USER) == "skipped_up_to_date"
    assert len(calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["invalid", "exception", "cancel"])
async def test_failed_consolidation_has_no_visible_side_effect_and_can_retry(
    memory, monkeypatch, failure
):
    import vestry.memories.service as module

    written = asyncio.Event()
    from vestry.memories.wiki import WikiOrganization

    organization = WikiOrganization(id="failure-test")

    async def failing_worker(*, root, **_kwargs):
        from vestry.memories.local import LocalMemories

        LocalMemories(root).scoped_path("knowledge/topics/current.md").write_text(
            "Invalid intermediate output"
        )
        written.set()
        if failure == "exception":
            raise RuntimeError("provider stream failed")
        if failure == "cancel":
            await asyncio.Event().wait()

    monkeypatch.setattr("vestry.memories.worker.consolidate", failing_worker)
    operation = asyncio.create_task(
        memory.consolidate(USER, user_requested=True, organization=organization)
    )
    await asyncio.wait_for(written.wait(), 5)
    if failure == "cancel":
        operation.cancel()
        with pytest.raises(asyncio.CancelledError):
            await operation
    else:
        assert await operation == "failed"
    assert organization.stage == ("cancelled" if failure == "cancel" else "failed")
    assert organization.progress is None
    root = memory.files(USER).root
    assert (root / "memory_summary.md").read_text() == summary("Original memory")
    assert (
        memory.files(USER).scoped_path("old-source.md").read_text() == "Original source"
    )

    previous = next(
        job["last_error"]
        for job in memory.store(USER).status()["jobs"]
        if job["kind"] == module.PHASE2
    )

    async def retry_worker(*, root, prompt, **_kwargs):
        if previous:
            assert previous in prompt
        write_summary(root, "Corrected memory")

    monkeypatch.setattr("vestry.memories.worker.consolidate", retry_worker)
    assert (
        await asyncio.wait_for(memory.consolidate(USER, user_requested=True), 5)
        == "succeeded"
    )
    assert (memory.files(USER).root / "memory_summary.md").read_text() == summary(
        "Corrected memory"
    )
    assert memory.store(USER).status()["jobs"][0]["status"] == "done"


@pytest.mark.asyncio
@pytest.mark.parametrize("repair_supported", [True, False])
async def test_source_review_repairs_candidate_before_publication(
    memory, monkeypatch, repair_supported
):
    import vestry.memories.service as module

    calls, reviews = [], []
    original = (memory.files(USER).root / "memory_summary.md").read_text()

    async def worker(*, root, prompt, **_kwargs):
        calls.append((root, prompt))
        write_summary(root, "Corrected fact" if len(calls) > 1 else "Wrong date")

    async def review(**_kwargs):
        reviews.append(True)
        assert (memory.files(USER).root / "memory_summary.md").read_text() == original
        if len(reviews) == 1 or not repair_supported:
            raise ValueError("knowledge source review: snapshot date is unsupported")

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    monkeypatch.setattr(module, "verify_knowledge", review)
    result = await memory.consolidate(USER, user_requested=True)
    assert result == ("succeeded" if repair_supported else "failed")
    assert len(calls) == len(reviews) == 2
    assert calls[0][0] == calls[1][0]
    assert "snapshot date is unsupported" in calls[1][1]
    current = (memory.files(USER).root / "memory_summary.md").read_text()
    assert current == (summary("Corrected fact") if repair_supported else original)


@pytest.mark.asyncio
async def test_lost_lease_cannot_publish_prepared_files(memory, monkeypatch):

    async def worker(*, root, **_kwargs):
        write_summary(root, "Stale worker")
        memory.store(USER).clear()

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    assert await memory.consolidate(USER, user_requested=True) == "failed"
    root = memory.files(USER).root
    assert (root / "memory_summary.md").read_text() == summary("Original memory")


@pytest.mark.asyncio
async def test_sqlite_ack_failure_does_not_roll_back_published_knowledge(
    memory, monkeypatch
):

    calls = []

    async def worker(*, root, **_kwargs):
        calls.append(True)
        write_summary(root, "Corrected memory")

    store = memory.store(USER)
    original = store.finish_phase2
    monkeypatch.setattr(memory, "store", lambda _: store)

    def fail_ack(*_args):
        raise OSError("injected SQLite acknowledgement failure")

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    monkeypatch.setattr(store, "finish_phase2", fail_ack)
    assert await memory.consolidate(USER, user_requested=True) == "failed"
    assert (memory.files(USER).root / "memory_summary.md").read_text() == summary(
        "Corrected memory"
    )
    monkeypatch.setattr(store, "finish_phase2", original)
    assert await memory.consolidate(USER, user_requested=True) == "succeeded"
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_no_new_input_does_not_run_the_generator_again(memory, monkeypatch):

    calls = 0

    async def worker(*, root, **_kwargs):
        nonlocal calls
        calls += 1
        write_summary(root, "Corrected memory")

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    assert await memory.consolidate(USER, user_requested=True) == "succeeded"
    assert await memory.consolidate(USER, user_requested=True) == "succeeded"
    assert calls == 1
    assert (
        memory.files(USER).scoped_path("incoming.md").read_text()
        == "New fixture observation"
    )


def test_explicit_retry_bypasses_failure_backoff_without_stealing_running_lease(
    tmp_path,
):
    from vestry.memories.store import MemoryStore

    store = MemoryStore(tmp_path / "memory.sqlite", clock=lambda: 100000)
    first = store.claim_phase2("background")
    assert store.fail_phase2(first.ownership_token, "failure")
    assert store.claim_phase2("background").status == "skipped_retry_unavailable"
    explicit = store.claim_phase2("edit", user_requested=True)
    assert explicit.status == "claimed"
    assert (
        store.claim_phase2("another edit", user_requested=True).status
        == "skipped_running"
    )


@pytest.mark.asyncio
async def test_concurrent_topic_edits_preserve_both_pages(memory, monkeypatch):
    import threading

    from vestry.memories import wiki

    first_started, finish_first = threading.Event(), threading.Event()
    original = wiki.save_page
    calls = 0

    def save(root, request, page_id=None):
        nonlocal calls
        calls += 1
        if calls == 1:
            first_started.set()
            assert finish_first.wait(5)
        return original(root, request, page_id)

    monkeypatch.setattr(wiki, "save_page", save)
    first = asyncio.create_task(
        memory.edit_page(
            USER,
            wiki.WikiWrite(
                title="First topic",
                summary="First fact",
                group="topics",
                body="First fact",
            ),
        )
    )
    assert await asyncio.to_thread(first_started.wait, 5)
    second = asyncio.create_task(
        memory.edit_page(
            USER,
            wiki.WikiWrite(
                title="Second topic",
                summary="Second fact",
                group="topics",
                body="Second fact",
            ),
        )
    )
    await asyncio.wait_for(asyncio.shield(second), 5)
    assert calls == 2
    finish_first.set()
    try:
        results = await asyncio.wait_for(asyncio.gather(first, second), 5)
        assert {p.title for p in results} == {"First topic", "Second topic"}
    finally:
        finish_first.set()
        first.cancel()
        second.cancel()
        await asyncio.gather(first, second, return_exceptions=True)
    root = memory.files(USER).root
    assert {p.title for p in wiki.pages(root)} == {
        "Current memory",
        "First topic",
        "Second topic",
    }
    assert not (root / "extensions/ad_hoc").exists()


@pytest.mark.asyncio
async def test_cancel_waits_for_workspace_writer_before_releasing_lease(
    memory, monkeypatch
):
    import threading

    import vestry.memories.service as module

    entered, finish = threading.Event(), threading.Event()
    original = module.checkout

    def preparing(*args):
        entered.set()
        finish.wait(5)
        return original(*args)

    monkeypatch.setattr(module, "checkout", preparing)
    operation = asyncio.create_task(memory.consolidate(USER, user_requested=True))
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        operation.cancel()
        await asyncio.sleep(0.05)
        assert not operation.done()
        assert (
            memory.store(USER).claim_phase2("other", user_requested=True).status
            == "skipped_running"
        )
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await operation
    finally:
        finish.set()
        await asyncio.gather(operation, return_exceptions=True)
    assert not list(memory.home(USER).glob(".memory-consolidate-*"))
    assert (
        memory.store(USER).claim_phase2("other", user_requested=True).status
        == "claimed"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["extraction", "consolidation"])
@pytest.mark.parametrize("inherited", [None, {"deepseek": "another-actor-key"}])
async def test_memory_resolves_its_owner_credentials_without_caller_context(
    memory, monkeypatch, phase, inherited
):
    from contextlib import nullcontext

    import vestry.memories.service as module
    from vestry.config import settings
    from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
    from vestry.infrastructure.clients.responses_types import (
        ResponseAssistantMessageDelta,
        ResponseCompleted,
    )
    from vestry.runtime.provider_credentials import (
        provider_credentials_scope,
        resolve_provider_api_key,
    )

    loads, calls, preference_reads = [], [], []
    client = DeepSeekResponsesClient()
    monkeypatch.setattr(settings, "deepseek_api_key", None)

    async def credentials(owner):
        loads.append(owner)
        return {"deepseek": "memory-owner-key"}

    async def create(**_kwargs):
        calls.append(client._require_enabled().api_key)
        await asyncio.sleep(0)
        assert client._require_enabled().api_key == "memory-owner-key"

        async def stream():
            from vestry.infrastructure.ai_usage import current_ai_usage_context

            usage = current_ai_usage_context()
            assert usage.user_id == USER
            assert usage.scenario == "memory_generation"
            assert usage.session_id == "thread"
            assert client._require_enabled().api_key == "memory-owner-key"
            yield ResponseAssistantMessageDelta(
                "extract",
                "final_answer",
                json.dumps({"rollout_summary": "Durable fact", "rollout_slug": "fact"}),
                0,
            )
            yield ResponseCompleted("extract", {})

        return stream()

    async def worker(*, root, **_kwargs):
        calls.append(client._require_enabled().api_key)
        await asyncio.sleep(0)
        assert client._require_enabled().api_key == "memory-owner-key"
        write_summary(root, "Credential-bound memory")

    async def review(**_kwargs):
        assert client._require_enabled().api_key == "memory-owner-key"

    async def preferences(owner):
        preference_reads.append(owner)
        return None

    async def export(_thread):
        return [
            {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": "I prefer concise prose."}],
            }
        ]

    monkeypatch.setattr(module, "load_actor_provider_credentials", credentials)
    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    monkeypatch.setattr(module, "verify_knowledge", review)
    monkeypatch.setattr(client, "create", create)
    monkeypatch.setattr(
        module,
        "resolve_provider_client",
        lambda *_, **__: (
            client,
            SimpleNamespace(provider="deepseek", model="deepseek-flash"),
        ),
    )
    memory.runtime = SimpleNamespace(get_user_model_preferences=preferences)
    history = memory.history(USER)
    history.export = export
    monkeypatch.setattr(memory, "history", lambda _: history)
    caller_scope = (
        provider_credentials_scope(inherited)
        if inherited is not None
        else nullcontext()
    )
    with caller_scope:
        if phase == "extraction":
            claim = memory.store(USER).claim_stage1(
                "thread", "test", 1, max_running_jobs=2
            )
            await memory._extract(
                USER,
                {
                    "thread_id": "thread",
                    "source_updated_at": 1,
                    "rollout_path": "sessions/thread.jsonl",
                    "cwd": "/test",
                    "git_branch": "main",
                },
                claim.ownership_token,
            )
            assert (
                next(
                    job
                    for job in memory.store(USER).status()["jobs"]
                    if job["job_key"] == "thread"
                )["status"]
                == "done"
            )
        else:
            assert await memory.consolidate(USER, user_requested=True) == "succeeded"
        assert resolve_provider_api_key("deepseek") == (
            inherited.get("deepseek") if inherited is not None else None
        )
    assert loads == [USER]
    assert calls == ["memory-owner-key"]
    assert preference_reads == []


@pytest.mark.asyncio
async def test_memory_with_no_actor_key_does_not_use_caller_or_deployment_key(
    memory, monkeypatch
):
    from vestry.config import settings
    from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
    from vestry.runtime.provider_credentials import provider_credentials_scope

    monkeypatch.setattr(settings, "deepseek_api_key", "deployment-key")
    client = DeepSeekResponsesClient()

    async def worker(**_kwargs):
        client._require_enabled()
        pytest.fail("A missing actor key must fail before a provider call")

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    original = (memory.files(USER).root / "memory_summary.md").read_text()
    with provider_credentials_scope({"deepseek": "another-actor-key"}):
        assert await memory.consolidate(USER, user_requested=True) == "failed"
        assert client._require_enabled().api_key == "another-actor-key"
    assert (memory.files(USER).root / "memory_summary.md").read_text() == original
    assert memory.organization(USER).stage == "failed"
    assert memory.store(USER).status()["jobs"][0]["status"] == "error"


@pytest.mark.asyncio
async def test_memory_concurrent_owners_keep_credentials_through_review(
    memory, monkeypatch
):
    import vestry.memories.service as module
    from vestry.config import settings
    from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
    from vestry.runtime.provider_credentials import provider_credentials_scope

    other = "another-memory-owner"
    root = memory.home(other) / "memories"
    prepare_workspace(root)
    write_summary(root, "Original other memory")
    reset_baseline(root)
    (root / "incoming.md").write_text("Other observation")
    reset_baseline(root)
    keys = {USER: "owner-a-key", other: "owner-b-key"}
    client = DeepSeekResponsesClient()
    entered, observed = set(), []
    ready = asyncio.Event()
    monkeypatch.setattr(settings, "deepseek_api_key", None)

    async def credentials(owner):
        await asyncio.sleep(0)
        return {"deepseek": keys[owner]}

    async def worker(*, root, **_kwargs):
        key = client._require_enabled().api_key
        entered.add(key)
        if len(entered) == 2:
            ready.set()
        await asyncio.wait_for(ready.wait(), 5)
        assert client._require_enabled().api_key == key
        observed.append(key)
        write_summary(root, key)

    async def review(**_kwargs):
        assert client._require_enabled().api_key in keys.values()

    monkeypatch.setattr(module, "load_actor_provider_credentials", credentials)
    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    monkeypatch.setattr(module, "verify_knowledge", review)
    with provider_credentials_scope({"deepseek": "unrelated-caller-key"}):
        assert await asyncio.gather(
            memory.consolidate(USER, user_requested=True),
            memory.consolidate(other, user_requested=True),
        ) == ["succeeded", "succeeded"]
        assert client._require_enabled().api_key == "unrelated-caller-key"
    assert set(observed) == set(keys.values())
    for owner, key in keys.items():
        assert (memory.files(owner).root / "memory_summary.md").read_text() == summary(
            key
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["extraction", "consolidation"])
async def test_memory_credential_load_failure_marks_lease_failed(
    memory, monkeypatch, phase
):
    import vestry.memories.service as module

    async def credentials(_owner):
        raise RuntimeError("Credential storage unavailable")

    monkeypatch.setattr(module, "load_actor_provider_credentials", credentials)
    if phase == "extraction":
        monkeypatch.setattr(
            memory,
            "history",
            lambda _: SimpleNamespace(
                export=AsyncMock(
                    return_value=[
                        {"type": "message", "role": "user", "content": "A durable fact"}
                    ]
                )
            ),
        )
        claim = memory.store(USER).claim_stage1("thread", "test", 1, max_running_jobs=2)
        await memory._extract(USER, {"thread_id": "thread"}, claim.ownership_token)
    else:
        assert await memory.consolidate(USER, user_requested=True) == "failed"
        assert memory.organization(USER).stage == "failed"
    jobs = memory.store(USER).status()["jobs"]
    assert all(job["status"] != "running" for job in jobs)
    assert any(
        "Credential storage unavailable" in (job.get("last_error") or "")
        for job in jobs
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["extraction", "consolidation"])
async def test_memory_waits_for_online_session_without_failing_lease(
    memory, monkeypatch, phase
):
    import vestry.memories.service as module
    from vestry.memories.store import PHASE2, STAGE1
    from vestry.runtime.online_session import OnlineSessionRequired

    async def credentials(_owner):
        raise OnlineSessionRequired()

    monkeypatch.setattr(module, "load_actor_provider_credentials", credentials)
    if phase == "extraction":
        monkeypatch.setattr(
            memory,
            "history",
            lambda _: SimpleNamespace(
                export=AsyncMock(
                    return_value=[
                        {"type": "message", "role": "user", "content": "A fact"}
                    ]
                )
            ),
        )
        claim = memory.store(USER).claim_stage1("thread", "test", 1, max_running_jobs=2)
        await memory._extract(USER, {"thread_id": "thread"}, claim.ownership_token)
        job = memory.store(USER).job(STAGE1, "thread")
    else:
        assert await memory.consolidate(USER) == "pending"
        assert memory.organization(USER).stage == "queued"
        job = memory.store(USER).job(PHASE2, "global")
    assert job["status"] == "pending"
    assert job["last_error"] is None
    assert job["request_count"] == 0


@pytest.mark.asyncio
async def test_manual_memory_rebuild_binds_owner_key_without_ai_request_scope(
    memory, monkeypatch
):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    import vestry.memories.service as module
    from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
    from vestry.presentation.dependencies import get_current_user, providers
    from vestry.presentation.routers.memory import router

    client = DeepSeekResponsesClient()
    monkeypatch.setattr(memory, "extract_changes", AsyncMock(return_value=[]))

    async def credentials(owner):
        assert owner == USER
        return {"deepseek": "manual-memory-key"}

    async def worker(*, root, **_kwargs):
        assert client._require_enabled().api_key == "manual-memory-key"
        write_summary(root, "Manual rebuild")

    monkeypatch.setattr(module, "load_actor_provider_credentials", credentials)
    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    monkeypatch.setattr(providers, "get_memories", lambda: memory)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=USER)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as http:
        response = await http.post(
            "/memory/knowledge/rebuild", headers={"X-Vestry-User": "1"}
        )
    assert response.status_code == 202
    task = memory._tasks[(USER, "knowledge-organization")]
    await asyncio.wait_for(task, 5)
    assert memory.organization(USER).stage == "completed"
    assert (memory.files(USER).root / "memory_summary.md").read_text() == summary(
        "Manual rebuild"
    )


@pytest.mark.asyncio
async def test_restart_during_review_reuses_generated_draft_and_still_checks_sources(
    memory, monkeypatch
):
    import vestry.memories.service as module

    reviewing = asyncio.Event()
    generated = []

    async def worker(**kwargs):
        generated.append(kwargs["root"])
        write_summary(kwargs["root"], "Recovered draft")

    async def interrupted_review(**_kwargs):
        reviewing.set()
        await asyncio.Event().wait()

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    monkeypatch.setattr(module, "verify_knowledge", interrupted_review)
    task = asyncio.create_task(memory.consolidate(USER, user_requested=True))
    await asyncio.wait_for(reviewing.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (
        "Original memory" in (memory.files(USER).root / "memory_summary.md").read_text()
    )
    # New service + new SQLite connection: no in-process state survives.
    restarted = Memories(
        root=memory.root,
        runtime=None,
        control=None,
        providers=memory.providers,
        config=memory.config,
        parent_policy="disabled",
    )
    restarted.history = memory.history
    reviewed = []

    async def review(**kwargs):
        reviewed.extend(page.id for page in kwargs["pages"])

    monkeypatch.setattr(module, "verify_knowledge", review)
    assert await restarted.consolidate(USER) == "succeeded"
    assert len(generated) == 1
    assert reviewed == ["topics/current"]
    assert (
        "Recovered draft"
        in (restarted.files(USER).root / "memory_summary.md").read_text()
    )


@pytest.mark.asyncio
async def test_changed_source_invalidates_interrupted_draft(memory, monkeypatch):
    import vestry.memories.service as module

    reviewing = asyncio.Event()
    calls = []

    async def worker(**kwargs):
        calls.append(kwargs["root"])
        write_summary(kwargs["root"], f"Draft {len(calls)}")

    async def review(**_kwargs):
        if len(calls) == 1:
            reviewing.set()
            await asyncio.Event().wait()

    monkeypatch.setattr("vestry.memories.worker.consolidate", worker)
    monkeypatch.setattr(module, "verify_knowledge", review)
    task = asyncio.create_task(memory.consolidate(USER, user_requested=True))
    await asyncio.wait_for(reviewing.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    root = memory.home(USER) / "memories"
    (root / "incoming.md").write_text("Changed source")
    reset_baseline(root)
    assert await memory.consolidate(USER) == "succeeded"
    assert len(calls) == 2
