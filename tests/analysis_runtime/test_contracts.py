from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from vestry.analysis_runtime import (
    AnalysisArtifact,
    AnalysisDataBinding,
    AnalysisDataFile,
    AnalysisExecRequest,
    AnalysisExecutionReceipt,
    AnalysisExecutionResult,
    AnalysisStructuredOutput,
    AnalysisValue,
    AnalysisWorkspaceScope,
    analysis_data_manifest_sha256,
    analysis_published_output_sha256,
    analysis_runtime_fingerprint,
    analysis_workspace_manifest_sha256,
)
from vestry.analysis_runtime.contracts import (
    analysis_request_hash,
    materialize_analysis_values,
    sha256_hex,
)


def test_long_nested_paths_survive_analysis_and_chat_wire_round_trips() -> None:
    from vestry.presentation.schemas.ws import ChatAttachmentReferenceModel

    path = "segment/" * 80 + "data.json"
    data = AnalysisDataFile.from_json(
        source_id="long-path", relative_path=path, data={"amount": "42"}
    )
    binding = AnalysisDataBinding.from_data_file(data)
    assert binding.relative_path == path
    request = AnalysisExecRequest(
        workspace_scope=AnalysisWorkspaceScope.create(
            workspace_id="workspace",
            session_scope_id="session",
            ledger_scope_id="ledger",
        ),
        command="pwd",
        workdir="segment/" * 80,
        data_files=(data,),
    )
    assert AnalysisExecRequest.model_validate_json(request.model_dump_json()) == request
    attachment = ChatAttachmentReferenceModel.model_validate(
        {
            "id": "long-path",
            "name": "data.json",
            "mediaType": data.media_type,
            "sourceId": data.source_id,
            "relativePath": path,
            "sha256": data.sha256,
            "byteLength": data.byte_length,
            "contentHref": "/artifacts/long-path",
        }
    )
    assert attachment.model_dump(by_alias=True)["relativePath"] == path


@pytest.mark.parametrize("expression", ["charge * 2", "2 * charge", "charge / 0.5"])
@pytest.mark.parametrize("unit_fields", [{}, {"currency": "HKD"}, {"unit": "HKD"}])
def test_derived_measure_is_owned_by_the_source_expression(
    expression, unit_fields
) -> None:
    data = AnalysisDataFile.from_json(
        source_id="subscription",
        relative_path="subscription.json",
        data={"amount": "90"},
        metadata={
            "selection": "value",
            "selected_locator": "amount",
            "quantity_evidence": [
                {
                    "evidence_id": "subscription-charge",
                    "locator": "amount",
                    "quantity": {
                        "decimal_value": "90",
                        "dimension": "currency",
                        "canonical_unit": "HKD",
                        "currency": "HKD",
                        "per_unit": "month",
                        "measure": "cash_flow_amount",
                    },
                }
            ],
        },
    )
    values, _, errors = materialize_analysis_values(
        [
            {
                "key": "total",
                "label": "Subscription costs",
                "measure": "subscription_monthly_amount",
                **unit_fields,
                "derivation": {"expression": expression},
            }
        ],
        data_files=(AnalysisDataBinding.from_data_file(data),),
        input_paths={"charge": "subscription.json"},
    )
    assert not errors
    assert Decimal(values[0]["value"]) == Decimal("180")
    assert values[0]["label"] == "Subscription costs"
    assert values[0]["measure"] == "cash_flow_amount"
    assert values[0]["currency"] == "HKD"
    assert values[0]["per_unit"] == "month"

    # A caller can explicitly type a duration multiplier as a total. Currency
    # alone must not provide this intent, or equivalent scaling changes units.
    totals, _, errors = materialize_analysis_values(
        [
            {
                "key": "two_month_total",
                "currency": "HKD",
                "per_unit": None,
                "derivation": {"expression": "charge * 2"},
            }
        ],
        data_files=(AnalysisDataBinding.from_data_file(data),),
        input_paths={"charge": "subscription.json"},
    )
    assert not errors and Decimal(totals[0]["value"]) == Decimal("180")
    assert totals[0]["per_unit"] is None


def _scope() -> AnalysisWorkspaceScope:
    return AnalysisWorkspaceScope.create(
        workspace_id="workspace-contract",
        session_scope_id="session-contract",
        ledger_scope_id="ledger-contract",
    )


def test_user_text_savings_rate_keeps_percent_through_materialization():
    files = tuple(
        AnalysisDataBinding.from_data_file(
            AnalysisDataFile.from_json(
                source_id=f"user-{name}",
                relative_path=f"{name}.json",
                data={"amount": value},
                metadata={
                    "selection": "value",
                    "selected_locator": "amount",
                    "quantity_evidence": [
                        {
                            "evidence_id": f"user-{name}",
                            "locator": "amount",
                            "source_text_locator": "/user-query/text",
                            "quantity": {
                                "decimal_value": value,
                                "dimension": "scalar",
                                "canonical_unit": "scalar",
                            },
                        }
                    ],
                },
            )
        )
        for name, value in (("income", "24000"), ("expense", "15000"))
    )
    values, local, errors = materialize_analysis_values(
        [
            {
                "key": "savings_rate",
                "unit": "percent",
                "derivation": {"expression": "(income-expense)/income*100"},
            }
        ],
        data_files=files,
        input_paths={"income": "income.json", "expense": "expense.json"},
    )
    assert not errors
    assert values[0]["value"] == "37.500"
    assert values[0]["unit"] == "percent"
    quantity = local["savings_rate"]["quantity"]
    assert quantity["dimension"] == "percentage"
    assert quantity["canonical_unit"] == "percent"


def test_raw_cash_coverage_requires_source_bound_cadence_before_publication():
    files = tuple(
        AnalysisDataBinding.from_data_file(
            AnalysisDataFile.from_json(
                source_id=name,
                relative_path=f"{name}.json",
                data={"amount": value},
                metadata={
                    "selection": "value",
                    "selected_locator": "amount",
                    "quantity_evidence": [
                        {
                            "evidence_id": name,
                            "locator": "amount",
                            "source_text_locator": "/user-query/text",
                            "quantity": {
                                "decimal_value": value,
                                "dimension": "scalar",
                                "canonical_unit": "scalar",
                            },
                        }
                    ],
                },
            )
        )
        for name, value in (("cash", "50000"), ("expense", "12000"))
    )
    paths = {"cash": "cash.json", "expense": "expense.json"}
    values, _, errors = materialize_analysis_values(
        [
            {
                "key": "coverage",
                "unit": "month",
                "derivation": {"expression": "cash/expense"},
            }
        ],
        data_files=files,
        input_paths=paths,
    )
    assert not errors
    assert Decimal(values[0]["value"]).quantize(Decimal("0.0001")) == Decimal("4.1667")
    assert values[0]["unit"] == "1"

    values, local, errors = materialize_analysis_values(
        [
            {
                "key": "cash_amount",
                "currency": "CNY",
                "per_unit": None,
                "derivation": {"expression": "cash"},
            },
            {
                "key": "monthly_expense",
                "currency": "CNY",
                "per_unit": "month",
                "derivation": {"expression": "expense"},
            },
            {
                "key": "coverage",
                "unit": "month",
                "derivation": {"expression": "cash_amount/monthly_expense"},
            },
        ],
        data_files=files,
        input_paths=paths,
    )
    assert not errors
    assert len(values) == 3
    assert local["coverage"]["quantity"]["dimension"] == "duration"
    assert local["coverage"]["quantity"]["canonical_unit"] == "month"
    assert local["cash_amount"]["quantity"]["per_unit"] is None
    assert local["monthly_expense"]["quantity"]["per_unit"] == "month"


@pytest.mark.parametrize(
    "output",
    [
        {"currency": "USD"},
        {"currency": "HKD", "per_unit": None},
        {"unit": "day"},
    ],
)
def test_explicit_output_identity_cannot_relabel_a_structured_source(output):
    data = AnalysisDataFile.from_json(
        source_id="monthly-charge",
        relative_path="charge.json",
        data={"amount": "90"},
        metadata={
            "selection": "value",
            "selected_locator": "amount",
            "quantity_evidence": [
                {
                    "evidence_id": "charge",
                    "locator": "amount",
                    "quantity": {
                        "decimal_value": "90",
                        "dimension": "currency",
                        "canonical_unit": "HKD",
                        "currency": "HKD",
                        "per_unit": "month",
                    },
                }
            ],
        },
    )
    values, _, errors = materialize_analysis_values(
        [{"key": "relabeled", **output, "derivation": {"expression": "charge"}}],
        data_files=(AnalysisDataBinding.from_data_file(data),),
        input_paths={"charge": "charge.json"},
    )
    assert not errors
    assert Decimal(values[0]["value"]) == Decimal("90")
    assert values[0]["currency"] == "HKD"
    assert values[0]["per_unit"] == "month"


def test_request_hash_covers_unified_exec_and_projected_data() -> None:
    data = AnalysisDataFile.from_bytes(
        source_id="ledger-csv",
        relative_path="ledger.csv",
        media_type="text/csv",
        content=b"amount\n42\n",
    )
    request = AnalysisExecRequest(
        workspace_scope=_scope(),
        command="node -e 'console.log(42)'",
        shell="/bin/zsh",
        tty=True,
        data_files=(data,),
    )
    original = analysis_request_hash(request)
    for field, replacement in (
        ("command", "ruby -e 'puts 42'"),
        ("shell", "/bin/sh"),
        ("tty", False),
        ("login", True),
        ("data_files", (data.model_copy(update={"source_id": "other"}),)),
    ):
        assert (
            analysis_request_hash(request.model_copy(update={field: replacement}))
            != original
        )


@pytest.mark.parametrize("workdir", ("/tmp", "../outside", "nested/../../outside"))
def test_workdir_must_be_relative_to_the_workspace(workdir: str) -> None:
    with pytest.raises(ValidationError, match="workdir"):
        AnalysisExecRequest(
            workspace_scope=_scope(),
            command="true",
            workdir=workdir,
        )


def test_execution_receipt_is_runtime_owned_and_hash_bound() -> None:
    scope = _scope()
    binding = AnalysisDataBinding.from_data_file(
        AnalysisDataFile.from_bytes(
            source_id="ledger-csv",
            relative_path="ledger.csv",
            media_type="text/csv",
            content=b"amount\n42\n",
        )
    )
    command = "python model.py"
    now = datetime.now(UTC)
    receipt = AnalysisExecutionReceipt.create(
        execution_id="exec-1",
        workspace_scope=scope,
        command=command,
        command_sha256=sha256_hex(command.encode()),
        request_sha256="1" * 64,
        shell="/bin/sh",
        workdir=".",
        data_files=(binding,),
        data_manifest_sha256=analysis_data_manifest_sha256((binding,)),
        workspace_input_manifest_sha256=analysis_workspace_manifest_sha256(()),
        workspace_output_manifest_sha256=analysis_workspace_manifest_sha256(()),
        published_output_sha256="2" * 64,
        runner_version="analysis-unified-exec-v1",
        runtime_fingerprint="3" * 64,
        sandbox_policy_sha256="4" * 64,
        dependency_fingerprint="5" * 64,
        started_at=now,
        finished_at=now,
        duration_ms=0,
        exit_code=0,
    )
    assert receipt.receipt_sha256 != "0" * 64
    with pytest.raises(ValidationError, match="receipt hash"):
        receipt.model_copy(update={"receipt_sha256": "0" * 64}, deep=True).__class__(
            **receipt.model_copy(update={"receipt_sha256": "0" * 64}).model_dump()
        )


def test_financial_value_preserves_declared_decimal_precision() -> None:
    value = AnalysisValue(
        key="idle_cash",
        value="248050.00",
        currency="HKD",
        precision=2,
        rounding="ROUND_HALF_EVEN",
        measure="idle_cash",
        calculation_method="idle-cash-v1",
    )
    assert value.value == "248050.00"
    with pytest.raises(ValidationError, match="declared precision"):
        AnalysisValue(
            key="idle_cash",
            value="248050",
            currency="HKD",
            precision=2,
            measure="idle_cash",
            calculation_method="idle-cash-v1",
        )


def test_financial_value_uses_iso_currency_or_non_money_unit() -> None:
    with pytest.raises(ValidationError, match="Unsupported currency code"):
        AnalysisValue(
            key="apy",
            value="3.2575",
            currency="PCT",
            precision=4,
            measure="apy",
            calculation_method="apy-v1",
        )
    with pytest.raises(ValidationError, match="currency or unit"):
        AnalysisValue(
            key="cash",
            value="100.00",
            currency="HKD",
            unit="dollars",
            precision=2,
            measure="cash",
            calculation_method="cash-v1",
        )


@pytest.mark.parametrize(
    ("measure", "unit"),
    [
        ("percentage", "percent"),
        ("percent", "%"),
        ("ratio", "scalar"),
        ("count", "count"),
        ("record_count", "count"),
    ],
)
def test_non_monetary_measure_rejects_currency_without_rewriting_value(
    measure: str,
    unit: str,
) -> None:
    payload = {
        "key": "share",
        "value": "92.0",
        "currency": "CNY",
        "precision": 1,
        "measure": measure,
        "calculation_method": "declared program output",
    }
    with pytest.raises(ValidationError, match="is non-monetary"):
        AnalysisValue(**payload)
    payload.pop("currency")
    corrected = AnalysisValue(**payload, unit=unit)
    assert corrected.value == "92.0"
    assert corrected.unit == unit
    # A monetary amount can legitimately have the same value; never infer its unit.
    amount = AnalysisValue(**{**payload, "measure": "amount_total"}, currency="CNY")
    assert amount.currency == "CNY"


def test_successful_result_cannot_rebind_values_to_another_receipt() -> None:
    now = datetime.now(UTC)
    scope = _scope()
    request = AnalysisExecRequest(workspace_scope=scope, command="true")
    original = AnalysisStructuredOutput(
        values=(
            AnalysisValue(
                key="cash",
                value="100.00",
                currency="HKD",
                measure="cash",
                calculation_method="cash-v1",
            ),
        )
    )
    receipt = AnalysisExecutionReceipt.create(
        execution_id="execution-receipt-binding",
        workspace_scope=scope,
        command=request.command,
        command_sha256=sha256_hex(request.command.encode()),
        request_sha256=analysis_request_hash(request),
        shell="/bin/sh",
        workdir=".",
        tty=False,
        login=False,
        data_manifest_sha256=analysis_data_manifest_sha256(()),
        workspace_input_manifest_sha256=analysis_workspace_manifest_sha256(()),
        workspace_output_manifest_sha256=analysis_workspace_manifest_sha256(()),
        published_output_sha256=analysis_published_output_sha256(
            values=original.values,
            artifacts=(),
        ),
        runner_version="analysis-unified-exec-v1",
        runtime_fingerprint=analysis_runtime_fingerprint(
            shell="/bin/sh",
            runner_version="analysis-unified-exec-v1",
        ),
        sandbox_policy_sha256="1" * 64,
        dependency_fingerprint="2" * 64,
        started_at=now,
        finished_at=now,
        duration_ms=0,
        exit_code=0,
    )

    with pytest.raises(ValidationError, match="structured output"):
        AnalysisExecutionResult(
            workspace_id=scope.workspace_id,
            workspace_scope=scope,
            session_id=123,
            execution_id=receipt.execution_id,
            status="succeeded",
            command=request.command,
            command_sha256=receipt.command_sha256,
            request_sha256=receipt.request_sha256,
            shell=receipt.shell,
            workdir=receipt.workdir,
            data_manifest_sha256=receipt.data_manifest_sha256,
            values=(
                AnalysisValue(
                    key="cash",
                    value="999.00",
                    currency="HKD",
                    measure="cash",
                    calculation_method="cash-v1",
                ),
            ),
            receipt=receipt,
            started_at=now,
            finished_at=now,
            duration_ms=0,
            exit_code=0,
        )


def test_successful_result_cannot_rebind_artifact_content_to_another_receipt() -> None:
    now = datetime.now(UTC)
    scope = _scope()
    request = AnalysisExecRequest(workspace_scope=scope, command="true")
    artifact = AnalysisArtifact(
        artifact_id="scenario",
        relative_path="scenario.csv",
        mime_type="text/csv",
        sha256="1" * 64,
        byte_length=10,
    )
    receipt = AnalysisExecutionReceipt.create(
        execution_id="execution-artifact-binding",
        workspace_scope=scope,
        command=request.command,
        command_sha256=sha256_hex(request.command.encode()),
        request_sha256=analysis_request_hash(request),
        shell="/bin/sh",
        workdir=".",
        tty=False,
        login=False,
        data_manifest_sha256=analysis_data_manifest_sha256(()),
        workspace_input_manifest_sha256=analysis_workspace_manifest_sha256(()),
        workspace_output_manifest_sha256=analysis_workspace_manifest_sha256(()),
        published_output_sha256=analysis_published_output_sha256(
            values=(),
            artifacts=(artifact,),
        ),
        runner_version="analysis-unified-exec-v1",
        runtime_fingerprint=analysis_runtime_fingerprint(
            shell="/bin/sh",
            runner_version="analysis-unified-exec-v1",
        ),
        sandbox_policy_sha256="2" * 64,
        dependency_fingerprint="3" * 64,
        started_at=now,
        finished_at=now,
        duration_ms=0,
        exit_code=0,
    )

    with pytest.raises(ValidationError, match="structured output"):
        AnalysisExecutionResult(
            workspace_id=scope.workspace_id,
            workspace_scope=scope,
            session_id=123,
            execution_id=receipt.execution_id,
            status="succeeded",
            command=request.command,
            command_sha256=receipt.command_sha256,
            request_sha256=receipt.request_sha256,
            shell=receipt.shell,
            workdir=receipt.workdir,
            data_manifest_sha256=receipt.data_manifest_sha256,
            artifacts=(artifact.model_copy(update={"sha256": "4" * 64}),),
            receipt=receipt,
            started_at=now,
            finished_at=now,
            duration_ms=0,
            exit_code=0,
        )


@pytest.mark.parametrize("text_source", [True, False])
def test_annual_literal_rate_requires_explicit_bound_interpretation(text_source):
    metadata = {
        "selection": "value",
        "selected_locator": "amount",
        "quantity_evidence": [
            {
                "evidence_id": "rate",
                "locator": "amount",
                "quantity": {
                    "decimal_value": "6",
                    "dimension": "percentage",
                    "canonical_unit": "percent",
                },
            }
        ],
    }
    if text_source:
        metadata["quantity_evidence"][0]["source_text_locator"] = "/user-query/text"
    data = AnalysisDataFile.from_json(
        source_id="rate",
        relative_path="rate.json",
        data={"amount": "6"},
        metadata=metadata,
    )
    values, local, errors = materialize_analysis_values(
        [
            {
                "key": "apr",
                "unit": "percent",
                "per_unit": "year",
                "derivation": {"expression": "rate"},
            },
            {
                "key": "principal",
                "kind": "simulation",
                "value": "30000",
                "currency": "CNY",
            },
            {"key": "horizon", "kind": "simulation", "value": "1", "unit": "year"},
            {
                "key": "interest",
                "currency": "CNY",
                "derivation": {"expression": "principal*apr/100*horizon"},
            },
        ],
        data_files=(AnalysisDataBinding.from_data_file(data),),
        input_paths={"rate": "rate.json"},
    )
    if text_source:
        assert not errors, errors
        assert len(values) == 4
        assert Decimal(values[-1]["value"]) == Decimal("1800")
        assert local["apr"]["quantity"]["per_unit"] == "year"
        assert local["interest"]["quantity"]["per_unit"] is None
    else:
        assert len(values) == 4
        assert values[0]["unit"] == "percent"
        assert values[0]["per_unit"] is None
        assert errors  # The source supplies no annual cadence.
        assert Decimal(values[-1]["value"]) == Decimal("1800")
