"""Persist diagnostic samples; session outage claims share their recovery scope."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from contextlib import suppress
from pathlib import Path

from sentry_sdk.transport import HttpTransport

SESSION_RECOVERY_FAMILIES = {"chat_ws_disconnected", "ws_session_bootstrap_failed"}


def _hash(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str).encode()
    ).hexdigest()


def failure_identity(event, hint):
    from vestry.desktop.sentry import exception_tree

    record = hint.get("log_record")
    log = record.msg if record and isinstance(record.msg, dict) else {}
    tags = event.get("tags") or {}
    exc_info = hint.get("exc_info")
    chain = exception_tree(exc_info[1] if exc_info else None)
    failure = next(
        (exc.vestry_failure for _, exc in chain if hasattr(exc, "vestry_failure")), {}
    )
    identity = failure.get("identity", {})
    family = str(
        tags.get("error_code")
        or log.get("error_code")
        or log.get("event")
        or failure.get("operation")
        or (event.get("logentry") or {}).get("message")
        or "exception"
    )
    session_id = (
        log.get("session_id")
        or identity.get("session_id")
        or tags.get("session_id")
    )
    scope = _hash(session_id)
    validation = []
    for _, exc in chain:
        if callable(getattr(exc, "errors", None)):
            validation.extend(
                [
                    issue.get("type"),
                    [
                        "*" if isinstance(part, int) else part
                        for part in issue.get("loc", ())
                    ],
                    issue.get("msg") if issue.get("type") == "value_error" else None,
                ]
                for issue in exc.errors()
            )
    validation = sorted({json.dumps(issue, default=str) for issue in validation})
    signatures = []
    for error in (event.get("exception") or {}).get("values", []):
        frames = (error.get("stacktrace") or {}).get("frames", [])
        owned = [frame for frame in frames if frame.get("in_app")]
        locations = [
            [
                frame.get("module"),
                frame.get("filename"),
                frame.get("function"),
                frame.get("lineno"),
            ]
            for frame in (owned or frames)[-5:]
        ]
        signatures.append(
            [error.get("type"), locations, None if validation else error.get("value")]
        )
    return (
        _hash(
            [
                "v1",
                event.get("release"),
                tags.get("business_source_sha") or tags.get("build_sha"),
                event.get("environment"),
                family,
                failure.get("operation"),
                identity.get("schema_version"),
                log.get("method"),
                validation,
                signatures
                or event.get("message")
                or log.get("event")
                or (event.get("logentry") or {}).get("message")
                or (event.get("logentry") or {}).get("formatted"),
                *(
                    [scope]
                    if session_id is not None and family in SESSION_RECOVERY_FAMILIES
                    else []
                ),
            ]
        ),
        family,
        scope,
    )


class SentryEventPolicy:
    def __init__(self, path: Path | None = None):
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(
            str(path) if path else ":memory:", check_same_thread=False
        )
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS reports "
            "(signature TEXT PRIMARY KEY, family TEXT, scope TEXT, event_id TEXT)"
        )
        self._lock = threading.Lock()
        self.suppressed_count = 0

    def accept(self, event, hint):
        key, family, scope = failure_identity(event, hint)
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT OR IGNORE INTO reports VALUES (?, ?, ?, ?)",
                (key, family, scope, event.get("event_id")),
            )
            if cursor.rowcount == 0:
                self.suppressed_count += 1
                return False
        event.setdefault("tags", {})["failure_signature"] = key
        return True

    def recovered(self, family, session_id=None):
        with self._lock, self._db:
            if session_id is None:
                self._db.execute("DELETE FROM reports WHERE family=?", (family,))
            else:
                self._db.execute(
                    "DELETE FROM reports WHERE family=? AND scope=?",
                    (family, _hash(session_id)),
                )

    def close(self):
        self._db.close()

    def delivery_failed(self, event_id):
        if event_id:
            with self._lock, self._db:
                self._db.execute("DELETE FROM reports WHERE event_id=?", (event_id,))


_policy: SentryEventPolicy | None = None


def before_send(event, hint):
    from vestry.desktop.sentry import enrich_sentry_event
    from vestry.infrastructure.telemetry_consent import crash_reports_enabled

    if not crash_reports_enabled():
        return None
    if event.get("type") not in (None, "error"):
        return enrich_sentry_event(event, hint)
    global _policy
    if _policy is None:
        preferences = os.environ.get("VESTRY_TELEMETRY_PREFERENCES_FILE")
        home = os.environ.get("VESTRY_DATA_HOME")
        path = Path(preferences).parent if preferences else Path(home) if home else None
        try:
            _policy = SentryEventPolicy(
                path / "sentry-reported.sqlite3" if path else None
            )
        except (OSError, sqlite3.Error):
            _policy = SentryEventPolicy()
    try:
        accepted = _policy.accept(event, hint)
    except sqlite3.Error:
        _policy = SentryEventPolicy()
        accepted = _policy.accept(event, hint)
    if not accepted:
        return None
    return enrich_sentry_event(event, hint)


def recovered(family: str, session_id: str | None = None):
    if _policy is not None:
        with suppress(sqlite3.Error):
            _policy.recovered(family, session_id)


class ReportingHttpTransport(HttpTransport):
    """A failed delivery must not permanently mark its only sample as reported."""

    def _release(self, item):
        if _policy is not None and item.headers.get("type") == "event":
            with suppress(sqlite3.Error):
                _policy.delivery_failed(item.payload.json.get("event_id"))

    def record_lost_event(self, reason, data_category=None, item=None, *, quantity=1):
        if item is not None and reason in {
            "network_error",
            "queue_overflow",
            "ratelimit_backoff",
        }:
            self._release(item)
        super().record_lost_event(reason, data_category, item, quantity=quantity)

    def _handle_response(self, response, envelope):
        super()._handle_response(response, envelope)
        if envelope is not None and response.status >= 300:
            for item in envelope.items:
                self._release(item)
