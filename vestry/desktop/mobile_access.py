"""Opt-in TLS access to the existing desktop API for explicitly paired devices.

Pairing is issued locally, never by an unauthenticated network request. Only
token hashes are retained. The mobile listener shares the running desktop app
and its database; it does not start another runtime or expose Electron cookies.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import sys
import time
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

PREFIX = "vestry-device."


def access_directory() -> Path | None:
    home = os.environ.get("VESTRY_DATA_HOME")
    return Path(home) / "mobile-access" if home else None


def device_token_allowed(method: str, path: str) -> bool:
    if method == "GET" and path in {
        "/sync/reference",
        "/sync/transactions",
        "/sync/avatar",
    }:
        return True
    if path == "/transactions" and method == "POST":
        return True
    return bool(
        method in {"GET", "PUT", "DELETE"}
        and re.fullmatch(r"/transactions/[0-9a-fA-F-]{36}", path)
    )


def authenticate_device(authorization: str | None) -> dict | None:
    if not authorization or not authorization.startswith("Bearer " + PREFIX):
        return None
    directory = access_directory()
    if directory is None:
        return None
    token = authorization.removeprefix("Bearer ")
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        device_id = str(UUID(parts[1]))
        record = json.loads((directory / "devices" / f"{device_id}.json").read_text())
    except (ValueError, OSError):
        return None
    if record["expires_at"] <= time.time():
        return None
    if not hmac.compare_digest(
        record["token_hash"], hashlib.sha256(token.encode()).hexdigest()
    ):
        return None
    return record


class MobileListenerBoundary:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        from starlette.responses import JSONResponse

        headers = dict(scope.get("headers", []))
        authorization = headers.get(b"authorization", b"").decode("latin1")
        if scope["type"] != "http" or not device_token_allowed(
            scope.get("method"), scope.get("path")
        ):
            response = JSONResponse(
                {"detail": "This endpoint is unavailable to paired devices"},
                status_code=403,
            )
        elif authenticate_device(authorization) is None:
            response = JSONResponse(
                {"detail": "Device binding is invalid or revoked"}, status_code=401
            )
        else:
            # No cookie can override the paired principal on the LAN listener.
            scope = dict(
                scope, headers=[(k, v) for k, v in scope["headers"] if k != b"cookie"]
            )
            return await self.app(scope, receive, send)
        await response(scope, receive, send)


def install_mobile_listener(app) -> None:
    directory = access_directory()
    if directory is None:
        return
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with original(application), AsyncExitStack() as stack:
            lock = asyncio.Lock()
            started = False

            async def ensure_mobile_listener():
                nonlocal started
                async with lock:
                    if not started:
                        await stack.enter_async_context(
                            _mobile_listener(application, directory)
                        )
                        started = True

            application.state.ensure_mobile_listener = ensure_mobile_listener
            application.state.mobile_pairing_lock = asyncio.Lock()
            application.state.mobile_pairings = {}
            if (directory / "listener.json").exists():
                try:
                    await ensure_mobile_listener()
                except (OSError, RuntimeError, TimeoutError):
                    from vestry.logging import get_logger

                    get_logger(__name__).exception("mobile_listener_unavailable")
            yield

    app.router.lifespan_context = lifespan


@asynccontextmanager
async def _mobile_listener(application, directory):
    import uvicorn

    config = json.loads((directory / "listener.json").read_text())

    class AttachedServer(uvicorn.Server):
        @contextmanager
        def capture_signals(self):
            # Electron's primary Uvicorn server owns process signals.
            yield

    server = AttachedServer(
        uvicorn.Config(
            MobileListenerBoundary(application),
            host=config["host"],
            port=config["port"],
            lifespan="off",
            ssl_certfile=str(directory / "certificate.pem"),
            ssl_keyfile=str(directory / "private-key.pem"),
            access_log=False,
            log_config=None,
        )
    )
    # Own the socket here: binding failure must not let Uvicorn's
    # sys.exit terminate Electron's healthy loopback service.
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind((config["host"], config["port"]))
    except OSError:
        listener.close()
        from vestry.logging import get_logger

        get_logger(__name__).exception("mobile_listener_unavailable")
        raise RuntimeError("Mobile connection port is unavailable") from None
    listener.listen(128)
    listener.setblocking(False)
    task = asyncio.create_task(server.serve(sockets=[listener]))
    advertisement = None
    try:
        if sys.platform == "darwin":
            from cryptography import x509
            from cryptography.hazmat.primitives import hashes

            from vestry.desktop.bonjour import (
                BonjourAdvertisement,
                service_name,
            )

            certificate = x509.load_pem_x509_certificate(
                (directory / "certificate.pem").read_bytes()
            )
            try:
                advertisement = BonjourAdvertisement(
                    name=service_name(certificate.fingerprint(hashes.SHA256()).hex()),
                    port=config["port"],
                )
            except OSError:
                from vestry.logging import get_logger

                get_logger(__name__).exception("mobile_bonjour_unavailable")
        async with asyncio.timeout(5):
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("Mobile listener could not start")
                await asyncio.sleep(0.02)
        yield
    finally:
        if advertisement is not None:
            advertisement.close()
        server.should_exit = True
        try:
            async with asyncio.timeout(10):
                await task
        except TimeoutError:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        listener.close()


def _write_private(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(path, "w", opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
        handle.write(content)
    path.chmod(0o600)


def issue_pairing(
    directory: Path, *, actor: str, name: str, url: str, port: int
) -> dict:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    actor = str(UUID(actor))
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if (directory / "listener.json").exists():
        existing = json.loads((directory / "listener.json").read_text())
        if existing["port"] != port:
            raise ValueError(
                "Use the existing mobile listener port; other devices depend on it"
            )
    cert_path = directory / "certificate.pem"
    if not cert_path.exists():
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Vestry Desktop")])
        now = datetime.now(UTC)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=3650))
            .add_extension(
                x509.BasicConstraints(ca=False, path_length=None), critical=True
            )
            .sign(key, hashes.SHA256())
        )
        _write_private(
            directory / "private-key.pem",
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ).decode(),
        )
        _write_private(
            cert_path, cert.public_bytes(serialization.Encoding.PEM).decode()
        )
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    device_id = str(uuid4())
    token = f"{PREFIX}{device_id}.{secrets.token_urlsafe(32)}"
    record = {
        "id": device_id,
        "actor": actor,
        "name": name,
        "expires_at": int(time.time()) + 365 * 86400,
        "token_hash": hashlib.sha256(token.encode()).hexdigest(),
    }
    _write_private(directory / "devices" / f"{device_id}.json", json.dumps(record))
    _write_private(
        directory / "listener.json", json.dumps({"host": "0.0.0.0", "port": port})
    )
    return {
        "version": 1,
        "base_url": url,
        "access_token": token,
        "certificate_sha256": cert.fingerprint(hashes.SHA256()).hex(),
        "device_id": device_id,
        "actor": actor,
        "computer_name": socket.gethostname(),
    }


def pairing_qr_png(pairing: dict) -> bytes:
    """Encode the existing binding locally; never send device grants to a QR service."""
    import io

    import qrcode

    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=4
    )
    # ASCII escapes also preserve non-ASCII computer names on QR readers that
    # do not interpret UTF-8 without an ECI marker.
    qr.add_data(json.dumps(pairing, ensure_ascii=True, separators=(",", ":")))
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def write_pairing_qr(pairing: dict, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(output, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
        handle.write(pairing_qr_png(pairing))


def main() -> None:
    from urllib.parse import urlsplit

    parser = argparse.ArgumentParser(
        description="Issue or revoke a local Vestry device binding"
    )
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument(
        "--owner-user-id",
        type=UUID,
        help="Account UUID to pair; required for new grants",
    )
    parser.add_argument(
        "--url",
        help="HTTPS address reachable by the phone, e.g. https://mac.local:8643",
    )
    parser.add_argument("--name", default="iPhone")
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--qr-output", type=Path, help="Private PNG (defaults beside JSON)"
    )
    parser.add_argument(
        "--render-existing",
        type=Path,
        help="Render a saved pairing as QR without issuing another grant",
    )
    parser.add_argument("--revoke", help="Device UUID to revoke")
    args = parser.parse_args()
    directory = args.home / "mobile-access"
    if args.revoke:
        (directory / "devices" / f"{UUID(args.revoke)}.json").unlink(missing_ok=True)
        print("Device revoked; its next request will be rejected.")
        return
    if args.render_existing:
        if args.url or args.output or args.owner_user_id:
            parser.error(
                "--render-existing cannot be combined with new pairing options"
            )
        pairing = json.loads(args.render_existing.read_text())
        record_path = directory / "devices" / f"{UUID(pairing['device_id'])}.json"
        record = json.loads(record_path.read_text())
        if record["expires_at"] <= time.time() or not hmac.compare_digest(
            record["token_hash"],
            hashlib.sha256(pairing["access_token"].encode()).hexdigest(),
        ):
            parser.error("Saved pairing has expired or been revoked")
        output = args.qr_output or args.render_existing.with_suffix(".png")
        if output.exists():
            parser.error("QR output already exists; choose a new private path")
        write_pairing_qr(pairing, output)
        print(f"Pairing QR saved to {output}")
        return
    if not args.url or not args.output or not args.owner_user_id:
        parser.error("Pairing requires --url, --output and --owner-user-id")
    url = urlsplit(args.url)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.password
        or url.path not in ("", "/")
        or url.query
        or url.fragment
    ):
        parser.error("Use an HTTPS origin without credentials, path, query or fragment")
    if args.output.exists():
        parser.error("Output already exists; choose a new private pairing file")
    qr_output = args.qr_output or args.output.with_suffix(".png")
    if qr_output == args.output or qr_output.exists():
        parser.error("Choose a new QR path separate from the JSON output")
    pairing = issue_pairing(
        directory,
        actor=str(args.owner_user_id),
        name=args.name,
        url=args.url.rstrip("/"),
        port=url.port or 443,
    )
    _write_private(args.output, json.dumps(pairing, ensure_ascii=False))
    write_pairing_qr(pairing, qr_output)
    print(
        f"Pairing saved to {args.output}; QR saved to {qr_output}; "
        f"device {pairing['device_id']}. "
        "Restart Vestry to enable the listener."
    )


if __name__ == "__main__":
    main()
