"""Memory publication over real temporary files, git baselines and SQLite leases.

The worker is paused/failed at its boundary; no external model or product memory
is used. The complete storage/read path runs rather than mocking file commits.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest

from vestry.memories.config import MemoryConfig
from vestry.memories.contracts import ReadArguments
from vestry.memories.service import Memories
from vestry.memories.workspace import prepare_workspace, reset_baseline, workspace_diff

USER = "lifecycle-test-owner"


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

    async def enabled_threads(**_kwargs):
        return {"test": {}}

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
    root = service.files(USER).root
    prepare_workspace(root)
    write_summary(root, "Original memory")
    (root / "old-source.md").write_text("Original source")
    reset_baseline(root)
    (root / "incoming.md").write_text("New fixture observation")
    return service


@pytest.mark.asyncio
async def test_consolidation_is_invisible_until_validated_publication(
    memory, monkeypatch
):
    import vestry.memories.service as module

    written, finish = asyncio.Event(), asyncio.Event()
    from vestry.memories.wiki import WikiOrganization

    organization = WikiOrganization(id="publication-test")
    publish = module.publish_workspace

    def publish_at_final_step(*args):
        assert organization.stage == "publishing"
        assert organization.progress is None
        return publish(*args)

    monkeypatch.setattr(module, "publish_workspace", publish_at_final_step)

    async def worker(*, root, **_kwargs):
        write_summary(root, "Corrected memory")
        (root / "new-source.md").write_text("Corrected source")
        (root / "old-source.md").unlink()
        written.set()
        await finish.wait()

    monkeypatch.setattr(module, "consolidate", worker)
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
        assert (memory.files(USER).root / "old-source.md").exists()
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
    assert not (memory.files(USER).root / "old-source.md").exists()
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

    async def worker(*, root, **_kwargs):
        write_summary(root, "Corrected memory")
        entered.set()
        await finish.wait()

    monkeypatch.setattr(module, "consolidate", worker)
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
            finish.set()
            assert await asyncio.wait_for(operation, 5) == "succeeded"
            completed = (await client.get("/memory/knowledge")).json()
            assert completed["state"] == "ready"
            assert completed["organization"]["id"] == active["organization"]["id"]
            assert completed["organization"]["progress"] == 100
            assert completed["organization"]["stage"] == "completed"
    finally:
        finish.set()
        await asyncio.gather(operation, return_exceptions=True)


@pytest.mark.asyncio
async def test_open_online_memory_resumes_after_disconnect_without_failed_state(
    memory, monkeypatch
):
    import vestry.memories.service as module

    online = [USER]
    memory._online_user_ids = lambda: tuple(online)
    entered = asyncio.Event()
    calls = []

    async def worker(*, root, **_kwargs):
        calls.append(root)
        write_summary(root, "Corrected memory")
        entered.set()
        if len(calls) == 1:
            await asyncio.Event().wait()

    monkeypatch.setattr(module, "consolidate", worker)
    organization = memory.schedule_consolidation(USER)
    await asyncio.wait_for(entered.wait(), 5)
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
    await asyncio.wait_for(memory._tasks[(USER, "knowledge-organization")], 5)
    assert organization.stage == "completed"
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
        (root / "knowledge/topics/current.md").write_text("Invalid intermediate output")
        (root / "old-source.md").unlink()
        written.set()
        if failure == "exception":
            raise RuntimeError("provider stream failed")
        if failure == "cancel":
            await asyncio.Event().wait()

    monkeypatch.setattr(module, "consolidate", failing_worker)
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
    assert (root / "old-source.md").read_text() == "Original source"

    async def retry_worker(*, root, **_kwargs):
        write_summary(root, "Corrected memory")

    monkeypatch.setattr(module, "consolidate", retry_worker)
    assert (
        await asyncio.wait_for(memory.consolidate(USER, user_requested=True), 5)
        == "succeeded"
    )
    assert (root / "memory_summary.md").read_text() == summary("Corrected memory")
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

    monkeypatch.setattr(module, "consolidate", worker)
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
    import vestry.memories.service as module

    async def worker(*, root, **_kwargs):
        write_summary(root, "Stale worker")
        memory.store(USER).clear()

    monkeypatch.setattr(module, "consolidate", worker)
    assert await memory.consolidate(USER, user_requested=True) == "failed"
    root = memory.files(USER).root
    assert (root / "memory_summary.md").read_text() == summary("Original memory")


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["source", "summary", "cleanup", "db_commit"])
async def test_publication_failure_restores_sources_and_allows_exact_retry(
    memory, monkeypatch, fault
):
    from contextlib import contextmanager
    from pathlib import Path

    import vestry.memories.service as module
    import vestry.memories.workspace as workspace

    root = memory.files(USER).root
    store = memory.store(USER)
    monkeypatch.setattr(memory, "store", lambda _: store)
    original_transaction = store.transaction
    original_replace = workspace.os.replace
    original_unlink = Path.unlink
    original_changes = workspace_diff(root)[0]
    injected = False

    async def worker(*, root, **_kwargs):
        write_summary(root, "Corrected memory: new-source.md")
        (root / "new-source.md").write_text("Corrected source")
        (root / "old-source.md").unlink()

    def replace(source, target):
        nonlocal injected
        target = Path(target)
        expected = "new-source.md" if fault == "source" else "memory_summary.md"
        if (
            fault in ("source", "summary")
            and target == root / expected
            and not injected
        ):
            injected = True
            raise OSError("injected publication write failure")
        return original_replace(source, target)

    def unlink(path, *args, **kwargs):
        nonlocal injected
        if fault == "cleanup" and path == root / "old-source.md" and not injected:
            injected = True
            raise OSError("injected source cleanup failure")
        return original_unlink(path, *args, **kwargs)

    @contextmanager
    def transaction():
        nonlocal injected
        with original_transaction() as db:
            yield db
            row = db.execute(
                "SELECT status FROM jobs WHERE kind=?", ("memory_consolidate_global",)
            ).fetchone()
            if fault == "db_commit" and row and row[0] == "done" and not injected:
                injected = True
                raise OSError("injected SQLite commit failure")

    monkeypatch.setattr(module, "consolidate", worker)
    monkeypatch.setattr(workspace.os, "replace", replace)
    monkeypatch.setattr(Path, "unlink", unlink)
    monkeypatch.setattr(store, "transaction", transaction)
    assert await memory.consolidate(USER, user_requested=True) == "failed"
    assert injected
    assert (root / "memory_summary.md").read_text() == summary("Original memory")
    assert (root / "old-source.md").read_text() == "Original source"
    assert not (root / "new-source.md").exists()
    assert store.status()["jobs"][0]["status"] == "error"
    assert workspace_diff(root)[0] == original_changes
    assert await memory.consolidate(USER, user_requested=True) == "succeeded"
    assert (root / "new-source.md").read_text() == "Corrected source"
    assert not (root / "old-source.md").exists()
    assert not list(root.parent.glob(".memory-*"))


@pytest.mark.asyncio
async def test_no_new_input_does_not_run_the_generator_again(memory, monkeypatch):
    import vestry.memories.service as module

    calls = 0

    async def worker(*, root, **_kwargs):
        nonlocal calls
        calls += 1
        write_summary(root, "Corrected memory")

    monkeypatch.setattr(module, "consolidate", worker)
    assert await memory.consolidate(USER, user_requested=True) == "succeeded"
    assert await memory.consolidate(USER, user_requested=True) == "succeeded"
    assert calls == 1
    assert (
        memory.files(USER).root / "incoming.md"
    ).read_text() == "New fixture observation"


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
    await asyncio.sleep(0.05)
    assert calls == 1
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
    original = module.prepare_workspace

    def preparing(root):
        entered.set()
        finish.wait(5)
        original(root)

    monkeypatch.setattr(module, "prepare_workspace", preparing)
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
    assert not list(memory.files(USER).root.parent.glob(".memory-*"))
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
        return []

    monkeypatch.setattr(module, "load_actor_provider_credentials", credentials)
    monkeypatch.setattr(module, "consolidate", worker)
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
    import vestry.memories.service as module
    from vestry.config import settings
    from vestry.infrastructure.clients.deepseek_responses import DeepSeekResponsesClient
    from vestry.runtime.provider_credentials import provider_credentials_scope

    monkeypatch.setattr(settings, "deepseek_api_key", "deployment-key")
    client = DeepSeekResponsesClient()

    async def worker(**_kwargs):
        client._require_enabled()
        pytest.fail("A missing actor key must fail before a provider call")

    monkeypatch.setattr(module, "consolidate", worker)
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
    root = memory.files(other).root
    prepare_workspace(root)
    write_summary(root, "Original other memory")
    reset_baseline(root)
    (root / "incoming.md").write_text("Other observation")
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
    monkeypatch.setattr(module, "consolidate", worker)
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

    async def credentials(owner):
        assert owner == USER
        return {"deepseek": "manual-memory-key"}

    async def worker(*, root, **_kwargs):
        assert client._require_enabled().api_key == "manual-memory-key"
        write_summary(root, "Manual rebuild")

    monkeypatch.setattr(module, "load_actor_provider_credentials", credentials)
    monkeypatch.setattr(module, "consolidate", worker)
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
