from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from vestry.automation.insights import INSIGHT_DEFINITIONS
from vestry.orchestrator.prompts.system import build_unified_system_prompt
from vestry.prompts.registry import _read_prompt_source, get_prompt
from vestry.prompts.remote import (
    PromptBundle,
    PromptRevision,
    PromptSync,
    create_prompt_sync,
    install_bundle,
    managed_prompt_ids,
    managed_prompt_names,
    validate_bundle,
)
from vestry.runtime.durable_intent import IntentContractSnapshot


@pytest.fixture(autouse=True)
def clear_active():
    install_bundle(None)
    yield
    install_bundle(None)


def release(version=1, *, suffix="", label="production"):
    return PromptBundle(
        contract_version=1,
        label=label,
        prompts=tuple(
            PromptRevision(
                prompt_id=name, version=version, text=_read_prompt_source(name) + suffix
            )
            for name in managed_prompt_ids()
        ),
    )


def proxy(tmp_path, handler, **kwargs):
    return PromptSync(
        source="proxy",
        endpoint="https://prompts.example/runtime/prompts",
        label="production",
        cache_dir=tmp_path,
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


@pytest.mark.asyncio
async def test_publish_restart_offline_then_lower_version_rollback(tmp_path):
    current = release(2, suffix="\nUpdated writing guidance.")
    sync = proxy(
        tmp_path, lambda _: httpx.Response(200, json=current.model_dump(mode="json"))
    )
    try:
        assert await sync.refresh()
        assert get_prompt("insights/daily-v1").endswith("Updated writing guidance.")
        original_file = sync.cache_path.read_bytes()
        install_bundle(None)
        offline = proxy(tmp_path, lambda _: httpx.Response(503))
        try:
            offline.load_cache()
            assert offline.bundle == sync.bundle
            assert not await offline.refresh()
            assert offline.last_error == "http_503"
            assert offline.cache_path.read_bytes() == original_file
        finally:
            await offline.close()
        current = release(1)
        assert await sync.refresh()
        assert sync.bundle.prompts[0].version == 1
        assert get_prompt("insights/daily-v1") == _read_prompt_source(
            "insights/daily-v1"
        )
    finally:
        await sync.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 404, 429, 500])
async def test_http_failures_keep_verified_copy_without_substituting_latest(
    tmp_path, status
):
    responses = [
        httpx.Response(200, json=release().model_dump(mode="json")),
        httpx.Response(status),
    ]
    sync = proxy(tmp_path, lambda _: responses.pop(0))
    try:
        await sync.refresh()
        before = sync.bundle
        assert not await sync.refresh()
        assert sync.bundle == before
        assert sync.last_error == f"http_{status}"
    finally:
        await sync.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "damage",
    ["blank", "variables", "duplicate", "contract", "label", "composed", "type"],
)
async def test_invalid_release_never_replaces_cache(tmp_path, damage):
    payload = release(2).model_dump(mode="json")
    if damage == "blank":
        payload["prompts"][0]["text"] = "  "
    elif damage == "variables":
        payload["prompts"][0]["text"] += " {{unknown_variable}}"
    elif damage == "duplicate":
        payload["prompts"][1] = payload["prompts"][0]
    elif damage == "contract":
        payload["contract_version"] = 2
    elif damage == "label":
        payload["label"] = "latest"
    elif damage == "composed":
        payload["prompts"][0]["text"] += "@@@langfusePrompt:name=missing|version=1@@@"
    else:
        payload["prompts"][0]["version"] = "2"
    sync = proxy(tmp_path, lambda _: httpx.Response(200, json=payload))
    sync.bundle = release()
    try:
        assert not await sync.refresh()
        assert sync.bundle == release()
        assert not sync.cache_path.exists()
    finally:
        await sync.close()


@pytest.mark.asyncio
async def test_cache_tampering_and_source_isolation(tmp_path):
    sync = proxy(
        tmp_path, lambda _: httpx.Response(200, json=release().model_dump(mode="json"))
    )
    try:
        await sync.refresh()
        record = json.loads(sync.cache_path.read_text())
        record["bundle"]["prompts"][0]["text"] += " tampered"
        sync.cache_path.write_text(json.dumps(record))
        sync.bundle = None
        sync.load_cache()
        assert sync.bundle is None
        assert sync.last_error == "cache_invalid"
        other = PromptSync(
            source="proxy",
            endpoint="https://other.example",
            label="production",
            cache_dir=tmp_path,
        )
        try:
            other.load_cache()
            assert other.bundle is None
            assert other.cache_path != sync.cache_path
        finally:
            await other.close()
    finally:
        await sync.close()


@pytest.mark.asyncio
async def test_langfuse_only_requests_allowlist_and_exact_release_label(tmp_path):
    requested = []

    async def handler(request):
        requested.append(request)
        name = request.url.path.split("/api/public/v2/prompts/", 1)[1]
        return httpx.Response(
            200,
            json={
                "name": name,
                "version": 3,
                "type": "text",
                "prompt": _read_prompt_source(
                    next(
                        key
                        for key, value in managed_prompt_names().items()
                        if value == name
                    )
                ),
                "config": {"vestry_contract": 1},
                "labels": ["production"],
            },
        )

    sync = PromptSync(
        source="langfuse",
        endpoint="https://langfuse.example",
        label="production",
        cache_dir=tmp_path,
        public_key="public-test",
        secret_key="secret-test",
        transport=httpx.MockTransport(handler),
    )
    try:
        assert await sync.refresh()
        assert len(requested) == 3
        assert all(r.url.params["label"] == "production" for r in requested)
        assert {r.url.path.rsplit("/", 1)[-1] for r in requested} == set(
            managed_prompt_names().values()
        )
        assert {p.prompt_id for p in sync.bundle.prompts} == set(managed_prompt_ids())
        assert all(r.headers["authorization"].startswith("Basic ") for r in requested)
        assert "secret-test" not in json.dumps(sync.status())
        assert "public-test" not in str(sync.cache_path)
    finally:
        await sync.close()


def test_new_system_turn_uses_update_but_durable_turn_keeps_original():
    original = build_unified_system_prompt()
    snapshot = IntentContractSnapshot.create(
        system_prompt=original,
        active_user_request="Review my spending",
        tool_snapshot_id="sha256:" + "a" * 64,
        provider="test",
        provider_model="test",
    )
    install_bundle(
        validate_bundle(
            release(2, suffix="\nNew financial writing guidance."), "production"
        )
    )
    assert "New financial writing guidance." in build_unified_system_prompt()
    restored = IntentContractSnapshot.model_validate_json(snapshot.model_dump_json())
    assert restored.system_prompt == original
    assert "New financial writing guidance." not in restored.system_prompt


def test_insight_snapshot_pins_body_and_provenance():
    before = [d.snapshot() for d in INSIGHT_DEFINITIONS]
    install_bundle(release(2, suffix="\nNew guidance."))
    after = [d.snapshot() for d in INSIGHT_DEFINITIONS]
    assert all(old[0] != new[0] for old, new in zip(before, after, strict=True))
    assert all(
        old[1]["prompt_revision"] != new[1]["prompt_revision"]
        for old, new in zip(before, after, strict=True)
    )
    assert all("New guidance." not in item[0] for item in before)
    assert all(item[1]["executor"] == "insight-v1" for item in after)
    assert all(item[1]["enabled_tool_names"] == [] for item in after)


def test_desktop_cannot_use_project_credentials():
    with pytest.raises(ValueError, match="Desktop must use"):
        create_prompt_sync(
            SimpleNamespace(prompt_source="langfuse", runtime_mode="local_app")
        )


@pytest.mark.asyncio
async def test_reconcile_retries_failed_user_and_ignores_system_only_edit(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    from vestry.application.services.profiles import ProfileService
    from vestry.presentation.dependencies import providers
    from vestry.prompts.lifecycle import InsightPromptReconciler

    online = ["owner-a", "owner-b"]
    bus = SimpleNamespace(online_user_ids=lambda: tuple(online))
    failed = {"owner-b"}
    calls = []

    async def ensure(*, user_id, timezone_name):
        assert timezone_name == "Asia/Hong_Kong"
        calls.append(user_id)
        if user_id in failed:
            raise RuntimeError("Transient database failure")

    service = SimpleNamespace(ensure_overview_insights=ensure)
    monkeypatch.setattr(providers, "get_app_update_bus", lambda: bus)
    monkeypatch.setattr(providers, "get_automation_service", lambda: service)
    monkeypatch.setattr(
        ProfileService,
        "get_by_auth_user_id",
        AsyncMock(return_value=SimpleNamespace(timezone="Asia/Hong_Kong")),
    )
    app = FastAPI()
    app.state.startup_complete = True
    app.state.automation_scheduler = SimpleNamespace(wake=Mock())
    reconciler = InsightPromptReconciler()
    await reconciler.reconcile(app)
    assert set(calls) == set(online)
    failed.clear()
    calls.clear()
    await reconciler.reconcile(app)
    assert calls == ["owner-b"]
    calls.clear()
    updated = release()
    system_only = updated.model_copy(
        update={
            "prompts": tuple(
                p.model_copy(
                    update={"version": 2, "text": p.text + "\nSystem guidance"}
                )
                if p.prompt_id.startswith("strategist/")
                else p
                for p in updated.prompts
            )
        }
    )
    # Establish the remote versions before measuring system-only changes.
    install_bundle(updated)
    await reconciler.reconcile(app)
    calls.clear()
    install_bundle(system_only)
    await reconciler.reconcile(app)
    assert calls == []
    install_bundle(release(3, suffix="\nNew insight guidance."))
    await reconciler.reconcile(app)
    assert set(calls) == set(online)
    online.clear()
    await reconciler.reconcile(app)
    assert reconciler.applied == {}


@pytest.mark.asyncio
async def test_background_lifecycle_does_not_wait_for_network_and_closes(
    monkeypatch, tmp_path
):
    from vestry.prompts import lifecycle

    entered = asyncio.Event()
    blocked = asyncio.Event()

    async def handler(_request):
        entered.set()
        await blocked.wait()
        return httpx.Response(200, json=release().model_dump(mode="json"))

    sync = proxy(tmp_path, handler)
    monkeypatch.setattr(lifecycle, "create_prompt_sync", lambda _: sync)
    app = FastAPI()
    await lifecycle.start_prompt_sync(app, SimpleNamespace(prompt_refresh_seconds=5))
    await asyncio.wait_for(entered.wait(), timeout=1)
    assert not app.state.prompt_sync_task.done()
    await lifecycle.stop_prompt_sync(app)
    assert sync.client.is_closed
    assert app.state.prompt_sync_task is None


@pytest.mark.asyncio
async def test_prompt_update_regenerates_persistent_insights_once(automation_db):
    from tests.test_overview_insights import NOW, service
    from vestry.ledger.tenancy import ledger_owner_scope

    _memory, store, owner = automation_db
    sut = service(store)
    with ledger_owner_scope(owner):
        await sut.ensure_overview_insights(
            user_id=owner, timezone_name="Asia/Hong_Kong"
        )
        before = await store.list_recent_runs(
            user_id=owner,
            automation_ids=[d.automation_id(owner) for d in INSIGHT_DEFINITIONS],
            since=NOW,
        )
        assert len(before) == 8
        install_bundle(release(2, suffix="\nSpecific updated guidance."))
        await sut.ensure_overview_insights(
            user_id=owner, timezone_name="Asia/Hong_Kong"
        )
        await sut.ensure_overview_insights(
            user_id=owner, timezone_name="Asia/Hong_Kong"
        )
        after = await store.list_recent_runs(
            user_id=owner,
            automation_ids=[d.automation_id(owner) for d in INSIGHT_DEFINITIONS],
            since=NOW,
        )
        assert len(after) == 16
        old_ids = {r.id for r in before}
        old = [r for r in after if r.id in old_ids]
        new = [r for r in after if r.id not in old_ids]
        assert all(
            "Specific updated guidance." not in r.instruction_snapshot for r in old
        )
        assert all("Specific updated guidance." in r.instruction_snapshot for r in new)
        assert all(":2:" in r.config_snapshot["prompt_revision"] for r in new)
        install_bundle(release(1))
        await sut.ensure_overview_insights(
            user_id=owner, timezone_name="Asia/Hong_Kong"
        )
        reverted = await store.list_recent_runs(
            user_id=owner,
            automation_ids=[d.automation_id(owner) for d in INSIGHT_DEFINITIONS],
            since=NOW,
        )
        assert len(reverted) == 24


def test_worker_contract_matches_canonical_registry():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    contract = json.loads(
        (root / "services/prompt-distributor/src/contract.json").read_text()
    )
    assert contract == {
        name: {
            "name": managed_prompt_names()[name],
            "variables": sorted(
                set(
                    re.findall(
                        r"{{\s*([A-Za-z_][A-Za-z0-9_]*)\s*}}", _read_prompt_source(name)
                    )
                )
            ),
        }
        for name in managed_prompt_ids()
    }


@pytest.mark.asyncio
async def test_websocket_revision_notification_wakes_sync_without_network_read(
    monkeypatch, tmp_path
):
    from websockets.asyncio import client

    sync = proxy(
        tmp_path, lambda _: pytest.fail("Watcher must not fetch prompt content")
    )
    sync.bundle = release()
    entered = asyncio.Event()
    block = asyncio.Event()
    url_seen = []

    class Socket:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            pass

        async def __aiter__(self):
            yield json.dumps({"revision": sync.bundle.revision})
            assert not sync.wake.is_set()
            yield json.dumps({"revision": "f" * 64})
            entered.set()
            await block.wait()

    def connect(url, **_kwargs):
        url_seen.append(url)
        return Socket()

    monkeypatch.setattr(client, "connect", connect)
    watcher = asyncio.create_task(sync.watch())
    try:
        await asyncio.wait_for(entered.wait(), timeout=1)
        assert sync.wake.is_set()
        assert sync.watch_connected
        assert url_seen == [
            "wss://prompts.example/runtime/prompts/events?contract_version=1&label=production"
        ]
    finally:
        watcher.cancel()
        with pytest.raises(asyncio.CancelledError):
            await watcher
        assert not sync.watch_connected
        await sync.close()


@pytest.mark.asyncio
async def test_slow_presence_sync_cannot_revert_new_prompt_definition(
    automation_db, monkeypatch
):
    from tests.test_overview_insights import service
    from vestry.ledger.tenancy import ledger_owner_scope

    _memory, store, owner = automation_db
    sut = service(store)
    with ledger_owner_scope(owner):
        install_bundle(release(1))
        await sut.ensure_overview_insights(
            user_id=owner, timezone_name="Asia/Hong_Kong"
        )
        original_get = store.get_automation
        entered = asyncio.Event()
        resume = asyncio.Event()
        pause_once = True

        async def delayed_get(**kwargs):
            nonlocal pause_once
            if pause_once:
                pause_once = False
                entered.set()
                await resume.wait()
            return await original_get(**kwargs)

        monkeypatch.setattr(store, "get_automation", delayed_get)
        old = asyncio.create_task(
            sut.ensure_overview_insights(user_id=owner, timezone_name="Asia/Hong_Kong")
        )
        try:
            await asyncio.wait_for(entered.wait(), timeout=1)
            install_bundle(release(2, suffix="\nNew revision must stay active."))
            await sut.ensure_overview_insights(
                user_id=owner, timezone_name="Asia/Hong_Kong"
            )
        finally:
            resume.set()
            await old
        for definition in INSIGHT_DEFINITIONS:
            automation = await original_get(
                user_id=owner, automation_id=definition.automation_id(owner)
            )
            assert "New revision must stay active." in automation.instruction
            assert ":2:" in automation.execution_config["prompt_revision"]
            assert len(
                await store.list_runs(user_id=owner, automation_id=automation.id)
            ) == (14 if definition.key == "daily_transactions" else 2)


@pytest.mark.asyncio
async def test_release_cli_promotes_root_name_and_preserves_runtime_identity(
    monkeypatch,
):
    from pydantic import SecretStr

    import vestry.prompts.manage as release

    names = managed_prompt_names()
    ids = {name: prompt_id for prompt_id, name in names.items()}
    versions = dict.fromkeys(ids, 1)
    writes = []

    def handler(request):
        path = request.url.path.removeprefix("/api/public/v2/prompts/")
        if request.method == "PATCH":
            assert path == "daily-v1/versions/2"
            assert json.loads(request.content) == {"newLabels": ["production"]}
            versions["daily-v1"] = 2
            writes.append(path)
            return httpx.Response(200, json={})
        assert request.method == "GET" and path in ids
        version = int(request.url.params.get("version", versions[path]))
        return httpx.Response(
            200,
            json={
                "name": path,
                "version": version,
                "type": "text",
                "prompt": _read_prompt_source(ids[path]),
                "config": {"vestry_contract": 1},
                "labels": ["production"],
            },
        )

    original_client = httpx.AsyncClient
    monkeypatch.setattr(
        release,
        "get_settings",
        lambda: SimpleNamespace(
            langfuse_host="https://langfuse.example",
            langfuse_public_key="public-test",
            langfuse_secret_key=SecretStr("secret-test"),
        ),
    )
    monkeypatch.setattr(
        release.httpx,
        "AsyncClient",
        lambda **kwargs: original_client(
            **kwargs, transport=httpx.MockTransport(handler)
        ),
    )
    result = await release.manage(
        SimpleNamespace(
            operation="label",
            prompt="daily-v1",
            version=2,
            label="production",
            apply=True,
        )
    )
    assert result["prompt"] == "daily-v1"
    assert result["prompt_id"] == "insights/daily-v1"
    assert result["applied"] is True
    assert writes == ["daily-v1/versions/2"]
