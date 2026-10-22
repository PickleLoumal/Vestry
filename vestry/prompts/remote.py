"""Langfuse prompt management, independent of tracing and private user data.

The official v2 prompt REST API is deliberately the only provider boundary.
Disk persistence, compatibility and desktop distribution are application-owned;
no SDK memory cache or telemetry worker is needed alongside these owners.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import re
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote, urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

from vestry.logging import get_logger

logger = get_logger(__name__)
CONTRACT_VERSION = 1
MAX_RESPONSE_BYTES = 1_000_000
_VARIABLE = re.compile(r"{{\s*([A-Za-z_][A-Za-z0-9_]*)\s*}}")


class PromptRevision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    prompt_id: str
    version: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=100_000)

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()


class PromptBundle(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    contract_version: Literal[1]
    label: str = Field(min_length=1, max_length=100)
    prompts: tuple[PromptRevision, ...] = Field(min_length=3, max_length=3)

    @field_validator("contract_version", mode="before")
    @classmethod
    def exact_contract(cls, value):
        if type(value) is not int:
            raise ValueError("Prompt contract must be an integer")
        return value

    @property
    def revision(self) -> str:
        return hashlib.sha256(self.model_dump_json().encode()).hexdigest()


_active: dict[str, PromptRevision] = {}


def active_prompt(prompt_id: str) -> PromptRevision | None:
    return _active.get(prompt_id)


def managed_prompt_ids() -> tuple[str, ...]:
    from vestry.prompts.registry import list_registered_prompts

    return tuple(p.id for p in list_registered_prompts() if p.managed)


def managed_prompt_names() -> dict[str, str]:
    """Provider display names are independent of durable runtime identities."""
    from vestry.prompts.registry import list_registered_prompts

    return {p.id: p.langfuse_name for p in list_registered_prompts() if p.managed}


def validate_bundle(bundle: PromptBundle, label: str) -> PromptBundle:
    from vestry.prompts.registry import _read_prompt_source

    ids = [p.prompt_id for p in bundle.prompts]
    if bundle.label != label or sorted(ids) != sorted(managed_prompt_ids()):
        raise ValueError("Prompt bundle label or managed identities do not match")
    for prompt in bundle.prompts:
        if not prompt.text.strip() or "@@@langfusePrompt:" in prompt.text:
            raise ValueError("Prompt text must be nonblank and fully resolved")
        expected = set(_VARIABLE.findall(_read_prompt_source(prompt.prompt_id)))
        if set(_VARIABLE.findall(prompt.text)) != expected:
            raise ValueError("Prompt template variables are incompatible")
    return bundle.model_copy(
        update={"prompts": tuple(sorted(bundle.prompts, key=lambda p: p.prompt_id))}
    )


def install_bundle(bundle: PromptBundle | None) -> None:
    # A single reference swap: synchronous readers cannot observe a partial set.
    global _active
    _active = {p.prompt_id: p for p in bundle.prompts} if bundle else {}


def _https_url(url: str) -> str:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "Prompt endpoint must be HTTPS without credentials, query or fragment"
        )
    return url.rstrip("/")


class PromptSync:
    def __init__(
        self,
        *,
        source: str,
        endpoint: str,
        label: str,
        cache_dir: Path,
        public_key: str | None = None,
        secret_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if source not in {"langfuse", "proxy"}:
            raise ValueError("Unknown prompt source")
        self.source, self.endpoint, self.label = source, _https_url(endpoint), label
        self._auth = (public_key, secret_key) if public_key and secret_key else None
        if source == "langfuse" and self._auth is None:
            raise ValueError("Langfuse prompt credentials are missing")
        identity = json.dumps(
            [
                source,
                self.endpoint,
                label,
                public_key if source == "langfuse" else None,
                CONTRACT_VERSION,
            ]
        )
        self.cache_path = (
            cache_dir / f"{hashlib.sha256(identity.encode()).hexdigest()[:24]}.json"
        )
        self.bundle: PromptBundle | None = None
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(35, connect=5),
            transport=transport,
            follow_redirects=False,
            limits=httpx.Limits(max_connections=6, max_keepalive_connections=3),
        )
        self.lock = asyncio.Lock()
        self.wake = asyncio.Event()
        self.last_success: datetime | None = None
        self.last_attempt: datetime | None = None
        self.last_error: str | None = None
        self.failures = 0
        self.retry_after = 0.0
        self.upstream_state = "unknown"
        self.watch_connected = False

    @property
    def etag(self) -> str | None:
        return f'"{self.bundle.revision}"' if self.bundle else None

    def status(self) -> dict:
        return {
            "state": "stale"
            if self.last_error
            else "current"
            if self.last_success
            else "cached"
            if self.bundle
            else "bundled",
            "upstream_state": self.upstream_state,
            "watch_connected": self.watch_connected,
            "source": self.source,
            "label": self.label,
            "revision": self.bundle.revision if self.bundle else None,
            "versions": {p.prompt_id: p.version for p in self.bundle.prompts}
            if self.bundle
            else {},
            "last_success": self.last_success.isoformat()
            if self.last_success
            else None,
            "last_attempt": self.last_attempt.isoformat()
            if self.last_attempt
            else None,
            "last_error": self.last_error,
            "consecutive_failures": self.failures,
        }

    def load_cache(self) -> None:
        try:
            if self.cache_path.stat().st_size > MAX_RESPONSE_BYTES:
                raise ValueError("Cache too large")
            record = json.loads(self.cache_path.read_bytes())
            bundle = validate_bundle(
                PromptBundle.model_validate(record["bundle"]), self.label
            )
            if record["sha256"] != bundle.revision:
                raise ValueError("Cache checksum mismatch")
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError):
            self.last_error = "cache_invalid"
            logger.warning("prompt_cache_invalid")
            return
        self.bundle = bundle
        install_bundle(bundle)

    def _save(self, bundle: PromptBundle) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=self.cache_path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "sha256": bundle.revision,
                        "bundle": bundle.model_dump(mode="json"),
                    },
                    handle,
                    ensure_ascii=False,
                )
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.cache_path)
        finally:
            Path(temporary).unlink(missing_ok=True)

    async def _get(self, url: str, **kwargs) -> tuple[int, dict]:
        # Bound decompressed response size, including malformed upstream bodies.
        async with self.client.stream("GET", url, **kwargs) as response:
            if self.source == "proxy":
                self.upstream_state = response.headers.get(
                    "X-Prompt-Source-State", "unknown"
                )
            if response.status_code in {429, 503}:
                try:
                    self.retry_after = min(
                        300, max(0, float(response.headers.get("Retry-After", "0")))
                    )
                except ValueError:
                    self.retry_after = 0
            if response.status_code == 304:
                return 304, {}
            response.raise_for_status()
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise ValueError("Prompt response too large")
            result = json.loads(body)
            if not isinstance(result, dict):
                raise ValueError("Prompt response must be an object")
            return response.status_code, result

    async def _fetch_langfuse(self, prompt_id: str) -> PromptRevision:
        name = managed_prompt_names()[prompt_id]
        _, payload = await self._get(
            f"{self.endpoint}/api/public/v2/prompts/{quote(name, safe='')}",
            params={"label": self.label},
            auth=self._auth,
            timeout=8,
        )
        config = payload.get("config")
        if (
            payload.get("name") != name
            or payload.get("type") != "text"
            or not isinstance(config, dict)
            or type(config.get("vestry_contract")) is not int
            or config["vestry_contract"] != CONTRACT_VERSION
            or self.label not in payload.get("labels", [])
        ):
            raise ValueError("Langfuse prompt is not compatible with this client")
        return PromptRevision(
            prompt_id=prompt_id, version=payload["version"], text=payload["prompt"]
        )

    async def refresh(self) -> bool:
        """Install a compatible set; lower versions are valid label-based rollbacks.

        Failed reads (including deleted labels) explicitly mark the source stale,
        without destroying the last verified offline copy. Never substitute latest.
        """
        async with self.lock:
            self.last_attempt = datetime.now(UTC)
            try:
                if self.source == "proxy":
                    status, payload = await self._get(
                        self.endpoint,
                        params={
                            "contract_version": CONTRACT_VERSION,
                            "label": self.label,
                        },
                        headers={"If-None-Match": self.etag} if self.etag else {},
                    )
                    if status == 304:
                        if self.bundle is None:
                            raise ValueError("304 without a cached bundle")
                        candidate = self.bundle
                    else:
                        candidate = PromptBundle.model_validate(payload)
                else:
                    # Wait for all requests even on failure; no orphaned task/client.
                    fetched = await asyncio.gather(
                        *(self._fetch_langfuse(i) for i in managed_prompt_ids()),
                        return_exceptions=True,
                    )
                    for item in fetched:
                        if isinstance(item, BaseException):
                            raise item
                    candidate = PromptBundle(
                        contract_version=CONTRACT_VERSION,
                        label=self.label,
                        prompts=tuple(fetched),
                    )
                candidate = validate_bundle(candidate, self.label)
                changed = self.bundle != candidate
                if changed:
                    await asyncio.to_thread(self._save, candidate)
                    self.bundle = candidate
                    install_bundle(candidate)
                    logger.info(
                        "prompt_bundle_updated",
                        revision=candidate.revision,
                        versions={p.prompt_id: p.version for p in candidate.prompts},
                    )
                self.last_success = datetime.now(UTC)
                self.last_error = None
                self.failures = 0
                self.retry_after = 0
                return changed
            except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError) as exc:
                error = (
                    f"http_{exc.response.status_code}"
                    if isinstance(exc, httpx.HTTPStatusError)
                    else type(exc).__name__
                )
                # No exception strings, URLs, credentials or prompt contents in logs.
                self.last_error = error
                self.failures += 1
                if self.failures == 1 or self.failures % 10 == 0:
                    logger.warning(
                        "prompt_refresh_failed",
                        source=self.source,
                        reason=error,
                        failures=self.failures,
                    )
                return False

    async def watch(self) -> None:
        """Revision-only notifications; reconnect always compares the current release.

        Cloudflare handles protocol ping/pong without waking the Durable Object.
        HTTP reconciliation remains available when a proxy blocks WebSockets.
        """
        from websockets.asyncio.client import connect
        from websockets.exceptions import WebSocketException

        url = "wss://" + self.endpoint.removeprefix("https://") + "/events"
        url += (
            f"?contract_version={CONTRACT_VERSION}&label={quote(self.label, safe='')}"
        )
        delay = 1.0
        while True:
            connected_at = time.monotonic()
            try:
                async with connect(
                    url,
                    open_timeout=10,
                    close_timeout=3,
                    ping_interval=30,
                    ping_timeout=15,
                    max_size=1024,
                ) as socket:
                    self.watch_connected = True
                    async for message in socket:
                        event = json.loads(message)
                        revision = (
                            event.get("revision") if isinstance(event, dict) else None
                        )
                        if not isinstance(revision, str) or not re.fullmatch(
                            r"[a-f0-9]{64}", revision
                        ):
                            raise ValueError("Invalid prompt notification")
                        if self.bundle is None or self.bundle.revision != revision:
                            self.wake.set()
            except (OSError, TimeoutError, WebSocketException, ValueError):
                pass
            finally:
                self.watch_connected = False
            if time.monotonic() - connected_at > 60:
                delay = 1.0
            await asyncio.sleep(delay * random.uniform(0.9, 1.1))
            delay = min(60, delay * 2)

    async def close(self) -> None:
        await self.client.aclose()


def create_prompt_sync(settings) -> PromptSync | None:
    if settings.prompt_source == "bundled":
        install_bundle(None)
        return None
    if settings.runtime_mode == "local_app" and settings.prompt_source == "langfuse":
        raise ValueError(
            "Desktop must use the prompt distribution endpoint, "
            "never project credentials"
        )
    endpoint = (
        settings.langfuse_host
        if settings.prompt_source == "langfuse"
        else settings.prompt_bundle_url
    )
    if not endpoint:
        raise ValueError("Prompt distribution URL is missing")
    home = Path(os.environ.get("VESTRY_DATA_HOME", Path.home() / ".vestry"))
    return PromptSync(
        source=settings.prompt_source,
        endpoint=endpoint,
        label=settings.prompt_label,
        cache_dir=settings.prompt_cache_dir or home / "cache" / "prompts",
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key.get_secret_value()
        if settings.langfuse_secret_key
        else None,
    )
