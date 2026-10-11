"""Load built-in skills from vestry/runtime/skills/library/<id>/.

Skill metadata lives in the YAML frontmatter at the top of each `SKILL.md`,
mirroring the Claude Code skill layout.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from vestry.logging import get_logger
from vestry.runtime.skills.constants import MAX_SKILL_BODY_BYTES, MAX_SKILL_BODY_CHARS
from vestry.runtime.skills.models import SKILL_DOMAINS, SkillManifest

logger = get_logger(__name__)

_LIBRARY_ROOT = Path(__file__).resolve().parent / "library"

# Built-in skills have one explicit authoring schema. Unknown and malformed
# fields reject the manifest instead of activating an implied compatibility
# path or an execution mode the runtime does not own.
_REQUIRED_STRING_FIELDS = (
    "name",
    "display_name",
    "version",
    "description",
    "when_to_use",
)
_ALLOWED_FIELDS = frozenset(
    {
        *_REQUIRED_STRING_FIELDS,
        "priority",
        "allowed_tools",
        "aliases",
        "domain",
    }
)


def library_root() -> Path:
    return _LIBRARY_ROOT


def _split_frontmatter(text: str) -> tuple[str | None, str]:
    """Return `(frontmatter_yaml, body_markdown)`.

    Looks for a leading ``---`` fence (optionally preceded by a UTF-8 BOM /
    blank lines) and a closing ``---`` fence. If either is missing, returns
    ``(None, text)`` so the caller can report invalid frontmatter.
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


def _string_tuple_field(
    data: dict[str, Any], *, field: str, path: Path
) -> tuple[str, ...]:
    raw = data.get(field, [])
    if not isinstance(raw, list) or any(
        not isinstance(item, str) or not item.strip() for item in raw
    ):
        raise ValueError(
            f"Invalid runtime skill {path}: {field} must be a list of non-empty strings"
        )
    return tuple(item.strip() for item in raw)


def _parse_skill_md(skill_dir: Path) -> SkillManifest:
    """Validate one bundled protocol. Invalid built-ins are configuration errors."""
    md_path = skill_dir / "SKILL.md"
    try:
        raw = md_path.read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Invalid runtime skill {md_path}: {exc}") from exc
    if len(raw) > MAX_SKILL_BODY_BYTES:
        raise ValueError(f"Invalid runtime skill {md_path}: file exceeds byte limit")
    frontmatter, body = _split_frontmatter(text)
    if frontmatter is None:
        raise ValueError(f"Invalid runtime skill {md_path}: missing YAML frontmatter")
    if not body.strip():
        raise ValueError(f"Invalid runtime skill {md_path}: empty protocol body")
    if len(body.lstrip("\r\n")) > MAX_SKILL_BODY_CHARS:
        raise ValueError(
            f"Invalid runtime skill {md_path}: protocol exceeds character limit"
        )
    try:
        data = yaml.safe_load(frontmatter)
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid runtime skill {md_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(
            f"Invalid runtime skill {md_path}: frontmatter must be a mapping"
        )

    unknown_fields = sorted(str(key) for key in data if key not in _ALLOWED_FIELDS)
    if unknown_fields:
        raise ValueError(
            f"Invalid runtime skill {md_path}: unknown fields {unknown_fields}"
        )
    for key in _REQUIRED_STRING_FIELDS:
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"Invalid runtime skill {md_path}: {key} must be a non-empty string"
            )
    sid = data["name"].strip()
    if sid != skill_dir.name:
        raise ValueError(
            f"Invalid runtime skill {md_path}: name {sid!r} must match directory"
        )
    priority = data.get("priority")
    if not isinstance(priority, int) or isinstance(priority, bool):
        raise ValueError(
            f"Invalid runtime skill {md_path}: priority must be an integer"
        )

    domain = data.get("domain", "general")
    if not isinstance(domain, str) or domain not in SKILL_DOMAINS:
        raise ValueError(f"Invalid runtime skill {md_path}: invalid domain {domain!r}")

    return SkillManifest(
        id=sid,
        display_name=data["display_name"].strip(),
        description=data["description"].strip(),
        when_to_use=data["when_to_use"].strip(),
        priority=priority,
        allowed_tools=_string_tuple_field(data, field="allowed_tools", path=md_path),
        version=data["version"].strip(),
        aliases=_string_tuple_field(data, field="aliases", path=md_path),
        domain=domain,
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
        return None
    if len(body) > MAX_SKILL_BODY_CHARS:
        body = body[:MAX_SKILL_BODY_CHARS]
    return body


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
        return load_skill_body(skill_dir)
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
        raise ValueError(f"Invalid runtime skill library: {_LIBRARY_ROOT} is missing")
    for entry in sorted(_LIBRARY_ROOT.iterdir()):
        if not entry.is_dir():
            continue
        manifest = _parse_skill_md(entry)
        out[manifest.id] = manifest
    return out
