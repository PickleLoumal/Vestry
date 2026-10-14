"""Anonymous, bounded public-page retrieval, independent of model providers."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from datetime import UTC, datetime
from html.parser import HTMLParser
from typing import ClassVar, Literal
from urllib.parse import urljoin

import httpx
from pydantic import BaseModel, ConfigDict

from .web_publication_date import PublicationDateParser


class WebFetchError(ValueError):
    """A stable, value-free fetch failure suitable for tool error handling."""


class WebFetchResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requested_url: str
    url: str
    status_code: int
    content_type: str
    title: str
    content: str
    fetched_at: str
    published_at: str | None = None
    truncated: bool
    trust: Literal["external_untrusted"] = "external_untrusted"


def _url(value: str) -> httpx.URL:
    if len(value) > 2048 or any(ord(char) < 32 for char in value):
        raise WebFetchError("WEB_INVALID_URL")
    try:
        url = httpx.URL(value)
        if url.scheme not in {"http", "https"} or not url.host or url.userinfo:
            raise WebFetchError("WEB_INVALID_URL")
        return url.copy_with(fragment=None)
    except httpx.InvalidURL as exc:
        raise WebFetchError("WEB_INVALID_URL") from exc


async def _public_addresses(url: httpx.URL) -> list[str]:
    answers = await asyncio.get_running_loop().getaddrinfo(
        url.host,
        url.port or (443 if url.scheme == "https" else 80),
        type=socket.SOCK_STREAM,
    )
    addresses = list(dict.fromkeys(answer[4][0] for answer in answers))
    if not addresses:
        raise WebFetchError("WEB_DNS_FAILED")
    for address in addresses:
        ip = ipaddress.ip_address(address)
        # Reject transition mechanisms as well as private/multicast addresses.
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or (
                isinstance(ip, ipaddress.IPv6Address)
                and (
                    ip.ipv4_mapped
                    or ip.sixtofour
                    or ip.teredo
                    or ip in ipaddress.ip_network("64:ff9b::/96")
                )
            )
        ):
            raise WebFetchError("WEB_BLOCKED_URL")
    return sorted(addresses, key=lambda address: ipaddress.ip_address(address).version)


class _PublicTransport(httpx.AsyncHTTPTransport):
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        addresses = await _public_addresses(request.url)
        # Connect to a validated literal, retaining Host and TLS verification of
        # the original name. No second DNS lookup can rebind it to a private IP.
        pinned = httpx.Request(
            request.method,
            request.url.copy_with(host=addresses[0]),
            headers=request.headers,
            stream=request.stream,
            extensions={**request.extensions, "sni_hostname": request.url.host},
        )
        return await super().handle_async_request(pinned)


class _PageText(HTMLParser):
    """Linear, non-executing visible-text extraction retaining ordinary links."""

    _void: ClassVar[set[str]] = {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
    _hidden: ClassVar[set[str]] = {
        "script",
        "style",
        "noscript",
        "template",
        "iframe",
        "object",
        "embed",
    }
    _blocks: ClassVar[set[str]] = {
        "p",
        "div",
        "section",
        "article",
        "main",
        "li",
        "tr",
        "h1",
        "h2",
        "h3",
        "h4",
        "pre",
    }

    def __init__(self, url: str):
        super().__init__(convert_charrefs=True)
        self.url = url
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self.stack: list[tuple[str, bool, str | None]] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        style = re.sub(r"\s+|!important", "", attributes.get("style") or "").lower()
        hidden = bool(self.stack and self.stack[-1][1]) or (
            tag in self._hidden
            or "hidden" in attributes
            or (attributes.get("aria-hidden") or "").lower() == "true"
            or any(
                value in style
                for value in (
                    "display:none",
                    "visibility:hidden",
                    "visibility:collapse",
                )
            )
        )
        href = urljoin(self.url, attributes.get("href") or "") if tag == "a" else None
        if href and not href.startswith(("https://", "http://")):
            href = None
        if not hidden and tag in self._blocks | {"br", "hr"}:
            self.parts.append("\n")
        if not hidden and tag in {"td", "th"}:
            self.parts.append(" | ")
        if tag not in self._void:
            if len(self.stack) >= 512:
                raise WebFetchError("WEB_HTML_TOO_DEEP")
            self.stack.append((tag, hidden, href))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self._void:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            name, hidden, href = self.stack[index]
            if name != tag:
                continue
            del self.stack[index:]
            if not hidden:
                if href:
                    self.parts.append(f" ({href}) ")
                if tag in self._blocks:
                    self.parts.append("\n")
            break

    def handle_data(self, data):
        if self.stack and self.stack[-1][1]:
            return
        if self.stack and self.stack[-1][0] == "title":
            self.title_parts.append(data)
        self.parts.append(data)


class HttpWebFetchClient:
    async def fetch(self, url: str) -> dict:
        try:
            async with asyncio.timeout(30):
                return await self._fetch(_url(url))
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise WebFetchError("WEB_FETCH_TIMEOUT") from exc
        except (httpx.HTTPError, OSError) as exc:
            raise WebFetchError("WEB_FETCH_UNAVAILABLE") from exc

    async def _fetch(self, original: httpx.URL) -> dict:
        current = original
        async with httpx.AsyncClient(
            transport=_PublicTransport(),
            trust_env=False,
            follow_redirects=False,
            timeout=20,
            headers={
                "User-Agent": "Vestry-WebFetch/1.0",
                "Accept-Encoding": "identity",
            },
        ) as client:
            for hop in range(6):
                # No cookies or credentials are forwarded, including across redirects.
                client.cookies.clear()
                async with client.stream("GET", current) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location or hop == 5:
                            raise WebFetchError("WEB_REDIRECT_LIMIT")
                        target = _url(urljoin(str(current), location))
                        if (target.scheme, target.host, target.port) != (
                            original.scheme,
                            original.host,
                            original.port,
                        ):
                            raise WebFetchError("WEB_REDIRECT_BLOCKED")
                        current = target
                        continue
                    content_type = (
                        response.headers.get("content-type", "")
                        .split(";", 1)[0]
                        .strip()
                        .lower()
                    )
                    if not (
                        content_type.startswith("text/")
                        or content_type
                        in {
                            "application/json",
                            "application/xml",
                            "application/xhtml+xml",
                        }
                        or content_type.endswith(("+json", "+xml"))
                    ):
                        raise WebFetchError("WEB_UNSUPPORTED_CONTENT_TYPE")
                    if (
                        response.headers.get("content-encoding", "identity")
                        != "identity"
                    ):
                        raise WebFetchError("WEB_UNSUPPORTED_CONTENT_ENCODING")
                    body = bytearray()
                    async for chunk in response.aiter_raw():
                        body.extend(chunk)
                        if len(body) > 2_000_000:
                            raise WebFetchError("WEB_FETCH_TOO_LARGE")
                    try:
                        content = body.decode(
                            response.encoding or "utf-8", errors="replace"
                        )
                    except LookupError as exc:
                        raise WebFetchError("WEB_UNSUPPORTED_CHARSET") from exc
                    if "\x00" in content:
                        raise WebFetchError("WEB_UNSUPPORTED_CONTENT_TYPE")
                    title = str(current)
                    published_at = None
                    if content_type in {"text/html", "application/xhtml+xml"}:
                        publication = PublicationDateParser()
                        publication.feed(content)
                        published_at = publication.published_at
                        parser = _PageText(str(current))
                        parser.feed(content)
                        content = re.sub(
                            r"\n[ \t]*\n+", "\n\n", "".join(parser.parts)
                        ).strip()
                        title = "".join(parser.title_parts).strip() or title
                    return WebFetchResult(
                        requested_url=str(original),
                        url=str(current),
                        status_code=response.status_code,
                        content_type=content_type,
                        title=title[:500],
                        content=content[:60_000],
                        fetched_at=datetime.now(UTC).isoformat(),
                        published_at=published_at,
                        truncated=len(content) > 60_000,
                    ).model_dump(mode="json")
        raise WebFetchError("WEB_REDIRECT_LIMIT")
