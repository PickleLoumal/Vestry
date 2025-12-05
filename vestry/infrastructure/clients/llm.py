"""
Infrastructure: Async LLM Client.
Decoupled from specific Agents.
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


class AsyncLLMClient:
    def __init__(
        self,
        timeout: int = 30,
    ):
        self.timeout = timeout
        self.client = httpx.AsyncClient(timeout=float(timeout))

        # Log initialization state
        if settings.google_api_key:
            print(
                f"LLM Client initialized: Google Gemini ({settings.gemini_model}) with Grok fallback enabled."
            )
        elif settings.grok_api_key:
            print(f"LLM Client initialized: Grok ({settings.grok_model})")
        else:
            print("LLM Client initialized: No LLM configured")

    async def close(self):
        await self.client.aclose()

    @property
    def enabled(self) -> bool:
        return bool(settings.google_api_key) or bool(settings.grok_api_key)

    async def chat(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = 512,
        temperature: float = 0.2,
        json_mode: bool = False,
    ) -> str:
        if not self.enabled:
            raise RuntimeError("LLM endpoint not configured")

        # Try Gemini first if configured
        if settings.google_api_key:
            try:
                return await self._chat_gemini(
                    messages, max_tokens, temperature, json_mode
                )
            except Exception as e:
                print(f"Gemini failed, falling back to Grok: {e}")
                if settings.grok_api_key:
                    return await self._chat_grok(
                        messages, max_tokens, temperature, json_mode
                    )
                raise e  # Re-raise if no fallback

        # Default to Grok/OpenAI compatible if no Gemini or Gemini failed (and caught above)
        if settings.grok_api_key:
            return await self._chat_grok(messages, max_tokens, temperature, json_mode)

        raise RuntimeError("No functioning LLM backend available")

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
        """Standard OpenAI-compatible chat completion"""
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

    async def _chat_gemini(
        self,
        messages: list[dict[str, str]],
        max_tokens: int,
        temperature: float,
        json_mode: bool,
    ) -> str:
        # URL and Headers
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_model}:generateContent"
        headers = {"Content-Type": "application/json"}

        # Pass API key as query parameter, not header
        params = {"key": settings.google_api_key}

        # Construct Payload
        system_parts = []
        contents = []

        for msg in messages:
            role = msg.get("role")
            content = msg.get("content", "")
            if role == "system":
                # Gemini doesn't strictly have a "system" role in the same way as OpenAI
                # It uses 'system_instruction' field at the top level.
                # If json_mode, append JSON instruction to system prompt
                if json_mode:
                    content = (
                        content
                        + "\n\nIMPORTANT: You MUST respond with valid JSON only. No markdown, no explanations, just pure JSON."
                    )
                system_parts.append({"text": content})
            elif role == "user":
                contents.append({"role": "user", "parts": [{"text": content}]})
            elif role == "assistant":
                contents.append({"role": "model", "parts": [{"text": content}]})

        payload = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                "maxOutputTokens": max_tokens,
            },
        }

        if system_parts:
            payload["system_instruction"] = {"parts": system_parts}

        # Note: responseMimeType may not be supported by all Gemini models
        # For gemini-flash-latest, we use prompt engineering instead
        # Only enable for models known to support it (gemini-1.5-pro, gemini-2.0-flash)
        model = settings.gemini_model.lower()
        if json_mode and ("1.5-pro" in model or "2.0" in model):
            payload["generationConfig"]["responseMimeType"] = "application/json"

        # Custom retry logic - only retry on 429 (rate limit) and 5xx (server errors)
        # Do NOT retry on 400 (bad request) - it's a client error
        max_retries = 3
        retry_count = 0
        last_error = None

        while retry_count < max_retries:
            resp = await self.client.post(
                url, params=params, json=payload, headers=headers
            )

            if resp.status_code == 200:
                break

            error_body = resp.text[:500] if resp.text else "No response body"

            # 400 Bad Request - don't retry, it's a client error
            if resp.status_code == 400:
                print(
                    f"[LLM] ❌ Gemini Bad Request (400). Model: {settings.gemini_model}"
                )
                print(f"[LLM] Error details: {error_body}")
                raise httpx.HTTPStatusError(
                    f"400 Bad Request: {error_body}",
                    request=resp.request,
                    response=resp,
                )

            # 429 Rate limit or 5xx Server error - retry with backoff
            if resp.status_code == 429 or resp.status_code >= 500:
                retry_count += 1
                wait_time = min(
                    4 * (2**retry_count), 60
                )  # Exponential backoff, max 60s
                print(
                    f"[LLM] Gemini HTTP {resp.status_code}, retry {retry_count}/{max_retries} in {wait_time}s..."
                )
                import asyncio

                await asyncio.sleep(wait_time)
                last_error = httpx.HTTPStatusError(
                    f"{resp.status_code}: {error_body}",
                    request=resp.request,
                    response=resp,
                )
                continue

            # Other errors - don't retry
            print(f"[LLM] Gemini HTTP {resp.status_code}. Response: {error_body}")
            raise httpx.HTTPStatusError(
                f"{resp.status_code}: {error_body}", request=resp.request, response=resp
            )

        # If we exhausted retries
        if retry_count >= max_retries and last_error:
            print(f"[LLM] Gemini failed after {max_retries} retries")
            raise last_error

        data = resp.json()

        candidates = data.get("candidates") or []
        if not candidates:
            feedback = data.get("promptFeedback")
            if feedback:
                print(f"[LLM] Gemini Blocked: {feedback}")
            raise RuntimeError("Gemini returned no candidates")

        parts = candidates[0].get("content", {}).get("parts", [])
        if not parts:
            return ""

        return parts[0].get("text", "")
