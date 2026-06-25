"""Compatibility wrapper around the local prompt registry.

``PromptAssembler`` is retained for older call sites, but the implementation is
now local-file only. There is no LangFuse client, remote override, or fallback
fetch path: runtime prompt ids must exist in ``vestry/prompts/prompts.yaml``.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from typing import Any

from vestry.prompts.registry import (
    PromptTemplateError,
    UnknownPromptError,
    clear_prompt_registry_caches,
    get_prompt,
)


class PromptAssembler:
    """Legacy prompt assembler API backed by the local registry."""

    CACHE_TTL_SECONDS = 300

    def __init__(
        self,
        environment: str = "local",
        cache_ttl: int | None = None,
    ) -> None:
        self.environment = environment
        self.cache_ttl = cache_ttl or self.CACHE_TTL_SECONDS
        self._cache: dict[str, tuple[str, float]] = {}

    def build(
        self,
        prompt_name: str,
        components: list[str] | None = None,
        fallback: str | None = None,
        **runtime_vars: str | int | float | bool | list[str] | dict[str, str],
    ) -> str:
        """Render a prompt id with optional component variables.

        Component content is exposed under the historical variable name derived
        from the last path segment, e.g. ``shared/rules/json-output-strict`` ->
        ``json_output_strict``. Missing variables fail fast.
        """

        del fallback
        component_vars: dict[str, str] = {}
        for component in components or []:
            var_name = self._component_to_var_name(component)
            if var_name in component_vars:
                raise PromptTemplateError(
                    f"Duplicate prompt component variable: {var_name}"
                )
            component_vars[var_name] = get_prompt(component)

        reserved_vars = sorted(set(component_vars) & set(runtime_vars))
        if reserved_vars:
            raise PromptTemplateError(
                "Runtime variables cannot override prompt component variables: "
                + ", ".join(reserved_vars)
            )

        return get_prompt(prompt_name, vars={**component_vars, **runtime_vars})

    def get_prompt(
        self,
        prompt_name: str,
        fallback: str | None = None,
    ) -> str:
        del fallback
        return get_prompt(prompt_name)

    def invalidate_cache(self, prompt_name: str | None = None) -> None:
        del prompt_name
        clear_prompt_registry_caches()
        self._cache.clear()

    def _compile_template(self, template: str, variables: Mapping[str, Any]) -> str:
        # Kept for legacy tests that exercise template substitution directly.
        from vestry.prompts.registry import _render_template

        return _render_template(template, variables)

    @staticmethod
    def _component_to_var_name(component_name: str) -> str:
        last_segment = component_name.split("/")[-1]
        return last_segment.replace("-", "_")


@lru_cache(maxsize=3)
def get_prompt_assembler(environment: str | None = None) -> PromptAssembler:
    """Return a cached local-registry wrapper.

    ``environment`` is accepted only to preserve the historical singleton shape;
    it no longer maps to a remote prompt label.
    """

    return PromptAssembler(environment=environment or "local")


__all__ = [
    "PromptAssembler",
    "PromptTemplateError",
    "UnknownPromptError",
    "get_prompt_assembler",
]
