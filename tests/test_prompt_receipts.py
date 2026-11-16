from __future__ import annotations

import json
from uuid import uuid4

import httpx
import jwt
import pytest
from fastapi import FastAPI

from tests.test_managed_prompts import proxy, release
from vestry.prompts import receipts
from vestry.runtime.durable_intent import IntentContractSnapshot


@pytest.mark.asyncio
async def test_unchanged_receipt_skips_disk_write_and_failed_save_retries(
    tmp_path, monkeypatch
):
    sync = proxy(tmp_path, lambda _: httpx.Response(503))
    reporter = receipts.PromptReporter(sync)
    try:
        reporter.payload("owner")
        persisted = reporter.path.read_bytes()
        replace = receipts.os.replace
        calls = []

        def fail(_source, target):
            calls.append(target)
            raise OSError("synthetic disk error")

        monkeypatch.setattr(receipts.os, "replace", fail)
        reporter.payload("owner")
        assert calls == []
        sync.last_error = "synthetic transport failure"
        with pytest.raises(OSError):
            reporter.payload("owner")
        assert reporter.path.read_bytes() == persisted
        monkeypatch.setattr(receipts.os, "replace", replace)
        reporter.payload("owner")
        assert (
            json.loads(reporter.path.read_text())["users"]["owner"]["pending"][
                "sync_error"
            ]
            == sync.last_error
        )
    finally:
        await reporter.client.aclose()
        await sync.client.aclose()


@pytest.mark.asyncio
async def test_retry_restart_rollback_and_account_isolation(tmp_path):
    sync = proxy(tmp_path, lambda _: httpx.Response(503))
    sync.bundle = release(2)
    calls = []
    fail = True

    def handler(request):
        payload = json.loads(request.content)
        calls.append((request.headers["authorization"], payload))
        return httpx.Response(
            503 if fail else 200,
            json={
                "accepted": True,
                "sequence": payload["seq"],
            },
        )

    a, b = str(uuid4()), str(uuid4())
    reporter = receipts.PromptReporter(sync, transport=httpx.MockTransport(handler))
    reporter.bind(a, "secret-token-a")
    await reporter.send()
    first = calls[-1][1]
    assert reporter.last_error == "http_503"
    await reporter.client.aclose()
    reporter = receipts.PromptReporter(sync, transport=httpx.MockTransport(handler))
    assert reporter.token is None
    reporter.bind(a, "secret-token-a")
    fail = False
    await reporter.send()
    assert calls[-1][1] == first
    assert reporter.last_error is None
    old = release(1).prompts[0]
    reporter.record_usage(a, f"{old.prompt_id}:1:{old.digest}")
    await reporter.send()
    assert calls[-1][1]["installed"][0]["version"] == 2
    assert calls[-1][1]["used"][0]["version"] == 1
    reporter.bind(b, "secret-token-b")
    await reporter.send()
    assert calls[-1][1]["seq"] == 1
    assert calls[-1][1]["used"] == []
    reporter.bind(a, "secret-token-a")
    sync.bundle = release(1)
    await reporter.send()
    assert calls[-1][1]["installed"][0]["version"] == 1
    assert calls[-1][1]["seq"] > first["seq"]
    assert "secret-token" not in reporter.path.read_text()
    await reporter.client.aclose()
    await sync.close()


@pytest.mark.asyncio
async def test_superseded_backup_recovers_sequence_and_expired_auth_stops(tmp_path):
    sync = proxy(tmp_path, lambda _: httpx.Response(503))
    status = 200
    response = {"accepted": False, "reason": "superseded", "sequence": 20}
    reporter = receipts.PromptReporter(
        sync,
        transport=httpx.MockTransport(lambda _: httpx.Response(status, json=response)),
    )
    user = str(uuid4())
    reporter.bind(user, "jwt")
    await reporter.send()
    assert reporter.payload(user)["seq"] == 21
    status = 401
    await reporter.send()
    assert reporter.token is None
    receipts._reporter = reporter
    reporter.bind(user, "new-jwt")
    receipts.clear_reporting_session()
    assert reporter.user_id is None and reporter.token is None
    receipts.reset_reporter()
    await reporter.client.aclose()
    await sync.close()


@pytest.mark.asyncio
async def test_expired_reporting_token_waits_for_refresh_without_losing_receipt(
    tmp_path, monkeypatch
):
    now = 1_800_000_000
    monkeypatch.setattr(receipts.time, "time", lambda: now)
    sync = proxy(tmp_path, lambda _: httpx.Response(503))
    calls = []

    def handler(request):
        payload = json.loads(request.content)
        calls.append(payload)
        return httpx.Response(200, json={"accepted": True, "sequence": payload["seq"]})

    reporter = receipts.PromptReporter(sync, transport=httpx.MockTransport(handler))
    user = str(uuid4())
    reporter.bind(user, jwt.encode({"sub": user, "exp": now + 60}, "test-key"))
    pending = reporter.payload(user)
    now += 61
    await reporter.send()
    assert not calls
    assert reporter.token is None
    assert reporter.last_error == "authentication_expired"
    assert reporter.state["users"][user]["pending"] == pending

    reporter.bind(user, jwt.encode({"sub": user, "exp": now + 3600}, "test-key"))
    await reporter.send()
    assert calls == [pending]
    assert reporter.last_error is None
    await reporter.client.aclose()
    await sync.close()


@pytest.mark.asyncio
async def test_corrupt_state_and_storage_failure_do_not_break_generation(
    tmp_path, monkeypatch
):
    sync = proxy(tmp_path, lambda _: httpx.Response(503))
    path = sync.cache_path.with_suffix(".receipts.json")
    path.write_text(json.dumps({"device_id": str(uuid4()), "users": {"bad": {}}}))
    reporter = receipts.PromptReporter(sync)
    assert list(tmp_path.glob("*.corrupt-*"))
    assert reporter.state["users"] == {}
    monkeypatch.setattr(reporter, "_save", lambda: (_ for _ in ()).throw(OSError()))
    receipts._reporter = reporter
    p = release().prompts[0]
    receipts.record_usage(str(uuid4()), f"{p.prompt_id}:1:{p.digest}")
    receipts.reset_reporter()
    await reporter.client.aclose()
    await sync.close()


@pytest.mark.asyncio
async def test_reporting_binding_rejects_cross_account_cookie(monkeypatch):
    from vestry.presentation.dependencies.auth import (
        CurrentUser,
        SupabaseIdentity,
        get_current_user,
        get_supabase_identity,
    )
    from vestry.presentation.routers.auth import router

    user_id, other_id = uuid4(), uuid4()
    bearer = jwt.encode(
        {"sub": str(user_id), "exp": 4102444800},
        "test-key-that-is-long-enough-for-hs256",
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id,
        username="test",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_supabase_identity] = lambda: SupabaseIdentity(
        id=other_id,
        email=None,
    )
    calls = []
    monkeypatch.setattr(
        receipts, "bind_reporting_session", lambda *args: calls.append(args)
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/auth/prompt-reporting-session",
            headers={"Authorization": f"Bearer {bearer}"},
        )
        assert response.status_code == 403
        assert not calls
        app.dependency_overrides[get_supabase_identity] = lambda: SupabaseIdentity(
            id=user_id, email=None
        )
        response = await client.post(
            "/auth/prompt-reporting-session",
            headers={"Authorization": f"Bearer {bearer}"},
        )
        assert response.status_code == 204
        assert calls == [(str(user_id), bearer)]
        from vestry.runtime.online_session import clear_online_session, online_token

        assert online_token(str(user_id)) == bearer
        clear_online_session()


@pytest.mark.asyncio
async def test_actual_provider_use_records_once_and_snapshot_keeps_old_revision():
    from tests.support.responses import assistant_message_events
    from tests.test_model_tool_loop import _FakeResponsesClient
    from vestry.infrastructure.clients.responses_types import ResponseCompleted
    from vestry.runtime.loop.model_loop import ModelToolLoop

    p = release(1).prompts[0]
    reference = f"{p.prompt_id}:1:{p.digest}"
    contract = IntentContractSnapshot(
        system_prompt=p.text,
        active_user_request="test",
        tool_snapshot_id="sha256:" + "1" * 64,
        provider="test",
        provider_model="test",
        managed_prompt_revision=reference,
    )
    restored = IntentContractSnapshot.model_validate_json(contract.model_dump_json())
    recorded = []
    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events("answer", " more", item_id="final"),
                ResponseCompleted("response", {"output_tokens": 2}),
            ]
        ]
    )
    loop = ModelToolLoop(
        client=client,
        prompt_usage_recorder=lambda: recorded.append(
            restored.managed_prompt_revision,
        ),
    )
    assert recorded == []
    _ = [event async for event in loop.run(model="test", input="test")]
    assert recorded == [reference]


@pytest.mark.asyncio
async def test_insight_records_snapshotted_revision_only_after_model_response(
    monkeypatch,
):
    from types import SimpleNamespace

    from vestry.automation import insight_worker

    recorded = []
    monkeypatch.setattr(receipts, "record_usage", lambda *args: recorded.append(args))

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["provider_options"]["thinking"] is False

        async def chat(self, **kwargs):
            assert not recorded
            assert kwargs["messages"][0]["content"].startswith("original instruction")
            return json.dumps({"title": "留出余地", "text": "先保留必要支出的现金。"})

        async def close(self):
            pass

    monkeypatch.setattr(insight_worker, "AsyncLLMClient", Client)
    request = SimpleNamespace(
        provider="test",
        model="test",
        options={},
        instruction="original instruction",
        user_id="user",
        prompt_revision="insights/daily-v1:1:" + "a" * 64,
    )
    await insight_worker.generate_insight(request, {})
    assert recorded == [(request.user_id, request.prompt_revision)]
