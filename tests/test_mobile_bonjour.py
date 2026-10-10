"""Exercise macOS system Bonjour; no scan or access to user ledger data."""

import asyncio
import sys
from uuid import uuid4

import pytest

from vestry.desktop.bonjour import SERVICE_TYPE, BonjourAdvertisement, service_name

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS DNS-SD")


async def test_system_can_resolve_paired_identity_after_listener_restart():
    # The same pinned identity survives a listener port/address change.
    name = service_name(uuid4().hex + uuid4().hex)
    for port in (18643, 18644):
        registration = BonjourAdvertisement(name=name, port=port)
        try:
            assert await asyncio.wait_for(registration.ready, 5)
            resolver = await asyncio.create_subprocess_exec(
                "/usr/bin/dns-sd",
                "-L",
                name,
                SERVICE_TYPE,
                "local.",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            try:
                async with asyncio.timeout(8):
                    while True:
                        line = await resolver.stdout.readline()
                        assert line, "DNS-SD lookup exited before resolving"
                        if f":{port}".encode() in line:
                            assert b".local." in line
                            break
            finally:
                if resolver.returncode is None:
                    resolver.terminate()
                await resolver.wait()
        finally:
            registration.close()
        assert not registration.reference
