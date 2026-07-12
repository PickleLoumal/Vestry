"""Load built-in skills from vestry/runtime/skills/library/<id>/.

Skill metadata lives in the YAML frontmatter at the top of each `SKILL.md`,
mirroring the Claude Code skill layout. Legacy `manifest.json` files are no
longer supported; if one is present we log a warning so authors notice.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any

import yaml

from vestry.logging import get_logger
from vestry.runtime.skills.constants import MAX_SKILL_BODY_BYTES, MAX_SKILL_BODY_CHARS
from vestry.runtime.skills.models import SkillManifest

logger = get_logger(__name__)

_LIBRARY_ROOT = Path(__file__).resolve().parent / "library"

# Required keys that must be present (and non-empty after strip) in frontmatter.
_REQUIRED_FIELDS = ("name", "description", "when_to_use")


def library_root() -> Path:
    return _LIBRARY_ROOT


def _split_frontmatter(text: str) -> tuple[str | None, str]:
    """Return `(frontmatter_yaml, body_markdown)`.

    Looks for a leading ``---`` fence (optionally preceded by a UTF-8 BOM /
    blank lines) and a closing ``---`` fence. If either is missing, returns
    ``(None, text)`` so the caller can warn and skip.
    """
    stripped = text.lstrip("\ufeff")
    if not stripped.startswith("---"):
        return None, text
    # Drop the opening fence line.
    rest = stripped[3:]
    # Tolerate `---\n` and `---\r\n` openings; reject inline content like ``---foo``.
    if rest.startswith("\n"):
        rest = rest[1:]
    elif rest.startswith("\r\n"):
        rest = rest[2:]
    else:
        return None, text
    # Find the closing fence at the start of a line.
    end_marker_lf = "\n---\n"
    end_marker_crlf = "\n---\r\n"
    end_marker_eof = "\n---"
    idx = rest.find(end_marker_lf)
    end_len = len(end_marker_lf)
    if idx < 0:
        idx = rest.find(end_marker_crlf)
        end_len = len(end_marker_crlf)
    if idx < 0:
        # Closing fence at very end of file (no trailing newline).
        if rest.endswith(end_marker_eof):
            idx = len(rest) - len(end_marker_eof)
            end_len = len(end_marker_eof)
        else:
            return None, text
    fm = rest[:idx]
    body = rest[idx + end_len :]
    return fm, body


def _coerce_string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        # Allow a single string (shorthand for one-item list).
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        out: list[str] = []
        for item in value:
            if isinstance(item, str):
                s = item.strip()
                if s:
                    out.append(s)
        return tuple(out)
    return ()


def _coerce_hooks(value: Any) -> Mapping[str, str]:
    if not isinstance(value, dict):
        return MappingProxyType({})
    out: dict[str, str] = {}
    for key, val in value.items():
        if not isinstance(key, str):
            continue
        if not isinstance(val, str):
            continue
        ks = key.strip()
        vs = val.strip()
        if ks and vs:
            out[ks] = vs
    return MappingProxyType(out)


def _coerce_context(value: Any, *, skill_id: str) -> str:
    if value is None:
        return "inline"
    if not isinstance(value, str):
        return "inline"
    normalized = value.strip().lower()
    if normalized in ("inline", "fork"):
        return normalized
    logger.warning(
        "skill_unknown_context_mode",
        skill_id=skill_id,
        context=value,
    )
    return "inline"


def _parse_skill_md(skill_dir: Path) -> SkillManifest | None:
    """Parse a skill from `<skill_dir>/SKILL.md` frontmatter.

    Returns ``None`` (and logs a warning) when the file is missing, the
    frontmatter is malformed, or any required field is empty. We never raise
    here so a single bad skill cannot prevent backend startup.
    """
    md_path = skill_dir / "SKILL.md"
    if not md_path.is_file():
        logger.warning("skill_md_missing", path=str(skill_dir))
        return None

    legacy_manifest = skill_dir / "manifest.json"
    if legacy_manifest.is_file():
        logger.warning(
            "skill_legacy_manifest_present",
            path=str(legacy_manifest),
            note=(
                "manifest.json is deprecated; metadata must live in SKILL.md "
                "frontmatter."
            ),
        )

    try:
        raw_bytes = md_path.read_bytes()
    except OSError as exc:
        logger.warning("skill_md_read_failed", path=str(md_path), error=str(exc))
        return None
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        logger.warning("skill_md_decode_failed", path=str(md_path), error=str(exc))
        return None

    frontmatter, _body = _split_frontmatter(text)
    if frontmatter is None:
        logger.warning(
            "skill_frontmatter_missing",
            path=str(md_path),
            hint=(
                "Expected a YAML block delimited by `---` fences at the top "
                "of SKILL.md."
            ),
        )
        return None

    try:
        data = yaml.safe_load(frontmatter)
    except yaml.YAMLError as exc:
        logger.warning(
            "skill_frontmatter_invalid_yaml",
            path=str(md_path),
            error=str(exc),
        )
        return None
    if not isinstance(data, dict):
        logger.warning(
            "skill_frontmatter_not_mapping",
            path=str(md_path),
            type=type(data).__name__,
        )
        return None

    # Required fields validation.
    for key in _REQUIRED_FIELDS:
        val = data.get(key)
        if not isinstance(val, str) or not val.strip():
            logger.warning(
                "skill_frontmatter_missing_required",
                path=str(md_path),
                field=key,
            )
            return None

    # `name` doubles as the canonical id (filesystem dirname must match).
    sid = str(data["name"]).strip()
    if not sid:
        return None
    if sid != skill_dir.name:
        logger.warning(
            "skill_id_dir_mismatch",
            path=str(md_path),
            frontmatter_name=sid,
            dir_name=skill_dir.name,
            note="Using frontmatter `name` as canonical id.",
        )

    raw_version = data.get("version")
    if isinstance(raw_version, str) and raw_version.strip():
        version = raw_version.strip()
    elif isinstance(raw_version, (int, float)):
        version = str(raw_version)
    else:
        if raw_version is not None:
            logger.warning(
                "skill_invalid_version",
                path=str(md_path),
                value=repr(raw_version),
            )
        version = "1"

    raw_priority = data.get("priority", 50)
    try:
        priority = int(raw_priority)
    except (TypeError, ValueError):
        logger.warning(
            "skill_invalid_priority",
            path=str(md_path),
            value=repr(raw_priority),
        )
        priority = 50

    enabled_by_default = bool(data.get("enabled_by_default", True))

    if "allowed_tools" in data:
        raw_allowed = data.get("allowed_tools")
    else:
        raw_allowed = data.get("allowed-tools")
    allowed_tools = _coerce_string_tuple(raw_allowed)
    paths = _coerce_string_tuple(data.get("paths"))
    aliases = _coerce_string_tuple(data.get("aliases"))

    display_name_raw = data.get("display_name") or data.get("title") or sid
    display_name = str(display_name_raw).strip() or sid

    context_mode = _coerce_context(data.get("context"), skill_id=sid)

    raw_agent = data.get("agent")
    if isinstance(raw_agent, str) and raw_agent.strip():
        agent: str | None = raw_agent.strip()
    else:
        agent = None

    hooks = _coerce_hooks(data.get("hooks"))

    return SkillManifest(
        id=sid,
        display_name=display_name,
        description=str(data["description"]).strip(),
        when_to_use=str(data["when_to_use"]).strip(),
        priority=priority,
        enabled_by_default=enabled_by_default,
        allowed_tools=allowed_tools,
        version=version,
        paths=paths,
        aliases=aliases,
        context=context_mode,  # type: ignore[arg-type]
        agent=agent,
        hooks=hooks,
    )


def load_skill_body(skill_dir: Path) -> str | None:
    """Return the markdown body of `SKILL.md` with the frontmatter stripped.

    Honors :data:`MAX_SKILL_BODY_BYTES` and :data:`MAX_SKILL_BODY_CHARS`.
    """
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
    _frontmatter, body = _split_frontmatter(text)
    body = body.lstrip("\r\n")
    if not body.strip():
        # Fallback: if there is no body after the frontmatter, fall back to
        # the entire file so the caller can still see something.
        body = text
    if len(body) > MAX_SKILL_BODY_CHARS:
        body = body[:MAX_SKILL_BODY_CHARS]
    return body


def load_skill_preview_markdown(skill_dir: Path) -> str | None:
    """Return the markdown document portion used by the catalog preview UI.

    This deliberately stays separate from :func:`load_skill_body`, whose
    output is the runtime protocol payload consumed by the Skill tool. The
    catalog endpoint exposes frontmatter fields separately, so preview markdown
    should not inherit runtime-only fallbacks or additions.
    """
    md = skill_dir / "SKILL.md"
    if not md.is_file():
        return None
    try:
        raw = md.read_bytes()
    except OSError as exc:
        logger.warning("skill_preview_read_failed", path=str(md), error=str(exc))
        return None
    if len(raw) > MAX_SKILL_BODY_BYTES:
        logger.warning("skill_preview_too_large", path=str(md), bytes=len(raw))
        return None
    text = raw.decode("utf-8", errors="replace")
    frontmatter, body = _split_frontmatter(text)
    preview = body.lstrip("\r\n") if frontmatter is not None else text
    if len(preview) > MAX_SKILL_BODY_CHARS:
        preview = preview[:MAX_SKILL_BODY_CHARS]
    return preview


def _normalize_source_file_name(file_name: str) -> str | None:
    if not file_name or "\\" in file_name:
        return None
    path = PurePosixPath(file_name)
    if path.is_absolute() or any(part in ("", ".", "..") for part in path.parts):
        return None
    return path.as_posix()


def load_skill_source_file_markdown(skill_dir: Path, file_name: str) -> str | None:
    """Return markdown for a source file inside the skill directory tree."""
    normalized = _normalize_source_file_name(file_name)
    if normalized is None:
        return None
    md = (skill_dir / normalized).resolve()
    root = skill_dir.resolve()
    if not md.is_relative_to(root):
        return None
    if not md.is_file() or md.suffix.lower() != ".md":
        return None
    if normalized == "SKILL.md":
        return load_skill_preview_markdown(skill_dir)
    try:
        raw = md.read_bytes()
    except OSError as exc:
        logger.warning("skill_source_file_read_failed", path=str(md), error=str(exc))
        return None
    if len(raw) > MAX_SKILL_BODY_BYTES:
        logger.warning("skill_source_file_too_large", path=str(md), bytes=len(raw))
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
        manifest = _parse_skill_md(entry)
        if manifest is not None:
            out[manifest.id] = manifest
    return out
