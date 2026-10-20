"""Request validation and documentation retain FastAPI's separate lifecycles."""
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field


class Child(BaseModel):
    value: int = Field(alias="amount", ge=0)


class Envelope(BaseModel):
    children: list[Child]
    optional: Child | None = None


def test_requests_validate_before_documentation_is_generated():
    app = FastAPI()

    @app.post("/items", response_model=Envelope)
    def items(body: Envelope):
        return body

    client = TestClient(app)
    body = {"children": [{"amount": 3}], "optional": None}
    assert client.post("/items", json=body).json() == body
    assert client.post("/items", json={"children": [{"amount": -1}]}).status_code == 422
    assert app.openapi_schema is None
    response = client.get("/openapi.json")
    assert response.status_code == 200
    assert response.json() == app.openapi_schema
    assert app.openapi() is app.openapi_schema
    assert '/items' in response.json()['paths']


def test_product_factory_keeps_documentation_lazy_and_complete():
    from vestry.presentation.app import create_app

    app = create_app()
    assert app.openapi_schema is None
    schema = app.openapi()
    for path in ('/accounts/', '/transactions', '/ready'):
        assert path in schema['paths']
    assert app.openapi() is schema
