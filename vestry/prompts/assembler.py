"""
Prompt Assembler.

Atomic Prompt Design System for Vestry.
Manages LangFuse prompt components with caching, composition, and fallback handling.

Architecture:
- Singleton LangFuse client management
- Component caching with TTL
- Runtime prompt assembly from atomic components
- Graceful fallback degradation to local prompts
"""

from __future__ import annotations

import time
from functools import lru_cache

from langfuse import Langfuse

from vestry.config import settings
from vestry.logging import get_logger
from vestry.prompts.registry import FALLBACK_REGISTRY, get_fallback

logger = get_logger(__name__)


class PromptAssembler:
    """
    原子化 Prompt 组装器 (Atomic Prompt Assembler).

    Responsibilities:
    1. Manage singleton Langfuse client
    2. Fetch and cache Prompt components
    3. Assemble final Prompt at runtime
    4. Handle Fallback degradation

    Usage:
        assembler = PromptAssembler()
        prompt = assembler.build(
            "strategist/synthesis-v1",
            components=["shared/persona/vestry-core-v1", "shared/rules/json-output-strict"],
            financial_data=data
        )

    LangFuse Naming Convention:
        - shared/persona/<name>      # Persona atoms
        - shared/rules/<name>        # Rule atoms
        - shared/skills/<name>       # Skill atoms (e.g., chain-of-thought)
        - <agent>/<task>-v<version>  # Agent-specific prompts
    """

    # Cache TTL in seconds (5 minutes default)
    CACHE_TTL_SECONDS = 300

    def __init__(
        self,
        environment: str = "production",
        cache_ttl: int | None = None,
    ):
        """
        Initialize PromptAssembler.

        Args:
            environment: Label to use when fetching prompts ("production", "staging", "latest")
            cache_ttl: Cache TTL in seconds. None uses default.
        """
        self.environment = environment
        self.cache_ttl = cache_ttl or self.CACHE_TTL_SECONDS
        self._client: Langfuse | None = None
        self._cache: dict[str, tuple[str, float]] = {}  # {name: (content, timestamp)}
        self._initialized = False

    @property
    def client(self) -> Langfuse | None:
        """Lazy-initialize LangFuse client."""
        if self._client is None and not self._initialized:
            self._initialized = True
            try:
                self._client = Langfuse()
                logger.info(
                    "langfuse_client_initialized",
                    environment=self.environment,
                )
            except Exception as e:
                logger.warning(
                    "langfuse_client_init_failed",
                    error=str(e),
                )
                self._client = None
        return self._client

    def build(
        self,
        prompt_name: str,
        components: list[str] | None = None,
        fallback: str | None = None,
        **runtime_vars: str | int | float | bool | list[str] | dict[str, str],
    ) -> str:
        """
        Assemble final Prompt from components and runtime variables.

        Args:
            prompt_name: Main prompt name (e.g., "strategist/synthesis-v1")
            components: List of atomic component names to inject
                        (e.g., ["shared/persona/vestry-core-v1"])
            fallback: Override fallback string. If None, uses registry.
            **runtime_vars: Runtime variables for template compilation

        Returns:
            Compiled prompt string ready for LLM

        Component Injection:
            Components are injected as variables matching their last path segment.
            e.g., "shared/persona/vestry-core-v1" becomes {{ vestry_core_v1 }}
        """
        # Use registry fallback if not provided
        if fallback is None:
            fallback = get_fallback(prompt_name)

        # 1. Fetch component contents
        component_vars: dict[str, str] = {}
        if components:
            for comp_name in components:
                comp_content = self._fetch_cached(comp_name)
                if comp_content:
                    # Convert "shared/persona/vestry-core-v1" to "vestry_core_v1"
                    var_name = self._component_to_var_name(comp_name)
                    component_vars[var_name] = comp_content

        # 2. Fetch main prompt skeleton
        main_content = self._fetch_cached(prompt_name, fallback=fallback)

        if not main_content:
            logger.warning(
                "prompt_fetch_failed_using_fallback",
                prompt_name=prompt_name,
                has_fallback=fallback is not None,
            )
            return fallback or ""

        # 3. Merge component vars with runtime vars (runtime takes precedence)
        all_vars = {**component_vars, **runtime_vars}

        # 4. Compile template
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
        """
        Simple prompt fetch without composition.

        Args:
            prompt_name: Prompt name in LangFuse
            fallback: Override fallback string. If None, uses registry.

        Returns:
            Prompt content string
        """
        if fallback is None:
            fallback = get_fallback(prompt_name)
        return self._fetch_cached(prompt_name, fallback=fallback) or fallback or ""

    def invalidate_cache(self, prompt_name: str | None = None) -> None:
        """
        Invalidate cached prompts.

        Args:
            prompt_name: Specific prompt to invalidate. None clears all.
        """
        if prompt_name:
            self._cache.pop(prompt_name, None)
            logger.debug("prompt_cache_invalidated", prompt_name=prompt_name)
        else:
            self._cache.clear()
            logger.debug("prompt_cache_cleared")

    def _fetch_cached(
        self,
        prompt_name: str,
        fallback: str | None = None,
    ) -> str | None:
        """
        Fetch prompt with caching.

        Cache behavior:
        - If cached and not expired, return cached value
        - If expired or not cached, fetch from LangFuse
        - If fetch fails, return fallback from registry
        """
        now = time.time()

        # Check cache
        if prompt_name in self._cache:
            content, timestamp = self._cache[prompt_name]
            if now - timestamp < self.cache_ttl:
                return content
            # Cache expired, will re-fetch below

        # Get fallback from registry if not provided
        if fallback is None:
            fallback = get_fallback(prompt_name)

        # Fetch from LangFuse
        content = self._fetch_from_langfuse(prompt_name, fallback)

        if content:
            self._cache[prompt_name] = (content, now)

        return content

    def _fetch_from_langfuse(
        self,
        prompt_name: str,
        fallback: str | None = None,
    ) -> str | None:
        """
        Fetch prompt from LangFuse API.

        Args:
            prompt_name: Prompt name (supports / in names)
            fallback: Fallback if fetch fails

        Returns:
            Compiled prompt string or None
        """
        if not self.client:
            logger.debug(
                "langfuse_client_unavailable",
                prompt_name=prompt_name,
            )
            return fallback

        try:
            # LangFuse get_prompt with label for version control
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
        """
        Compile template with {{ variable }} syntax.

        Supports:
        - {{ variable }} - simple substitution
        - Nested variables in component content

        Args:
            template: Template string with {{ var }} placeholders
            variables: Variable name -> value mapping

        Returns:
            Compiled string with variables substituted
        """
        result = template

        for var_name, value in variables.items():
            # Handle {{ var }} syntax (with optional whitespace)
            placeholder_patterns = [
                f"{{{{ {var_name} }}}}",  # {{ var }}
                f"{{{{{var_name}}}}}",  # {{var}}
            ]
            for pattern in placeholder_patterns:
                result = result.replace(pattern, str(value))

        return result

    def _component_to_var_name(self, component_name: str) -> str:
        """
        Convert component path to variable name.

        Examples:
            "shared/persona/vestry-core-v1" -> "vestry_core_v1"
            "shared/rules/json-output-strict" -> "json_output_strict"

        Args:
            component_name: Full component path

        Returns:
            Snake_case variable name
        """
        # Get last segment of path
        last_segment = component_name.split("/")[-1]
        # Convert hyphens to underscores
        return last_segment.replace("-", "_")


# =====================================================
# Singleton Factory
# =====================================================


@lru_cache(maxsize=3)
def get_prompt_assembler(environment: str | None = None) -> PromptAssembler:
    """
    Get cached PromptAssembler instance.

    Uses lru_cache for singleton pattern per environment.

    Args:
        environment: Label environment ("production", "staging", "latest").
                    If None, uses settings.langfuse_environment.

    Returns:
        PromptAssembler instance
    """
    env = environment or settings.langfuse_environment
    cache_ttl = settings.langfuse_cache_ttl
    return PromptAssembler(environment=env, cache_ttl=cache_ttl)

