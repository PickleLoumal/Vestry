from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.routers import admin, categories


def _admin_app() -> FastAPI:
    app = FastAPI()
    app.include_router(admin.router)
    return app


def _categories_app() -> FastAPI:
    app = FastAPI()
    app.include_router(categories.router, prefix="/categories")
    return app


def test_admin_requires_token_configured(monkeypatch):
    monkeypatch.delenv("VESTRY_API_TOKEN", raising=False)
    client = TestClient(_admin_app())

    response = client.post(
        "/admin/accounts/reconcile-opening",
        headers={"Authorization": "Bearer any-token"},
    )

    assert response.status_code == 503
    assert "VESTRY_API_TOKEN" in response.json()["detail"]


def test_admin_rejects_invalid_token(monkeypatch):
    monkeypatch.setenv("VESTRY_API_TOKEN", "expected-token")
    client = TestClient(_admin_app())

    response = client.post(
        "/admin/accounts/reconcile-opening",
        headers={"Authorization": "Bearer wrong-token"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid token"


def test_admin_reset_apply_requires_confirm_header(monkeypatch):
    monkeypatch.setenv("VESTRY_API_TOKEN", "expected-token")
    client = TestClient(_admin_app())

    response = client.post(
        "/admin/reset/run",
        headers={"Authorization": "Bearer expected-token"},
        data={"apply": "true"},
        files={"file": ("cookie.csv", b"header\nvalue\n", "text/csv")},
    )

    assert response.status_code == 400
    assert "X-Vestry-Admin-Confirm" in response.json()["detail"]


def test_admin_reset_dry_run_works_with_upload(monkeypatch):
    monkeypatch.setenv("VESTRY_API_TOKEN", "expected-token")

    async def _fake_reset_from_cookie_csv(csv_path: Path, *, apply: bool):
        assert csv_path.exists()
        assert apply is False
        return {
            "dry_run": True,
            "rows_total": 1,
            "month_counts": {"2026-01": 1},
            "normal_transactions": 1,
            "transfer_transactions": 0,
            "total_insert_rows": 1,
            "categories_count": 1,
            "source_ledger_tags": ["日常开支"],
            "opening_balances": {},
            "deleted_counts": None,
            "ledger_created": None,
            "accounts_created": None,
            "categories_created": None,
            "transactions_inserted": None,
            "transactions_skipped": None,
        }

    monkeypatch.setattr(admin, "reset_from_cookie_csv", _fake_reset_from_cookie_csv)
    client = TestClient(_admin_app())

    response = client.post(
        "/admin/reset/run",
        headers={"Authorization": "Bearer expected-token"},
        data={"apply": "false"},
        files={"file": ("cookie.csv", b"header\nvalue\n", "text/csv")},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["dry_run"] is True
    assert body["rows_total"] == 1


def test_categories_get_endpoint_available(monkeypatch):
    class _Repo:
        async def get_by_id(self, category_id: str):
            if category_id == "cat-1":
                return {
                    "id": "cat-1",
                    "name": "Coffee",
                    "type": "expense",
                    "parent_id": None,
                    "notes": "test",
                }
            return None

    monkeypatch.delenv("VESTRY_API_TOKEN", raising=False)
    monkeypatch.setattr(categories, "_get_repo", lambda _ledger_id=None: _Repo())
    client = TestClient(_categories_app())

    response = client.get(
        "/categories/cat-1",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == "cat-1"
    assert body["type"] == "expense"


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
    assert "/admin/reset/run" in schema["paths"]
    assert "/categories/{category_id}" in schema["paths"]
    assert "/installments/settle" in schema["paths"]
    assert "/installments/settle/preview" in schema["paths"]
