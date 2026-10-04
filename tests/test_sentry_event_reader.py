"""The operator reader preserves raw events and paginated native attachments."""

import json

from scripts.sentry_event import download_event


def test_complete_event_and_all_attachment_bytes_survive_readback(
    monkeypatch, tmp_path
):
    root = "https://sentry.io/api/0/projects/vestry-gl/vestry-sidecar/events/event-id"
    event = json.dumps(
        {
            "eventID": "event-id",
            "entries": [
                {"type": "exception", "data": {"frames": ["FULL_STACK_CANARY"]}},
                {"type": "request", "data": {"body": "原始 body"}},
            ],
            "contexts": {"api_key": "FIELDNAME_CANARY"},
        },
        ensure_ascii=False,
        indent=3,
    ).encode()
    content = b"\x00FULL_BINARY_ATTACHMENT\xff"
    pages = {
        root + "/": (event, ""),
        root + "/attachments/": (
            b'[{"id":"1","name":"vestry-diagnostics.json"}]',
            f'<{root}/attachments/?cursor=next>; rel="next"; results="true"',
        ),
        root + "/attachments/?cursor=next": (
            b'[{"id":"2","name":"vestry-backend.log"}]',
            "",
        ),
        root + "/attachments/1/?download=1": (content, ""),
        root + "/attachments/2/?download=1": (b"FULL_LOG", ""),
    }
    requested = []

    def get(url, token):
        assert token == "local-test-token"
        requested.append(url)
        return pages[url]

    monkeypatch.setattr("scripts.sentry_event.get", get)
    download_event(
        base_url="https://sentry.io",
        org="vestry-gl",
        project="vestry-sidecar",
        event_id="event-id",
        output=tmp_path,
        token="local-test-token",
    )
    assert (tmp_path / "event.json").read_bytes() == event
    assert (tmp_path / "1-vestry-diagnostics.json").read_bytes() == content
    assert (tmp_path / "2-vestry-backend.log").read_bytes() == b"FULL_LOG"
    assert len(json.loads((tmp_path / "attachments.json").read_text())) == 2
    assert set(requested) == set(pages)
