from __future__ import annotations

import base64
from io import BytesIO

import pytest
from PIL import Image, PngImagePlugin

from vestry.analysis_runtime.contracts import AnalysisDataFile
from vestry.analysis_runtime.media import AnalysisImageError, provider_image_data_url


def _png_file(size: int) -> AnalysisDataFile:
    output = BytesIO()
    Image.new("RGB", (size, size)).save(output, format="PNG")
    return AnalysisDataFile.from_bytes(
        source_id="attachment:image",
        relative_path="attachments/image.png",
        media_type="image/png",
        content=output.getvalue(),
    )


@pytest.mark.parametrize("detail", ["high", "original"])
@pytest.mark.parametrize("size", [9, 12])
@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
def test_provider_image_rejects_pixel_bombs_before_decode(
    monkeypatch: pytest.MonkeyPatch, detail: str, size: int
) -> None:
    image = _png_file(size)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 64)
    load_calls = []
    original_load = PngImagePlugin.PngImageFile.load

    def tracked_load(self, *args, **kwargs):
        load_calls.append(self.size)
        return original_load(self, *args, **kwargs)

    monkeypatch.setattr(PngImagePlugin.PngImageFile, "load", tracked_load)

    with pytest.raises(AnalysisImageError, match="pixel limit"):
        provider_image_data_url(image, detail=detail)

    assert load_calls == []


@pytest.mark.parametrize("detail", ["high", "original"])
def test_provider_image_preserves_source_at_pixel_limit(
    monkeypatch: pytest.MonkeyPatch, detail: str
) -> None:
    image = _png_file(8)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 64)

    result = provider_image_data_url(image, detail=detail)

    assert base64.b64decode(result.partition(",")[2]) == image.content()
