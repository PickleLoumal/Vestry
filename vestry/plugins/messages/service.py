"""Messages native consent and execution, independent of transport and UI.

The ordinary tool runtime owns suspension, the user's decision, edited-argument
snapshots and external-write intent. This owner binds that trusted decision to
the exact actor/session/call and enforces the plugin's per-chat read/send scope.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from pydantic import ValidationError

from vestry.orchestrator.tool_outcome import ToolPermissionPreparationError
from vestry.orchestrator.tool_policy import PermissionDecision

from .contracts import normalize_arguments
from .database import normalized_handle
from .policy import (
    MessagesError,
    MessagesPreferences,
    MessagesPreferenceStore,
    arguments_fingerprint,
    read_decision,
    tool_requires_approval,
)

BODY_OPERATIONS = {"read_messages", "search_messages", "read_image"}
_PERMISSION_FILTER_MESSAGE = (
    "Some messages were omitted because read access was not approved "
    "or was blocked by the Never allow setting. "
    "No withheld content was returned."
)
_DIRECT_HANDLE = re.compile(r"^[+\d][\d\s().-]*$")


class MessagesService:
    def __init__(self, store_root: Path, database, bridge, *, supported: bool):
        self.store = MessagesPreferenceStore(store_root)
        self.database = database
        self.bridge = bridge
        self.supported = supported

    def preferences(self, actor: str) -> MessagesPreferences:
        return self.store.preferences(actor)

    def set_preferences(
        self, actor: str, preferences: MessagesPreferences
    ) -> MessagesPreferences:
        if not self.supported and preferences.enabled:
            raise MessagesError("messages_desktop_required")
        return self.store.set_preferences(actor, preferences)

    def status(self, actor: str) -> dict:
        if not self.supported:
            return {
                "available": False,
                "status": "unsupported",
                "detail": "Messages is available in the macOS desktop app.",
            }
        if not self.preferences(actor).enabled:
            return {"available": True, "status": "not_installed", "detail": None}
        try:
            self.database.probe()
        except Exception as exc:
            code = getattr(exc, "code", "messages_database_unavailable")
            permission_required = code == "messages_permission_required"
            return {
                "available": True,
                "status": "permission_required"
                if permission_required
                else "unavailable",
                "detail": (
                    "Grant Vestry Full Disk Access in macOS System Settings, "
                    "then restart Vestry. Make sure Messages has synced on this Mac."
                ),
            }
        return {"available": True, "status": "ready", "detail": None}

    def _enabled(self, actor: str, operation: str | None) -> MessagesPreferences:
        if not self.supported:
            raise MessagesError("messages_desktop_required")
        preferences = self.preferences(actor)
        if not preferences.enabled:
            raise MessagesError("messages_not_installed")
        tool = preferences.tools.get(operation) if operation else None
        if tool is not None and not tool.enabled:
            raise MessagesError("messages_tool_disabled")
        return preferences

    @staticmethod
    def _identity(context) -> tuple[str, str, str]:
        actor = getattr(context, "actor_id", None) or getattr(context, "user_id", None)
        session_id = getattr(context, "session_id", None)
        # ToolPermissionContext and its trusted resolution use the provider
        # call ID. The handler's canonical ID can instead be an external-write
        # intent journal ID; it must not select a different native consent.
        call_id = (
            getattr(context, "provider_call_id", None)
            or getattr(context, "call_id", None)
            or getattr(context, "canonical_call_id", None)
        )
        if not actor or not session_id or not call_id:
            raise MessagesError("messages_authenticated_chat_required")
        return actor, session_id, call_id

    def _db(self, operation: str, arguments: dict) -> dict:
        try:
            return self.database.execute(operation, arguments)
        except MessagesError:
            raise
        except Exception as exc:
            raise MessagesError(
                getattr(exc, "code", "messages_database_unavailable")
            ) from exc

    def _attachment(self, identifier: str) -> dict:
        try:
            return self.database.attachment(identifier)
        except Exception as exc:
            raise MessagesError(
                getattr(exc, "code", "messages_attachment_unavailable")
            ) from exc

    def search_chats(self, actor: str, query: str) -> dict:
        self._enabled(actor, None)
        result = self._db(
            "find_chats", {"name": query, "limit": 20} if query else {"limit": 20}
        )
        return {
            "chats": [
                {"chat_guid": chat["chat_guid"], "display_name": chat["display_name"]}
                for chat in result["chats"]
            ]
        }

    def approval(self, actor: str, call_id: str) -> dict:
        self._enabled(actor, None)
        matching = [
            item
            for item in self.store.read(actor).get("pending", {}).values()
            if item.get("call_id") == call_id and not item.get("approved")
        ]
        if not matching:
            raise MessagesError("messages_approval_not_found")
        if len(matching) != 1:
            raise MessagesError("messages_approval_ambiguous")
        scope = matching[0]
        return {
            key: scope[key]
            for key in ("operation", "session_id", "call_id", "chats", "arguments")
        }

    def permission_status(self) -> dict:
        if not self.supported:
            return {"contacts": "unavailable", "full_disk_access": False}
        return self.bridge.permission_status()

    def request_contacts_access(self, actor: str) -> dict:
        """Called only by the authenticated user's explicit settings action."""
        self._enabled(actor, None)
        try:
            return self.bridge.request_contacts_access()
        except Exception as exc:
            raise MessagesError(
                getattr(exc, "code", "messages_contacts_unavailable")
            ) from exc

    def _send_scope(self, arguments: dict) -> tuple[list[dict], dict]:
        args = dict(arguments)
        guid = args.get("chat_guid")
        recipients = args.get("recipients")
        if guid:
            chats = self.database.chat_details([guid])
            if len(chats) != 1:
                raise MessagesError("messages_chat_not_found")
            return chats, args
        resolved = []
        for recipient in recipients:
            value = recipient.strip()
            if "@" not in value and not _DIRECT_HANDLE.fullmatch(value):
                try:
                    contacts = self.bridge.resolve_contacts(value)
                except Exception as exc:
                    raise MessagesError(
                        getattr(exc, "code", "messages_contacts_unavailable")
                    ) from exc
                handles = list(
                    dict.fromkeys(
                        item["handle"] for item in contacts if item.get("handle")
                    )
                )
                if len(handles) != 1:
                    raise MessagesError(
                        "messages_recipient_ambiguous"
                        if handles
                        else "messages_recipient_not_found"
                    )
                value = handles[0]
            if normalized_handle(value) in {
                normalized_handle(handle) for handle in resolved
            }:
                raise MessagesError(
                    "invalid_messages_arguments",
                    "Recipients must resolve to different handles.",
                )
            resolved.append(value)
        args["recipients"] = resolved
        result = self._db(
            "find_chats",
            {"participants": resolved, "exact_participants": True, "limit": 1},
        )
        if result["chats"]:
            chat = result["chats"][0]
            chats = [
                {"chat_guid": chat["chat_guid"], "display_name": chat["display_name"]}
            ]
        else:
            # A not-yet-created conversation has no stable Messages GUID. This
            # exact recipient set can be approved for this call, never remembered
            # as a permanent chat approval before the native send returns a GUID.
            chats = [
                {
                    "chat_guid": "recipients:"
                    + arguments_fingerprint(
                        {
                            "recipients": sorted(
                                normalized_handle(handle) for handle in resolved
                            )
                        }
                    ),
                    "display_name": ", ".join(resolved),
                }
            ]
        return chats, args

    def _scope(self, operation: str, arguments: dict) -> list[dict]:
        if operation == "send_message":
            return self._send_scope(arguments)[0]
        if operation == "read_messages":
            return self.database.chat_details([arguments["chat_guid"]])
        if operation == "read_image":
            attachment = self._attachment(arguments["id"])
            return [
                {
                    "chat_guid": attachment["chat_guid"],
                    "display_name": attachment["display_name"],
                }
            ]
        return []

    def permission(self, context, operation: str) -> PermissionDecision:
        actor = context.actor_id
        try:
            preferences = self._enabled(actor, operation)
        except MessagesError as exc:
            if exc.code in {
                "messages_desktop_required",
                "messages_not_installed",
                "messages_tool_disabled",
            }:
                return PermissionDecision.deny(reason=exc.message, rule_id=exc.code)
            raise ToolPermissionPreparationError(
                exc.message, error_code=exc.code
            ) from exc
        try:
            if not context.call_id:
                asks = (
                    operation in BODY_OPERATIONS
                    or operation == "send_message"
                    or tool_requires_approval(preferences, operation)
                )
                return (
                    PermissionDecision.ask(
                        reason="Messages may require approval for the selected chats.",
                        rule_id="messages-native-consent",
                    )
                    if asks
                    else PermissionDecision.allow()
                )
            actor, session_id, call_id = self._identity(context)
            arguments = dict(context.arguments)
            generic_prompt = tool_requires_approval(preferences, operation)
            needs_scope = operation in BODY_OPERATIONS and (
                preferences.read_access_policy != "allowAllChats"
            )
            if (
                operation == "read_messages"
                and read_decision(preferences, arguments["chat_guid"]) == "alwaysAllow"
            ):
                needs_scope = False
            if operation == "search_messages" and needs_scope:
                guids = arguments.get("chat_guids")
                needs_scope = (
                    any(read_decision(preferences, guid) == "ask" for guid in guids)
                    if guids
                    else preferences.read_access_policy == "askPerChat"
                    or "ask" in preferences.read_decisions.values()
                )
            if operation == "send_message":
                needs_scope = generic_prompt or not (
                    preferences.send_allow_all_chats
                    or arguments.get("chat_guid") in preferences.send_approved_chats
                )
            # Resolve chat names/content only when they determine a consent
            # prompt. Execution owns the actual read and filters denied chats.
            search_snapshot = None
            if operation == "search_messages" and needs_scope:
                pending = self.store.pending(actor, session_id, call_id)
                if (
                    pending
                    and pending.get("operation") == operation
                    and pending.get("fingerprint") == arguments_fingerprint(arguments)
                ):
                    search_snapshot = pending.get("search_snapshot")
                if search_snapshot is None:
                    search_snapshot = self.database.prepare_search(arguments)
                chats = search_snapshot["chats"]
            else:
                chats = self._scope(operation, arguments) if needs_scope else []
            if operation in BODY_OPERATIONS:
                decisions = [
                    (chat, read_decision(preferences, chat["chat_guid"]))
                    for chat in chats
                ]
                blocked = [
                    chat for chat, decision in decisions if decision == "alwaysDeny"
                ]
                if blocked and operation != "search_messages":
                    return PermissionDecision.deny(
                        reason=(
                            "Read access to this chat is blocked by the Never allow "
                            "setting. No content was returned."
                        ),
                        rule_id="messages-read-denied",
                    )
                requested = [chat for chat, decision in decisions if decision == "ask"]
            elif operation == "send_message":
                requested = (
                    []
                    if preferences.send_allow_all_chats
                    else [
                        chat
                        for chat in chats
                        if chat["chat_guid"] not in preferences.send_approved_chats
                    ]
                )
            else:
                requested = []
            if not requested and not generic_prompt and search_snapshot is None:
                return PermissionDecision.allow()
            self.store.set_pending(
                actor,
                session_id,
                call_id,
                {
                    "session_id": session_id,
                    "call_id": call_id,
                    "operation": operation,
                    "arguments": arguments,
                    "fingerprint": arguments_fingerprint(arguments),
                    "chats": requested,
                    "approved": False,
                    **(
                        {"search_snapshot": search_snapshot}
                        if search_snapshot is not None
                        else {}
                    ),
                },
            )
            if not requested and not generic_prompt:
                return PermissionDecision.allow()
            names = ", ".join(chat["display_name"] for chat in requested)
            if operation == "send_message":
                reason = (
                    "Review the message, attachments and recipients before sending "
                    f"to {names or 'the selected chat'}."
                )
            elif operation in BODY_OPERATIONS and requested:
                reason = f"Allow reading messages in {names}?"
            else:
                reason = (
                    "This Messages tool requires approval under your plugin settings."
                )
            return PermissionDecision.ask(
                reason=reason, rule_id="messages-native-consent"
            )
        except MessagesError as exc:
            raise ToolPermissionPreparationError(
                exc.message, error_code=exc.code
            ) from exc
        except Exception as exc:
            code = getattr(exc, "code", "messages_unavailable")
            raise ToolPermissionPreparationError(code, error_code=code) from exc

    def resolve_approval(
        self, operation: str, arguments: dict, answers: dict[str, str], context
    ) -> dict:
        actor, session_id, call_id = self._identity(context)
        preferences = self._enabled(actor, operation)
        scope = self.store.pending(actor, session_id, call_id)
        if (
            not scope
            or scope.get("operation") != operation
            or scope.get("fingerprint") != arguments_fingerprint(arguments)
        ):
            raise MessagesError("messages_approval_scope_changed")
        if answers.keys() - {
            "mode",
            "text",
            "recipients",
            "attachments",
            "read_chat_guids",
        }:
            raise MessagesError("invalid_messages_approval")
        mode = answers.get("mode", "once")
        if mode not in {"once", "alwaysAllow"}:
            raise MessagesError("invalid_messages_approval")
        args = dict(arguments)
        chats = scope["chats"]
        if operation == "send_message":
            for key in ("text", "recipients", "attachments"):
                if key not in answers:
                    continue
                if key == "text":
                    args[key] = answers[key]
                else:
                    try:
                        values = json.loads(answers[key])
                    except ValueError:
                        raise MessagesError("invalid_messages_approval") from None
                    args[key] = values
            if arguments.get("chat_guid") and args.get("recipients"):
                raise MessagesError("invalid_messages_approval")
            # The form can remove existing text or attachments. The native
            # tool schema requires nonempty values when these optional keys are
            # present, so removal must omit the key before binding the grant.
            if "text" in answers and args["text"] == "":
                args.pop("text", None)
            if "attachments" in answers and not args["attachments"]:
                args.pop("attachments", None)
            if args.get("chat_guid") and not args.get("recipients"):
                args.pop("recipients", None)
            try:
                args = normalize_arguments(operation, args)
            except ValidationError as exc:
                raise MessagesError("invalid_messages_approval", str(exc)) from None
            user_edited = any(
                args.get(key) != arguments.get(key)
                for key in ("text", "attachments", "recipients")
                if key in answers
            )
            chats, args = self._send_scope(args)
        elif answers.keys() & {"text", "recipients", "attachments"}:
            raise MessagesError("invalid_messages_approval")
        selected = {chat["chat_guid"] for chat in chats}
        if "read_chat_guids" in answers:
            if operation not in BODY_OPERATIONS:
                raise MessagesError("invalid_messages_approval")
            try:
                choices = json.loads(answers["read_chat_guids"])
            except ValueError:
                raise MessagesError("invalid_messages_approval") from None
            if (
                not isinstance(choices, list)
                or any(not isinstance(guid, str) for guid in choices)
                or not set(choices) <= selected
            ):
                raise MessagesError("invalid_messages_approval")
            selected = set(choices)
        if mode == "alwaysAllow" and operation in BODY_OPERATIONS:
            for guid in selected:
                if read_decision(preferences, guid) == "alwaysDeny":
                    raise MessagesError("messages_read_denied")
                preferences.read_decisions[guid] = "alwaysAllow"
        if operation != "send_message":
            user_edited = False
        scope.update(
            {
                "approved": True,
                "approved_fingerprint": arguments_fingerprint(args),
                "approved_chat_guids": sorted(selected),
                "dispatch_chat_guid": next(
                    (
                        chat["chat_guid"]
                        for chat in chats
                        if operation == "send_message"
                        and not chat["chat_guid"].startswith("recipients:")
                    ),
                    None,
                ),
                "remember": mode == "alwaysAllow",
                "user_edited": user_edited,
            }
        )
        self.store.update_approval(actor, session_id, call_id, scope, preferences)
        return args

    def discard_approval(self, operation: str, arguments: dict, context) -> None:
        """Forget only this denied/cancelled invocation's pending native scope."""
        actor, session_id, call_id = self._identity(context)
        pending = self.store.pending(actor, session_id, call_id)
        if (
            pending is not None
            and pending.get("operation") == operation
            and pending.get("fingerprint") == arguments_fingerprint(arguments)
        ):
            self.store.forget_pending(actor, session_id, call_id)

    @staticmethod
    def _filter_messages(result: dict, allowed: set[str]) -> dict:
        chats = {chat["local_ref"]: chat for chat in result.get("chats", [])}
        permitted_refs = {
            ref for ref, chat in chats.items() if chat["chat_guid"] in allowed
        }
        messages = [
            message
            for message in result.get("messages", [])
            if message["chat"] in permitted_refs
        ]
        sender_refs = {message["sender"] for message in messages}
        used_chat_refs = {message["chat"] for message in messages}
        filtered = len(messages) != len(result.get("messages", []))
        output = {
            **result,
            "messages": messages,
            "chats": [
                chat
                for chat in result.get("chats", [])
                if chat["local_ref"] in used_chat_refs
            ],
            "senders": [
                sender
                for sender in result.get("senders", [])
                if sender["local_ref"] in sender_refs
            ],
        }
        if filtered:
            output["permission_filtered"] = True
            output["permission_filter_message"] = _PERMISSION_FILTER_MESSAGE
        return output

    async def execute(self, operation: str, arguments: dict, context) -> dict:
        actor, session_id, call_id = self._identity(context)
        preferences = self._enabled(actor, operation)
        grant = self.store.pending(actor, session_id, call_id)
        approved = bool(
            grant
            and grant.get("approved")
            and grant.get("operation") == operation
            and grant.get("approved_fingerprint") == arguments_fingerprint(arguments)
        )
        approved_guids = (
            set(grant.get("approved_chat_guids", [])) if approved else set()
        )
        if tool_requires_approval(preferences, operation) and not approved:
            raise MessagesError("messages_tool_approval_required")
        try:
            if operation == "send_message":
                if approved:
                    # The approval's exact target must also be the physical
                    # target. A phone can have separate SMS/iMessage chats;
                    # resolving recipients independently again could authorize
                    # one chat and send through another service's chat.
                    actual = dict(arguments)
                    dispatch_guid = grant.get("dispatch_chat_guid")
                    guids = approved_guids
                else:
                    chats, actual = await asyncio.to_thread(self._send_scope, arguments)
                    guids = {chat["chat_guid"] for chat in chats}
                    dispatch_guid = next(
                        (guid for guid in guids if not guid.startswith("recipients:")),
                        None,
                    )
                permitted = (
                    preferences.send_allow_all_chats
                    or guids <= set(preferences.send_approved_chats)
                    or (approved and guids <= approved_guids)
                )
                if not permitted:
                    raise MessagesError("messages_send_approval_required")
                dispatch = dict(actual)
                if dispatch_guid:
                    dispatch["chat_guid"] = dispatch_guid
                    dispatch.pop("recipients", None)
                result = await asyncio.to_thread(self.bridge.send, dispatch)
                result = {
                    **result,
                    "user_edited": bool(approved and grant.get("user_edited")),
                }
                if approved and grant.get("remember"):
                    actual_guid = result.get("chat_guid") or next(
                        (guid for guid in guids if not guid.startswith("recipients:")),
                        None,
                    )
                    if actual_guid:
                        with self.store.lock:
                            record = self.store.read(actor)
                            current = MessagesPreferences.model_validate(
                                record["preferences"]
                            )
                            current.send_approved_chats = list(
                                dict.fromkeys(
                                    [*current.send_approved_chats, actual_guid]
                                )
                            )
                            record["preferences"] = current.model_dump(mode="json")
                            self.store.write(actor, record)
                return result
            if operation == "read_image":
                attachment = await asyncio.to_thread(self._attachment, arguments["id"])
                guid = attachment["chat_guid"]
                decision = read_decision(preferences, guid)
                if decision == "alwaysDeny" or not (
                    decision == "alwaysAllow" or guid in approved_guids
                ):
                    raise MessagesError("messages_read_approval_required")
                result = await asyncio.to_thread(self.bridge.read_image, attachment)
                return result
            search_snapshot = (
                grant.get("search_snapshot")
                if operation == "search_messages"
                and grant
                and grant.get("operation") == operation
                and grant.get("fingerprint") == arguments_fingerprint(arguments)
                else None
            )
            if search_snapshot is not None:
                allowed = {
                    chat["chat_guid"]
                    for chat in search_snapshot["chats"]
                    if read_decision(preferences, chat["chat_guid"]) == "alwaysAllow"
                    or (
                        read_decision(preferences, chat["chat_guid"]) != "alwaysDeny"
                        and chat["chat_guid"] in approved_guids
                    )
                }
                keys = search_snapshot["message_keys"]
                authorized_keys = [key for key in keys if key[3] in allowed]
                result = await asyncio.to_thread(
                    self.database.execute_prepared_search,
                    {**search_snapshot, "message_keys": authorized_keys},
                )
                if len(authorized_keys) != len(keys):
                    result["permission_filtered"] = True
                    result["permission_filter_message"] = _PERMISSION_FILTER_MESSAGE
                return result
            result = await asyncio.to_thread(self._db, operation, arguments)
            if (
                operation not in BODY_OPERATIONS
                or preferences.read_access_policy == "allowAllChats"
            ):
                return result
            decisions = {
                chat["chat_guid"]: read_decision(preferences, chat["chat_guid"])
                for chat in result.get("chats", [])
            }
            allowed = {
                guid
                for guid, decision in decisions.items()
                if decision == "alwaysAllow"
                or (decision != "alwaysDeny" and guid in approved_guids)
            }
            if operation == "read_messages" and decisions.keys() - allowed:
                raise MessagesError("messages_read_approval_required")
            return self._filter_messages(result, allowed)
        except MessagesError:
            raise
        except Exception as exc:
            raise MessagesError(
                getattr(exc, "code", "messages_operation_failed")
            ) from exc
        finally:
            if grant is not None:
                self.store.forget_pending(actor, session_id, call_id)
