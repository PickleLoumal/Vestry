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
from copy import deepcopy
from functools import lru_cache
from io import BytesIO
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
    repository: Path,
    staged: Path,
    base: str,
    *,
    paths: set[str] | None = None,
    organization_id: str | None = None,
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
                    input=(
                        "Publish reviewed memory changes\n"
                        + (
                            f"\nMemory-Organization: {organization_id}\n"
                            if organization_id
                            else ""
                        )
                    ).encode(),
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
    pending = {
        name: tracked[name]
        for name in names
        if name not in known and name in tracked and not (root / name).exists()
    }
    published = _topic_documents_from_git(root, pending) if pending else {}
    for name in sorted(names):
        path = root / name
        if path.is_symlink():
            raise ValueError("knowledge pages cannot be symbolic links")
        if path.is_file():
            yield name, path.read_text(), path.stat().st_mtime
        elif name not in known and name in tracked:
            text, stamp = published[name]
            yield name, text, stamp


def _topic_documents_from_git(
    root: Path, topics: dict[str, str]
) -> dict[str, tuple[str, int]]:
    """Read sparse topics in two Git calls, independent of the topic count."""
    # Published revisions form a linear history. Keep each topic's last change
    # time, rather than assigning the latest catalog revision to every topic.
    history = _git(
        root,
        "log",
        "--format=%x00%ct",
        "--name-only",
        "-z",
        "--no-renames",
        "HEAD",
        "--",
        *sorted(topics),
    )
    stamps: dict[str, int] = {}
    for commit in history.lstrip(b"\0").split(b"\0\0"):
        timestamp, _, paths = commit.partition(b"\0")
        for name in paths.removeprefix(b"\n").split(b"\0"):
            relative = os.fsdecode(name)
            if relative in topics:
                stamps.setdefault(relative, int(timestamp))
        if len(stamps) == len(topics):
            break
    objects = list(dict.fromkeys(topics.values()))
    stream = BytesIO(
        _git(
            root,
            "cat-file",
            "--batch",
            input="".join(f"{oid}\n" for oid in objects).encode(),
        )
    )
    bodies: dict[str, str] = {}
    for oid in objects:
        header = stream.readline().split()
        if len(header) != 3 or header[0].decode() != oid or header[1] != b"blob":
            raise ValueError("Invalid knowledge blob response")
        size = int(header[2])
        body = stream.read(size)
        if len(body) != size or stream.read(1) != b"\n":
            raise ValueError("Incomplete knowledge blob response")
        bodies[oid] = body.decode()
    return {name: (bodies[oid], stamps[name]) for name, oid in topics.items()}


def organization_changes(repository: Path, organization_id: str) -> list[dict]:
    """Read only commits published by this organization, including partial success."""
    if not (repository / ".git").exists():
        return []
    commits = (
        _git(
            repository,
            "log",
            "--reverse",
            "--format=%H",
            "--fixed-strings",
            f"--grep=Memory-Organization: {organization_id}",
            "HEAD",
        )
        .decode()
        .splitlines()
    )
    return _topic_changes(repository, commits)


def published_revision_history(repository: Path, limit: int = 30) -> list[dict]:
    """Expose ungrouped published revisions without inventing past run metadata."""
    if not (repository / ".git").exists():
        return []
    fields = (
        _git(
            repository,
            "log",
            "--format=%H%x00%ct%x00%B%x00",
            "--fixed-strings",
            "--grep=Publish reviewed memory changes",
            "HEAD",
            "--",
            "knowledge/",
        )
        .decode()
        .split("\0")
    )
    result = []
    for offset in range(0, len(fields) - 2, 3):
        commit, timestamp, message = fields[offset : offset + 3]
        if any(
            line.startswith("Memory-Organization: ") for line in message.splitlines()
        ):
            continue
        changes = _topic_changes(repository, [commit.strip()])
        if not changes:
            continue
        result.append(
            {
                "id": f"revision:{commit.strip()}",
                "origin": "published_revision",
                "stage": "completed",
                "started_at": int(timestamp),
                "updated_at": int(timestamp),
                "changes": changes,
            }
        )
        if len(result) >= limit:
            break
    return result


def published_revision_changes(repository: Path, commit: str) -> list[dict]:
    """Read one published revision from this actor's repository."""
    import re

    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid memory revision")
    _git(repository, "merge-base", "--is-ancestor", commit, "HEAD")
    return _topic_changes(repository, [commit])


def _topic_changes(repository: Path, commits: list[str]) -> list[dict]:
    from .wiki import decode_page

    changes = []
    for commit in commits:
        parents = _git(repository, "rev-list", "--parents", "-1", commit).split()
        before_tree = (
            entries(repository, parents[1].decode()) if len(parents) > 1 else {}
        )
        after_tree = entries(repository, commit)
        for path in sorted(before_tree.keys() | after_tree.keys()):
            if not path.startswith("knowledge/") or not path.endswith(".md"):
                continue
            if before_tree.get(path) == after_tree.get(path):
                continue

            def read(tree, path=path):
                if path not in tree:
                    return None, ""
                return decode_page(
                    _git(repository, "cat-file", "blob", tree[path]).decode()
                )

            before, before_body = read(before_tree)
            after, after_body = read(after_tree)
            meta = after or before
            old_sources = (
                {s.model_dump_json() for s in before.sources} if before else set()
            )
            new_sources = (
                {s.model_dump_json() for s in after.sources} if after else set()
            )
            patch = _git(
                repository,
                "diff-tree",
                "--root",
                "--no-commit-id",
                "-p",
                "--no-ext-diff",
                "--no-textconv",
                "--no-color",
                "--no-renames",
                "--src-prefix=a/",
                "--dst-prefix=b/",
                "--unified=3",
                commit,
                "--",
                path,
            ).decode()
            changes.append(
                {
                    "id": meta.id,
                    "title": meta.title,
                    "kind": "added"
                    if before is None
                    else "deleted"
                    if after is None
                    else "updated",
                    "diff": patch,
                    "body_before": before_body if before is not None else None,
                    "sources_before": [s.model_dump() for s in before.sources]
                    if before
                    else [],
                    "body_after": after_body if after is not None else None,
                    "sources_after": [s.model_dump() for s in after.sources]
                    if after
                    else [],
                    "sources_added": len(new_sources - old_sources),
                    "sources_removed": len(old_sources - new_sources),
                    "references": _revision_references(
                        before, before_body, after, after_body
                    ),
                }
            )
    return changes


def _revision_references(
    before, before_body: str, after, after_body: str
) -> list[dict]:
    """Citations in changed content, resolved against this revision's metadata."""
    from difflib import SequenceMatcher

    from .wiki import CITE

    if after is None:
        return []
    old_lines, new_lines = before_body.splitlines(), after_body.splitlines()
    cited = set()
    for tag, _, _, start, end in SequenceMatcher(
        None, old_lines, new_lines, autojunk=False
    ).get_opcodes():
        if tag in {"insert", "replace"}:
            cited.update(int(n) for n in CITE.findall("\n".join(new_lines[start:end])))
    old_sources = {s.model_dump_json() for s in before.sources} if before else set()
    # A changed source mapping also changes evidence even if prose is unchanged.
    cited.update(
        int(n)
        for n in CITE.findall(after_body)
        if 1 <= int(n) <= len(after.sources)
        and (
            before is None
            or int(n) > len(before.sources)
            or before.sources[int(n) - 1] != after.sources[int(n) - 1]
        )
    )
    return [
        {
            **source.model_dump(),
            "citation": index,
            "added": source.model_dump_json() not in old_sources,
        }
        for index, source in enumerate(after.sources, 1)
        if index in cited
    ]


def published_revision_source(
    repository: Path, commit: str, topic_id: str, citation: int
) -> dict:
    """Read only a cited range from the actor-owned notification revision."""
    from .wiki import CITE

    changes = published_revision_changes(repository, commit)
    change = next((item for item in changes if item["id"] == topic_id), None)
    source = (
        change["sources_after"][citation - 1]
        if change
        and 1 <= citation <= len(change["sources_after"])
        and str(citation) in CITE.findall(change["body_after"] or "")
        else None
    )
    if source is None:
        raise ValueError("Reference not found in this update")
    path = source["path"]
    if (
        not path.startswith(("sessions/", "extensions/ad_hoc/notes/", "notes/user/"))
        or ".." in Path(path).parts
    ):
        raise ValueError("Invalid evidence path")
    tree = entries(repository, commit)
    if path not in tree:
        raise ValueError("Source unavailable at this revision")
    lines = _git(repository, "cat-file", "blob", tree[path]).decode().splitlines()
    start, end = source["line_start"], source["line_end"]
    if not 1 <= start <= end <= len(lines):
        raise ValueError("Source range unavailable at this revision")
    return {
        "path": path,
        "start_line_number": start,
        "content": "\n".join(lines[start - 1 : end]),
        "truncated": False,
    }


def topic_diff_activity(patch: str) -> dict:
    """Describe actual changed Markdown sections; never infer semantic intent."""
    import re

    old, new = [], []
    removed, added = set(), set()
    in_hunk = False
    for line in patch.splitlines():
        if line.startswith("@@ "):
            in_hunk = True
            continue
        if not in_hunk or line.startswith("\\"):
            continue
        if line.startswith("-"):
            removed.add(len(old))
            old.append(line[1:])
        elif line.startswith("+"):
            added.add(len(new))
            new.append(line[1:])
        elif line.startswith(" "):
            old.append(line[1:])
            new.append(line[1:])

    def sections(lines):
        metadata = {}
        start = 0
        if lines and lines[0] == "---":
            try:
                end = lines.index("---", 1)
                metadata = json.loads("\n".join(lines[1:end]))
                start = end + 1
            except (ValueError, json.JSONDecodeError):
                pass
        labels, titles = {}, set()
        current = None
        fence = None
        for index in range(start, len(lines)):
            text = lines[index].strip()
            marker = re.match(r"^(`{3,}|~{3,})", text)
            if marker:
                token = marker.group(1)
                if fence is None:
                    fence = token
                elif token[0] == fence[0] and len(token) >= len(fence):
                    fence = None
                labels[index] = current
                continue
            heading = None
            if fence is None:
                match = re.match(r"^#{1,6}\s+(.+?)(?:\s+#+)?$", text)
                bold = re.fullmatch(r"\*\*(.+?)\*\*|__(.+?)__", text)
                if match:
                    heading = match.group(1)
                elif bold:
                    heading = bold.group(1) or bold.group(2)
                elif (
                    text
                    and index + 1 < len(lines)
                    and re.fullmatch(r"=+|-+", lines[index + 1].strip())
                ):
                    heading = text
            if heading:
                current = heading
                titles.add(heading)
            labels[index] = current
        return metadata, labels, titles

    old_meta, old_labels, old_titles = sections(old)
    new_meta, new_labels, new_titles = sections(new)
    changes = {}
    for lines, indices, labels, side in (
        (old, removed, old_labels, 1),
        (new, added, new_labels, 0),
    ):
        for index in sorted(indices):
            if index not in labels or not lines[index].strip():
                continue
            title = labels[index]
            counts = changes.setdefault(title, [0, 0])
            counts[side] += 1
    descriptions = []
    for title, (plus, minus) in changes.items():
        if title is None:
            label = "内容"
            action = "更新" if plus and minus else "补充" if plus else "删减"
        else:
            label = f"「{title}」"
            action = (
                "新增"
                if title not in old_titles
                else "删除"
                if title not in new_titles
                else "更新"
                if plus and minus
                else "补充"
                if plus
                else "删减"
            )
        descriptions.append(action + label)
    if not descriptions:
        names = {
            "title": "标题",
            "summary": "摘要",
            "sources": "引用来源",
            "aliases": "别名",
            "id": "标识",
        }
        descriptions = [
            "调整引用来源" if key == "sources" else "更新" + label
            for key, label in names.items()
            if old_meta.get(key) != new_meta.get(key)
        ]
    message = "、".join(descriptions[:3]) or "更新内容"
    if len(descriptions) > 3:
        message += f"等 {len(descriptions)} 处"
    return {
        "message": message,
        "changes": descriptions or ["更新内容"],
        "additions": len(added),
        "deletions": len(removed),
    }


def topic_revision_history(
    repository: Path,
    page_id: str,
    *,
    offset: int = 0,
    limit: int = 30,
    head: str | None = None,
) -> dict:
    """Read this topic's published Git history, pinned across page reads."""
    import re

    from .wiki import page_path

    path = page_path(repository, page_id).relative_to(repository).as_posix()
    if not (repository / ".git").exists():
        return {"head": None, "items": [], "next_offset": None}
    if head is None:
        head = revision(repository)
    elif not re.fullmatch(r"[0-9a-f]{40}", head):
        raise ValueError("Invalid memory revision")
    _git(repository, "merge-base", "--is-ancestor", head, "HEAD")
    return deepcopy(
        _topic_revision_history_at_head(
            str(repository.resolve()), path, head, offset, limit
        )
    )


@lru_cache(maxsize=128)
def _topic_revision_history_at_head(
    repository_path: str,
    path: str,
    head: str,
    offset: int,
    limit: int,
) -> dict:
    """Bounded cache of immutable Git pages; ownership and ancestry checked above."""
    repository = Path(repository_path)
    # One bounded Git process returns metadata and patches for this page, instead
    # of spawning a separate full-file diff process for every activity row.
    fields = (
        _git(
            repository,
            "log",
            "--format=%x00%H%x00%ct%x00%an%x00%s%x00",
            "--root",
            "-p",
            "--unified=2147483647",
            "--no-renames",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            f"--skip={offset}",
            f"--max-count={limit + 1}",
            head,
            "--",
            path,
        )
        .decode()
        .split("\0")
    )
    items = [
        {
            "commit": fields[index].strip(),
            "occurred_at": int(fields[index + 1]),
            "author": fields[index + 2],
            **topic_diff_activity(fields[index + 4]),
        }
        for index in range(1, len(fields) - 4, 5)
    ]
    return {
        "head": head,
        "items": items[:limit],
        "next_offset": offset + limit if len(items) > limit else None,
    }
