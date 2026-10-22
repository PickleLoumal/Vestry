"""Registered prompt identities, bundled defaults and active managed revisions.

Markdown files under :mod:`vestry.prompts` are bundled defaults. The
manifest in ``prompts.yaml`` is the only allowed lookup table for runtime
prompt ids. Only explicitly managed ids accept compatible remote revisions;
unknown ids still fail fast.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

PROMPTS_ROOT = Path(__file__).resolve().parent
PROMPTS_MANIFEST_PATH = PROMPTS_ROOT / "prompts.yaml"
SKILLS_INDEX_PATH = PROMPTS_ROOT / "skills-index.yaml"
_TEMPLATE_VAR_RE = re.compile(r"{{\s*([A-Za-z_][A-Za-z0-9_]*)\s*}}")


class PromptRegistryError(RuntimeError):
    """Base error for prompt registry failures."""


class UnknownPromptError(PromptRegistryError, KeyError):
    """Raised when a prompt id is not registered."""


class PromptTemplateError(PromptRegistryError):
    """Raised when a prompt template cannot be rendered strictly."""


@dataclass(frozen=True, slots=True)
class PromptManifest:
    id: str
    purpose: str
    owner: str
    agent: str
    source: str
    runtime_entrypoint: str
    status: str
    managed: bool = False
    langfuse_name: str | None = None

    @property
    def source_path(self) -> Path:
        return (PROMPTS_ROOT / self.source).resolve()


@dataclass(frozen=True, slots=True)
class SkillManifest:
    id: str
    purpose: str
    source: str
    status: str

    @property
    def source_path(self) -> Path:
        return (PROMPTS_ROOT / self.source).resolve()


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}
    if not isinstance(raw, dict):
        raise PromptRegistryError(f"{path.name} must contain a mapping")
    return raw


def _manifest_from_raw(raw: object) -> PromptManifest:
    if not isinstance(raw, Mapping):
        raise PromptRegistryError("Each prompt manifest entry must be a mapping")
    required = {
        "id",
        "purpose",
        "owner",
        "agent",
        "source",
        "runtime_entrypoint",
        "status",
    }
    missing = sorted(required - set(raw))
    if missing:
        raise PromptRegistryError(
            f"Prompt manifest entry is missing required fields: {', '.join(missing)}"
        )
    manifest = PromptManifest(
        id=str(raw["id"]),
        purpose=str(raw["purpose"]),
        owner=str(raw["owner"]),
        agent=str(raw["agent"]),
        source=str(raw["source"]),
        runtime_entrypoint=str(raw["runtime_entrypoint"]),
        status=str(raw["status"]),
        managed=raw.get("managed") is True,
        langfuse_name=raw.get("langfuse_name"),
    )
    if not manifest.id.strip() or "/" not in manifest.id:
        raise PromptRegistryError(f"Invalid prompt id: {manifest.id!r}")
    if manifest.managed and (
        not isinstance(manifest.langfuse_name, str)
        or not manifest.langfuse_name.strip()
        or manifest.langfuse_name != manifest.langfuse_name.strip()
        or "/" in manifest.langfuse_name
    ):
        raise PromptRegistryError("Managed prompts require a root-level Langfuse name")
    if not manifest.source_path.is_relative_to(PROMPTS_ROOT.resolve()):
        raise PromptRegistryError(
            f"Prompt source for {manifest.id!r} must stay within "
            f"{PROMPTS_ROOT.name}: {manifest.source}"
        )
    if not manifest.source_path.is_file():
        raise PromptRegistryError(
            f"Prompt source for {manifest.id!r} does not exist: {manifest.source}"
        )
    return manifest


def _skill_manifest_from_raw(raw: object) -> SkillManifest:
    if not isinstance(raw, Mapping):
        raise PromptRegistryError("Each skill index entry must be a mapping")
    required = {"id", "purpose", "source", "status"}
    missing = sorted(required - set(raw))
    if missing:
        raise PromptRegistryError(
            f"Skill index entry is missing required fields: {', '.join(missing)}"
        )
    manifest = SkillManifest(
        id=str(raw["id"]),
        purpose=str(raw["purpose"]),
        source=str(raw["source"]),
        status=str(raw["status"]),
    )
    if not manifest.source_path.is_file():
        raise PromptRegistryError(
            f"Skill source for {manifest.id!r} does not exist: {manifest.source}"
        )
    return manifest


@lru_cache(maxsize=1)
def _prompt_manifest_map() -> dict[str, PromptManifest]:
    raw = _load_yaml(PROMPTS_MANIFEST_PATH)
    entries = raw.get("prompts")
    if not isinstance(entries, list):
        raise PromptRegistryError("prompts.yaml must contain a 'prompts' list")

    manifests: dict[str, PromptManifest] = {}
    for item in entries:
        manifest = _manifest_from_raw(item)
        if manifest.id in manifests:
            raise PromptRegistryError(f"Duplicate prompt id: {manifest.id}")
        if manifest.managed and any(
            existing.langfuse_name == manifest.langfuse_name
            for existing in manifests.values()
            if existing.managed
        ):
            raise PromptRegistryError("Duplicate managed Langfuse name")
        manifests[manifest.id] = manifest
    return manifests


@lru_cache(maxsize=1)
def _skill_manifest_map() -> dict[str, SkillManifest]:
    raw = _load_yaml(SKILLS_INDEX_PATH)
    entries = raw.get("skills")
    if not isinstance(entries, list):
        raise PromptRegistryError("skills-index.yaml must contain a 'skills' list")

    manifests: dict[str, SkillManifest] = {}
    for item in entries:
        manifest = _skill_manifest_from_raw(item)
        if manifest.id in manifests:
            raise PromptRegistryError(f"Duplicate skill id: {manifest.id}")
        manifests[manifest.id] = manifest
    return manifests


@lru_cache(maxsize=128)
def _read_prompt_source(prompt_id: str) -> str:
    manifest = get_prompt_manifest(prompt_id)
    return manifest.source_path.read_text(encoding="utf-8").strip()


def get_prompt_manifest(prompt_id: str) -> PromptManifest:
    try:
        return _prompt_manifest_map()[prompt_id]
    except KeyError as exc:
        raise UnknownPromptError(f"Prompt id is not registered: {prompt_id}") from exc


def list_registered_prompts() -> list[PromptManifest]:
    return sorted(_prompt_manifest_map().values(), key=lambda item: item.id)


def list_registered_skills() -> list[SkillManifest]:
    return sorted(_skill_manifest_map().values(), key=lambda item: item.id)


def _render_template(template: str, variables: Mapping[str, Any] | None) -> str:
    variables = variables or {}
    missing = sorted(
        {
            match.group(1)
            for match in _TEMPLATE_VAR_RE.finditer(template)
            if match.group(1) not in variables
        }
    )
    if missing:
        raise PromptTemplateError(
            f"Missing prompt template variables: {', '.join(missing)}"
        )

    def replace(match: re.Match[str]) -> str:
        return str(variables[match.group(1)])

    return _TEMPLATE_VAR_RE.sub(replace, template)


def get_prompt(
    prompt_id: str,
    vars: Mapping[str, Any] | None = None,
) -> str:
    """Load and strictly render a registered prompt id."""

    manifest = get_prompt_manifest(prompt_id)
    source = _read_prompt_source(prompt_id)
    if manifest.managed:
        from vestry.prompts.remote import active_prompt

        revision = active_prompt(prompt_id)
        if revision is not None:
            source = revision.text
    return _render_template(source, vars)


def render_prompt(
    prompt_id: str,
    sections: Mapping[str, str] | None = None,
) -> str:
    """Render a prompt with named markdown sections as template variables."""

    return get_prompt(prompt_id, vars=sections)


def get_fallback(prompt_name: str) -> str | None:
    """Compatibility lookup for legacy callers.

    Unknown ids still return ``None`` for old tests and setup scripts, but
    runtime assembly uses :func:`get_prompt`, which fails on unregistered ids.
    """

    try:
        return get_prompt(prompt_name)
    except UnknownPromptError:
        return None


def list_prompts() -> list[str]:
    return [manifest.id for manifest in list_registered_prompts()]


def get_prompts_by_category() -> dict[str, list[str]]:
    categories: dict[str, list[str]] = {}
    for manifest in list_registered_prompts():
        category = manifest.id.rsplit("/", 1)[0]
        categories.setdefault(category, []).append(manifest.id)
    return categories


def clear_prompt_registry_caches() -> None:
    _prompt_manifest_map.cache_clear()
    _skill_manifest_map.cache_clear()
    _read_prompt_source.cache_clear()


FALLBACK_REGISTRY: dict[str, str] = {
    manifest.id: get_prompt(manifest.id) for manifest in list_registered_prompts()
}


__all__ = [
    "FALLBACK_REGISTRY",
    "PROMPTS_MANIFEST_PATH",
    "PROMPTS_ROOT",
    "SKILLS_INDEX_PATH",
    "PromptManifest",
    "PromptRegistryError",
    "PromptTemplateError",
    "SkillManifest",
    "UnknownPromptError",
    "clear_prompt_registry_caches",
    "get_fallback",
    "get_prompt",
    "get_prompt_manifest",
    "get_prompts_by_category",
    "list_prompts",
    "list_registered_prompts",
    "list_registered_skills",
    "render_prompt",
]
