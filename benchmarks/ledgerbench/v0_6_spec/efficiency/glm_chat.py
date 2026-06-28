"""
Direct GLM (OpenAI-compatible) chat-completions client for the efficiency harness.

Why not reuse `GLMResponsesClient`: its non-stream path collapses the response to
output_text and drops `tool_calls`, which we NEED for an explicit multi-turn tool loop
with precise per-turn token accounting. This thin wrapper hits /chat/completions
directly so we can sum real input/output tokens across every turn.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import httpx

from vestry.config import settings


@dataclass
class Turn:
    message: dict[str, Any]        # assistant message (may contain tool_calls)
    input_tokens: int
    output_tokens: int


class GLMChat:
    def __init__(self, *, model: str | None = None, timeout: int = 180) -> None:
        self.model = model or settings.glm_model
        self._base = settings.glm_base_url.rstrip("/")
        self._key = settings.glm_api_key
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=30))

    async def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.3,
        tool_choice: str = "auto",
    ) -> Turn:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "thinking": {"type": "disabled"},
            "max_tokens": 8000,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice
        resp = await self._http.post(
            f"{self._base}/chat/completions",
            content=json.dumps(body, ensure_ascii=False),
            headers={"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"},
        )
        resp.raise_for_status()
        payload = resp.json()
        choice = payload["choices"][0]["message"]
        usage = payload.get("usage", {}) or {}
        # normalize assistant message into OpenAI shape we re-feed next turn
        msg: dict[str, Any] = {"role": "assistant", "content": choice.get("content") or ""}
        if choice.get("tool_calls"):
            msg["tool_calls"] = choice["tool_calls"]
            if not msg["content"]:
                msg["content"] = None
        return Turn(
            message=msg,
            input_tokens=int(usage.get("prompt_tokens", 0) or 0),
            output_tokens=int(usage.get("completion_tokens", 0) or 0),
        )

    async def close(self) -> None:
        if not self._http.is_closed:
            await self._http.aclose()
