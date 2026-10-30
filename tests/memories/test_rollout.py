"""Credential redaction at the memory extraction boundary."""

import copy
import json

import pytest

from vestry.memories.rollout import redact_secrets, serialize_tiered_input


@pytest.mark.parametrize("key", ["api_key", "api-key", "token", "secret", "password"])
@pytest.mark.parametrize("form", ["plain", "quoted", "single_quoted", "json"])
def test_extraction_redacts_credentials_without_corrupting_source(key, form):
    secret = "sample-credential-12345"
    text = {
        "plain": f"{key}={secret}",
        "quoted": f'{key}="{secret}"',
        "single_quoted": f"{key}='{secret}'",
        "json": json.dumps({key: secret, "label": "keep this"}),
    }[form]
    item = {
        "type": "message",
        "role": "user",
        "content": [{"type": "input_text", "text": text}],
    }
    original = copy.deepcopy(item)

    context = serialize_tiered_input([item], 1000)

    assert secret not in context
    projected = json.loads(context.splitlines()[1])
    assert projected["content"][0]["text"] == text.replace(secret, "[REDACTED_SECRET]")
    assert item == original
    assert redact_secrets(text) == text.replace(secret, "[REDACTED_SECRET]")


def test_redaction_preserves_nested_json_encoding():
    original = json.dumps({"password": "sample-credential-12345", "label": "keep"})
    for _ in range(3):
        redacted = redact_secrets(original)
        assert redacted == original.replace(
            "sample-credential-12345", "[REDACTED_SECRET]"
        )
        json.loads(redacted)
        original = json.dumps(original)


def test_redaction_keeps_existing_bearer_and_key_patterns():
    for secret in (
        "Bearer sample-bearer-credential-12345",
        "sk-" + "a" * 24,
        "AKIA" + "A" * 16,
        "password=sample\\credential-12345",
    ):
        assert redact_secrets(secret) != secret
        assert "[REDACTED_SECRET]" in redact_secrets(secret)
    assert redact_secrets("token count: 12345678") == "token count: 12345678"
