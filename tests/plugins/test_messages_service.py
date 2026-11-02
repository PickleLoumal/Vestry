from __future__ import annotations

import copy
import json
import sqlite3
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from vestry.orchestrator.tool_outcome import ToolPermissionPreparationError
from vestry.plugins.messages.database import MessagesDatabase
from vestry.plugins.messages.policy import (
    MessagesError,
    MessagesPreferences,
    ToolPreference,
    read_decision,
    tool_requires_approval,
)
from vestry.plugins.messages.service import MessagesService


def context(arguments=None, *, actor="owner", session="session", call="call"):
    return SimpleNamespace(
        actor_id=actor, session_id=session, call_id=call, arguments=arguments or {}
    )


class Database:
    def __init__(self):
        self.calls = []
        self.prepared = {}
        self.probes = 0
        self.chats = [
            {"chat_guid": "bank-a", "display_name": "Bank A", "local_ref": "0"},
            {"chat_guid": "bank-b", "display_name": "Bank B", "local_ref": "1"},
            {"chat_guid": "bank-c", "display_name": "Bank C", "local_ref": "2"},
        ]
        self.messages = [
            {
                "chat": "0",
                "sender": "0",
                "body": "A receipt HKD80",
                "date": "2026-11-01T12:21:14Z",
            },
            {
                "chat": "1",
                "sender": "1",
                "body": "B withheld personal content",
                "date": "2026-11-01T12:20:14Z",
            },
            {
                "chat": "2",
                "sender": "2",
                "body": "C receipt HKD20",
                "date": "2026-11-01T12:19:14Z",
            },
        ]

    def probe(self):
        self.probes += 1
        return {"available": True}

    def chat_details(self, guids):
        return [
            {
                "chat_guid": guid,
                "display_name": next(
                    (
                        chat["display_name"]
                        for chat in self.chats
                        if chat["chat_guid"] == guid
                    ),
                    guid,
                ),
            }
            for guid in guids
        ]

    def execute(self, operation, arguments):
        self.calls.append((operation, dict(arguments)))
        if operation == "find_chats":
            if arguments.get("participants"):
                handle = arguments["participants"][0]
                chats = (
                    [{"chat_guid": "existing-alice", "display_name": "Alice"}]
                    if handle == "+85211111111"
                    else []
                )
                return {"chats": chats, "participants": [], "has_more": False}
            return {"chats": self.chats, "participants": [], "has_more": False}
        if operation == "count_message_activity":
            return {
                "breakdown": "overall",
                "matching_chat_count": 3,
                "overall_activity": {"total": 3, "sent": 0, "received": 3},
            }
        chats = self.chats
        messages = self.messages
        if operation == "read_messages":
            chats = [
                chat for chat in chats if chat["chat_guid"] == arguments["chat_guid"]
            ]
            refs = {chat["local_ref"] for chat in chats}
            messages = [message for message in messages if message["chat"] in refs]
        return {
            "chats": chats,
            "messages": messages,
            "senders": [
                {"local_ref": str(index), "handle": f"sender-{index}"}
                for index in range(len(self.chats))
            ],
            "next_cursor": "same-opaque-continuation",
        }

    def attachment(self, identifier):
        return {
            "id": identifier,
            "chat_guid": "bank-a",
            "display_name": "Bank A",
            "path": "/private/test/receipt.png",
        }

    def prepare_search(self, arguments):
        page = self.execute("search_messages", arguments)
        self.prepared = copy.deepcopy(page)
        chats = {chat["local_ref"]: chat for chat in page["chats"]}
        return {
            "chats": [
                {"chat_guid": chat["chat_guid"], "display_name": chat["display_name"]}
                for chat in page["chats"]
            ],
            "message_keys": [
                [index, index, str(index), chats[message["chat"]]["chat_guid"]]
                for index, message in enumerate(page["messages"])
            ],
            "next_cursor": page["next_cursor"],
        }

    def execute_prepared_search(self, snapshot):
        selected = [
            self.prepared["messages"][key[0]] for key in snapshot["message_keys"]
        ]
        refs = {message["chat"] for message in selected}
        senders = {message["sender"] for message in selected}
        return {
            "messages": selected,
            "chats": [
                chat for chat in self.prepared["chats"] if chat["local_ref"] in refs
            ],
            "senders": [
                sender
                for sender in self.prepared["senders"]
                if sender["local_ref"] in senders
            ],
            "next_cursor": snapshot["next_cursor"],
        }


class Bridge:
    def __init__(self):
        self.sends = []
        self.images = []
        self.contacts = []

    def resolve_contacts(self, query):
        self.contacts.append(query)
        return [{"handle": "+85211111111", "name": "Alice"}]

    def send(self, arguments):
        self.sends.append(dict(arguments))
        return {"status": "submitted", "chat_guid": "created-chat", **arguments}

    def read_image(self, metadata):
        self.images.append(dict(metadata))
        return {"mime_type": "image/png", "data_base64": "iVBORw0KGgo="}

    def permission_status(self):
        return {"contacts": "granted", "full_disk_access": True}

    def request_contacts_access(self):
        return {"status": "granted"}


@pytest.fixture
def service(tmp_path):
    result = MessagesService(tmp_path, Database(), Bridge(), supported=True)
    result.set_preferences("owner", MessagesPreferences(enabled=True))
    return result


def test_installation_and_server_boundary_do_not_probe_private_database(tmp_path):
    db = Database()
    local = MessagesService(tmp_path, db, Bridge(), supported=True)
    assert local.status("owner")["status"] == "not_installed"
    assert db.probes == 0 and db.calls == []
    server = MessagesService(tmp_path, db, Bridge(), supported=False)
    assert server.status("owner")["status"] == "unsupported"
    with pytest.raises(MessagesError, match="messages_desktop_required"):
        server.set_preferences("owner", MessagesPreferences(enabled=True))
    assert db.probes == 0 and db.calls == []


@pytest.mark.parametrize(
    ("policy", "saved", "expected"),
    [
        ("askPerChat", {}, "ask"),
        ("askPerChat", {"a": "alwaysAllow"}, "alwaysAllow"),
        ("allowUnconfiguredChats", {}, "alwaysAllow"),
        ("allowUnconfiguredChats", {"a": "ask"}, "ask"),
        ("allowUnconfiguredChats", {"a": "alwaysDeny"}, "alwaysDeny"),
        ("allowAllChats", {"a": "alwaysDeny"}, "alwaysAllow"),
    ],
)
def test_native_read_policy_precedence(policy, saved, expected):
    assert (
        read_decision(
            MessagesPreferences(read_access_policy=policy, read_decisions=saved), "a"
        )
        == expected
    )


def test_mode_and_native_consent_are_independent(service):
    preferences = MessagesPreferences(
        enabled=True, default_tools_approval_mode="approve"
    )
    assert not tool_requires_approval(preferences, "send_message")
    service.set_preferences("owner", preferences)
    assert (
        service.permission(context({"chat_guid": "bank-a"}), "read_messages").decision
        == "ask"
    )
    assert (
        service.permission(
            context({"chat_guid": "bank-a", "text": "Hello"}), "send_message"
        ).decision
        == "ask"
    )
    preferences.default_tools_approval_mode = "writes"
    assert tool_requires_approval(preferences, "send_message")
    assert not tool_requires_approval(preferences, "find_chats")


def test_actor_store_is_private_and_decisions_do_not_authorize_another_actor(service):
    owner = service.preferences("owner")
    owner.read_decisions["bank-a"] = "alwaysAllow"
    service.set_preferences("owner", owner)
    assert service.preferences("other").enabled is False
    path = service.store._path("owner")
    assert path.stat().st_mode & 0o777 == 0o600
    assert "owner" not in path.name
    assert (
        service.permission(
            context({"chat_guid": "bank-a"}, actor="other"), "read_messages"
        ).decision
        == "deny"
    )


@pytest.mark.asyncio
async def test_allow_once_is_exact_actor_session_call_and_survives_backend_restart(
    service,
):
    args = {"chat_guid": "bank-a", "limit": 1}
    request = context(args)
    assert service.permission(request, "read_messages").decision == "ask"
    assert service.approval("owner", "call")["chats"] == [
        {"chat_guid": "bank-a", "display_name": "Bank A"}
    ]
    with pytest.raises(MessagesError, match="messages_approval_scope_changed"):
        service.resolve_approval("read_messages", args, {}, context(session="other"))
    service.set_preferences("other", MessagesPreferences(enabled=True))
    with pytest.raises(MessagesError, match="messages_approval_not_found"):
        service.approval("other", "call")
    approved = service.resolve_approval(
        "read_messages", args, {"mode": "once"}, request
    )
    restored = MessagesService(
        service.store.root, service.database, service.bridge, supported=True
    )
    result = await restored.execute("read_messages", approved, request)
    assert result["messages"][0]["body"] == "A receipt HKD80"
    with pytest.raises(MessagesError, match="messages_read_approval_required"):
        await restored.execute("read_messages", approved, request)
    record = service.store.read("owner")
    assert record["pending"] == {}
    assert "receipt" not in json.dumps(record)


def test_pending_preview_does_not_guess_between_same_call_in_two_sessions(service):
    args = {"chat_guid": "bank-a"}
    service.permission(context(args), "read_messages")
    service.permission(context(args, session="other"), "read_messages")
    with pytest.raises(MessagesError, match="messages_approval_ambiguous"):
        service.approval("owner", "call")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("policy", "decisions"),
    [
        ("allowAllChats", {"bank-b": "alwaysDeny"}),
        ("allowUnconfiguredChats", {"bank-b": "alwaysDeny"}),
    ],
)
async def test_search_without_chat_approval_reads_once_and_preserves_policy(
    service, policy, decisions
):
    service.set_preferences(
        "owner",
        MessagesPreferences(
            enabled=True, read_access_policy=policy, read_decisions=decisions
        ),
    )
    args = {"text": "receipt"}
    request = context(args)
    assert service.permission(request, "search_messages").decision == "allow"
    assert service.database.calls == []
    result = await service.execute("search_messages", args, request)
    assert service.database.calls == [("search_messages", args)]
    assert len(result["messages"]) == (3 if policy == "allowAllChats" else 2)


@pytest.mark.parametrize(
    ("operation", "arguments"),
    [
        ("read_messages", {"chat_guid": "bank-a"}),
        ("read_image", {"id": "image-1"}),
        ("search_messages", {"text": "receipt"}),
        ("send_message", {"recipients": ["Alice"], "text": "Hello"}),
    ],
)
def test_unrestricted_permission_does_not_read_database_or_resolve_contacts(
    service, monkeypatch, operation, arguments
):
    service.set_preferences(
        "owner",
        MessagesPreferences(
            enabled=True, read_access_policy="allowAllChats", send_allow_all_chats=True
        ),
    )

    def unexpected_scope(*_args):
        pytest.fail("Unrestricted permission must not query Messages or Contacts")

    monkeypatch.setattr(service, "_scope", unexpected_scope)
    assert service.permission(context(arguments), operation).decision == "allow"


@pytest.mark.asyncio
async def test_unrestricted_reads_still_honor_explicit_tool_approval(service):
    service.set_preferences(
        "owner",
        MessagesPreferences(
            enabled=True,
            read_access_policy="allowAllChats",
            default_tools_approval_mode="prompt",
        ),
    )
    args = {"text": "receipt"}
    request = context(args)
    assert service.permission(request, "search_messages").decision == "ask"
    assert service.database.calls == []
    with pytest.raises(MessagesError, match="messages_tool_approval_required"):
        await service.execute("search_messages", args, request)
    service.resolve_approval("search_messages", args, {}, request)
    assert (await service.execute("search_messages", args, request))["messages"]
    assert service.database.calls == [("search_messages", args)]


@pytest.mark.asyncio
async def test_search_partial_approval_filters_all_unauthorized_content_and_references(
    service,
):
    preferences = service.preferences("owner")
    preferences.read_decisions["bank-a"] = "alwaysAllow"
    preferences.read_decisions["bank-b"] = "alwaysDeny"
    service.set_preferences("owner", preferences)
    args = {"text": "receipt", "limit": 3}
    request = context(args)
    assert service.permission(request, "search_messages").decision == "ask"
    assert service.approval("owner", "call")["chats"] == [
        {"chat_guid": "bank-c", "display_name": "Bank C"}
    ]
    approved = service.resolve_approval(
        "search_messages", args, {"read_chat_guids": "[]"}, request
    )
    result = await service.execute("search_messages", approved, request)
    assert [message["body"] for message in result["messages"]] == ["A receipt HKD80"]
    assert [chat["chat_guid"] for chat in result["chats"]] == ["bank-a"]
    assert [sender["local_ref"] for sender in result["senders"]] == ["0"]
    assert result["permission_filtered"] is True
    assert result["next_cursor"] == "same-opaque-continuation"
    assert "B withheld personal content" not in json.dumps(result)
    assert "Bank B" not in json.dumps(result)
    assert service.database.calls == [("search_messages", args)]


@pytest.mark.asyncio
async def test_search_selection_survives_resume_without_body_persistence(service):
    args = {"text": "receipt"}
    request = context(args)
    assert service.permission(request, "search_messages").decision == "ask"
    assert service.permission(request, "search_messages").decision == "ask"
    record = json.dumps(service.store.read("owner"))
    assert "withheld personal content" not in record
    assert '"body"' not in record
    resumed = MessagesService(
        service.store.root, service.database, service.bridge, supported=True
    )
    resumed.resolve_approval("search_messages", args, {}, request)
    assert (
        len((await resumed.execute("search_messages", args, request))["messages"]) == 3
    )
    assert service.database.calls == [("search_messages", args)]
    assert service.store.pending("owner", "session", "call") is None


def test_scope_failure_is_not_a_permission_denial(service, monkeypatch):
    from vestry.plugins.messages.macos import MessagesPlatformError

    failure = MessagesPlatformError("messages_bridge_failed", "Native lookup failed")

    def broken(_args):
        raise failure

    monkeypatch.setattr(service.database, "prepare_search", broken)
    with pytest.raises(ToolPermissionPreparationError) as error:
        service.permission(context({"text": "receipt"}), "search_messages")
    assert error.value.error_code == "messages_bridge_failed"
    assert error.value.__cause__ is failure
    assert service.store.pending("owner", "session", "call") is None


@pytest.mark.asyncio
async def test_tool_result_keeps_error_code_but_native_diagnostics_stay_internal(
    service, monkeypatch
):
    import vestry.orchestrator.tools.messages as tools
    from vestry.plugins.messages.macos import MessagesPlatformError

    def broken(_operation, _arguments):
        raise MessagesPlatformError(
            "messages_body_decode_failed", "private native diagnostic"
        )

    monkeypatch.setattr(service.database, "execute", broken)
    monkeypatch.setattr(tools, "get_messages_service", lambda: service)
    monkeypatch.setattr(tools, "get_active_tool_invocation_context", lambda: context())
    tool = next(
        tool
        for tool in tools.make_messages_tools()
        if tool.name == "messages_find_chats"
    )
    outcome = await tool.custom_handler({})
    assert outcome.error_code == "messages_body_decode_failed"
    assert "messages_body_decode_failed" in outcome.summary
    assert "private native diagnostic" not in json.dumps(outcome.public_payload())
    assert "private native diagnostic" in str(outcome.diagnostic_exception.__cause__)


def test_read_subset_cannot_expand_the_presented_scope(service):
    args = {"chat_guid": "bank-a"}
    request = context(args)
    service.permission(request, "read_messages")
    with pytest.raises(MessagesError, match="invalid_messages_approval"):
        service.resolve_approval(
            "read_messages", args, {"read_chat_guids": '["bank-b"]'}, request
        )


@pytest.mark.asyncio
async def test_unknown_new_chat_after_search_approval_stays_filtered(service):
    args = {"text": "receipt"}
    request = context(args)
    service.permission(request, "search_messages")
    service.resolve_approval("search_messages", args, {}, request)
    service.database.chats.append(
        {
            "chat_guid": "new-private-chat",
            "display_name": "New private chat",
            "local_ref": "3",
        }
    )
    service.database.messages.append(
        {
            "chat": "3",
            "sender": "3",
            "date": "2026-11-01T13:00:00Z",
            "body": "Never approved this body",
        }
    )
    result = await service.execute("search_messages", args, request)
    assert len(result["messages"]) == 3
    assert "Never approved" not in json.dumps(result)
    # This message did not exist in the selected page; it must neither enter
    # that page nor change its permission/filter metadata after approval.
    assert not result.get("permission_filtered")
    assert service.database.calls == [("search_messages", args)]


@pytest.mark.asyncio
async def test_saved_denial_is_rechecked_and_allow_all_explicitly_overrides_it(service):
    preferences = service.preferences("owner")
    preferences.read_decisions["bank-a"] = "alwaysDeny"
    service.set_preferences("owner", preferences)
    args = {"chat_guid": "bank-a"}
    assert service.permission(context(args), "read_messages").decision == "deny"
    with pytest.raises(MessagesError, match="messages_read_approval_required"):
        await service.execute("read_messages", args, context(args))
    preferences.read_access_policy = "allowAllChats"
    service.set_preferences("owner", preferences)
    assert service.permission(context(args), "read_messages").decision == "allow"
    assert (await service.execute("read_messages", args, context(args)))["messages"]


@pytest.mark.asyncio
async def test_image_access_uses_attachment_chat_permission_not_arbitrary_paths(
    service,
):
    args = {"id": "image-1"}
    request = context(args)
    assert service.permission(request, "read_image").decision == "ask"
    with pytest.raises(MessagesError, match="messages_read_approval_required"):
        await service.execute("read_image", args, request)
    assert service.bridge.images == []
    service.permission(request, "read_image")
    service.resolve_approval("read_image", args, {}, request)
    result = await service.execute("read_image", args, request)
    assert result["mime_type"] == "image/png"
    assert len(service.bridge.images) == 1


@pytest.mark.asyncio
async def test_send_uses_final_user_edited_content_recipients_and_attachments(service):
    args = {"recipients": ["+85211111111"], "text": "Initial text"}
    request = context(args)
    assert service.permission(request, "send_message").decision == "ask"
    approved = service.resolve_approval(
        "send_message",
        args,
        {
            "text": "Approved final text",
            "recipients": '["+85222222222"]',
            "attachments": '["/private/test/approved.pdf"]',
        },
        request,
    )
    assert approved == {
        "recipients": ["+85222222222"],
        "text": "Approved final text",
        "attachments": ["/private/test/approved.pdf"],
    }
    result = await service.execute("send_message", approved, request)
    assert service.bridge.sends == [approved]
    assert result["status"] == "submitted" and result["user_edited"] is True
    assert service.bridge.contacts == []
    with pytest.raises(MessagesError, match="messages_send_approval_required"):
        await service.execute("send_message", approved, request)
    assert len(service.bridge.sends) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answers", "removed_key"),
    [({"attachments": "[]"}, "attachments"), ({"text": ""}, "text")],
)
async def test_send_form_can_remove_optional_content_without_invalid_empty_keys(
    service, answers, removed_key
):
    args = {
        "chat_guid": "bank-a",
        "text": "Keep unless removed",
        "attachments": ["/private/test/approved.pdf"],
    }
    request = context(args)
    service.permission(request, "send_message")
    approved = service.resolve_approval("send_message", args, answers, request)
    assert removed_key not in approved
    result = await service.execute("send_message", approved, request)
    assert result["status"] == "submitted" and result["user_edited"]
    assert service.bridge.sends == [approved]


@pytest.fixture
def dual_service_sender(tmp_path):
    path = tmp_path / "dual-service.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE chat (guid TEXT,display_name TEXT,service_name TEXT);
            CREATE TABLE handle (id TEXT,service TEXT);
            CREATE TABLE chat_handle_join (chat_id INTEGER,handle_id INTEGER);
            CREATE TABLE chat_message_join
                (chat_id INTEGER,message_id INTEGER,message_date INTEGER);
            CREATE TABLE message
                (text TEXT,date INTEGER,is_from_me INTEGER,is_read INTEGER,
                 is_finished INTEGER,is_system_message INTEGER,item_type INTEGER,
                 associated_message_type INTEGER,handle_id INTEGER);
            INSERT INTO chat VALUES
                ('SMS;-;+85211111111','Alice SMS','SMS'),
                ('iMessage;-;+85211111111','Alice iMessage','iMessage');
            INSERT INTO handle VALUES
                ('+85211111111','SMS'),('+85211111111','iMessage');
            INSERT INTO chat_handle_join VALUES (1,1),(2,2);
            INSERT INTO message VALUES
                ('SMS most recent',200000000000,0,1,1,0,0,0,1),
                ('iMessage older',100000000000,0,1,1,0,0,0,2);
            INSERT INTO chat_message_join VALUES
                (1,1,200000000000),(2,2,100000000000);
        """)

    class AlternateRouteBridge(Bridge):
        def send(self, arguments):
            self.sends.append(dict(arguments))
            # Native enumeration can prefer a different service from the
            # database's most recent existing conversation. The service must
            # pass a stable GUID so the adapter does not choose independently.
            guid = arguments.get("chat_guid", "iMessage;-;+85211111111")
            return {"status": "submitted", "chat_guid": guid}

    bridge = AlternateRouteBridge()
    result = MessagesService(
        tmp_path / "settings", MessagesDatabase(path), bridge, supported=True
    )
    result.set_preferences("owner", MessagesPreferences(enabled=True))
    return result


@pytest.mark.asyncio
async def test_permanently_allowed_recipient_chat_is_the_physical_send_target(
    dual_service_sender,
):
    service = dual_service_sender
    guid = "SMS;-;+85211111111"
    preferences = service.preferences("owner")
    preferences.send_approved_chats = [guid]
    service.set_preferences("owner", preferences)
    args = {"recipients": ["+85211111111"], "text": "Approved for SMS"}
    request = context(args)
    assert service.permission(request, "send_message").decision == "allow"
    result = await service.execute("send_message", args, request)
    assert result["chat_guid"] == guid
    assert service.bridge.sends == [{"chat_guid": guid, "text": args["text"]}]


@pytest.mark.asyncio
async def test_user_edited_recipient_binds_the_approved_existing_service_chat(
    dual_service_sender,
):
    service = dual_service_sender
    args = {"recipients": ["+85222222222"], "text": "Initial draft"}
    request = context(args)
    assert service.permission(request, "send_message").decision == "ask"
    approved = service.resolve_approval(
        "send_message",
        args,
        {"recipients": '["+85211111111"]', "text": "Final SMS draft"},
        request,
    )
    assert approved == {
        "recipients": ["+85211111111"],
        "text": "Final SMS draft",
    }
    grant = service.store.pending("owner", "session", "call")
    assert grant["dispatch_chat_guid"] == "SMS;-;+85211111111"
    result = await service.execute("send_message", approved, request)
    assert result["chat_guid"] == "SMS;-;+85211111111" and result["user_edited"]
    assert service.bridge.sends == [
        {"chat_guid": "SMS;-;+85211111111", "text": "Final SMS draft"}
    ]


def test_send_form_cannot_remove_all_content_or_all_recipients(service):
    args = {"recipients": ["+85211111111"], "text": "Initial text"}
    request = context(args)
    service.permission(request, "send_message")
    with pytest.raises(MessagesError, match="provide text, attachments, or both"):
        service.resolve_approval(
            "send_message", args, {"text": "", "attachments": "[]"}, request
        )
    with pytest.raises(MessagesError, match="at least 1 item"):
        service.resolve_approval("send_message", args, {"recipients": "[]"}, request)
    assert service.bridge.sends == []


@pytest.mark.asyncio
async def test_remembered_send_uses_real_chat_guid_and_writes_mode_still_prompts(
    service,
):
    args = {"chat_guid": "bank-a", "text": "Approved"}
    request = context(args)
    service.permission(request, "send_message")
    service.resolve_approval("send_message", args, {"mode": "alwaysAllow"}, request)
    await service.execute("send_message", args, request)
    assert "bank-a" in service.preferences("owner").send_approved_chats
    next_args = {"chat_guid": "bank-a", "text": "Next message"}
    assert (
        service.permission(context(next_args, call="next"), "send_message").decision
        == "allow"
    )
    preferences = service.preferences("owner")
    preferences.default_tools_approval_mode = "writes"
    service.set_preferences("owner", preferences)
    assert (
        service.permission(context(next_args, call="next"), "send_message").decision
        == "ask"
    )


@pytest.mark.asyncio
async def test_metadata_prompt_accepts_empty_scope_and_no_body_read(service):
    preferences = service.preferences("owner")
    preferences.default_tools_approval_mode = "prompt"
    service.set_preferences("owner", preferences)
    args = {"limit": 2}
    request = context(args)
    assert service.permission(request, "find_chats").decision == "ask"
    assert service.approval("owner", "call")["chats"] == []
    service.resolve_approval("find_chats", args, {}, request)
    assert (await service.execute("find_chats", args, request))["chats"]
    assert all(call[0] == "find_chats" for call in service.database.calls)


@pytest.mark.asyncio
async def test_external_write_journal_id_does_not_change_the_approved_provider_call(
    service,
):
    args = {"chat_guid": "bank-a", "text": "Approved"}
    request = context(args)
    service.permission(request, "send_message")
    service.resolve_approval("send_message", args, {}, request)
    handler_context = SimpleNamespace(
        actor_id="owner",
        user_id="owner",
        session_id="session",
        canonical_call_id="intent-journal-call",
        provider_call_id="call",
    )
    result = await service.execute("send_message", args, handler_context)
    assert result["status"] == "submitted"
    assert len(service.bridge.sends) == 1


@pytest.mark.asyncio
async def test_remember_new_chat_only_after_native_send_returns_stable_guid(service):
    args = {"recipients": ["+85222222222"], "text": "Approved"}
    request = context(args)
    service.permission(request, "send_message")
    service.resolve_approval("send_message", args, {"mode": "alwaysAllow"}, request)
    assert service.preferences("owner").send_approved_chats == []
    await service.execute("send_message", args, request)
    assert service.preferences("owner").send_approved_chats == ["created-chat"]


def test_disabled_per_tool_and_forged_approval_fields_are_rejected(service):
    preferences = service.preferences("owner")
    preferences.tools["read_messages"] = ToolPreference(enabled=False)
    service.set_preferences("owner", preferences)
    assert (
        service.permission(context({"chat_guid": "bank-a"}), "read_messages").decision
        == "deny"
    )
    service.set_preferences("owner", MessagesPreferences(enabled=True))
    args = {"chat_guid": "bank-a"}
    request = context(args)
    service.permission(request, "read_messages")
    with pytest.raises(MessagesError, match="invalid_messages_approval"):
        service.resolve_approval(
            "read_messages", args, {"text": "Cannot author read args"}, request
        )
    with pytest.raises(MessagesError, match="messages_approval_scope_changed"):
        service.resolve_approval("read_messages", {"chat_guid": "bank-b"}, {}, request)


@pytest.mark.asyncio
async def test_discard_denied_scope_never_grants_or_deletes_other_identities(service):
    args = {"chat_guid": "bank-a"}
    request = context(args)
    service.set_preferences("other", MessagesPreferences(enabled=True))
    for scoped_request in (
        request,
        context(args, actor="other"),
        context(args, session="other-session"),
        context(args, call="other-call"),
    ):
        service.permission(scoped_request, "read_messages")
    handler_identity = SimpleNamespace(
        actor_id="owner",
        session_id="session",
        provider_call_id="call",
        canonical_call_id="different-intent-id",
    )
    service.discard_approval("read_messages", args, handler_identity)
    assert service.store.pending("owner", "session", "call") is None
    assert service.store.pending("other", "session", "call") is not None
    assert service.store.pending("owner", "other-session", "call") is not None
    assert service.store.pending("owner", "session", "other-call") is not None
    assert service.preferences("owner").read_decisions == {}
    with pytest.raises(MessagesError, match="messages_read_approval_required"):
        await service.execute("read_messages", args, request)


def test_discard_does_not_remove_scope_for_another_operation_or_arguments(service):
    args = {"chat_guid": "bank-a"}
    request = context(args)
    service.permission(request, "read_messages")
    service.discard_approval("send_message", args, request)
    assert service.store.pending("owner", "session", "call") is not None
    service.discard_approval("read_messages", {"chat_guid": "bank-b"}, request)
    assert service.store.pending("owner", "session", "call") is not None
    service.discard_approval("read_messages", args, request)
    service.discard_approval("read_messages", args, request)
    assert service.store.pending("owner", "session", "call") is None


@pytest.mark.asyncio
async def test_authenticated_settings_and_scope_api_are_actor_bound(
    service, monkeypatch
):
    from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
    from vestry.presentation.routers import messages

    actor = "00000000-0000-0000-0000-000000000001"
    service.set_preferences(actor, MessagesPreferences(enabled=True))
    service.permission(context({"chat_guid": "bank-a"}, actor=actor), "read_messages")
    app = FastAPI()
    app.include_router(messages.router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID(actor),
        username="test",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    monkeypatch.setattr(messages, "get_messages_service", lambda: service)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/plugins/messages")
        assert response.json()["status"] == "ready"
        response = await client.get("/plugins/messages/approvals/call")
        assert response.json()["chats"] == [
            {"chat_guid": "bank-a", "display_name": "Bank A"}
        ]
        assert "body" not in json.dumps(response.json())
        response = await client.get("/plugins/messages/settings")
        assert len(response.json()["tools"]) == 6
        response = await client.put(
            "/plugins/messages/settings",
            json={"enabled": True, "tools": {"unknown": {"enabled": True}}},
        )
        assert response.status_code == 422
        response = await client.get("/plugins/messages/chats", params={"query": "Bank"})
        assert response.status_code == 200
        assert all(
            set(item) == {"chat_guid", "display_name"}
            for item in response.json()["chats"]
        )
        response = await client.get("/plugins/messages/permissions")
        assert response.json() == {"contacts": "granted", "full_disk_access": True}
        response = await client.post("/plugins/messages/permissions/contacts")
        assert response.json() == {"status": "granted"}
