"""Actor-bound credential files encrypted with the application wrapping key."""

import base64
import hashlib
import json
import os
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class CredentialError(Exception):
    """Storage failures carry stable codes without private filesystem details."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class CredentialStore:
    def __init__(self, root: Path, key: str):
        self.root = root
        try:
            decoded = base64.b64decode(key, validate=True)
            self.cipher = AESGCM(decoded) if len(decoded) == 32 else None
        except (ValueError, TypeError):
            self.cipher = None

    def _path(self, actor: str) -> Path:
        if not actor:
            raise CredentialError("authentication_required")
        return self.root / (hashlib.sha256(actor.encode()).hexdigest() + ".enc")

    def read(self, actor: str) -> dict | None:
        if self.cipher is None:
            raise CredentialError("secure_storage_unavailable")
        path = self._path(actor)
        try:
            raw = path.read_bytes()
            value = json.loads(self.cipher.decrypt(raw[:12], raw[12:], actor.encode()))
            if not isinstance(value, dict):
                raise ValueError("credential record must be an object")
            return value
        except FileNotFoundError:
            return None
        except Exception:
            raise CredentialError("credentials_unreadable") from None

    def write(self, actor: str, value: dict) -> None:
        if self.cipher is None:
            raise CredentialError("secure_storage_unavailable")
        path = self._path(actor)
        try:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            nonce = os.urandom(12)
            raw = nonce + self.cipher.encrypt(
                nonce, json.dumps(value).encode(), actor.encode()
            )
            fd, temporary = tempfile.mkstemp(dir=self.root)
            try:
                with os.fdopen(fd, "wb") as output:
                    output.write(raw)
                os.replace(temporary, path)
            finally:
                Path(temporary).unlink(missing_ok=True)
        except (OSError, TypeError, ValueError):
            raise CredentialError("secure_storage_unavailable") from None

    def delete(self, actor: str) -> None:
        try:
            self._path(actor).unlink(missing_ok=True)
        except OSError:
            raise CredentialError("secure_storage_unavailable") from None
