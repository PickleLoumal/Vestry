"""Messages-shaped SQLite fixtures exercise actual database queries, not mocks."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from vestry.plugins.messages.database import MessagesDatabase, MessagesDatabaseError


def ns(value: str) -> int:
    epoch = datetime(2001, 1, 1, tzinfo=UTC)
    delta = datetime.fromisoformat(value.replace("Z", "+00:00")) - epoch
    return (
        delta.days * 86400 + delta.seconds
    ) * 1_000_000_000 + delta.microseconds * 1000


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "chat.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE chat (guid TEXT,display_name TEXT,service_name TEXT);
            CREATE TABLE handle (id TEXT,service TEXT,uncanonicalized_id TEXT);
            CREATE TABLE chat_handle_join (chat_id INTEGER,handle_id INTEGER);
            CREATE TABLE chat_message_join (chat_id INTEGER,message_id
                INTEGER,message_date INTEGER);
            CREATE TABLE message (guid TEXT,text TEXT,attributedBody BLOB,date INTEGER,
            is_from_me INTEGER,handle_id INTEGER,is_read
                INTEGER,is_finished INTEGER,
            is_system_message INTEGER,item_type
                INTEGER,associated_message_type INTEGER);
            CREATE TABLE attachment (guid TEXT,filename
                TEXT,transfer_name TEXT,mime_type TEXT,
                total_bytes INTEGER,hide_attachment INTEGER);
            CREATE TABLE message_attachment_join (message_id
                INTEGER,attachment_id INTEGER);
            INSERT INTO chat VALUES ('SMS;-;bank','Bank','SMS'),
                ('iMessage;-;+852111',NULL,'iMessage'),
                ('iMessage;+;family','Family','iMessage');
            INSERT INTO handle VALUES
                ('#BANK','SMS',NULL),('+852111','iMessage','852111'),
                ('bob@example.com','iMessage',NULL);
            INSERT INTO chat_handle_join VALUES (1,1),(2,2),(3,2),(3,3);
            INSERT INTO attachment VALUES
                ('image-guid','~/Library/Messages/Attachments/file.png',
                'receipt.png','image/png',321,0),
                ('hidden-guid','/private/hidden.png','hidden.png','image/png',4,1);
        """)

    def decoder(value):
        return value.decode("utf-8")

    def contacts(query):
        return (
            [{"handle": "+852111", "name": "Alice"}]
            if query.casefold() in {"alice", "+852111"}
            else []
        )

    return path, MessagesDatabase(
        path, body_decoder=decoder, contact_resolver=contacts, timezone="Asia/Hong_Kong"
    )


def add(
    path,
    chat,
    body,
    date,
    *,
    sent=0,
    read=0,
    finished=1,
    system=0,
    item=0,
    associated=0,
    blob=None,
    message_date=None,
    handle=None,
):
    with sqlite3.connect(path) as db:
        cursor = db.execute(
            "INSERT INTO message VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                f"message-{chat}-{date}-{body}",
                body,
                blob,
                ns(date),
                sent,
                handle or chat,
                read,
                finished,
                system,
                item,
                associated,
            ),
        )
        message_id = cursor.lastrowid
        db.execute(
            "INSERT INTO chat_message_join VALUES (?,?,?)",
            (chat, message_id, ns(message_date) if message_date else 0),
        )
        return message_id


def test_connection_probe_and_reads_never_modify_database(database):
    path, reader = database
    add(path, 1, "HKD80 at merchant", "2026-11-01T12:21:14Z")
    before = hashlib.sha256(path.read_bytes()).digest()
    assert reader.probe() == {"available": True}
    result = reader.execute("read_messages", {"chat_guid": "SMS;-;bank"})
    assert result["messages"][0]["body"] == "HKD80 at merchant"
    assert hashlib.sha256(path.read_bytes()).digest() == before
    with pytest.raises(MessagesDatabaseError, match="unavailable"):
        MessagesDatabase(path.parent / "missing.db").probe()


@pytest.mark.parametrize("operation", ["find_chats", "search_messages"])
def test_contact_names_are_resolved_once_per_query_and_refresh_on_next_read(
    database, operation
):
    path, reader = database
    add(path, 2, "receipt", "2026-11-01T12:21:14Z")
    calls = []
    name = "Alice"

    def contacts(query):
        calls.append(query)
        return [{"handle": "+852111", "name": name}]

    reader.contact_resolver = contacts
    args = {"text": "receipt"} if operation == "search_messages" else {}
    first = reader.execute(operation, args)
    assert first["chats"][0]["display_name"] == "Alice"
    assert calls == ["+852111"]
    name = "Updated name"
    second = reader.execute(operation, args)
    assert second["chats"][0]["display_name"] == name
    assert calls == ["+852111", "+852111"]


def test_unread_excludes_sent_finished_system_and_nonmessage_items(database):
    path, reader = database
    add(path, 1, "unread", "2026-11-01T01:00:00Z")
    for index, fields in enumerate(
        ({"sent": 1}, {"read": 1}, {"finished": 0}, {"system": 1}, {"item": 1})
    ):
        add(path, 1, "not unread", f"2026-11-01T02:00:0{index}Z", **fields)
    for kind in (1000, 2000, 2007, 3000, 3007, 4000):
        add(path, 1, "reaction", "2026-11-01T03:00:00Z", associated=kind)
    chats = reader.execute("find_chats", {"unread_only": True})
    assert chats["chats"][0]["unread_count"] == 1
    messages = reader.execute(
        "read_messages", {"chat_guid": "SMS;-;bank", "unread_only": True}
    )
    assert [message["body"] for message in messages["messages"]] == ["unread"]


def test_contacts_exact_participants_and_page_local_references(database):
    path, reader = database
    add(path, 2, "hello", "2026-11-01T01:00:00Z", handle=2)
    add(path, 3, "family", "2026-11-01T02:00:00Z", handle=3)
    found = reader.execute("find_chats", {"participants": ["Alice"]})
    assert {chat["chat_guid"] for chat in found["chats"]} == {
        "iMessage;-;+852111",
        "iMessage;+;family",
    }
    exact = reader.execute(
        "find_chats", {"participants": ["Alice"], "exact_participants": True}
    )
    assert exact["chats"][0]["display_name"] == "Alice"
    assert exact["chats"][0]["participants"] == ["0"]
    assert exact["participants"] == [
        {"handle": "+852111", "local_ref": "0", "name": "Alice", "service": "iMessage"}
    ]
    assert (
        reader.execute(
            "find_chats", {"participants": ["852111"], "exact_participants": True}
        )["chats"][0]["chat_guid"]
        == "iMessage;-;+852111"
    )
    assert reader.execute("find_chats", {"participants": ["Nobody"]})["chats"] == []
    from pydantic import ValidationError

    from vestry.plugins.messages.contracts import normalize_arguments

    with pytest.raises(ValidationError, match="requires"):
        normalize_arguments("find_chats", {"exact_participants": True})
    assert (
        reader.execute(
            "find_chats", {"participants": ["+852 111"], "exact_participants": True}
        )["chats"][0]["chat_guid"]
        == "iMessage;-;+852111"
    )


def test_read_pages_handle_date_ties_join_dates_and_freeze_new_rows(database):
    path, reader = database
    add(path, 1, "old", "2026-10-30T00:00:00Z")
    add(path, 1, "tie one", "2026-11-01T00:00:00Z")
    add(path, 1, "tie two", "2026-11-01T00:00:00Z")
    args = {"chat_guid": "SMS;-;bank", "limit": 1}
    page = reader.execute("read_messages", args)
    assert page["messages"][0]["body"] == "tie two"
    add(path, 1, "new backdated", "2026-10-31T00:00:00Z")
    second = reader.execute("read_messages", {**args, "cursor": page["next_cursor"]})
    assert second["messages"][0]["body"] == "tie one"
    third = reader.execute("read_messages", {**args, "cursor": second["next_cursor"]})
    assert [message["body"] for message in third["messages"]] == ["old"]
    assert "next_cursor" not in third
    for changes in (
        {"chat_guid": "iMessage;-;+852111"},
        {"unread_only": True},
        {"from": "2026-10-01T00:00:00Z"},
    ):
        with pytest.raises(MessagesDatabaseError, match="Cursor"):
            reader.execute(
                "read_messages", {**args, **changes, "cursor": page["next_cursor"]}
            )
    add(
        path,
        1,
        "join date",
        "2026-10-01T00:00:00Z",
        message_date="2026-11-02T00:00:00Z",
    )
    newest = reader.execute("read_messages", args)["messages"][0]
    assert newest["body"] == "join date"
    assert newest["date"] == "2026-10-01T00:00:00Z"


def test_literal_unicode_search_decodes_body_and_preserves_empty_text(database):
    path, reader = database
    add(path, 1, None, "2026-11-01T00:00:00Z", blob="Straße BANK_100%".encode())
    add(
        path,
        2,
        "",
        "2026-11-01T01:00:00Z",
        blob=b"must not override empty text",
        sent=1,
    )
    add(path, 1, "other BANKx100abc", "2026-11-01T02:00:00Z")
    result = reader.execute("search_messages", {"text": "STRASSE"})
    assert result["messages"][0]["body"] == "Straße BANK_100%"
    assert (
        len(reader.execute("search_messages", {"text": "BANK_100%"})["messages"]) == 1
    )
    assert reader.execute("search_messages", {"text": "override"})["messages"] == []
    mine = reader.execute("read_messages", {"chat_guid": "iMessage;-;+852111"})[
        "messages"
    ][0]
    assert mine["sender"] == "me" and mine["body"] == ""


def test_modern_bodies_use_native_batches_for_read_and_scoped_search(database):
    path, _reader = database
    batches = []

    def batch_decoder(values):
        batches.append(len(values))
        return [value.decode("utf-8") for value in values]

    def forbidden_single(_value):
        raise AssertionError("Modern bodies must use the batched native decoder")

    reader = MessagesDatabase(
        path, body_decoder=forbidden_single, body_batch_decoder=batch_decoder
    )
    for index in range(70):
        body = f"match {index}" if index in {1, 2, 68} else f"noise {index}"
        add(path, 1, None, "2026-11-01T00:00:00Z", blob=body.encode())
    first = reader.execute("search_messages", {"text": "MATCH", "limit": 1})
    assert first["messages"][0]["body"] == "match 68"
    assert batches == [64, 6]
    second = reader.execute(
        "search_messages",
        {"text": "MATCH", "limit": 1, "cursor": first["next_cursor"]},
    )
    assert second["messages"][0]["body"] == "match 2"
    batches.clear()
    output = reader.execute("read_messages", {"chat_guid": "SMS;-;bank", "limit": 3})
    assert [item["body"] for item in output["messages"]] == [
        "noise 69",
        "match 68",
        "noise 67",
    ]
    assert batches == [4]
    for operation, arguments in (
        ("read_messages", {"chat_guid": "SMS;-;bank"}),
        ("search_messages", {"text": "noise"}),
    ):
        default_page = reader.execute(operation, arguments)
        explicit_page = reader.execute(operation, {**arguments, "limit": 50})
        assert len(default_page["messages"]) == 50
        assert default_page == explicit_page


def test_prepared_search_matches_once_and_decodes_only_selected_page(database):
    path, reader = database
    batches = []

    def decode_batch(values):
        batches.append(len(values))
        return [value.decode() for value in values]

    reader.body_batch_decoder = decode_batch
    for index in range(70):
        text = f"receipt {index}" if index in {1, 2, 68} else f"noise {index}"
        add(path, 2, None, "2026-11-01T00:00:00Z", blob=text.encode(), handle=2)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE message SET guid='stable-message-' || ROWID")
        db.execute("INSERT INTO message_attachment_join VALUES (69,1)")
    args = {"text": "receipt", "participants": ["Alice"], "limit": 1}
    with (
        patch.object(
            reader, "_select_messages", wraps=reader._select_messages
        ) as match,
        patch.object(reader, "_attachments", wraps=reader._attachments) as attachments,
    ):
        snapshot = reader.prepare_search(args)
        assert match.call_count == 1
        assert attachments.call_count == 0
        assert batches == [64, 6]
        assert snapshot["chats"] == [
            {"chat_guid": "iMessage;-;+852111", "display_name": "Alice"}
        ]
        assert snapshot["message_keys"] == [
            [69, 2, "stable-message-69", "iMessage;-;+852111"]
        ]
        encoded = json.dumps(snapshot)
        for private_field in ("body", "text", "attributed", "attachments", "receipt"):
            assert private_field not in encoded

        # The durable approval state is JSON; no live rows or decoded content
        # survive the boundary. Projection must not resolve the search again.
        with patch.object(reader, "_participant_filters", side_effect=AssertionError):
            result = reader.execute_prepared_search(json.loads(encoded))
        assert match.call_count == 1
        assert attachments.call_count == 1
        assert batches == [64, 6, 1]
        assert result["messages"][0]["body"] == "receipt 68"
        assert result["messages"][0]["attachments"][0]["id"] == "image-guid"
        assert result["next_cursor"] == snapshot["next_cursor"]


def test_prepared_search_freezes_page_membership_and_continuation(database):
    path, reader = database
    add(path, 1, "receipt old", "2026-10-30T00:00:00Z")
    add(path, 1, "receipt tie one", "2026-11-01T00:00:00Z")
    add(path, 2, "receipt tie two", "2026-11-01T00:00:00Z", handle=2)
    args = {"text": "receipt", "limit": 2}
    expected = reader.execute("search_messages", args)
    snapshot = reader.prepare_search(args)
    add(path, 1, "receipt new", "2026-11-02T00:00:00Z")
    add(path, 1, "receipt new backdated", "2026-10-29T00:00:00Z")
    first = reader.execute_prepared_search(snapshot)
    assert first == expected
    next_args = {**args, "cursor": first["next_cursor"]}
    second_snapshot = reader.prepare_search(next_args)
    second = reader.execute_prepared_search(second_snapshot)
    assert second == reader.execute("search_messages", next_args)
    assert [message["body"] for message in second["messages"]] == ["receipt old"]
    assert "next_cursor" not in second


def test_prepared_search_omits_deleted_rows_without_refilling_page(database):
    path, reader = database
    add(path, 1, "receipt beyond page", "2026-10-30T00:00:00Z")
    deleted = add(path, 1, "receipt deleted", "2026-10-31T00:00:00Z")
    add(path, 1, "receipt retained", "2026-11-01T00:00:00Z")
    snapshot = reader.prepare_search({"text": "receipt", "limit": 2})
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM message WHERE ROWID=?", (deleted,))
    result = reader.execute_prepared_search(snapshot)
    assert [message["body"] for message in result["messages"]] == ["receipt retained"]
    assert result["next_cursor"] == snapshot["next_cursor"]


@pytest.mark.parametrize("changed_identity", ["message", "chat", "chat_message_join"])
def test_prepared_search_binds_message_and_chat_identity(database, changed_identity):
    path, reader = database
    message_id = add(path, 1, "receipt approved", "2026-11-01T00:00:00Z")
    snapshot = reader.prepare_search({"text": "receipt"})
    with sqlite3.connect(path) as db:
        if changed_identity == "message":
            db.execute(
                "UPDATE message SET guid='replacement' WHERE ROWID=?", (message_id,)
            )
        elif changed_identity == "chat":
            db.execute("UPDATE chat SET guid='replacement-chat' WHERE ROWID=1")
        else:
            db.execute(
                "DELETE FROM chat_message_join WHERE message_id=?", (message_id,)
            )
    assert reader.execute_prepared_search(snapshot) == {
        "chats": [],
        "messages": [],
        "senders": [],
    }


def test_prepared_search_keeps_shared_message_chat_links_in_page_order(database):
    path, reader = database
    message_id = add(path, 1, "shared", "2026-11-01T00:00:00Z")
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO chat_message_join VALUES (?,?,0)", (2, message_id))
    args = {"text": "shared", "limit": 1}
    snapshot = reader.prepare_search(args)
    first = reader.execute_prepared_search(snapshot)
    assert first == reader.execute("search_messages", args)
    next_args = {**args, "cursor": snapshot["next_cursor"]}
    second = reader.execute_prepared_search(reader.prepare_search(next_args))
    assert second == reader.execute("search_messages", next_args)
    assert first["chats"][0]["chat_guid"] != second["chats"][0]["chat_guid"]


def test_contacts_permission_is_required_for_names_but_not_raw_handle_metadata(
    database,
):
    path, _reader = database
    add(path, 1, "bank", "2026-11-01T00:00:00Z")
    add(path, 2, "person", "2026-11-01T01:00:00Z", handle=2)

    def denied(_query):
        raise MessagesDatabaseError(
            "messages_contacts_permission_required", "Contacts permission required"
        )

    reader = MessagesDatabase(path, contact_resolver=denied)
    assert reader.execute("find_chats", {"participants": ["#BANK"]})["chats"]
    assert reader.execute("find_chats", {"participants": ["#MISSING"]})["chats"] == []
    messages = reader.execute("read_messages", {"chat_guid": "iMessage;-;+852111"})
    assert messages["chats"][0]["display_name"] == "+852111"
    with pytest.raises(MessagesDatabaseError, match="Contacts"):
        reader.execute("find_chats", {"participants": ["Alice"]})


def test_search_pagination_distinguishes_shared_message_chat_links(database):
    path, reader = database
    message_id = add(path, 1, "shared", "2026-11-01T00:00:00Z")
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO chat_message_join VALUES (?,?,0)", (2, message_id))
    first = reader.execute("search_messages", {"text": "shared", "limit": 1})
    second = reader.execute(
        "search_messages",
        {"text": "shared", "limit": 1, "cursor": first["next_cursor"]},
    )
    assert first["chats"][0]["chat_guid"] != second["chats"][0]["chat_guid"]
    assert "next_cursor" not in second
    with pytest.raises(MessagesDatabaseError):
        reader.execute(
            "read_messages", {"chat_guid": "SMS;-;bank", "cursor": first["next_cursor"]}
        )


def test_attachments_are_metadata_until_explicit_native_read(database):
    path, reader = database
    message_id = add(path, 1, "receipt", "2026-11-01T00:00:00Z")
    with sqlite3.connect(path) as db:
        db.executemany(
            "INSERT INTO message_attachment_join VALUES (?,?)",
            [(message_id, 1), (message_id, 2)],
        )
    output = reader.execute("read_messages", {"chat_guid": "SMS;-;bank"})
    assert output["messages"][0]["attachments"] == [
        {
            "id": "image-guid",
            "filename": "receipt.png",
            "mime_type": "image/png",
            "size_bytes": 321,
        }
    ]
    assert "/Library" not in str(output)
    attachment = reader.attachment("image-guid")
    assert attachment["path"].endswith("/Library/Messages/Attachments/file.png")
    assert attachment["chat_guid"] == "SMS;-;bank"
    with pytest.raises(MessagesDatabaseError):
        reader.attachment("hidden-guid")


def test_activity_half_open_dates_local_days_and_zero_buckets(database):
    path, reader = database
    add(path, 1, "before", "2026-10-30T15:59:59Z")
    add(path, 1, "start", "2026-10-30T16:00:00Z")
    add(path, 1, "same day", "2026-10-31T15:59:59Z", sent=1)
    add(path, 3, "next day", "2026-10-31T16:00:00Z", handle=3)
    add(path, 1, "end", "2026-11-02T16:00:00Z")
    result = reader.execute(
        "count_message_activity",
        {
            "from": "2026-10-31T00:00:00+08:00",
            "to": "2026-11-03T00:00:00+08:00",
            "interval": "day",
        },
    )
    assert result["overall_activity"] == {
        "total": 3,
        "sent": 1,
        "received": 2,
        "counts_by_bucket": {
            "total": [2, 1, 0],
            "sent": [1, 0, 0],
            "received": [1, 1, 0],
        },
    }
    assert result["matching_chat_count"] == 2
    assert result["buckets"][0] == {
        "from": "2026-10-30T16:00:00Z",
        "to": "2026-10-31T16:00:00Z",
    }


@pytest.mark.parametrize(
    ("interval", "count", "first_end"),
    [
        ("week", 2, "2026-11-01T16:00:00Z"),
        ("month", 2, "2026-10-31T16:00:00Z"),
        ("year", 1, "2026-11-04T16:00:00Z"),
        ("total", 1, "2026-11-04T16:00:00Z"),
    ],
)
def test_calendar_periods_use_monday_and_clip_to_requested_range(
    database, interval, count, first_end
):
    _path, reader = database
    result = reader.execute(
        "count_message_activity",
        {
            "from": "2026-10-30T04:00:00+08:00",
            "to": "2026-11-05T00:00:00+08:00",
            "interval": interval,
        },
    )
    assert len(result["buckets"]) == count
    assert result["buckets"][0]["to"] == first_end
    assert result["overall_activity"]["counts_by_bucket"]["total"] == [0] * count


def test_activity_rank_cursor_freezes_range_highwater_and_chat_type(
    database, monkeypatch
):
    path, reader = database
    add(path, 1, "one", "2026-10-31T00:00:00Z")
    add(path, 2, "two", "2026-10-31T00:00:00Z", handle=2)
    add(path, 3, "group", "2026-10-31T00:00:00Z", handle=3)
    monkeypatch.setattr(
        "vestry.plugins.messages.database._now_ns", lambda: ns("2026-11-01T00:00:00Z")
    )
    args = {"breakdown": "chat", "chat_limit": 1, "chat_type": "direct"}
    first = reader.execute("count_message_activity", args)
    assert (
        first["matching_chat_count"] == 2
        and first["chats"][0]["chat_guid"] == "iMessage;-;+852111"
    )
    add(path, 1, "new", "2026-10-31T01:00:00Z")
    monkeypatch.setattr(
        "vestry.plugins.messages.database._now_ns", lambda: ns("2026-12-01T00:00:00Z")
    )
    second = reader.execute(
        "count_message_activity", {**args, "cursor": first["next_cursor"]}
    )
    assert second["range"] == first["range"]
    assert second["chats"][0]["total"] == 1
    assert second["participants"][0]["local_ref"] == "0"
    with pytest.raises(MessagesDatabaseError):
        reader.execute(
            "count_message_activity",
            {**args, "rank_by": "received", "cursor": first["next_cursor"]},
        )


def test_empty_default_range_and_unknown_chats_are_explicit(database, monkeypatch):
    _path, reader = database
    monkeypatch.setattr(
        "vestry.plugins.messages.database._now_ns", lambda: ns("2026-11-01T00:00:00Z")
    )
    result = reader.execute("count_message_activity", {})
    assert result["range"] == {
        "from": "2026-11-01T00:00:00Z",
        "to": "2026-11-01T00:00:00Z",
    }
    assert result["buckets"] == [] and result["overall_activity"]["total"] == 0
    with pytest.raises(MessagesDatabaseError):
        reader.execute("read_messages", {"chat_guid": "missing"})
    with pytest.raises(MessagesDatabaseError):
        reader.execute("count_message_activity", {"chat_guids": ["missing"]})
    assert reader.chat_details(["SMS;-;bank"]) == [
        {"chat_guid": "SMS;-;bank", "display_name": "Bank"}
    ]


def test_daily_calendar_buckets_follow_dst_in_configured_timezone(database):
    path, _reader = database
    reader = MessagesDatabase(path, timezone="America/New_York")
    output = reader.execute(
        "count_message_activity",
        {
            "from": "2026-03-07T00:00:00-05:00",
            "to": "2026-03-10T00:00:00-04:00",
            "interval": "day",
        },
    )
    lengths = [
        (
            datetime.fromisoformat(bucket["to"])
            - datetime.fromisoformat(bucket["from"])
        ).total_seconds()
        / 3600
        for bucket in output["buckets"]
    ]
    assert lengths == [24, 23, 24]


def test_wire_dates_accept_iso_without_loosening_other_fields():
    from pydantic import ValidationError

    from vestry.plugins.messages.contracts import normalize_arguments

    for operation, args in [
        ("find_chats", {}),
        ("read_messages", {"chat_guid": "bank"}),
        ("search_messages", {"text": "ok"}),
        ("count_message_activity", {}),
    ]:
        result = normalize_arguments(
            operation, {**args, "from": "2026-09-01T00:00:00Z"}
        )
        assert result["from"] == "2026-09-01T00:00:00Z"
        assert (
            normalize_arguments(
                operation, {**args, "from": "2026-11-02T00:00:00+08:00"}
            )["from"]
            == "2026-11-02T00:00:00+08:00"
        )
        for invalid in [None, "2026-09-01T00:00:00", 123]:
            with pytest.raises(ValidationError):
                normalize_arguments(operation, {**args, "from": invalid})
    with pytest.raises(ValidationError):
        normalize_arguments("find_chats", {"limit": "5"})


@pytest.mark.parametrize(
    "operation,arguments",
    [
        ("find_chats", {}),
        ("read_messages", {"chat_guid": "iMessage;-;+852111"}),
        ("search_messages", {"text": "receipt"}),
        ("count_message_activity", {"breakdown": "chat"}),
    ],
)
def test_contact_name_failure_preserves_message_results(
    database, operation, arguments, caplog
):
    from vestry.plugins.messages.macos import MessagesPlatformError

    path, reader = database
    add(path, 2, "receipt", "2026-11-01T12:00:00Z", handle=2)

    def broken(_query):
        raise MessagesPlatformError("messages_bridge_failed", "Native Contacts failed")

    reader.contact_resolver = broken
    result = reader.execute(operation, arguments)
    assert result["chats"][0]["display_name"] == "+852111"
    assert "messages_contact_name_unavailable" in caplog.text
    assert "Native Contacts failed" in caplog.text
    if "messages" in result:
        assert result["messages"][0]["body"] == "receipt"
    # Identifying a participant by name is required, so it must still fail.
    with pytest.raises(MessagesPlatformError, match="Native Contacts failed"):
        reader.execute("find_chats", {"participants": ["Alice"]})
