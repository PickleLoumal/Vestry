"""Sparse catalog reads preserve working-copy overrides and publication dates."""

import os
import subprocess

import pytest

from vestry.memories import publication


def _dated_commit(root, timestamp):
    subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "-m",
            "Topics",
        ],
        env={
            **os.environ,
            "GIT_COMMITTER_DATE": timestamp,
            "GIT_AUTHOR_DATE": timestamp,
        },
        capture_output=True,
        check=True,
    )


def test_sparse_topics_batch_git_reads_without_changing_content_or_dates(
    tmp_path, monkeypatch
):
    repository = tmp_path / "repository"
    publication.initialize(repository)
    directory = repository / "knowledge/topics"
    directory.mkdir(parents=True)
    for i in range(13):
        (directory / f"topic-{i}.md").write_text(f"正文 {i}\n\x00inside blob\n")
    publication._git(repository, "add", "knowledge")
    _dated_commit(repository, "2026-01-01T00:00:00+00:00")
    (directory / "topic-0.md").write_text("Revised topic\n")
    publication._git(repository, "add", "knowledge")
    _dated_commit(repository, "2026-02-01T00:00:00+00:00")
    view = tmp_path / "view"
    publication.checkout(repository, view)
    entries = publication.entries(view)
    expected = [
        (
            name,
            publication._git(view, "cat-file", "blob", oid).decode(),
            int(
                publication._git(view, "log", "-1", "--format=%ct", "HEAD", "--", name)
            ),
        )
        for name, oid in sorted(entries.items())
        if name.startswith("knowledge/")
    ]
    commands = []
    real_git = publication._git

    def counted(root, *args, **kwargs):
        commands.append(args[0])
        return real_git(root, *args, **kwargs)

    monkeypatch.setattr(publication, "_git", counted)
    assert list(publication.topic_documents(view)) == expected
    assert commands == ["ls-tree", "log", "cat-file"]
    assert not (view / "knowledge").exists()


def test_sparse_topics_keep_local_edits_deletions_and_new_files(tmp_path):
    repository = tmp_path / "repository"
    publication.initialize(repository)
    directory = repository / "knowledge/topics"
    directory.mkdir(parents=True)
    for name in ("edited", "deleted", "sparse"):
        (directory / f"{name}.md").write_text(name)
    publication._git(repository, "add", "knowledge")
    publication._git(repository, "commit", "-m", "Initial topics")
    view = tmp_path / "view"
    publication.checkout(repository, view)
    for name in ("edited", "deleted"):
        publication.materialize(view, f"knowledge/topics/{name}.md")
    (view / "knowledge/topics/deleted.md").unlink()
    edited = view / "knowledge/topics/edited.md"
    edited.write_text("Local override")
    os.utime(edited, (123456, 123456))
    (view / "knowledge/topics/new.md").write_text("New draft")
    rows = {
        name: (text, stamp) for name, text, stamp in publication.topic_documents(view)
    }
    assert set(rows) == {
        f"knowledge/topics/{name}.md" for name in ("edited", "new", "sparse")
    }
    assert rows["knowledge/topics/edited.md"] == ("Local override", 123456)
    assert rows["knowledge/topics/new.md"][0] == "New draft"
    assert rows["knowledge/topics/sparse.md"][0] == "sparse"
    (view / "knowledge/topics/new.md").unlink()
    (view / "knowledge/topics/new.md").symlink_to(edited)
    with pytest.raises(ValueError, match="symbolic links"):
        list(publication.topic_documents(view))
