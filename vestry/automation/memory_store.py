"""Local Markdown memory owned by one durable Automation definition."""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import tempfile
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID


def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _safe_timestamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y%m%dT%H%M%S.%fZ")


def _title(name: str) -> str:
    normalized = " ".join(name.split()).strip() or "Automation"
    return f"# {normalized} automation memory\n"


def _normalize_bullets(bullets: Iterable[str]) -> tuple[str, ...]:
    normalized: list[str] = []
    for raw in bullets:
        text = " ".join(str(raw).strip().split())
        if text.startswith("- "):
            text = text[2:].strip()
        if not text:
            continue
        normalized.append(text)
    if not normalized:
        raise ValueError("at least one non-empty memory bullet is required")
    if len(normalized) > 50:
        raise ValueError("memory updates may contain at most 50 bullets")
    if sum(len(item) for item in normalized) > 20_000:
        raise ValueError("memory update is too large")
    return tuple(normalized)


class AutomationMemoryStore:
    """Keep Codex-style ``memory.md`` files under the local Vestry data home.

    A small hidden journal makes an append idempotent across lifecycle-event
    replay and process restart without putting internal attempt identifiers in
    the user-visible Markdown.
    """

    def __init__(self, *, root: Path | str) -> None:
        self.root = Path(root).expanduser()
        self._lock = threading.RLock()

    def directory(self, automation_id: UUID) -> Path:
        return self.root / str(automation_id)

    def memory_path(self, automation_id: UUID) -> Path:
        return self.directory(automation_id) / "memory.md"

    def ensure(self, *, automation_id: UUID, name: str) -> str:
        with self._operation_lock(automation_id):
            return self._ensure_unlocked(automation_id=automation_id, name=name)

    def read(self, *, automation_id: UUID, name: str) -> str:
        return self.rename(automation_id=automation_id, name=name)

    def rename(self, *, automation_id: UUID, name: str) -> str:
        with self._operation_lock(automation_id):
            content = self._ensure_unlocked(automation_id=automation_id, name=name)
            lines = content.splitlines()
            replacement = _title(name).rstrip("\n")
            if lines and lines[0] == replacement:
                return content
            if lines:
                lines[0] = replacement
                updated = "\n".join(lines).rstrip() + "\n"
            else:
                updated = replacement + "\n"
            self._atomic_write(self.memory_path(automation_id), updated)
            return updated

    def append_entry(
        self,
        *,
        automation_id: UUID,
        name: str,
        attempt_id: UUID,
        bullets: Iterable[str],
        occurred_at: datetime,
    ) -> str:
        normalized = _normalize_bullets(bullets)
        with self._operation_lock(automation_id):
            directory = self.directory(automation_id)
            journal_dir = directory / ".journal"
            done_dir = directory / ".done"
            journal_path = journal_dir / f"{attempt_id}.json"
            done_path = done_dir / str(attempt_id)
            content = self._ensure_unlocked(automation_id=automation_id, name=name)

            if done_path.exists():
                return content

            if journal_path.exists():
                payload = json.loads(journal_path.read_text(encoding="utf-8"))
                entry = str(payload["entry"])
            else:
                entry_lines = [f"## {_timestamp(occurred_at)}", ""]
                entry_lines.extend(f"- {bullet}" for bullet in normalized)
                entry = "\n".join(entry_lines).rstrip() + "\n"
                self._atomic_write(
                    journal_path,
                    json.dumps({"entry": entry}, ensure_ascii=False) + "\n",
                )

            if entry not in content:
                updated = content.rstrip() + "\n\n" + entry
                self._atomic_write(self.memory_path(automation_id), updated)
                content = updated
            self._atomic_write(done_path, "done\n")
            return content

    def reset(
        self,
        *,
        automation_id: UUID,
        name: str,
        occurred_at: datetime,
    ) -> str:
        with self._operation_lock(automation_id):
            directory = self.directory(automation_id)
            current = self._ensure_unlocked(automation_id=automation_id, name=name)
            history_dir = directory / "history"
            self._atomic_write(
                history_dir / f"{_safe_timestamp(occurred_at)}.md",
                current,
            )
            for hidden in (directory / ".journal", directory / ".done"):
                if hidden.exists():
                    shutil.rmtree(hidden)
            reset_content = _title(name)
            self._atomic_write(self.memory_path(automation_id), reset_content)
            return reset_content

    def archive_deleted(
        self,
        *,
        automation_id: UUID,
        name: str,
        occurred_at: datetime,
    ) -> Path | None:
        with self._operation_lock(automation_id):
            directory = self.directory(automation_id)
            if not directory.exists():
                self._ensure_unlocked(automation_id=automation_id, name=name)
            if not directory.exists():
                return None
            destination = (
                self.root
                / ".archive"
                / "deleted"
                / str(automation_id)
                / _safe_timestamp(occurred_at)
            )
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(directory, destination)
            return destination

    def _ensure_unlocked(self, *, automation_id: UUID, name: str) -> str:
        path = self.memory_path(automation_id)
        if not path.exists():
            self._atomic_write(path, _title(name))
        return path.read_text(encoding="utf-8")

    @contextmanager
    def _operation_lock(self, automation_id: UUID) -> Iterator[None]:
        """Serialize one Automation across threads, instances, and processes."""
        with self._lock:
            lock_path = self.root / ".locks" / f"{automation_id}.lock"
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with lock_path.open("a+b") as handle:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    @staticmethod
    def _atomic_write(path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
            text=True,
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)


__all__ = ["AutomationMemoryStore"]
