from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util.pyfiles import load_python_file
from pydantic import ValidationError
from sqlalchemy import CheckConstraint, ForeignKeyConstraint

from vestry.imports.contracts import (
    CsvReviewResolutionItem,
    CsvReviewResolutionItemStatus,
    CsvReviewResolutionRun,
    CsvReviewResolutionRunStatus,
    csv_review_resolution_selection_hash,
)
from vestry.imports.models import (
    CsvReviewResolutionItemModel,
    CsvReviewResolutionRunModel,
)
from vestry.imports.review_actions import (
    CSV_REVIEW_ACTION_CONTRACT_VERSION,
    ClassifyRowAction,
    ConfirmEntitiesAction,
    EntityAssignment,
    InstallmentRecurringReviewDetails,
    PendingAccountReference,
    ReviewBasis,
    ReviewInstallmentRecurringAction,
    ReviewNotRecurringAction,
    ReviewRequiredInput,
    ReviewScope,
    ReviewSubscriptionRecurringAction,
    SetCurrencyAction,
    SubscriptionRecurringReviewDetails,
    parse_csv_review_action,
)
from vestry.presentation.schemas.csv_imports import (
    CsvReviewResolutionItemResponse,
    CsvReviewResolutionRunResponse,
)

ROOT = Path(__file__).resolve().parents[1]
MIGRATION = ROOT / "alembic/versions/20260804_0082_csv_review_action_contract.py"
RUN_ID = UUID("00000000-0000-0000-0000-000000000821")
SESSION_ID = UUID("00000000-0000-0000-0000-000000000822")
ROW_ID = UUID("00000000-0000-0000-0000-000000000823")


def _item_kwargs() -> dict[str, object]:
    recorded_at = datetime(2026, 8, 4, 9, 0, tzinfo=UTC)
    return {
        "id": UUID("00000000-0000-0000-0000-000000000824"),
        "run_id": RUN_ID,
        "session_id": SESSION_ID,
        "row_id": ROW_ID,
        "capability_id": "source_account_currency",
        "scope": ReviewScope(kind="row", row_ids=(ROW_ID,), target_id=None),
        "action": SetCurrencyAction(kind="set_currency", currency="USD"),
        "required_input": None,
        "source": "deterministic",
        "confidence": 1.0,
        "evidence": "The source file declares USD.",
        "basis": ReviewBasis(fingerprint="basis", snapshot={"currency": "USD"}),
        "contract_version": CSV_REVIEW_ACTION_CONTRACT_VERSION,
        "idempotency_key": "currency:row",
        "atomic_group_id": None,
        "status": CsvReviewResolutionItemStatus.RESOLVED,
        "created_at": recorded_at,
        "updated_at": recorded_at,
    }


def _run_kwargs() -> dict[str, object]:
    recorded_at = datetime(2026, 8, 4, 9, 0, tzinfo=UTC)
    return {
        "id": RUN_ID,
        "session_id": SESSION_ID,
        "owner_user_id": "owner-1",
        "base_session_version": 7,
        "selection_hash": "selection-hash",
        "selected_row_ids": (ROW_ID,),
        "status": CsvReviewResolutionRunStatus.READY,
        "provider": "deepseek",
        "model": "deepseek-v4",
        "provider_mode": "responses",
        "prompt_version": "csv-review-v1",
        "stage": "ready",
        "row_statuses": {str(ROW_ID): "ready"},
        "resolution_status_counts": {"ready": 1},
        "token_usage": {},
        "task_id": "task-1",
        "error": None,
        "created_at": recorded_at,
        "updated_at": recorded_at,
    }


def test_domain_and_api_reject_unknown_or_ambiguous_outcome_contracts() -> None:
    valid = _item_kwargs()

    with pytest.raises(ValueError, match="Unsupported CSV review action contract"):
        CsvReviewResolutionItem(
            **(valid | {"contract_version": "csv-review-action-v2"})
        )

    with pytest.raises(ValueError, match="exactly one action or required input"):
        CsvReviewResolutionItem(
            **(
                valid
                | {
                    "required_input": ReviewRequiredInput(
                        reason_code="currency_missing",
                        fields=("currency",),
                        prompt="Choose a currency.",
                    )
                }
            )
        )

    with pytest.raises(TypeError, match="constructed as typed action models"):
        CsvReviewResolutionItem(
            **(
                valid
                | {
                    "action": {
                        "kind": "set_currency",
                        "currency": "USD",
                    }
                }
            )
        )

    item = CsvReviewResolutionItem(**valid)
    payload = CsvReviewResolutionItemResponse.from_domain(item).model_dump()
    with pytest.raises(ValidationError):
        CsvReviewResolutionItemResponse.model_validate(
            payload | {"contract_version": "csv-review-action-v2"}
        )
    with pytest.raises(ValidationError):
        CsvReviewResolutionItemResponse.model_validate(payload | {"field": "currency"})
    with pytest.raises(ValidationError):
        CsvReviewResolutionItemResponse.model_validate(
            payload | {"action": {"kind": "set_currency"}}
        )


def test_entity_references_are_discriminated_and_pending_is_proposal_only() -> None:
    pending = PendingAccountReference(
        reference_kind="pending_account",
        proposal_key="account-wallet",
        name="Wallet",
        currency="cny",
        account_type="asset",
    )
    action = ConfirmEntitiesAction(
        kind="confirm_entities",
        entity_kind="account",
        assignments=(
            EntityAssignment(
                row_id=ROW_ID,
                field="account",
                source_value="Wallet",
                entity=pending,
            ),
        ),
    )

    parsed = parse_csv_review_action(action.model_dump(mode="json"))

    assert isinstance(parsed, ConfirmEntitiesAction)
    assert isinstance(parsed.assignments[0].entity, PendingAccountReference)
    assert parsed.assignments[0].entity.currency == "CNY"
    with pytest.raises(ValidationError, match="reference_kind"):
        parse_csv_review_action(
            {
                **action.model_dump(mode="json"),
                "assignments": [
                    {
                        **action.assignments[0].model_dump(mode="json"),
                        "entity": {
                            "proposal_key": "account-wallet",
                            "name": "Wallet",
                            "currency": "CNY",
                            "account_type": "asset",
                        },
                    }
                ],
            }
        )
    with pytest.raises(ValidationError):
        ClassifyRowAction.model_validate(
            {
                "kind": "classify_row",
                "transaction_type": "expense",
                "source_account": pending.model_dump(mode="json"),
            }
        )


def test_recurring_actions_use_exact_branch_contracts_and_decimal_strings() -> None:
    subscription = parse_csv_review_action(
        {
            "kind": "review_recurring",
            "candidate_id": "recurring-subscription",
            "classification": "subscription",
            "details": {
                "name": "Cloud storage",
                "currency": "HKD",
                "amount": "19.990",
                "schedule": {
                    "frequency": "monthly",
                    "effective_from": "2026-04-01",
                    "timezone": "Asia/Hong_Kong",
                    "day_mode": "day_of_month",
                    "day_of_month": 1,
                },
            },
            "confirmed_fields": ["recurring_type", "schedule"],
        }
    )
    installment = parse_csv_review_action(
        {
            "kind": "review_recurring",
            "candidate_id": "recurring-installment",
            "classification": "installment",
            "details": {
                "name": "Laptop plan",
                "currency": "CNY",
                "frequency": "monthly",
                "amount_basis": "repayment_total",
                "amount": "5187.72",
                "fee_basis": "total",
                "fee_amount": "188.72",
                "installments_total": 12,
                "installments_paid": 3,
                "start_date": "2026-01-12",
            },
            "confirmed_fields": [
                "recurring_type",
                "frequency",
                "amount_basis",
                "amount",
                "fee_basis",
                "fee_amount",
                "installments_total",
                "installments_paid",
            ],
        }
    )
    not_recurring = parse_csv_review_action(
        {
            "kind": "review_recurring",
            "candidate_id": "recurring-no",
            "classification": "not_recurring",
            "details": {},
            "confirmed_fields": ["recurring_type"],
        }
    )

    assert isinstance(subscription, ReviewSubscriptionRecurringAction)
    assert isinstance(installment, ReviewInstallmentRecurringAction)
    assert isinstance(not_recurring, ReviewNotRecurringAction)
    assert installment.details.amount == "5187.72"

    invalid_payloads = [
        {
            **installment.model_dump(mode="json"),
            "confirmed_fields": ["recurring_type", "recurring_type"],
        },
        {
            **installment.model_dump(mode="json"),
            "confirmed_fields": ["recurring_type", "installment_amount"],
        },
        {
            **installment.model_dump(mode="json"),
            "details": {
                **installment.details.model_dump(mode="json"),
                "amount": 5187.72,
            },
        },
        {
            **installment.model_dump(mode="json"),
            "details": {
                **installment.details.model_dump(mode="json"),
                "installment_amount": "432.31",
            },
        },
        {
            **subscription.model_dump(mode="json"),
            "confirmed_fields": ["recurring_type", "frequency"],
        },
    ]
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            parse_csv_review_action(payload)


def test_recurring_detail_serialization_schema_remains_closed_and_typed() -> None:
    expected = {
        SubscriptionRecurringReviewDetails: {
            "name",
            "currency",
            "amount",
            "schedule",
        },
        InstallmentRecurringReviewDetails: {
            "name",
            "currency",
            "frequency",
            "amount_basis",
            "amount",
            "fee_basis",
            "fee_amount",
            "installments_total",
            "installments_paid",
            "start_date",
        },
    }

    for details_model, properties in expected.items():
        schema = details_model.model_json_schema(mode="serialization")
        assert schema["additionalProperties"] is False
        assert set(schema["properties"]) == properties
        assert details_model().model_dump(mode="json") == {}


@pytest.mark.parametrize(
    ("scope", "row_id"),
    [
        (ReviewScope(kind="session", row_ids=(), target_id=None), ROW_ID),
        (ReviewScope(kind="row", row_ids=(ROW_ID,), target_id=None), None),
    ],
)
def test_domain_rejects_scope_row_identity_mismatches(
    scope: ReviewScope,
    row_id: UUID | None,
) -> None:
    with pytest.raises(ValueError, match="Session review outcomes"):
        CsvReviewResolutionItem(**(_item_kwargs() | {"scope": scope, "row_id": row_id}))


def test_domain_and_api_require_a_pinned_model_identity() -> None:
    with pytest.raises(ValueError, match="require pinned model fields: model"):
        CsvReviewResolutionRun(**(_run_kwargs() | {"model": " "}))

    run = CsvReviewResolutionRun(**_run_kwargs())
    payload = CsvReviewResolutionRunResponse.from_domain(run).model_dump()
    with pytest.raises(ValidationError, match="must not be blank"):
        CsvReviewResolutionRunResponse.model_validate(payload | {"provider_mode": ""})

    hash_arguments = {
        "session_id": SESSION_ID,
        "version": 7,
        "row_ids": (ROW_ID,),
        "provider": "deepseek",
        "model": "deepseek-v4",
        "provider_mode": "responses",
        "prompt_version": "csv-review-v1",
    }
    pinned_hash = csv_review_resolution_selection_hash(**hash_arguments)
    assert pinned_hash != csv_review_resolution_selection_hash(
        **(hash_arguments | {"provider_mode": "chat_completions"})
    )
    assert pinned_hash != csv_review_resolution_selection_hash(
        **(hash_arguments | {"prompt_version": "csv-review-v2"})
    )


def test_model_metadata_matches_the_v1_persistence_contract() -> None:
    run_columns = CsvReviewResolutionRunModel.__table__.columns
    for name in (
        "selection_hash",
        "provider",
        "model",
        "provider_mode",
        "prompt_version",
        "stage",
    ):
        assert run_columns[name].nullable is False
    assert run_columns["resolution_status_counts"].nullable is False
    for name in ("lease_owner", "lease_expires_at", "heartbeat_at"):
        assert run_columns[name].nullable is True

    item_columns = CsvReviewResolutionItemModel.__table__.columns
    assert {"checklist_id", "field", "proposed_value"}.isdisjoint(item_columns.keys())
    assert item_columns["row_id"].nullable is True
    assert item_columns["action"].nullable is True
    assert item_columns["required_input"].nullable is True
    assert item_columns["action"].type.none_as_null is True
    assert item_columns["required_input"].type.none_as_null is True
    for name in (
        "capability_id",
        "scope",
        "basis_snapshot",
        "contract_version",
        "idempotency_key",
    ):
        assert item_columns[name].nullable is False

    checks = {
        constraint.name: str(constraint.sqltext)
        for constraint in CsvReviewResolutionItemModel.__table__.constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert checks["ck_csv_review_resolution_items_outcome"] == (
        "(action IS NOT NULL) <> (required_input IS NOT NULL)"
    )
    assert "scope ? 'kind'" in checks["ck_csv_review_resolution_items_scope_row"]
    assert (
        "jsonb_typeof(scope->'kind') = 'string'"
        in checks["ck_csv_review_resolution_items_scope_row"]
    )
    assert (
        "jsonb_typeof(action->'kind') = 'string'"
        in checks["ck_csv_review_resolution_items_action_kind"]
    )
    assert checks["ck_csv_review_resolution_items_contract_version"] == (
        "contract_version = 'csv-review-action-v1'"
    )

    foreign_keys = {
        constraint.name: (
            tuple(column.name for column in constraint.columns),
            tuple(element.target_fullname for element in constraint.elements),
        )
        for constraint in CsvReviewResolutionItemModel.__table__.constraints
        if isinstance(constraint, ForeignKeyConstraint) and constraint.name
    }
    assert foreign_keys["fk_csv_review_resolution_items_run_identity"] == (
        ("run_id", "session_id", "owner_user_id"),
        (
            "csv_review_resolution_runs.id",
            "csv_review_resolution_runs.session_id",
            "csv_review_resolution_runs.owner_user_id",
        ),
    )
    assert foreign_keys["fk_csv_review_resolution_items_row_identity"] == (
        ("row_id", "session_id"),
        ("csv_import_rows.id", "csv_import_rows.session_id"),
    )
    assert foreign_keys["fk_csv_review_resolution_items_run_row_identity"] == (
        ("run_id", "row_id"),
        (
            "csv_review_resolution_rows.run_id",
            "csv_review_resolution_rows.row_id",
        ),
    )


def test_migration_is_the_single_forward_only_head_and_matches_model_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alembic_config = Config(str(ROOT / "alembic.ini"))
    scripts = ScriptDirectory.from_config(alembic_config)
    assert scripts.get_heads() == ["20260805_0083"]

    migration = load_python_file(MIGRATION.parent, MIGRATION.name)
    assert migration.down_revision == "20260804_0081"

    added_columns: list[tuple[str, str, bool]] = []
    dropped_columns: list[tuple[str, str]] = []
    altered_columns: list[tuple[str, str, dict[str, object]]] = []
    checks: dict[str, str] = {}
    foreign_keys: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {}
    unique_constraints: dict[str, tuple[str, ...]] = {}
    executed_sql: list[str] = []
    empty_legacy_rows = SimpleNamespace(mappings=lambda: ())
    migration_connection = SimpleNamespace(
        execute=lambda statement, *_args, **_kwargs: (
            executed_sql.append(str(statement)) or empty_legacy_rows
        )
    )
    recorder = SimpleNamespace(
        get_bind=lambda: migration_connection,
        add_column=lambda table, column: added_columns.append(
            (table, column.name, column.nullable)
        ),
        alter_column=lambda table, column, **kwargs: altered_columns.append(
            (table, column, kwargs)
        ),
        create_check_constraint=lambda name, _table, condition: checks.__setitem__(
            name, condition
        ),
        create_foreign_key=lambda name, _source, _target, local, remote, **_kwargs: (
            foreign_keys.__setitem__(name, (tuple(local), tuple(remote)))
        ),
        create_unique_constraint=lambda name, _table, columns: (
            unique_constraints.__setitem__(name, tuple(columns))
        ),
        drop_column=lambda table, column: dropped_columns.append((table, column)),
        execute=lambda statement: executed_sql.append(str(statement)),
    )
    monkeypatch.setattr(migration, "op", recorder)
    migration.upgrade()

    assert set(added_columns) == {
        ("csv_review_resolution_runs", "provider_mode", True),
        ("csv_review_resolution_runs", "stage", False),
        ("csv_review_resolution_runs", "lease_owner", True),
        ("csv_review_resolution_runs", "lease_expires_at", True),
        ("csv_review_resolution_runs", "heartbeat_at", True),
        ("csv_review_resolution_runs", "resolution_status_counts", False),
        ("csv_review_resolution_items", "capability_id", True),
        ("csv_review_resolution_items", "scope", True),
        ("csv_review_resolution_items", "action", True),
        ("csv_review_resolution_items", "required_input", True),
        ("csv_review_resolution_items", "basis_snapshot", True),
        ("csv_review_resolution_items", "contract_version", True),
        ("csv_review_resolution_items", "idempotency_key", True),
    }
    assert dropped_columns == [
        ("csv_review_resolution_items", "proposed_value"),
        ("csv_review_resolution_items", "field"),
        ("csv_review_resolution_items", "checklist_id"),
    ]
    assert foreign_keys == {
        "fk_csv_review_resolution_items_run_identity": (
            ("run_id", "session_id", "owner_user_id"),
            ("id", "session_id", "owner_user_id"),
        ),
        "fk_csv_review_resolution_items_row_identity": (
            ("row_id", "session_id"),
            ("id", "session_id"),
        ),
        "fk_csv_review_resolution_items_run_row_identity": (
            ("run_id", "row_id"),
            ("run_id", "row_id"),
        ),
    }
    assert unique_constraints == {
        "uq_csv_review_resolution_items_idempotency": (
            "run_id",
            "idempotency_key",
        )
    }

    non_null_alters = {
        (table, column)
        for table, column, kwargs in altered_columns
        if kwargs.get("nullable") is False
    }
    assert non_null_alters == {
        ("csv_review_resolution_runs", "provider"),
        ("csv_review_resolution_runs", "model"),
        ("csv_review_resolution_runs", "provider_mode"),
        ("csv_review_resolution_runs", "prompt_version"),
        ("csv_review_resolution_items", "capability_id"),
        ("csv_review_resolution_items", "scope"),
        ("csv_review_resolution_items", "basis_snapshot"),
        ("csv_review_resolution_items", "contract_version"),
        ("csv_review_resolution_items", "idempotency_key"),
    }
    assert any(
        table == "csv_review_resolution_items"
        and column == "row_id"
        and kwargs.get("nullable") is True
        for table, column, kwargs in altered_columns
    )

    model_checks = {
        constraint.name: str(constraint.sqltext)
        for table in (
            CsvReviewResolutionRunModel.__table__,
            CsvReviewResolutionItemModel.__table__,
        )
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
    }
    for name, condition in checks.items():
        assert model_checks[name] == condition

    sql = "\n".join(executed_sql)
    assert "WHERE status IN ('queued', 'working')" in sql
    assert "WHERE status IN ('ready', 'failed')" in sql
    assert "SET status = 'failed'" in sql
    assert "stage = 'failed'" in sql
    assert "resolution_status_counts" in sql
    assert "DELETE FROM csv_review_resolution_items" not in sql
    assert "legacy_contract_retired" not in sql

    cleared_defaults = {
        (table, column)
        for table, column, kwargs in altered_columns
        if kwargs.get("server_default", ...) is None
    }
    assert cleared_defaults == {
        ("csv_review_resolution_runs", "stage"),
        ("csv_review_resolution_runs", "resolution_status_counts"),
    }

    with pytest.raises(RuntimeError, match="cannot be restored safely"):
        migration.downgrade()
