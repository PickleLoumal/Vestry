"""Messages settings, with independent native read and send decisions.

These decisions belong to Vestry. Codex's preference files are never read or
used to authorize access to the user's Messages database.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from threading import RLock
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ApprovalMode = Literal["auto", "prompt", "writes", "approve"]
ReadAccessPolicy = Literal["askPerChat", "allowUnconfiguredChats", "allowAllChats"]
ReadDecision = Literal["alwaysAllow", "ask", "alwaysDeny"]
OPERATIONS = frozenset(
    {
        "find_chats",
        "read_messages",
        "search_messages",
        "count_message_activity",
        "read_image",
        "send_message",
    }
)


class MessagesError(Exception):
    """A stable, value-free error code safe for API and model boundaries."""

    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message or code
        super().__init__(self.message)


class ToolPreference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    approval_mode: ApprovalMode | None = None


class MessagesPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    default_tools_approval_mode: ApprovalMode = "auto"
    tools: dict[str, ToolPreference] = Field(default_factory=dict)
    read_access_policy: ReadAccessPolicy = "askPerChat"
    read_decisions: dict[str, ReadDecision] = Field(default_factory=dict)
    send_allow_all_chats: bool = False
    send_approved_chats: list[str] = Field(default_factory=list)


def validate_preferences(preferences: MessagesPreferences) -> MessagesPreferences:
    if preferences.tools.keys() - OPERATIONS:
        raise ValueError("Unknown Messages tool preference")
    if any(not guid.strip() for guid in preferences.read_decisions):
        raise ValueError("Read decision chat GUID must not be empty")
    if any(not guid.strip() for guid in preferences.send_approved_chats):
        raise ValueError("Send approval chat GUID must not be empty")
    return preferences.model_copy(
        update={
            "send_approved_chats": list(dict.fromkeys(preferences.send_approved_chats))
        }
    )


def read_decision(preferences: MessagesPreferences, chat_guid: str) -> ReadDecision:
    # The original app explicitly lets allowAllChats override a stored denial.
    if preferences.read_access_policy == "allowAllChats":
        return "alwaysAllow"
    explicit = preferences.read_decisions.get(chat_guid)
    if explicit is not None:
        return explicit
    return (
        "alwaysAllow"
        if preferences.read_access_policy == "allowUnconfiguredChats"
        else "ask"
    )


def tool_requires_approval(preferences: MessagesPreferences, operation: str) -> bool:
    tool = preferences.tools.get(operation)
    mode = (
        tool.approval_mode if tool else None
    ) or preferences.default_tools_approval_mode
    if mode == "prompt":
        return True
    if mode == "approve":
        return False
    # Auto relies on the native per-chat consent below. A remembered native
    # send permission must actually remove the next send prompt; writes mode
    # deliberately restores an ordinary prompt for every outgoing call.
    return mode == "writes" and operation == "send_message"


def arguments_fingerprint(arguments: dict) -> str:
    return hashlib.sha256(
        json.dumps(
            arguments, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


class MessagesPreferenceStore:
    """Actor-owned settings and exact pending approval scopes; never message bodies.

    Pending records contain argument fingerprints, stable IDs and display names.
    Keeping the approval scope on disk allows the existing durable tool resume to
    authorize the same scope after a backend restart.
    """

    def __init__(self, root: Path):
        self.root = root
        self.lock = RLock()

    def _path(self, actor: str) -> Path:
        if not actor or not actor.strip():
            raise MessagesError("messages_authentication_required")
        return self.root / (hashlib.sha256(actor.encode()).hexdigest() + ".json")

    def read(self, actor: str) -> dict:
        path = self._path(actor)
        with self.lock:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return {
                    "preferences": MessagesPreferences().model_dump(mode="json"),
                    "pending": {},
                }
            except (OSError, ValueError):
                raise MessagesError("messages_settings_unreadable") from None
            if not isinstance(data, dict):
                raise MessagesError("messages_settings_unreadable")
            return data

    def write(self, actor: str, record: dict) -> None:
        path = self._path(actor)
        with self.lock:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            descriptor, name = tempfile.mkstemp(dir=self.root)
            temporary = Path(name)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                    json.dump(record, output, ensure_ascii=False, separators=(",", ":"))
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)

    def preferences(self, actor: str) -> MessagesPreferences:
        try:
            return validate_preferences(
                MessagesPreferences.model_validate(
                    self.read(actor).get("preferences", {})
                )
            )
        except ValueError:
            raise MessagesError("messages_settings_unreadable") from None

    def set_preferences(
        self, actor: str, preferences: MessagesPreferences
    ) -> MessagesPreferences:
        normalized = validate_preferences(preferences)
        with self.lock:
            record = self.read(actor)
            record["preferences"] = normalized.model_dump(mode="json")
            # Installation or policy changes invalidate unfinished grants. The
            # canonical pending tool can safely ask again under the new settings.
            record["pending"] = {}
            self.write(actor, record)
        return normalized

    @staticmethod
    def key(session_id: str, call_id: str) -> str:
        if not session_id or not call_id:
            raise MessagesError("messages_authenticated_chat_required")
        return hashlib.sha256(json.dumps([session_id, call_id]).encode()).hexdigest()

    def pending(self, actor: str, session_id: str, call_id: str) -> dict | None:
        return self.read(actor).get("pending", {}).get(self.key(session_id, call_id))

    def set_pending(
        self, actor: str, session_id: str, call_id: str, pending: dict
    ) -> None:
        with self.lock:
            record = self.read(actor)
            record.setdefault("pending", {})[self.key(session_id, call_id)] = pending
            self.write(actor, record)

    def update_approval(
        self,
        actor: str,
        session_id: str,
        call_id: str,
        pending: dict,
        preferences: MessagesPreferences,
    ) -> None:
        with self.lock:
            record = self.read(actor)
            record["preferences"] = preferences.model_dump(mode="json")
            record.setdefault("pending", {})[self.key(session_id, call_id)] = pending
            self.write(actor, record)

    def forget_pending(self, actor: str, session_id: str, call_id: str) -> None:
        with self.lock:
            record = self.read(actor)
            if (
                record.setdefault("pending", {}).pop(
                    self.key(session_id, call_id), None
                )
                is not None
            ):
                self.write(actor, record)
