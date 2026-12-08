import asyncio
import base64
import hashlib
import json
import time
from dataclasses import replace
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI

from vestry.infrastructure.credentials import CredentialError, CredentialStore
from vestry.orchestrator.tool_policy import (
    ToolPermissionContext,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest, ToolRegistry
from vestry.orchestrator.tools.gmail import gmail_evidence, make_gmail_tools
from vestry.plugins.gmail.contracts import CATALOG, MimePayload
from vestry.plugins.gmail.errors import GmailError
from vestry.plugins.gmail.mcp import call, create_server
from vestry.plugins.gmail.oauth import SCOPE, GmailAuth
from vestry.plugins.gmail.policy import GmailPreferences, requires_approval
from vestry.plugins.gmail.service import (
    GmailService,
    decode,
    encode,
    mime,
    normalized,
)


@pytest.mark.asyncio
async def test_native_gmail_validates_once_and_rejects_before_network(
    tmp_path, monkeypatch
):
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec, ToolResultSpec
    from vestry.orchestrator.tool_invocation import validate_tool_arguments
    from vestry.orchestrator.tool_outcome import ToolOutcomeKind
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.plugins.gmail.contracts import Search

    requests = []
    validations = []

    def google(request):
        requests.append(request)
        return httpx.Response(200, json={"messages": []})

    auth = auth_fixture(tmp_path, google)
    monkeypatch.setattr("vestry.orchestrator.tools.gmail.get_gmail_auth", lambda: auth)
    validate = Search.model_validate

    def counted(_cls, arguments, **kwargs):
        validations.append(arguments)
        return validate(arguments, **kwargs)

    monkeypatch.setattr(Search, "model_validate", classmethod(counted))
    tool = next(t for t in make_gmail_tools(None) if t.name == "gmail_search_emails")
    # Retain the real producer, preparation and input owner; publication is
    # independent of input rejection and does not need a persisted fixture.
    tool = replace(tool, results=ToolResultSpec(), evidence=ToolEvidenceSpec())
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={tool.name: tool.handler},
        tool_defs=(tool,),
        attribution_run=AttributionRun.open(run_id="gmail-test", session_id="chat"),
        intent_user_id="owner",
    )
    for i, arguments in enumerate(
        [{"max_results": 0}, {"max_results": True}, {"unknown": "field"}]
    ):
        outcome = await handlers[tool.name](
            validate_tool_arguments(tool, arguments), call_id=f"invalid-{i}"
        )
        assert outcome.kind is ToolOutcomeKind.INPUT_REJECTED
        assert len(validations) == i + 1
        assert requests == []
    outcome = await handlers[tool.name](
        validate_tool_arguments(tool, {"query": "synthetic"}), call_id="valid"
    )
    assert outcome.kind is ToolOutcomeKind.SUCCEEDED
    assert len(validations) == 4
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_external_gmail_rejects_invalid_input_before_client(tmp_path):
    from pydantic import ValidationError

    auth = auth_fixture(tmp_path)
    auth.client = lambda: pytest.fail("invalid input must not acquire a network client")
    with pytest.raises(ValidationError):
        await GmailService(auth, "owner", "chat", None).execute("read_email", {})


def auth_fixture(tmp_path, handler=None):
    store = CredentialStore(tmp_path, base64.b64encode(bytes(range(32))).decode())
    auth = GmailAuth(
        store,
        "test-client",
        "test-client-secret",
        httpx.MockTransport(handler or (lambda _: httpx.Response(500))),
    )
    store.write(
        "owner",
        {
            "email": "owner@example.test",
            "access_token": "synthetic-access",
            "refresh_token": "synthetic-refresh",
            "expires_at": time.time() + 3600,
        },
    )
    return auth


def email_raw(identifier="a", *, text="Receipt £25", labels=None):
    return {
        "id": identifier,
        "threadId": "thread-a",
        "internalDate": "100",
        "labelIds": labels or ["INBOX"],
        "payload": {
            "mimeType": "text/plain",
            "headers": [{"name": "Subject", "value": "Receipt"}],
            "body": {"size": len(text.encode()), "data": encode(text.encode())},
        },
    }


@pytest.mark.asyncio
async def test_oauth_pkce_state_owner_and_profile_completion(tmp_path):
    token_request = {}

    def google(request):
        if request.url.path == "/token":
            token_request.update(parse_qs(request.content.decode()))
            return httpx.Response(
                200,
                json={
                    "access_token": "new-access",
                    "refresh_token": "new-refresh",
                    "scope": SCOPE,
                    "expires_in": 3600,
                },
            )
        return httpx.Response(200, json={"emailAddress": "connected@example.test"})

    auth = auth_fixture(tmp_path, google)
    try:
        login = await auth.start("owner")
        query = parse_qs(urlsplit(login["authorization_url"]).query)
        assert query["code_challenge_method"] == ["S256"]
        with pytest.raises(GmailError, match="login_not_found"):
            auth.login_status("other", login["id"])
        redirect = query["redirect_uri"][0]
        async with httpx.AsyncClient(trust_env=False) as client:
            wrong = await client.get(
                redirect, params={"state": "wrong", "code": "code"}
            )
            assert wrong.status_code == 400
            assert auth.login_status("owner", login["id"])["status"] == "pending"
            response = await client.get(
                redirect, params={"state": query["state"][0], "code": "code"}
            )
            assert response.status_code == 200
        await auth.attempts[login["id"]].task
        verifier = token_request["code_verifier"][0]
        assert query["code_challenge"] == [
            encode(hashlib.sha256(verifier.encode()).digest())
        ]
        assert auth.status("owner")["email"] == "connected@example.test"
        assert "access_token" not in json.dumps(auth.login_status("owner", login["id"]))
    finally:
        await auth.close()


@pytest.mark.parametrize(
    ("google_error", "expected"),
    [
        ("access_denied", "consent_denied"),
        ("admin_policy_enforced", "google_admin_policy"),
        ("server_error", "google_auth_failed"),
    ],
)
@pytest.mark.asyncio
async def test_oauth_callback_distinguishes_denial_policy_and_provider_failure(
    tmp_path, google_error, expected
):
    auth = auth_fixture(tmp_path)
    try:
        attempt = await auth.start("owner")
        query = parse_qs(urlsplit(attempt["authorization_url"]).query)
        async with httpx.AsyncClient() as client:
            await client.get(
                query["redirect_uri"][0],
                params={"state": query["state"][0], "error": google_error},
            )
        await auth.attempts[attempt["id"]].task
        assert auth.login_status("owner", attempt["id"])["error"] == expected
    finally:
        await auth.close()


@pytest.mark.asyncio
async def test_cancel_disconnect_and_refresh_failure(tmp_path):
    auth = auth_fixture(
        tmp_path, lambda _: httpx.Response(400, json={"error": "invalid_grant"})
    )
    login = await auth.start("owner")
    await auth.cancel("owner", login["id"])
    assert auth.login_status("owner", login["id"])["status"] == "cancelled"
    await auth.mark_expired("owner", "synthetic-access")
    with pytest.raises(GmailError, match="reauth_required"):
        await auth.access_token("owner")
    assert auth.status("owner")["status"] == "reauth_required"
    assert not await auth.disconnect("owner")
    assert auth.store.read("owner") is None


@pytest.mark.asyncio
async def test_concurrent_refresh_uses_one_exchange(tmp_path):
    calls = []

    def google(request):
        calls.append(request)
        return httpx.Response(200, json={"access_token": "fresh", "expires_in": 3600})

    auth = auth_fixture(tmp_path, google)
    await auth.mark_expired("owner", "synthetic-access")
    assert await asyncio.gather(
        auth.access_token("owner"), auth.access_token("owner")
    ) == ["fresh", "fresh"]
    assert len(calls) == 1
    assert auth.store.read("owner")["refresh_token"] == "synthetic-refresh"


@pytest.mark.asyncio
async def test_mcp_catalog_and_real_call_round_trip(tmp_path):
    from mcp.shared.memory import create_connected_server_and_client_session

    auth = auth_fixture(tmp_path, lambda _: httpx.Response(200, json=email_raw()))
    service = GmailService(auth, "owner", "chat", None)
    async with create_connected_server_and_client_session(
        create_server(service)
    ) as client:
        catalog = await client.list_tools()
        assert len(catalog.tools) == 21
        draft = next(tool for tool in catalog.tools if tool.name == "create_draft")
        assert draft.annotations.destructiveHint is False
        result = await client.call_tool("read_email", {"message_id": "a"})
        assert not result.isError
        assert (
            result.structuredContent["messages"][0]["body"][0]["text"] == "Receipt £25"
        )
    with pytest.raises(GmailError, match="invalid_gmail_arguments"):
        await call(service, "read_email", {"actor": "other", "message_id": "a"})


@pytest.mark.asyncio
@pytest.mark.parametrize("plain_body", ["Debit HK$48", ""])
async def test_readable_message_selects_one_body_and_preserves_part_identity(
    tmp_path, plain_body
):
    raw = email_raw()
    html = (
        "<head><style>secret</style></head><table><tr><td>Debit</td>"
        "<td>HK$<strong>48</strong></td></tr></table><script>hidden</script>"
    )
    raw["payload"] = {
        "mimeType": "multipart/mixed",
        "parts": [
            {
                "partId": "0",
                "mimeType": "multipart/alternative",
                "parts": [
                    {
                        "partId": "0.0",
                        "mimeType": "multipart/related",
                        "headers": [
                            {
                                "name": "Content-Type",
                                "value": 'multipart/related; start="<main>"',
                            }
                        ],
                        "parts": [
                            {
                                "partId": "0.0.0",
                                "mimeType": "image/png",
                                "body": {"data": encode(b"pixel")},
                            },
                            {
                                "partId": "0.0.1",
                                "mimeType": "text/html",
                                "headers": [{"name": "Content-ID", "value": "<main>"}],
                                "body": {"attachmentId": "html"},
                            },
                        ],
                    },
                    {
                        "partId": "0.1",
                        "mimeType": "text/plain",
                        "body": {"data": encode(plain_body.encode())},
                    },
                ],
            },
            {
                "partId": "1",
                "mimeType": "text/plain",
                "filename": "receipt.txt",
                "body": {"attachmentId": "file", "size": 120},
            },
        ],
    }
    paths = []

    def google(request):
        paths.append(request.url.path)
        if paths[-1].endswith("/attachments/html"):
            return httpx.Response(200, json={"data": encode(html.encode())})
        assert request.url.params["format"] == "full"
        return httpx.Response(200, json=raw)

    service = GmailService(auth_fixture(tmp_path, google), "owner", "chat", None)
    output = await call(service, "read_email", {"message_id": "a"})
    batch = await call(service, "batch_read_email", {"message_ids": ["a"]})
    assert output["messages"] == batch["messages"]
    result = output["messages"][0]
    part_id, mime_type = ("0.1", "text/plain") if plain_body else ("0.0.1", "text/html")
    assert result["body"] == [
        {"part_id": part_id, "mime_type": mime_type, "text": "Debit HK$48"}
    ]
    assert result["attachments"] == [
        {
            "part_id": "1",
            "filename": "receipt.txt",
            "mime_type": "text/plain",
            "size": 120,
            "attachment_id": "file",
        }
    ]
    assert len(paths) == (2 if plain_body else 4)
    assert "payload" not in result
    (evidence,) = gmail_evidence(output)
    assert evidence.metadata["part_id"] == part_id
    assert evidence.metadata["message_id"] == "a"
    assert evidence.locator == "messages.0.body.0.text"
    assert gmail_evidence(batch)[0].source_revision == evidence.source_revision


def test_full_mime_tree_binary_content_charset_and_no_arbitrary_text_cutoff():
    raw = email_raw(text="A" * 120_000)
    result = normalized(raw, "user@example.test")
    assert len(result.payload.body.content) == 120_000
    assert "headers" not in result.model_dump(exclude_none=True)
    assert "parts" not in result.model_dump(exclude_none=True)
    raw["payload"] = {
        "mimeType": "multipart/mixed",
        "parts": [
            {
                "mimeType": "text/plain",
                "headers": [
                    {"name": "Content-Type", "value": "text/plain; charset=iso-8859-1"}
                ],
                "body": {"data": encode(b"caf\xe9")},
            },
            {
                "mimeType": "image/png",
                "filename": "test.png",
                "body": {"data": encode(b"image")},
            },
        ],
    }
    result = normalized(raw, "user@example.test")
    assert result.payload.parts[0].body.content == "café"
    assert result.payload.parts[1].body.base64_url_content == encode(b"image")
    observation = gmail_evidence({"messages": [result.model_dump(mode="json")]})[0]
    assert observation.metadata["message_id"] == "a"


@pytest.mark.asyncio
async def test_search_page_keeps_all_results_without_transport_headers_or_compaction(
    tmp_path,
):
    from tests.test_tool_result_projection import _materialize_model_evidence
    from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
    from vestry.orchestrator.tool_result_store import project_tool_model_output
    from vestry.runtime.loop.compaction import ContextCompactor, policy_from_model_info
    from vestry.runtime.providers.model_info import resolve_provider_model_info

    identifiers = [f"message-{index}" for index in range(100)]
    snippet = "Full untruncated search snippet " * 40
    requests = []

    def google(request):
        requests.append(request)
        if request.url.path.endswith("/messages"):
            assert request.url.params["maxResults"] == "100"
            assert request.url.params["pageToken"] == "page-2"
            return httpx.Response(
                200,
                json={
                    "messages": [{"id": value} for value in identifiers],
                    "nextPageToken": "page-3",
                    "resultSizeEstimate": 231,
                },
            )
        raw = email_raw(request.url.path.rsplit("/", 1)[-1])
        raw["snippet"] = snippet
        raw["payload"]["headers"] += [
            {"name": "From", "value": "sender@example.test"},
            {"name": "To", "value": "owner@example.test"},
            {"name": "Date", "value": "Fri, 30 Oct 2026 12:00:00 +0800"},
            {"name": "DKIM-Signature", "value": "signature" * 1500},
            {"name": "Received", "value": "transport" * 1500},
        ]
        selected = {
            value.lower() for value in request.url.params.get_list("metadataHeaders")
        }
        if selected:
            raw["payload"]["headers"] = [
                header
                for header in raw["payload"]["headers"]
                if header["name"].lower() in selected
            ]
        if request.url.params["format"] == "metadata":
            raw["payload"].pop("body")
        return httpx.Response(200, json=raw)

    service = GmailService(auth_fixture(tmp_path, google), "owner", "chat", None)
    output = await call(
        service, "search_emails", {"max_results": 100, "next_page_token": "page-2"}
    )
    assert [message["id"] for message in output["messages"]] == identifiers
    assert output["next_page_token"] == "page-3"
    assert output["result_size_estimate"] == 231
    assert not output["partial"]
    assert all(message["snippet"] == snippet for message in output["messages"])
    assert all(
        "headers" not in message and "parts" not in message
        for message in output["messages"]
    )
    assert "signature" not in json.dumps(output) and "transport" not in json.dumps(
        output
    )
    definition = next(
        tool for tool in make_gmail_tools(None) if tool.name == "gmail_search_emails"
    )
    attached = materialize_tool_evidence(
        definition.name, output, definition.evidence
    ).payload
    materialized = _materialize_model_evidence(
        tool_name=definition.name, output=attached
    )
    model_output = project_tool_model_output(materialized, definition)
    assert len(model_output["messages"]) == 100
    info = resolve_provider_model_info(provider="openai", model="gpt-6.1-terra")
    compaction_policy = policy_from_model_info(info)
    summarizer = AsyncMock()
    provider_input = [
        {"role": "system", "content": "x" * 100_000},
        {
            "type": "function_call_output",
            "call_id": "search",
            "output": json.dumps(model_output, ensure_ascii=False),
        },
    ]
    result = await ContextCompactor(
        policy=compaction_policy, summarizer=summarizer
    ).compact_if_needed(
        provider_input,
        provider_input=provider_input,
        run_id="gmail-search-regression",
    )
    assert result.checkpoint is None
    summarizer.assert_not_awaited()

    full = await call(
        service, "read_email", {"message_id": identifiers[0], "format": "full"}
    )
    assert "signature" in json.dumps(full)
    assert full["messages"][0]["payload"]["body"]["content"] == "Receipt £25"
    assert not requests[-1].url.params.get_list("metadataHeaders")
    observations = gmail_evidence(full)
    assert not any(
        "signature" in item.display_value or "transport" in item.display_value
        for item in observations
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,arguments",
    [
        ("search_emails", {"query": "in:inbox"}),
        ("read_email", {"message_id": "a"}),
        ("batch_read_email", {"message_ids": ["a", "b"]}),
        ("read_email_thread", {"thread_id": "thread-a"}),
    ],
)
async def test_empty_email_headers_survive_mcp_and_evidence_attachment(
    tmp_path, name, arguments
):
    from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence

    def google(request):
        raw = email_raw()
        raw["payload"]["headers"] = [
            {"name": "Subject", "value": ""},
            {"name": "Cc", "value": "  "},
            {"name": "From", "value": "sender@example.test"},
        ]
        if request.url.path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": "a"}, {"id": "b"}]})
        if "/threads/" in request.url.path:
            return httpx.Response(200, json={"id": "thread-a", "messages": [raw]})
        raw["id"] = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json=raw)

    service = GmailService(auth_fixture(tmp_path, google), "owner", "chat", None)
    output = await call(service, name, arguments)
    definition = next(
        tool for tool in make_gmail_tools(None) if tool.name == f"gmail_{name}"
    )
    attached = materialize_tool_evidence(
        definition.name, output, definition.evidence
    ).payload
    messages = attached["messages"] or attached["threads"][0]["messages"]
    message = messages[0]
    message_headers = (message if name != "search_emails" else message["payload"])[
        "headers"
    ]
    assert message_headers[0]["value"] == ""
    assert attached["evidence"]
    observations = gmail_evidence(output)
    assert all(
        item.display_value.strip() and item.label.strip() for item in observations
    )
    assert any(item.locator.endswith("headers.2.value") for item in observations)


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["search_emails", "batch_read_email"])
async def test_message_reads_overlap_reuse_connection_and_preserve_partial_order(
    tmp_path, monkeypatch, name
):
    active = peak = 0
    ids = [str(index) for index in range(12)]

    async def google(request):
        nonlocal active, peak
        if request.url.path.endswith("/messages"):
            return httpx.Response(
                200, json={"messages": [{"id": identifier} for identifier in ids]}
            )
        identifier = request.url.path.rsplit("/", 1)[-1]
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep((12 - int(identifier)) / 1000)
            return (
                httpx.Response(404)
                if identifier == "3"
                else httpx.Response(200, json=email_raw(identifier))
            )
        finally:
            active -= 1

    auth = auth_fixture(tmp_path, google)
    clients = []
    factory = auth.client

    def client():
        value = factory()
        clients.append(value)
        return value

    monkeypatch.setattr(auth, "client", client)
    service = GmailService(auth, "owner", "chat", None)
    output = await call(
        service,
        name,
        {"max_results": 12} if name == "search_emails" else {"message_ids": ids},
    )
    assert 1 < peak < len(ids)
    assert len(clients) == 1 and clients[0].is_closed
    assert [message["id"] for message in output["messages"]] == [
        identifier for identifier in ids if identifier != "3"
    ]
    assert output["errors"] == [{"id": "3", "code": "gmail_resource_not_found"}]
    assert output["partial"]


@pytest.mark.asyncio
async def test_draft_sparse_patch_preserves_attachments_and_classification(tmp_path):
    original = EmailMessage()
    original["To"] = "old@example.test"
    original["From"] = "owner@example.test"
    original["Subject"] = "Old"
    original.set_content("Original body")
    original.add_attachment(
        b"binary payload", maintype="application", subtype="pdf", filename="file.pdf"
    )
    writes = []

    def google(request):
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "id": "draft",
                    "message": {
                        "id": "old-message",
                        "threadId": "thread",
                        "raw": encode(original.as_bytes()),
                        "classificationLabelValues": [{"labelId": "classification"}],
                    },
                },
            )
        writes.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "draft",
                "message": {"id": "new-message", "threadId": "thread"},
            },
        )

    service = GmailService(auth_fixture(tmp_path, google), "owner", "chat", None)
    result = await service.execute(
        "update_draft",
        {
            "draft_id": "draft",
            "subject": "Changed",
            "to": "",
            "from_address": "",
            "response_fields": ["id"],
        },
    )
    updated = BytesParser(policy=policy.default).parsebytes(
        decode(writes[0]["message"]["raw"])
    )
    assert (
        updated["Subject"] == "Changed"
        and updated["To"] is None
        and updated["From"] is None
    )
    assert (
        next(updated.iter_attachments()).get_payload(decode=True) == b"binary payload"
    )
    assert writes[0]["message"]["classificationLabelValues"] == [
        {"labelId": "classification"}
    ]
    assert result["drafts"] == [{"id": "draft"}]


@pytest.mark.asyncio
async def test_send_reply_me_classification_and_unknown_outcome_not_retried(tmp_path):
    requests = []

    def google(request):
        requests.append(request)
        if request.method == "GET":
            raw = email_raw()
            raw["payload"]["headers"].append(
                {"name": "Message-ID", "value": "<original@example.test>"}
            )
            return httpx.Response(200, json=raw)
        raise httpx.ReadTimeout("synthetic", request=request)

    service = GmailService(auth_fixture(tmp_path, google), "owner", "chat", None)
    with pytest.raises(GmailError, match="gmail_write_outcome_unknown"):
        await service.execute(
            "send_email",
            {
                "to": "me, Other <other@example.test>",
                "subject": "Receipt",
                "reply_message_id": "a",
                "payload": {
                    "mime_type": "text/html",
                    "body": {"content": "<p>Thank you</p>"},
                },
                "classification_label_values": [
                    {
                        "label_id": "label",
                        "fields": [{"field_id": "field", "selection": "choice"}],
                    }
                ],
            },
        )
    assert len(requests) == 2
    body = json.loads(requests[-1].content)
    message = BytesParser(policy=policy.default).parsebytes(decode(body["raw"]))
    assert (
        "owner@example.test" in message["To"] and "other@example.test" in message["To"]
    )
    assert (
        message["In-Reply-To"] == "<original@example.test>"
        and body["threadId"] == "thread-a"
    )
    assert body["classificationLabelValues"][0]["fields"][0]["selection"] == "choice"


def test_inline_mime_and_empty_parts_match_plugin_contract():
    message = mime(
        MimePayload.model_validate(
            {
                "mime_type": "image/png",
                "filename": "a.png",
                "content_id": "image1",
                "body": {"base64_url_content": encode(b"png")},
            }
        )
    )
    assert message["Content-ID"] == "<image1>"
    assert message.get_content_disposition() == "inline"
    assert mime(MimePayload(mime_type="text/plain")).get_content() == "\n"


@pytest.mark.asyncio
async def test_forward_retains_original_mime_and_attachments(tmp_path):
    original = EmailMessage()
    original["Subject"] = "Source"
    original.set_content("Body")
    original.add_attachment(
        b"sheet", maintype="application", subtype="octet-stream", filename="file.xlsx"
    )
    sent = []

    def google(request):
        if request.method == "GET":
            return httpx.Response(
                200, json={"id": "a", "raw": encode(original.as_bytes())}
            )
        sent.append(
            BytesParser(policy=policy.default).parsebytes(
                decode(json.loads(request.content)["raw"])
            )
        )
        return httpx.Response(200, json={"id": "sent", "threadId": "new-thread"})

    service = GmailService(auth_fixture(tmp_path, google), "owner", "chat", None)
    result = await service.execute(
        "forward_emails", {"message_ids": ["", "a", "a"], "to": "me"}
    )
    assert result["affected_ids"] == ["a"] and len(sent) == 1
    forwarded = next(sent[0].iter_attachments()).get_payload()[0]
    assert next(forwarded.iter_attachments()).get_payload(decode=True) == b"sheet"


@pytest.mark.asyncio
async def test_bulk_collects_pages_before_archive_and_reports_partial_failure(tmp_path):
    calls = []

    def google(request):
        calls.append((request.method, request.url.path, str(request.url.query)))
        if request.url.path.endswith("/messages"):
            if "pageToken" not in request.url.params:
                return httpx.Response(
                    200, json={"messages": [{"id": "a"}], "nextPageToken": "next"}
                )
            return httpx.Response(200, json={"messages": [{"id": "b"}]})
        if request.url.path.endswith("/labels"):
            return httpx.Response(
                200, json={"labels": [{"id": "label", "name": "Receipts"}]}
            )
        assert json.loads(request.content) == {
            "ids": ["a", "b"],
            "addLabelIds": ["label"],
            "removeLabelIds": ["INBOX"],
        }
        return httpx.Response(204)

    service = GmailService(auth_fixture(tmp_path, google), "owner", "chat", None)
    result = await service.execute(
        "bulk_label_matching_emails",
        {"query": "in:inbox", "label_name": "Receipts", "archive": True},
    )
    assert result["affected_ids"] == ["a", "b"]
    assert [row[0] for row in calls] == ["GET", "GET", "GET", "POST"]


@pytest.mark.asyncio
async def test_attachment_verified_parent_and_owned_workspace(tmp_path):
    def google(request):
        raw = email_raw()
        raw["payload"]["parts"] = [
            {
                "partId": "1",
                "mimeType": "text/plain",
                "filename": "../receipt.txt",
                "body": {"attachmentId": "attachment", "size": 4},
            }
        ]
        if request.url.path.endswith("/attachments/attachment"):
            return httpx.Response(200, json={"data": encode(b"paid")})
        return httpx.Response(200, json=raw)

    workspace = AsyncMock()
    workspace.session_data_binding.return_value = None
    service = GmailService(auth_fixture(tmp_path, google), "owner", "chat", workspace)
    result = await service.execute(
        "read_attachment", {"message_id": "a", "filename": "../receipt.txt"}
    )
    assert result["attachment"]["preview"] == "paid"
    kwargs = workspace.stage_session_data_file.call_args.kwargs
    assert kwargs["owner_id"] == "owner" and kwargs["session_id"] == "chat"
    assert ".." not in kwargs["relative_path"]
    with pytest.raises(GmailError, match="attachment_not_found"):
        await service.execute(
            "read_attachment", {"message_id": "a", "attachment_id": "guessed"}
        )


@pytest.mark.parametrize(
    "name,auto",
    [
        ("read_email", False),
        ("create_draft", False),
        ("create_label", False),
        ("send_email", True),
        ("delete_emails", True),
    ],
)
def test_codex_approval_modes(name, auto):
    capability = next(item for item in CATALOG if item.name == name)
    assert requires_approval(capability, "auto") is auto
    assert requires_approval(capability, "prompt")
    assert requires_approval(capability, "writes") is capability.write
    assert not requires_approval(capability, "approve")


def test_complete_gmail_catalog_compiles_for_execution_startup():
    tools = make_gmail_tools(None)
    registry = ToolRegistry(tools)
    assert len(registry.tool_defs) == len(CATALOG)
    for capability, tool in zip(CATALOG, registry.tool_defs, strict=True):
        claims = tool.catalog.resource_claims
        assert len(claims) == 1
        assert claims[0].resource_type == "gmail_mailbox"
        assert claims[0].access == ("write" if capability.write else "read")


@pytest.mark.asyncio
async def test_actor_preferences_are_the_single_permission_gate(tmp_path, monkeypatch):
    auth = auth_fixture(tmp_path)
    monkeypatch.setattr("vestry.orchestrator.tools.gmail.get_gmail_auth", lambda: auth)
    tool = next(
        item for item in make_gmail_tools(None) if item.name == "gmail_send_email"
    )
    engine = build_default_tool_policy_engine()
    context = ToolPermissionContext(
        "call", tool.name, {}, tool, ToolPoolRequest(), actor_id="owner"
    )
    assert engine.evaluate(context).decision == "ask"
    await auth.set_preferences(
        "owner", GmailPreferences(default_tools_approval_mode="approve")
    )
    assert engine.evaluate(context).decision == "allow"
    await auth.set_preferences("owner", GmailPreferences(enabled=False))
    assert engine.evaluate(context).decision == "deny"


@pytest.mark.asyncio
async def test_router_does_not_return_credentials_and_isolates_login(
    tmp_path, monkeypatch
):
    from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
    from vestry.presentation.routers import gmail

    auth = auth_fixture(tmp_path)
    monkeypatch.setattr(gmail, "get_gmail_auth", lambda: auth)
    app = FastAPI()
    app.include_router(gmail.router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=__import__("uuid").UUID(int=1),
        username="owner",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        response = await client.get("/plugins/gmail")
        assert response.status_code == 200
        assert "synthetic-access" not in response.text
        response = await client.get("/plugins/gmail/login/unknown")
        assert response.status_code == 404


@pytest.mark.asyncio
async def test_unreadable_credentials_are_sanitized_by_mcp_and_batch_results(tmp_path):
    auth = auth_fixture(tmp_path)
    auth.store._path("owner").write_bytes(b"private damaged ciphertext")
    service = GmailService(auth, "owner", "chat", None)
    with pytest.raises(GmailError, match=r"^credentials_unreadable$"):
        await call(service, "read_email", {"message_id": "a"})
    result = await call(service, "batch_read_email", {"message_ids": ["a", "b"]})
    assert [failure["code"] for failure in result["errors"]] == [
        "credentials_unreadable",
        "credentials_unreadable",
    ]
    assert "private" not in json.dumps(result)
    assert auth.status("owner")["status"] == "reauth_required"


@pytest.mark.parametrize("required", ["gmail_not_connected", "reauth_required"])
def test_disconnected_actor_cannot_search_or_request_write_approval(
    tmp_path, monkeypatch, required
):
    auth = auth_fixture(tmp_path)
    if required == "gmail_not_connected":
        auth.store.delete("owner")
    else:
        auth.store.write("owner", {"reauth_required": True})
    monkeypatch.setattr("vestry.orchestrator.tools.gmail.get_gmail_auth", lambda: auth)
    for tool in make_gmail_tools(None):
        decision = build_default_tool_policy_engine().evaluate(
            ToolPermissionContext(
                "call", tool.name, {}, tool, ToolPoolRequest(), actor_id="owner"
            )
        )
        assert (decision.decision, decision.rule_id) == ("deny", required)


def test_unreadable_credentials_deny_native_tool_permission(tmp_path, monkeypatch):
    auth = auth_fixture(tmp_path)
    auth.store._path("owner").write_bytes(b"private damaged ciphertext")
    monkeypatch.setattr("vestry.orchestrator.tools.gmail.get_gmail_auth", lambda: auth)
    tool = next(
        item for item in make_gmail_tools(None) if item.name == "gmail_send_email"
    )
    decision = build_default_tool_policy_engine().evaluate(
        ToolPermissionContext(
            "call", tool.name, {}, tool, ToolPoolRequest(), actor_id="owner"
        )
    )
    assert decision.decision == "deny"
    assert decision.rule_id == "gmail-credentials-unavailable"


@pytest.mark.asyncio
async def test_unreadable_credentials_are_sanitized_at_http_boundaries(
    tmp_path, monkeypatch
):
    from uuid import UUID

    from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
    from vestry.presentation.routers import gmail

    user = CurrentUser(
        id=UUID(int=1),
        username="owner",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    auth = auth_fixture(tmp_path)
    auth.store._path(user.actor).write_bytes(b"private damaged ciphertext")
    monkeypatch.setattr(gmail, "get_gmail_auth", lambda: auth)
    app = FastAPI()
    app.include_router(gmail.router)
    app.dependency_overrides[get_current_user] = lambda: user
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://test"
    ) as client:
        for method, path in (
            ("GET", "/plugins/gmail/settings"),
            ("GET", "/plugins/gmail/messages/a"),
            ("PUT", "/plugins/gmail/settings"),
        ):
            response = await client.request(
                method, path, json={} if method == "PUT" else None
            )
            assert response.status_code == 409
            assert response.json() == {"detail": {"code": "credentials_unreadable"}}

        def fail_delete(_actor):
            raise CredentialError("secure_storage_unavailable")

        monkeypatch.setattr(auth.store, "delete", fail_delete)
        response = await client.delete("/plugins/gmail")
        assert response.status_code == 409
        assert response.json() == {"detail": {"code": "secure_storage_unavailable"}}


def test_primary_mail_reads_are_declared_after_resume_and_respect_admission():
    from vestry.orchestrator.tool_invocation import (
        ToolInvocationResolutionError,
        resolve_effective_tool_call,
    )
    from vestry.orchestrator.tool_pool import compile_tool_execution_snapshot
    from vestry.orchestrator.tool_runtime_state import ToolRuntimeState

    registry = ToolRegistry(make_gmail_tools(None))
    reads = {
        "gmail_search_emails": {"query": "receipt"},
        "gmail_read_email": {"message_id": "m"},
        "gmail_read_email_thread": {"thread_id": "t"},
    }
    resumed = ToolRuntimeState.from_dict(ToolRuntimeState().to_dict())
    snapshot = compile_tool_execution_snapshot(registry)
    assert {tool["name"] for tool in snapshot.provider_tools()} == set(reads)
    for name, arguments in reads.items():
        result = resolve_effective_tool_call(
            call_id="read",
            wire_tool_name=name,
            wire_arguments=arguments,
            snapshot=snapshot,
            advertised_names=snapshot.prepared_provider_tools(
                resumed.discovered_capabilities
            ).function_names,
            runtime_state=resumed,
        )
        assert result.tool_def.name == name
    for request in (
        ToolPoolRequest(disabled_tool_names=frozenset(reads)),
        ToolPoolRequest(mode="automation"),
    ):
        restricted = compile_tool_execution_snapshot(registry, request)
        assert restricted.provider_tools() == []
        with pytest.raises(ToolInvocationResolutionError) as error:
            resolve_effective_tool_call(
                call_id="read",
                wire_tool_name="gmail_search_emails",
                wire_arguments={},
                snapshot=restricted,
                advertised_names=restricted.prepared_provider_tools(
                    resumed.discovered_capabilities
                ).function_names,
                runtime_state=resumed,
            )
        assert error.value.code == "capability_not_admitted"
