import base64
import io
import json
import threading
import zipfile
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI

from vestry.plugins.platform.models import PluginManifest, PluginPlatformError
from vestry.plugins.platform.store import PluginStore
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.routers import plugins


def manifest(**changes):
    return {
        "package_id": "example.records",
        "name": "Records",
        "version": "1",
        "description": "Search business records",
        "connectors": [
            {"id": "records", "transport": "http", "url": "https://example.test/mcp"}
        ],
        **changes,
    }


@pytest.fixture
def app(tmp_path, monkeypatch):
    current = CurrentUser(
        id=UUID(int=1),
        username="owner",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    store = PluginStore(tmp_path, base64.b64encode(bytes(range(32))).decode())
    runtime = SimpleNamespace(
        store=store,
        manager=SimpleNamespace(invalidate_connection=AsyncMock()),
        local_execution_allowed=False,
        refresh=AsyncMock(return_value={"tools": 2, "status": "ready"}),
    )
    monkeypatch.setattr(plugins, "platform", lambda: runtime)
    result = FastAPI()
    result.include_router(plugins.router)
    result.dependency_overrides[get_current_user] = lambda: current
    result.state.runtime = runtime
    result.state.user = current
    return result


def command(view, action="create", **changes):
    connector = view["connectors"][0]
    result = {
        "action": action,
        "expected_installation_generation": view["generation"],
        "config": connector["config"],
        "account_label": connector["account_label"],
        "approval_mode": connector["approval_mode"],
        "tool_policy": connector["tool_policy"],
    }
    if action == "update":
        result.update(
            connection_id=connector["connection_id"],
            expected_revision=connector["revision"],
        )
    return {**result, **changes}


async def install(client, **changes):
    response = await client.post(
        "/plugins/installations", json={"manifest": manifest(**changes)}
    )
    assert response.status_code == 201, response.text
    view = response.json()
    return view, f"/plugins/installations/{view['id']}"


def other_user():
    return CurrentUser(
        id=UUID(int=2),
        username="other",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )


@pytest.mark.asyncio
async def test_install_configure_refresh_and_actor_isolation(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        view, path = await install(client)
        assert view["status"] == "needs_connection"
        response = await client.put(
            f"{path}/connectors/records",
            json=command(view, account_label="Work", access_token="synthetic-secret"),
        )
        assert response.status_code == 200, response.text
        assert "synthetic-secret" not in response.text
        assert "secret_ref" not in response.text
        connector = response.json()["connectors"][0]
        assert connector["has_credentials"]
        assert connector["revision"] == 1
        assert connector["next_action"] == "refresh"
        assert (await client.post(f"{path}/refresh")).status_code == 200
        app.state.runtime.refresh.assert_awaited_once_with(
            app.state.user.actor, view["id"]
        )
        assert (
            await client.patch(
                path,
                json={
                    "enabled": False,
                    "expected_generation": response.json()["generation"],
                },
            )
        ).json()["status"] == "disabled"
        app.dependency_overrides[get_current_user] = other_user
        assert (await client.get(path)).status_code == 404
        assert (await client.get("/plugins/catalog?scope=personal")).json()[
            "total"
        ] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "spec",
    [
        {"id": "local", "transport": "stdio", "command": "python"},
        {
            "id": "remote",
            "transport": "http",
            "url": "https://example.test/mcp",
            "env_refs": {"TOKEN": "PRIVATE_TOKEN"},
        },
    ],
)
async def test_hosted_cannot_install_local_execution(app, spec):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/plugins/installations", json={"manifest": manifest(connectors=[spec])}
        )
        assert response.status_code == 403
        assert app.state.runtime.store.list_installations(app.state.user.actor) == ()


@pytest.mark.asyncio
async def test_thousand_catalog_entries_are_paginated_without_connections(
    app, monkeypatch
):
    store = app.state.runtime.store
    installed = store.install_manifest(
        app.state.user.actor, PluginManifest.model_validate(manifest(connectors=[]))
    )
    entries = tuple(
        installed.model_copy(update={"id": f"entry-{index:04d}"})
        for index in range(1000)
    )
    monkeypatch.setattr(store, "list_installations", lambda _actor: entries)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        page = (
            await client.get("/plugins/catalog?scope=personal&offset=950&limit=50")
        ).json()
        assert page["total"] == 1000
        assert len(page["items"]) == 50
        assert page["items"][0]["id"] == "entry-0950"
        assert page["next_offset"] is None
        assert (await client.get("/plugins/catalog?limit=1000")).status_code == 422
    app.state.runtime.refresh.assert_not_awaited()


@pytest.mark.asyncio
async def test_bundle_install_and_uninstall_preserves_shared_connection(app):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("plugin.json", json.dumps(manifest()))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/plugins/packages",
            content=archive.getvalue(),
            headers={"content-type": "application/zip"},
        )
        assert response.status_code == 201, response.text
        view = response.json()
        path = f"/plugins/installations/{view['id']}"
        connected = await client.put(
            f"{path}/connectors/records", json=command(view, account_label="Shared")
        )
        connection_id = connected.json()["connectors"][0]["connection_id"]
        assert (
            await client.delete(
                path, params={"expected_generation": connected.json()["generation"]}
            )
        ).status_code == 204
        assert app.state.runtime.store.get_connection(
            app.state.user.actor, connection_id
        ).enabled


@pytest.mark.asyncio
async def test_bind_cannot_take_another_actors_connection(app):
    store = app.state.runtime.store
    foreign = store.configure_connection(
        "other", PluginManifest.model_validate(manifest()).connectors[0]
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        view, path = await install(client)
        response = await client.put(
            f"{path}/connectors/records",
            json={
                "action": "bind",
                "connection_id": foreign.id,
                "expected_revision": foreign.revision,
                "expected_installation_generation": view["generation"],
            },
        )
        assert response.status_code == 404


@pytest.mark.asyncio
async def test_invalid_secret_is_not_echoed_and_disconnect_closes_runtime(app):
    app.state.runtime.disconnect = AsyncMock()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        view, path = await install(client)
        endpoint = f"{path}/connectors/records"
        response = await client.put(
            endpoint, json=command(view, access_token="SECRET_CANARY" * 2000)
        )
        assert response.status_code == 422
        assert "SECRET_CANARY" not in response.text
        response = await client.put(
            endpoint, json=command(view, approval_mode="approve")
        )
        connector = response.json()["connectors"][0]
        assert connector["approval_mode"] == "approve"
        connection_id = connector["connection_id"]
        assert (
            await client.delete(
                f"/plugins/connections/{connection_id}",
                params={"expected_revision": connector["revision"]},
            )
        ).status_code == 204
        app.state.runtime.disconnect.assert_awaited_once_with(
            app.state.user.actor, connection_id, expected_revision=connector["revision"]
        )


@pytest.mark.asyncio
async def test_invalid_package_does_not_break_other_catalog_entries(app, monkeypatch):
    store = app.state.runtime.store
    store.install_manifest(
        app.state.user.actor, PluginManifest.model_validate(manifest(connectors=[]))
    )
    broken = store.install_manifest(
        app.state.user.actor,
        PluginManifest.model_validate(
            manifest(package_id="example.broken", connectors=[])
        ),
    )
    original = store.get_revision

    def revision(identifier):
        if identifier == broken.revision_id:
            raise PluginPlatformError("package_revision_invalid")
        return original(identifier)

    monkeypatch.setattr(store, "get_revision", revision)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        response = await client.get("/plugins/catalog?scope=personal")
        assert response.status_code == 200
        assert sorted(item["status"] for item in response.json()["items"]) == [
            "ready",
            "unavailable",
        ]


@pytest.mark.asyncio
async def test_saved_accounts_create_list_switch_and_protect_secrets(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        view, path = await install(client)
        endpoint = f"{path}/connectors/records"
        first = (
            await client.put(
                endpoint,
                json=command(view, account_label="Work", access_token="secret-work"),
            )
        ).json()
        work = first["connectors"][0]
        second = (
            await client.put(
                endpoint,
                json=command(first, account_label="Home", access_token="secret-home"),
            )
        ).json()
        assert work["connection_id"] != second["connectors"][0]["connection_id"]
        response = await client.get("/plugins/connections?connector_id=records&limit=1")
        assert response.json()["total"] == 2
        assert response.json()["next_offset"] == 1
        assert response.json()["items"][0]["account_label"] == "Home"
        assert "secret" not in response.text
        assert "env" not in response.text
        assert "url" not in response.text
        binding = {
            "action": "bind",
            "connection_id": work["connection_id"],
            "expected_revision": work["revision"],
            "expected_installation_generation": second["generation"],
        }
        switched = await client.put(endpoint, json=binding)
        assert switched.status_code == 200, switched.text
        assert switched.json()["connectors"][0]["account_label"] == "Work"
        app.state.runtime.manager.invalidate_connection.assert_not_awaited()
        invalid = await client.put(
            endpoint, json={**binding, "access_token": "SECRET_CANARY"}
        )
        assert invalid.status_code == 422 and "SECRET_CANARY" not in invalid.text
        app.dependency_overrides[get_current_user] = other_user
        assert (await client.get("/plugins/connections")).json()["items"] == []


@pytest.mark.asyncio
async def test_new_account_uses_explicit_complete_config_and_edits_require_cas(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        view, path = await install(client)
        endpoint = f"{path}/connectors/records"
        config = {
            **view["connectors"][0]["config"],
            "url": "https://example.test/tenant",
            "call_timeout_seconds": 90,
        }
        first = (await client.put(endpoint, json=command(view, config=config))).json()
        second_response = await client.put(
            endpoint, json=command(first, account_label="Another")
        )
        assert second_response.status_code == 200, second_response.text
        second = second_response.json()
        assert second["connectors"][0]["config"] == config
        assert (
            second["connectors"][0]["connection_id"]
            != first["connectors"][0]["connection_id"]
        )
        missing_config = command(second)
        del missing_config["config"]
        assert (await client.put(endpoint, json=missing_config)).status_code == 422
        updated = await client.put(
            endpoint, json=command(second, "update", account_label="Current")
        )
        assert updated.status_code == 200, updated.text
        app.state.runtime.manager.invalidate_connection.assert_awaited_once_with(
            app.state.user.actor, second["connectors"][0]["connection_id"]
        )
        stale = await client.put(
            endpoint, json=command(second, "update", account_label="Lost update")
        )
        assert stale.status_code == 409
        assert (await client.get(path)).json()["connectors"][0][
            "account_label"
        ] == "Current"
        missing_revision = command(updated.json(), "update")
        del missing_revision["expected_revision"]
        assert (await client.put(endpoint, json=missing_revision)).status_code == 422


@pytest.mark.asyncio
async def test_configure_commit_failure_preserves_target_secret_and_binding(
    app, monkeypatch
):
    store = app.state.runtime.store
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        view, path = await install(client)
        endpoint = f"{path}/connectors/records"
        view = (
            await client.put(endpoint, json=command(view, access_token="old-token"))
        ).json()
        connection_id = view["connectors"][0]["connection_id"]
        before = store.get_connection(app.state.user.actor, connection_id)

        def fail_commit(*_args):
            raise PluginPlatformError("synthetic_commit_failure")

        monkeypatch.setattr(store, "_write", fail_commit)
        response = await client.put(
            endpoint,
            json=command(
                view,
                "update",
                access_token="new-token",
                config={
                    **view["connectors"][0]["config"],
                    "url": "https://example.test/new",
                },
            ),
        )
        assert response.status_code == 409
        app.state.runtime.manager.invalidate_connection.assert_not_awaited()
        after = store.get_connection(app.state.user.actor, connection_id)
        assert after == before
        assert (
            store.resolve_secret(app.state.user.actor, after.secret_ref)["bearer_token"]
            == "old-token"
        )
        assert (
            store.get_installation(app.state.user.actor, view["id"]).generation
            == view["generation"]
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "error", "action"),
    [
        ("configured", None, "refresh"),
        ("ready", None, None),
        ("error", "plugin_call_failed", "retry"),
        ("error", "plugin_credentials_unavailable", "reconnect"),
        ("disconnected", None, "reconnect"),
        ("unsupported", "plugin_tasks_unsupported", "upgrade"),
    ],
)
async def test_connection_status_and_recovery_action_are_preserved(
    app, status, error, action
):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        view, path = await install(client)
        view = (
            await client.put(f"{path}/connectors/records", json=command(view))
        ).json()
        connection_id = view["connectors"][0]["connection_id"]
        app.state.runtime.store.set_connection_status(
            app.state.user.actor,
            connection_id,
            status,
            error_code=error,
            expected_revision=view["connectors"][0]["revision"],
        )
        response = (await client.get(path)).json()
        assert response["status"] == status
        connector = response["connectors"][0]
        assert (
            connector["status"],
            connector["error_code"],
            connector["next_action"],
        ) == (status, error, action)
        saved = (await client.get("/plugins/connections")).json()["items"][0]
        assert (saved["error_code"], saved["next_action"]) == (error, action)


@pytest.mark.asyncio
async def test_tool_policy_roundtrips_through_atomic_configuration(app):
    policy = {
        "enabled_tools": ["search", "delete"],
        "disabled_tools": ["delete"],
        "tool_approval_modes": {"search": "approve"},
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        view, path = await install(client)
        response = await client.put(
            f"{path}/connectors/records", json=command(view, tool_policy=policy)
        )
        assert response.status_code == 200, response.text
        connector = response.json()["connectors"][0]
        assert connector["tool_policy"] == policy
        saved = app.state.runtime.store.get_connection(
            app.state.user.actor, connector["connection_id"]
        )
        assert saved.tool_policy.allows("search")
        assert not saved.tool_policy.allows("delete")
        assert saved.tool_policy.approval_for("search", "prompt") == "approve"


@pytest.mark.asyncio
async def test_omitting_tool_policy_preserves_existing_restrictions(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        view, path = await install(client)
        policy = {"enabled_tools": [], "disabled_tools": [], "tool_approval_modes": {}}
        view = (
            await client.put(
                f"{path}/connectors/records", json=command(view, tool_policy=policy)
            )
        ).json()
        payload = command(view, "update", account_label="Restricted")
        del payload["tool_policy"]
        response = await client.put(f"{path}/connectors/records", json=payload)
        assert response.status_code == 200, response.text
        assert response.json()["connectors"][0]["tool_policy"] == policy


@pytest.mark.asyncio
async def test_stale_installation_mutations_cannot_override_newer_configuration(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        original, path = await install(client)
        connected = (
            await client.put(f"{path}/connectors/records", json=command(original))
        ).json()
        assert connected["generation"] > original["generation"]
        response = await client.patch(
            path,
            json={
                "enabled": False,
                "expected_generation": original["generation"],
            },
        )
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "plugin_installation_changed"
        assert "Reopen Manage" in response.json()["detail"]["message"]
        assert (
            await client.post(
                f"{path}/rollback",
                json={
                    "expected_generation": original["generation"],
                },
            )
        ).status_code == 409
        assert (
            await client.delete(
                path,
                params={
                    "expected_generation": original["generation"],
                },
            )
        ).status_code == 409
        assert (await client.delete(path)).status_code == 422
        assert (await client.patch(path, json={"enabled": False})).status_code == 422
        assert (await client.get(path)).json() == connected


@pytest.mark.asyncio
async def test_bundle_policy_validation_does_not_replace_active_package(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        original, path = await install(client)
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr(
                "plugin.json",
                json.dumps(
                    manifest(
                        version="2",
                        connectors=[
                            {
                                "id": "records",
                                "transport": "stdio",
                                "command": "python",
                            }
                        ],
                    )
                ),
            )
        response = await client.post(
            "/plugins/packages",
            content=archive.getvalue(),
            headers={"content-type": "application/zip"},
        )
        assert response.status_code == 403
        assert (await client.get(path)).json() == original


@pytest.mark.asyncio
async def test_package_configuration_and_catalog_io_run_outside_event_loop(
    app, monkeypatch
):
    store = app.state.runtime.store
    event_loop_thread = threading.get_ident()
    operations = set()
    for name in (
        "install_manifest",
        "install_bundle",
        "configure_connection",
        "list_installations",
        "get_revision",
    ):
        original = getattr(store, name)

        def traced(*args, _name=name, _original=original, **kwargs):
            assert threading.get_ident() != event_loop_thread, _name
            operations.add(_name)
            return _original(*args, **kwargs)

        monkeypatch.setattr(store, name, traced)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        view, path = await install(client)
        assert (
            await client.put(f"{path}/connectors/records", json=command(view))
        ).status_code == 200
        assert (await client.get("/plugins/catalog?scope=personal")).status_code == 200
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("plugin.json", json.dumps(manifest(version="2")))
        assert (
            await client.post(
                "/plugins/packages",
                content=archive.getvalue(),
                headers={"content-type": "application/zip"},
            )
        ).status_code == 201
    assert operations == {
        "install_manifest",
        "install_bundle",
        "configure_connection",
        "list_installations",
        "get_revision",
    }
