"""Unit tests for the conditional skill activation matcher."""

from __future__ import annotations

# Trigger orchestrator import first so `vestry.runtime.skills` modules see a
# fully-initialized orchestrator package (avoids a known circular import path
# via `vestry.orchestrator.tools` -> `skill_tool`).
import vestry.orchestrator.tool_runtime_context  # noqa: F401
from vestry.runtime.skills.catalog_formatter import format_skill_catalog_markdown
from vestry.runtime.skills.models import SkillManifest, UserSkillPreferences
from vestry.runtime.skills.path_matcher import match_skill_paths
from vestry.runtime.skills.registry import SkillRegistry


def test_empty_patterns_always_match() -> None:
    assert match_skill_paths(()) is True
    assert match_skill_paths(None) is True
    assert (
        match_skill_paths(
            (),
            current_route="/anywhere",
            active_ledger_id="demo",
            actor_role="owner",
        )
        is True
    )


def test_route_glob_double_star() -> None:
    patterns = ("/budgets/**",)
    assert match_skill_paths(patterns, current_route="/budgets/123") is True
    assert match_skill_paths(patterns, current_route="/budgets/123/edit") is True
    assert match_skill_paths(patterns, current_route="/budgets") is True
    assert match_skill_paths(patterns, current_route="/quant/abc") is False
    assert match_skill_paths(patterns, current_route=None) is False


def test_route_exact_pattern() -> None:
    assert match_skill_paths(("/quant",), current_route="/quant") is True
    assert match_skill_paths(("/quant",), current_route="/quant/abc") is False


def test_ledger_pattern() -> None:
    patterns = ("ledger:demo",)
    assert match_skill_paths(patterns, active_ledger_id="demo") is True
    assert match_skill_paths(patterns, active_ledger_id="other") is False
    assert match_skill_paths(patterns, active_ledger_id=None) is False


def test_actor_role_pattern() -> None:
    patterns = ("actor_role:owner",)
    assert match_skill_paths(patterns, actor_role="owner") is True
    assert match_skill_paths(patterns, actor_role="viewer") is False
    assert match_skill_paths(patterns, actor_role=None) is False


def test_combination_any_match_wins() -> None:
    patterns = ("/budgets/**", "ledger:demo", "actor_role:owner")
    assert (
        match_skill_paths(
            patterns,
            current_route="/quant",
            active_ledger_id="other",
            actor_role="owner",
        )
        is True
    )
    assert (
        match_skill_paths(
            patterns,
            current_route="/quant",
            active_ledger_id="other",
            actor_role="viewer",
        )
        is False
    )


def test_unknown_prefix_does_not_match() -> None:
    assert match_skill_paths(("garbage:value",), current_route="/anything") is False


def _registry_with(*manifests: SkillManifest) -> SkillRegistry:
    return SkillRegistry({m.id: m for m in manifests})


def test_catalog_filter_hides_skill_when_route_mismatches() -> None:
    travel = SkillManifest(
        id="travel-budget",
        display_name="Travel",
        description="Travel skill",
        when_to_use="Travel scenarios",
        priority=80,
        paths=("/budgets/**",),
    )
    fact = SkillManifest(
        id="fact-citation",
        display_name="Fact",
        description="Cite facts",
        when_to_use="Numeric answers",
        priority=90,
    )
    registry = _registry_with(travel, fact)
    prefs = UserSkillPreferences()

    on_budgets = format_skill_catalog_markdown(
        registry,
        prefs,
        activation_ctx={"current_route": "/budgets/123"},
    )
    assert "travel-budget" in on_budgets
    assert "fact-citation" not in on_budgets

    on_quant = format_skill_catalog_markdown(
        registry,
        prefs,
        activation_ctx={"current_route": "/quant"},
    )
    assert "travel-budget" not in on_quant
    assert "fact-citation" not in on_quant


def test_catalog_no_activation_ctx_keeps_legacy_behavior() -> None:
    travel = SkillManifest(
        id="travel-budget",
        display_name="Travel",
        description="Travel skill",
        when_to_use="Travel scenarios",
        priority=80,
        paths=("/budgets/**",),
    )
    registry = _registry_with(travel)
    prefs = UserSkillPreferences()
    out = format_skill_catalog_markdown(registry, prefs)
    assert "travel-budget" in out
