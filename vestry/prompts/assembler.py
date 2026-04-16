"""
Prompt Assembler.

Atomic Prompt Design System for Vestry.
Registry-first prompt management with optional LangFuse cloud override.

Architecture:
- Local registry is the source of truth (zero network dependency)
- LangFuse integration is lazy & optional (only if credentials configured)
- Component caching with TTL
- Runtime prompt assembly from atomic components
"""

from __future__ import annotations

import os
import time
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from vestry.config import settings
from vestry.logging import get_logger
from vestry.prompts.registry import get_fallback

if TYPE_CHECKING:
    from langfuse import Langfuse

logger = get_logger(__name__)


def _langfuse_configured() -> bool:
    """Check if LangFuse credentials are present in environment."""
    return bool(
        os.environ.get("LANGFUSE_PUBLIC_KEY")
        and os.environ.get("LANGFUSE_SECRET_KEY")
    )


class PromptAssembler:
    """
    原子化 Prompt 组装器 (Atomic Prompt Assembler).

    Registry-first: always resolves from local FALLBACK_REGISTRY.
    LangFuse is only used when credentials are configured, and only
    imported on first access (no module-level dependency).

    Usage:
        assembler = PromptAssembler()
        prompt = assembler.build(
            "strategist/system-v10",
            components=["shared/persona/vestry-core-v1"],
            financial_data=data,
        )

    Naming Convention:
        - shared/persona/<name>      # Persona atoms
        - shared/rules/<name>        # Rule atoms
        - <agent>/<task>-v<version>  # Agent-specific prompts (Runtime Skill protocols: ``vestry/runtime/skills/library/``)
    """

    CACHE_TTL_SECONDS = 300

    def __init__(
        self,
        environment: str = "production",
        cache_ttl: int | None = None,
    ):
        self.environment = environment
        self.cache_ttl = cache_ttl or self.CACHE_TTL_SECONDS
        self._client: Langfuse | None = None
        self._cache: dict[str, tuple[str, float]] = {}
        self._initialized = False

    @property
    def client(self) -> Langfuse | None:
        """Lazy-initialize LangFuse client only when credentials exist."""
        if self._client is None and not self._initialized:
            self._initialized = True
            if not _langfuse_configured():
                logger.debug("langfuse_skipped_no_credentials")
                return None
            try:
                from langfuse import Langfuse

                self._client = Langfuse()
                logger.info(
                    "langfuse_client_initialized",
                    environment=self.environment,
                )
            except Exception as e:
                logger.warning("langfuse_client_init_failed", error=str(e))
                self._client = None
        return self._client

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def build(
        self,
        prompt_name: str,
        components: list[str] | None = None,
        fallback: str | None = None,
        **runtime_vars: str | int | float | bool | list[str] | dict[str, str],
    ) -> str:
        """
        Assemble final prompt from components and runtime variables.

        Component Injection:
            Components are fetched and injected as template variables
            matching their last path segment.
            e.g., "shared/persona/vestry-core-v1" → {{ vestry_core_v1 }}
        """
        if fallback is None:
            fallback = get_fallback(prompt_name)

        component_vars: dict[str, str] = {}
        if components:
            for comp_name in components:
                comp_content = self._fetch_cached(comp_name)
                if comp_content:
                    var_name = self._component_to_var_name(comp_name)
                    component_vars[var_name] = comp_content

        main_content = self._fetch_cached(prompt_name, fallback=fallback)

        if not main_content:
            logger.warning(
                "prompt_fetch_failed_using_fallback",
                prompt_name=prompt_name,
                has_fallback=fallback is not None,
            )
            return fallback or ""

        all_vars: dict[str, Any] = {**component_vars, **runtime_vars}

        try:
            compiled = self._compile_template(main_content, all_vars)
            logger.debug(
                "prompt_assembled",
                prompt_name=prompt_name,
                component_count=len(components or []),
                runtime_var_count=len(runtime_vars),
            )
            return compiled
        except Exception as e:
            logger.error(
                "prompt_compilation_failed",
                prompt_name=prompt_name,
                error=str(e),
            )
            return fallback or main_content

    def get_prompt(
        self,
        prompt_name: str,
        fallback: str | None = None,
    ) -> str:
        """Simple prompt fetch without composition."""
        if fallback is None:
            fallback = get_fallback(prompt_name)
        return self._fetch_cached(prompt_name, fallback=fallback) or fallback or ""

    def invalidate_cache(self, prompt_name: str | None = None) -> None:
        """Invalidate cached prompts. None clears all."""
        if prompt_name:
            self._cache.pop(prompt_name, None)
            logger.debug("prompt_cache_invalidated", prompt_name=prompt_name)
        else:
            self._cache.clear()
            logger.debug("prompt_cache_cleared")

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _fetch_cached(
        self,
        prompt_name: str,
        fallback: str | None = None,
    ) -> str | None:
        now = time.time()

        if prompt_name in self._cache:
            content, timestamp = self._cache[prompt_name]
            if now - timestamp < self.cache_ttl:
                return content

        if fallback is None:
            fallback = get_fallback(prompt_name)

        content = self._fetch_from_langfuse(prompt_name, fallback)

        if content:
            self._cache[prompt_name] = (content, now)

        return content

    def _fetch_from_langfuse(
        self,
        prompt_name: str,
        fallback: str | None = None,
    ) -> str | None:
        if not self.client:
            return fallback

        try:
            prompt = self.client.get_prompt(
                prompt_name,
                label=self.environment,
                fallback=fallback,
            )
            compiled = prompt.compile()

            logger.debug(
                "prompt_fetched_from_langfuse",
                prompt_name=prompt_name,
                label=self.environment,
                length=len(compiled) if compiled else 0,
            )
            return compiled

        except Exception as e:
            logger.warning(
                "langfuse_fetch_failed",
                prompt_name=prompt_name,
                error=str(e),
            )
            return fallback

    def _compile_template(self, template: str, variables: dict[str, Any]) -> str:
        """Replace {{ variable }} placeholders. Single braces (JSON) are untouched."""
        result = template

        for var_name, value in variables.items():
            placeholder_patterns = [
                f"{{{{ {var_name} }}}}",  # {{ var }}
                f"{{{{{var_name}}}}}",    # {{var}}
            ]
            for pattern in placeholder_patterns:
                result = result.replace(pattern, str(value))

        return result

    @staticmethod
    def _component_to_var_name(component_name: str) -> str:
        """'shared/persona/vestry-core-v1' → 'vestry_core_v1'"""
        last_segment = component_name.split("/")[-1]
        return last_segment.replace("-", "_")


# =====================================================
# Singleton Factory
# =====================================================


@lru_cache(maxsize=3)
def get_prompt_assembler(environment: str | None = None) -> PromptAssembler:
    """Get cached PromptAssembler instance (singleton per environment)."""
    env = environment or settings.langfuse_environment
    cache_ttl = settings.langfuse_cache_ttl
    return PromptAssembler(environment=env, cache_ttl=cache_ttl)
