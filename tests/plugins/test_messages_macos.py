from __future__ import annotations

import base64
import io
import json
import random
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from vestry.plugins.messages.contracts import normalize_arguments
from vestry.plugins.messages.macos import MacOSMessagesBridge, MessagesPlatformError
from vestry.runtime.image_input import MAX_IMAGE_BYTES, canonical_image_data_url

# Generated locally with NSArchiver from a synthetic NSAttributedString. It
# contains no user message, contact, attachment, or copied vendor binary data.
ARCHIVED_TEXT = base64.b64decode(
    "BAtzdHJlYW10eXBlZIHoA4QBQISEhBJOU0F0dHJpYnV0ZWRTdHJpbmcAhIQITlNPYmplY3QAhZKE"
    "hIQITlNTdHJpbmcBlIQBKxpWZXN0cnkgYXJjaGl2ZSBmaXh0dXJlIOKck4aEAmlJARiShISEDE5T"
    "RGljdGlvbmFyeQCUhAFpAIaG"
)

# 17x11 blue pixels, encoded with macOS sips from an artificial PNG. No
# external photo, private attachment, vendor resource or downloaded fixture.
SYNTHETIC_HEIC = base64.b64decode(
    "AAAAGGZ0eXBoZWljAAAAAGhlaWNtaWYxAAABr21ldGEAAAAAAAAAIWhkbHIAAAAAAAAAAHBpY3QAAAAA"
    "AAAAAAAAAAAAAAAAJGRpbmYAAAAcZHJlZgAAAAAAAAABAAAADHVybCAAAAABAAAADnBpdG0AAAAAAAEA"
    "AAAjaWluZgAAAAAAAQAAABVpbmZlAgAAAAABAABodmMxAAAAAQ9pcHJwAAAA7WlwY28AAAATY29s"
    "cm5jbHgAAgACAAaAAAAADGNsbGkAywBAAAAAFGlzcGUAAAAAAAAAEgAAAAwAAAAoY2xhcAAAABEA"
    "AAABAAAACwAAAAH/wAAAAIAAAP/AAAAAgAAAAAAACWlyb3QAAAAAEHBpeGkAAAAAAwgICAAAAHFo"
    "dmNDAQNwAAAAsAAAAAAAHvAA/P34+AAACwOgAAEAF0ABDAH//wNwAAADALAAAAMAAAMAHnAkoQAB"
    "ACNCAQEDcAAAAwCwAAADAAADAB6gFCBBwJEN4h7kWVTcCAgYAqIAAQAJRAHAYXLIQFMkAAAAGm"
    "lwbWEAAAAAAAAAAQABB4ECAwaHhIUAAAAeaWxvYwAAAABEAAABAAEAAAABAAAB1wAAAFwAAAABbW"
    "RhdAAAAAAAAABsAAAAWCgBr6N7GmBF3/nh+vuz/xLnYBrrbO/hn/0+q0v+taO9RvDA26h2XReZ"
    "D/wy6/OwyfHVn95l+fqbn/j+cr5+XvY21kAj1Rf/+HlHf7pD95I0I4LUBxurysA="
)


def completed(result):
    return subprocess.CompletedProcess(
        [], 0, json.dumps({"ok": True, "result": result}), ""
    )


def test_decode_batch_preserves_order_in_one_process_and_uses_stdin():
    calls = []

    def runner(command, **kwargs):
        calls.append((command, kwargs))
        return completed(["one", None, "三"])

    bridge = MacOSMessagesBridge(runner=runner, platform="darwin")
    assert bridge.decode_bodies([b"one", b"", b"three"]) == ["one", None, "三"]
    assert len(calls) == 1
    command, kwargs = calls[0]
    assert command[:3] == ["/usr/bin/osascript", "-l", "JavaScript"]
    assert "shell" not in kwargs
    payload = json.loads(kwargs["input"])
    assert payload == {
        "operation": "decode_bodies",
        "bodies": ["b25l", "", "dGhyZWU="],
    }


@pytest.mark.skipif(sys.platform != "darwin", reason="Foundation is a macOS framework")
def test_system_foundation_decodes_real_synthetic_streamtyped_archive():
    bridge = MacOSMessagesBridge()
    assert bridge.decode_bodies([ARCHIVED_TEXT, b""]) == [
        "Vestry archive fixture ✓",
        None,
    ]


@pytest.mark.skipif(sys.platform != "darwin", reason="Foundation is a macOS framework")
def test_system_foundation_reports_a_malformed_archive_without_guessing_text():
    with pytest.raises(MessagesPlatformError) as error:
        MacOSMessagesBridge().decode_body(b"not-an-archive")
    assert error.value.code == "messages_body_decode_failed"


@pytest.mark.skipif(sys.platform != "darwin", reason="Contacts is a macOS framework")
def test_contact_fetch_keys_preserve_native_descriptors(tmp_path):
    source = Path("vestry/plugins/messages/native.js").read_text()
    script = tmp_path / "contact-keys.js"
    script.write_text(
        source
        + """
function run() {
  const keys = $.NSArray.arrayWithArray(contactKeysToFetch());
  const descriptor = keys.objectAtIndex(Number(keys.count) - 1);
  return JSON.stringify({
    count: Number(keys.count),
    className: ObjC.unwrap(descriptor.className),
    isKeyDescriptor: Boolean(descriptor.conformsToProtocol(
      $.NSProtocolFromString('CNKeyDescriptor')))
  });
}
"""
    )
    result = subprocess.run(
        ["/usr/bin/osascript", "-l", "JavaScript", str(script)],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    actual = json.loads(result.stdout)
    assert actual["count"] == 7
    assert actual["isKeyDescriptor"]
    assert "Dictionary" not in actual["className"]


def test_non_macos_rejects_before_starting_any_process():
    def runner(*_args, **_kwargs):
        pytest.fail("The native bridge must not run on unsupported platforms")

    bridge = MacOSMessagesBridge(runner=runner, platform="linux")
    assert not bridge.available
    with pytest.raises(MessagesPlatformError) as error:
        bridge.decode_body(b"archive")
    assert error.value.code == "messages_unsupported_platform"


def test_contact_permission_failure_is_distinct_from_no_match():
    def denied(*_args, **_kwargs):
        return subprocess.CompletedProcess(
            [],
            0,
            json.dumps(
                {
                    "ok": False,
                    "error": {
                        "code": "messages_contacts_permission_required",
                        "message": "Grant Contacts access to resolve contact names.",
                    },
                }
            ),
            "",
        )

    bridge = MacOSMessagesBridge(runner=denied, platform="darwin")
    with pytest.raises(MessagesPlatformError) as error:
        bridge.resolve_contacts("Ada")
    assert error.value.code == "messages_contacts_permission_required"
    empty = MacOSMessagesBridge(
        runner=lambda *_a, **_k: completed([]), platform="darwin"
    )
    assert empty.resolve_contacts("Ada") == []


def test_contacts_permission_request_is_a_separate_explicit_operation():
    operations = []

    def runner(_command, **kwargs):
        operation = json.loads(kwargs["input"])["operation"]
        operations.append(operation)
        if operation == "request_contacts_access":
            return completed({"status": "granted"})
        return completed([])

    bridge = MacOSMessagesBridge(runner=runner, platform="darwin")
    assert bridge.resolve_contacts("Ada") == []
    assert operations == ["resolve_contacts"]
    assert bridge.request_contacts_access() == {"status": "granted"}
    assert operations == ["resolve_contacts", "request_contacts_access"]


@pytest.mark.parametrize("status", ["denied", "restricted", "unavailable"])
def test_contacts_request_preserves_system_permission_decision(status):
    bridge = MacOSMessagesBridge(
        runner=lambda *_a, **_k: completed({"status": status}), platform="darwin"
    )
    assert bridge.request_contacts_access() == {"status": status}


def test_contacts_request_on_unsupported_platform_does_not_run_native_code():
    def runner(*_args, **_kwargs):
        pytest.fail("Contacts request is unavailable on this platform")

    assert MacOSMessagesBridge(
        runner=runner, platform="linux"
    ).request_contacts_access() == {"status": "unavailable"}


def test_send_preserves_literal_text_and_reports_submission_not_delivery(
    tmp_path: Path,
):
    attachment = tmp_path / "receipt file.txt"
    attachment.write_text("synthetic receipt")
    calls = []
    text = 'Literal $(say hello) `touch never` "quotes"\n第二行'

    def runner(command, **kwargs):
        calls.append((command, kwargs))
        request = json.loads(kwargs["input"])
        return completed(
            {
                "sent": True,
                "status": "submitted",
                "chat_guid": request["chat_guid"],
                "text": request["text"],
                "attachments": request["attachments"],
            }
        )

    output = MacOSMessagesBridge(runner=runner, platform="darwin").send(
        {
            "chat_guid": "SMS;-;+15550100",
            "text": text,
            "attachments": [str(attachment)],
        }
    )
    assert len(calls) == 1
    assert output["text"] == text
    assert output["status"] == "submitted"
    assert "delivered" not in output
    assert json.loads(calls[0][1]["input"])["attachments"] == [str(attachment)]
    assert text not in calls[0][0]


def test_send_timeout_is_unknown_and_is_never_retried():
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    with pytest.raises(MessagesPlatformError) as error:
        MacOSMessagesBridge(runner=runner, platform="darwin").send(
            {
                "recipients": ["+15550100"],
                "text": "synthetic",
            }
        )
    assert len(calls) == 1
    assert error.value.code == "messages_send_outcome_unknown"


@pytest.mark.parametrize(
    "arguments",
    [
        {"chat_guid": "a", "recipients": ["b"], "text": "hello"},
        {"text": "hello"},
        {"recipients": [""], "text": "hello"},
        {"recipients": ["a"], "text": ""},
        {"recipients": ["a"], "attachments": ["relative.txt"]},
    ],
)
def test_invalid_send_does_not_reach_messages(arguments):
    def runner(*_args, **_kwargs):
        pytest.fail("Invalid send must not reach the native process")

    with pytest.raises(ValidationError):
        normalized = normalize_arguments("send_message", arguments)
        MacOSMessagesBridge(runner=runner, platform="darwin").send(normalized)


def test_ambiguous_native_send_failure_does_not_expose_process_stderr():
    bridge = MacOSMessagesBridge(
        runner=lambda *_a, **_k: subprocess.CompletedProcess(
            [], 1, "", "private message text"
        ),
        platform="darwin",
    )
    with pytest.raises(MessagesPlatformError) as error:
        bridge.send({"recipients": ["+15550100"], "text": "synthetic"})
    assert error.value.code == "messages_send_outcome_unknown"
    assert "private" not in str(error.value)
    assert "private message text" in str(error.value.__cause__)
    assert "returncode=1" in str(error.value.__cause__)


def test_image_is_loaded_from_resolved_metadata_without_exposing_path(tmp_path: Path):
    path = tmp_path / "receipt.png"
    Image.new("RGB", (4, 3), "red").save(path)
    output = MacOSMessagesBridge(platform="darwin").read_image(
        {
            "id": "attachment-guid",
            "path": str(path),
            "chat_guid": "chat-guid",
        }
    )
    assert output["id"] == "attachment-guid"
    assert output["mime_type"] == "image/png"
    assert (output["width"], output["height"]) == (4, 3)
    assert str(path) not in json.dumps(output)
    with Image.open(io.BytesIO(base64.b64decode(output["data_base64"]))) as image:
        assert image.size == (4, 3)


def test_non_image_attachment_is_rejected(tmp_path: Path):
    path = tmp_path / "not-image.txt"
    path.write_text("synthetic non-image")
    with pytest.raises(MessagesPlatformError) as error:
        MacOSMessagesBridge(platform="darwin").read_image(
            {"id": "a", "path": str(path), "mime_type": "text/plain"}
        )
    assert error.value.code == "messages_image_processing_failed"


@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit is a macOS framework")
def test_system_appkit_decodes_synthetic_iphone_heic(tmp_path: Path):
    path = tmp_path / "synthetic.heic"
    path.write_bytes(SYNTHETIC_HEIC)
    result = MacOSMessagesBridge().read_image(
        {"id": "heic-fixture", "path": str(path), "mime_type": "image/heic"}
    )
    raw = base64.b64decode(result["data_base64"])
    assert result["mime_type"] == "image/png"
    with Image.open(io.BytesIO(raw)) as image:
        assert image.size == (17, 11)
        red, green, blue = image.convert("RGB").getpixel((8, 5))
        assert blue > 240 and red < 15 and green < 15


def test_phone_photo_fits_existing_provider_limit_as_a_valid_image(tmp_path: Path):
    path = tmp_path / "synthetic-12mp.png"
    image = Image.frombytes(
        "RGB", (4000, 3000), random.Random(41).randbytes(4000 * 3000 * 3)
    )
    image.save(path)
    assert path.stat().st_size > MAX_IMAGE_BYTES
    result = MacOSMessagesBridge().read_image({"id": "12mp", "path": str(path)})
    raw = base64.b64decode(result["data_base64"])
    assert len(raw) <= MAX_IMAGE_BYTES
    assert canonical_image_data_url(
        f"data:{result['mime_type']};base64,{result['data_base64']}"
    )
    with Image.open(io.BytesIO(raw)) as output:
        assert output.size == (result["width"], result["height"])
        assert abs(output.width / output.height - 4 / 3) < 0.002
        assert output.width <= 4000 and output.height <= 3000


def test_transparent_image_keeps_alpha_and_aspect_when_it_must_be_scaled(
    tmp_path: Path, monkeypatch
):
    from vestry.plugins.messages import macos

    path = tmp_path / "transparent.png"
    image = Image.frombytes(
        "RGB", (400, 200), random.Random(11).randbytes(400 * 200 * 3)
    )
    image.putalpha(128)
    image.save(path)
    monkeypatch.setattr(macos, "MAX_IMAGE_BYTES", 32 * 1024)
    result = MacOSMessagesBridge().read_image({"id": "alpha", "path": str(path)})
    raw = base64.b64decode(result["data_base64"])
    assert result["mime_type"] == "image/png"
    assert len(raw) <= 32 * 1024
    with Image.open(io.BytesIO(raw)) as output:
        assert output.width < 400 and abs(output.width / output.height - 2) < 0.03
        assert output.mode == "RGBA"
        assert output.getchannel("A").getextrema() == (128, 128)


def test_exif_orientation_is_applied_to_pixels_before_encoding(tmp_path: Path):
    path = tmp_path / "rotated.jpg"
    image = Image.new("RGB", (80, 40), "blue")
    exif = Image.Exif()
    exif[274] = 6
    image.save(path, exif=exif)
    result = MacOSMessagesBridge().read_image({"id": "rotated", "path": str(path)})
    with Image.open(io.BytesIO(base64.b64decode(result["data_base64"]))) as output:
        assert output.size == (40, 80)
        assert output.getexif().get(274) is None


SYNTHETIC_ROTATED_HEIC = base64.b64decode(
    "AAAAJGZ0eXBoZWljAAAAAG1pZjFNaVBybWlhZk1pSEJoZWljAAABw21ldGEAAAAAAAAAIWhkbHIAAAAA"
    "AAAAAHBpY3QAAAAAAAAAAAAAAAAAAAAAJGRpbmYAAAAcZHJlZgAAAAAAAAABAAAADHVybCAAAAABAAAA"
    "DnBpdG0AAAAAAAEAAAA4aWluZgAAAAAAAgAAABVpbmZlAgAAAAABAABodmMxAAAAABVpbmZlAgAAAQAC"
    "AABFeGlmAAAAABppcmVmAAAAAAAAAA5jZHNjAAIAAQABAAAA5mlwcnAAAADFaXBjbwAAABNjb2xybmNs"
    "eAACAAIABoAAAAAMY2xsaQDLAEAAAAAUaXNwZQAAAAAAAABQAAAAKAAAAAlpcm90AwAAABBwaXhpAAAA"
    "AAMICAgAAABxaHZjQwEDcAAAALAAAAAAAB7wAPz9+PgAAAsDoAABABdAAQwB//8DcAAAAwCwAAADAAAD"
    "AB5wJKEAAQAjQgEBA3AAAAMAsAAAAwAAAwAeoBQgQcFMbiHuRZVNwICBgCCiAAEACUQBwGFyyEBTJAAA"
    "ABlpcG1hAAAAAAAAAAEAAQaBAgMFhoQAAAAsaWxvYwAAAABEAAACAAEAAAABAAACGwAAAFMAAgAAAAEA"
    "AAH3AAAAJAAAAAFtZGF0AAAAAAAAAIcAAAAGRXhpZgAATU0AKgAAAAgAAQESAAMAAAABAAYAAAAAAAAA"
    "AABPKAGvo3lGgXz//drP//bl+y/QB6xn/LF5aH/1hH5HTxhvv09Md//hzoIgmknZ/OuwjCpENOyIdfgy"
    "Dv/O1/RsckxoLo/b/rM/O76NR3EfuA=="
)


@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit is a macOS framework")
def test_native_heic_applies_iphone_orientation_to_pixels(tmp_path: Path):
    path = tmp_path / "rotated.heic"
    path.write_bytes(SYNTHETIC_ROTATED_HEIC)
    result = MacOSMessagesBridge().read_image(
        {"id": "heic-rotated", "path": str(path), "mime_type": "image/heic"}
    )
    with Image.open(io.BytesIO(base64.b64decode(result["data_base64"]))) as image:
        assert image.size == (40, 80)
        assert image.getexif().get(274) is None
        top = image.convert("RGB").getpixel((20, 10))
        bottom = image.convert("RGB").getpixel((20, 60))
        assert top[0] > 240 and top[2] < 15
        assert bottom[2] > 240 and bottom[0] < 15


def test_native_failure_preserves_operation_and_safe_error_identity():
    def runner(*_args, **_kwargs):
        return subprocess.CompletedProcess(
            [],
            0,
            json.dumps(
                {
                    "ok": False,
                    "error": {
                        "code": "messages_bridge_failed",
                        "message": "The system Messages operation failed.",
                        "error_type": "TypeError",
                        "error_number": -10000,
                    },
                }
            ),
            "",
        )

    with pytest.raises(MessagesPlatformError) as failure:
        MacOSMessagesBridge(runner=runner, platform="darwin").resolve_contacts(
            "Synthetic"
        )
    assert "resolve_contacts" in str(failure.value.__cause__)
    assert "TypeError" in str(failure.value.__cause__)
    assert "-10000" in str(failure.value.__cause__)
    assert "Synthetic" not in str(failure.value)
