"""
Tests for PromptAssembler.

Tests the atomic prompt design system:
- Component fetching and caching
- Template compilation
- Fallback handling
- Registry lookups
"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock, patch

from vestry.prompts import PromptAssembler, get_prompt_assembler
from vestry.prompts.registry import (
    FALLBACK_REGISTRY,
    get_fallback,
    list_prompts,
    get_prompts_by_category,
)
from vestry.prompts.shared import (
    VESTRY_CORE_V1,
    SKEPTIC_AUDITOR_V1,
    JSON_OUTPUT_STRICT,
    SAFETY_RAILS_V1,
)


class TestPromptRegistry:
    """Tests for the prompt registry."""

    def test_fallback_registry_not_empty(self):
        """Registry should contain all expected prompts."""
        assert len(FALLBACK_REGISTRY) > 0
        assert "shared/persona/vestry-core-v1" in FALLBACK_REGISTRY
        assert "shared/rules/json-output-strict" in FALLBACK_REGISTRY
        assert "strategist/system-v10" in FALLBACK_REGISTRY
        assert "orchestrator/system-v1" in FALLBACK_REGISTRY
        assert "scout/planner-v1" in FALLBACK_REGISTRY
        assert "scout/synthesizer-v1" in FALLBACK_REGISTRY
        assert "guardian/auditor-v1" in FALLBACK_REGISTRY
        assert "guardian/extractor-v1" in FALLBACK_REGISTRY
        assert "guardian/formula-generator-v1" in FALLBACK_REGISTRY

    def test_deprecated_citation_not_in_registry(self):
        """CITATION_REQUIRED should no longer be in the registry."""
        assert "shared/rules/citation-required" not in FALLBACK_REGISTRY

    def test_get_fallback_returns_content(self):
        """get_fallback should return prompt content."""
        content = get_fallback("shared/persona/vestry-core-v1")
        assert content is not None
        assert "Vestry" in content
        assert "CFO" in content or "financial advisor" in content

    def test_get_fallback_returns_none_for_unknown(self):
        """get_fallback should return None for unknown prompts."""
        content = get_fallback("nonexistent/prompt")
        assert content is None

    def test_list_prompts_returns_sorted_list(self):
        """list_prompts should return sorted list of names."""
        prompts = list_prompts()
        assert len(prompts) > 0
        assert prompts == sorted(prompts)

    def test_get_prompts_by_category(self):
        """Should group prompts by category."""
        categories = get_prompts_by_category()
        assert "shared/persona" in categories
        assert "shared/rules" in categories
        assert "strategist" in categories
        assert "orchestrator" in categories
        assert "scout" in categories
        assert "guardian" in categories

    def test_all_keys_use_slash_separator(self):
        """All registry keys should use '/' path separator (no legacy hyphen-only keys)."""
        for key in FALLBACK_REGISTRY:
            assert "/" in key, f"Registry key '{key}' missing '/' separator"


class TestPromptAssembler:
    """Tests for PromptAssembler."""

    def test_init_default_environment(self):
        """Should initialize with production environment by default."""
        assembler = PromptAssembler()
        assert assembler.environment == "production"

    def test_init_custom_environment(self):
        """Should accept custom environment."""
        assembler = PromptAssembler(environment="staging")
        assert assembler.environment == "staging"

    def test_component_to_var_name(self):
        """Should convert component path to variable name."""
        assembler = PromptAssembler()
        
        assert assembler._component_to_var_name("shared/persona/vestry-core-v1") == "vestry_core_v1"
        assert assembler._component_to_var_name("shared/rules/json-output-strict") == "json_output_strict"
        assert assembler._component_to_var_name("simple-name") == "simple_name"

    def test_compile_template_simple(self):
        """Should compile simple template variables."""
        assembler = PromptAssembler()
        
        template = "Hello {{ name }}, you are {{ role }}."
        result = assembler._compile_template(template, {"name": "Vestry", "role": "CFO"})
        assert result == "Hello Vestry, you are CFO."

    def test_compile_template_no_space(self):
        """Should handle {{var}} without spaces."""
        assembler = PromptAssembler()
        
        template = "Hello {{name}}."
        result = assembler._compile_template(template, {"name": "Vestry"})
        assert result == "Hello Vestry."

    def test_compile_template_missing_var(self):
        """Should leave unmatched placeholders as-is."""
        assembler = PromptAssembler()
        
        template = "Hello {{ name }}, your id is {{ id }}."
        result = assembler._compile_template(template, {"name": "Vestry"})
        assert "Vestry" in result
        assert "{{ id }}" in result

    def test_compile_template_preserves_json_braces(self):
        """Single braces in JSON examples should not be touched."""
        assembler = PromptAssembler()

        template = 'Output JSON:\n{"claims": [{{ text }}]}'
        result = assembler._compile_template(template, {"text": "hello"})
        assert result == 'Output JSON:\n{"claims": [hello]}'

    def test_get_prompt_with_fallback(self):
        """Should return fallback when LangFuse unavailable."""
        assembler = PromptAssembler()
        assembler._initialized = True
        assembler._client = None
        
        result = assembler.get_prompt("strategist/system-v10")
        assert result is not None
        assert len(result) > 0

    def test_build_with_fallback(self):
        """Should build prompt using fallbacks when LangFuse unavailable."""
        assembler = PromptAssembler()
        assembler._initialized = True
        assembler._client = None
        
        result = assembler.build(
            "strategist/system-v10",
            fallback="Test fallback prompt",
        )
        assert result == "Test fallback prompt"

    def test_build_with_registry_fallback(self):
        """Should use registry fallback when not explicitly provided."""
        assembler = PromptAssembler()
        assembler._initialized = True
        assembler._client = None
        
        result = assembler.build("shared/persona/vestry-core-v1")
        assert result == VESTRY_CORE_V1

    def test_invalidate_cache_specific(self):
        """Should invalidate specific cache entry."""
        assembler = PromptAssembler()
        assembler._cache["test-prompt"] = ("content", 0)
        
        assembler.invalidate_cache("test-prompt")
        assert "test-prompt" not in assembler._cache

    def test_invalidate_cache_all(self):
        """Should clear all cache entries."""
        assembler = PromptAssembler()
        assembler._cache["prompt-1"] = ("content1", 0)
        assembler._cache["prompt-2"] = ("content2", 0)
        
        assembler.invalidate_cache()
        assert len(assembler._cache) == 0


class TestSharedComponents:
    """Tests for shared atomic components."""

    def test_vestry_core_persona(self):
        """Vestry core persona should contain key traits."""
        assert "Vestry" in VESTRY_CORE_V1
        assert "financial" in VESTRY_CORE_V1.lower()
        assert "cynical" in VESTRY_CORE_V1.lower() or "rational" in VESTRY_CORE_V1.lower()

    def test_skeptic_auditor_persona(self):
        """Skeptic auditor should contain audit-related terms."""
        assert "auditor" in SKEPTIC_AUDITOR_V1.lower()
        assert "skeptical" in SKEPTIC_AUDITOR_V1.lower() or "hallucination" in SKEPTIC_AUDITOR_V1.lower()

    def test_json_output_rules(self):
        """JSON output rules should mention JSON format."""
        assert "JSON" in JSON_OUTPUT_STRICT
        assert "markdown" in JSON_OUTPUT_STRICT.lower()

    def test_safety_rails(self):
        """Safety rails should mention prohibited actions."""
        assert "tax" in SAFETY_RAILS_V1.lower() or "advice" in SAFETY_RAILS_V1.lower()
        assert "hallucinate" in SAFETY_RAILS_V1.lower() or "never" in SAFETY_RAILS_V1.lower()


class TestGetPromptAssembler:
    """Tests for the singleton factory function."""

    def test_returns_assembler_instance(self):
        """Should return PromptAssembler instance."""
        assembler = get_prompt_assembler()
        assert isinstance(assembler, PromptAssembler)

    def test_caches_instance(self):
        """Should return same instance for same environment."""
        get_prompt_assembler.cache_clear()
        
        assembler1 = get_prompt_assembler("production")
        assembler2 = get_prompt_assembler("production")
        assert assembler1 is assembler2

    def test_different_environments_different_instances(self):
        """Should return different instances for different environments."""
        get_prompt_assembler.cache_clear()
        
        prod = get_prompt_assembler("production")
        staging = get_prompt_assembler("staging")
        assert prod is not staging
        assert prod.environment == "production"
        assert staging.environment == "staging"
