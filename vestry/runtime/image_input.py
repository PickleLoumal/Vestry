"""Image data-URL validation shared by Chat and transaction intake."""

from __future__ import annotations

import base64
import binascii

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_DATA_URL_CHARS = 4 * ((MAX_IMAGE_BYTES + 2) // 3) + 32
_SIGNATURES = {
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
    "image/gif": b"GIF8",
    "image/webp": b"RIFF",
}


def canonical_image_data_url(value: str) -> str:
    header, separator, payload = value.partition(",")
    if (
        not separator
        or not header.startswith("data:")
        or not header.endswith(";base64")
    ):
        raise ValueError("image input must be a base64 data URL")
    mime = header.removeprefix("data:").removesuffix(";base64").lower()
    signature = _SIGNATURES.get(mime)
    if signature is None:
        raise ValueError("image input must be PNG, JPEG, GIF, or WebP")
    if len(value) > MAX_IMAGE_DATA_URL_CHARS:
        raise ValueError(f"image input must be between 1 and {MAX_IMAGE_BYTES} bytes")
    try:
        decoded = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("image input contains invalid base64 data") from exc
    if not decoded or len(decoded) > MAX_IMAGE_BYTES:
        raise ValueError(f"image input must be between 1 and {MAX_IMAGE_BYTES} bytes")
    valid_signature = decoded.startswith(signature)
    if mime == "image/webp":
        valid_signature = valid_signature and decoded[8:12] == b"WEBP"
    if not valid_signature:
        raise ValueError("image input bytes do not match the declared media type")
    return f"data:{mime};base64,{base64.b64encode(decoded).decode('ascii')}"
