"""Prompt registry, rendering, and assembly contracts."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import vestry.prompts.registry as prompt_registry
from vestry.prompts import (
    PromptRegistryError,
    PromptTemplateError,
    UnknownPromptError,
    get_prompt,
    list_registered_prompts,
    list_registered_skills,
)
from vestry.prompts.registry import PROMPTS_ROOT


def test_all_registered_sources_exist_and_render():
    manifests = list_registered_prompts()
    assert manifests
    for manifest in manifests:
        assert manifest.source_path.is_file()
        assert get_prompt(manifest.id).strip()


def test_unknown_prompt_fails_at_lookup():
    with pytest.raises(UnknownPromptError):
        get_prompt("nonexistent/prompt")


def test_manifest_rejects_source_outside_registry(monkeypatch, tmp_path):
    root = tmp_path / "prompts"
    root.mkdir()
    (tmp_path / "secret.txt").write_text("private")
    monkeypatch.setattr(prompt_registry, "PROMPTS_ROOT", root)
    with pytest.raises(PromptRegistryError, match="must stay within"):
        prompt_registry._manifest_from_raw(
            {
                "id": "test/escaped",
                "purpose": "test",
                "owner": "test",
                "agent": "test",
                "source": "../secret.txt",
                "runtime_entrypoint": "test.prompt",
                "status": "active",
            }
        )


def test_template_requires_all_variables_and_keeps_values_literal():
    with pytest.raises(PromptTemplateError, match="missing"):
        prompt_registry._render_template("Hello {{missing}}", {})
    assert (
        prompt_registry._render_template("Hello {{name}}", {"name": "{{literal}}"})
        == "Hello {{literal}}"
    )


@pytest.mark.parametrize(
    "unlimited,proposals", [(False, True), (True, False), (True, True)]
)
def test_assembled_prompt_uses_one_identity_and_the_selected_transport(
    unlimited, proposals
):
    from vestry.orchestrator.prompts.fragments import PermissionSummary
    from vestry.orchestrator.prompts.system import build_unified_system_prompt
    from vestry.runtime.skills.catalog_formatter import (
        format_skill_catalog_markdown,
        skill_runtime_section,
    )
    from vestry.runtime.skills.registry import SkillRegistry

    section = skill_runtime_section(
        catalog_markdown=format_skill_catalog_markdown(
            SkillRegistry.default(), allowed_skill_ids=("subscription-editor",)
        )
    )
    prompt = build_unified_system_prompt(
        permissions=PermissionSummary(has_propose_tools=proposals, unlimited=unlimited),
        skill_runtime_section=section,
    )
    identity = get_prompt("strategist/unified-system-v1")
    proposal = get_prompt("strategist/ledger-workflows-v1")
    direct = get_prompt("strategist/unlimited-commands-v1")
    assert prompt.count("`subscription-editor`") == 1
    assert "`installment-plans`" not in prompt
    assert prompt.count(section) == 1
    assert prompt.count(identity) == 1
    assert "transaction.defaults" not in prompt
    assert "transaction.defaults" in SkillRegistry.default().load_body("bookkeeping")
    assert (proposal in prompt) is (not unlimited)
    assert (direct in prompt) is unlimited


class TestPromptGovernance:
    def test_runtime_skills_are_indexed(self) -> None:
        indexed = list_registered_skills()
        indexed_ids = {manifest.id for manifest in indexed}
        skills_root = PROMPTS_ROOT.parent / "runtime" / "skills" / "library"
        skill_dirs = {path.name for path in skills_root.iterdir() if path.is_dir()}

        assert indexed_ids
        assert indexed_ids <= skill_dirs
        for manifest in indexed:
            assert manifest.source_path.is_file()

    def test_prompt_modules_do_not_embed_large_runtime_prompt_constants(self) -> None:
        prompt_roots = [
            PROMPTS_ROOT,
            PROMPTS_ROOT.parent / "orchestrator" / "prompts",
        ]
        offenders: list[str] = []
        for prompt_root in prompt_roots:
            for path in prompt_root.rglob("*.py"):
                if path.name == "registry.py":
                    continue
                tree = ast.parse(path.read_text(encoding="utf-8"))
                for node in ast.walk(tree):
                    if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                        continue
                    value = node.value
                    if not isinstance(value, ast.Constant) or not isinstance(
                        value.value,
                        str,
                    ):
                        continue
                    text = value.value
                    if len(text) > 900 and ("You are " in text or "\n## " in text):
                        offenders.append(str(path.relative_to(Path.cwd())))
        assert offenders == []
