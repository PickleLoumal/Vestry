"""Process-owned native plugin configuration and OAuth lifecycle."""

import os
from functools import lru_cache
from pathlib import Path

from vestry.config import settings

from .credentials import CredentialStore
from .oauth import GmailAuth


@lru_cache(maxsize=1)
def get_gmail_auth() -> GmailAuth:
    home = os.environ.get("VESTRY_DATA_HOME")
    # Never place credential files below the upload/document roots.
    root = (
        Path(home) / "plugins/gmail"
        if home
        else Path.home() / ".vestry/plugins/gmail"
    )
    return GmailAuth(
        CredentialStore(root, settings.gmail_credential_encryption_key or ""),
        settings.gmail_oauth_client_id or "",
        settings.gmail_oauth_client_secret or "",
    )


async def close_gmail_logins():
    if get_gmail_auth.cache_info().currsize:
        await get_gmail_auth().close()
