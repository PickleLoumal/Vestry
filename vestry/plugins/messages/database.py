"""Read-only access to the signed-in Mac's Messages database.

Tool consent is owned by the Messages service. This module neither changes
Messages state nor reads attachments. Contacts and attributed-body decoding are
injected by that native owner. ``contact_resolver(query)`` returns mappings with
``handle`` and optional ``name``/``service``; it can resolve names or decorate an
exact handle. Cursors bind their original filters and a message-row high-water
mark; they are continuation tokens, not access grants.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import math
import re
import sqlite3
from bisect import bisect_right
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=UTC)
logger = logging.getLogger(__name__)
NANOSECOND = 1_000_000_000
_READ_FILTERS = ("chat_guid", "from", "to", "unread_only")
_SEARCH_FILTERS = (
    "text",
    "chat_guids",
    "participants",
    "exact_participants",
    "from",
    "to",
)
_ACTIVITY_FILTERS = (
    "from",
    "to",
    "interval",
    "chat_type",
    "chat_guids",
    "breakdown",
    "rank_by",
)


def normalized_handle(value: str) -> str:
    value = value.strip()
    return (
        re.sub(r"[ ()+.-]", "", value)
        if re.fullmatch(r"[+0-9][0-9 ()+.-]*", value)
        else value.casefold()
    )


class MessagesDatabaseError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class _ReadConnection(sqlite3.Connection):
    """Reuse schema, handles and contact lookups within one read snapshot."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.columns: dict[str, set[str]] = {}
        self.handles: dict[int, list[dict]] = {}
        self.contacts: dict[tuple[str, bool], list[dict]] = {}


def _fail(code: str, message: str) -> None:
    raise MessagesDatabaseError(code, message)


def _iso(nanoseconds: int) -> str:
    # The reference formatter rounds the Apple epoch value to whole seconds.
    seconds = math.floor((nanoseconds + NANOSECOND // 2) / NANOSECOND)
    return (APPLE_EPOCH + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _now_ns() -> int:
    delta = datetime.now(UTC) - APPLE_EPOCH
    return (delta.days * 86400 + delta.seconds) * NANOSECOND + delta.microseconds * 1000


def _date_ns(value: str) -> int:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    delta = parsed.astimezone(UTC) - APPLE_EPOCH
    return (delta.days * 86400 + delta.seconds) * NANOSECOND + delta.microseconds * 1000


class MessagesDatabase:
    def __init__(
        self,
        path: Path,
        body_decoder: Callable[[bytes], str | None] | None = None,
        contact_resolver: Callable[[str], Sequence[Mapping[str, Any]]] | None = None,
        timezone: str = "UTC",
        body_batch_decoder: Callable[[Sequence[bytes]], Sequence[str | None]]
        | None = None,
    ):
        self.path = Path(path)
        self.body_decoder = body_decoder
        self.contact_resolver = contact_resolver
        self.body_batch_decoder = body_batch_decoder
        try:
            self.timezone = ZoneInfo(timezone)
        except (ValueError, KeyError):
            _fail("invalid_messages_timezone", "The Messages time zone is unavailable.")

    @contextmanager
    def _open(self) -> Iterator[_ReadConnection]:
        connection = None
        try:
            if not self.path.is_file():
                _fail(
                    "messages_database_unavailable",
                    "The local Messages database is unavailable.",
                )
            connection = sqlite3.connect(
                self.path.resolve().as_uri() + "?mode=ro",
                uri=True,
                factory=_ReadConnection,
            )
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("BEGIN")
            connection.create_function("contains_literal", 2, self._contains)
            yield connection
        except MessagesDatabaseError:
            raise
        except (PermissionError, sqlite3.DatabaseError, OSError) as exc:
            code = (
                "messages_permission_required"
                if isinstance(exc, PermissionError)
                else "messages_database_unavailable"
            )
            _fail(
                code,
                "Could not read the local Messages database. "
                "Check macOS access permissions.",
            )
        finally:
            if connection is not None:
                connection.close()

    def probe(self) -> dict:
        """Check database access and schema without selecting any message body."""
        with self._open() as db:
            tables = {
                row[0]
                for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            if (
                not {
                    "message",
                    "chat",
                    "chat_message_join",
                    "handle",
                    "chat_handle_join",
                }
                <= tables
            ):
                _fail(
                    "messages_database_unavailable",
                    "The Messages database schema is unavailable.",
                )
            db.execute("SELECT ROWID FROM chat LIMIT 1").fetchone()
        return {"available": True}

    def execute(self, name: str, args: Mapping[str, Any]) -> dict:
        if name not in {
            "find_chats",
            "read_messages",
            "search_messages",
            "count_message_activity",
        }:
            _fail("unknown_messages_tool", "This is not a Messages database read tool.")
        with self._open() as db:
            if name == "find_chats":
                return self._find_chats(db, args)
            if name in {"read_messages", "search_messages"}:
                return self._messages(db, name, args)
            return self._activity(db, args)

    def prepare_search(self, args: Mapping[str, Any]) -> dict:
        """Select one matching page and retain only identities for consent."""
        with self._open() as db:
            rows, next_cursor = self._select_messages(db, "search_messages", args)
            snapshot = {
                "chats": [
                    {
                        "chat_guid": chat["chat_guid"],
                        "display_name": chat["display_name"],
                    }
                    for chat in self._message_chats(db, rows)
                ],
                "message_keys": [
                    [
                        row["row_id"],
                        row["chat_row_id"],
                        row["message_guid"],
                        row["chat_guid"],
                    ]
                    for row in rows
                ],
            }
            if next_cursor is not None:
                snapshot["next_cursor"] = next_cursor
            return snapshot

    def execute_prepared_search(self, snapshot: Mapping[str, Any]) -> dict:
        """Read only the approved page identities, without repeating its search."""
        keys = snapshot["message_keys"]
        with self._open() as db:
            rows = []
            if keys:
                parameters = [
                    value
                    for ordinal, key in enumerate(keys)
                    for value in (ordinal, *key)
                ]
                rows = [
                    dict(row)
                    for row in db.execute(
                        "WITH selected(ordinal,message_id,chat_id,"
                        "message_guid,chat_guid) "
                        f"AS (VALUES {','.join('(?,?,?,?,?)' for _ in keys)}) "
                        f"SELECT {self._message_fields(db)} FROM selected s "
                        "JOIN message m ON m.ROWID=s.message_id "
                        "AND m.guid IS s.message_guid "
                        "JOIN chat c ON c.ROWID=s.chat_id AND c.guid=s.chat_guid "
                        "JOIN chat_message_join cmj ON cmj.message_id=m.ROWID "
                        "AND cmj.chat_id=c.ROWID ORDER BY s.ordinal",
                        parameters,
                    )
                ]
                self._decode_rows(rows)
            result = self._project_messages(db, rows)
            if "next_cursor" in snapshot:
                result["next_cursor"] = snapshot["next_cursor"]
            return result

    @staticmethod
    def _contains(value: str | None, text: str | None) -> bool:
        return bool(
            value is not None
            and text is not None
            and str(text).casefold() in str(value).casefold()
        )

    @staticmethod
    def _columns(db: _ReadConnection, table: str) -> set[str]:
        if table not in db.columns:
            db.columns[table] = {
                row["name"] for row in db.execute(f"PRAGMA table_info({table})")
            }
        return db.columns[table]

    def _normal(self, db: _ReadConnection, alias: str = "m") -> str:
        columns = self._columns(db, "message")
        parts = []
        if "associated_message_type" in columns:
            field = f"{alias}.associated_message_type"
            parts.append(
                f"({field} IS NULL OR ({field} != 1000 AND {field} "
                f"NOT BETWEEN 2000 AND 2007 AND {field} NOT BETWEEN "
                f"3000 AND 3007 AND {field} != 4000))"
            )
        return " AND ".join(parts) or "1"

    def _unread(self, db: _ReadConnection, alias: str = "m") -> str:
        columns = self._columns(db, "message")
        # Missing read/finish status must not invent unread activity.
        if (
            not {
                "is_read",
                "is_from_me",
                "is_finished",
                "is_system_message",
                "item_type",
            }
            <= columns
        ):
            return "0"
        return " AND ".join(
            f"{alias}.{key} = {value}"
            for key, value in (
                ("item_type", 0),
                ("is_read", 0),
                ("is_from_me", 0),
                ("is_finished", 1),
                ("is_system_message", 0),
            )
        )

    def _sort_date(self, db: _ReadConnection) -> str:
        if "message_date" in self._columns(db, "chat_message_join"):
            return "COALESCE(NULLIF(cmj.message_date, 0), m.date, 0)"
        return "COALESCE(m.date, 0)"

    def _range(self, args: Mapping[str, Any]) -> tuple[int | None, int | None]:
        start = _date_ns(args["from"]) if args.get("from") is not None else None
        end = _date_ns(args["to"]) if args.get("to") is not None else None
        return start, end

    @staticmethod
    def _in(values: Sequence[Any]) -> str:
        return ",".join("?" for _ in values)

    def _handles(self, db: _ReadConnection, chat_id: int) -> list[dict]:
        if chat_id in db.handles:
            return db.handles[chat_id]
        fields = "h.ROWID AS row_id,h.id AS handle,h.service"
        db.handles[chat_id] = [
            dict(row)
            for row in db.execute(
                f"SELECT {fields} FROM chat_handle_join chj JOIN "
                f"handle h ON h.ROWID=chj.handle_id WHERE chj.chat_id=? "
                f"ORDER BY h.ROWID",
                (chat_id,),
            )
        ]
        return db.handles[chat_id]

    def _resolved(
        self, db: _ReadConnection, query: str, *, required: bool = False
    ) -> list[dict]:
        key = (query, required)
        if key in db.contacts:
            return db.contacts[key]
        if self.contact_resolver is None:
            if required:
                _fail(
                    "messages_contacts_permission_required",
                    "Contacts access is required to resolve participant names.",
                )
            return []
        try:
            db.contacts[key] = [dict(value) for value in self.contact_resolver(query)]
        except Exception as exc:
            if required:
                raise
            # Display names are optional metadata. A Contacts failure must not
            # prevent reading an already identified Messages chat/participant.
            # Name-based lookup still fails above rather than guessing a handle.
            if getattr(exc, "code", None) != "messages_contacts_permission_required":
                logger.warning("messages_contact_name_unavailable", exc_info=True)
            db.contacts[key] = []
        return db.contacts[key]

    def _participant_filters(
        self, db: _ReadConnection, args: Mapping[str, Any]
    ) -> tuple[list[str], list[Any]]:
        requested = args.get("participants") or []
        if not requested:
            return [], []
        exact = bool(args.get("exact_participants"))
        clauses: list[str] = []
        parameters: list[Any] = []
        all_ids: set[int] = set()
        columns = self._columns(db, "handle")
        handles = list(db.execute("SELECT ROWID AS row_id,* FROM handle"))
        for participant in requested:
            query = participant.strip()
            candidates = {normalized_handle(query)}
            ids = set()
            for row in handles:
                identifiers = {normalized_handle(str(row["id"]))}
                if "uncanonicalized_id" in columns and row["uncanonicalized_id"]:
                    identifiers.add(normalized_handle(str(row["uncanonicalized_id"])))
                if identifiers & candidates:
                    ids.add(int(row["row_id"]))
            exact_identifier = (
                query.startswith("#")
                or "@" in query
                or all(character in "+0123456789 ()-." for character in query)
            )
            if not ids and not exact_identifier:
                candidates.update(
                    normalized_handle(str(item["handle"]))
                    for item in self._resolved(db, query, required=True)
                    if item.get("handle")
                )
                for row in handles:
                    identifiers = {normalized_handle(str(row["id"]))}
                    if "uncanonicalized_id" in columns and row["uncanonicalized_id"]:
                        identifiers.add(
                            normalized_handle(str(row["uncanonicalized_id"]))
                        )
                    if identifiers & candidates:
                        ids.add(int(row["row_id"]))
            if not ids:
                return ["0"], []
            ordered = sorted(ids)
            clauses.append(
                f"EXISTS (SELECT 1 FROM chat_handle_join p WHERE "
                f"p.chat_id=c.ROWID AND p.handle_id IN ({self._in(ordered)}))"
            )
            parameters.extend(ordered)
            all_ids.update(ids)
        if exact:
            ordered = sorted(all_ids)
            clauses.append(
                f"NOT EXISTS (SELECT 1 FROM chat_handle_join p "
                f"WHERE p.chat_id=c.ROWID AND p.handle_id NOT "
                f"IN ({self._in(ordered)}))"
            )
            parameters.extend(ordered)
        return clauses, parameters

    def _chat_scope(
        self, db: _ReadConnection, args: Mapping[str, Any]
    ) -> tuple[list[str], list[Any]]:
        clauses, parameters = self._participant_filters(db, args)
        if args.get("chat_guids"):
            guids = list(dict.fromkeys(value.strip() for value in args["chat_guids"]))
            count = db.execute(
                f"SELECT COUNT(*) FROM chat WHERE guid IN ({self._in(guids)})", guids
            ).fetchone()[0]
            if count != len(guids):
                _fail(
                    "messages_chat_not_found",
                    "One or more message chats were not found.",
                )
            clauses.append(f"c.guid IN ({self._in(guids)})")
            parameters.extend(guids)
        return clauses, parameters

    def _display(self, db: _ReadConnection, chat: Mapping[str, Any]) -> str:
        if chat.get("display_name"):
            return str(chat["display_name"])
        names = []
        for handle in self._handles(db, int(chat["row_id"])):
            resolved = self._resolved(db, str(handle["handle"]))
            match = next(
                (
                    item
                    for item in resolved
                    if normalized_handle(str(item.get("handle", "")))
                    == normalized_handle(str(handle["handle"]))
                    and item.get("name")
                ),
                None,
            )
            names.append(str(match["name"] if match else handle["handle"]))
        return ", ".join(names) or str(chat["guid"])

    def _participant_page(
        self, db: _ReadConnection, chats: Sequence[dict]
    ) -> tuple[list[dict], dict[int, list[str]]]:
        participants: list[dict] = []
        references: dict[tuple[str, str], str] = {}
        by_chat: dict[int, list[str]] = {}
        for chat in chats:
            chat_id = int(chat["row_id"])
            by_chat[chat_id] = []
            for handle in self._handles(db, chat_id):
                identity = (str(handle["handle"]), str(handle.get("service") or ""))
                if identity not in references:
                    ref = str(len(participants))
                    references[identity] = ref
                    item = {"handle": identity[0], "local_ref": ref}
                    if identity[1]:
                        item["service"] = identity[1]
                    match = next(
                        (
                            value
                            for value in self._resolved(db, identity[0])
                            if normalized_handle(str(value.get("handle", "")))
                            == normalized_handle(identity[0])
                            and value.get("name")
                        ),
                        None,
                    )
                    if match:
                        item["name"] = str(match["name"])
                    participants.append(item)
                by_chat[chat_id].append(references[identity])
        return participants, by_chat

    def _find_chats(self, db: _ReadConnection, args: Mapping[str, Any]) -> dict:
        limit = args.get("limit", 20)
        clauses, parameters = self._participant_filters(db, args)
        clauses.append(self._normal(db))
        date = self._sort_date(db)
        start, end = self._range(args)
        for value, operator in ((start, ">="), (end, "<")):
            if value is not None:
                clauses.append(f"{date} {operator} ?")
                parameters.append(value)
        if args.get("name"):
            clauses.append("contains_literal(c.display_name, ?)")
            parameters.append(args["name"])
        unread = self._unread(db)
        having = (
            f"HAVING SUM(CASE WHEN {unread} THEN 1 ELSE 0 END)>0"
            if args.get("unread_only")
            else ""
        )
        rows = [
            dict(row)
            for row in db.execute(
                "SELECT c.ROWID AS row_id,c.guid,c.display_name,c.service_name,"
                f"MAX({date}) "
                f"AS last_date,SUM(CASE WHEN {unread} THEN 1 ELSE "
                f"0 END) AS unread_count FROM chat c JOIN chat_message_join "
                f"cmj ON cmj.chat_id=c.ROWID JOIN message m ON "
                f"m.ROWID=cmj.message_id WHERE {' AND '.join(clauses)} "
                f"GROUP BY c.ROWID {having} ORDER BY last_date "
                f"DESC,c.ROWID DESC LIMIT ?",
                [*parameters, limit + 1],
            )
        ]
        selected = rows[:limit]
        participants, by_chat = self._participant_page(db, selected)
        return {
            "chats": [
                {
                    "chat_guid": chat["guid"],
                    "display_name": self._display(db, chat),
                    "last_message_date": _iso(chat["last_date"]),
                    "participants": by_chat[chat["row_id"]],
                    "service": chat["service_name"] or "",
                    "unread_count": chat["unread_count"],
                }
                for chat in selected
            ],
            "has_more": len(rows) > limit,
            "participants": participants,
        }

    def _fingerprint(
        self, name: str, args: Mapping[str, Any], filters: Sequence[str]
    ) -> str:
        values = {key: args.get(key) for key in filters}
        raw = json.dumps(
            {"tool": name, "filters": values, "timezone": self.timezone.key},
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(raw.encode()).hexdigest()

    def _cursor(
        self, name: str, args: Mapping[str, Any], filters: Sequence[str]
    ) -> dict | None:
        raw = args.get("cursor")
        if raw is None:
            return None
        try:
            token = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
            if (
                token.get("v") != 1
                or token.get("t") != name
                or token.get("f") != self._fingerprint(name, args, filters)
            ):
                raise ValueError("mismatch")
            if (
                type(token.get("b")) is not int
                or token["b"] < 0
                or not isinstance(token.get("k"), list)
                or any(type(value) is not int for value in token["k"])
            ):
                raise ValueError("invalid cursor")
            return token
        except (AttributeError, TypeError, ValueError, UnicodeError):
            _fail(
                "invalid_messages_cursor",
                f"Cursor does not match {name}; use its returned "
                f"next_cursor with the original filters.",
            )

    def _next_cursor(
        self,
        name: str,
        args: Mapping[str, Any],
        filters: Sequence[str],
        high_water: int,
        key: list[int],
        **extra: Any,
    ) -> str:
        payload = {
            "v": 1,
            "t": name,
            "f": self._fingerprint(name, args, filters),
            "b": high_water,
            "k": key,
            **extra,
        }
        return (
            base64.urlsafe_b64encode(
                json.dumps(payload, separators=(",", ":")).encode()
            )
            .decode()
            .rstrip("=")
        )

    def _body(self, text: str | None, attributed: bytes | None) -> str | None:
        if text is not None:
            return text
        if attributed is not None and self.body_decoder is not None:
            return self.body_decoder(bytes(attributed))
        return None

    def _decode_rows(self, rows: list[dict]) -> None:
        pending = [
            row for row in rows if row["text"] is None and row["attributed"] is not None
        ]
        decoded: dict[int, str | None] = {}
        if pending and self.body_batch_decoder is not None:
            values = list(
                self.body_batch_decoder([bytes(row["attributed"]) for row in pending])
            )
            if len(values) != len(pending):
                _fail(
                    "messages_body_decode_failed",
                    "The attributed message decoder returned an incomplete result.",
                )
            decoded = {
                id(row): value for row, value in zip(pending, values, strict=True)
            }
        for row in rows:
            row["body"] = (
                decoded.get(id(row))
                if id(row) in decoded
                else (self._body(row["text"], row["attributed"]))
            )

    def _messages(
        self, db: _ReadConnection, name: str, args: Mapping[str, Any]
    ) -> dict:
        rows, next_cursor = self._select_messages(db, name, args)
        result = self._project_messages(db, rows)
        if next_cursor is not None:
            result["next_cursor"] = next_cursor
        return result

    def _message_fields(self, db: _ReadConnection) -> str:
        columns = self._columns(db, "message")
        attributed = "m.attributedBody" if "attributedBody" in columns else "NULL"
        return (
            f"m.ROWID AS row_id,m.guid AS message_guid,m.text,{attributed} "
            f"AS attributed,c.ROWID AS chat_row_id,c.guid "
            f"AS chat_guid,c.display_name,m.handle_id,m.is_from_me,"
            f"COALESCE(m.date,0) AS message_date,{self._sort_date(db)} "
            f"AS sort_date,({self._unread(db)}) AS is_unread"
        )

    def _select_messages(
        self, db: _ReadConnection, name: str, args: Mapping[str, Any]
    ) -> tuple[list[dict], str | None]:
        search = name == "search_messages"
        filters = _SEARCH_FILTERS if search else _READ_FILTERS
        cursor = self._cursor(name, args, filters)
        expected_key_count = 3 if search else 2
        if cursor and len(cursor["k"]) != expected_key_count:
            _fail("invalid_messages_cursor", f"Malformed cursor for {name}.")
        high_water = (
            cursor["b"]
            if cursor
            else db.execute("SELECT COALESCE(MAX(ROWID),0) FROM message").fetchone()[0]
        )
        limit = args.get("limit", 50)
        clauses, parameters = self._chat_scope(db, args) if search else ([], [])
        if not search:
            guid = args["chat_guid"].strip()
            if (
                db.execute("SELECT 1 FROM chat WHERE guid=?", (guid,)).fetchone()
                is None
            ):
                _fail("messages_chat_not_found", "The message chat was not found.")
            clauses.append("c.guid=?")
            parameters.append(guid)
        columns = self._columns(db, "message")
        attributed = "m.attributedBody" if "attributedBody" in columns else "NULL"
        date = self._sort_date(db)
        clauses.extend([self._normal(db), "m.ROWID<=?"])
        parameters.append(high_water)
        start, end = self._range(args)
        for value, operator in ((start, ">="), (end, "<")):
            if value is not None:
                clauses.append(f"{date}{operator}?")
                parameters.append(value)
        unread = self._unread(db)
        if args.get("unread_only"):
            clauses.append(f"({unread})")
        batched_search = search and self.body_batch_decoder is not None
        if search:
            text = args["text"]
            if not batched_search:
                db.create_function("message_body", 2, self._body)
                clauses.append(f"contains_literal(message_body(m.text,{attributed}),?)")
                parameters.append(text)
        if cursor:
            key_fields = f"{date},m.ROWID" + (",c.ROWID" if search else "")
            clauses.append(f"({key_fields})<({self._in(cursor['k'])})")
            parameters.extend(cursor["k"])
        sql = (
            f"SELECT {self._message_fields(db)} FROM message "
            f"m JOIN chat_message_join cmj ON cmj.message_id=m.ROWID "
            f"JOIN chat c ON c.ROWID=cmj.chat_id WHERE {' AND '.join(clauses)} "
            f"ORDER BY sort_date DESC,m.ROWID DESC,c.ROWID DESC"
        )
        if batched_search:
            rows = []
            candidates = db.execute(sql, parameters)
            while len(rows) <= limit:
                # Bounded native decoding batches are an execution detail, not
                # a result-size or searchable-history limit.
                batch = [dict(row) for row in candidates.fetchmany(64)]
                if not batch:
                    break
                self._decode_rows(batch)
                rows.extend(row for row in batch if self._contains(row["body"], text))
            rows = rows[: limit + 1]
        else:
            rows = [
                dict(row)
                for row in db.execute(sql + " LIMIT ?", [*parameters, limit + 1])
            ]
            self._decode_rows(rows)
        selected = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            last = selected[-1]
            key = [last["sort_date"], last["row_id"]]
            if search:
                key.append(last["chat_row_id"])
            next_cursor = self._next_cursor(name, args, filters, high_water, key)
        return selected, next_cursor

    def _message_chats(self, db: _ReadConnection, rows: Sequence[dict]) -> list[dict]:
        chats: list[dict] = []
        seen: set[str] = set()
        for row in rows:
            guid = row["chat_guid"]
            if guid not in seen:
                seen.add(guid)
                chat = {
                    "row_id": row["chat_row_id"],
                    "guid": guid,
                    "display_name": row["display_name"],
                }
                chats.append(
                    {
                        "chat_guid": guid,
                        "local_ref": str(len(chats)),
                        "display_name": self._display(db, chat),
                    }
                )
        return chats

    def _project_messages(self, db: _ReadConnection, rows: Sequence[dict]) -> dict:
        chats = self._message_chats(db, rows)
        chat_refs = {chat["chat_guid"]: chat["local_ref"] for chat in chats}
        senders: list[dict] = []
        messages: list[dict] = []
        sender_refs: dict[int, str] = {}
        for row in rows:
            guid = row["chat_guid"]
            sender = "me" if row["is_from_me"] else "unknown"
            if not row["is_from_me"] and row["handle_id"]:
                handle_id = row["handle_id"]
                if handle_id not in sender_refs:
                    handle = db.execute(
                        "SELECT id,service FROM handle WHERE ROWID=?", (handle_id,)
                    ).fetchone()
                    if handle:
                        ref = str(len(senders))
                        sender_refs[handle_id] = ref
                        item = {"handle": handle["id"], "local_ref": ref}
                        if handle["service"]:
                            item["service"] = handle["service"]
                        match = next(
                            (
                                value
                                for value in self._resolved(db, handle["id"])
                                if normalized_handle(str(value.get("handle", "")))
                                == normalized_handle(str(handle["id"]))
                                and value.get("name")
                            ),
                            None,
                        )
                        if match:
                            item["name"] = str(match["name"])
                        senders.append(item)
                sender = sender_refs.get(handle_id, "unknown")
            item = {
                "chat": chat_refs[guid],
                "sender": sender,
                "date": _iso(row["message_date"]),
            }
            body = row["body"]
            if body is not None:
                item["body"] = body
            if row["is_unread"]:
                item["is_unread"] = True
            attachments = self._attachments(db, row["row_id"])
            if attachments:
                item["attachments"] = attachments
            messages.append(item)
        return {"chats": chats, "messages": messages, "senders": senders}

    def _attachments(self, db: _ReadConnection, message_id: int) -> list[dict]:
        columns = self._columns(db, "attachment")
        if not columns:
            return []
        condition = (
            " AND COALESCE(a.hide_attachment,0)=0"
            if "hide_attachment" in columns
            else ""
        )
        rows = db.execute(
            f"SELECT a.ROWID AS row_id,a.* FROM attachment "
            f"a JOIN message_attachment_join maj ON maj.attachment_id=a.ROWID "
            f"WHERE maj.message_id=?{condition} ORDER BY a.ROWID",
            (message_id,),
        )
        result = []
        for raw in rows:
            row = dict(raw)
            item = {"id": str(row.get("guid") or row["row_id"])}
            filename = row.get("transfer_name") or (
                Path(row["filename"]).name if row.get("filename") else None
            )
            for field, value in (
                ("filename", filename),
                ("mime_type", row.get("mime_type")),
                ("size_bytes", row.get("total_bytes")),
            ):
                if value is not None:
                    item[field] = value
            result.append(item)
        return result

    def chat_details(self, chat_guids: Sequence[str]) -> list[dict]:
        with self._open() as db:
            result = []
            for guid in dict.fromkeys(chat_guids):
                row = db.execute(
                    "SELECT ROWID AS row_id,guid,display_name FROM chat WHERE guid=?",
                    (guid.strip(),),
                ).fetchone()
                if row is None:
                    _fail(
                        "messages_chat_not_found",
                        "One or more message chats were not found.",
                    )
                chat = dict(row)
                result.append(
                    {"chat_guid": guid, "display_name": self._display(db, chat)}
                )
            return result

    def attachment(self, attachment_id: str) -> dict:
        with self._open() as db:
            value = attachment_id.strip()
            columns = self._columns(db, "attachment")
            selector = (
                "(a.guid=? OR CAST(a.ROWID AS TEXT)=?)"
                if "guid" in columns
                else "CAST(a.ROWID AS TEXT)=?"
            )
            parameters = [value, value] if "guid" in columns else [value]
            visible = (
                " AND COALESCE(a.hide_attachment,0)=0"
                if "hide_attachment" in columns
                else ""
            )
            row = db.execute(
                f"SELECT a.*,a.ROWID AS row_id,c.ROWID AS chat_row_id,c.guid "
                f"AS chat_guid,c.display_name FROM attachment "
                f"a JOIN message_attachment_join maj ON maj.attachment_id=a.ROWID "
                f"JOIN message m ON m.ROWID=maj.message_id JOIN "
                f"chat_message_join cmj ON cmj.message_id=m.ROWID "
                f"JOIN chat c ON c.ROWID=cmj.chat_id WHERE {selector}{visible} "
                f"AND {self._normal(db)} ORDER BY c.ROWID LIMIT "
                f"1",
                parameters,
            ).fetchone()
            if row is None or not row["filename"]:
                _fail(
                    "messages_attachment_unavailable",
                    "The image attachment is unavailable.",
                )
            result = dict(row)
            return {
                "id": str(result.get("guid") or result["row_id"]),
                "path": str(Path(result["filename"]).expanduser()),
                "chat_guid": result["chat_guid"],
                "display_name": self._display(
                    db,
                    {
                        "row_id": result["chat_row_id"],
                        "guid": result["chat_guid"],
                        "display_name": result["display_name"],
                    },
                ),
                "mime_type": result.get("mime_type"),
                "size_bytes": result.get("total_bytes"),
            }

    def _bucket_ranges(
        self, start: int, end: int, interval: str
    ) -> list[tuple[int, int]]:
        if start >= end:
            return []
        if interval == "total":
            return [(start, end)]
        result = []
        current = start
        while current < end:
            local = (APPLE_EPOCH + timedelta(microseconds=current // 1000)).astimezone(
                self.timezone
            )
            midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
            try:
                if interval == "day":
                    boundary = midnight + timedelta(days=1)
                elif interval == "week":
                    boundary = midnight + timedelta(days=7 - midnight.weekday())
                elif interval == "month":
                    boundary = midnight.replace(
                        year=midnight.year + (midnight.month == 12),
                        month=midnight.month % 12 + 1,
                        day=1,
                    )
                elif interval == "year":
                    boundary = midnight.replace(year=midnight.year + 1, month=1, day=1)
                else:
                    _fail(
                        "invalid_messages_arguments", "Unsupported activity interval."
                    )
                next_value = _date_ns(boundary.isoformat())
            except (ValueError, OverflowError):
                _fail(
                    "invalid_messages_arguments",
                    "The activity date range is outside the supported calendar.",
                )
            result.append((current, min(next_value, end)))
            current = next_value
        return result

    def _activity(self, db: _ReadConnection, args: Mapping[str, Any]) -> dict:
        name = "count_message_activity"
        breakdown = args.get("breakdown", "overall")
        interval = args.get("interval", "total")
        rank_by = args.get("rank_by", "total")
        cursor = self._cursor(name, args, _ACTIVITY_FILTERS)
        if cursor and (
            len(cursor["k"]) != 2
            or type(cursor.get("s")) is not int
            or type(cursor.get("e")) is not int
        ):
            _fail("invalid_messages_cursor", "Malformed activity cursor.")
        high_water = (
            cursor["b"]
            if cursor
            else db.execute("SELECT COALESCE(MAX(ROWID),0) FROM message").fetchone()[0]
        )
        start, end = self._range(args)
        if cursor:
            start, end = cursor["s"], cursor["e"]
        elif end is None:
            end = _now_ns()
        date = self._sort_date(db)
        chat_type = (
            "CASE WHEN instr(c.guid,';+;')>0 THEN 'group' "
            "WHEN instr(c.guid,';-;')>0 THEN 'direct' WHEN "
            "(SELECT COUNT(DISTINCT t.handle_id) FROM chat_handle_join "
            "t WHERE t.chat_id=c.ROWID)>1 THEN 'group' ELSE "
            "'direct' END"
        )
        clauses, parameters = self._chat_scope(db, args)
        clauses.extend([self._normal(db), "m.ROWID<=?", f"{date}<?"])
        parameters.extend([high_water, end])
        if args.get("chat_type") is not None:
            clauses.append(f"({chat_type})=?")
            parameters.append(args["chat_type"])
        base = (
            f"FROM chat c JOIN chat_message_join cmj ON cmj.chat_id=c.ROWID "
            f"JOIN message m ON m.ROWID=cmj.message_id WHERE "
            f"{' AND '.join(clauses)}"
        )
        if start is None:
            first = db.execute(f"SELECT MIN({date}) {base}", parameters).fetchone()[0]
            start = first if first is not None else end
        buckets = self._bucket_ranges(start, end, interval)
        activity = (
            "WITH activity AS (SELECT c.ROWID AS row_id,c.guid,c.display_name,"
            f"c.service_name,({chat_type}) "
            f"AS type,{date} AS activity_date,CASE WHEN COALESCE(m.is_from_me,0)!=0 "
            f"THEN 1 ELSE 0 END AS sent {base} AND {date}>=?)"
        )
        activity_parameters = [*parameters, start]
        summary = dict(
            db.execute(
                f"{activity} SELECT COUNT(*) AS total,COALESCE(SUM(sent),0) "
                f"AS sent,COALESCE(SUM(1-sent),0) AS received,COUNT(DISTINCT "
                f"row_id) AS matching_chat_count FROM activity",
                activity_parameters,
            ).fetchone()
        )
        starts = [left for left, _right in buckets]
        db.create_function(
            "message_activity_bucket_index",
            1,
            lambda value: bisect_right(starts, value) - 1,
        )

        def counts():
            return {key: [0] * len(buckets) for key in ("total", "sent", "received")}

        result = {
            "breakdown": breakdown,
            "buckets": [
                {"from": _iso(left), "to": _iso(right)} for left, right in buckets
            ],
            "interval": interval,
            "matching_chat_count": summary.pop("matching_chat_count"),
            "range": {"from": _iso(start), "to": _iso(end)},
            "time_zone": self.timezone.key,
        }
        if breakdown == "overall":
            summary["counts_by_bucket"] = counts()
            for row in db.execute(
                f"{activity} SELECT message_activity_bucket_index(activity_date) "
                f"AS bucket_index,COUNT(*) AS total,SUM(sent) "
                f"AS sent,SUM(1-sent) AS received FROM activity "
                f"GROUP BY bucket_index",
                activity_parameters,
            ):
                for key in ("total", "sent", "received"):
                    summary["counts_by_bucket"][key][row["bucket_index"]] = row[key]
            result["overall_activity"] = summary
            return result
        limit = args.get("chat_limit", 20)
        ranked_sql = (
            f"{activity},chat_totals AS (SELECT row_id,guid,display_name,"
            "service_name,type,COUNT(*) "
            f"AS total,SUM(sent) AS sent,SUM(1-sent) AS received "
            f"FROM activity GROUP BY row_id) SELECT * FROM "
            f"chat_totals"
        )
        ranked_parameters = list(activity_parameters)
        if cursor:
            ranked_sql += f" WHERE ({rank_by},row_id)<(?,?)"
            ranked_parameters.extend(cursor["k"])
        ranked = [
            dict(row)
            for row in db.execute(
                ranked_sql + f" ORDER BY {rank_by} DESC,row_id DESC LIMIT ?",
                [*ranked_parameters, limit + 1],
            )
        ]
        selected = ranked[:limit]
        selected_by_id = {chat["row_id"]: chat for chat in selected}
        for chat in selected:
            chat["counts_by_bucket"] = counts()
        if selected:
            ids = list(selected_by_id)
            for row in db.execute(
                f"{activity} SELECT row_id,"
                "message_activity_bucket_index(activity_date) "
                f"AS bucket_index,COUNT(*) AS total,SUM(sent) "
                f"AS sent,SUM(1-sent) AS received FROM activity "
                f"WHERE row_id IN ({self._in(ids)}) GROUP BY row_id,bucket_index",
                [*activity_parameters, *ids],
            ):
                for key in ("total", "sent", "received"):
                    selected_by_id[row["row_id"]]["counts_by_bucket"][key][
                        row["bucket_index"]
                    ] = row[key]
        participants, references = self._participant_page(db, selected)
        result["participants"] = participants
        result["chats"] = [
            {
                "chat_guid": chat["guid"],
                "display_name": self._display(db, chat),
                "participants": references[chat["row_id"]],
                "service": chat["service_name"] or "",
                "type": chat["type"],
                **{
                    key: chat[key]
                    for key in ("total", "sent", "received", "counts_by_bucket")
                },
            }
            for chat in selected
        ]
        if len(ranked) > limit:
            last = selected[-1]
            result["next_cursor"] = self._next_cursor(
                name,
                args,
                _ACTIVITY_FILTERS,
                high_water,
                [last[rank_by], last["row_id"]],
                s=start,
                e=end,
            )
        return result
