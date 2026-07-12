from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from vestry.automation.memory_store import AutomationMemoryStore

AUTOMATION_ID = UUID("00000000-0000-0000-0000-000000000123")
ATTEMPT_ID = UUID("00000000-0000-0000-0000-000000000456")


def test_memory_store_creates_codex_style_file_and_appends_once(tmp_path) -> None:
    store = AutomationMemoryStore(root=tmp_path)
    created = store.ensure(automation_id=AUTOMATION_ID, name="Standup summary")

    assert created == "# Standup summary automation memory\n"

    occurred_at = datetime(2026, 7, 10, 0, 4, 26, tzinfo=UTC)
    first = store.append_entry(
        automation_id=AUTOMATION_ID,
        name="Standup summary",
        attempt_id=ATTEMPT_ID,
        bullets=["Ran the standup summary.", "- Validation passed."],
        occurred_at=occurred_at,
    )
    replay = store.append_entry(
        automation_id=AUTOMATION_ID,
        name="Standup summary",
        attempt_id=ATTEMPT_ID,
        bullets=["This replay must not replace the staged entry."],
        occurred_at=datetime(2026, 7, 10, 1, 0, tzinfo=UTC),
    )

    expected_entry = (
        "## 2026-07-10T00:04:26Z\n\n- Ran the standup summary.\n- Validation passed.\n"
    )
    assert expected_entry in first
    assert replay == first
    assert first.count("## 2026-07-10T00:04:26Z") == 1
    assert "This replay" not in first


def test_memory_store_rename_reset_and_delete_archive(tmp_path) -> None:
    store = AutomationMemoryStore(root=tmp_path)
    now = datetime(2026, 7, 10, 0, 4, 26, tzinfo=UTC)
    store.append_entry(
        automation_id=AUTOMATION_ID,
        name="Original",
        attempt_id=ATTEMPT_ID,
        bullets=["Completed one run."],
        occurred_at=now,
    )

    renamed = store.rename(automation_id=AUTOMATION_ID, name="Renamed")
    assert renamed.startswith("# Renamed automation memory\n")
    assert "Completed one run." in renamed

    reset = store.reset(
        automation_id=AUTOMATION_ID,
        name="Renamed",
        occurred_at=now,
    )
    assert reset == "# Renamed automation memory\n"
    history = list((tmp_path / str(AUTOMATION_ID) / "history").glob("*.md"))
    assert len(history) == 1
    assert "Completed one run." in history[0].read_text(encoding="utf-8")

    archived = store.archive_deleted(
        automation_id=AUTOMATION_ID,
        name="Renamed",
        occurred_at=now,
    )
    assert archived is not None
    assert (archived / "memory.md").read_text(encoding="utf-8") == reset
    assert not (tmp_path / str(AUTOMATION_ID)).exists()
