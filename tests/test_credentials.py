import base64

import pytest

from vestry.infrastructure.credentials import CredentialError, CredentialStore

KEY = base64.b64encode(bytes(range(32))).decode()


def test_encrypted_credentials_preserve_actor_binding_across_restart(tmp_path):
    store = CredentialStore(tmp_path, KEY)
    record = {"access_token": "synthetic-access", "refresh_token": "synthetic-refresh"}
    store.write("owner", record)
    path = store._path("owner")
    assert b"synthetic" not in path.read_bytes()
    assert path.stat().st_mode & 0o777 == 0o600
    assert CredentialStore(tmp_path, KEY).read("owner") == record
    assert store.read("other") is None
    store._path("other").write_bytes(path.read_bytes())
    with pytest.raises(CredentialError, match="credentials_unreadable"):
        store.read("other")
    with pytest.raises(CredentialError, match="secure_storage_unavailable"):
        CredentialStore(tmp_path, "").write("owner", {})


def test_failed_credential_write_preserves_record_and_sanitizes_storage_error(
    tmp_path, monkeypatch
):
    store = CredentialStore(tmp_path, KEY)
    store.write("owner", {"token": "original"})

    def fail_replace(_source, _target):
        raise OSError("private filesystem details")

    monkeypatch.setattr("vestry.infrastructure.credentials.os.replace", fail_replace)
    with pytest.raises(CredentialError) as failure:
        store.write("owner", {"token": "replacement"})
    assert str(failure.value) == "secure_storage_unavailable"
    assert store.read("owner") == {"token": "original"}
    assert list(tmp_path.iterdir()) == [store._path("owner")]


@pytest.mark.asyncio
async def test_native_and_platform_credentials_use_one_configured_application_key(
    tmp_path, monkeypatch
):
    from vestry.config import Settings
    from vestry.plugins.gmail import runtime as gmail_runtime
    from vestry.plugins.platform.runtime import get_plugin_platform

    monkeypatch.setenv("VESTRY_CREDENTIAL_KEY", KEY)
    monkeypatch.setenv("VESTRY_DATA_HOME", str(tmp_path))
    settings = Settings(_env_file=None)
    assert settings.credential_encryption_key == KEY
    monkeypatch.setattr("vestry.config.get_settings", lambda: settings)
    monkeypatch.setattr(gmail_runtime, "settings", settings)
    auth = gmail_runtime.get_gmail_auth.__wrapped__()
    platform = get_plugin_platform.__wrapped__()
    try:
        nonce = bytes(range(12))
        encrypted = auth.store.cipher.encrypt(nonce, b"same key material", b"owner")
        assert platform.store._secrets.cipher.decrypt(nonce, encrypted, b"owner") == (
            b"same key material"
        )
    finally:
        await auth.close()
        await platform.close()
