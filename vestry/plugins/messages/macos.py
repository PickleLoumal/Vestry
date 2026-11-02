"""macOS framework boundary for the native Messages plugin.

The database and the plugin's actor/chat permissions belong to other owners.
This module only decodes Apple's archived text, resolves Contacts, submits an
already-approved send to Messages, and loads an already-authorized image.
It never runs a shell or UI automation and never retries a send.
"""

from __future__ import annotations

import base64
import io
import json
import math
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from vestry.runtime.image_input import MAX_IMAGE_BYTES


class MessagesPlatformError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class MacOSMessagesBridge:
    """Use system Foundation, Contacts and Messages through a small JXA bridge.

    ``runner`` and ``platform`` are injectable so tests need no private data,
    Contacts permission, Messages process or Apple Events authorization.
    """

    def __init__(
        self,
        *,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        platform: str | None = None,
        script: Path | None = None,
        timeout: float = 30,
    ) -> None:
        self._runner = runner
        self._platform = sys.platform if platform is None else platform
        self._script = script or Path(__file__).with_name("native.js")
        self._timeout = timeout

    @property
    def available(self) -> bool:
        return self._platform == "darwin" and self._script.is_file()

    def _request(
        self,
        operation: str,
        payload: Mapping[str, Any],
        *,
        timeout: float | None = None,
    ) -> Any:
        if self._platform != "darwin":
            raise MessagesPlatformError(
                "messages_unsupported_platform", "Messages is available only on macOS."
            )
        if not self._script.is_file():
            raise MessagesPlatformError(
                "messages_bridge_unavailable", "The native Messages bridge is missing."
            )
        try:
            completed = self._runner(
                ["/usr/bin/osascript", "-l", "JavaScript", str(self._script)],
                input=json.dumps({"operation": operation, **payload}),
                text=True,
                capture_output=True,
                timeout=self._timeout if timeout is None else timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            # An Apple Event timeout cannot establish whether Messages accepted
            # a send. Retrying it here could duplicate a real outgoing message.
            code = (
                "messages_send_outcome_unknown"
                if operation == "send"
                else "messages_bridge_timeout"
            )
            raise MessagesPlatformError(
                code, "The Messages request timed out."
            ) from exc
        except OSError as exc:
            raise MessagesPlatformError(
                "messages_bridge_unavailable",
                "The system Messages bridge could not start.",
            ) from exc
        if completed.returncode:
            # Preserve the native failure for existing internal diagnostics.
            # The public exception stays value-free; callers must not expose
            # its diagnostic cause as a model/tool result.
            code = (
                "messages_send_outcome_unknown"
                if operation == "send"
                else "messages_bridge_failed"
            )
            raise MessagesPlatformError(
                code, "The native Messages request failed."
            ) from RuntimeError(
                f"Messages native process: operation={operation}; "
                f"returncode={completed.returncode}; stderr={completed.stderr.strip()}"
            )
        try:
            response = json.loads(completed.stdout)
        except (TypeError, ValueError) as exc:
            code = (
                "messages_send_outcome_unknown"
                if operation == "send"
                else "messages_bridge_invalid_response"
            )
            raise MessagesPlatformError(
                code, "The native bridge returned an invalid response."
            ) from exc
        if not isinstance(response, dict) or not isinstance(response.get("ok"), bool):
            raise MessagesPlatformError(
                "messages_bridge_invalid_response",
                "The native bridge returned an invalid response.",
            )
        if not response["ok"]:
            error = response.get("error") or {}
            raise MessagesPlatformError(
                str(error.get("code") or "messages_bridge_failed"),
                str(error.get("message") or "The native Messages request failed."),
            ) from RuntimeError(
                f"Messages native operation={operation}; "
                f"type={error.get('error_type', 'NativeError')}; "
                f"number={error.get('error_number')}; "
                f"diagnostic={error.get('diagnostic', '')}; "
                f"stderr={completed.stderr.strip()}"
            )
        return response.get("result")

    def decode_bodies(self, values: Sequence[bytes]) -> list[str | None]:
        """Decode a batch in one Foundation process, preserving input order."""
        if not values:
            return []
        result = self._request(
            "decode_bodies",
            {"bodies": [base64.b64encode(value).decode("ascii") for value in values]},
        )
        if (
            not isinstance(result, list)
            or len(result) != len(values)
            or any(item is not None and not isinstance(item, str) for item in result)
        ):
            raise MessagesPlatformError(
                "messages_bridge_invalid_response",
                "The text decoder returned an invalid response.",
            )
        return result

    def decode_body(self, value: bytes) -> str | None:
        if not value:
            return None
        return self.decode_bodies([value])[0]

    def resolve_contacts(self, query: str) -> list[dict[str, str]]:
        if not query.strip():
            return []
        result = self._request("resolve_contacts", {"query": query.strip()})
        if not isinstance(result, list) or any(
            not isinstance(item, dict)
            or not isinstance(item.get("handle"), str)
            or not item["handle"]
            for item in result
        ):
            raise MessagesPlatformError(
                "messages_bridge_invalid_response",
                "Contacts returned an invalid response.",
            )
        return result

    def permission_status(self) -> dict:
        if not self.available:
            return {"contacts": "unavailable", "full_disk_access": False}
        return self._request("permission_status", {})

    def local_timezone(self) -> str:
        return self._request("local_timezone", {})

    def request_contacts_access(self) -> dict[str, str]:
        """Request Contacts access only after an explicit user settings action."""
        if not self.available:
            return {"status": "unavailable"}
        timeout = max(self._timeout, 120)
        result = self._request(
            "request_contacts_access", {"timeout_seconds": timeout - 1}, timeout=timeout
        )
        if not isinstance(result, dict) or result.get("status") not in {
            "granted",
            "denied",
            "restricted",
            "unavailable",
        }:
            raise MessagesPlatformError(
                "messages_bridge_invalid_response",
                "Contacts returned an invalid permission response.",
            )
        return {"status": result["status"]}

    def send(self, arguments: Mapping[str, Any]) -> dict[str, Any]:
        """Submit a previously approved message; this does not prove delivery."""
        attachments = arguments.get("attachments", [])
        if any(not Path(item).is_file() for item in attachments):
            raise MessagesPlatformError(
                "messages_attachment_unavailable",
                "Attachments must be existing regular files.",
            )
        result = self._request("send", {**arguments, "attachments": attachments})
        return result

    def read_image(self, metadata: Mapping[str, Any]) -> dict[str, Any]:
        """Load database-selected image metadata after the service authorizes it.

        No model-authored local path is accepted by the public read_image tool.
        Its id is resolved by the database owner before reaching this method.
        """
        from PIL import Image, ImageOps, UnidentifiedImageError

        raw_path = metadata.get("path")
        if not isinstance(raw_path, str) or not raw_path:
            raise MessagesPlatformError(
                "messages_image_unavailable", "The image attachment is unavailable."
            )
        path = Path(raw_path).expanduser()
        if not path.is_absolute() or not path.is_file():
            raise MessagesPlatformError(
                "messages_image_unavailable", "The image attachment is unavailable."
            )
        mime = metadata.get("mime_type")
        if isinstance(mime, str) and mime and not mime.startswith("image/"):
            raise MessagesPlatformError(
                "messages_image_processing_failed", "The attachment is not an image."
            )
        try:
            with ExitStack() as stack:
                try:
                    source = stack.enter_context(Image.open(path))
                except UnidentifiedImageError:
                    # ImageIO/AppKit supports HEIC from iPhone without adding
                    # a third-party codec to the packaged Python runtime.
                    converted = self._request("decode_image", {"path": str(path)})
                    if not isinstance(converted, dict) or not isinstance(
                        converted.get("data_base64"), str
                    ):
                        raise MessagesPlatformError(
                            "messages_image_processing_failed",
                            "The native image decoder returned an invalid response.",
                        ) from None
                    png = base64.b64decode(converted["data_base64"], validate=True)
                    source = stack.enter_context(Image.open(io.BytesIO(png)))
                source.seek(0)
                image = ImageOps.exif_transpose(source)
                transparent = "A" in image.getbands() or "transparency" in image.info
                image = image.convert("RGBA" if transparent else "RGB")
                encoded, mime_type, image = self._encode_image(image, transparent)
                width, height = image.size
        except (OSError, ValueError, UnidentifiedImageError) as exc:
            raise MessagesPlatformError(
                "messages_image_processing_failed",
                "The image attachment could not be processed.",
            ) from exc
        return {
            "id": str(metadata.get("id") or ""),
            "mime_type": mime_type,
            "data_base64": base64.b64encode(encoded).decode("ascii"),
            "width": width,
            "height": height,
        }

    @staticmethod
    def _encode_image(image, transparent: bool):
        """Keep lossless data when possible; fit the existing provider limit."""
        from PIL import Image

        def encode(format: str) -> bytes:
            output = io.BytesIO()
            if format == "PNG":
                image.save(output, format="PNG", optimize=True)
            else:
                image.save(output, format="JPEG", quality=95, subsampling=0)
            return output.getvalue()

        format = "PNG"
        encoded = encode(format)
        if len(encoded) > MAX_IMAGE_BYTES and not transparent:
            format = "JPEG"
            encoded = encode(format)
        while len(encoded) > MAX_IMAGE_BYTES:
            if image.size == (1, 1):
                raise MessagesPlatformError(
                    "messages_image_processing_failed",
                    "The image cannot fit the supported image size.",
                )
            scale = min(0.95, math.sqrt(MAX_IMAGE_BYTES / len(encoded)) * 0.95)
            size = tuple(max(1, int(side * scale)) for side in image.size)
            image = image.resize(size, Image.Resampling.LANCZOS)
            encoded = encode(format)
        return encoded, "image/png" if format == "PNG" else "image/jpeg", image
