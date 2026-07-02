from __future__ import annotations

from pathlib import Path

from scripts.check_repo_hygiene import find_hygiene_violations


ROOT = Path(__file__).resolve().parents[1]


def test_repo_hygiene_flags_local_artifact_paths(tmp_path: Path) -> None:
    (tmp_path / ".claude_code_leaked").mkdir()
    (tmp_path / "data" / "tool_results").mkdir(parents=True)
    (tmp_path / "backups").mkdir()
    (tmp_path / "data-snapshots").mkdir()
    (tmp_path / ".env.bak.123").write_text("secret", encoding="utf-8")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / ".env.local.bak.20260101").write_text(
        "secret",
        encoding="utf-8",
    )

    violations = find_hygiene_violations(tmp_path)

    assert ".claude_code_leaked/" in violations
    assert "data/tool_results/" in violations
    assert "backups/" in violations
    assert "data-snapshots/" in violations
    assert ".env.bak.123" in violations
    assert "config/.env.local.bak.20260101" in violations


def test_repo_root_has_no_local_artifacts() -> None:
    assert find_hygiene_violations(ROOT) == []
