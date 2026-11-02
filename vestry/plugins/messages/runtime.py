"""Process-owned local Messages integration; no cloud or borrowed credentials."""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

from .database import MessagesDatabase
from .macos import MacOSMessagesBridge
from .service import MessagesService


@lru_cache(maxsize=1)
def get_messages_service() -> MessagesService:
    home = os.environ.get("VESTRY_DATA_HOME")
    root = (Path(home) if home else Path.home() / ".vestry") / "plugins/messages"
    bridge = MacOSMessagesBridge()
    database = MessagesDatabase(
        Path.home() / "Library/Messages/chat.db",
        body_decoder=bridge.decode_body,
        body_batch_decoder=bridge.decode_bodies,
        contact_resolver=bridge.resolve_contacts,
        timezone=bridge.local_timezone() if bridge.available else "UTC",
    )
    # A hosted/server backend must never expose the host Mac's private Messages
    # merely because an authenticated remote user installed the plugin.
    desktop = bool(
        os.environ.get("VESTRY_DESKTOP_BUILD_ID")
        or os.environ.get("VESTRY_DESKTOP_DEV")
    )
    return MessagesService(
        root, database, bridge, supported=sys.platform == "darwin" and desktop
    )
