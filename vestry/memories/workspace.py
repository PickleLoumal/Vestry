"""Knowledge workspace, source synchronization, baseline and publication."""

import os
import re
import shutil
import subprocess
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from .config import WORKSPACE_DIFF_MAX_BYTES

DIFF_FILE = "phase2_workspace_diff.md"


def remove_symlinks(root: Path) -> int:
    removed = 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            path = Path(directory) / name
            if path.is_symlink():
                path.unlink()
                removed += 1
    return removed


def ensure_layout(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    if root.is_symlink():
        raise ValueError(f"memory root cannot be a symbolic link: {root}")
    remove_symlinks(root)
    for directory in ("knowledge", "notes/sessions", "sessions"):
        (root / directory).mkdir(parents=True, exist_ok=True)


def valid_summary(summary: str) -> bool:
    lines = summary.splitlines()
    return bool(lines and lines[0] == "# Knowledge index")


def validate_artifacts(root: Path) -> None:
    removed = remove_symlinks(root)
    if removed:
        raise ValueError(
            f"removed {removed} symbolic links from consolidated memory workspace"
        )
    if not valid_summary((root / "memory_summary.md").read_text()):
        raise ValueError("invalid knowledge index")
    from .wiki import validate_wiki

    validate_wiki(root)


def sync_summaries(root: Path, selected: list[dict], *, enabled_threads=None) -> None:
    ensure_layout(root)
    directory = root / "notes/sessions"
    if enabled_threads is not None:
        for source in (root / "sessions").glob("*.jsonl"):
            if source.stem not in enabled_threads:
                source.unlink()
                (directory / (source.stem + ".md")).unlink(missing_ok=True)
    for row in selected:
        updated = datetime.fromtimestamp(row["source_updated_at"], UTC).isoformat()
        body = (
            f"thread_id: {row['thread_id']}\nupdated_at: {updated}\n"
            f"rollout_path: {row['rollout_path']}\ncwd: {row['cwd']}\n"
        )
        if row.get("git_branch") is not None:
            body += f"git_branch: {row['git_branch']}\n"
        (directory / f"{row['thread_id']}.md").write_text(
            body + "\n" + row["rollout_summary"] + "\n"
        )
        source = Path(row["rollout_path"])
        if source.is_file() and not source.is_symlink():
            shutil.copyfile(source, root / "sessions" / f"{row['thread_id']}.jsonl")


def migrate_workspace(root: Path) -> None:
    """Retire legacy presentation after retaining it as untrusted migration input."""
    ensure_layout(root)
    legacy = root / "rollout_summaries"
    if legacy.is_dir():
        for path in legacy.glob("*.md"):
            target = root / "notes/sessions" / path.name
            if not target.exists():
                shutil.copyfile(path, target)
        shutil.rmtree(legacy)
    summary = root / "memory_summary.md"
    if summary.exists() and not valid_summary(summary.read_text()):
        (root / "notes/legacy-overview.md").write_text(summary.read_text())
        summary.unlink()


def _git(
    root: Path, *args: str, input: bytes | None = None, index: Path | None = None
) -> bytes:
    # The baseline is an internal memory directory, never the user's project repository.
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_AUTHOR_NAME="Codex",
        GIT_AUTHOR_EMAIL="noreply@openai.com",
        GIT_COMMITTER_NAME="Codex",
        GIT_COMMITTER_EMAIL="noreply@openai.com",
    )
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index.resolve())
    return subprocess.run(
        ["git", "-C", str(root), *args],
        input=input,
        env=env,
        capture_output=True,
        check=True,
    ).stdout


def _snapshot_index(root: Path, index: Path) -> None:
    _git(root, "read-tree", "--empty", index=index)
    entries = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(name for name in dirs if name != ".git")
        for name in sorted(files):
            if name == ".git":
                continue
            path = Path(directory) / name
            if not path.is_file():
                continue
            mode = "100755" if path.stat().st_mode & 0o111 else "100644"
            oid = _git(
                root, "hash-object", "-w", "--no-filters", "--", str(path.resolve())
            ).strip()
            entries.append(
                mode.encode()
                + b" "
                + oid
                + b"\t"
                + os.fsencode(path.relative_to(root))
                + b"\0"
            )
    _git(
        root, "update-index", "-z", "--index-info", input=b"".join(entries), index=index
    )


def reset_baseline(root: Path) -> None:
    (root / DIFF_FILE).unlink(missing_ok=True)
    git_dir = root / ".git"
    if git_dir.is_dir() and not git_dir.is_symlink():
        # Retain the memory wiki's revisions; this is never the project Git repo.
        parent = _git(root, "rev-parse", "HEAD").decode().strip()
        _snapshot_index(root, git_dir / "index")
        tree = _git(root, "write-tree").decode().strip()
        if tree != _git(root, "rev-parse", "HEAD^{tree}").decode().strip():
            commit = (
                _git(
                    root,
                    "commit-tree",
                    tree,
                    "-p",
                    parent,
                    input=b"Update maintained knowledge\n",
                )
                .decode()
                .strip()
            )
            _git(root, "update-ref", "HEAD", commit)
            _git(root, "read-tree", "--reset", "HEAD")
        return
    if git_dir.is_symlink() or git_dir.is_file():
        git_dir.unlink()
    elif git_dir.is_dir():
        shutil.rmtree(git_dir)
    _git(root, "init", "--quiet")
    _snapshot_index(root, git_dir / "index")
    tree = _git(root, "write-tree").decode().strip()
    commit = (
        _git(
            root,
            "commit-tree",
            tree,
            input=(
                b"Initialize Codex git baseline\n\n"
                b"Co-authored-by: Codex <noreply@openai.com>\n"
            ),
        )
        .decode()
        .strip()
    )
    _git(root, "update-ref", "HEAD", commit)
    _git(root, "read-tree", "--reset", "HEAD")


def prepare_workspace(root: Path) -> None:
    ensure_layout(root)
    (root / DIFF_FILE).unlink(missing_ok=True)
    if (root / ".git").is_dir():
        try:
            _git(root, "ls-tree", "-r", "HEAD")
            return
        except subprocess.CalledProcessError:
            pass
    reset_baseline(root)


def workspace_diff(root: Path) -> tuple[list[tuple[str, str]], str]:
    (root / DIFF_FILE).unlink(missing_ok=True)
    index = root / ".git/phase2-index"
    try:
        _snapshot_index(root, index)
        raw = _git(
            root,
            "diff",
            "--cached",
            "--no-renames",
            "--name-status",
            "-z",
            "HEAD",
            index=index,
        ).split(b"\0")
        changes = [
            (raw[n].decode(), os.fsdecode(raw[n + 1]))
            for n in range(0, len(raw) - 1, 2)
        ]
        # Original sessions are read by cited lines. Repeating whole transcripts
        # here buries the distilled changes and sends the same evidence twice.
        diff = _git(
            root,
            "diff",
            "--cached",
            "--no-renames",
            "--no-ext-diff",
            "--no-textconv",
            "--text",
            "--unified=3",
            "HEAD",
            "--",
            ".",
            ":(exclude)sessions",
            index=index,
        ).decode("utf-8", errors="replace")
        # gix/similar's memory diff omits blob object IDs.
        diff = re.sub(r"^index [^\n]*\n", "", diff, flags=re.MULTILINE)
        return changes, diff
    finally:
        index.unlink(missing_ok=True)


def write_workspace_diff(root: Path, changes: list[tuple[str, str]], diff: str) -> None:
    body = (
        "# Memory Workspace Diff\n\n"
        "Generated by Codex before Phase 2 memory consolidation. Read this file first and do not edit it.\n\n"
        "## Status\n"
    )
    if not changes:
        body += "- none\n"
    else:
        body += (
            "".join(f"- {status} {path}\n" for status, path in changes)
            + "\n## Diff\n\n```diff\n"
        )
        encoded = diff.encode()
        bounded = encoded[:WORKSPACE_DIFF_MAX_BYTES].decode("utf-8", errors="ignore")
        body += bounded + ("" if bounded.endswith("\n") else "\n")
        if len(encoded) > WORKSPACE_DIFF_MAX_BYTES:
            body += (
                f"\n[workspace diff truncated at {WORKSPACE_DIFF_MAX_BYTES} bytes]\n"
            )
        body += "```\n"
    (root / DIFF_FILE).write_text(body)


def clear_workspace(root: Path) -> None:
    if root.is_symlink():
        raise ValueError(f"refusing to clear symlinked memory root {root}")
    root.mkdir(parents=True, exist_ok=True)
    for path in root.iterdir():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()


def _copy_atomically(source: Path, destination: Path) -> None:
    with NamedTemporaryFile(
        dir=destination.parent, prefix=".memory-", delete=False
    ) as stream:
        temporary = Path(stream.name)
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _publish_files(source: Path, destination: Path) -> None:
    """Publish complete sources before their index, then retire deleted sources."""
    paths = sorted(source.rglob("*"), key=lambda path: (len(path.parts), str(path)))
    summary = source / "memory_summary.md"
    for path in [*(path for path in paths if path != summary), summary]:
        if not path.exists():
            continue
        target = destination / path.relative_to(source)
        if path.is_dir():
            if target.is_file() or target.is_symlink():
                target.unlink()
            target.mkdir(parents=True, exist_ok=True)
        else:
            if target.is_dir():
                shutil.rmtree(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            _copy_atomically(path, target)
    for path in sorted(
        destination.rglob("*"), key=lambda path: len(path.parts), reverse=True
    ):
        if not (source / path.relative_to(destination)).exists():
            if path.is_dir() and not path.is_symlink():
                path.rmdir()
            else:
                path.unlink()


@contextmanager
def publish_workspace(root: Path, prepared: Path):
    """Roll back this publication if file writes or the owning DB commit fail.

    Files are individually atomic. The caller holds the existing phase-2 lease
    transaction; no filesystem/SQLite distributed transaction is claimed.
    """
    with TemporaryDirectory(prefix=".memory-publish-", dir=root.parent) as temporary:
        previous = Path(temporary) / "previous"
        shutil.copytree(root, previous)
        try:
            _publish_files(prepared, root)
            yield
        except BaseException:
            _publish_files(previous, root)
            raise
