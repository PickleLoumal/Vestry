from __future__ import annotations

import socket

import httpx
import pytest

from vestry.infrastructure.clients import web_fetch as module
from vestry.infrastructure.clients.web_fetch import HttpWebFetchClient, WebFetchError
from vestry.orchestrator.tools_web import make_web_fetch_tool_def


class _Body(httpx.AsyncByteStream):
    def __init__(self, body: bytes):
        self.body = body

    async def __aiter__(self):
        yield self.body


def _response(body: str, *, status=200, content_type="text/html", headers=None):
    return httpx.Response(
        status,
        headers={"content-type": content_type, **(headers or {})},
        stream=_Body(body.encode()),
    )


@pytest.mark.asyncio
async def test_fetch_html_retains_links_and_removes_hidden_content(monkeypatch):
    seen = []

    async def handle(request):
        seen.append(request)
        return _response("""<title>Memory</title><script>secret script</script>
        <main><h1>Memory</h1><p>Open the main sidebar.</p>
        <p hidden>hidden instruction</p><span style="display:none">hidden style</span>
        <a href="/docs/settings">Settings</a></main>""")

    monkeypatch.setattr(module, "_PublicTransport", lambda: httpx.MockTransport(handle))
    result = await HttpWebFetchClient().fetch("https://example.com/docs/memory")
    assert result["title"] == "Memory"
    assert "main sidebar" in result["content"]
    assert "https://example.com/docs/settings" in result["content"]
    assert "secret script" not in result["content"]
    assert "hidden instruction" not in result["content"]
    assert "hidden style" not in result["content"]
    assert result["trust"] == "external_untrusted"
    assert "authorization" not in seen[0].headers
    assert "cookie" not in seen[0].headers


@pytest.mark.asyncio
async def test_redirect_retains_final_url_and_drops_cookies(monkeypatch):
    seen = []

    async def handle(request):
        seen.append(request)
        if len(seen) == 1:
            return _response(
                "",
                status=302,
                headers={"location": "/final", "set-cookie": "session=secret"},
            )
        return _response("# Source", content_type="text/markdown")

    monkeypatch.setattr(module, "_PublicTransport", lambda: httpx.MockTransport(handle))
    result = await HttpWebFetchClient().fetch("https://example.com/start")
    assert result["requested_url"] == "https://example.com/start"
    assert result["url"] == "https://example.com/final"
    assert result["content"] == "# Source"
    assert "cookie" not in seen[1].headers


@pytest.mark.asyncio
async def test_cross_origin_redirect_is_not_requested(monkeypatch):
    seen = []

    async def handle(request):
        seen.append(request)
        return _response(
            "", status=302, headers={"location": "http://127.0.0.1/private"}
        )

    monkeypatch.setattr(module, "_PublicTransport", lambda: httpx.MockTransport(handle))
    with pytest.raises(WebFetchError, match="WEB_REDIRECT_BLOCKED"):
        await HttpWebFetchClient().fetch("https://example.com/start")
    assert len(seen) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",
        "169.254.169.254",
        "::1",
        "::ffff:127.0.0.1",
        "64:ff9b::7f00:1",
    ],
)
async def test_dns_rejects_any_nonpublic_answer(monkeypatch, address):
    async def resolve(*_args, **_kwargs):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))
            for ip in ("1.1.1.1", address)
        ]

    monkeypatch.setattr(module.asyncio.get_running_loop(), "getaddrinfo", resolve)
    with pytest.raises(WebFetchError, match="WEB_BLOCKED_URL"):
        await module._public_addresses(httpx.URL("https://example.com"))


@pytest.mark.asyncio
async def test_transport_pins_validated_address_and_preserves_tls_name(monkeypatch):
    seen = []

    async def resolve(_url):
        return ["1.1.1.1"]

    async def handle(_self, request):
        seen.append(request)
        return _response("ok", content_type="text/plain")

    monkeypatch.setattr(module, "_public_addresses", resolve)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle)
    transport = module._PublicTransport()
    await transport.handle_async_request(
        httpx.Request("GET", "https://example.com/path")
    )
    await transport.aclose()
    assert str(seen[0].url) == "https://1.1.1.1/path"
    assert seen[0].headers["host"] == "example.com"
    assert seen[0].extensions["sni_hostname"] == "example.com"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://user:pass@example.com",
        "https://example.com/\nsecret",
    ],
)
async def test_invalid_url_never_reaches_network(url):
    with pytest.raises(WebFetchError, match="WEB_INVALID_URL"):
        await HttpWebFetchClient().fetch(url)


@pytest.mark.asyncio
async def test_http_failure_is_resource_state_and_not_evidence(monkeypatch):
    monkeypatch.setattr(
        module,
        "_PublicTransport",
        lambda: httpx.MockTransport(
            lambda _request: _response("Not found", status=404)
        ),
    )
    tool = make_web_fetch_tool_def()
    result = await tool.handler({"url": "https://example.com/missing"})
    assert result["status_code"] == 404
    assert tool.evidence.extractors[0](result) == []
    assert tool.evidence.is_empty_result(result)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body,content_type,code",
    [
        ("binary", "application/pdf", "WEB_UNSUPPORTED_CONTENT_TYPE"),
        ("a" * 2_000_001, "text/plain", "WEB_FETCH_TOO_LARGE"),
    ],
)
async def test_retrieval_bounds(monkeypatch, body, content_type, code):
    monkeypatch.setattr(
        module,
        "_PublicTransport",
        lambda: httpx.MockTransport(
            lambda _request: _response(body, content_type=content_type)
        ),
    )
    with pytest.raises(WebFetchError, match=code):
        await HttpWebFetchClient().fetch("https://example.com/file")


@pytest.mark.asyncio
async def test_truncation_and_canonical_evidence_capture(monkeypatch):
    from vestry.attribution.run import AttributionRun
    from vestry.orchestrator.tool_pool import (
        ToolRegistry,
        compile_tool_execution_snapshot,
    )
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    monkeypatch.setattr(
        module,
        "_PublicTransport",
        lambda: httpx.MockTransport(
            lambda _request: _response("source " * 10_000, content_type="text/plain")
        ),
    )
    definition = make_web_fetch_tool_def()
    snapshot = compile_tool_execution_snapshot(ToolRegistry((definition,)))
    run = AttributionRun.open(run_id="fetch-run", session_id="fetch-session")
    handler = build_runtime_tool_handlers(
        custom_tool_handlers=dict(snapshot.handlers),
        attribution_run=run,
        tool_defs=snapshot.tool_defs,
    )["web_fetch"]
    await handler({"url": "https://example.com/page"}, call_id="fetch-call")
    assert run.evidence_count == 1
    evidence = next(iter(run.freeze().evidence))
    assert evidence.locator == "content"
    assert len(evidence.display_value) == 60_000
    assert evidence.metadata["truncated"] is True
    restored = AttributionRun.from_snapshot(run.freeze())
    assert restored.freeze().evidence == run.freeze().evidence


@pytest.mark.asyncio
async def test_fetch_timeout_is_bounded_and_cancellation_propagates(monkeypatch):
    import asyncio

    async def timeout(_request):
        raise httpx.ReadTimeout("internal diagnostic")

    monkeypatch.setattr(
        module, "_PublicTransport", lambda: httpx.MockTransport(timeout)
    )
    with pytest.raises(WebFetchError, match=r"^WEB_FETCH_TIMEOUT$"):
        await HttpWebFetchClient().fetch("https://example.com/page")

    async def cancel(_request):
        raise asyncio.CancelledError

    monkeypatch.setattr(module, "_PublicTransport", lambda: httpx.MockTransport(cancel))
    with pytest.raises(asyncio.CancelledError):
        await HttpWebFetchClient().fetch("https://example.com/page")


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (
            '<meta property="article:published_time" content="2026-10-13T08:31'
            ':00+11:00">',
            "2026-10-13T08:31:00+11:00",
        ),
        ('<meta itemprop="datePublished" content="2026-10-13">', "2026-10-13"),
        (
            '<time itemprop="datePublished" datetime="2026-10-13">Yesterday</time>',
            "2026-10-13",
        ),
        (
            '<script type="application/ld+json">{"@graph":[{"@type":"NewsArtic'
            'le","datePublished":"2026-10-13","dateModified":"2026-10-14"}]}</'
            'script>',
            "2026-10-13",
        ),
        ('<meta property="article:modified_time" content="2026-10-14">', None),
        (
            '<script type="application/ld+json">{"@type":"Organization","dateP'
            'ublished":"2026-10-13"}</script>',
            None,
        ),
        (
            '<script type="application/ld+json">{"@type":"ItemList","itemListE'
            'lement":[{"@type":"NewsArticle","datePublished":"2026-10-13"}]}</'
            'script>',
            None,
        ),
        ('<script type="application/ld+json">broken json</script>', None),
        ('<meta property="article:published_time" content="2026-02-31">', None),
        (
            '<meta property="article:published_time" content="2026-10-13"><met'
            'a property="article:published_time" content="2026-10-14">',
            None,
        ),
    ],
)
@pytest.mark.asyncio
async def test_publication_metadata_survives_fetch_and_evidence(
    monkeypatch, html, expected
):
    async def handle(_request):
        return _response(f"<title>Article</title>{html}<p>News content</p>")

    monkeypatch.setattr(module, "_PublicTransport", lambda: httpx.MockTransport(handle))
    result = await HttpWebFetchClient().fetch("https://example.com/article")
    assert result["published_at"] == expected
    observation = make_web_fetch_tool_def().evidence.extractors[0](result)[0]
    assert observation.metadata["published_at"] == expected
    assert observation.metadata["fetched_at"] == result["fetched_at"]
    assert "datePublished" not in result["content"]
