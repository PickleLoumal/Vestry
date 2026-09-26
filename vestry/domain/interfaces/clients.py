"""
External client interfaces.

Define contracts for external service integrations.
"""

from __future__ import annotations

from abc import abstractmethod
from typing import Protocol


class ILLMClient(Protocol):
    """
    Interface for LLM (Large Language Model) interactions.

    Implementations may use provider-specific APIs or local models.
    """

    @abstractmethod
    async def complete(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.7,
        max_tokens: int = 1000,
    ) -> str:
        """
        Generate a completion from the LLM.

        Args:
            prompt: The user prompt.
            system_prompt: Optional system/context prompt.
            temperature: Sampling temperature (0-1).
            max_tokens: Maximum tokens in response.

        Returns:
            Generated text response.
        """
        ...

    @abstractmethod
    async def close(self) -> None:
        """Clean up resources."""
        ...
