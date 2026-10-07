"""Git owns published memory; disposable working trees pin one revision.

Only the ref update publishes. A crash after it cannot roll back visible facts.
SQLite acknowledgements are reconstructed from the published source manifest.
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .workspace import _git, _snapshot_index, prepare_workspace

PROGRESS = ".memory-progress.json"
MATERIALIZED = "memory-materialized.json"


class PublicationConflict(ValueError):
    def __init__(self, paths: list[str]):
        self.paths = paths
        super().__init__(
            "Memory changed during review; reread these paths: " + ", ".join(paths)
        )


def revision(root: Path) -> str:
    return _git(root, "rev-parse", "HEAD").decode().strip()


def entries(root: Path, rev: str = "HEAD") -> dict[str, str]:
    result = {}
    for entry in _git(root, "ls-tree", "-rz", rev).split(b"\0"):
        if not entry:
            continue
        metadata, name = entry.split(b"\t", 1)
        mode, kind, oid = metadata.split()
        if kind != b"blob" or mode not in {b"100644", b"100755"}:
            raise ValueError("Memory revisions may contain only regular files")
        result[os.fsdecode(name)] = oid.decode()
    return result


@contextmanager
def _lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def initialize(repository: Path) -> None:
    with _lock(repository.parent / ".memory-init.lock"):
        prepare_workspace(repository)


def materialize(root: Path, relative: str) -> None:
    if not (root / ".git" / MATERIALIZED).exists():
        return
    with _lock(root / ".git/memory-materialize.lock"):
        _materialize(root, relative)


def _materialize(root: Path, relative: str) -> None:
    """Load requested historical files only. No-op for an ordinary local root."""
    marker = root / ".git" / MATERIALIZED
    if not marker.exists():
        return
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or relative.startswith(".git"):
        raise ValueError("Memory path must stay inside the workspace")
    known = set(json.loads(marker.read_text()))
    tracked = entries(root)
    wanted = {
        p for p in tracked if p == relative or p.startswith(relative.rstrip("/") + "/")
    }
    for name in sorted(wanted - known):
        target = root / name
        # A generated file takes precedence in a staging workspace.
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            data = _git(root, "cat-file", "blob", tracked[name])
            with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
            os.replace(temporary, target)
            stamp = _git(root, "log", "-1", "--format=%ct", "HEAD", "--", name).strip()
            if stamp:
                os.utime(target, (int(stamp), int(stamp)))
    known.update(wanted)
    marker.write_text(json.dumps(sorted(known)))


def checkout(repository: Path, destination: Path, *, rev: str | None = None) -> str:
    """A local object-sharing clone; no history or evidence tree is copied."""
    initialize(repository)
    base = rev or revision(repository)
    _git(
        repository,
        "clone",
        "--quiet",
        "--shared",
        "--no-checkout",
        "--",
        str(repository),
        str(destination),
    )
    _git(destination, "update-ref", "HEAD", base)
    _git(destination, "read-tree", base)
    (destination / ".git" / MATERIALIZED).write_text("[]")
    for name in (
        "memory_summary.md",
        ".knowledge-control.json",
        "extensions/ad_hoc/notes",
        "rollout_summaries",
        PROGRESS,
    ):
        materialize(destination, name)
    return base


def snapshot(repository: Path) -> Path:
    """Return a reader-owned revision cache, never the mutable Git work tree."""
    initialize(repository)
    rev = revision(repository)
    parent = repository.parent / ".memory-views"
    target = parent / rev
    if not target.is_dir():
        parent.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=parent, prefix=".prepare-") as temporary:
            staged = Path(temporary) / "view"
            checkout(repository, staged, rev=rev)
            try:
                os.rename(staged, target)
            except OSError:
                if not target.is_dir():
                    raise
    return target


def progress(root: Path) -> dict:
    path = root / PROGRESS
    return (
        json.loads(path.read_text())
        if path.exists()
        else {"sources": {}, "content_version": 0}
    )


def mark_sources(
    root: Path, selected: list[dict], enabled: dict, *, content_version: int
) -> None:
    state = progress(root)
    state["sources"] = {
        key: value for key, value in state["sources"].items() if key in enabled
    }
    state["sources"].update(
        {row["thread_id"]: row["source_updated_at"] for row in selected}
    )
    state["content_version"] = content_version
    (root / PROGRESS).write_text(json.dumps(state, sort_keys=True) + "\n")


def publish(
    repository: Path, staged: Path, base: str, *, paths: set[str] | None = None
) -> str:
    """Merge disjoint changes, validate the merged graph, then CAS its ref.

    Overlap is reported before publication. The caller can regenerate the affected
    candidate against the new base. No revision handshake escapes to the model.
    """
    from .wiki import pages, rebuild_index, validate_wiki

    index = staged / ".git" / "publication-index"
    _snapshot_index(staged, index)
    tree = _git(staged, "write-tree", index=index).decode().strip()
    old, candidate = entries(repository, base), entries(staged, tree)
    changed = {
        p for p in old.keys() | candidate.keys() if old.get(p) != candidate.get(p)
    }
    changed.discard("memory_summary.md")  # derived again from the merged graph
    if paths is not None:
        changed.intersection_update(paths)
    if not changed:
        return revision(repository)
    # Import candidate blobs once. Unchanged objects already belong to repository.
    candidate_commit = (
        _git(
            staged, "commit-tree", tree, "-p", base, input=b"Reviewed memory changes\n"
        )
        .decode()
        .strip()
    )
    _git(
        repository,
        "fetch",
        "--quiet",
        "--no-write-fetch-head",
        str(staged),
        candidate_commit,
    )
    while True:
        current = revision(repository)
        latest = entries(repository, current)
        conflicts = sorted(
            p
            for p in changed
            if old.get(p) != latest.get(p) and candidate.get(p) != latest.get(p)
        )
        # Any concurrent forgetting/preferences change also invalidates
        # background review.
        if old.get(".knowledge-control.json") != latest.get(
            ".knowledge-control.json"
        ) and candidate.get(".knowledge-control.json") != latest.get(
            ".knowledge-control.json"
        ):
            conflicts.append(".knowledge-control.json")
        if conflicts:
            raise PublicationConflict(sorted(set(conflicts)))
        with TemporaryDirectory(
            dir=repository.parent, prefix=".memory-merge-"
        ) as temporary:
            merged = Path(temporary) / "memories"
            checkout(repository, merged, rev=current)
            records = []
            for path in sorted(changed):
                if path in candidate:
                    records.append(f"100644 {candidate[path]}\t{path}\0".encode())
                    target = merged / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(
                        _git(repository, "cat-file", "blob", candidate[path])
                    )
                else:
                    records.append(f"0 {'0' * 40}\t{path}\0".encode())
                    (merged / path).unlink(missing_ok=True)
            marker = merged / ".git" / MATERIALIZED
            marker.write_text(
                json.dumps(sorted(set(json.loads(marker.read_text())) | changed))
            )
            _git(merged, "update-index", "-z", "--index-info", input=b"".join(records))
            # Validation reads sources on demand at this pinned merged revision.
            rebuild_index(merged)
            affected = {
                item.id
                for item in pages(merged)
                if f"knowledge/{item.id}.md" in changed
                or any(source.path in changed for source in item.sources)
            }
            validate_wiki(merged, affected)
            summary = (
                _git(
                    repository,
                    "hash-object",
                    "-w",
                    "--stdin",
                    input=(merged / "memory_summary.md").read_bytes(),
                )
                .decode()
                .strip()
            )
            _git(
                merged,
                "update-index",
                "--add",
                "--cacheinfo",
                f"100644,{summary},memory_summary.md",
            )
            merged_tree = _git(merged, "write-tree").decode().strip()
            commit = (
                _git(
                    merged,
                    "commit-tree",
                    merged_tree,
                    "-p",
                    current,
                    input=b"Publish reviewed memory changes\n",
                )
                .decode()
                .strip()
            )
            _git(
                repository,
                "fetch",
                "--quiet",
                "--no-write-fetch-head",
                str(merged),
                commit,
            )
            try:
                _git(repository, "update-ref", "HEAD", commit, current)
                return commit
            except subprocess.CalledProcessError:
                if revision(repository) == current:
                    raise
                # Only a competing ref update can retry this short publication step.


def tree(root: Path) -> dict[str, str]:
    index = root / ".git/memory-inspection-index"
    try:
        _snapshot_index(root, index)
        return entries(root, _git(root, "write-tree", index=index).decode().strip())
    finally:
        index.unlink(missing_ok=True)


def topic_documents(root: Path):
    """Inspect the catalog without copying every topic into a working set."""
    marker = root / ".git" / MATERIALIZED
    tracked = entries(root) if marker.exists() else {}
    known = set(json.loads(marker.read_text())) if marker.exists() else set()
    names = {
        name
        for name in tracked
        if name.startswith("knowledge/") and name.endswith(".md")
    }
    names |= {
        p.relative_to(root).as_posix() for p in (root / "knowledge").glob("*/*.md")
    }
    for name in sorted(names):
        path = root / name
        if path.is_symlink():
            raise ValueError("knowledge pages cannot be symbolic links")
        if path.is_file():
            yield name, path.read_text(), path.stat().st_mtime
        elif name not in known and name in tracked:
            stamp = _git(root, "log", "-1", "--format=%ct", "HEAD", "--", name).strip()
            yield (
                name,
                _git(root, "cat-file", "blob", tracked[name]).decode(),
                int(stamp),
            )
