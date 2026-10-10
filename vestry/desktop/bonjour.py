"""Publish the Mac listener through Apple's system DNS-SD implementation.

The daemon owns interfaces, address changes, mDNS packets and cache lifetimes.
This adapter only registers the existing TLS service in the asyncio lifecycle.
"""

from __future__ import annotations

import asyncio
import ctypes as c
import socket

from vestry.logging import get_logger

SERVICE_TYPE = "_vestry-ledger._tcp"
NO_AUTO_RENAME = 0x8  # The instance name is the saved pairing identity.
logger = get_logger(__name__)


def service_name(certificate_sha256: str) -> str:
    # DNS-SD instance labels allow 63 bytes. Authentication still uses the full
    # pinned certificate; the name identifies which paired service to resolve.
    return "vestry-" + certificate_sha256.lower()[:32]


class BonjourAdvertisement:
    def __init__(self, *, name: str, port: int) -> None:
        self.loop = asyncio.get_running_loop()
        self.library = c.CDLL("/usr/lib/libSystem.B.dylib")
        self.reference = c.c_void_p()
        self.ready = self.loop.create_future()
        callback_type = c.CFUNCTYPE(
            None,
            c.c_void_p,
            c.c_uint32,
            c.c_int32,
            c.c_char_p,
            c.c_char_p,
            c.c_char_p,
            c.c_void_p,
        )
        self.callback = callback_type(self._registered)
        self.library.DNSServiceRegister.argtypes = [
            c.POINTER(c.c_void_p),
            c.c_uint32,
            c.c_uint32,
            c.c_char_p,
            c.c_char_p,
            c.c_char_p,
            c.c_char_p,
            c.c_uint16,
            c.c_uint16,
            c.c_void_p,
            callback_type,
            c.c_void_p,
        ]
        self.library.DNSServiceRegister.restype = c.c_int32
        for function in ("DNSServiceRefSockFD", "DNSServiceProcessResult"):
            getattr(self.library, function).argtypes = [c.c_void_p]
            getattr(self.library, function).restype = c.c_int32
        self.library.DNSServiceRefDeallocate.argtypes = [c.c_void_p]
        self.library.DNSServiceRefDeallocate.restype = None
        error = self.library.DNSServiceRegister(
            c.byref(self.reference),
            NO_AUTO_RENAME,
            0,
            name.encode(),
            SERVICE_TYPE.encode(),
            b"local.",
            None,
            socket.htons(port),
            0,
            None,
            self.callback,
            None,
        )
        if error:
            raise OSError(error, "Bonjour registration failed")
        self.fd = self.library.DNSServiceRefSockFD(self.reference)
        self.loop.add_reader(self.fd, self._process)

    def _registered(self, _ref, _flags, error, _name, _type, _domain, _context):
        if not self.ready.done():
            # A boolean avoids an unobserved Future exception in the listener.
            self.ready.set_result(error == 0)
        if error:
            logger.error("mobile_bonjour_registration_failed", code=error)

    def _process(self) -> None:
        error = self.library.DNSServiceProcessResult(self.reference)
        if error:
            logger.error("mobile_bonjour_connection_failed", code=error)
            self.close()

    def close(self) -> None:
        if self.reference:
            self.loop.remove_reader(self.fd)
            self.library.DNSServiceRefDeallocate(self.reference)
            self.reference = c.c_void_p()
        if not self.ready.done():
            self.ready.cancel()
