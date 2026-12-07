"""Prepare local image bytes before recording a successful image tool result."""

from __future__ import annotations

import io
from typing import Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator


class ViewImageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str | None = Field(default=None, min_length=1)
    source_id: str | None = Field(default=None, min_length=1)
    detail: Literal["high", "original"] = "high"

    @model_validator(mode="after")
    def select_source(self):
        if (self.path is None) == (self.source_id is None):
            raise ValueError("Provide exactly one image path or source_id")
        return self


class PreparedImageReference(BaseModel):
    name: str | None = None
    source_id: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    byte_length: int = Field(ge=1)
    media_type: str
    width: int = Field(ge=1)
    height: int = Field(ge=1)


class ViewImageResult(BaseModel):
    image: PreparedImageReference
    detail: Literal["high", "original"]


def prepare_image(content: bytes) -> tuple[bytes, str, int, int]:
    """Decode eagerly; keep supported transport formats and normalize other rasters."""
    with Image.open(io.BytesIO(content)) as image:
        image.load()
        width, height = image.size
        media_type = Image.MIME.get(image.format)
        if media_type in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
            return content, media_type, width, height
        output = io.BytesIO()
        image.convert("RGBA" if "A" in image.getbands() else "RGB").save(
            output, format="PNG"
        )
        return output.getvalue(), "image/png", width, height
