"""The V2 memory workspace, source synchronization, baseline and forgetting."""

import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID

from vestry.logging import get_logger

from .config import EXTENSION_RETENTION_DAYS, WORKSPACE_DIFF_MAX_BYTES

logger = get_logger(__name__)
DIFF_FILE = "phase2_workspace_diff.md"
_HEADINGS = ("## User Profile", "## User preferences", "## General Tips", "## What's in Memory")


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
    (root / "rollout_summaries").mkdir(exist_ok=True)


def seed_extension_instructions(root: Path) -> None:
    destination = root / "extensions/ad_hoc/instructions.md"
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with destination.open("xb") as stream:
            stream.write((Path(__file__).parent / "templates/ad_hoc_instructions.md").read_bytes())
    except FileExistsError:
        pass


def valid_summary(summary: str) -> bool:
    lines = summary.splitlines()
    return bool(lines and lines[0] == "v1" and len(summary.encode()) < 10000
                and all(heading in {line.strip() for line in lines} for heading in _HEADINGS))


def validate_artifacts(root: Path) -> None:
    removed = remove_symlinks(root)
    if removed:
        raise ValueError(f"removed {removed} symbolic links from consolidated memory workspace")
    if not valid_summary((root / "memory_summary.md").read_text()):
        raise ValueError("invalid v2 memory summary")


def summary_stem(thread_id: str, updated_at: int, slug: str | None) -> str:
    timestamp = datetime.fromtimestamp(updated_at, timezone.utc)
    try:
        uuid = UUID(thread_id)
    except ValueError:
        seed = 0
        for byte in thread_id.encode():
            seed = (seed * 31 + byte) & 0xFFFFFFFF
    else:
        seed = uuid.int & 0xFFFFFFFF
        if uuid.version == 7:
            timestamp = datetime.fromtimestamp((uuid.int >> 80) / 1000, timezone.utc)
        elif uuid.version in {1, 6}:
            ticks = uuid.time if uuid.version == 1 else (
                ((uuid.int >> 96) << 28) | (((uuid.int >> 80) & 0xFFFF) << 12) | ((uuid.int >> 64) & 0xFFF)
            )
            timestamp = datetime.fromtimestamp((ticks - 0x01B21DD213814000) / 1e7, timezone.utc)
    alphabet = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    value, code = seed % 14_776_336, ""
    for _ in range(4):
        code = alphabet[value % 62] + code
        value //= 62
    prefix = f"{timestamp:%Y-%m-%dT%H-%M-%S}-{code}"
    normalized = "".join(char.lower() if char.isascii() and char.isalnum() else "_"
                         for char in (slug or "")[:60]).rstrip("_")
    return f"{prefix}-{normalized}" if normalized else prefix


def sync_summaries(root: Path, selected: list[dict]) -> None:
    ensure_layout(root)
    names = {summary_stem(row["thread_id"], row["source_updated_at"], row["rollout_slug"]): row
             for row in selected}
    directory = root / "rollout_summaries"
    for path in directory.iterdir():
        if path.name.endswith(".md") and path.stem not in names:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("memory_summary_prune_failed", path=str(path), error=str(exc))
    for name, row in names.items():
        updated = datetime.fromtimestamp(row["source_updated_at"], timezone.utc).isoformat()
        body = (f"thread_id: {row['thread_id']}\nupdated_at: {updated}\n"
                f"rollout_path: {row['rollout_path']}\ncwd: {row['cwd']}\n")
        if row.get("git_branch") is not None:
            body += f"git_branch: {row['git_branch']}\n"
        (directory / f"{name}.md").write_text(body + "\n" + row["rollout_summary"] + "\n")


def prune_extension_resources(root: Path, *, now: datetime | None = None) -> None:
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=EXTENSION_RETENTION_DAYS)
    extensions = root / "extensions"
    if not extensions.exists():
        return
    for extension in extensions.iterdir():
        if extension.is_symlink() or not extension.is_dir() or not (extension / "instructions.md").exists():
            continue
        resources = extension / "resources"
        if not resources.exists():
            continue
        for path in resources.iterdir():
            if path.is_symlink() or not path.is_file() or not path.name.endswith(".md"):
                continue
            try:
                timestamp = datetime.strptime(path.name[:19], "%Y-%m-%dT%H-%M-%S").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if timestamp <= cutoff:
                try:
                    path.unlink(missing_ok=True)
                except OSError as exc:
                    logger.warning("memory_resource_prune_failed", path=str(path), error=str(exc))


def _git(root: Path, *args: str, input: bytes | None = None, index: Path | None = None) -> bytes:
    # The baseline is an internal memory directory, never the user's project repository.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_AUTHOR_NAME="Codex", GIT_AUTHOR_EMAIL="noreply@openai.com",
               GIT_COMMITTER_NAME="Codex", GIT_COMMITTER_EMAIL="noreply@openai.com")
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index.resolve())
    return subprocess.run(["git", "-C", str(root), *args], input=input, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout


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
            oid = _git(root, "hash-object", "-w", "--no-filters", "--", str(path.resolve())).strip()
            entries.append(mode.encode() + b" " + oid + b"\t" + os.fsencode(path.relative_to(root)) + b"\0")
    _git(root, "update-index", "-z", "--index-info", input=b"".join(entries), index=index)


def reset_baseline(root: Path) -> None:
    (root / DIFF_FILE).unlink(missing_ok=True)
    git_dir = root / ".git"
    if git_dir.is_symlink() or git_dir.is_file():
        git_dir.unlink()
    elif git_dir.is_dir():
        shutil.rmtree(git_dir)
    _git(root, "init", "--quiet")
    _snapshot_index(root, git_dir / "index")
    tree = _git(root, "write-tree").decode().strip()
    commit = _git(root, "commit-tree", tree,
                  input=b"Initialize Codex git baseline\n\nCo-authored-by: Codex <noreply@openai.com>\n").decode().strip()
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
        raw = _git(root, "diff", "--cached", "--no-renames", "--name-status", "-z", "HEAD", index=index).split(b"\0")
        changes = [(raw[n].decode(), os.fsdecode(raw[n + 1])) for n in range(0, len(raw) - 1, 2)]
        diff = _git(root, "diff", "--cached", "--no-renames", "--no-ext-diff", "--no-textconv",
                    "--text", "--unified=3", "HEAD", index=index).decode("utf-8", errors="replace")
        # gix/similar's memory diff omits blob object IDs.
        diff = re.sub(r"^index [^\n]*\n", "", diff, flags=re.MULTILINE)
        return changes, diff
    finally:
        index.unlink(missing_ok=True)


def write_workspace_diff(root: Path, changes: list[tuple[str, str]], diff: str) -> None:
    body = ("# Memory Workspace Diff\n\n"
            "Generated by Codex before Phase 2 memory consolidation. Read this file first and do not edit it.\n\n"
            "## Status\n")
    if not changes:
        body += "- none\n"
    else:
        body += "".join(f"- {status} {path}\n" for status, path in changes) + "\n## Diff\n\n```diff\n"
        encoded = diff.encode()
        bounded = encoded[:WORKSPACE_DIFF_MAX_BYTES].decode("utf-8", errors="ignore")
        body += bounded + ("" if bounded.endswith("\n") else "\n")
        if len(encoded) > WORKSPACE_DIFF_MAX_BYTES:
            body += f"\n[workspace diff truncated at {WORKSPACE_DIFF_MAX_BYTES} bytes]\n"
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
