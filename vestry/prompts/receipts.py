"""Authenticated device receipts with a restart-safe latest-state outbox."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import platform
import tempfile
import time
from contextlib import suppress
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import jwt

from vestry.logging import get_logger
from vestry.prompts.registry import _read_prompt_source
from vestry.prompts.remote import PromptSync, active_prompt, managed_prompt_ids

logger = get_logger(__name__)
_reporter: PromptReporter | None = None


def current_reference(prompt_id: str) -> str:
    revision = active_prompt(prompt_id)
    text = revision.text if revision else _read_prompt_source(prompt_id)
    version = revision.version if revision else "bundled"
    return f"{prompt_id}:{version}:{hashlib.sha256(text.encode()).hexdigest()}"


def parse_reference(value: str) -> dict:
    prompt_id, version, digest = value.rsplit(":", 2)
    if (
        prompt_id not in managed_prompt_ids()
        or len(digest) != 64
        or any(c not in "0123456789abcdef" for c in digest)
    ):
        raise ValueError("Invalid managed prompt reference")
    number = 0 if version == "bundled" else int(version)
    if number < 0:
        raise ValueError("Invalid prompt version")
    return {"prompt_id": prompt_id, "version": number, "sha256": digest}


def record_usage(user_id: str | None, reference: str | None) -> None:
    """Called after provider activity, never just because a prompt was downloaded."""
    if _reporter and user_id and reference:
        try:
            _reporter.record_usage(user_id, reference)
        except (OSError, ValueError, TypeError):
            logger.warning("prompt_usage_receipt_failed")


def bind_reporting_session(user_id: str, bearer: str) -> None:
    if _reporter:
        _reporter.bind(user_id, bearer)


def clear_reporting_session() -> None:
    if _reporter:
        _reporter.token = None
        _reporter.user_id = None


class PromptReporter:
    def __init__(
        self, sync: PromptSync, *, transport: httpx.AsyncBaseTransport | None = None
    ):
        self.sync = sync
        self.path = sync.cache_path.with_suffix(".receipts.json")
        self.state = {"device_id": str(uuid4()), "users": {}}
        self._saved_state: str | None = None
        self.user_id: str | None = None
        self.token: str | None = None
        self.token_expires_at: float | None = None
        self.wake = asyncio.Event()
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(15, connect=5),
            transport=transport,
            follow_redirects=False,
        )
        self.last_error: str | None = None
        self.last_ack: int | None = None
        if self.path.exists():
            try:
                if self.path.stat().st_size > 1_000_000:
                    raise ValueError("Oversized receipt state")
                raw = json.loads(self.path.read_text())

                UUID(raw["device_id"])
                if not isinstance(raw["users"], dict):
                    raise ValueError("Invalid receipts")
                for user_id, user in raw["users"].items():
                    UUID(user_id)
                    if not isinstance(user["seq"], int) or user["seq"] < 0:
                        raise ValueError("Invalid sequence")
                    for prompt_id, item in user["used"].items():
                        parse_reference(
                            f"{prompt_id}:{item['version']}:{item['sha256']}"
                        )
                        if not isinstance(item["at"], int):
                            raise ValueError("Invalid usage timestamp")
                    # Reconstruct pending state; preserve its sequence for retries.
                    pending = user.get("pending")
                    if pending and pending.get("seq") != user["seq"]:
                        raise ValueError("Invalid pending sequence")
                self.state = raw
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                # Preserve corrupt state when the directory is writable.
                with suppress(OSError):
                    self.path.rename(
                        self.path.with_suffix(f".corrupt-{time.time_ns()}")
                    )
        try:
            self._save()
        except OSError:
            self.last_error = "local_storage_failed"
            logger.warning("prompt_receipt_storage_failed")

    def _save(self):
        serialized = json.dumps(self.state, ensure_ascii=False)
        if serialized == self._saved_state:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as handle:
                handle.write(serialized)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
            self._saved_state = serialized
        finally:
            Path(temporary).unlink(missing_ok=True)

    def bind(self, user_id: str, bearer: str):
        if not bearer or len(bearer) > 12000:
            return
        self.user_id, self.token = user_id, bearer
        # Authentication already happened at the binding endpoint. Read expiry
        # only to avoid sending an old credential after the renderer sleeps;
        # this does not establish identity or accept an unverified credential.
        self.token_expires_at = None
        try:
            claims = jwt.decode(bearer, options={"verify_signature": False})
            expiry = claims.get("exp")
            if isinstance(expiry, (int, float)):
                self.token_expires_at = expiry
        except jwt.PyJWTError:
            pass
        self.wake.set()

    def record_usage(self, user_id: str, reference: str):
        item = parse_reference(reference)
        user = self.state["users"].setdefault(user_id, {"used": {}, "seq": 0})
        previous = user["used"].get(item["prompt_id"])
        if previous and all(previous[k] == v for k, v in item.items()):
            return
        user["used"][item["prompt_id"]] = {**item, "at": int(time.time() * 1000)}
        self._save()
        self.wake.set()

    def payload(self, user_id):
        user = self.state["users"].setdefault(user_id, {"used": {}, "seq": 0})
        installed = (
            [
                {"prompt_id": p.prompt_id, "version": p.version, "sha256": p.digest}
                for p in self.sync.bundle.prompts
            ]
            if self.sync.bundle
            else [
                parse_reference(
                    f"{p}:bundled:{hashlib.sha256(_read_prompt_source(p).encode()).hexdigest()}"
                )
                for p in sorted(managed_prompt_ids())
            ]
        )
        payload = {
            "schema_version": 1,
            "device_id": self.state["device_id"],
            "device_name": f"{platform.system()} · {self.state['device_id'][:8]}",
            "platform": platform.system(),
            "app_version": os.environ.get("VESTRY_DESKTOP_BUILD_ID", "development"),
            "installed_revision": self.sync.bundle.revision
            if self.sync.bundle
            else None,
            "installed": installed,
            "used": sorted(user["used"].values(), key=lambda p: p["prompt_id"]),
            "sync_error": self.sync.last_error,
        }
        old = user.get("pending")
        if old is None or {k: v for k, v in old.items() if k != "seq"} != payload:
            user["seq"] += 1
            user["pending"] = {**payload, "seq": user["seq"]}
        self._save()
        return dict(user["pending"])

    async def send(self):
        if not self.token or not self.user_id:
            return
        if self.token_expires_at is not None and self.token_expires_at <= time.time():
            # Keep the pending receipt. TOKEN_REFRESHED rebinds a fresh token
            # through /auth/prompt-reporting-session and wakes this reporter.
            self.token = None
            self.last_error = "authentication_expired"
            return
        user_id, token = self.user_id, self.token
        try:
            payload = self.payload(user_id)
            response = await self.client.post(
                self.sync.endpoint + "/receipts",
                json=payload,
                headers={"Authorization": "Bearer " + token},
            )
            response.raise_for_status()
            ack = response.json()
            if (
                ack.get("reason") == "superseded"
                and isinstance(ack.get("sequence"), int)
                and ack["sequence"] > payload["seq"]
            ):
                user = self.state["users"][user_id]
                user["seq"] = ack["sequence"]
                user.pop("pending", None)
                self._save()
                self.wake.set()
                return
            if ack.get("accepted") is not True or ack.get("sequence") != payload["seq"]:
                raise ValueError("Receipt not acknowledged")
            self.last_ack = int(time.time() * 1000)
            self.last_error = None
        except (httpx.HTTPError, ValueError, OSError, TypeError) as exc:
            self.last_error = (
                f"http_{exc.response.status_code}"
                if isinstance(exc, httpx.HTTPStatusError)
                else type(exc).__name__
            )
            if (
                isinstance(exc, httpx.HTTPStatusError)
                and exc.response.status_code == 401
                and self.token == token
            ):
                self.token = None
            logger.warning("prompt_receipt_delivery_failed", reason=self.last_error)

    async def run(self):
        failures = 0
        try:
            while True:
                self.wake.clear()
                await self.send()
                failures = failures + 1 if self.last_error else 0
                delay = min(300, 10 * 2 ** min(failures, 5)) if failures else 300
                with suppress(TimeoutError):
                    await asyncio.wait_for(self.wake.wait(), delay)
        finally:
            await self.client.aclose()


def start_reporter(sync: PromptSync):
    global _reporter
    _reporter = PromptReporter(sync)
    return _reporter, asyncio.create_task(_reporter.run(), name="prompt-receipts")


def reset_reporter():
    global _reporter
    _reporter = None
