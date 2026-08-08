"""Explicit cross-database hard cut for persisted RAG legacy state.

Ledger and RAG are separate PostgreSQL databases in the local/desktop topology.
Alembic therefore cannot atomically carry the legacy proposal identity map into
RAG history.  This module owns the deployment seam as an explicit two-phase
cutover:

``prepare`` (before Ledger revision ``20260807_0085``)
    Snapshot the exact legacy proposal-id mapping in both databases, fingerprint
    the source proposal semantics and RAG rows, and install temporary Ledger
    guards which prevent the snapshot from drifting.

``finalize`` (after Ledger revision ``20260807_0085``)
    Verify every mapped canonical group under Ledger locks, project full group
    snapshots into RAG ``interaction_metadata.proposal_groups``, rewrite the
    retired Automation capability, verify the result, drop ``approvals`` and
    all migration-only staging/guards, and record one audit row.

Nothing in this module runs at application startup.  Operators invoke the
companion script while application writers are quiesced.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, Protocol
from uuid import UUID

from vestry.application.services.proposal_models import (
    ProposalGroupDocument,
    document_to_proposal_group_api,
)

MIGRATION_KEY = "20260807-canonical-proposal-groups-and-automation-tool"
LEDGER_REVISION = "20260807_0085"
LEGACY_AUTOMATION_TOOL = "ledger_recent_spending_read"
CANONICAL_AUTOMATION_TOOL = "ledger_transactions_query"

_LEDGER_MANIFEST = "_vestry_proposal_cutover_manifest"
_LEDGER_STATE = "_vestry_proposal_cutover_state"
_RAG_STATE = "_vestry_rag_legacy_cutover_state"
_RAG_MANIFEST = "_vestry_proposal_identity_manifest"
_RAG_AUDIT = "vestry_rag_schema_migrations"
_GUARD_FUNCTION = "_vestry_guard_proposal_cutover_write"
_GUARD_TRIGGERS = {
    "proposal_groups": "_vestry_proposal_cutover_guard_groups",
    "proposal_items": "_vestry_proposal_cutover_guard_items",
    "proposal_revisions": "_vestry_proposal_cutover_guard_revisions",
    "proposal_legacy_records": "_vestry_proposal_cutover_guard_legacy",
}
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class RagLegacyStateCutoverError(RuntimeError):
    """The cutover cannot prove a lossless, unambiguous migration."""


class _Connection(Protocol):
    async def execute(self, query: str, *args: Any) -> str: ...

    async def executemany(
        self,
        command: str,
        args: Sequence[Sequence[Any]],
    ) -> None: ...

    async def fetch(self, query: str, *args: Any) -> Sequence[Any]: ...

    async def fetchrow(self, query: str, *args: Any) -> Any | None: ...

    async def fetchval(self, query: str, *args: Any) -> Any: ...


@dataclass(frozen=True, slots=True)
class ProposalIdentityMapping:
    proposal_id: str
    group_id: str
    item_id: str
    session_id: str
    actor: str
    source_kind: Literal["alias", "legacy_record"]
    source_hash: str

    def __post_init__(self) -> None:
        for field_name in (
            "proposal_id",
            "group_id",
            "item_id",
            "session_id",
            "actor",
        ):
            value = getattr(self, field_name)
            if not value or value != value.strip():
                raise RagLegacyStateCutoverError(
                    f"proposal mapping has malformed {field_name}"
                )
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", self.source_hash):
            raise RagLegacyStateCutoverError(
                "proposal mapping has malformed source hash"
            )
        if self.source_kind not in {"alias", "legacy_record"}:
            raise RagLegacyStateCutoverError(
                "proposal mapping has malformed source kind"
            )

    def manifest_value(self) -> dict[str, str]:
        return {
            "proposal_id": self.proposal_id,
            "group_id": self.group_id,
            "item_id": self.item_id,
            "session_id": self.session_id,
            "actor": self.actor,
            "source_kind": self.source_kind,
            "source_hash": self.source_hash,
        }


@dataclass(frozen=True, slots=True)
class CutoverReport:
    phase: Literal["prepared", "completed", "already_completed"]
    mapping_count: int
    conversation_rows: int
    short_memory_rows: int
    automation_definitions_rewritten: int = 0
    automation_runs_rewritten: int = 0
    manifest_checksum: str | None = None


@dataclass(frozen=True, slots=True)
class CutoverStatus:
    state: Literal["pending", "prepared", "completed", "inconsistent"]
    approvals_columns: tuple[str, ...]
    legacy_automation_references: int
    ledger_revision_applied: bool
    ledger_legacy_surface_present: bool
    ledger_manifest_present: bool
    rag_manifest_present: bool
    audit_present: bool


@dataclass(frozen=True, slots=True)
class _RagLayout:
    data_schema: str
    automation_schema: str | None
    conversation_tables: tuple[str, ...]


def _quoted(identifier: str) -> str:
    if not _IDENTIFIER.fullmatch(identifier):
        raise ValueError(f"unsafe PostgreSQL identifier: {identifier!r}")
    return f'"{identifier}"'


def _qualified(schema: str, relation: str) -> str:
    return f"{_quoted(schema)}.{_quoted(relation)}"


def _json_value(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _canonical_json(value: Any) -> str:
    return json.dumps(
        _json_safe(value),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def _sha256(value: Any) -> str:
    return "sha256:" + hashlib.sha256(_canonical_json(value).encode()).hexdigest()


def _legacy_digest(proposal_id: str) -> str:
    return hashlib.md5(
        proposal_id.encode(),
        usedforsecurity=False,
    ).hexdigest()


def _manifest_checksum(mappings: Sequence[ProposalIdentityMapping]) -> str:
    values = [
        mapping.manifest_value()
        for mapping in sorted(mappings, key=lambda item: item.proposal_id)
    ]
    return _sha256(values)


def _group_envelope(document: ProposalGroupDocument) -> dict[str, Any]:
    return {
        # Hash the full persistence aggregate, including non-current revisions.
        # The RAG projection is intentionally narrower, but the prepare/finalize
        # drift proof must freeze every row which can affect later proposal work.
        "document": document.model_dump(mode="json"),
    }


def _group_hash(document: ProposalGroupDocument) -> str:
    return _sha256(_group_envelope(document))


def _canonicalize_automation_config(config: Any) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise RagLegacyStateCutoverError("Automation config must be a JSON object")
    if LEGACY_AUTOMATION_TOOL not in _canonical_json(config):
        return dict(config)
    names = config.get("enabled_tool_names")
    if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
        raise RagLegacyStateCutoverError(
            "Automation config contains an unprovable legacy tool reference"
        )
    mapped: list[str] = []
    for name in names:
        canonical = (
            CANONICAL_AUTOMATION_TOOL if name == LEGACY_AUTOMATION_TOOL else name
        )
        if canonical not in mapped:
            mapped.append(canonical)
    result = {**config, "enabled_tool_names": mapped}
    if LEGACY_AUTOMATION_TOOL in _canonical_json(result):
        raise RagLegacyStateCutoverError(
            "Automation config retains an unprovable legacy tool reference"
        )
    return result


def _canonicalize_automation_grants(grants: Any) -> list[dict[str, Any]]:
    if not isinstance(grants, list) or any(not isinstance(row, dict) for row in grants):
        raise RagLegacyStateCutoverError("Automation grants must be JSON objects")
    if LEGACY_AUTOMATION_TOOL not in _canonical_json(grants):
        return [dict(row) for row in grants]
    mapped: list[dict[str, Any]] = []
    legacy_or_canonical: set[str] = set()
    for raw in grants:
        row = dict(raw)
        tool_name = row.get("tool_name")
        if tool_name == LEGACY_AUTOMATION_TOOL:
            row["tool_name"] = CANONICAL_AUTOMATION_TOOL
        if tool_name in {LEGACY_AUTOMATION_TOOL, CANONICAL_AUTOMATION_TOOL}:
            legacy_or_canonical.add(_canonical_json(row))
        if not any(
            _canonical_json(existing) == _canonical_json(row) for existing in mapped
        ):
            mapped.append(row)
    if len(legacy_or_canonical) > 1:
        raise RagLegacyStateCutoverError(
            "Automation snapshot has conflicting legacy/canonical grants"
        )
    if LEGACY_AUTOMATION_TOOL in _canonical_json(mapped):
        raise RagLegacyStateCutoverError(
            "Automation grants retain an unprovable legacy tool reference"
        )
    return mapped


def _canonicalize_automation_instruction(instruction: str) -> str:
    if LEGACY_AUTOMATION_TOOL not in instruction:
        return instruction
    if re.search(rf"\b{re.escape(CANONICAL_AUTOMATION_TOOL)}\b", instruction):
        raise RagLegacyStateCutoverError(
            "Automation instruction ambiguously contains legacy and canonical tools"
        )
    result = re.sub(
        rf"\b{re.escape(LEGACY_AUTOMATION_TOOL)}\b",
        CANONICAL_AUTOMATION_TOOL,
        instruction,
    )
    if LEGACY_AUTOMATION_TOOL in result:
        raise RagLegacyStateCutoverError(
            "Automation instruction contains an unprovable legacy reference"
        )
    return result


def _merge_group_snapshots(
    existing: Any,
    approvals: Any,
    mappings: dict[str, ProposalIdentityMapping],
    projections: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Pure reference implementation used by validation and focused tests."""

    if existing is None:
        existing = []
    if not isinstance(existing, list):
        raise RagLegacyStateCutoverError("proposal_groups metadata must be an array")
    if approvals is None:
        approvals = []
    if not isinstance(approvals, list):
        raise RagLegacyStateCutoverError("approvals must be an array")

    order: list[str] = []
    values: dict[str, dict[str, Any]] = {}
    for raw in existing:
        if not isinstance(raw, dict):
            raise RagLegacyStateCutoverError("proposal_groups entries must be objects")
        group_id = raw.get("group_id")
        if not isinstance(group_id, str) or not group_id.strip():
            raise RagLegacyStateCutoverError("proposal_groups entry lacks group_id")
        if group_id in values:
            raise RagLegacyStateCutoverError(
                "proposal_groups contains duplicate group_id"
            )
        order.append(group_id)
        values[group_id] = dict(raw)

    seen_proposals: set[str] = set()
    for raw in approvals:
        if not isinstance(raw, dict):
            raise RagLegacyStateCutoverError("approval entries must be objects")
        proposal_id = raw.get("proposal_id")
        if not isinstance(proposal_id, str) or not proposal_id.strip():
            raise RagLegacyStateCutoverError("approval entry lacks proposal_id")
        if proposal_id in seen_proposals:
            raise RagLegacyStateCutoverError("approvals contains duplicate proposal_id")
        seen_proposals.add(proposal_id)
        mapping = mappings.get(proposal_id)
        if mapping is None:
            raise RagLegacyStateCutoverError(
                f"approval {proposal_id!r} has no canonical group mapping"
            )
        projection = projections.get(mapping.group_id)
        if projection is None:
            raise RagLegacyStateCutoverError(
                f"mapping target {mapping.group_id!r} has no canonical projection"
            )
        if mapping.group_id not in values:
            order.append(mapping.group_id)
        values[mapping.group_id] = projection
    return [values[group_id] for group_id in order]


async def _relation_exists(conn: _Connection, schema: str, relation: str) -> bool:
    return bool(
        await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM pg_catalog.pg_class AS class
                JOIN pg_catalog.pg_namespace AS namespace
                  ON namespace.oid = class.relnamespace
                WHERE namespace.nspname = $1
                  AND class.relname = $2
                  AND class.relkind IN ('r', 'p')
            )
            """,
            schema,
            relation,
        )
    )


async def _schema_exists(conn: _Connection, schema: str) -> bool:
    return bool(
        await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM pg_catalog.pg_namespace
                WHERE nspname = $1
            )
            """,
            schema,
        )
    )


async def _column_exists(
    conn: _Connection,
    schema: str,
    relation: str,
    column: str,
) -> bool:
    return bool(
        await conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = $1
                  AND table_name = $2
                  AND column_name = $3
            )
            """,
            schema,
            relation,
            column,
        )
    )


async def _resolve_rag_layout(
    conn: _Connection,
    *,
    data_schema: str | None,
    automation_schema: str | None,
) -> _RagLayout:
    if data_schema is None:
        rows = await conn.fetch(
            """
            SELECT DISTINCT namespace.nspname
            FROM pg_catalog.pg_class AS class
            JOIN pg_catalog.pg_namespace AS namespace
              ON namespace.oid = class.relnamespace
            WHERE class.relname IN ('rag_conversations', 'rag_memory_short')
              AND class.relkind IN ('r', 'p')
            ORDER BY namespace.nspname
            """
        )
        schemas = {str(row["nspname"]) for row in rows}
        if len(schemas) > 1:
            raise RagLegacyStateCutoverError(
                "RAG interaction tables span multiple schemas; pass --rag-schema"
            )
        if schemas:
            data_schema = next(iter(schemas))
        else:
            current = await conn.fetchval("SELECT current_schema()")
            if not isinstance(current, str) or not current:
                raise RagLegacyStateCutoverError("RAG connection has no current schema")
            data_schema = current
    _quoted(data_schema)
    if not await _schema_exists(conn, data_schema):
        raise RagLegacyStateCutoverError(
            f"RAG data schema {data_schema!r} does not exist"
        )

    conversation_tables = tuple(
        table
        for table in ("rag_conversations", "rag_memory_short")
        if await _relation_exists(conn, data_schema, table)
    )

    if automation_schema is None:
        candidates: list[str] = []
        for candidate in ("memory", data_schema):
            if candidate not in candidates and await _relation_exists(
                conn, candidate, "automations"
            ):
                candidates.append(candidate)
        if len(candidates) > 1:
            raise RagLegacyStateCutoverError(
                "Automation tables exist in multiple schemas; pass --automation-schema"
            )
        automation_schema = candidates[0] if candidates else None
    elif not await _relation_exists(conn, automation_schema, "automations"):
        raise RagLegacyStateCutoverError(
            f"Automation schema {automation_schema!r} has no automations table"
        )

    if automation_schema is not None:
        _quoted(automation_schema)
        runs_exist = await _relation_exists(conn, automation_schema, "automation_runs")
        if not runs_exist:
            raise RagLegacyStateCutoverError(
                "Automation schema is partial: automation_runs is missing"
            )

    if not conversation_tables and automation_schema is None:
        raise RagLegacyStateCutoverError(
            "RAG database has no conversation or Automation tables"
        )

    return _RagLayout(
        data_schema=data_schema,
        automation_schema=automation_schema,
        conversation_tables=conversation_tables,
    )


async def _configure_transaction(
    conn: _Connection,
    *,
    lock_timeout_seconds: int,
    statement_timeout_seconds: int,
) -> None:
    if lock_timeout_seconds <= 0:
        raise ValueError("lock_timeout_seconds must be positive")
    if statement_timeout_seconds <= 0:
        raise ValueError("statement_timeout_seconds must be positive")
    await conn.execute("SET LOCAL row_security = off")
    await conn.execute(
        "SELECT set_config('lock_timeout', $1, true)",
        f"{lock_timeout_seconds}s",
    )
    await conn.execute(
        "SELECT set_config('statement_timeout', $1, true)",
        f"{statement_timeout_seconds}s",
    )
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
        MIGRATION_KEY,
    )


async def _database_identity(conn: _Connection) -> tuple[str, str, str]:
    row = await conn.fetchrow(
        """
        SELECT current_database() AS database_name,
               COALESCE(
                   inet_server_port()::text,
                   current_setting('port')
               ) AS server_port,
               EXTRACT(EPOCH FROM pg_postmaster_start_time())::text
                   AS postmaster_started_at
        """
    )
    if row is None:
        raise RagLegacyStateCutoverError("could not identify PostgreSQL database")
    return (
        str(row["database_name"]),
        str(row["server_port"]),
        str(row["postmaster_started_at"]),
    )


async def _assert_distinct_databases(
    ledger_conn: _Connection,
    rag_conn: _Connection,
) -> None:
    ledger_identity = await _database_identity(ledger_conn)
    rag_identity = await _database_identity(rag_conn)
    if ledger_identity == rag_identity:
        raise RagLegacyStateCutoverError(
            "the cross-database coordinator cannot target one database twice; "
            "use Ledger revision 0085's same-database memory fast-path"
        )


async def _rollback_with_note(
    transaction: Any,
    *,
    label: str,
    error: Exception,
) -> None:
    try:
        await transaction.rollback()
    except Exception as rollback_error:  # pragma: no cover - driver failure path
        error.add_note(f"{label} rollback also failed: {rollback_error!r}")


async def _lock_ledger_proposals(conn: _Connection, schema: str) -> None:
    required = ("proposal_groups", "proposal_items", "proposal_revisions")
    missing = [
        table for table in required if not await _relation_exists(conn, schema, table)
    ]
    if missing:
        raise RagLegacyStateCutoverError(
            "Ledger proposal schema is incomplete: " + ", ".join(missing)
        )
    tables = [_qualified(schema, table) for table in required]
    if await _relation_exists(conn, schema, "proposal_legacy_records"):
        tables.append(_qualified(schema, "proposal_legacy_records"))
    await conn.execute("LOCK TABLE " + ", ".join(tables) + " IN SHARE MODE")


async def _lock_rag_tables(conn: _Connection, layout: _RagLayout) -> None:
    tables = [
        _qualified(layout.data_schema, table) for table in layout.conversation_tables
    ]
    if layout.automation_schema is not None:
        tables.extend(
            (
                _qualified(layout.automation_schema, "automations"),
                _qualified(layout.automation_schema, "automation_runs"),
            )
        )
    if tables:
        await conn.execute(
            "LOCK TABLE " + ", ".join(tables) + " IN ACCESS EXCLUSIVE MODE"
        )


async def _load_group_documents(
    conn: _Connection,
    *,
    ledger_schema: str,
    group_ids: Sequence[str],
) -> dict[str, ProposalGroupDocument]:
    wanted = sorted(set(group_ids))
    if not wanted:
        return {}
    groups = await conn.fetch(
        f"""
        SELECT group_id, session_id, actor, kind, status, title, summary,
               version, created_at, approved_at, executed_at, expires_at
        FROM {_qualified(ledger_schema, "proposal_groups")}
        WHERE group_id = ANY($1::text[])
        ORDER BY group_id
        """,
        wanted,
    )
    found_ids = {str(row["group_id"]) for row in groups}
    missing = sorted(set(wanted) - found_ids)
    if missing:
        raise RagLegacyStateCutoverError(
            "canonical proposal groups are missing: " + ", ".join(missing)
        )
    items = await conn.fetch(
        f"""
        SELECT item_id, group_id, display_order, action_type, status,
               current_revision_id, execution_result
        FROM {_qualified(ledger_schema, "proposal_items")}
        WHERE group_id = ANY($1::text[])
        ORDER BY group_id, display_order, item_id
        """,
        wanted,
    )
    item_ids = [str(row["item_id"]) for row in items]
    revisions = (
        await conn.fetch(
            f"""
            SELECT revision_id, item_id, summary, details, impact_snapshot,
                   payload, status, supersedes_revision_id, created_at
            FROM {_qualified(ledger_schema, "proposal_revisions")}
            WHERE item_id = ANY($1::text[])
            ORDER BY item_id, created_at, revision_id
            """,
            item_ids,
        )
        if item_ids
        else []
    )

    items_by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    item_group: dict[str, str] = {}
    for row in items:
        item_id = str(row["item_id"])
        group_id = str(row["group_id"])
        if item_id in item_group:
            raise RagLegacyStateCutoverError(f"duplicate proposal item {item_id}")
        item_group[item_id] = group_id
        items_by_group[group_id].append(
            {
                "item_id": item_id,
                "group_id": group_id,
                "display_order": int(row["display_order"]),
                "action_type": str(row["action_type"]),
                "status": str(row["status"]),
                "current_revision_id": str(row["current_revision_id"]),
                "execution_result": _json_value(row["execution_result"]),
            }
        )

    revisions_by_group: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in revisions:
        revision_id = str(row["revision_id"])
        item_id = str(row["item_id"])
        group_id = item_group.get(item_id)
        if group_id is None:
            raise RagLegacyStateCutoverError(
                f"proposal revision {revision_id} references unknown item {item_id}"
            )
        if revision_id in revisions_by_group[group_id]:
            raise RagLegacyStateCutoverError(
                f"duplicate proposal revision {revision_id}"
            )
        revisions_by_group[group_id][revision_id] = {
            "revision_id": revision_id,
            "item_id": item_id,
            "summary": str(row["summary"]),
            "details": _json_value(row["details"]) or {},
            "impact_snapshot": _json_value(row["impact_snapshot"]) or {},
            "payload": _json_value(row["payload"]) or {},
            "status": str(row["status"]),
            "supersedes_revision_id": row["supersedes_revision_id"],
            "created_at": row["created_at"],
        }

    documents: dict[str, ProposalGroupDocument] = {}
    for row in groups:
        group_id = str(row["group_id"])
        group_items = items_by_group.get(group_id, [])
        if not group_items:
            raise RagLegacyStateCutoverError(
                f"canonical proposal group {group_id} has no items"
            )
        display_order = [int(item["display_order"]) for item in group_items]
        if len(set(display_order)) != len(display_order):
            raise RagLegacyStateCutoverError(
                f"canonical proposal group {group_id} has duplicate display order"
            )
        group_revisions = revisions_by_group.get(group_id, {})
        for item in group_items:
            current_revision_id = str(item["current_revision_id"])
            current = group_revisions.get(current_revision_id)
            if current is None or current["item_id"] != item["item_id"]:
                raise RagLegacyStateCutoverError(
                    f"proposal item {item['item_id']} lacks its current revision"
                )
        document = ProposalGroupDocument.model_validate(
            {
                "group_id": group_id,
                "session_id": str(row["session_id"]),
                "actor": str(row["actor"]),
                "kind": str(row["kind"]),
                "status": str(row["status"]),
                "title": str(row["title"]),
                "summary": str(row["summary"]),
                "version": int(row["version"]),
                "created_at": row["created_at"],
                "approved_at": row["approved_at"],
                "executed_at": row["executed_at"],
                "expires_at": row["expires_at"],
                "items": group_items,
                "revisions": group_revisions,
            }
        )
        documents[group_id] = document
    return documents


def _legacy_document(row: Any) -> ProposalGroupDocument:
    proposal_id = str(row["proposal_id"])
    digest = _legacy_digest(proposal_id)
    group_id = f"grp_legacy_{digest}"
    item_id = f"itm_legacy_{digest}"
    revision_id = f"rev_legacy_{digest}"
    group_status = str(row["status"])
    item_status = "superseded" if group_status == "expired" else group_status
    created_at = row["created_at"]
    return ProposalGroupDocument.model_validate(
        {
            "group_id": group_id,
            "session_id": str(row["session_id"]),
            "actor": str(row["actor"]),
            "kind": "proposal_group",
            "status": group_status,
            "title": str(row["summary"]),
            "summary": str(row["summary"]),
            "version": 1,
            "created_at": created_at,
            "approved_at": row["approved_at"],
            "executed_at": row["executed_at"],
            "expires_at": created_at if group_status == "expired" else None,
            "items": [
                {
                    "item_id": item_id,
                    "group_id": group_id,
                    "display_order": 1,
                    "action_type": str(row["action_type"]),
                    "status": item_status,
                    "current_revision_id": revision_id,
                    "execution_result": _json_value(row["execution_result"]),
                }
            ],
            "revisions": {
                revision_id: {
                    "revision_id": revision_id,
                    "item_id": item_id,
                    "summary": str(row["summary"]),
                    "details": _json_value(row["details"]) or {},
                    "impact_snapshot": _json_value(row["impact_snapshot"]) or {},
                    "payload": _json_value(row["payload"]) or {},
                    "status": item_status,
                    "supersedes_revision_id": None,
                    "created_at": created_at,
                }
            },
        }
    )


async def _extract_ledger_mappings(
    conn: _Connection,
    *,
    ledger_schema: str,
) -> tuple[list[ProposalIdentityMapping], dict[str, ProposalGroupDocument]]:
    alias_column = await _column_exists(
        conn, ledger_schema, "proposal_items", "legacy_proposal_id"
    )
    legacy_table = await _relation_exists(
        conn, ledger_schema, "proposal_legacy_records"
    )

    alias_rows: Sequence[Any] = []
    if alias_column:
        alias_rows = await conn.fetch(
            f"""
            SELECT legacy_proposal_id AS proposal_id, group_id, item_id
            FROM {_qualified(ledger_schema, "proposal_items")}
            WHERE legacy_proposal_id IS NOT NULL
            ORDER BY legacy_proposal_id
            """
        )
    legacy_rows: Sequence[Any] = []
    if legacy_table:
        legacy_rows = await conn.fetch(
            f"""
            SELECT proposal_id, session_id, actor, action_type, summary,
                   details, impact_snapshot, payload, status, created_at,
                   approved_at, executed_at, execution_result
            FROM {_qualified(ledger_schema, "proposal_legacy_records")}
            ORDER BY proposal_id
            """
        )

    proposal_ids: set[str] = set()
    for raw in [*alias_rows, *legacy_rows]:
        proposal_id = str(raw["proposal_id"])
        if not proposal_id or proposal_id != proposal_id.strip():
            raise RagLegacyStateCutoverError("legacy proposal id is malformed")
        if proposal_id in proposal_ids:
            raise RagLegacyStateCutoverError(
                f"proposal id {proposal_id!r} exists in multiple legacy sources"
            )
        proposal_ids.add(proposal_id)

    alias_documents = await _load_group_documents(
        conn,
        ledger_schema=ledger_schema,
        group_ids=[str(row["group_id"]) for row in alias_rows],
    )
    expected_documents = dict(alias_documents)
    mappings: list[ProposalIdentityMapping] = []
    for row in alias_rows:
        proposal_id = str(row["proposal_id"])
        group_id = str(row["group_id"])
        item_id = str(row["item_id"])
        document = alias_documents[group_id]
        if item_id not in {item.item_id for item in document.items}:
            raise RagLegacyStateCutoverError(
                f"proposal alias {proposal_id!r} targets an unknown item"
            )
        mappings.append(
            ProposalIdentityMapping(
                proposal_id=proposal_id,
                group_id=group_id,
                item_id=item_id,
                session_id=document.session_id,
                actor=document.actor,
                source_kind="alias",
                source_hash=_group_hash(document),
            )
        )

    deterministic_ids: set[str] = set()
    for row in legacy_rows:
        document = _legacy_document(row)
        expected_documents[document.group_id] = document
        for target_id in (
            document.group_id,
            document.items[0].item_id,
            document.items[0].current_revision_id,
        ):
            if target_id in deterministic_ids:
                raise RagLegacyStateCutoverError(
                    "deterministic legacy proposal target collision"
                )
            deterministic_ids.add(target_id)
        collisions = await conn.fetchval(
            f"""
            SELECT (
                EXISTS (
                    SELECT 1 FROM {_qualified(ledger_schema, "proposal_groups")}
                    WHERE group_id = $1
                ) OR EXISTS (
                    SELECT 1 FROM {_qualified(ledger_schema, "proposal_items")}
                    WHERE item_id = $2
                ) OR EXISTS (
                    SELECT 1 FROM {_qualified(ledger_schema, "proposal_revisions")}
                    WHERE revision_id = $3
                )
            )
            """,
            document.group_id,
            document.items[0].item_id,
            document.items[0].current_revision_id,
        )
        if collisions:
            raise RagLegacyStateCutoverError(
                f"deterministic target for {row['proposal_id']!r} already exists"
            )
        mappings.append(
            ProposalIdentityMapping(
                proposal_id=str(row["proposal_id"]),
                group_id=document.group_id,
                item_id=document.items[0].item_id,
                session_id=document.session_id,
                actor=document.actor,
                source_kind="legacy_record",
                source_hash=_group_hash(document),
            )
        )
    return (
        sorted(mappings, key=lambda item: item.proposal_id),
        expected_documents,
    )


def _mapped_item(
    mapping: ProposalIdentityMapping,
    document: ProposalGroupDocument,
) -> tuple[Any, Any]:
    item = next(
        (
            candidate
            for candidate in document.items
            if candidate.item_id == mapping.item_id
        ),
        None,
    )
    if item is None:
        raise RagLegacyStateCutoverError(
            f"mapping {mapping.proposal_id!r} targets a missing item"
        )
    revision = document.get_current_revision(item)
    if revision is None:
        raise RagLegacyStateCutoverError(
            f"mapping {mapping.proposal_id!r} targets an item without a revision"
        )
    return item, revision


def _validate_legacy_approval(
    approval: dict[str, Any],
    *,
    mapping: ProposalIdentityMapping,
    document: ProposalGroupDocument,
) -> None:
    item, _revision = _mapped_item(mapping, document)
    action_type = approval.get("action_type")
    if action_type != item.action_type:
        raise RagLegacyStateCutoverError(
            f"approval {mapping.proposal_id!r} action_type does not match its item"
        )

    # Old approval rows were explicitly stale presentation snapshots: the old
    # history reader overlaid live status while retaining answer-time wording.
    # Content/status can therefore differ legitimately after an item edit.  The
    # lossless hard-cut proof is the exact proposal->group/item identity plus
    # the source-hashed canonical group, not equality of stale display copy.


async def _rag_snapshot(
    conn: _Connection,
    *,
    layout: _RagLayout,
    mappings: Sequence[ProposalIdentityMapping],
    documents: dict[str, ProposalGroupDocument],
) -> tuple[str, dict[str, int], set[str]]:
    by_proposal_id = {mapping.proposal_id: mapping for mapping in mappings}
    snapshots: list[dict[str, Any]] = []
    counts = {
        "rag_conversations": 0,
        "rag_memory_short": 0,
        "approval_entries": 0,
    }
    referenced_groups: set[str] = set()

    for table in layout.conversation_tables:
        approvals_exists = await _column_exists(
            conn, layout.data_schema, table, "approvals"
        )
        metadata_exists = await _column_exists(
            conn, layout.data_schema, table, "interaction_metadata"
        )
        snapshots.append(
            {
                "kind": "layout",
                "schema": layout.data_schema,
                "table": table,
                "approvals_column": approvals_exists,
                "interaction_metadata_column": metadata_exists,
            }
        )
        if approvals_exists and not metadata_exists:
            raise RagLegacyStateCutoverError(
                f"{table} has approvals but no interaction_metadata"
            )
        if not approvals_exists:
            continue
        user_expression = (
            "user_id"
            if await _column_exists(conn, layout.data_schema, table, "user_id")
            else "NULL::text AS user_id"
        )
        rows = await conn.fetch(
            f"""
            SELECT id, session_id, {user_expression}, interaction_metadata,
                   approvals
            FROM {_qualified(layout.data_schema, table)}
            WHERE approvals IS NOT NULL
            ORDER BY id
            """
        )
        counts[table] = 0
        for row in rows:
            approvals = _json_value(row["approvals"])
            metadata = _json_value(row["interaction_metadata"])
            if not isinstance(approvals, list):
                raise RagLegacyStateCutoverError(
                    f"{table}.{row['id']} approvals is not an array"
                )
            if approvals:
                counts[table] += 1
            if metadata is not None and not isinstance(metadata, dict):
                raise RagLegacyStateCutoverError(
                    f"{table}.{row['id']} interaction_metadata is not an object"
                )
            metadata = dict(metadata or {})
            existing_groups = metadata.get("proposal_groups", [])
            if not isinstance(existing_groups, list):
                raise RagLegacyStateCutoverError(
                    f"{table}.{row['id']} proposal_groups is not an array"
                )
            seen_groups: set[str] = set()
            for raw_group in existing_groups:
                if not isinstance(raw_group, dict):
                    raise RagLegacyStateCutoverError(
                        f"{table}.{row['id']} proposal_groups entry is not an object"
                    )
                group_id = raw_group.get("group_id")
                if not isinstance(group_id, str) or not group_id.strip():
                    raise RagLegacyStateCutoverError(
                        f"{table}.{row['id']} proposal_groups entry lacks group_id"
                    )
                if group_id in seen_groups:
                    raise RagLegacyStateCutoverError(
                        f"{table}.{row['id']} has duplicate proposal group {group_id}"
                    )
                seen_groups.add(group_id)
                referenced_groups.add(group_id)

            user_id = row["user_id"]
            metadata_user = metadata.get("user_id")
            seen_proposals: set[str] = set()
            for raw_approval in approvals:
                counts["approval_entries"] += 1
                if not isinstance(raw_approval, dict):
                    raise RagLegacyStateCutoverError(
                        f"{table}.{row['id']} approval entry is not an object"
                    )
                proposal_id = raw_approval.get("proposal_id")
                if not isinstance(proposal_id, str) or not proposal_id.strip():
                    raise RagLegacyStateCutoverError(
                        f"{table}.{row['id']} approval entry lacks proposal_id"
                    )
                if proposal_id in seen_proposals:
                    raise RagLegacyStateCutoverError(
                        f"{table}.{row['id']} has duplicate proposal {proposal_id}"
                    )
                seen_proposals.add(proposal_id)
                mapping = by_proposal_id.get(proposal_id)
                if mapping is None:
                    raise RagLegacyStateCutoverError(
                        f"approval {proposal_id!r} has no unique Ledger mapping"
                    )
                if str(row["session_id"]) != mapping.session_id:
                    raise RagLegacyStateCutoverError(
                        f"approval {proposal_id!r} crosses session identity"
                    )
                for owner in (user_id, metadata_user):
                    if (
                        owner is not None
                        and str(owner).strip()
                        and str(owner) != mapping.actor
                    ):
                        raise RagLegacyStateCutoverError(
                            f"approval {proposal_id!r} crosses actor identity"
                        )
                document = documents.get(mapping.group_id)
                if document is None:
                    raise RagLegacyStateCutoverError(
                        f"mapping target {mapping.group_id!r} has no source document"
                    )
                _validate_legacy_approval(
                    raw_approval,
                    mapping=mapping,
                    document=document,
                )
            snapshots.append(
                {
                    "table": table,
                    "id": str(row["id"]),
                    "session_id": str(row["session_id"]),
                    "user_id": str(row["user_id"]) if row["user_id"] else None,
                    "metadata_user_id": (str(metadata_user) if metadata_user else None),
                    "approvals": approvals,
                    "proposal_groups": existing_groups,
                }
            )
    return _sha256(snapshots), counts, referenced_groups


async def _validate_referenced_groups(
    conn: _Connection,
    *,
    ledger_schema: str,
    referenced_group_ids: set[str],
) -> dict[str, ProposalGroupDocument]:
    return await _load_group_documents(
        conn,
        ledger_schema=ledger_schema,
        group_ids=sorted(referenced_group_ids),
    )


async def _automation_snapshot(
    conn: _Connection,
    *,
    layout: _RagLayout,
) -> tuple[str, int]:
    if layout.automation_schema is None:
        return _sha256([{"kind": "layout", "automation_schema": None}]), 0
    schema = layout.automation_schema
    definition_rows = await conn.fetch(
        f"""
        SELECT id, instruction, execution_config, grants, version, updated_at
        FROM {_qualified(schema, "automations")}
        ORDER BY id
        """
    )
    run_rows = await conn.fetch(
        f"""
        SELECT id, status, instruction_snapshot, config_snapshot,
               grants_snapshot, updated_at
        FROM {_qualified(schema, "automation_runs")}
        ORDER BY id
        """
    )
    snapshot: list[dict[str, Any]] = [
        {
            "kind": "layout",
            "automation_schema": schema,
            "tables": ["automations", "automation_runs"],
        }
    ]
    legacy_references = 0
    for owner_type, rows in (("definition", definition_rows), ("run", run_rows)):
        for row in rows:
            instruction_key = (
                "instruction" if owner_type == "definition" else "instruction_snapshot"
            )
            config_key = (
                "execution_config" if owner_type == "definition" else "config_snapshot"
            )
            grants_key = "grants" if owner_type == "definition" else "grants_snapshot"
            instruction = str(row[instruction_key])
            config = _json_value(row[config_key])
            grants = _json_value(row[grants_key])
            combined = _canonical_json([instruction, config, grants])
            if LEGACY_AUTOMATION_TOOL in combined:
                legacy_references += 1
                if owner_type == "run" and str(row["status"]) in {
                    "running",
                    "needs_approval",
                }:
                    raise RagLegacyStateCutoverError(
                        "in-flight Automation run carries the retired tool"
                    )
                _canonicalize_automation_instruction(instruction)
                _canonicalize_automation_config(config)
                _canonicalize_automation_grants(grants)
            snapshot.append(
                {
                    "owner_type": owner_type,
                    "id": str(row["id"]),
                    "status": str(row["status"]) if owner_type == "run" else None,
                    "instruction": instruction,
                    "config": config,
                    "grants": grants,
                    "version": int(row["version"])
                    if owner_type == "definition"
                    else None,
                    "updated_at": row["updated_at"],
                }
            )
    return _sha256(snapshot), legacy_references


async def _create_ledger_manifest_and_guards(
    conn: _Connection,
    *,
    ledger_schema: str,
    mappings: Sequence[ProposalIdentityMapping],
    manifest_checksum: str,
) -> None:
    manifest = _qualified(ledger_schema, _LEDGER_MANIFEST)
    state = _qualified(ledger_schema, _LEDGER_STATE)
    await conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {state} (
            migration_key TEXT PRIMARY KEY,
            manifest_checksum TEXT NOT NULL,
            mapping_count BIGINT NOT NULL CHECK (mapping_count >= 0),
            prepared_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    await conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {manifest} (
            migration_key TEXT NOT NULL,
            proposal_id TEXT NOT NULL,
            group_id TEXT NOT NULL,
            item_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            actor TEXT NOT NULL,
            source_kind TEXT NOT NULL
                CHECK (source_kind IN ('alias', 'legacy_record')),
            source_hash TEXT NOT NULL,
            manifest_checksum TEXT NOT NULL,
            prepared_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (migration_key, proposal_id)
        )
        """
    )
    existing = await conn.fetch(
        f"""
        SELECT proposal_id, group_id, item_id, session_id, actor, source_kind,
               source_hash, manifest_checksum
        FROM {manifest}
        WHERE migration_key = $1
        ORDER BY proposal_id
        """,
        MIGRATION_KEY,
    )
    if existing:
        current = [
            {
                "proposal_id": str(row["proposal_id"]),
                "group_id": str(row["group_id"]),
                "item_id": str(row["item_id"]),
                "session_id": str(row["session_id"]),
                "actor": str(row["actor"]),
                "source_kind": str(row["source_kind"]),
                "source_hash": str(row["source_hash"]),
            }
            for row in existing
        ]
        expected = [mapping.manifest_value() for mapping in mappings]
        checksums = {str(row["manifest_checksum"]) for row in existing}
        if current != expected or checksums != {manifest_checksum}:
            raise RagLegacyStateCutoverError(
                "Ledger cutover manifest conflicts with the current source snapshot"
            )
    elif mappings:
        await conn.executemany(
            f"""
            INSERT INTO {manifest} (
                migration_key, proposal_id, group_id, item_id, session_id,
                actor, source_kind, source_hash, manifest_checksum
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
            """,
            [
                (
                    MIGRATION_KEY,
                    mapping.proposal_id,
                    mapping.group_id,
                    mapping.item_id,
                    mapping.session_id,
                    mapping.actor,
                    mapping.source_kind,
                    mapping.source_hash,
                    manifest_checksum,
                )
                for mapping in mappings
            ],
        )
    state_row = await conn.fetchrow(
        f"SELECT * FROM {state} WHERE migration_key = $1",
        MIGRATION_KEY,
    )
    if state_row is None:
        await conn.execute(
            f"""
            INSERT INTO {state} (
                migration_key, manifest_checksum, mapping_count
            ) VALUES ($1, $2, $3)
            """,
            MIGRATION_KEY,
            manifest_checksum,
            len(mappings),
        )
    elif str(state_row["manifest_checksum"]) != manifest_checksum or int(
        state_row["mapping_count"]
    ) != len(mappings):
        raise RagLegacyStateCutoverError(
            "Ledger cutover state conflicts with the current source snapshot"
        )

    function = _qualified(ledger_schema, _GUARD_FUNCTION)
    await conn.execute(
        f"""
        CREATE OR REPLACE FUNCTION {function}()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $guard$
        DECLARE
            identity_new TEXT;
            identity_old TEXT;
            group_new TEXT;
            group_old TEXT;
            revision_new TEXT;
            mapped_proposal_id TEXT;
            mapped_group_id TEXT;
            mapped_item_id TEXT;
            mapped_source_kind TEXT;
        BEGIN
            IF TG_TABLE_NAME = 'proposal_legacy_records' THEN
                IF EXISTS (
                    SELECT 1 FROM {state}
                    WHERE migration_key = '{MIGRATION_KEY}'
                ) THEN
                    RAISE EXCEPTION
                        'proposal hard-cut prepared: legacy writes are blocked';
                END IF;
            ELSIF TG_TABLE_NAME = 'proposal_items'
                  AND TG_OP <> 'DELETE'
                  AND NULLIF(to_jsonb(NEW)->>'legacy_proposal_id', '') IS NOT NULL
                  AND EXISTS (
                      SELECT 1 FROM {state}
                      WHERE migration_key = '{MIGRATION_KEY}'
                  ) THEN
                RAISE EXCEPTION
                    'proposal hard-cut is prepared; new proposal aliases are blocked';
            ELSIF TG_TABLE_NAME = 'proposal_groups' THEN
                identity_new := CASE WHEN TG_OP <> 'DELETE'
                    THEN to_jsonb(NEW)->>'group_id' END;
                identity_old := CASE WHEN TG_OP <> 'INSERT'
                    THEN to_jsonb(OLD)->>'group_id' END;
                SELECT proposal_id, group_id, item_id, source_kind
                INTO mapped_proposal_id, mapped_group_id, mapped_item_id,
                     mapped_source_kind
                FROM {manifest}
                WHERE migration_key = '{MIGRATION_KEY}'
                  AND group_id IN (identity_new, identity_old)
                LIMIT 1;
            ELSIF TG_TABLE_NAME = 'proposal_items' THEN
                identity_new := CASE WHEN TG_OP <> 'DELETE'
                    THEN to_jsonb(NEW)->>'item_id' END;
                identity_old := CASE WHEN TG_OP <> 'INSERT'
                    THEN to_jsonb(OLD)->>'item_id' END;
                group_new := CASE WHEN TG_OP <> 'DELETE'
                    THEN to_jsonb(NEW)->>'group_id' END;
                group_old := CASE WHEN TG_OP <> 'INSERT'
                    THEN to_jsonb(OLD)->>'group_id' END;
                SELECT proposal_id, group_id, item_id, source_kind
                INTO mapped_proposal_id, mapped_group_id, mapped_item_id,
                     mapped_source_kind
                FROM {manifest}
                WHERE migration_key = '{MIGRATION_KEY}'
                  AND (
                      item_id IN (identity_new, identity_old)
                      OR group_id IN (group_new, group_old)
                  )
                LIMIT 1;
            ELSE
                identity_new := CASE WHEN TG_OP <> 'DELETE'
                    THEN to_jsonb(NEW)->>'item_id' END;
                identity_old := CASE WHEN TG_OP <> 'INSERT'
                    THEN to_jsonb(OLD)->>'item_id' END;
                revision_new := CASE WHEN TG_OP <> 'DELETE'
                    THEN to_jsonb(NEW)->>'revision_id' END;
                SELECT manifest_row.proposal_id,
                       manifest_row.group_id,
                       manifest_row.item_id,
                       manifest_row.source_kind
                INTO mapped_proposal_id, mapped_group_id, mapped_item_id,
                     mapped_source_kind
                FROM {manifest} AS manifest_row
                LEFT JOIN {_qualified(ledger_schema, "proposal_items")} AS item
                  ON item.item_id IN (identity_new, identity_old)
                WHERE manifest_row.migration_key = '{MIGRATION_KEY}'
                  AND (
                      manifest_row.item_id IN (identity_new, identity_old)
                      OR manifest_row.group_id = item.group_id
                  )
                LIMIT 1;
            END IF;

            IF mapped_source_kind IS NULL THEN
                IF TG_OP = 'DELETE' THEN
                    RETURN OLD;
                END IF;
                RETURN NEW;
            END IF;
            IF TG_OP = 'INSERT' AND mapped_source_kind = 'legacy_record' THEN
                IF TG_TABLE_NAME = 'proposal_groups'
                   AND identity_new = mapped_group_id THEN
                    RETURN NEW;
                ELSIF TG_TABLE_NAME = 'proposal_items'
                      AND identity_new = mapped_item_id
                      AND group_new = mapped_group_id
                      AND NULLIF(
                          to_jsonb(NEW)->>'legacy_proposal_id', ''
                      ) IS NULL THEN
                    RETURN NEW;
                ELSIF TG_TABLE_NAME = 'proposal_revisions'
                      AND identity_new = mapped_item_id
                      AND revision_new =
                          'rev_legacy_' || md5(mapped_proposal_id) THEN
                    RETURN NEW;
                END IF;
            END IF;
            RAISE EXCEPTION
                'proposal hard-cut source is frozen until RAG finalization';
        END
        $guard$
        """
    )

    for table in ("proposal_groups", "proposal_items", "proposal_revisions"):
        trigger = _quoted(_GUARD_TRIGGERS[table])
        qualified_table = _qualified(ledger_schema, table)
        await conn.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {qualified_table}")
        await conn.execute(
            f"""
            CREATE TRIGGER {trigger}
            BEFORE INSERT OR UPDATE OR DELETE ON {qualified_table}
            FOR EACH ROW EXECUTE FUNCTION {function}()
            """
        )
    if await _relation_exists(conn, ledger_schema, "proposal_legacy_records"):
        trigger = _quoted(_GUARD_TRIGGERS["proposal_legacy_records"])
        qualified_table = _qualified(ledger_schema, "proposal_legacy_records")
        await conn.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {qualified_table}")
        await conn.execute(
            f"""
            CREATE TRIGGER {trigger}
            BEFORE INSERT OR UPDATE OR DELETE ON {qualified_table}
            FOR EACH ROW EXECUTE FUNCTION {function}()
            """
        )


async def _create_rag_staging(
    conn: _Connection,
    *,
    layout: _RagLayout,
    mappings: Sequence[ProposalIdentityMapping],
    manifest_checksum: str,
    rag_snapshot_checksum: str,
    automation_snapshot_checksum: str,
    counts: dict[str, int],
) -> None:
    state = _qualified(layout.data_schema, _RAG_STATE)
    manifest = _qualified(layout.data_schema, _RAG_MANIFEST)
    await conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {state} (
            migration_key TEXT PRIMARY KEY,
            manifest_checksum TEXT NOT NULL,
            rag_snapshot_checksum TEXT NOT NULL,
            automation_snapshot_checksum TEXT NOT NULL,
            mapping_count BIGINT NOT NULL CHECK (mapping_count >= 0),
            conversation_rows BIGINT NOT NULL CHECK (conversation_rows >= 0),
            short_memory_rows BIGINT NOT NULL CHECK (short_memory_rows >= 0),
            prepared_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    await conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {manifest} (
            migration_key TEXT NOT NULL,
            proposal_id TEXT NOT NULL,
            group_id TEXT NOT NULL,
            item_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            actor TEXT NOT NULL,
            source_kind TEXT NOT NULL
                CHECK (source_kind IN ('alias', 'legacy_record')),
            source_hash TEXT NOT NULL,
            group_projection JSONB,
            PRIMARY KEY (migration_key, proposal_id)
        )
        """
    )
    existing = await conn.fetchrow(
        f"SELECT * FROM {state} WHERE migration_key = $1",
        MIGRATION_KEY,
    )
    expected_values = [mapping.manifest_value() for mapping in mappings]
    existing_manifest = await conn.fetch(
        f"""
        SELECT proposal_id, group_id, item_id, session_id, actor, source_kind,
               source_hash
        FROM {manifest}
        WHERE migration_key = $1
        ORDER BY proposal_id
        """,
        MIGRATION_KEY,
    )
    current_values = [
        {
            "proposal_id": str(row["proposal_id"]),
            "group_id": str(row["group_id"]),
            "item_id": str(row["item_id"]),
            "session_id": str(row["session_id"]),
            "actor": str(row["actor"]),
            "source_kind": str(row["source_kind"]),
            "source_hash": str(row["source_hash"]),
        }
        for row in existing_manifest
    ]
    if existing is not None:
        if (
            str(existing["manifest_checksum"]) != manifest_checksum
            or int(existing["mapping_count"]) != len(mappings)
            or current_values != expected_values
        ):
            raise RagLegacyStateCutoverError(
                "RAG cutover staging conflicts with the Ledger manifest"
            )
        await conn.execute(
            f"""
            UPDATE {state}
            SET rag_snapshot_checksum = $2,
                automation_snapshot_checksum = $3,
                conversation_rows = $4,
                short_memory_rows = $5,
                prepared_at = NOW()
            WHERE migration_key = $1
            """,
            MIGRATION_KEY,
            rag_snapshot_checksum,
            automation_snapshot_checksum,
            counts["rag_conversations"],
            counts["rag_memory_short"],
        )
        return
    if current_values:
        raise RagLegacyStateCutoverError(
            "RAG manifest rows exist without a cutover state row"
        )
    if mappings:
        await conn.executemany(
            f"""
            INSERT INTO {manifest} (
                migration_key, proposal_id, group_id, item_id, session_id,
                actor, source_kind, source_hash
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            """,
            [
                (
                    MIGRATION_KEY,
                    mapping.proposal_id,
                    mapping.group_id,
                    mapping.item_id,
                    mapping.session_id,
                    mapping.actor,
                    mapping.source_kind,
                    mapping.source_hash,
                )
                for mapping in mappings
            ],
        )
    await conn.execute(
        f"""
        INSERT INTO {state} (
            migration_key, manifest_checksum, rag_snapshot_checksum,
            automation_snapshot_checksum, mapping_count, conversation_rows,
            short_memory_rows
        ) VALUES ($1, $2, $3, $4, $5, $6, $7)
        """,
        MIGRATION_KEY,
        manifest_checksum,
        rag_snapshot_checksum,
        automation_snapshot_checksum,
        len(mappings),
        counts["rag_conversations"],
        counts["rag_memory_short"],
    )


async def _load_staged_mappings(
    conn: _Connection,
    *,
    schema: str,
    relation: str,
) -> list[ProposalIdentityMapping]:
    if not await _relation_exists(conn, schema, relation):
        return []
    rows = await conn.fetch(
        f"""
        SELECT proposal_id, group_id, item_id, session_id, actor, source_kind,
               source_hash
        FROM {_qualified(schema, relation)}
        WHERE migration_key = $1
        ORDER BY proposal_id
        """,
        MIGRATION_KEY,
    )
    mappings: list[ProposalIdentityMapping] = []
    for row in rows:
        source_kind = str(row["source_kind"])
        if source_kind not in {"alias", "legacy_record"}:
            raise RagLegacyStateCutoverError(
                f"cutover manifest has invalid source kind {source_kind!r}"
            )
        normalized_source_kind: Literal["alias", "legacy_record"] = (
            "alias" if source_kind == "alias" else "legacy_record"
        )
        mappings.append(
            ProposalIdentityMapping(
                proposal_id=str(row["proposal_id"]),
                group_id=str(row["group_id"]),
                item_id=str(row["item_id"]),
                session_id=str(row["session_id"]),
                actor=str(row["actor"]),
                source_kind=normalized_source_kind,
                source_hash=str(row["source_hash"]),
            )
        )
    return mappings


async def _approvals_columns(
    conn: _Connection,
    *,
    layout: _RagLayout,
) -> tuple[str, ...]:
    return tuple(
        table
        for table in layout.conversation_tables
        if await _column_exists(conn, layout.data_schema, table, "approvals")
    )


async def _audit_row(
    conn: _Connection,
    *,
    data_schema: str,
) -> Any | None:
    if not await _relation_exists(conn, data_schema, _RAG_AUDIT):
        return None
    return await conn.fetchrow(
        f"""
        SELECT migration_key, manifest_checksum, details, completed_at
        FROM {_qualified(data_schema, _RAG_AUDIT)}
        WHERE migration_key = $1
        """,
        MIGRATION_KEY,
    )


async def _ledger_revision_is_applied(
    conn: _Connection,
    *,
    ledger_schema: str,
) -> bool:
    schema = ledger_schema
    if not await _relation_exists(conn, schema, "alembic_version"):
        if schema != "public" and await _relation_exists(
            conn, "public", "alembic_version"
        ):
            schema = "public"
        else:
            return False
    return bool(
        await conn.fetchval(
            f"""
            SELECT EXISTS (
                SELECT 1 FROM {_qualified(schema, "alembic_version")}
                WHERE version_num = $1
            )
            """,
            LEDGER_REVISION,
        )
    )


async def _load_rag_state(
    conn: _Connection,
    *,
    data_schema: str,
) -> Any | None:
    if not await _relation_exists(conn, data_schema, _RAG_STATE):
        return None
    return await conn.fetchrow(
        f"SELECT * FROM {_qualified(data_schema, _RAG_STATE)} WHERE migration_key = $1",
        MIGRATION_KEY,
    )


def _validate_manifest_pair(
    ledger_mappings: Sequence[ProposalIdentityMapping],
    rag_mappings: Sequence[ProposalIdentityMapping],
    *,
    expected_checksum: str,
) -> None:
    ledger_values = [mapping.manifest_value() for mapping in ledger_mappings]
    rag_values = [mapping.manifest_value() for mapping in rag_mappings]
    if ledger_values != rag_values:
        raise RagLegacyStateCutoverError(
            "Ledger and RAG cutover manifests are not identical"
        )
    if _manifest_checksum(ledger_mappings) != expected_checksum:
        raise RagLegacyStateCutoverError("cutover manifest checksum mismatch")


async def prepare_cutover_on_connections(
    ledger_conn: Any,
    rag_conn: Any,
    *,
    ledger_schema: str = "public",
    rag_schema: str | None = None,
    automation_schema: str | None = None,
    lock_timeout_seconds: int = 15,
    statement_timeout_seconds: int = 900,
) -> CutoverReport:
    """Prepare the exact cross-database handoff before Ledger revision 0085."""

    _quoted(ledger_schema)
    await _assert_distinct_databases(ledger_conn, rag_conn)
    ledger_tx = ledger_conn.transaction(isolation="repeatable_read")
    rag_tx = rag_conn.transaction(isolation="serializable")
    ledger_active = False
    rag_active = False
    try:
        await ledger_tx.start()
        ledger_active = True
        await _configure_transaction(
            ledger_conn,
            lock_timeout_seconds=lock_timeout_seconds,
            statement_timeout_seconds=statement_timeout_seconds,
        )
        await _lock_ledger_proposals(ledger_conn, ledger_schema)
        revision_applied = await _ledger_revision_is_applied(
            ledger_conn,
            ledger_schema=ledger_schema,
        )
        ledger_state_exists = await _relation_exists(
            ledger_conn, ledger_schema, _LEDGER_STATE
        )
        if revision_applied and ledger_state_exists:
            raise RagLegacyStateCutoverError(
                "Ledger 0085 is committed and the handoff is prepared; run finalize"
            )

        mappings, expected_documents = await _extract_ledger_mappings(
            ledger_conn,
            ledger_schema=ledger_schema,
        )
        manifest_checksum = _manifest_checksum(mappings)

        await rag_tx.start()
        rag_active = True
        await _configure_transaction(
            rag_conn,
            lock_timeout_seconds=lock_timeout_seconds,
            statement_timeout_seconds=statement_timeout_seconds,
        )
        layout = await _resolve_rag_layout(
            rag_conn,
            data_schema=rag_schema,
            automation_schema=automation_schema,
        )
        await _lock_rag_tables(rag_conn, layout)
        rag_snapshot_checksum, counts, existing_group_ids = await _rag_snapshot(
            rag_conn,
            layout=layout,
            mappings=mappings,
            documents=expected_documents,
        )
        await _validate_referenced_groups(
            ledger_conn,
            ledger_schema=ledger_schema,
            referenced_group_ids=existing_group_ids,
        )
        (
            automation_snapshot_checksum,
            legacy_automation_references,
        ) = await _automation_snapshot(rag_conn, layout=layout)
        approvals_columns = await _approvals_columns(rag_conn, layout=layout)
        state = await _load_rag_state(
            rag_conn,
            data_schema=layout.data_schema,
        )
        audit = await _audit_row(rag_conn, data_schema=layout.data_schema)

        if revision_applied and counts["approval_entries"] > 0:
            raise RagLegacyStateCutoverError(
                "Ledger 0085 was applied before the proposal-id manifest was prepared"
            )
        if (
            not approvals_columns
            and legacy_automation_references == 0
            and state is None
        ):
            if audit is not None and str(audit["migration_key"]) != MIGRATION_KEY:
                raise RagLegacyStateCutoverError("RAG cutover audit is malformed")
            await rag_tx.commit()
            rag_active = False
            await ledger_tx.commit()
            ledger_active = False
            return CutoverReport(
                phase="already_completed",
                mapping_count=0,
                conversation_rows=0,
                short_memory_rows=0,
                manifest_checksum=(
                    str(audit["manifest_checksum"]) if audit is not None else None
                ),
            )

        await _create_ledger_manifest_and_guards(
            ledger_conn,
            ledger_schema=ledger_schema,
            mappings=mappings,
            manifest_checksum=manifest_checksum,
        )
        await _create_rag_staging(
            rag_conn,
            layout=layout,
            mappings=mappings,
            manifest_checksum=manifest_checksum,
            rag_snapshot_checksum=rag_snapshot_checksum,
            automation_snapshot_checksum=automation_snapshot_checksum,
            counts=counts,
        )

        # Commit the Ledger guard first.  If the second commit fails, the
        # manifest remains recoverable and blocks source drift until prepare is
        # safely retried.
        await ledger_tx.commit()
        ledger_active = False
        await rag_tx.commit()
        rag_active = False
        return CutoverReport(
            phase="prepared",
            mapping_count=len(mappings),
            conversation_rows=counts["rag_conversations"],
            short_memory_rows=counts["rag_memory_short"],
            manifest_checksum=manifest_checksum,
        )
    except Exception as error:
        if rag_active:
            await _rollback_with_note(rag_tx, label="RAG", error=error)
        if ledger_active:
            await _rollback_with_note(ledger_tx, label="Ledger", error=error)
        raise


async def _rewrite_automation_aliases(
    conn: _Connection,
    *,
    layout: _RagLayout,
) -> tuple[int, int]:
    if layout.automation_schema is None:
        return 0, 0
    schema = layout.automation_schema
    definitions = await conn.fetch(
        f"""
        SELECT id, instruction, execution_config, grants
        FROM {_qualified(schema, "automations")}
        WHERE strpos(instruction, $1) > 0
           OR strpos(execution_config::text, $1) > 0
           OR strpos(grants::text, $1) > 0
        ORDER BY id
        """,
        LEGACY_AUTOMATION_TOOL,
    )
    runs = await conn.fetch(
        f"""
        SELECT id, status, instruction_snapshot, config_snapshot,
               grants_snapshot
        FROM {_qualified(schema, "automation_runs")}
        WHERE strpos(instruction_snapshot, $1) > 0
           OR strpos(config_snapshot::text, $1) > 0
           OR strpos(grants_snapshot::text, $1) > 0
        ORDER BY id
        """,
        LEGACY_AUTOMATION_TOOL,
    )

    definition_updates: list[tuple[str, str, str, Any]] = []
    for row in definitions:
        instruction = _canonicalize_automation_instruction(str(row["instruction"]))
        config = _canonicalize_automation_config(_json_value(row["execution_config"]))
        grants = _canonicalize_automation_grants(_json_value(row["grants"]))
        definition_updates.append(
            (
                instruction,
                _canonical_json(config),
                _canonical_json(grants),
                row["id"],
            )
        )

    run_updates: list[tuple[str, str, str, Any]] = []
    for row in runs:
        if str(row["status"]) in {"running", "needs_approval"}:
            raise RagLegacyStateCutoverError(
                "in-flight Automation run carries the retired tool"
            )
        instruction = _canonicalize_automation_instruction(
            str(row["instruction_snapshot"])
        )
        config = _canonicalize_automation_config(_json_value(row["config_snapshot"]))
        grants = _canonicalize_automation_grants(_json_value(row["grants_snapshot"]))
        run_updates.append(
            (
                instruction,
                _canonical_json(config),
                _canonical_json(grants),
                row["id"],
            )
        )

    if definition_updates:
        await conn.executemany(
            f"""
            UPDATE {_qualified(schema, "automations")}
            SET instruction = $1,
                execution_config = $2::jsonb,
                grants = $3::jsonb,
                version = version + 1,
                updated_at = NOW()
            WHERE id = $4
            """,
            definition_updates,
        )
    if run_updates:
        await conn.executemany(
            f"""
            UPDATE {_qualified(schema, "automation_runs")}
            SET instruction_snapshot = $1,
                config_snapshot = $2::jsonb,
                grants_snapshot = $3::jsonb,
                updated_at = NOW()
            WHERE id = $4
            """,
            run_updates,
        )
    remaining = await conn.fetchval(
        f"""
        SELECT count(*)
        FROM (
            SELECT instruction AS instruction_text,
                   execution_config AS config,
                   grants
            FROM {_qualified(schema, "automations")}
            UNION ALL
            SELECT instruction_snapshot, config_snapshot, grants_snapshot
            FROM {_qualified(schema, "automation_runs")}
        ) AS persisted
        WHERE strpos(persisted.instruction_text, $1) > 0
           OR strpos(persisted.config::text, $1) > 0
           OR strpos(persisted.grants::text, $1) > 0
        """,
        LEGACY_AUTOMATION_TOOL,
    )
    if int(remaining or 0) != 0:
        raise RagLegacyStateCutoverError(
            "Automation alias rewrite left retired tool references"
        )
    return len(definition_updates), len(run_updates)


async def _stage_group_projections(
    conn: _Connection,
    *,
    data_schema: str,
    mappings: Sequence[ProposalIdentityMapping],
    documents: dict[str, ProposalGroupDocument],
) -> dict[str, dict[str, Any]]:
    projections = {
        group_id: document_to_proposal_group_api(document)
        for group_id, document in documents.items()
    }
    manifest = _qualified(data_schema, _RAG_MANIFEST)
    if mappings:
        await conn.executemany(
            f"""
            UPDATE {manifest}
            SET group_projection = $3::jsonb
            WHERE migration_key = $1 AND proposal_id = $2
            """,
            [
                (
                    MIGRATION_KEY,
                    mapping.proposal_id,
                    _canonical_json(projections[mapping.group_id]),
                )
                for mapping in mappings
            ],
        )
        missing = await conn.fetchval(
            f"""
            SELECT count(*) FROM {manifest}
            WHERE migration_key = $1 AND group_projection IS NULL
            """,
            MIGRATION_KEY,
        )
        if int(missing or 0) != 0:
            raise RagLegacyStateCutoverError(
                "RAG manifest lacks canonical group projections"
            )
    return projections


async def _project_rag_approvals(
    conn: _Connection,
    *,
    layout: _RagLayout,
    mappings: Sequence[ProposalIdentityMapping],
    projections: dict[str, dict[str, Any]],
) -> dict[str, int]:
    by_proposal_id = {mapping.proposal_id: mapping for mapping in mappings}
    migrated = {"rag_conversations": 0, "rag_memory_short": 0}
    for table in layout.conversation_tables:
        if not await _column_exists(conn, layout.data_schema, table, "approvals"):
            continue
        rows = await conn.fetch(
            f"""
            SELECT id, interaction_metadata, approvals
            FROM {_qualified(layout.data_schema, table)}
            WHERE approvals IS NOT NULL
            ORDER BY id
            """
        )
        updates: list[tuple[str, str]] = []
        for row in rows:
            approvals = _json_value(row["approvals"])
            if approvals == []:
                continue
            metadata = _json_value(row["interaction_metadata"])
            if metadata is not None and not isinstance(metadata, dict):
                raise RagLegacyStateCutoverError(
                    f"{table}.{row['id']} interaction_metadata is not an object"
                )
            metadata = dict(metadata or {})
            groups = _merge_group_snapshots(
                metadata.get("proposal_groups", []),
                approvals,
                by_proposal_id,
                projections,
            )
            metadata["proposal_groups"] = groups
            updates.append((_canonical_json(metadata), str(row["id"])))
        if updates:
            await conn.executemany(
                f"""
                UPDATE {_qualified(layout.data_schema, table)}
                SET interaction_metadata = $1::jsonb
                WHERE id = $2
                """,
                updates,
            )
        migrated[table] = len(updates)

        verify_rows = await conn.fetch(
            f"""
            SELECT id, interaction_metadata, approvals
            FROM {_qualified(layout.data_schema, table)}
            WHERE approvals IS NOT NULL
            ORDER BY id
            """
        )
        for row in verify_rows:
            approvals = _json_value(row["approvals"])
            metadata = _json_value(row["interaction_metadata"])
            if not isinstance(metadata, dict):
                raise RagLegacyStateCutoverError(
                    f"{table}.{row['id']} projection was not persisted"
                )
            groups = metadata.get("proposal_groups")
            if not isinstance(groups, list):
                raise RagLegacyStateCutoverError(
                    f"{table}.{row['id']} proposal_groups was not persisted"
                )
            by_group_id = {
                str(group.get("group_id")): group
                for group in groups
                if isinstance(group, dict) and group.get("group_id")
            }
            if len(by_group_id) != len(groups):
                raise RagLegacyStateCutoverError(
                    f"{table}.{row['id']} proposal group projection is ambiguous"
                )
            for approval in approvals:
                proposal_id = str(approval["proposal_id"])
                mapping = by_proposal_id[proposal_id]
                if by_group_id.get(mapping.group_id) != projections[mapping.group_id]:
                    raise RagLegacyStateCutoverError(
                        f"{table}.{row['id']} approval projection is not equivalent"
                    )
    return migrated


async def _record_rag_completion_and_drop_legacy(
    conn: _Connection,
    *,
    layout: _RagLayout,
    manifest_checksum: str,
    rag_snapshot_checksum: str,
    automation_snapshot_checksum: str,
    mapping_count: int,
    migrated: dict[str, int],
    definitions_rewritten: int,
    runs_rewritten: int,
) -> None:
    audit = _qualified(layout.data_schema, _RAG_AUDIT)
    await conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {audit} (
            migration_key TEXT PRIMARY KEY,
            manifest_checksum TEXT NOT NULL,
            details JSONB NOT NULL,
            completed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
        """
    )
    details = {
        "schema_version": 2,
        "ledger_revision": LEDGER_REVISION,
        "projection_contract": "proposal_group_api_v1",
        "rag_snapshot_checksum": rag_snapshot_checksum,
        "automation_snapshot_checksum": automation_snapshot_checksum,
        "mapping_count": mapping_count,
        "conversation_rows": migrated["rag_conversations"],
        "short_memory_rows": migrated["rag_memory_short"],
        "automation_definitions_rewritten": definitions_rewritten,
        "automation_runs_rewritten": runs_rewritten,
    }
    existing = await _audit_row(conn, data_schema=layout.data_schema)
    if existing is None:
        await conn.execute(
            f"""
            INSERT INTO {audit} (
                migration_key, manifest_checksum, details
            ) VALUES ($1, $2, $3::jsonb)
            """,
            MIGRATION_KEY,
            manifest_checksum,
            _canonical_json(details),
        )
    elif (
        str(existing["manifest_checksum"]) != manifest_checksum
        or _json_value(existing["details"]) != details
    ):
        raise RagLegacyStateCutoverError(
            "RAG migration audit conflicts with the staged result"
        )

    for table in layout.conversation_tables:
        if await _column_exists(conn, layout.data_schema, table, "approvals"):
            await conn.execute(
                f"""
                ALTER TABLE {_qualified(layout.data_schema, table)}
                DROP COLUMN approvals
                """
            )
    await conn.execute(f"DROP TABLE {_qualified(layout.data_schema, _RAG_MANIFEST)}")
    await conn.execute(f"DROP TABLE {_qualified(layout.data_schema, _RAG_STATE)}")

    remaining_columns = await _approvals_columns(conn, layout=layout)
    if remaining_columns:
        raise RagLegacyStateCutoverError(
            "RAG approvals columns remain after the hard cut"
        )
    manifest_remains = await _relation_exists(conn, layout.data_schema, _RAG_MANIFEST)
    state_remains = await _relation_exists(conn, layout.data_schema, _RAG_STATE)
    if manifest_remains or state_remains:
        raise RagLegacyStateCutoverError("RAG cutover staging remains")


async def _cleanup_ledger_staging(
    conn: _Connection,
    *,
    ledger_schema: str,
) -> None:
    for table in ("proposal_groups", "proposal_items", "proposal_revisions"):
        if await _relation_exists(conn, ledger_schema, table):
            await conn.execute(
                f"""
                DROP TRIGGER IF EXISTS {_quoted(_GUARD_TRIGGERS[table])}
                ON {_qualified(ledger_schema, table)}
                """
            )
    if await _relation_exists(conn, ledger_schema, "proposal_legacy_records"):
        await conn.execute(
            f"""
            DROP TRIGGER IF EXISTS {_quoted(_GUARD_TRIGGERS["proposal_legacy_records"])}
            ON {_qualified(ledger_schema, "proposal_legacy_records")}
            """
        )
    await conn.execute(
        f"DROP FUNCTION IF EXISTS {_qualified(ledger_schema, _GUARD_FUNCTION)}()"
    )
    await conn.execute(
        f"DROP TABLE IF EXISTS {_qualified(ledger_schema, _LEDGER_MANIFEST)}"
    )
    await conn.execute(
        f"DROP TABLE IF EXISTS {_qualified(ledger_schema, _LEDGER_STATE)}"
    )


async def _verify_ledger_postcut(
    conn: _Connection,
    *,
    ledger_schema: str,
) -> None:
    if not await _ledger_revision_is_applied(conn, ledger_schema=ledger_schema):
        raise RagLegacyStateCutoverError(
            f"Ledger revision {LEDGER_REVISION} is not committed"
        )
    if await _relation_exists(conn, ledger_schema, "proposal_legacy_records"):
        raise RagLegacyStateCutoverError("legacy proposal table remains after 0085")
    if await _column_exists(
        conn, ledger_schema, "proposal_items", "legacy_proposal_id"
    ):
        raise RagLegacyStateCutoverError(
            "legacy proposal item alias remains after 0085"
        )


async def finalize_cutover_on_connections(
    ledger_conn: Any,
    rag_conn: Any,
    *,
    ledger_schema: str = "public",
    rag_schema: str | None = None,
    automation_schema: str | None = None,
    lock_timeout_seconds: int = 15,
    statement_timeout_seconds: int = 900,
) -> CutoverReport:
    """Finalize RAG only after the guarded Ledger 0085 migration commits."""

    _quoted(ledger_schema)
    await _assert_distinct_databases(ledger_conn, rag_conn)
    ledger_tx = ledger_conn.transaction(isolation="repeatable_read")
    rag_tx = rag_conn.transaction(isolation="serializable")
    ledger_active = False
    rag_active = False
    rag_committed = False
    try:
        await ledger_tx.start()
        ledger_active = True
        await _configure_transaction(
            ledger_conn,
            lock_timeout_seconds=lock_timeout_seconds,
            statement_timeout_seconds=statement_timeout_seconds,
        )
        await _lock_ledger_proposals(ledger_conn, ledger_schema)
        await _verify_ledger_postcut(ledger_conn, ledger_schema=ledger_schema)

        ledger_state_exists = await _relation_exists(
            ledger_conn, ledger_schema, _LEDGER_STATE
        )
        ledger_manifest_exists = await _relation_exists(
            ledger_conn, ledger_schema, _LEDGER_MANIFEST
        )
        if ledger_state_exists != ledger_manifest_exists:
            raise RagLegacyStateCutoverError("Ledger cutover staging is partial")
        ledger_state = (
            await ledger_conn.fetchrow(
                f"""
                SELECT * FROM {_qualified(ledger_schema, _LEDGER_STATE)}
                WHERE migration_key = $1
                """,
                MIGRATION_KEY,
            )
            if ledger_state_exists
            else None
        )
        ledger_mappings = (
            await _load_staged_mappings(
                ledger_conn,
                schema=ledger_schema,
                relation=_LEDGER_MANIFEST,
            )
            if ledger_manifest_exists
            else []
        )
        if ledger_state_exists and ledger_state is None:
            raise RagLegacyStateCutoverError(
                "Ledger cutover staging lacks its state row"
            )

        documents = await _load_group_documents(
            ledger_conn,
            ledger_schema=ledger_schema,
            group_ids=[mapping.group_id for mapping in ledger_mappings],
        )
        for mapping in ledger_mappings:
            document = documents.get(mapping.group_id)
            if document is None:
                raise RagLegacyStateCutoverError(
                    f"canonical group {mapping.group_id!r} is missing"
                )
            if (
                document.session_id != mapping.session_id
                or document.actor != mapping.actor
            ):
                raise RagLegacyStateCutoverError(
                    f"canonical group {mapping.group_id!r} changed identity"
                )
            _mapped_item(mapping, document)
            if _group_hash(document) != mapping.source_hash:
                raise RagLegacyStateCutoverError(
                    f"canonical group {mapping.group_id!r} changed after prepare"
                )

        await rag_tx.start()
        rag_active = True
        await _configure_transaction(
            rag_conn,
            lock_timeout_seconds=lock_timeout_seconds,
            statement_timeout_seconds=statement_timeout_seconds,
        )
        layout = await _resolve_rag_layout(
            rag_conn,
            data_schema=rag_schema,
            automation_schema=automation_schema,
        )
        await _lock_rag_tables(rag_conn, layout)
        audit = await _audit_row(rag_conn, data_schema=layout.data_schema)
        rag_state = await _load_rag_state(
            rag_conn,
            data_schema=layout.data_schema,
        )
        rag_manifest_exists = await _relation_exists(
            rag_conn, layout.data_schema, _RAG_MANIFEST
        )
        approvals_columns = await _approvals_columns(rag_conn, layout=layout)
        _automation_checksum, legacy_automation_references = await _automation_snapshot(
            rag_conn, layout=layout
        )

        if rag_state is None and not rag_manifest_exists:
            if approvals_columns or legacy_automation_references:
                raise RagLegacyStateCutoverError(
                    "RAG has legacy state but no prepared cutover manifest"
                )
            if ledger_state is not None:
                if audit is None:
                    raise RagLegacyStateCutoverError(
                        "RAG staging disappeared without a completion audit"
                    )
                ledger_checksum = str(ledger_state["manifest_checksum"])
                if str(audit["manifest_checksum"]) != ledger_checksum:
                    raise RagLegacyStateCutoverError(
                        "RAG completion audit does not match Ledger staging"
                    )
                await rag_tx.commit()
                rag_active = False
                rag_committed = True
                await _cleanup_ledger_staging(
                    ledger_conn,
                    ledger_schema=ledger_schema,
                )
                await ledger_tx.commit()
                ledger_active = False
                details = _json_value(audit["details"])
                details = details if isinstance(details, dict) else {}
                return CutoverReport(
                    phase="completed",
                    mapping_count=int(details.get("mapping_count") or 0),
                    conversation_rows=int(details.get("conversation_rows") or 0),
                    short_memory_rows=int(details.get("short_memory_rows") or 0),
                    automation_definitions_rewritten=int(
                        details.get("automation_definitions_rewritten") or 0
                    ),
                    automation_runs_rewritten=int(
                        details.get("automation_runs_rewritten") or 0
                    ),
                    manifest_checksum=ledger_checksum,
                )
            await rag_tx.commit()
            rag_active = False
            rag_committed = True
            await ledger_tx.commit()
            ledger_active = False
            return CutoverReport(
                phase="already_completed",
                mapping_count=0,
                conversation_rows=0,
                short_memory_rows=0,
                manifest_checksum=(
                    str(audit["manifest_checksum"]) if audit is not None else None
                ),
            )

        if rag_state is None or not rag_manifest_exists:
            raise RagLegacyStateCutoverError("RAG cutover staging is partial")
        if ledger_state is None:
            raise RagLegacyStateCutoverError(
                "RAG cutover staging has no guarded Ledger manifest"
            )
        manifest_checksum = str(rag_state["manifest_checksum"])
        if str(ledger_state["manifest_checksum"]) != manifest_checksum:
            raise RagLegacyStateCutoverError(
                "Ledger and RAG cutover state checksums differ"
            )
        rag_mappings = await _load_staged_mappings(
            rag_conn,
            schema=layout.data_schema,
            relation=_RAG_MANIFEST,
        )
        _validate_manifest_pair(
            ledger_mappings,
            rag_mappings,
            expected_checksum=manifest_checksum,
        )
        if int(rag_state["mapping_count"]) != len(rag_mappings) or int(
            ledger_state["mapping_count"]
        ) != len(ledger_mappings):
            raise RagLegacyStateCutoverError("cutover mapping count mismatch")

        rag_snapshot_checksum, counts, existing_group_ids = await _rag_snapshot(
            rag_conn,
            layout=layout,
            mappings=rag_mappings,
            documents=documents,
        )
        if rag_snapshot_checksum != str(rag_state["rag_snapshot_checksum"]):
            raise RagLegacyStateCutoverError(
                "RAG proposal snapshots changed after prepare; "
                "restore the prepared snapshot before retrying finalize"
            )
        if counts["rag_conversations"] != int(rag_state["conversation_rows"]) or counts[
            "rag_memory_short"
        ] != int(rag_state["short_memory_rows"]):
            raise RagLegacyStateCutoverError(
                "RAG staged row counts do not match the verified snapshot"
            )
        automation_snapshot_checksum, _legacy_count = await _automation_snapshot(
            rag_conn,
            layout=layout,
        )
        if automation_snapshot_checksum != str(
            rag_state["automation_snapshot_checksum"]
        ):
            raise RagLegacyStateCutoverError(
                "Automation snapshots changed after prepare; "
                "restore the prepared snapshot before retrying finalize"
            )
        existing_documents = await _validate_referenced_groups(
            ledger_conn,
            ledger_schema=ledger_schema,
            referenced_group_ids=existing_group_ids,
        )
        for group_id, document in existing_documents.items():
            if group_id in documents and _group_hash(document) != _group_hash(
                documents[group_id]
            ):
                raise RagLegacyStateCutoverError(
                    f"proposal group {group_id!r} has conflicting projections"
                )

        projections = await _stage_group_projections(
            rag_conn,
            data_schema=layout.data_schema,
            mappings=rag_mappings,
            documents=documents,
        )
        migrated = await _project_rag_approvals(
            rag_conn,
            layout=layout,
            mappings=rag_mappings,
            projections=projections,
        )
        if (
            migrated["rag_conversations"] != counts["rag_conversations"]
            or migrated["rag_memory_short"] != counts["rag_memory_short"]
        ):
            raise RagLegacyStateCutoverError(
                "RAG proposal projection count does not match the prepared snapshot"
            )
        definitions_rewritten, runs_rewritten = await _rewrite_automation_aliases(
            rag_conn,
            layout=layout,
        )
        await _record_rag_completion_and_drop_legacy(
            rag_conn,
            layout=layout,
            manifest_checksum=manifest_checksum,
            rag_snapshot_checksum=str(rag_state["rag_snapshot_checksum"]),
            automation_snapshot_checksum=str(rag_state["automation_snapshot_checksum"]),
            mapping_count=len(rag_mappings),
            migrated=migrated,
            definitions_rewritten=definitions_rewritten,
            runs_rewritten=runs_rewritten,
        )

        await rag_tx.commit()
        rag_active = False
        rag_committed = True
        await _cleanup_ledger_staging(
            ledger_conn,
            ledger_schema=ledger_schema,
        )
        await ledger_tx.commit()
        ledger_active = False
        return CutoverReport(
            phase="completed",
            mapping_count=len(rag_mappings),
            conversation_rows=migrated["rag_conversations"],
            short_memory_rows=migrated["rag_memory_short"],
            automation_definitions_rewritten=definitions_rewritten,
            automation_runs_rewritten=runs_rewritten,
            manifest_checksum=manifest_checksum,
        )
    except Exception as error:
        if rag_active and not rag_committed:
            await _rollback_with_note(rag_tx, label="RAG", error=error)
        if ledger_active:
            await _rollback_with_note(ledger_tx, label="Ledger", error=error)
        raise


async def inspect_cutover_on_connections(
    ledger_conn: Any,
    rag_conn: Any,
    *,
    ledger_schema: str = "public",
    rag_schema: str | None = None,
    automation_schema: str | None = None,
) -> CutoverStatus:
    """Read the release gate without mutating either database."""

    _quoted(ledger_schema)
    await _assert_distinct_databases(ledger_conn, rag_conn)
    ledger_tx = ledger_conn.transaction(isolation="repeatable_read", readonly=True)
    rag_tx = rag_conn.transaction(isolation="repeatable_read", readonly=True)
    async with ledger_tx, rag_tx:
        await ledger_conn.execute("SET LOCAL row_security = off")
        await rag_conn.execute("SET LOCAL row_security = off")
        layout = await _resolve_rag_layout(
            rag_conn,
            data_schema=rag_schema,
            automation_schema=automation_schema,
        )
        approvals_columns = await _approvals_columns(rag_conn, layout=layout)
        _snapshot, legacy_automation_references = await _automation_snapshot(
            rag_conn,
            layout=layout,
        )
        ledger_state = await _relation_exists(ledger_conn, ledger_schema, _LEDGER_STATE)
        ledger_manifest = await _relation_exists(
            ledger_conn, ledger_schema, _LEDGER_MANIFEST
        )
        rag_state = await _relation_exists(rag_conn, layout.data_schema, _RAG_STATE)
        rag_manifest = await _relation_exists(
            rag_conn, layout.data_schema, _RAG_MANIFEST
        )
        audit = await _audit_row(rag_conn, data_schema=layout.data_schema)
        ledger_revision_applied = await _ledger_revision_is_applied(
            ledger_conn,
            ledger_schema=ledger_schema,
        )
        ledger_legacy_surface_present = await _relation_exists(
            ledger_conn,
            ledger_schema,
            "proposal_legacy_records",
        ) or await _column_exists(
            ledger_conn,
            ledger_schema,
            "proposal_items",
            "legacy_proposal_id",
        )

        ledger_stage = ledger_state and ledger_manifest
        rag_stage = rag_state and rag_manifest
        partial_stage = (ledger_state != ledger_manifest) or (rag_state != rag_manifest)
        if partial_stage or ledger_stage != rag_stage:
            state: Literal["pending", "prepared", "completed", "inconsistent"] = (
                "inconsistent"
            )
        elif ledger_stage and rag_stage:
            state = "prepared"
        elif (
            ledger_revision_applied
            and not ledger_legacy_surface_present
            and not approvals_columns
            and legacy_automation_references == 0
        ):
            state = "completed"
        else:
            state = "pending"
        return CutoverStatus(
            state=state,
            approvals_columns=approvals_columns,
            legacy_automation_references=legacy_automation_references,
            ledger_revision_applied=ledger_revision_applied,
            ledger_legacy_surface_present=ledger_legacy_surface_present,
            ledger_manifest_present=ledger_stage,
            rag_manifest_present=rag_stage,
            audit_present=audit is not None,
        )


def _asyncpg_dsn(dsn: str) -> str:
    return dsn.replace("postgresql+asyncpg://", "postgresql://", 1)


async def _connect(dsn: str, *, statement_cache_size: int | None) -> Any:
    import asyncpg

    kwargs: dict[str, Any] = {}
    if statement_cache_size is not None:
        kwargs["statement_cache_size"] = statement_cache_size
    return await asyncpg.connect(_asyncpg_dsn(dsn), **kwargs)


async def prepare_cutover(
    *,
    ledger_dsn: str,
    rag_dsn: str,
    ledger_schema: str = "public",
    rag_schema: str | None = None,
    automation_schema: str | None = None,
    ledger_statement_cache_size: int | None = None,
    rag_statement_cache_size: int | None = None,
    lock_timeout_seconds: int = 15,
    statement_timeout_seconds: int = 900,
) -> CutoverReport:
    """Open both databases and execute :func:`prepare_cutover_on_connections`."""

    ledger_conn = await _connect(
        ledger_dsn,
        statement_cache_size=ledger_statement_cache_size,
    )
    try:
        rag_conn = await _connect(
            rag_dsn,
            statement_cache_size=rag_statement_cache_size,
        )
        try:
            return await prepare_cutover_on_connections(
                ledger_conn,
                rag_conn,
                ledger_schema=ledger_schema,
                rag_schema=rag_schema,
                automation_schema=automation_schema,
                lock_timeout_seconds=lock_timeout_seconds,
                statement_timeout_seconds=statement_timeout_seconds,
            )
        finally:
            await rag_conn.close()
    finally:
        await ledger_conn.close()


async def finalize_cutover(
    *,
    ledger_dsn: str,
    rag_dsn: str,
    ledger_schema: str = "public",
    rag_schema: str | None = None,
    automation_schema: str | None = None,
    ledger_statement_cache_size: int | None = None,
    rag_statement_cache_size: int | None = None,
    lock_timeout_seconds: int = 15,
    statement_timeout_seconds: int = 900,
) -> CutoverReport:
    """Open both databases and execute :func:`finalize_cutover_on_connections`."""

    ledger_conn = await _connect(
        ledger_dsn,
        statement_cache_size=ledger_statement_cache_size,
    )
    try:
        rag_conn = await _connect(
            rag_dsn,
            statement_cache_size=rag_statement_cache_size,
        )
        try:
            return await finalize_cutover_on_connections(
                ledger_conn,
                rag_conn,
                ledger_schema=ledger_schema,
                rag_schema=rag_schema,
                automation_schema=automation_schema,
                lock_timeout_seconds=lock_timeout_seconds,
                statement_timeout_seconds=statement_timeout_seconds,
            )
        finally:
            await rag_conn.close()
    finally:
        await ledger_conn.close()


async def inspect_cutover(
    *,
    ledger_dsn: str,
    rag_dsn: str,
    ledger_schema: str = "public",
    rag_schema: str | None = None,
    automation_schema: str | None = None,
    ledger_statement_cache_size: int | None = None,
    rag_statement_cache_size: int | None = None,
) -> CutoverStatus:
    ledger_conn = await _connect(
        ledger_dsn,
        statement_cache_size=ledger_statement_cache_size,
    )
    try:
        rag_conn = await _connect(
            rag_dsn,
            statement_cache_size=rag_statement_cache_size,
        )
        try:
            return await inspect_cutover_on_connections(
                ledger_conn,
                rag_conn,
                ledger_schema=ledger_schema,
                rag_schema=rag_schema,
                automation_schema=automation_schema,
            )
        finally:
            await rag_conn.close()
    finally:
        await ledger_conn.close()


__all__ = [
    "CutoverReport",
    "CutoverStatus",
    "ProposalIdentityMapping",
    "RagLegacyStateCutoverError",
    "finalize_cutover",
    "finalize_cutover_on_connections",
    "inspect_cutover",
    "inspect_cutover_on_connections",
    "prepare_cutover",
    "prepare_cutover_on_connections",
]
