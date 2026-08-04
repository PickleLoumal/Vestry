"""Replace legacy CSV review field bags with typed action outcomes.

Revision ID: 20260804_0082
Revises: 20260804_0081
Create Date: 2026-08-04
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260804_0082"
down_revision: str | None = "20260804_0081"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CONTRACT_VERSION = "csv-review-action-v1"


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def _fingerprint(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _entity_id(value: Any) -> str:
    return str(value.get("id") or "").strip() if isinstance(value, dict) else ""


def _account_reference(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not _entity_id(value):
        return None
    currency = str(value.get("currency") or "").strip().upper()
    if len(currency) != 3:
        return None
    return {
        "reference_kind": "existing_account",
        "id": _entity_id(value),
        "name": str(value.get("name") or _entity_id(value)),
        "currency": currency,
    }


def _category_reference(
    value: Any,
    *,
    transaction_type: str,
) -> dict[str, Any] | None:
    if not isinstance(value, dict) or not _entity_id(value):
        return None
    name = str(value.get("name") or _entity_id(value))
    raw_path = value.get("path")
    path = (
        [str(part) for part in raw_path if str(part).strip()]
        if isinstance(raw_path, list)
        else [name]
    )
    return {
        "reference_kind": "existing_category",
        "id": _entity_id(value),
        "name": name,
        "path": path or [name],
        "transaction_type": transaction_type,
    }


def _legacy_action(
    *,
    field: str,
    checklist_id: str,
    proposed_value: Any,
    normalized_data: dict[str, Any],
) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None]:
    transaction_type = str(
        normalized_data.get("transaction_type") or "expense"
    ).strip()
    if transaction_type not in {"expense", "income", "transfer"}:
        transaction_type = "expense"
    if field == "account":
        reference = _account_reference(proposed_value)
        if reference is not None:
            return (
                "source_account_currency",
                {
                    "kind": "classify_row",
                    "transaction_type": transaction_type,
                    "source_account": reference,
                },
                None,
            )
    if field == "type":
        value = (
            str(proposed_value.get("value") or "").strip()
            if isinstance(proposed_value, dict)
            else str(proposed_value or "").strip()
        )
        if value in {"expense", "income", "transfer"}:
            return (
                "type_semantic",
                {"kind": "classify_row", "transaction_type": value},
                None,
            )
    if field == "category":
        category_type = str(
            (proposed_value or {}).get("type") or transaction_type
        ).strip()
        if category_type not in {"expense", "income"}:
            category_type = "expense"
        reference = _category_reference(
            proposed_value,
            transaction_type=category_type,
        )
        if reference is not None:
            return (
                "category",
                {
                    "kind": "classify_row",
                    "transaction_type": category_type,
                    "category": reference,
                },
                None,
            )
    if field == "destination":
        reference = _account_reference(proposed_value)
        if reference is not None:
            return (
                "transfer_relationship",
                {
                    "kind": "classify_row",
                    "transaction_type": "transfer",
                    "destination_account": reference,
                },
                None,
            )
    if field == "fx" and checklist_id == "settlement_confirmation":
        amount = normalized_data.get("settled_amount")
        currency = str(
            normalized_data.get("settled_currency") or ""
        ).strip().upper()
        if amount not in (None, "") and len(currency) == 3:
            return (
                "fx_settlement",
                {
                    "kind": "set_settlement",
                    "settled_amount": str(amount),
                    "settled_currency": currency,
                    "confirmed": True,
                },
                None,
            )
    review_field = field or checklist_id or "review"
    return (
        "unsupported_review_capability",
        None,
        {
            "reason_code": "unsupported_review_capability",
            "fields": [review_field],
            "prompt": "Review this value using the current CSV action contract.",
        },
    )


def _migrate_legacy_items(connection: sa.Connection) -> None:
    legacy_items = connection.execute(
        sa.text(
            """
            SELECT item.id, item.run_id, item.session_id, item.row_id,
                   item.owner_user_id, item.field, item.checklist_id,
                   item.proposed_value, item.source, item.status,
                   run.base_session_version,
                   session.mapping, session.account_matches,
                   session.category_matches,
                   row.row_number, row.raw_data, row.normalized_data,
                   row.decision, row.issues, row.duplicate, row.relationship,
                   row.fingerprint, row.transaction_id
            FROM csv_review_resolution_items AS item
            JOIN csv_review_resolution_runs AS run ON run.id = item.run_id
            JOIN csv_import_sessions AS session ON session.id = item.session_id
            JOIN csv_import_rows AS row
              ON row.id = item.row_id AND row.session_id = item.session_id
            ORDER BY item.created_at, item.id
            """
        )
    ).mappings()
    update_item = sa.text(
        """
        UPDATE csv_review_resolution_items
        SET capability_id = :capability_id,
            scope = CAST(:scope AS jsonb),
            action = CAST(:action AS jsonb),
            required_input = CAST(:required_input AS jsonb),
            source = :source,
            status = :status,
            basis_fingerprint = :basis_fingerprint,
            basis_snapshot = CAST(:basis_snapshot AS jsonb),
            contract_version = :contract_version,
            idempotency_key = :idempotency_key
        WHERE id = :item_id
        """
    )
    for item in legacy_items:
        normalized_data = dict(item["normalized_data"] or {})
        capability_id, action, required_input = _legacy_action(
            field=str(item["field"] or ""),
            checklist_id=str(item["checklist_id"] or ""),
            proposed_value=item["proposed_value"],
            normalized_data=normalized_data,
        )
        row_snapshot = {
            "id": str(item["row_id"]),
            "row_number": int(item["row_number"]),
            "raw_data": dict(item["raw_data"] or {}),
            "normalized_data": normalized_data,
            "decision": str(item["decision"]),
            "issues": list(item["issues"] or []),
            "duplicate": item["duplicate"],
            "relationship": item["relationship"],
            "source_fingerprint": item["fingerprint"],
            "transaction_id": (
                str(item["transaction_id"]) if item["transaction_id"] else None
            ),
        }
        basis_snapshot = {
            "session_version": int(item["base_session_version"]),
            "mapping": dict(item["mapping"] or {}),
            "catalog": {
                "accounts": list(item["account_matches"] or []),
                "categories": list(item["category_matches"] or []),
            },
            "ledger_entities": {"accounts": [], "categories": []},
            "rows": [row_snapshot],
            "target": {"capability_id": capability_id},
        }
        status = str(item["status"] or "resolved")
        if required_input is not None and status in {"resolved", "accepted"}:
            status = "needs_user"
        source = (
            "deterministic"
            if str(item["source"] or "") == "deterministic"
            else "resolution_agent"
        )
        connection.execute(
            update_item,
            {
                "item_id": item["id"],
                "capability_id": capability_id,
                "scope": _canonical_json(
                    {
                        "kind": "row",
                        "row_ids": [str(item["row_id"])],
                        "target_id": None,
                    }
                ),
                "action": _canonical_json(action) if action is not None else None,
                "required_input": (
                    _canonical_json(required_input)
                    if required_input is not None
                    else None
                ),
                "source": source,
                "status": status,
                "basis_fingerprint": _fingerprint(basis_snapshot),
                "basis_snapshot": _canonical_json(basis_snapshot),
                "contract_version": _CONTRACT_VERSION,
                "idempotency_key": f"legacy:{item['id']}",
            },
        )


def upgrade() -> None:
    op.add_column(
        "csv_review_resolution_runs",
        sa.Column("provider_mode", sa.String(length=32), nullable=True),
    )
    op.execute(
        """
        UPDATE csv_review_resolution_runs
        SET provider = COALESCE(NULLIF(btrim(provider), ''), 'retired'),
            model = COALESCE(NULLIF(btrim(model), ''), 'retired'),
            provider_mode = COALESCE(provider_mode, 'retired'),
            prompt_version = COALESCE(
                NULLIF(btrim(prompt_version), ''),
                'retired'
            )
        """
    )
    for column in ("provider", "model", "provider_mode", "prompt_version"):
        op.alter_column("csv_review_resolution_runs", column, nullable=False)
    op.add_column(
        "csv_review_resolution_runs",
        sa.Column(
            "stage",
            sa.String(length=32),
            nullable=False,
            server_default="queued",
        ),
    )
    op.create_check_constraint(
        "ck_csv_review_resolution_runs_stage",
        "csv_review_resolution_runs",
        "stage IN ('queued', 'routing', 'model', 'persisting', 'ready', "
        "'failed', 'transport_failed')",
    )
    op.create_check_constraint(
        "ck_csv_review_resolution_runs_status",
        "csv_review_resolution_runs",
        "status IN ('queued', 'working', 'ready', 'failed')",
    )
    op.create_check_constraint(
        "ck_csv_review_resolution_runs_pinned_model",
        "csv_review_resolution_runs",
        "char_length(btrim(provider)) > 0 "
        "AND char_length(btrim(model)) > 0 "
        "AND char_length(btrim(provider_mode)) > 0 "
        "AND char_length(btrim(prompt_version)) > 0",
    )
    op.add_column(
        "csv_review_resolution_runs",
        sa.Column("lease_owner", sa.String(length=255), nullable=True),
    )
    op.add_column(
        "csv_review_resolution_runs",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "csv_review_resolution_runs",
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "csv_review_resolution_runs",
        sa.Column(
            "resolution_status_counts",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.create_check_constraint(
        "ck_csv_review_resolution_runs_resolution_counts",
        "csv_review_resolution_runs",
        "jsonb_typeof(resolution_status_counts) = 'object'",
    )

    op.add_column(
        "csv_review_resolution_items",
        sa.Column("capability_id", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "csv_review_resolution_items",
        sa.Column("scope", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "csv_review_resolution_items",
        sa.Column("action", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "csv_review_resolution_items",
        sa.Column("required_input", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "csv_review_resolution_items",
        sa.Column("basis_snapshot", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "csv_review_resolution_items",
        sa.Column("contract_version", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "csv_review_resolution_items",
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
    )
    op.alter_column(
        "csv_review_resolution_items",
        "row_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )

    # Translate the persisted draft proposals in place.  Accepted items are
    # user decisions and resolved items remain actionable; neither may be
    # discarded merely because the storage contract became typed.
    _migrate_legacy_items(op.get_bind())
    op.execute(
        """
        UPDATE csv_review_resolution_rows
        SET status = 'failed'
        WHERE run_id IN (
            SELECT id FROM csv_review_resolution_runs
            WHERE status IN ('queued', 'working')
        )
        """
    )
    op.execute(
        """
        UPDATE csv_import_rows AS row
        SET ai_resolution_status = 'unprocessed',
            ai_resolution_run_id = NULL
        FROM csv_review_resolution_runs AS run
        WHERE row.ai_resolution_run_id = run.id
          AND run.status IN ('queued', 'working')
        """
    )
    op.execute(
        """
        UPDATE csv_review_resolution_runs
        SET status = 'failed',
            stage = 'failed',
            error = 'This resolution used the retired review proposal contract; run it again.'
        WHERE status IN ('queued', 'working')
        """
    )
    op.execute(
        """
        UPDATE csv_review_resolution_runs
        SET stage = CASE status
            WHEN 'ready' THEN 'ready'
            WHEN 'failed' THEN 'failed'
            ELSE stage
        END
        WHERE status IN ('ready', 'failed')
        """
    )
    op.execute(
        """
        UPDATE csv_review_resolution_runs AS run
        SET resolution_status_counts = COALESCE(
            (
                SELECT jsonb_object_agg(status_counts.status, status_counts.total)
                FROM (
                    SELECT status, count(*) AS total
                    FROM csv_review_resolution_rows
                    WHERE run_id = run.id
                    GROUP BY status
                ) AS status_counts
            ),
            '{}'::jsonb
        )
        """
    )

    op.alter_column(
        "csv_review_resolution_runs",
        "stage",
        existing_type=sa.String(length=32),
        server_default=None,
    )
    op.alter_column(
        "csv_review_resolution_runs",
        "resolution_status_counts",
        existing_type=postgresql.JSONB(),
        server_default=None,
    )

    for column in (
        "capability_id",
        "scope",
        "basis_snapshot",
        "contract_version",
        "idempotency_key",
    ):
        op.alter_column("csv_review_resolution_items", column, nullable=False)

    op.create_check_constraint(
        "ck_csv_review_resolution_items_outcome",
        "csv_review_resolution_items",
        "(action IS NOT NULL) <> (required_input IS NOT NULL)",
    )
    op.create_check_constraint(
        "ck_csv_review_resolution_items_source",
        "csv_review_resolution_items",
        "source IN ('deterministic', 'resolution_agent')",
    )
    op.create_check_constraint(
        "ck_csv_review_resolution_items_status",
        "csv_review_resolution_items",
        "status IN ('resolved', 'needs_user', 'accepted', 'rejected', 'stale')",
    )
    op.create_check_constraint(
        "ck_csv_review_resolution_items_contract_version",
        "csv_review_resolution_items",
        "contract_version = 'csv-review-action-v1'",
    )
    op.create_check_constraint(
        "ck_csv_review_resolution_items_capability",
        "csv_review_resolution_items",
        "capability_id IN ("
        "'mapping_parser', 'source_account_currency', 'type_semantic', "
        "'category', 'transfer_relationship', 'fx_settlement', "
        "'duplicate', 'recurring', 'ledger_precision', "
        "'unsupported_review_capability')",
    )
    op.create_check_constraint(
        "ck_csv_review_resolution_items_scope_row",
        "csv_review_resolution_items",
        "jsonb_typeof(scope) = 'object' AND scope ? 'kind' "
        "AND jsonb_typeof(scope->'kind') = 'string' AND "
        "((scope->>'kind' = 'session' AND row_id IS NULL) OR "
        "(scope->>'kind' IN ('row', 'row_group', 'duplicate_match', "
        "'recurring_candidate') AND row_id IS NOT NULL))",
    )
    op.create_check_constraint(
        "ck_csv_review_resolution_items_action_kind",
        "csv_review_resolution_items",
        "action IS NULL OR (jsonb_typeof(action) = 'object' "
        "AND action ? 'kind' "
        "AND jsonb_typeof(action->'kind') = 'string' "
        "AND action->>'kind' IN ("
        "'classify_row', 'set_disposition', 'set_currency', 'set_settlement', "
        "'decide_duplicate', 'review_recurring', 'update_mapping', "
        "'confirm_entities'))",
    )
    op.create_check_constraint(
        "ck_csv_review_resolution_items_required_input_shape",
        "csv_review_resolution_items",
        "required_input IS NULL OR ("
        "jsonb_typeof(required_input) = 'object' "
        "AND required_input ? 'reason_code' "
        "AND jsonb_typeof(required_input->'reason_code') = 'string' "
        "AND required_input ? 'fields' "
        "AND jsonb_typeof(required_input->'fields') = 'array' "
        "AND required_input ? 'prompt' "
        "AND jsonb_typeof(required_input->'prompt') = 'string')",
    )
    op.create_foreign_key(
        "fk_csv_review_resolution_items_run_identity",
        "csv_review_resolution_items",
        "csv_review_resolution_runs",
        ["run_id", "session_id", "owner_user_id"],
        ["id", "session_id", "owner_user_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_csv_review_resolution_items_row_identity",
        "csv_review_resolution_items",
        "csv_import_rows",
        ["row_id", "session_id"],
        ["id", "session_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_csv_review_resolution_items_run_row_identity",
        "csv_review_resolution_items",
        "csv_review_resolution_rows",
        ["run_id", "row_id"],
        ["run_id", "row_id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint(
        "uq_csv_review_resolution_items_idempotency",
        "csv_review_resolution_items",
        ["run_id", "idempotency_key"],
    )
    op.drop_column("csv_review_resolution_items", "proposed_value")
    op.drop_column("csv_review_resolution_items", "field")
    op.drop_column("csv_review_resolution_items", "checklist_id")


def downgrade() -> None:
    raise RuntimeError(
        "The retired CSV review proposal contract cannot be restored safely"
    )
