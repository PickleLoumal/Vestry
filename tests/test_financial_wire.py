"""Exact native data and HTTP numeric presentation have separate owners."""

from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field, model_validator

from vestry.presentation.schemas.financial_wire import financial_wire_type


def test_http_projection_preserves_native_exact_values_without_domain_revalidation():
    calls = []

    class Item(BaseModel):
        amount: Decimal

        @model_validator(mode="after")
        def observed(self):
            calls.append(self.amount)
            return self

    class Batch(BaseModel):
        items: list[Item]

    original = Batch(items=[Item(amount="100.01")])
    before_projection = len(calls)
    app = FastAPI()

    @app.get("/", response_model=financial_wire_type(Batch))
    def read():
        return original

    client = TestClient(app)
    assert client.get("/").json() == {"items": [{"amount": 100.01}]}
    assert original.model_dump(mode="json") == {"items": [{"amount": "100.01"}]}
    assert len(calls) == before_projection
    schema = client.get("/openapi.json").json()["components"]["schemas"]
    assert schema["Item"]["properties"]["amount"]["type"] == "number"


def test_budget_http_and_native_schemas_share_fields_and_different_numeric_encoding():
    from pydantic import TypeAdapter

    from vestry.application.services.budget_plan import BudgetPlanReadResult

    native = TypeAdapter(BudgetPlanReadResult).json_schema(mode="serialization")
    wire = TypeAdapter(financial_wire_type(BudgetPlanReadResult)).json_schema(
        mode="serialization"
    )
    assert set(native["$defs"]) == set(wire["$defs"])
    for name, shape in native["$defs"].items():
        assert set(shape.get("properties", {})) == set(
            wire["$defs"][name].get("properties", {})
        )
    assert (
        native["$defs"]["BudgetPlanAvailable"]["properties"]["total_amount"]["type"]
        == "string"
    )
    assert (
        wire["$defs"]["BudgetPlanAvailable"]["properties"]["total_amount"]["type"]
        == "number"
    )


def test_ui_projection_omits_provenance_recursively_without_changing_native_result():
    class Item(BaseModel):
        amount: Decimal
        calculation: dict = Field(json_schema_extra={"x-vql-role": "provenance"})

    class Batch(BaseModel):
        items: list[Item]

    source = Batch(
        items=[Item(amount="258.25", calculation={"inputs": ["100", "158.25"]})]
    )
    wire = financial_wire_type(Batch, include_provenance=False).model_validate(source)
    assert wire.model_dump(mode="json") == {"items": [{"amount": 258.25}]}
    assert source.items[0].calculation == {"inputs": ["100", "158.25"]}
    assert "calculation" in financial_wire_type(Item).model_fields
    assert (
        "calculation"
        not in financial_wire_type(Item, include_provenance=False).model_fields
    )
