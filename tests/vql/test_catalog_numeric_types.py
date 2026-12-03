"""Native numeric semantics must not inherit a JSON string transport codec."""

from dataclasses import replace
from decimal import Decimal

import pytest
from pydantic import BaseModel, Field

from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from vestry.application.services.goal_command_contract import GoalDecimal
from vestry.data_contract import columns_for_model
from vestry.presentation.schemas.goals import GoalFactorAssessmentResponse
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program


class Record(BaseModel):
    transaction_id: str
    description: str
    amount: GoalDecimal
    currency: str
    account_id: str


class OptionalRecord(BaseModel):
    record: Record | None


class Charge(BaseModel):
    amount: GoalDecimal
    currency: str


class Account(BaseModel):
    balance: GoalDecimal
    daily_balances: list[GoalDecimal]
    nullable_series: list[Decimal | None] | None
    counts: list[int] = Field(json_schema_extra={"unit": "count"})
    names: list[str]
    charges: list[Charge]


class Accounts(BaseModel):
    accounts: list[Account]


def test_relation_specific_shapes_do_not_mutate_the_shared_model_contract():
    fields = columns_for_model(Accounts, "accounts")
    fields["balance"]["currency_field"] = "override"
    assert "currency_field" not in columns_for_model(Accounts, "accounts")["balance"]


def test_collection_element_types_do_not_promote_arrays_to_scalar_fields():
    assert columns_for_model(Accounts, "accounts") == {"balance": {"type": "number"}}


@pytest.mark.parametrize("path", ["accounts.*.charges", "accounts.*.charges.*"])
def test_child_relations_keep_exact_numeric_and_currency_fields(path):
    assert columns_for_model(Accounts, path) == {
        "amount": {"type": "number"},
        "currency": {"type": "string"},
    }


def test_explicit_numeric_element_relation_keeps_its_scalar_shape():
    fields = columns_for_model(Accounts, "accounts.*.daily_balances", element="balance")
    assert fields == {"balance": {"type": "number"}}


def test_decimal_wire_encoding_does_not_change_native_scalar_type():
    value = Decimal("9007199254740993.123456")
    record = Record(
        transaction_id="t",
        description="123.00",
        amount=value,
        currency="HKD",
        account_id="a",
    )
    assert record.model_dump(mode="json")["amount"] == str(value)
    assert Record.model_json_schema()["properties"]["amount"]["type"] == "string"
    columns = columns_for_model(Record)
    assert columns["amount"]["type"] == "number"
    assert "pattern" not in columns["amount"]
    assert columns["description"]["type"] == "string"
    assert columns_for_model(OptionalRecord)["record.amount"]["nullable"]
    assert columns_for_model(list[Record])["amount"]["type"] == "number"


def test_every_goal_decimal_field_keeps_numeric_semantics_before_execution():
    columns = columns_for_model(GoalFactorAssessmentResponse)
    for name in (
        "signed_gap",
        "shortfall_to_healthy",
        "normalized_margin",
        "observation.canonical_value",
    ):
        assert columns[name]["type"] == "number", (name, columns[name])
        assert columns[name]["nullable"]


@pytest.mark.asyncio
async def test_decimal_transport_columns_reduce_in_postgres_with_original_evidence():
    service, reads = engine(n=3)
    service.catalog = Catalog(
        [
            replace(
                service.catalog.resolve("transaction"),
                columns=columns_for_model(Record),
            )
        ]
    )
    runtime = NativeRuntime(service)
    result = await runtime.query(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "metrics": [{"name": "total", "expression": "sum(t.amount)"}],
            "outputs": ["total"],
        }
    )
    value = returned_item(result, "total")["rows"][0]["value"]
    assert Decimal(value["value"]) == Decimal(6)
    assert (
        runtime.run.reference_index().evidence_for_reference(value["ref"]).display_value
        == "6.00 HKD"
    )
    assert len(reads) == len(runtime.proofs) == 1
    snapshot = runtime.run.freeze()
    assert any(
        e.quantity is not None and e.quantity.decimal_value == 6
        for e in snapshot.evidence
    )
    with pytest.raises(ValueError, match="Numeric aggregates require numeric"):
        service.prepare(
            Program.model_validate(
                {
                    "queries": [{"name": "t", "domain": "transaction"}],
                    "metrics": [{"name": "wrong", "expression": "sum(t.description)"}],
                }
            )
        )
