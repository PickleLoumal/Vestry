"""Shared page-result contract and public URL validation for web retrieval."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict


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
    if len(value) > 8192 or any(ord(char) < 32 for char in value):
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
