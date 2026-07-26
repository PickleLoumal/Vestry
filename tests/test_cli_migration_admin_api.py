from __future__ import annotations

import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies.ledger import get_category_repository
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
    monkeypatch.setattr(
        admin._settings,
        "admin_destructive_reset_enabled",
        True,
        raising=False,
    )
    client = TestClient(_admin_app())

    response = client.post(
        "/admin/reset/run",
        headers={
            "Authorization": "Bearer expected-token",
            "X-Vestry-Admin": "1",
        },
        data={
            "apply": "true",
            "owner_user_id": "owner-1",
            "ledger_id": str(uuid4()),
        },
        files={"file": ("cookie.csv", b"header\nvalue\n", "text/csv")},
    )

    assert response.status_code == 400
    assert "X-Vestry-Admin-Confirm" in response.json()["detail"]


def test_admin_reset_is_disabled_without_explicit_configuration(monkeypatch):
    monkeypatch.setenv("VESTRY_API_TOKEN", "expected-token")
    monkeypatch.setattr(
        admin._settings,
        "admin_destructive_reset_enabled",
        False,
        raising=False,
    )
    called = False

    async def _unexpected_reset(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError("disabled reset must not reach the service")

    monkeypatch.setattr(admin, "reset_from_cookie_csv", _unexpected_reset)
    client = TestClient(_admin_app())

    response = client.post(
        "/admin/reset/run",
        headers={
            "Authorization": "Bearer expected-token",
            "X-Vestry-Admin": "1",
        },
        data={
            "apply": "false",
            "owner_user_id": "owner-1",
            "ledger_id": str(uuid4()),
        },
        files={"file": ("cookie.csv", b"header\nvalue\n", "text/csv")},
    )

    assert response.status_code == 403
    assert "disabled" in response.json()["detail"].lower()
    assert called is False


def test_admin_writes_require_csrf_header(monkeypatch):
    """PR A: writes are rejected without X-Vestry-Admin even with valid bearer."""
    monkeypatch.setenv("VESTRY_API_TOKEN", "expected-token")
    client = TestClient(_admin_app())

    response = client.post(
        "/admin/accounts/reconcile-opening",
        headers={"Authorization": "Bearer expected-token"},
    )

    assert response.status_code == 403
    assert "X-Vestry-Admin" in response.json()["detail"]


def test_admin_reconcile_requires_and_forwards_explicit_tenant_targets(monkeypatch):
    monkeypatch.setenv("VESTRY_API_TOKEN", "expected-token")
    ledger_id = uuid4()
    account_id = uuid4()
    captured = {}

    async def _fake_reconcile(
        target_balances,
        *,
        owner_user_id: str,
        ledger_id: str,
    ):
        captured.update(
            {
                "target_balances": target_balances,
                "owner_user_id": owner_user_id,
                "ledger_id": ledger_id,
            }
        )
        return {"updated": [], "errors": []}

    monkeypatch.setattr(admin, "reconcile_opening_balances", _fake_reconcile)
    client = TestClient(_admin_app())

    response = client.post(
        "/admin/accounts/reconcile-opening",
        headers={
            "Authorization": "Bearer expected-token",
            "X-Vestry-Admin": "1",
        },
        json={
            "owner_user_id": "owner-1",
            "ledger_id": str(ledger_id),
            "targets": [
                {
                    "account_id": str(account_id),
                    "amount": "123.45",
                    "currency": "hkd",
                }
            ],
        },
    )

    assert response.status_code == 200
    assert captured == {
        "target_balances": {
            str(account_id): (Decimal("123.45"), "HKD"),
        },
        "owner_user_id": "owner-1",
        "ledger_id": str(ledger_id),
    }


def test_admin_reset_dry_run_works_with_upload(monkeypatch):
    monkeypatch.setenv("VESTRY_API_TOKEN", "expected-token")
    monkeypatch.setattr(
        admin._settings,
        "admin_destructive_reset_enabled",
        True,
        raising=False,
    )
    ledger_id = uuid4()

    async def _fake_reset_from_cookie_csv(
        csv_path: Path,
        *,
        apply: bool,
        owner_user_id: str,
        ledger_id: str,
    ):
        assert csv_path.exists()
        assert apply is False
        assert owner_user_id == "owner-1"
        assert ledger_id == str(ledger_id_value)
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
    ledger_id_value = ledger_id

    response = client.post(
        "/admin/reset/run",
        headers={
            "Authorization": "Bearer expected-token",
            "X-Vestry-Admin": "1",
        },
        data={
            "apply": "false",
            "owner_user_id": "owner-1",
            "ledger_id": str(ledger_id),
        },
        files={"file": ("cookie.csv", b"header\nvalue\n", "text/csv")},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["dry_run"] is True
    assert body["rows_total"] == 1


def test_admin_reset_rejects_oversized_upload_before_processing(monkeypatch):
    monkeypatch.setenv("VESTRY_API_TOKEN", "expected-token")
    monkeypatch.setattr(
        admin._settings,
        "admin_destructive_reset_enabled",
        True,
        raising=False,
    )
    client = TestClient(_admin_app())

    response = client.post(
        "/admin/reset/run",
        headers={
            "Authorization": "Bearer expected-token",
            "X-Vestry-Admin": "1",
        },
        data={
            "apply": "false",
            "owner_user_id": "owner-1",
            "ledger_id": str(uuid4()),
        },
        files={
            "file": (
                "cookie.csv",
                b"x" * (admin.MAX_ADMIN_CSV_UPLOAD_BYTES + 1),
                "text/csv",
            )
        },
    )

    assert response.status_code == 413
    assert "max 5MB" in response.json()["detail"]


def test_admin_reset_reports_invalid_owner_scope_as_client_error(monkeypatch):
    monkeypatch.setenv("VESTRY_API_TOKEN", "expected-token")
    monkeypatch.setattr(
        admin._settings,
        "admin_destructive_reset_enabled",
        True,
        raising=False,
    )

    async def _reject_scope(*_args, **_kwargs):
        raise ValueError("Ledger not found for owner")

    monkeypatch.setattr(admin, "reset_from_cookie_csv", _reject_scope)
    client = TestClient(_admin_app())

    response = client.post(
        "/admin/reset/run",
        headers={
            "Authorization": "Bearer expected-token",
            "X-Vestry-Admin": "1",
        },
        data={
            "apply": "false",
            "owner_user_id": "owner-1",
            "ledger_id": str(uuid4()),
        },
        files={"file": ("cookie.csv", b"header\nvalue\n", "text/csv")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Ledger not found for owner"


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
    assert "/admin/reset/run" in schema["paths"]
    assert "/categories/{category_id}" in schema["paths"]
    assert "/installments" in schema["paths"]
    assert "/installments/preview" in schema["paths"]
    assert "/installments/settle" not in schema["paths"]
