"""Load built-in skills from vestry/runtime/skills/library/<id>/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from vestry.logging import get_logger
from vestry.runtime.skills.constants import MAX_SKILL_BODY_BYTES, MAX_SKILL_BODY_CHARS
from vestry.runtime.skills.models import SkillManifest

logger = get_logger(__name__)

_LIBRARY_ROOT = Path(__file__).resolve().parent / "library"


def library_root() -> Path:
    return _LIBRARY_ROOT


def _read_manifest(skill_dir: Path) -> SkillManifest | None:
    meta = skill_dir / "manifest.json"
    if not meta.is_file():
        logger.warning("skill_manifest_missing", path=str(skill_dir))
        return None
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("skill_manifest_invalid", path=str(meta), error=str(exc))
        return None
    if not isinstance(data, dict):
        return None
    sid = str(data.get("id") or skill_dir.name).strip()
    if not sid:
        return None
    allowed = data.get("allowed_tools") or data.get("allowed-tools") or []
    tools: tuple[str, ...] = ()
    if isinstance(allowed, list):
        tools = tuple(str(x).strip() for x in allowed if isinstance(x, str) and str(x).strip())

    return SkillManifest(
        id=sid,
        display_name=str(data.get("display_name") or data.get("title") or sid).strip(),
        description=str(data.get("description") or "").strip(),
        when_to_use=str(data.get("when_to_use") or data.get("whenToUse") or "").strip(),
        priority=int(data.get("priority") or 50),
        enabled_by_default=bool(data.get("enabled_by_default", True)),
        allowed_tools=tools,
        version=str(data.get("version") or "1"),
    )


def load_skill_body(skill_dir: Path) -> str | None:
    md = skill_dir / "SKILL.md"
    if not md.is_file():
        return None
    try:
        raw = md.read_bytes()
    except OSError as exc:
        logger.warning("skill_body_read_failed", path=str(md), error=str(exc))
        return None
    if len(raw) > MAX_SKILL_BODY_BYTES:
        logger.warning("skill_body_too_large", path=str(md), bytes=len(raw))
        return None
    text = raw.decode("utf-8", errors="replace")
    if len(text) > MAX_SKILL_BODY_CHARS:
        text = text[:MAX_SKILL_BODY_CHARS]
    return text


def load_all_manifests() -> dict[str, SkillManifest]:
    out: dict[str, SkillManifest] = {}
    if not _LIBRARY_ROOT.is_dir():
        return out
    for entry in sorted(_LIBRARY_ROOT.iterdir()):
        if not entry.is_dir():
            continue
        manifest = _read_manifest(entry)
        if manifest is not None:
            out[manifest.id] = manifest
    return out
