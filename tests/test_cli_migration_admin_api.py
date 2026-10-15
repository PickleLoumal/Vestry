from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies.ledger import get_category_repository
from vestry.presentation.routers import categories


def _categories_app() -> FastAPI:
    app = FastAPI()
    app.include_router(categories.router, prefix="/categories")
    return app


def test_categories_get_endpoint_available(monkeypatch):
    class _Repo:
        async def get_by_id(self, category_id: str):
            if category_id == "cat-1":
                return {
                    "id": "cat-1",
                    "name": "Coffee",
                    "type": "expense",
                    "parent_id": None,
                    "full_path": "Coffee",
                    "depth": 0,
                    "is_leaf": True,
                    "notes": "test",
                }
            return None

    monkeypatch.delenv("VESTRY_API_TOKEN", raising=False)
    app = _categories_app()
    app.dependency_overrides[get_category_repository] = lambda: _Repo()
    client = TestClient(app)

    response = client.get(
        "/categories/cat-1",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == "cat-1"
    assert body["type"] == "expense"
    assert body["full_path"] == "Coffee"
    assert body["depth"] == 0
    assert body["is_leaf"] is True


def test_categories_list_endpoint_returns_hierarchy_fields(monkeypatch):
    class _Repo:
        async def list_categories(self):
            return [
                {
                    "id": "cat-parent",
                    "name": "身体",
                    "type": "expense",
                    "parent_id": None,
                    "full_path": "身体",
                    "depth": 0,
                    "is_leaf": False,
                    "notes": None,
                },
                {
                    "id": "cat-child",
                    "name": "运动与健身",
                    "type": "expense",
                    "parent_id": "cat-parent",
                    "full_path": "身体 / 运动与健身",
                    "depth": 1,
                    "is_leaf": True,
                    "notes": None,
                },
            ]

    monkeypatch.delenv("VESTRY_API_TOKEN", raising=False)
    app = _categories_app()
    app.dependency_overrides[get_category_repository] = lambda: _Repo()
    client = TestClient(app)

    response = client.get(
        "/categories",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["items"][0]["full_path"] == "身体"
    assert body["items"][0]["depth"] == 0
    assert body["items"][0]["is_leaf"] is False
    assert body["items"][1]["parent_id"] == "cat-parent"
    assert body["items"][1]["full_path"] == "身体 / 运动与健身"
    assert body["items"][1]["depth"] == 1
    assert body["items"][1]["is_leaf"] is True


def test_export_openapi_clean_outputs_json():
    script = Path("scripts/export_openapi_clean.py")
    result = subprocess.run(
        [sys.executable, str(script)],
        check=True,
        capture_output=True,
        text=True,
    )

    output = result.stdout
    assert output.lstrip().startswith("{")
    schema = json.loads(output)
    assert "/admin/reset/run" not in schema["paths"]
    assert "/admin/import/cookie" not in schema["paths"]
    assert "/categories/{category_id}" in schema["paths"]
    assert "/installments" in schema["paths"]
    assert "/installments/preview" in schema["paths"]
    assert "/installments/settle" not in schema["paths"]
