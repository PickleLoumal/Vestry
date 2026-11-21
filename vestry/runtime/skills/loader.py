"""Load built-in skills from vestry/runtime/skills/library/<id>/.

Skill metadata lives in the YAML frontmatter at the top of each `SKILL.md`,
mirroring the Claude Code skill layout.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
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


def skill_body_from_bytes(raw: bytes) -> str | None:
    """Decode the protocol body from the bounded bytes supplied by the reader."""
    text = raw.decode("utf-8", errors="replace")
    _frontmatter, body = _split_frontmatter(text)
    body = body.lstrip("\r\n")
    return body[:MAX_SKILL_BODY_CHARS] if body.strip() else None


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
    return skill_body_from_bytes(raw)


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


MAX_PLUGIN_SKILL_FILES = 1000
MAX_PLUGIN_SKILL_BYTES = 20 * 1024 * 1024


def validate_plugin_skill_files(
    files: Mapping[str, bytes],
    *,
    canonical_id: str,
    revision: str,
    expected_digests: Mapping[str, str] | None = None,
) -> tuple[SkillManifest, dict[str, str]]:
    """Validate one complete portable skill before publishing its revision.

    Portable packages require only name and description. They do not need to
    adopt Vestry's stricter built-in authoring schema or filesystem identifiers.
    The package importer and runtime directory loader use this same contract.
    """
    if (
        "SKILL.md" not in files
        or len(files) > MAX_PLUGIN_SKILL_FILES
        or sum(map(len, files.values())) > MAX_PLUGIN_SKILL_BYTES
    ):
        raise ValueError("Plugin skill resource inventory exceeds limits")
    digests = {}
    for name, raw in files.items():
        path = PurePosixPath(name)
        if (
            not name
            or "\\" in name
            or path.is_absolute()
            or any(part in {"", ".", ".."} for part in name.split("/"))
            or path.suffix.lower() != ".md"
            or len(raw) > MAX_SKILL_BODY_BYTES
        ):
            raise ValueError("Plugin skill resource is invalid or exceeds limits")
        text = raw.decode("utf-8")
        if name != "SKILL.md" and len(text) > MAX_SKILL_BODY_CHARS:
            raise ValueError("Plugin skill companion exceeds character limit")
        digests[name] = hashlib.sha256(raw).hexdigest()
    if expected_digests is not None and digests != {
        name: digest
        for name, digest in expected_digests.items()
        if PurePosixPath(name).suffix.lower() == ".md"
    }:
        raise ValueError("Plugin skill package integrity changed")
    frontmatter, body = _split_frontmatter(files["SKILL.md"].decode("utf-8"))
    if frontmatter is None or not body.strip() or len(body) > MAX_SKILL_BODY_CHARS:
        raise ValueError("Plugin skill requires bounded frontmatter and protocol")
    try:
        data = yaml.safe_load(frontmatter)
    except yaml.YAMLError as exc:
        raise ValueError("Plugin skill has invalid YAML frontmatter") from exc
    if not isinstance(data, dict):
        raise ValueError("Plugin skill frontmatter must be an object")
    for key in ("name", "description"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f"Plugin skill requires {key}")
        if len(data[key]) > 2000:
            raise ValueError(f"Plugin skill {key} exceeds metadata limit")
    display_name = data.get("display_name", data["name"])
    when_to_use = data.get("when_to_use", data["description"])
    if not isinstance(display_name, str) or not isinstance(when_to_use, str):
        raise ValueError("Plugin skill display metadata must be strings")
    if len(display_name) > 2000 or len(when_to_use) > 2000:
        raise ValueError("Plugin skill display metadata exceeds limit")
    return (
        SkillManifest(
            id=canonical_id,
            display_name=display_name.strip(),
            description=data["description"].strip(),
            when_to_use=when_to_use.strip(),
            version=revision,
            priority=0,
        ),
        digests,
    )


def load_plugin_skill(
    skill_dir: Path,
    *,
    canonical_id: str,
    revision: str,
    expected_digests: Mapping[str, str] | None = None,
) -> tuple[SkillManifest, dict[str, str]]:
    """Read a directory with ingress bounds, then validate its portable contract."""
    if skill_dir.is_symlink():
        raise ValueError("Plugin skill root cannot be a symbolic link")
    root = skill_dir.resolve(strict=True)
    files = {}
    total_bytes = 0
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() != ".md":
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            continue
        if len(files) >= MAX_PLUGIN_SKILL_FILES:
            raise ValueError("Plugin skill resource inventory exceeds limits")
        with path.open("rb") as stream:
            raw = stream.read(MAX_SKILL_BODY_BYTES + 1)
        total_bytes += len(raw)
        if len(raw) > MAX_SKILL_BODY_BYTES or total_bytes > MAX_PLUGIN_SKILL_BYTES:
            raise ValueError("Plugin skill resources exceed byte limits")
        files[path.relative_to(root).as_posix()] = raw
    return validate_plugin_skill_files(
        files,
        canonical_id=canonical_id,
        revision=revision,
        expected_digests=expected_digests,
    )
