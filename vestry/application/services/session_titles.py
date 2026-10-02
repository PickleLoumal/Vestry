"""Session title generation and normalization."""

from __future__ import annotations

import inspect
import re
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from vestry.infrastructure.clients.response_turn_adapter import (
    extract_response_delta_text,
    extract_response_text,
)
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.logging import get_logger

logger = get_logger(__name__)

TitleStatus = Literal["pending", "ready", "failed"]
TitleSource = Literal["auto", "fallback", "manual"]

_TRAILING_PUNCTUATION = "\u3002\uff01\uff1f?!.,;:\uff0c\uff1b\uff1a"
_MARKDOWN_PREFIX_RE = re.compile(r"^\s*(?:#{1,6}\s+|[-*+]\s+|>\s*)+")
_CJK_RE = re.compile(r"[\u3400-\u9fff]")
_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'/-]*")
_ENGLISH_STOP_WORDS = {
    "a",
    "about",
    "an",
    "and",
    "are",
    "can",
    "do",
    "for",
    "how",
    "i",
    "is",
    "me",
    "my",
    "of",
    "on",
    "should",
    "the",
    "this",
    "to",
    "what",
    "when",
    "with",
}
_TITLE_SYSTEM_PROMPT = (
    "Generate one short, specific chat session title. Match the language of "
    "the first user message. Lead with its distinguishing topic or entity, "
    "then the intent. Preserve a relevant account, period, or other detail "
    "that distinguishes this chat. Avoid request boilerplate such as 'help me', "
    "'analyze', '我想', '帮我', or copying the beginning of the message. "
    "Return only the title phrase: no quotes, no markdown, no punctuation. "
    "Chinese: 3-12 characters. English: 2-6 words."
)


class SessionTitleGenerator(Protocol):
    def generate_session_title(
        self,
        *,
        first_user_query: str,
        assistant_response_excerpt: str,
    ) -> str | Awaitable[str]:
        """Return a proposed title, synchronously or as an awaitable."""


@dataclass(frozen=True)
class SessionTitleResult:
    title: str
    status: TitleStatus
    source: TitleSource
    error: str | None = None


class SessionTitleService:
    """Generate short chat session topic titles."""

    def __init__(self, generator: SessionTitleGenerator | None = None) -> None:
        self._generator = generator

    async def generate_title(
        self,
        *,
        first_user_query: str,
        assistant_response_excerpt: str = "",
    ) -> SessionTitleResult:
        error: str | None = None
        if self._generator is not None:
            try:
                proposed = self._generator.generate_session_title(
                    first_user_query=first_user_query,
                    assistant_response_excerpt=assistant_response_excerpt,
                )
                if inspect.isawaitable(proposed):
                    proposed = await proposed
                title = normalize_session_title(str(proposed))
                if _is_valid_title(title):
                    return SessionTitleResult(
                        title=title,
                        status="ready",
                        source="auto",
                    )
            except Exception as exc:
                error = str(exc)
                logger.warning("session_title_model_failed", error=error)

        if self._generator is not None and error is None:
            error = "title model returned an invalid title"
            logger.warning("session_title_model_invalid")

        fallback = build_fallback_title(
            first_user_query=first_user_query,
            assistant_response_excerpt=assistant_response_excerpt,
        )
        if _is_valid_title(fallback):
            return SessionTitleResult(
                title=fallback,
                status="ready",
                source="fallback",
                error=error,
            )
        return SessionTitleResult(
            title="Untitled chat",
            status="failed",
            source="fallback",
            error=error or "unable to derive title",
        )


class ProviderSessionTitleGenerator:
    """Generate titles through the session_title model slot."""

    def __init__(
        self,
        *,
        provider_resolver: Any,
        provider: str | None = None,
        provider_model: str | None = None,
    ) -> None:
        self._provider_resolver = provider_resolver
        # Legacy fallbacks when model_routing is unavailable (tests).
        self._provider = provider
        self._provider_model = provider_model

    async def generate_session_title(
        self,
        *,
        first_user_query: str,
        assistant_response_excerpt: str,
    ) -> str:
        from vestry.runtime.model_routing import ModelSlot, resolve

        binding = resolve(ModelSlot.SESSION_TITLE)
        provider = self._provider or binding.provider
        provider_model = self._provider_model or binding.model

        resolved = self._resolve_provider(provider, provider_model)
        client = resolved.client
        if not getattr(client, "enabled", False):
            raise RuntimeError(f"{provider} provider is disabled")

        request: dict[str, Any] = {
            "model": getattr(resolved, "model", provider_model),
            "input": [
                {"role": "system", "content": _TITLE_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        "First user message:\n"
                        f"{first_user_query[:800]}\n\n"
                        "Assistant response excerpt:\n"
                        f"{assistant_response_excerpt[:1000]}"
                    ),
                },
            ],
            "temperature": 0.2,
        }
        if binding.mode is not None:
            from vestry.orchestrator.chat_model_modes import (
                provider_options_for_chat_model_mode,
            )

            provider_options = provider_options_for_chat_model_mode(binding.mode)
            if provider_options is not None:
                request["extra_body"] = {"provider_options": provider_options}

        # Qwen chat is operated through its streaming path. Use the same
        # transport contract for the small title request instead of relying on
        # a separate non-streaming deployment path.
        if provider == "qwen":
            response_stream = await client.create(
                **request,
                stream=True,
            )
            chunks: list[str] = []
            completion = None
            async for event in response_stream:
                if isinstance(event, ResponseCompleted):
                    completion = event
                text = extract_response_delta_text(event)
                if text is not None:
                    chunks.append(text)
            if completion is None or completion.terminal_status != "completed":
                raise RuntimeError(
                    "Session title response did not complete: "
                    + (
                        completion.finish_reason or completion.terminal_status
                        if completion
                        else "missing completion"
                    )
                )
            return "".join(chunks)

        response = await client.create(
            **request,
            stream=False,
        )
        status = (
            response.get("status")
            if isinstance(response, dict)
            else getattr(response, "status", None)
        )
        if status in {"incomplete", "failed", "cancelled"}:
            raise RuntimeError(f"Session title response did not complete: {status}")
        text = extract_response_text(response)
        if text:
            return text
        if isinstance(response, dict):
            output_text = response.get("output_text")
            if isinstance(output_text, str):
                return output_text
        return ""

    def _resolve_provider(self, provider: str, provider_model: str) -> Any:
        try:
            return self._provider_resolver(
                provider=provider,
                provider_model=provider_model,
            )
        except TypeError:
            return self._provider_resolver(provider, provider_model)


def normalize_session_title(value: str) -> str:
    """Strip model formatting and enforce title length constraints."""
    title = _strip_title_markup(value)
    if not title:
        return ""

    if _contains_cjk(title):
        return _normalize_cjk_title(title)
    return _normalize_english_title(title)


def build_fallback_title(
    *,
    first_user_query: str,
    assistant_response_excerpt: str = "",
) -> str:
    source = first_user_query.strip() or assistant_response_excerpt.strip()
    if not source:
        return ""
    source = _strip_title_markup(source)
    if _contains_cjk(source):
        return _normalize_cjk_title(source)

    words = [
        word
        for word in _WORD_RE.findall(source)
        if word.lower() not in _ENGLISH_STOP_WORDS
    ]
    if len(words) < 2:
        words = _WORD_RE.findall(source)
    return _normalize_english_title(" ".join(words[:6]))


def _strip_title_markup(value: str) -> str:
    title = value.strip()
    title = _MARKDOWN_PREFIX_RE.sub("", title)
    title = title.replace("**", "").replace("__", "").replace("`", "")
    title = title.strip(
        " \t\r\n\"'\u201c\u201d\u2018\u2019\u300c\u300d\u300e\u300f\uff08\uff09()[]{}"
    )
    title = title.rstrip(_TRAILING_PUNCTUATION).strip()
    return title[:60].rstrip(_TRAILING_PUNCTUATION).strip()


def _contains_cjk(value: str) -> bool:
    return bool(_CJK_RE.search(value))


def _is_valid_title(value: str) -> bool:
    if not value or len(value) > 60:
        return False
    if _contains_cjk(value):
        return 3 <= len(value) <= 12
    return 2 <= len(_WORD_RE.findall(value)) <= 6


def _normalize_cjk_title(value: str) -> str:
    title = re.sub(r"\s+", "", value)
    title = re.sub(r"[\uff1f?\u3002\uff01\uff0c,\uff1b;\uff1a:]", "", title)
    for prefix in (
        "我應該如何",
        "我應該怎樣",
        "應該如何",
        "應該怎樣",
        "如何",
        "怎樣",
    ):
        if title.startswith(prefix):
            title = title[len(prefix) :]
            break
    title = title[:12].rstrip(_TRAILING_PUNCTUATION)
    return title


def _normalize_english_title(value: str) -> str:
    words = _WORD_RE.findall(value)
    if not words:
        return ""
    if len(words) == 1:
        words = [words[0], "chat"]
    return " ".join(words[:6])[:60].rstrip(_TRAILING_PUNCTUATION).strip()
