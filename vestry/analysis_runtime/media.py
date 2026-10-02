"""Provider-bound image preparation for immutable Chat attachment refs."""

from __future__ import annotations

import base64
import io

from PIL import Image, UnidentifiedImageError

from vestry.analysis_runtime.contracts import AnalysisDataFile

MAX_PROVIDER_IMAGE_DIMENSION = 2048

_FORMAT_MEDIA_TYPES = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "GIF": "image/gif",
    "WEBP": "image/webp",
}


class AnalysisImageError(ValueError):
    """The immutable attachment cannot be projected as a provider image."""


def provider_image_data_url(
    data_file: AnalysisDataFile,
    *,
    detail: str,
) -> str:
    """Decode, validate, and resize an image at the provider projection boundary.

    This follows Codex's local-media contract: original detail preserves valid
    source bytes; other detail modes fit the decoded image within 2048x2048 and
    preserve source bytes when no resize is required.
    """

    source = data_file.content()
    try:
        with Image.open(io.BytesIO(source)) as opened:
            actual_format = (opened.format or "").upper()
            media_type = _FORMAT_MEDIA_TYPES.get(actual_format)
            if media_type is None:
                raise AnalysisImageError(
                    "image input must decode as PNG, JPEG, GIF, or WebP"
                )
            if media_type != data_file.media_type.lower():
                raise AnalysisImageError(
                    "image input bytes do not match the declared media type"
                )
            # Pillow only warns at this limit; reject before allocating pixels.
            if (
                Image.MAX_IMAGE_PIXELS is not None
                and opened.width * opened.height > Image.MAX_IMAGE_PIXELS
            ):
                raise AnalysisImageError("image input exceeds the safe pixel limit")
            opened.load()
            if detail == "original" or max(opened.size) <= MAX_PROVIDER_IMAGE_DIMENSION:
                encoded = source
            else:
                resized = opened.copy()
                resized.thumbnail(
                    (MAX_PROVIDER_IMAGE_DIMENSION, MAX_PROVIDER_IMAGE_DIMENSION),
                    Image.Resampling.BILINEAR,
                )
                output = io.BytesIO()
                if actual_format == "JPEG" and resized.mode not in {"RGB", "L"}:
                    resized = resized.convert("RGB")
                save_options = {"lossless": True} if actual_format == "WEBP" else {}
                resized.save(output, format=actual_format, **save_options)
                encoded = output.getvalue()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise AnalysisImageError("image input exceeds the safe pixel limit") from exc
    except (UnidentifiedImageError, OSError) as exc:
        raise AnalysisImageError("image input could not be decoded") from exc

    return f"data:{media_type};base64,{base64.b64encode(encoded).decode('ascii')}"


__all__ = [
    "MAX_PROVIDER_IMAGE_DIMENSION",
    "AnalysisImageError",
    "provider_image_data_url",
]
