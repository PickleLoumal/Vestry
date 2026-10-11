from uuid import uuid4

from vestry.memories import publication, wiki
from vestry.memories.store import MemoryStore


def test_history_uses_only_published_commits_from_its_organization(tmp_path):
    repository = tmp_path / "memory"
    staged = tmp_path / "staged"
    run_id = str(uuid4())
    base = publication.checkout(repository, staged)
    page = wiki.save_page(
        staged,
        wiki.WikiWrite(
            title="Writing preferences",
            summary="Writing preferences",
            group="profile",
            body="The user prefers short prose.",
        ),
    )
    publication.publish(repository, staged, base, organization_id=run_id)
    manual = tmp_path / "manual"
    manual_base = publication.checkout(repository, manual)
    wiki.save_page(
        manual,
        wiki.WikiWrite(
            title="Another topic",
            summary="Another topic",
            group="profile",
            body="A separate manual edit.",
        ),
    )
    publication.publish(repository, manual, manual_base)
    update = tmp_path / "update"
    update_base = publication.checkout(repository, update)
    wiki.save_page(
        update,
        wiki.WikiWrite(
            title=page.title,
            summary=page.summary,
            group="profile",
            body="The user prefers concise Chinese prose.",
        ),
        page.id,
    )
    publication.publish(repository, update, update_base, organization_id=run_id)
    changes = publication.organization_changes(repository, run_id)
    assert [change["kind"] for change in changes] == ["added", "updated"]
    assert {change["id"] for change in changes} == {page.id}
    assert "+The user prefers concise Chinese prose." in changes[-1]["diff"]
    assert "-The user prefers short prose." in changes[-1]["diff"]
    assert publication.organization_changes(repository, str(uuid4())) == []


def test_history_survives_restart_and_reset_clears_it(tmp_path):
    path = tmp_path / "memory.sqlite"
    store = MemoryStore(path)
    record = wiki.WikiOrganization(
        id=str(uuid4()),
        started_at=1,
        updated_at=2,
        stage="failed",
        detail="Some topics could not finish.",
    )
    store.record_organization(record.model_dump())
    record.stage = "completed"
    record.updated_at = 3
    store.record_organization(record.model_dump())
    restarted = MemoryStore(path)
    assert restarted.organization_history() == [record.model_dump()]
    restarted.clear()
    assert restarted.organization_history() == []


def test_history_reports_deleted_topic_from_actual_published_revision(tmp_path):
    repository = tmp_path / "memory"
    staged = tmp_path / "staged"
    base = publication.checkout(repository, staged)
    page = wiki.save_page(
        staged,
        wiki.WikiWrite(
            title="Old topic",
            summary="Old topic",
            group="profile",
            body="A topic that will be removed.",
        ),
    )
    publication.publish(repository, staged, base)
    deleted = tmp_path / "deleted"
    base = publication.checkout(repository, deleted)
    wiki.delete_page(deleted, page.id)
    run_id = str(uuid4())
    publication.publish(repository, deleted, base, organization_id=run_id)
    (change,) = publication.organization_changes(repository, run_id)
    assert change["kind"] == "deleted"
    assert change["title"] == "Old topic"
    assert "-A topic that will be removed." in change["diff"]


def test_revision_history_recovers_untagged_changes_without_inventing_runs(tmp_path):
    repository, staged = tmp_path / "memory", tmp_path / "staged"
    base = publication.checkout(repository, staged)
    page = wiki.save_page(
        staged,
        wiki.WikiWrite(
            title="Earlier topic",
            summary="Summary",
            group="profile",
            body="Earlier text.",
        ),
    )
    first = publication.publish(repository, staged, base)
    update = tmp_path / "update"
    base = publication.checkout(repository, update)
    wiki.save_page(
        update,
        wiki.WikiWrite(
            title=page.title, summary=page.summary, group="profile", body="Newer text."
        ),
        page.id,
    )
    publication.publish(repository, update, base, organization_id=str(uuid4()))
    # An uncommitted edit must never appear in durable history.
    (update / f"knowledge/{page.id}.md").write_text("Unpublished draft")
    records = publication.published_revision_history(repository)
    assert len(records) == 1
    record = records[0]
    assert record["id"] == f"revision:{first}"
    assert record["origin"] == "published_revision"
    assert record["started_at"] == record["updated_at"]
    assert record["changes"][0]["kind"] == "added"
    assert "+Earlier text." in record["changes"][0]["diff"]
    assert "Newer text" not in record["changes"][0]["diff"]


def test_topic_diff_is_applyable_git_patch_including_metadata_changes(tmp_path):
    import subprocess

    repository, staged = tmp_path / "memory", tmp_path / "staged"
    base = publication.checkout(repository, staged)
    page = wiki.save_page(
        staged,
        wiki.WikiWrite(
            title="Before title",
            summary="Before summary",
            group="profile",
            body="Unchanged body.",
        ),
    )
    before = publication.publish(repository, staged, base)
    update = tmp_path / "update"
    base = publication.checkout(repository, update)
    wiki.save_page(
        update,
        wiki.WikiWrite(
            title="After title",
            summary="After summary",
            aliases=["New alias"],
            group="profile",
            body=page.body,
        ),
        page.id,
    )
    run_id = str(uuid4())
    after = publication.publish(repository, update, base, organization_id=run_id)
    (change,) = publication.organization_changes(repository, run_id)
    patch = change["diff"]
    assert patch.startswith("diff --git a/knowledge/")
    assert '-  "title": "Before title"' in patch
    assert '+  "title": "After title"' in patch
    assert '"New alias"' in patch
    verification = tmp_path / "verification"
    publication.checkout(repository, verification, rev=before)
    subprocess.run(
        ["git", "-C", str(verification), "reset", "--hard", before],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(verification), "apply", "-"],
        input=patch.encode(),
        check=True,
        capture_output=True,
    )
    expected = subprocess.run(
        ["git", "-C", str(repository), "show", f"{after}:knowledge/{page.id}.md"],
        check=True,
        capture_output=True,
    ).stdout.decode()
    assert (verification / f"knowledge/{page.id}.md").read_text() == expected


def test_history_api_combines_revisions_with_runs_without_duplicate_changes(
    tmp_path, monkeypatch
):
    import time

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from vestry.memories.config import MemoryConfig
    from vestry.memories.service import Memories
    from vestry.presentation.dependencies import providers
    from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
    from vestry.presentation.routers import memory

    actor, run_id = uuid4(), str(uuid4())
    service = Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )
    repository, staged = service.home(str(actor)) / "memories", tmp_path / "staged"
    base = publication.checkout(repository, staged)
    page = wiki.save_page(
        staged,
        wiki.WikiWrite(
            title="Historical topic", summary="Summary", group="profile", body="Before."
        ),
    )
    publication.publish(repository, staged, base)
    update = tmp_path / "update"
    base = publication.checkout(repository, update)
    wiki.save_page(
        update,
        wiki.WikiWrite(
            title=page.title, summary=page.summary, group="profile", body="After."
        ),
        page.id,
    )
    publication.publish(repository, update, base, organization_id=run_id)
    service.store(str(actor)).record_organization(
        wiki.WikiOrganization(
            id=run_id, started_at=time.time(), updated_at=time.time(), stage="completed"
        ).model_dump()
    )
    monkeypatch.setattr(providers, "get_memories", lambda: service)
    app = FastAPI()
    app.include_router(memory.router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=actor,
        username="history-user",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    with TestClient(app) as client:
        response = client.get("/memory/organization-history")
        assert response.status_code == 200
        records = response.json()
        assert [r["origin"] for r in records] == ["organization", "published_revision"]
        assert [r["changes"][0]["kind"] for r in records] == ["updated", "added"]


def test_history_api_reads_only_current_users_durable_records(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from vestry.memories.config import MemoryConfig
    from vestry.memories.service import Memories
    from vestry.presentation.dependencies import providers
    from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
    from vestry.presentation.routers import memory

    actor, other = uuid4(), uuid4()
    service = Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )
    for owner, detail in [(actor, "Own update"), (other, "Another users update")]:
        service.store(str(owner)).record_organization(
            wiki.WikiOrganization(
                id=str(uuid4()),
                started_at=1,
                updated_at=2,
                stage="completed",
                detail=detail,
            ).model_dump()
        )
    monkeypatch.setattr(providers, "get_memories", lambda: service)
    app = FastAPI()
    app.include_router(memory.router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=actor,
        username="history-user",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    with TestClient(app) as client:
        response = client.get("/memory/organization-history")
        assert response.status_code == 200
        assert [item["detail"] for item in response.json()] == ["Own update"]
