"""Persist diagnostic samples; session outage claims share their recovery scope."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
from contextlib import suppress
from pathlib import Path

import psutil
from pydantic import ValidationError
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import HttpTransport


def _hash(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str).encode()
    ).hexdigest()


# Only used to distinguish unstructured diagnostics. Structured operations and
# native error codes have their own fields. Only the hash is persisted.
_VOLATILE_ID = re.compile(
    r"\b(?:tr_[a-z0-9_-]+|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
    r"|[a-f0-9]{24,}|(?:req|grp|run|call|turn|session)_(?=[a-z0-9_-]*\d)[a-z0-9_-]+)\b",
    re.IGNORECASE,
)
_LABELLED_ID = re.compile(
    r"\b((?:request|session|event|trace|run|call|turn)[ _-]?id\s*[:=]\s*)"
    r"""["']?[a-z0-9_.:/-]+["']?""",
    re.IGNORECASE,
)


def _message_template(value):
    if not isinstance(value, str):
        return value
    return _VOLATILE_ID.sub("<id>", _LABELLED_ID.sub(r"\1<id>", value))


def failure_identity(event, hint):
    from vestry.desktop.sentry import exception_tree

    record = hint.get("log_record")
    log = record.msg if record and isinstance(record.msg, dict) else {}
    tags = event.get("tags") or {}
    logentry = event.get("logentry") or {}
    exc_info = hint.get("exc_info")
    chain = exception_tree(exc_info[1] if exc_info else None)
    failure = next(
        (exc.vestry_failure for _, exc in chain if hasattr(exc, "vestry_failure")), {}
    )
    identity = failure.get("identity", {})
    # Recovery uses the producer's event name, even if this occurrence also
    # supplies a more specific provider or database error code.
    family = str(
        _message_template(log.get("event"))
        or tags.get("error_code")
        or failure.get("operation")
        or "exception"
    )
    session_id = (
        log.get("session_id") or identity.get("session_id") or tags.get("session_id")
    )
    scope = _hash(session_id)
    # Include the dimensions that distinguish stages of one operation and
    # different tools sharing a call site. Keep request/session IDs in evidence.
    dimensions = [
        log.get(name) or tags.get(name) or identity.get(name)
        for name in (
            "stage",
            "action",
            "tool_name",
            "method",
            "error_code",
            "cause_error_code",
            "provider",
            "http_status",
            "db_sqlstate",
        )
    ]
    causes = []
    validation = []
    for _, exc in chain:
        original = getattr(exc, "orig", exc)
        causes.append(
            [
                getattr(exc, "error_code", None) or getattr(exc, "code", None),
                getattr(exc, "status_code", None)
                or getattr(getattr(exc, "response", None), "status_code", None),
                getattr(original, "sqlstate", None)
                or getattr(original, "pgcode", None),
                getattr(exc, "errno", None),
            ]
        )
        if isinstance(exc, ValidationError):
            validation.extend(
                [
                    issue.get("type"),
                    [
                        "*" if isinstance(part, int) else _message_template(part)
                        for part in issue.get("loc", ())
                    ],
                    _message_template(issue.get("msg"))
                    if issue.get("type") == "value_error"
                    else None,
                ]
                for issue in exc.errors()
            )
    validation = sorted({json.dumps(issue, default=str) for issue in validation})
    signatures = []
    structured = (
        validation or log.get("error_code") or any(any(cause) for cause in causes)
    )
    for error in (event.get("exception") or {}).get("values", []):
        frames = (error.get("stacktrace") or {}).get("frames", [])
        owned = [frame for frame in frames if frame.get("in_app")]
        locations = [
            [
                frame.get("module") or frame.get("filename"),
                frame.get("function"),
                frame.get("lineno"),
            ]
            for frame in (owned or frames)[-5:]
        ]
        signatures.append(
            [
                error.get("module"),
                error.get("type"),
                locations,
                None if structured else _message_template(error.get("value")),
            ]
        )
    fallback = (
        log.get("event")
        or event.get("message")
        or logentry.get("message")
        or logentry.get("formatted")
    )
    return (
        _hash(
            [
                "v2",
                event.get("release"),
                tags.get("business_source_sha") or tags.get("build_sha"),
                event.get("environment"),
                family,
                failure.get("operation"),
                identity.get("schema_version"),
                dimensions,
                causes,
                validation,
                signatures or _message_template(fallback),
                *(
                    [scope]
                    if session_id is not None
                    and family == "ws_session_bootstrap_failed"
                    else []
                ),
            ]
        ),
        family,
        scope,
    )


class SentryEventPolicy:
    def __init__(self, path: Path | None = None):
        process = psutil.Process()
        self._owner = (process.pid, process.create_time())
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(
            str(path) if path else ":memory:", check_same_thread=False
        )
        with self._db:
            # Earlier caches never recorded delivery acknowledgements.
            self._db.execute("BEGIN IMMEDIATE")
            if self._db.execute("PRAGMA user_version").fetchone()[0] < 3:
                self._db.execute("DROP TABLE IF EXISTS reports")
                self._db.execute("PRAGMA user_version=3")
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS reports "
                "(signature TEXT PRIMARY KEY, family TEXT, scope TEXT, event_id TEXT, "
                "owner_pid INTEGER, owner_started REAL)"
            )
            self._db.execute(
                "CREATE INDEX IF NOT EXISTS pending_event ON reports(event_id) "
                "WHERE event_id IS NOT NULL"
            )
        self._lock = threading.Lock()

    def accept(self, event, hint):
        key, family, scope = failure_identity(event, hint)
        receipt = hint.get("vestry_delivery_receipt")
        if isinstance(receipt, DeliveryReceipt):
            receipt.signature = key
        with self._lock, self._db:
            claim = (key, family, scope, event.get("event_id"), *self._owner)
            cursor = self._db.execute(
                "INSERT OR IGNORE INTO reports VALUES (?, ?, ?, ?, ?, ?)", claim
            )
            if cursor.rowcount == 0:
                owner = self._db.execute(
                    "SELECT owner_pid, owner_started FROM reports WHERE signature=?",
                    (key,),
                ).fetchone()
                if owner[0] is None or owner == self._owner:
                    return False
                try:
                    process = psutil.Process(owner[0])
                    if (
                        process.create_time() == owner[1]
                        and process.status() != psutil.STATUS_ZOMBIE
                    ):
                        return False
                except psutil.NoSuchProcess:
                    pass
                except psutil.AccessDenied:
                    return False
                # The other process died before its transport confirmed delivery.
                self._db.execute(
                    "REPLACE INTO reports VALUES (?, ?, ?, ?, ?, ?)", claim
                )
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

    def delivered(self, event_id):
        if event_id:
            with self._lock, self._db:
                self._db.execute(
                    "UPDATE reports SET event_id=NULL, owner_pid=NULL, "
                    "owner_started=NULL WHERE event_id=?",
                    (event_id,),
                )

    def has_delivery(self, signature):
        with self._lock:
            return (
                self._db.execute(
                    "SELECT 1 FROM reports WHERE signature=? AND owner_pid IS NULL",
                    (signature,),
                ).fetchone()
                is not None
            )


_policy: SentryEventPolicy | None = None
_policy_lock = threading.Lock()


class DeliveryReceipt:
    """Filled by before_send with the same signature used for durable claims."""

    signature: str | None = None

    def confirmed(self) -> bool:
        if _policy is not None and self.signature is not None:
            with suppress(sqlite3.Error):
                return _policy.has_delivery(self.signature)
        return False


def _reset_after_fork():
    global _policy, _policy_lock
    _policy = None
    _policy_lock = threading.Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_after_fork)


def _get_policy(*, existing_only=False):
    global _policy
    with _policy_lock:
        if _policy is None:
            preferences = os.environ.get("VESTRY_TELEMETRY_PREFERENCES_FILE")
            home = os.environ.get("VESTRY_DATA_HOME")
            root = (
                Path(preferences).parent
                if preferences
                else Path(home)
                if home
                else None
            )
            path = root / "sentry-reported.sqlite3" if root else None
            if existing_only and (path is None or not path.is_file()):
                return None
            try:
                _policy = SentryEventPolicy(path)
            except (OSError, sqlite3.Error):
                _policy = SentryEventPolicy()
        return _policy


def before_send(event, hint):
    global _policy

    from vestry.desktop.sentry import enrich_sentry_event
    from vestry.infrastructure.telemetry_consent import crash_reports_enabled

    if not crash_reports_enabled():
        return None
    if event.get("type") not in (None, "error"):
        return enrich_sentry_event(event, hint)
    policy = _get_policy()
    try:
        accepted = policy.accept(event, hint)
    except sqlite3.Error:
        with _policy_lock:
            if _policy is policy:
                _policy = SentryEventPolicy()
            accepted = _policy.accept(event, hint)
    if not accepted:
        return None
    enriched = None
    try:
        enriched = enrich_sentry_event(event, hint)
        return enriched
    finally:
        if enriched is None:
            policy.delivery_failed(event.get("event_id"))


def recovered(family: str, session_id: str | None = None):
    with suppress(OSError, sqlite3.Error):
        policy = _get_policy(existing_only=True)
        if policy is not None:
            policy.recovered(family, session_id)


class ReportingHttpTransport(HttpTransport):
    """A failed delivery must not permanently mark its only sample as reported."""

    def _finish(self, item, *, delivered=False):
        if _policy is not None and item.headers.get("type") == "event":
            with suppress(sqlite3.Error):
                event_id = (item.get_event() or {}).get("event_id")
                if delivered:
                    _policy.delivered(event_id)
                else:
                    _policy.delivery_failed(event_id)

    def _prepare_envelope(self, envelope):
        from vestry.infrastructure.telemetry_consent import read_local_telemetry_consent

        consent = read_local_telemetry_consent()
        allowed = []
        for item in envelope.items:
            category = item.data_category
            enabled = (
                consent.product_analytics
                if category == "trace_metric"
                else consent.crash_reports
            )
            if enabled and item.type in {
                "event",
                "transaction",
                "trace_metric",
                "client_report",
            }:
                allowed.append(item)
            else:
                self._finish(item)
        if not allowed:
            return None
        try:
            return super()._prepare_envelope(
                Envelope(headers=envelope.headers, items=allowed)
            )
        except Exception:
            for item in allowed:
                self._finish(item)
            raise

    def record_lost_event(self, reason, data_category=None, item=None, *, quantity=1):
        if item is not None:
            self._finish(item)
        super().record_lost_event(reason, data_category, item, quantity=quantity)

    def _fetch_pending_client_report(self, force=False, interval=60):
        from vestry.infrastructure.telemetry_consent import crash_reports_enabled

        report = super()._fetch_pending_client_report(force, interval)
        # The SDK may append discard diagnostics to a product-metric envelope.
        return report if report is not None and crash_reports_enabled() else None

    def _handle_response(self, response, envelope):
        super()._handle_response(response, envelope)
        if envelope is not None and (
            200 <= response.status < 300 or response.status == 429
        ):
            for item in envelope.items:
                self._finish(item, delivered=response.status != 429)
