"""Google Desktop OAuth: system-browser consent, PKCE, loopback callback."""

import asyncio
import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from vestry.infrastructure.credentials import CredentialError, CredentialStore

from .errors import GmailError
from .policy import GmailPreferences, validate_preferences

SCOPE = "https://www.googleapis.com/auth/gmail.modify"
TOKEN_URL = "https://oauth2.googleapis.com/token"


@dataclass
class Attempt:
    actor: str
    id: str
    state: str
    verifier: str
    future: asyncio.Future
    created: float
    status: str = "pending"
    error: str | None = None
    server: asyncio.Server | None = None
    task: asyncio.Task | None = None


class GmailAuth:
    def __init__(
        self,
        store: CredentialStore,
        client_id: str,
        client_secret: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.store = store
        self.client_id = client_id
        self.client_secret = client_secret
        self.transport = transport
        self.attempts: dict[str, Attempt] = {}
        self.locks: dict[str, asyncio.Lock] = {}

    def lock(self, actor: str) -> asyncio.Lock:
        return self.locks.setdefault(actor, asyncio.Lock())

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=30, transport=self.transport, follow_redirects=False
        )

    @staticmethod
    def _connection_state(record: dict | None) -> str:
        if not record:
            return "disconnected"
        return "reauth_required" if record.get("reauth_required") else "connected"

    def _connected_record(self, actor: str) -> dict:
        record = self.store.read(actor)
        state = self._connection_state(record)
        if state == "disconnected":
            raise GmailError("gmail_not_connected")
        if state == "reauth_required":
            raise GmailError("reauth_required")
        assert record is not None
        return record

    def preferences(
        self, actor: str | None, *, for_execution: bool = False
    ) -> GmailPreferences:
        if for_execution:
            if not actor:
                raise GmailError("authenticated_chat_required")
            record = self._connected_record(actor)
        else:
            record = self.store.read(actor) if actor and self.store.cipher else None
        return GmailPreferences.model_validate((record or {}).get("preferences", {}))

    async def set_preferences(self, actor: str, preferences: GmailPreferences):
        validate_preferences(preferences)
        async with self.lock(actor):
            record = self.store.read(actor)
            if not record:
                raise GmailError("gmail_not_connected")
            self.store.write(
                actor, {**record, "preferences": preferences.model_dump(mode="json")}
            )

    def status(self, actor: str) -> dict:
        available = bool(self.client_id and self.store.cipher)
        try:
            record = self.store.read(actor) if self.store.cipher else None
        except CredentialError:
            return {"available": available, "status": "reauth_required", "email": None}
        return {
            "available": available,
            "status": self._connection_state(record),
            "email": record.get("email") if record else None,
        }

    async def _tokens(self, data: dict) -> dict:
        data = {**data, "client_id": self.client_id}
        if self.client_secret:
            data["client_secret"] = self.client_secret
        try:
            async with self.client() as client:
                response = await client.post(TOKEN_URL, data=data)
        except httpx.HTTPError:
            raise GmailError("google_unavailable") from None
        if response.status_code != 200:
            try:
                invalid = response.json().get("error") == "invalid_grant"
            except ValueError:
                invalid = False
            raise GmailError("reauth_required" if invalid else "google_auth_failed")
        result = response.json()
        if not result.get("access_token"):
            raise GmailError("google_auth_failed")
        result["expires_at"] = time.time() + int(result.get("expires_in", 3600))
        return result

    async def access_token(self, actor: str) -> str:
        async with self.lock(actor):
            record = self._connected_record(actor)
            if record.get("expires_at", 0) > time.time() + 60:
                return record["access_token"]
            try:
                fresh = await self._tokens(
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": record["refresh_token"],
                    }
                )
            except GmailError as exc:
                if exc.code == "reauth_required":
                    self.store.write(actor, {**record, "reauth_required": True})
                raise
            self.store.write(actor, {**record, **fresh})
            return fresh["access_token"]

    async def mark_expired(self, actor: str, rejected_token: str) -> None:
        async with self.lock(actor):
            record = self.store.read(actor)
            if record and record.get("access_token") == rejected_token:
                self.store.write(actor, {**record, "expires_at": 0})

    async def start(self, actor: str) -> dict:
        if not self.status(actor)["available"]:
            raise GmailError("gmail_not_configured")
        for old in list(self.attempts.values()):
            if old.actor == actor and old.status == "pending":
                await self.cancel(actor, old.id)
            if old.status != "pending" and time.monotonic() - old.created > 900:
                self.attempts.pop(old.id, None)
        attempt = Attempt(
            actor,
            secrets.token_urlsafe(24),
            secrets.token_urlsafe(32),
            secrets.token_urlsafe(64),
            asyncio.get_running_loop().create_future(),
            time.monotonic(),
        )

        async def callback(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            status, message = (
                "400 Bad Request",
                "Authorization was not accepted. Return to Vestry.",
            )
            try:
                header = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
                method, target, _ = (
                    header.split(b"\r\n", 1)[0].decode("ascii").split(" ", 2)
                )
                url = urlsplit(target)
                query = parse_qs(url.query)
                state = query.get("state", [""])[0]
                if (
                    method == "GET"
                    and url.path == "/oauth/gmail/callback"
                    and secrets.compare_digest(state, attempt.state)
                    and not attempt.future.done()
                ):
                    if query.get("error"):
                        code = {
                            "access_denied": "consent_denied",
                            "admin_policy_enforced": "google_admin_policy",
                        }.get(query["error"][0], "google_auth_failed")
                        attempt.future.set_exception(GmailError(code))
                    elif query.get("code"):
                        attempt.future.set_result(query["code"][0])
                    else:
                        raise ValueError("missing code")
                    status, message = (
                        "200 OK",
                        "You can close this window and return to Vestry.",
                    )
            except (
                ValueError,
                UnicodeError,
                TimeoutError,
                asyncio.IncompleteReadError,
                asyncio.LimitOverrunError,
            ):
                pass
            finally:
                body = message.encode()
                writer.write(
                    (
                        f"HTTP/1.1 {status}\r\n"
                        "Content-Type: text/plain; charset=utf-8\r\n"
                        "Cache-Control: no-store\r\n"
                        f"Content-Length: {len(body)}\r\n"
                        "Connection: close\r\n\r\n"
                    ).encode()
                    + body
                )
                try:
                    await writer.drain()
                finally:
                    writer.close()

        attempt.server = await asyncio.start_server(
            callback, "127.0.0.1", 0, limit=8192
        )
        port = attempt.server.sockets[0].getsockname()[1]
        redirect = f"http://127.0.0.1:{port}/oauth/gmail/callback"
        self.attempts[attempt.id] = attempt
        attempt.task = asyncio.create_task(self._complete(attempt, redirect))
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(attempt.verifier.encode()).digest())
            .decode()
            .rstrip("=")
        )
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
            {
                "client_id": self.client_id,
                "redirect_uri": redirect,
                "response_type": "code",
                "scope": SCOPE,
                "state": attempt.state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "access_type": "offline",
                "prompt": "consent select_account",
            }
        )
        return {"id": attempt.id, "authorization_url": url}

    async def _complete(self, attempt: Attempt, redirect: str):
        try:
            code = await asyncio.wait_for(attempt.future, 300)
            tokens = await self._tokens(
                {
                    "grant_type": "authorization_code",
                    "code": code,
                    "code_verifier": attempt.verifier,
                    "redirect_uri": redirect,
                }
            )
            if SCOPE not in tokens.get("scope", "").split() or not tokens.get(
                "refresh_token"
            ):
                raise GmailError("gmail_permission_required")
            async with self.client() as client:
                profile = await client.get(
                    "https://gmail.googleapis.com/gmail/v1/users/me/profile",
                    headers={"Authorization": f"Bearer {tokens['access_token']}"},
                )
            if profile.status_code != 200 or not profile.json().get("emailAddress"):
                raise GmailError("gmail_profile_unavailable")
            async with self.lock(attempt.actor):
                try:
                    old = self.store.read(attempt.actor) or {}
                except CredentialError:
                    old = {}
                self.store.write(
                    attempt.actor,
                    {
                        **tokens,
                        "email": profile.json()["emailAddress"],
                        "preferences": old.get("preferences", {}),
                    },
                )
            attempt.status = "completed"
        except asyncio.CancelledError:
            attempt.status = "cancelled"
        except TimeoutError:
            attempt.status, attempt.error = "failed", "authorization_expired"
        except (GmailError, CredentialError) as exc:
            attempt.status, attempt.error = "failed", exc.code
        except Exception:
            attempt.status, attempt.error = "failed", "google_auth_failed"
        finally:
            attempt.verifier = ""
            if attempt.server:
                attempt.server.close()
                await attempt.server.wait_closed()

    def attempt(self, actor: str, attempt_id: str) -> Attempt:
        value = self.attempts.get(attempt_id)
        if not value or value.actor != actor:
            raise GmailError("login_not_found")
        return value

    def login_status(self, actor: str, attempt_id: str) -> dict:
        value = self.attempt(actor, attempt_id)
        return {"id": value.id, "status": value.status, "error": value.error}

    async def cancel(self, actor: str, attempt_id: str):
        value = self.attempt(actor, attempt_id)
        if value.task and value.status == "pending":
            value.task.cancel()
            await asyncio.gather(value.task, return_exceptions=True)
            value.status = "cancelled"
            if value.server:
                value.server.close()
                await value.server.wait_closed()

    async def disconnect(self, actor: str) -> bool:
        for attempt in list(self.attempts.values()):
            if attempt.actor == actor:
                await self.cancel(actor, attempt.id)
        async with self.lock(actor):
            try:
                record = self.store.read(actor)
            except CredentialError:
                record = None
            self.store.delete(actor)
            if not record:
                return False
            try:
                async with self.client() as client:
                    response = await client.post(
                        "https://oauth2.googleapis.com/revoke",
                        data={
                            "token": record.get("refresh_token", record["access_token"])
                        },
                    )
                return response.status_code == 200
            except httpx.HTTPError:
                return False

    async def close(self):
        for attempt in list(self.attempts.values()):
            await self.cancel(attempt.actor, attempt.id)
