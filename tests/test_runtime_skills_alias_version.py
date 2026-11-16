"""Alias resolution + catalog version-suffix tests."""

from __future__ import annotations

import logging

# Trigger orchestrator import first so the skills package can finish loading
# without hitting the known circular import path through `tools.py`.
import vestry.orchestrator.tool_runtime_context  # noqa: F401
from vestry.runtime.skills import registry as registry_module
from vestry.runtime.skills.catalog_formatter import format_skill_catalog_markdown
from vestry.runtime.skills.models import SkillManifest
from vestry.runtime.skills.registry import SkillRegistry


def _registry_with(*manifests: SkillManifest) -> SkillRegistry:
    return SkillRegistry({m.id: m for m in manifests})


def test_cached_default_registry_refreshes_when_skill_files_change(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(registry_module, "library_root", lambda: tmp_path)

    def load_from_tmp() -> dict[str, SkillManifest]:
        manifests: dict[str, SkillManifest] = {}
        for skill_md in sorted(tmp_path.glob("*/SKILL.md")):
            skill_id = skill_md.parent.name
            manifests[skill_id] = SkillManifest(
                id=skill_id,
                display_name=skill_id,
                description="d",
                when_to_use="w",
            )
        return manifests

    monkeypatch.setattr(registry_module, "load_all_manifests", load_from_tmp)
    registry_module.clear_skill_registry_cache()
    try:
        first_dir = tmp_path / "first-skill"
        first_dir.mkdir()
        (first_dir / "SKILL.md").write_text("first", encoding="utf-8")

        first_registry = registry_module.get_skill_registry()
        assert first_registry.get("first-skill") is not None

        second_dir = tmp_path / "second-skill"
        second_dir.mkdir()
        (second_dir / "SKILL.md").write_text("second", encoding="utf-8")

        # Request hot paths keep the immutable snapshot. Package/development
        # changes explicitly refresh, or become visible after the rescan TTL.
        assert registry_module.get_skill_registry() is first_registry
        refreshed_registry = registry_module.get_skill_registry(refresh=True)
        assert refreshed_registry.get("second-skill") is not None
        assert refreshed_registry is not first_registry
    finally:
        registry_module.clear_skill_registry_cache()


def test_alias_resolves_to_canonical() -> None:
    budget = SkillManifest(
        id="budget-reallocation",
        display_name="Budget",
        description="Budget skill",
        when_to_use="Budget changes",
        aliases=("budget-fit", "allocation-review"),
    )
    registry = _registry_with(budget)

    assert registry.get("budget-reallocation") is budget
    assert registry.get("budget-fit") is budget
    assert registry.get("allocation-review") is budget
    assert registry.get("missing-alias") is None
    assert registry.resolve_alias("budget-fit") == "budget-reallocation"
    assert registry.resolve_alias("budget-reallocation") == "budget-reallocation"
    assert registry.resolve_alias("missing") is None


def test_alias_collision_keeps_first(caplog) -> None:
    a = SkillManifest(
        id="a",
        display_name="A",
        description="d",
        when_to_use="w",
        priority=90,
        aliases=("shared",),
    )
    b = SkillManifest(
        id="b",
        display_name="B",
        description="d",
        when_to_use="w",
        priority=50,
        aliases=("shared",),
    )
    with caplog.at_level(logging.WARNING):
        registry = _registry_with(a, b)
    # Higher-priority `a` wins the alias.
    assert registry.resolve_alias("shared") == "a"


def test_alias_conflicts_with_canonical_id_dropped(caplog) -> None:
    a = SkillManifest(id="a", display_name="A", description="d", when_to_use="w")
    b = SkillManifest(
        id="b",
        display_name="B",
        description="d",
        when_to_use="w",
        aliases=("a",),
    )
    with caplog.at_level(logging.WARNING):
        registry = _registry_with(a, b)
    # `a` resolves to itself, not to `b`.
    assert registry.resolve_alias("a") == "a"


def test_listing_line_uses_budget_for_scope_not_internal_version() -> None:
    skill = SkillManifest(
        id="x",
        display_name="X",
        description="A short description.",
        when_to_use="When asked.",
        version="3",
    )
    line = skill.listing_line(max_chars=len("When asked."))
    assert line == "When asked."
    assert skill.version == "3"


def test_catalog_lists_call_identity_and_scope() -> None:
    s1 = SkillManifest(
        id="s1",
        display_name="S1",
        description="d1",
        when_to_use="w1",
        version="2",
        priority=10,
    )
    s2 = SkillManifest(
        id="s2",
        display_name="S2",
        description="d2",
        when_to_use="w2",
        version="7",
        priority=20,
    )
    registry = _registry_with(s1, s2)
    out = format_skill_catalog_markdown(registry)
    assert out.splitlines() == ["- `s2`: w2", "- `s1`: w1"]
