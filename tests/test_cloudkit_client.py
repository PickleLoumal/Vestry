import io
import json
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

import pytest

from scripts.cloudkit_probe import roundtrip
from vestry.infrastructure.clients import cloudkit


def client():
    return cloudkit.CloudKitPrivateClient(
        "iCloud.com.example.trial", "api-secret", "web+secret/="
    )


def test_roundtrip_uses_private_database_rotates_token_and_deletes(monkeypatch):
    requests = []

    def send(request, **_kwargs):
        requests.append(request)
        body = json.loads(request.data)
        query = parse_qs(urlsplit(request.full_url).query)
        assert query["ckWebAuthToken"] == [
            "web+secret/=" if len(requests) == 1 else "rotated"
        ]
        assert "/development/private/" in request.full_url
        if len(requests) == 1:
            record = body["operations"][0]["record"]
            send.record = {**record, "recordChangeTag": "v1"}
        elif len(requests) == 3:
            operation = body["operations"][0]
            assert operation["operationType"] == "delete"
            assert operation["record"]["recordChangeTag"] == "v1"
        return io.BytesIO(
            json.dumps({"records": [send.record], "ckWebAuthToken": "rotated"}).encode()
        )

    monkeypatch.setattr(cloudkit, "urlopen", send)
    roundtrip(client())
    assert len(requests) == 3


@pytest.mark.parametrize("status", [200, 421])
def test_authentication_errors_are_sanitized(monkeypatch, status):
    def send(request, **_kwargs):
        data = json.dumps(
            {"serverErrorCode": "AUTHENTICATION_REQUIRED", "reason": "api-secret"}
        ).encode()
        if status != 200:
            raise HTTPError(request.full_url, status, "secret", {}, io.BytesIO(data))
        return io.BytesIO(data)

    monkeypatch.setattr(cloudkit, "urlopen", send)
    with pytest.raises(
        cloudkit.CloudKitError, match="AUTHENTICATION_REQUIRED"
    ) as error:
        client().account_available()
    assert "secret" not in str(error.value)


def test_per_record_conflict_is_not_reported_as_success(monkeypatch):
    monkeypatch.setattr(
        cloudkit,
        "urlopen",
        lambda *_a, **_k: io.BytesIO(b'{"records":[{"serverErrorCode":"CONFLICT"}]}'),
    )
    with pytest.raises(cloudkit.CloudKitError, match="CONFLICT"):
        client().delete_probe("probe", "stale-version")


def test_transport_error_does_not_expose_url(monkeypatch):
    def send(request, **_kwargs):
        raise URLError(request.full_url)

    monkeypatch.setattr(cloudkit, "urlopen", send)
    with pytest.raises(cloudkit.CloudKitError, match="TRANSPORT_ERROR") as error:
        client().account_available()
    assert "secret" not in str(error.value)


def test_readback_failure_still_cleans_up():
    class Fake:
        deleted = False

        def create_probe(self, _name, _payload):
            return {"recordChangeTag": "v1"}

        def fetch_probe(self, _name):
            raise cloudkit.CloudKitError("NETWORK_FAILURE")

        def delete_probe(self, _name, _tag):
            self.deleted = True

    fake = Fake()
    with pytest.raises(cloudkit.CloudKitError, match="NETWORK_FAILURE"):
        roundtrip(fake)
    assert fake.deleted
