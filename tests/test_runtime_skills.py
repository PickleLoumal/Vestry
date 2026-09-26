"""Tests for runtime Skill registry, catalog budgeting, and tool handler."""

from __future__ import annotations

from pathlib import Path

import pytest

from vestry.orchestrator.tool_runtime_context import (
    reset_active_tool_runtime_state,
    set_active_tool_runtime_state,
)
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.skills.catalog_formatter import (
    format_skill_catalog_markdown,
    skill_runtime_section,
)
from vestry.runtime.skills.context import skill_invocation_scope
from vestry.runtime.skills.loader import (
    _parse_skill_md,
    load_skill_body,
)
from vestry.runtime.skills.models import SkillManifest
from vestry.runtime.skills.registry import SkillRegistry
from vestry.runtime.skills.skill_tool import skill_tool_handler
from vestry.runtime.skills.visibility import user_visible_skill_manifests


def test_format_skill_catalog_respects_budget() -> None:
    manifests = {
        f"s{i}": SkillManifest(
            id=f"s{i}",
            display_name=f"S{i}",
            description="x" * 400,
            when_to_use="y" * 400,
            priority=50 - i,
        )
        for i in range(30)
    }
    registry = SkillRegistry(manifests)
    out = format_skill_catalog_markdown(registry, context_window_tokens=None)
    # Adaptive budgeting trims descriptions but never drops a skill: every id
    # must still be discoverable (matches Claude Code formatCommandsWithinBudget).
    for skill_id in manifests:
        assert f"`{skill_id}`" in out
    assert "(additional skills omitted" not in out
    assert len(out) <= 9000


def test_format_skill_catalog_names_only_fallback() -> None:
    # Many skills + a tiny budget forces per-entry desc below MIN_LISTING_DESC_CHARS,
    # so the catalog degrades to names-only — but still lists every skill.
    manifests = {
        f"skill-{i:03d}": SkillManifest(
            id=f"skill-{i:03d}",
            display_name=f"Skill {i}",
            description="d" * 200,
            when_to_use="w" * 200,
            priority=10,
        )
        for i in range(400)
    }
    registry = SkillRegistry(manifests)
    out = format_skill_catalog_markdown(registry, context_window_tokens=None)
    listed = [line for line in out.splitlines() if line.startswith("- ")]
    assert len(listed) == len(manifests)
    for skill_id in manifests:
        assert f"`{skill_id}`" in out
    # Names-only: no entry carries a description separator.
    assert all(": " not in line for line in listed)


def test_skill_runtime_section_has_general_blocking_mandate() -> None:
    # Claim attribution is an internal, always-loaded protocol. It must not
    # depend on the classifier recommending it or on the model electing to call
    # Skill before it starts writing tool-backed conclusions.
    section = skill_runtime_section(catalog_markdown="- `demo`: demo skill")
    assert "BLOCKING REQUIREMENT" in section
    assert "user-visible conclusions" in section
    assert "Always-loaded internal protocols" in section
    assert "`fact-citation`" in section
    assert "## Evidence authoring contract" in section
    assert "**Copy the visible value annotation.**" in section
    assert "[value:<alias>]" not in section
    assert "Do not call `Skill` again for an always-loaded protocol" in section
    assert "`resource` (string, optional)" in section
    assert "Load the Skill entrypoint first" in section
    # No recommendations passed -> no "Recommended for this turn" block.
    assert "Recommended for this turn" not in section


def test_skill_runtime_section_without_skill_tool_omits_discovery_mandate() -> None:
    section = skill_runtime_section(
        catalog_markdown="- `demo`: demo skill",
        recommended_ids=["demo"],
        skill_tool_available=False,
    )

    assert "Always-loaded internal protocols" in section
    assert "Available skills (discovery only)" not in section
    assert "### Blocking rules" not in section
    assert "Recommended for this turn" not in section
    assert "`demo`" not in section


def test_skill_runtime_section_injects_recommended_ids() -> None:
    # Layer 3 remains responsible only for domain skills. The required
    # fact-citation protocol is already present independently of this list.
    section = skill_runtime_section(
        catalog_markdown="- `demo`: demo skill",
        recommended_ids=["fact-citation", "inv-stock-eval", "fs-dcf-model"],
    )
    assert "Recommended for this turn" in section
    assert "inv-stock-eval" in section
    assert "fs-dcf-model" in section
    recommended_block = section.split("Recommended for this turn", 1)[1]
    assert "BLOCKING REQUIREMENT" in recommended_block
    assert "fact-citation" not in recommended_block


def test_unified_prompt_receives_minimal_always_loaded_attribution_protocol() -> None:
    from vestry.orchestrator.prompts.system import (
        UNIFIED_AGENT_SYSTEM_PROMPT,
        build_unified_system_prompt,
    )

    # The static base delegates authoring to one compact server-owned protocol
    # instead of repeating its syntax or backend implementation details.
    assert "Load the **fact-citation**" not in UNIFIED_AGENT_SYSTEM_PROMPT
    assert "Apply the always-loaded Evidence authoring contract" in (
        UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "do not restart or rewrite the answer merely to self-audit" in (
        UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "never replace a failed computation with mental arithmetic" in (
        UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "For every other user-visible calculation, comparison, forecast" in (
        UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert (
        "including sums, differences, ratios, averages, rounding, conversions, "
        "forecasts, and scenario outputs" not in UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "Never present an unverified financial conclusion" not in (
        UNIFIED_AGENT_SYSTEM_PROMPT
    )
    assert "state the uncertainty and continue" in UNIFIED_AGENT_SYSTEM_PROMPT

    runtime_section = skill_runtime_section(catalog_markdown="- `demo`: demo skill")
    prompt = build_unified_system_prompt(skill_runtime_section=runtime_section)
    assert "`fact-citation` (already loaded)" in prompt
    assert "## Evidence authoring contract" in prompt
    assert "**Emit every producer value through a short reference.**" in prompt
    assert "The server renders the canonical display value" in " ".join(prompt.split())
    assert "**Keep scope inside the value's claim.**" in prompt
    assert (
        "entity, account/category, measure, aggregation, time, scenario, and "
        "field labels" in " ".join(prompt.split())
    )
    assert "same natural-language clause" in prompt
    assert "not catalog syntax such as `field=...`" in prompt
    assert "**Select refs; never invent them.**" in prompt
    assert "For every tool-backed amount" in " ".join(prompt.split())
    assert "Do not copy the number or unit into the draft" in " ".join(prompt.split())
    assert "Copy one complete `vN`" in " ".join(prompt.split())
    assert "**Cite factual claims on every turn.**" in prompt
    assert "**Make derivations reproducible.**" in prompt
    assert "**Use attributable Markdown surfaces.**" in prompt
    assert "**Attribution failure never manufactures a value.**" in prompt
    assert "describe the missing evidence without a numeric claim" in " ".join(
        prompt.split()
    )
    assert "**Never hand-write an unbound exact value.**" not in prompt
    assert "[value:e_a1b2c3d4e5f60718293a]" not in prompt
    assert "ToolResultSnapshot" not in prompt
    assert "AttributionGraphSnapshot" not in prompt
    assert "Post-hoc verification" not in prompt


def test_skill_runtime_section_ignores_empty_recommendations() -> None:
    section = skill_runtime_section(
        catalog_markdown="- `demo`: demo skill",
        recommended_ids=[],
    )
    assert "Recommended for this turn" not in section


def test_empty_skill_body_has_no_metadata_fallback(
    tmp_path: Path,
) -> None:
    skill_dir = tmp_path / "frontmatter-only"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: frontmatter-only\n"
        "description: Frontmatter only.\n"
        "when_to_use: Preview fallback coverage.\n"
        "---\n",
        encoding="utf-8",
    )

    runtime_body = load_skill_body(skill_dir)

    assert runtime_body is None


def test_skill_manifest_rejects_removed_compatibility_fields(tmp_path: Path) -> None:
    skill_dir = tmp_path / "strict-skill"
    skill_dir.mkdir()
    skill_md = skill_dir / "SKILL.md"

    def write(*, version: str, extra: str = "") -> None:
        skill_md.write_text(
            "---\n"
            "name: strict-skill\n"
            "display_name: Strict skill\n"
            f"version: {version}\n"
            "priority: 50\n"
            "description: Strict manifest.\n"
            "when_to_use: Test the manifest contract.\n"
            f"{extra}"
            "---\n\n"
            "# Strict skill\n",
            encoding="utf-8",
        )

    write(version='"2"')
    assert _parse_skill_md(skill_dir) is not None

    write(version='"2"', extra="context: inline\n")
    with pytest.raises(ValueError, match="Invalid runtime skill"):
        _parse_skill_md(skill_dir)

    write(version="2")
    with pytest.raises(ValueError, match="Invalid runtime skill"):
        _parse_skill_md(skill_dir)


def test_skill_registry_lists_real_source_files() -> None:
    registry = SkillRegistry.default()
    files = registry.list_source_files("inv-fundamental-analysis")
    nested_files = registry.list_source_files("mkt-etf-premium")

    assert files
    assert files[0] == "SKILL.md"
    assert all(file.endswith(".md") for file in files)
    assert "references/etf_premium_reference.md" in nested_files
    assert "references/gamma_squeeze_reference.md" in nested_files


def test_skill_registry_loads_real_source_file_content() -> None:
    registry = SkillRegistry.default()

    workflow = registry.load_source_file_markdown("budget-reallocation", "workflow.md")
    nested = registry.load_source_file_markdown(
        "mkt-etf-premium", "references/etf_premium_reference.md"
    )
    traversal = registry.load_source_file_markdown("budget-reallocation", "../SKILL.md")
    nested_traversal = registry.load_source_file_markdown(
        "mkt-etf-premium", "references/../SKILL.md"
    )
    missing = registry.load_source_file_markdown("budget-reallocation", "missing.md")

    assert workflow is not None
    assert workflow.startswith("# Workflow")
    assert nested is not None
    assert "ETF premium and discount reference" in nested
    assert traversal is None
    assert nested_traversal is None
    assert missing is None


def test_runtime_skill_library_contains_no_second_execution_surface() -> None:
    root = Path(__file__).parents[1] / "vestry/runtime/skills/library"
    executable_suffixes = {".js", ".py", ".sh", ".ts"}
    executable_names = {"package.json", "requirements.txt"}

    executable_resources = sorted(
        str(path.relative_to(root))
        for path in root.rglob("*")
        if path.is_file()
        and (path.suffix in executable_suffixes or path.name in executable_names)
    )

    assert executable_resources == []
    assert len(SkillRegistry.default().manifests_in_listing_order()) == len(
        tuple(root.glob("*/SKILL.md"))
    )


def test_user_visible_skill_catalog_excludes_internal_fact_citation() -> None:
    registry = SkillRegistry.default()
    public_ids = {manifest.id for manifest in user_visible_skill_manifests(registry)}

    assert registry.get("fact-citation") is not None
    assert "fact-citation" not in public_ids
    assert "budget-reallocation" in public_ids


@pytest.mark.asyncio
async def test_skill_tool_loads_fact_citation() -> None:
    state = ToolRuntimeState()
    token = set_active_tool_runtime_state(state)
    try:
        with skill_invocation_scope(actor="test-actor"):
            result = await skill_tool_handler({"skill": "fact-citation", "args": ""})
    finally:
        reset_active_tool_runtime_state(token)
    assert result.get("error") is not True
    assert result.get("summary") == "Learning fact citation skill"
    assert "protocol_markdown" in result
    assert (
        "**Emit every producer value through a short reference.**"
        in (result["protocol_markdown"])
    )
    assert "[value:<alias>]" not in result["protocol_markdown"]
    assert "[cite:vN,vM]" in result["protocol_markdown"]
    assert result.get("skill_id") == "fact-citation"
    protocol = result["protocol_markdown"]
    assert SkillRegistry.default().get("fact-citation").version == "23"
    assert "**Copy the visible value annotation.**" in protocol
    assert "The server validates that exact pair." in " ".join(protocol.split())
    assert "**Keep scope inside the value's claim.**" in protocol
    assert "same natural-language clause" in protocol
    assert "not catalog syntax such as `field=...`" in protocol
    assert "**Select refs; never invent them.**" in protocol
    assert "**Use attributable Markdown surfaces.**" in protocol
    assert "Never put an evidence-backed value" in " ".join(protocol.split())
    assert "inside a fenced code block" in " ".join(protocol.split())
    assert "When a tool exposes a `value_marker`" in " ".join(protocol.split())
    assert "**Keep authoring plumbing private.**" in protocol
    assert "never narrate how Vestry selected" in " ".join(protocol.split())
    assert "Ordinary product or business text" in " ".join(protocol.split())
    assert "Do not copy the number or unit into the draft" in " ".join(protocol.split())
    assert "Copy one complete `vN`" in " ".join(protocol.split())
    assert "合计 [HKD 4,603.31](value:v3)" in protocol
    assert "**Separate visible quantities from source pointers.**" in protocol
    assert "source/引用/来源 columns" in protocol
    assert "**Cite factual claims on every turn.**" in protocol
    assert "[cite:vN,vM]" in protocol
    assert "**Make derivations reproducible.**" in protocol
    assert "**Compare like with like.**" in protocol
    assert "Net-worth growth requires two dated net-worth observations" in " ".join(
        protocol.split()
    )
    assert "Sums, subtotals, averages, ratios, growth rates, differences" in " ".join(
        protocol.split()
    )
    assert "**Attribution failure never manufactures a value.**" in protocol
    assert "describe the missing evidence without a numeric claim" in " ".join(
        protocol.split()
    )
    assert "**Never hand-write an unbound exact value.**" not in protocol
    assert "ToolResultSnapshot" not in protocol
    assert "AttributionGraphSnapshot" not in protocol
    assert "Post-hoc verification" not in protocol


@pytest.mark.parametrize(
    "relative_path",
    [
        "vestry/runtime/skills/library/goal-builder/output-contract.md",
        "vestry/runtime/skills/library/mkt-market-data/SKILL.md",
        "vestry/runtime/skills/library/chain-of-thought/SKILL.md",
    ],
)
def test_domain_skills_delegate_to_the_single_evidence_authoring_contract(
    relative_path: str,
) -> None:
    """Domain skills must not redefine numeric or citation syntax."""

    text = (Path(__file__).parents[1] / relative_path).read_text(encoding="utf-8")
    normalized = " ".join(text.split())

    assert "[value:" not in text
    assert "Evidence authoring contract" in normalized
    assert "citation aliases" not in normalized
    assert "Write canonical display values" not in normalized


@pytest.mark.parametrize(
    ("skill_id", "expected_version"),
    [
        ("fact-citation", "21"),
        ("goal-builder", "7"),
        ("mkt-market-data", "5"),
        ("chain-of-thought", "3"),
        ("fs-earnings-analysis", "3"),
        ("fs-initiating-coverage", "3"),
    ],
)
def test_changed_evidence_contract_skills_have_auditable_versions(
    skill_id: str,
    expected_version: str,
) -> None:
    assert SkillRegistry.default().get(skill_id).version == expected_version


def test_reasoning_skill_does_not_reintroduce_numeric_shortcuts() -> None:
    root = Path(__file__).parents[1] / "vestry/runtime/skills/library"
    reasoning = (root / "chain-of-thought/SKILL.md").read_text(encoding="utf-8")

    assert "Show the reasoning steps" not in reasoning
    assert "default: HKD" not in reasoning
    assert "never expose private chain-of-thought or provider reasoning" in reasoning


@pytest.mark.asyncio
async def test_skill_tool_duplicate_load_short_circuits_without_body() -> None:
    """Reloading an active skill must not re-emit the full protocol body.

    Regression: after context compaction the model reloaded the same skills,
    each load re-injected the multi-KB SKILL.md, and the context re-inflated
    into an unbounded compaction loop.
    """

    state = ToolRuntimeState()
    token = set_active_tool_runtime_state(state)
    try:
        with skill_invocation_scope(actor="test-actor"):
            first = await skill_tool_handler(
                {"skill": "budget-reallocation", "args": ""}
            )
            second = await skill_tool_handler(
                {"skill": "budget-reallocation", "args": ""}
            )
            records_after_duplicate = len(state.invoked_skills)
            reloaded = await skill_tool_handler(
                {"skill": "budget-reallocation", "args": "reload"}
            )
    finally:
        reset_active_tool_runtime_state(token)

    assert "protocol_markdown" in first

    assert second.get("error") is not True
    assert second.get("already_active") is True
    assert "protocol_markdown" not in second
    assert second.get("skill_id") == "budget-reallocation"
    assert isinstance(second.get("skill_root"), str)
    assert 'args="reload"' in second.get("note", "")
    # The duplicate call must not append another invocation record.
    assert records_after_duplicate == 1

    # Explicit reload bypasses the guard for the post-compaction case.
    assert reloaded.get("error") is not True
    assert "protocol_markdown" in reloaded
    assert len(state.invoked_skills) == 2


@pytest.mark.asyncio
async def test_skill_tool_loads_budget_reallocation() -> None:
    state = ToolRuntimeState()
    token = set_active_tool_runtime_state(state)
    try:
        with skill_invocation_scope(actor="test-actor"):
            result = await skill_tool_handler(
                {"skill": "budget-reallocation", "args": ""}
            )
    finally:
        reset_active_tool_runtime_state(token)
    assert result.get("error") is not True
    assert result.get("summary") == "Learning budget reallocation skill"
    assert "protocol_markdown" in result
    assert result["protocol_markdown"].startswith("Base directory for this skill:")
    assert "Budget Fit Framework" in result["protocol_markdown"]
    assert "allowed_tools" not in result
    assert "next tool call must be `ask_user_question`" in result["protocol_markdown"]
    assert "Never ask this in a plain-text chat reply" in result["protocol_markdown"]
    assert "Do not ask these questions in prose" in result["protocol_markdown"]
    assert "fit-framework.md" in result["protocol_markdown"]
    assert "allocation-rules.md" in result["protocol_markdown"]
    assert "output-contract.md" in result["protocol_markdown"]
    assert "validation-checklist.md" in result["protocol_markdown"]
    assert "A budget proposal is incomplete until" not in result["protocol_markdown"]
    skill_root = Path(result["skill_root"])
    assert (skill_root / "workflow.md").is_file()
    assert (skill_root / "fit-framework.md").is_file()
    assert (skill_root / "allocation-rules.md").is_file()
    assert (skill_root / "output-contract.md").is_file()
    assert (skill_root / "validation-checklist.md").is_file()


@pytest.mark.asyncio
async def test_skill_tool_denies_skill_outside_turn_assignment() -> None:
    state = ToolRuntimeState()
    token = set_active_tool_runtime_state(state)
    try:
        with skill_invocation_scope(
            actor="test-actor",
            allowed_skill_ids=("budget-reallocation",),
        ):
            result = await skill_tool_handler(
                {"skill": "pf-finance-manager", "args": ""}
            )
    finally:
        reset_active_tool_runtime_state(token)

    assert result.get("error") is True
    assert "not available in this context" in str(result.get("summary"))
    assert len(state.invoked_skills) == 0
