"""
Infrastructure: Async LLM Client.
Uses x.ai Grok API (OpenAI-compatible).
"""

from __future__ import annotations

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from vestry.config import settings
from vestry.logging import get_logger

logger = get_logger(__name__)


class AsyncLLMClient:
    """
    Async LLM Client using Grok (x.ai) API.

    Uses OpenAI-compatible chat completions API.
    """

    def __init__(
        self,
        timeout: int = 120,  # Increased for large synthesis tasks
    ):
        self.timeout = timeout
        self.client = httpx.AsyncClient(timeout=float(timeout))

        # Log initialization state
        if settings.grok_api_key:
            logger.info(
                "llm_client_initialized",
                provider="grok",
                model=settings.grok_model,
            )
        else:
            logger.warning(
                "llm_client_no_config",
                reason="missing_GROK_API_KEY",
            )

    async def close(self):
        await self.client.aclose()

    @property
    def enabled(self) -> bool:
        return bool(settings.grok_api_key)

    async def chat(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = 512,
        temperature: float = 0.2,
        json_mode: bool = False,
    ) -> str:
        """
        Chat completion using Grok API.

        Args:
            messages: List of message dicts with 'role' and 'content'.
            max_tokens: Maximum tokens in response.
            temperature: Sampling temperature.
            json_mode: If True, request JSON response format.

        Returns:
            Response content string.

        Raises:
            RuntimeError: If no LLM is configured.
        """
        if not self.enabled:
            raise RuntimeError(
                "LLM endpoint not configured. Set GROK_API_KEY in config/.env.local"
            )

        return await self._chat_grok(messages, max_tokens, temperature, json_mode)

    @retry(
        retry=retry_if_exception_type(
            (httpx.ConnectError, httpx.TimeoutException, httpx.HTTPStatusError)
        ),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
    )
    async def _chat_grok(
        self,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float,
        json_mode: bool,
    ) -> str:
        """Standard OpenAI-compatible chat completion via Grok API."""
        url = f"{settings.grok_base_url}/chat/completions"

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {settings.grok_api_key}",
        }

        payload = {
            "model": settings.grok_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        resp = await self.client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("Grok returned no choices")

        return choices[0]["message"]["content"]
