from __future__ import annotations

import asyncio
import base64
import json
import time
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from vestry.runtime import chatgpt_auth as auth
from vestry.runtime.provider_credentials import provider_credentials_scope

OWNER = "owner-a"
CLIENT = "issued_client_a"
DISCOVERY = {
    "issuer": auth.ISSUER,
    "authorization_endpoint": f"{auth.ISSUER}/api/accounts/authorize",
    "token_endpoint": f"{auth.ISSUER}/api/accounts/oauth/token",
    "jwks_uri": f"{auth.ISSUER}/.well-known/jwks.json",
    "revocation_endpoint": f"{auth.ISSUER}/api/accounts/oauth/revoke",
}


@pytest.fixture
def identity():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update(kid="test-key", alg="RS256", use="sig")

    def token(**claims):
        return jwt.encode(
            {
                "iss": auth.ISSUER,
                "aud": CLIENT,
                "sub": "subject-a",
                "exp": time.time() + 600,
                "iat": time.time(),
                "email": "person@example.test",
                "name": "Person",
                **claims,
            },
            key,
            algorithm="RS256",
            headers={"kid": "test-key"},
        )

    return token, {"keys": [jwk]}


@pytest.fixture
def store(monkeypatch):
    states, locks, commits = {}, {}, []

    async def read(owner):
        return (
            states[owner].model_copy(deep=True)
            if owner in states
            else auth.ChatGPTState(owner_user_id=owner)
        )

    async def save(state):
        states[state.owner_user_id] = state.model_copy(deep=True)
        commits.append(state.model_copy(deep=True))

    @asynccontextmanager
    async def lock(owner):
        async with locks.setdefault(owner, asyncio.Lock()):
            yield

    monkeypatch.setattr(auth, "_read", read)
    monkeypatch.setattr(auth, "_save", save)
    monkeypatch.setattr(auth, "_account_lock", lock)
    monkeypatch.setattr(auth.settings, "runtime_mode", "local_app")
    monkeypatch.setattr(
        auth.settings,
        "chatgpt_credential_encryption_key",
        base64.urlsafe_b64encode(b"o" * 32).decode(),
    )
    auth._attempts.clear()
    return states, commits


def connected(*, expiry=0, profile_id="profile-a", subject="subject-a"):
    return auth.ChatGPTProfile(
        id=profile_id,
        client_id=CLIENT,
        subject=subject,
        status="connected",
        scopes=auth.SCOPES.split(),
        credentials=auth.Credentials(
            access_token="old-access", refresh_token="old-refresh", expires_at=expiry
        ),
    )


def install_profile(store, profile=None):
    profile = profile or connected()
    store[0][OWNER] = auth.ChatGPTState(
        owner_user_id=OWNER, active_profile_id=profile.id, profiles=[profile]
    )
    return profile


@pytest.mark.asyncio
async def test_unavailable_secure_storage_blocks_login_before_network_or_mutation(
    store, monkeypatch
):
    monkeypatch.setattr(auth.settings, "chatgpt_credential_encryption_key", None)
    discovery = AsyncMock()
    monkeypatch.setattr(auth, "_discovery", discovery)
    with pytest.raises(auth.ChatGPTAuthError, match="secure_storage_unavailable"):
        await auth.start_login(OWNER)
    with pytest.raises(auth.ChatGPTAuthError, match="secure_storage_unavailable"):
        await auth.connection_status(OWNER)
    discovery.assert_not_awaited()
    assert store == ({}, [])
    assert not auth._attempts


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "claims",
    [
        {"iss": "https://evil.example"},
        {"aud": "wrong-client"},
        {"nonce": "wrong"},
        {"azp": "wrong"},
        {"exp": 1},
        {"iat": 99999999999},
        {"sub": ""},
        {"aud": [CLIENT, "another-client"]},
        {"exp": float("nan")},
    ],
)
async def test_id_tokens_require_verified_identity_claims(
    monkeypatch, identity, claims
):
    token, keys = identity
    monkeypatch.setattr(auth, "_discovery", AsyncMock(return_value=DISCOVERY))
    monkeypatch.setattr(auth, "_request", AsyncMock(return_value=keys))
    with pytest.raises(auth.ChatGPTAuthError, match="invalid_id_token"):
        await auth._verify_identity(
            token(**{"nonce": "expected", **claims}),
            CLIENT,
            nonce="expected",
            received_at=time.time(),
        )


@pytest.mark.asyncio
async def test_rotation_is_serialized_and_committed_before_identity_network_failure(
    store, monkeypatch, identity
):
    token, keys = identity
    install_profile(store)
    refreshes = []
    fail_jwks = True

    async def request(url, **kwargs):
        if url.endswith("openid-configuration"):
            return DISCOVERY
        if url == DISCOVERY["jwks_uri"]:
            if fail_jwks:
                raise auth.ChatGPTAuthError("network_error", retryable=True)
            return keys
        refreshes.append(kwargs["data"])
        await asyncio.sleep(0)
        return {
            "token_type": "Bearer",
            "scope": auth.SCOPES,
            "expires_in": 3600,
            "access_token": "successor-access",
            "refresh_token": "successor-refresh",
            "id_token": token(),
        }

    monkeypatch.setattr(auth, "_request", request)
    with pytest.raises(auth.ChatGPTAuthError, match="network_error"):
        await auth.access_token(OWNER, "profile-a")
    saved = store[0][OWNER].profile()
    assert saved.pending.credentials.refresh_token == "successor-refresh"
    assert saved.credentials.refresh_token == "old-refresh"
    fail_jwks = False
    results = await asyncio.gather(
        *(auth.access_token(OWNER, "profile-a") for _ in range(8))
    )
    assert results == ["successor-access"] * 8
    assert len(refreshes) == 1
    assert refreshes[0] == {
        "grant_type": "refresh_token",
        "client_id": CLIENT,
        "refresh_token": "old-refresh",
        "resource": auth.RESOURCE,
    }
    assert store[0][OWNER].profile().pending is None
    assert store[0][OWNER].profile().credentials.refresh_token == "successor-refresh"


@pytest.mark.asyncio
async def test_cancel_during_rotation_waits_for_durable_successor(store, monkeypatch):
    install_profile(store)
    received, release = asyncio.Event(), asyncio.Event()
    monkeypatch.setattr(auth, "_discovery", AsyncMock(return_value=DISCOVERY))

    async def rotate(*_args, **_kwargs):
        received.set()
        await release.wait()
        return {
            "token_type": "Bearer",
            "expires_in": 3600,
            "access_token": "new-access",
            "refresh_token": "new-refresh",
        }

    monkeypatch.setattr(auth, "_request", rotate)
    task = asyncio.create_task(auth.access_token(OWNER, "profile-a"))
    await received.wait()
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert store[0][OWNER].profile().credentials.refresh_token == "new-refresh"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure", ["invalid_grant", "refresh_token_reused", "refresh_token_invalidated"]
)
async def test_permanent_refresh_failure_requires_reauth_without_losing_registration(
    store, monkeypatch, failure
):
    install_profile(store)
    monkeypatch.setattr(auth, "_discovery", AsyncMock(return_value=DISCOVERY))
    monkeypatch.setattr(
        auth, "_request", AsyncMock(side_effect=auth.ChatGPTAuthError(failure))
    )
    with pytest.raises(auth.ChatGPTAuthError):
        await auth.access_token(OWNER, "profile-a")
    profile = store[0][OWNER].profile()
    assert profile.status == "reauth_required"
    assert profile.credentials is None
    assert profile.client_id == CLIENT
    assert not profile.sharing


@pytest.mark.asyncio
async def test_subject_change_fails_closed_and_clears_pending_rotation(
    store, monkeypatch, identity
):
    token, keys = identity
    profile = install_profile(store)
    profile.pending = auth.PendingTokens(
        credentials=profile.credentials,
        id_token=token(sub="other-subject"),
        received_at=time.time(),
        scopes=profile.scopes,
    )
    monkeypatch.setattr(auth, "_discovery", AsyncMock(return_value=DISCOVERY))
    monkeypatch.setattr(auth, "_request", AsyncMock(return_value=keys))
    with pytest.raises(auth.ChatGPTAuthError, match="account_mismatch"):
        await auth.access_token(OWNER, profile.id)
    assert store[0][OWNER].profile().credentials is None
    assert store[0][OWNER].profile().pending is None


@pytest.mark.asyncio
async def test_earliest_refresh_does_not_discard_still_valid_token(store, monkeypatch):
    profile = connected(expiry=time.time() + 30)
    profile.credentials.earliest_refresh_at = time.time() + 20
    install_profile(store, profile)
    request = AsyncMock()
    monkeypatch.setattr(auth, "_request", request)
    assert await auth.access_token(OWNER, profile.id) == "old-access"
    with pytest.raises(auth.ChatGPTAuthError, match="refresh_token_too_early"):
        await auth.access_token(OWNER, profile.id, rejected_token="old-access")
    request.assert_not_awaited()


@pytest.mark.asyncio
async def test_loopback_pkce_state_client_registration_and_identity_only_login(
    store, monkeypatch, identity
):
    token, keys = identity
    exchange = []
    nonce = ""

    async def request(url, **kwargs):
        if url.endswith("openid-configuration"):
            return DISCOVERY
        if url == DISCOVERY["jwks_uri"]:
            return keys
        exchange.append(kwargs["data"])
        assert store[0][OWNER].profiles[0].client_id == CLIENT
        return {"scope": "openid profile email", "id_token": token(nonce=nonce)}

    monkeypatch.setattr(auth, "_request", request)
    login = await auth.start_login(OWNER)
    query = parse_qs(urlsplit(login["authorization_url"]).query)
    nonce = query["nonce"][0]
    assert query["client_id"] == ["dynamic_agent_client"]
    assert query["agent_name_hint"] == ["Vestry"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["resource"] == [auth.RESOURCE]
    host_id = query["ext_agent_host_id"]
    assert "id_token_hint" not in query
    redirect = query["redirect_uri"][0]
    try:
        async with httpx.AsyncClient(trust_env=False) as browser:
            invalid = await browser.get(
                redirect,
                params={"state": "wrong", "code": "secret-code", "client_id": CLIENT},
            )
            assert invalid.status_code == 400
            assert not exchange
            result = await browser.get(
                redirect,
                params={
                    "state": query["state"][0],
                    "code": "secret-code",
                    "client_id": CLIENT,
                },
            )
            assert result.status_code == 200
            assert result.headers["cache-control"] == "no-store"
            assert "history.replaceState" in result.text
            assert "secret-code" not in result.text
        await asyncio.wait_for(auth._attempts[login["id"]].task, 2)
        profile = store[0][OWNER].profile()
        assert auth.login_status(OWNER, login["id"])["status"] == "completed"
        assert (
            profile.subject == "subject-a"
            and profile.credentials is None
            and not profile.sharing
        )
        assert "scope" not in exchange[0]
        assert exchange[0]["client_id"] == CLIENT
        assert len(exchange[0]["code_verifier"]) >= 43
        with pytest.raises(auth.ChatGPTAuthError, match="login_not_found"):
            auth.login_status("other-owner", login["id"])
        reauth = await auth.start_login(OWNER, profile.id, reconsent=True)
        requery = parse_qs(urlsplit(reauth["authorization_url"]).query)
        assert requery["client_id"] == [CLIENT]
        assert requery["ext_agent_host_id"] == host_id
        assert requery["prompt"] == ["consent"]
        assert "agent_name_hint" not in requery
        await auth.cancel_login(OWNER, reauth["id"])
        assert auth.login_status(OWNER, reauth["id"])["status"] == "cancelled"
    finally:
        await auth.close_login_attempts()


@pytest.mark.asyncio
async def test_logout_retries_revocation_then_clears_only_target_account(
    store, monkeypatch
):
    first = install_profile(store, connected(expiry=time.time() + 3600))
    state = store[0][OWNER]
    state.profiles.append(connected(profile_id="profile-b", subject="subject-b"))
    host_id = state.host_id
    monkeypatch.setattr(auth, "_discovery", AsyncMock(return_value=DISCOVERY))
    revoke = AsyncMock(
        side_effect=auth.ChatGPTAuthError("network_error", retryable=True)
    )
    monkeypatch.setattr(auth, "_request", revoke)
    assert await auth.sign_out(OWNER, first.id) is False
    assert revoke.await_count == 2
    saved = store[0][OWNER]
    assert saved.host_id == host_id
    assert saved.active_profile_id is None
    assert saved.profile(first.id).client_id == CLIENT
    assert saved.profile(first.id).credentials is None
    assert saved.profile("profile-b").credentials is not None
    with provider_credentials_scope({"chatgpt": saved.model_dump_json()}):
        assert auth.scoped_profile() is None


@pytest.mark.asyncio
async def test_model_catalog_is_account_scoped_and_filters_hidden_entries(
    store, monkeypatch
):
    install_profile(store, connected(expiry=time.time() + 3600))
    request = AsyncMock(
        return_value={
            "models": [
                {
                    "slug": "gpt-6.1-sol",
                    "display_name": "GPT-6.1 Sol",
                    "visibility": "list",
                },
                {"slug": "hidden", "display_name": "Hidden", "visibility": "hide"},
            ]
        }
    )
    monkeypatch.setattr(auth, "_request", request)
    assert [item["slug"] for item in await auth.list_models(OWNER, "profile-a")] == [
        "gpt-6.1-sol"
    ]
    request.assert_awaited_with(f"{auth.RESOURCE}/models", token="old-access")
    with pytest.raises(auth.ChatGPTAuthError, match="account_not_connected"):
        await auth.list_models("other-owner", "profile-a")


@pytest.mark.asyncio
async def test_hosted_runtime_never_starts_local_oauth(store, monkeypatch):
    monkeypatch.setattr(auth.settings, "runtime_mode", "hosted")
    with pytest.raises(auth.ChatGPTAuthError, match="local_runtime_required"):
        await auth.start_login(OWNER)
    assert not auth._attempts
    assert not store[0]
