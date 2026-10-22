from __future__ import annotations

import socket

import httpx
import pytest

from vestry.infrastructure.clients import web_fetch as module
from vestry.infrastructure.clients.deepseek_web_search import DeepSeekWebSearchClient
from vestry.infrastructure.clients.web_fetch import WebFetchError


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
        await DeepSeekWebSearchClient(api_key="test").fetch(url)
