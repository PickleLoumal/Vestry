from __future__ import annotations

from typing import Any
from uuid import UUID

import httpx
import pytest

from vestry.config import Settings
from vestry.imports.ai_runtime import (
    analyze_csv_semantics_with_configured_ai,
    analyze_csv_with_configured_ai,
)
from vestry.imports.analysis import CsvImportAnalysisContext
from vestry.imports.contracts import CsvImportRow
from vestry.imports.matching import ExistingAccount
from vestry.imports.parser import parse_csv
from vestry.infrastructure.clients import llm as llm_module
from vestry.runtime.provider_credentials import provider_credentials_scope


def test_settings_accepts_glm_for_configured_llm_callers() -> None:
    configured = Settings(_env_file=[], llm_provider="glm")

    assert configured.llm_provider == "glm"


def test_settings_reports_configured_glm_api_key() -> None:
    configured = Settings(
        _env_file=[],
        llm_provider="glm",
        glm_api_key="glm-secret",
    )

    assert configured.is_llm_configured is True


def test_csv_ai_defaults_tolerate_a_long_provider_rate_limit_window() -> None:
    configured = Settings(_env_file=[])

    assert configured.csv_import_ai_rate_limit_max_attempts >= 16
    assert configured.csv_import_ai_rate_limit_max_delay_seconds >= 300


@pytest.mark.parametrize(
    ("provider", "client_name"),
    [
        ("glm", "GLMResponsesClient"),
        ("deepseek", "DeepSeekResponsesClient"),
    ],
)
def test_async_llm_client_accepts_actor_scoped_byok(
    provider: str,
    client_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeResponsesClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        async def close(self) -> None:
            pass

    monkeypatch.setattr(llm_module.settings, f"{provider}_api_key", None)
    monkeypatch.setattr(llm_module, client_name, FakeResponsesClient)

    with provider_credentials_scope({provider: "actor-key"}):
        client = llm_module.AsyncLLMClient(provider=provider)  # type: ignore[arg-type]

        assert client.enabled is True
        assert client._api_key() == "actor-key"


@pytest.mark.asyncio
async def test_async_llm_client_uses_glm_responses_json_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[dict[str, Any]] = []
    closed = False

    class FakeGLMResponsesClient:
        def __init__(self, **kwargs: Any) -> None:
            requests.append({"init": kwargs})

        async def create(self, **kwargs: Any) -> dict[str, Any]:
            requests.append({"create": kwargs})
            return {
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {"type": "output_text", "text": '{"chunk_index": 0}'}
                        ],
                    }
                ]
            }

        async def close(self) -> None:
            nonlocal closed
            closed = True

    monkeypatch.setattr(llm_module.settings, "glm_api_key", "glm-secret")
    monkeypatch.setattr(llm_module.settings, "glm_model", "glm-5.2")
    monkeypatch.setattr(
        llm_module,
        "GLMResponsesClient",
        FakeGLMResponsesClient,
    )

    client = llm_module.AsyncLLMClient(provider="glm")
    result = await client.chat(
        messages=[{"role": "user", "content": "Map this CSV"}],
        max_tokens=4096,
        temperature=0.0,
        json_mode=True,
        provider_options={"thinking": False},
    )
    await client.close()

    assert client.enabled is True
    assert client.provider == "glm"
    assert result == '{"chunk_index": 0}'
    assert requests[1]["create"] == {
        "model": "glm-5.2",
        "input": [{"role": "user", "content": "Map this CSV"}],
        "tools": None,
        "max_output_tokens": 4096,
        "temperature": 0.0,
        "text": {"format": {"type": "json_object"}},
        "stream": False,
        "extra_body": {"provider_options": {"thinking": False}},
    }
    assert closed is True


@pytest.mark.asyncio
async def test_configured_csv_runtime_uses_glm_mapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[dict[str, Any]] = []

    class FakeGLMResponsesClient:
        def __init__(self, **kwargs: Any) -> None:
            requests.append({"init": kwargs})

        async def create(self, **kwargs: Any) -> dict[str, Any]:
            requests.append({"create": kwargs})
            return {
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": (
                                    '{"chunk_index":0,"field_mappings":['
                                    '{"target_field":"transaction_date",'
                                    '"source_headers":["交易时间"],'
                                    '"strategy":"date_parse",'
                                    '"format_hint":"YYYY-MM-DD",'
                                    '"confidence":0.99,"evidence":{'
                                    '"source_headers":["交易时间"],'
                                    '"source_values":["2026-07-01 12:00:00"],'
                                    '"row_indexes":[0],'
                                    '"explanation":"交易时间列包含日期时间"}}],'
                                    '"warnings":[]}'
                                ),
                            }
                        ],
                    }
                ]
            }

        async def close(self) -> None:
            return None

    monkeypatch.setattr(llm_module.settings, "llm_provider", "glm")
    monkeypatch.setattr(llm_module.settings, "glm_api_key", "glm-secret")
    monkeypatch.setattr(llm_module.settings, "glm_model", "glm-5.2")
    monkeypatch.setattr(llm_module.settings, "csv_import_ai_enabled", True)
    monkeypatch.setattr(llm_module.settings, "csv_import_ai_chunk_max_rows", 2000)
    monkeypatch.setattr(
        llm_module.settings,
        "csv_import_ai_chunk_max_characters",
        150000,
    )
    monkeypatch.setattr(llm_module.settings, "csv_import_ai_max_concurrency", 4)
    monkeypatch.setattr(
        llm_module,
        "GLMResponsesClient",
        FakeGLMResponsesClient,
    )
    profile = parse_csv(
        "交易时间,金额(元)\n2026-07-01 12:00:00,42.00\n".encode(),
        filename="微信账单.csv",
    )

    result = await analyze_csv_with_configured_ai(profile, {})

    assert result is not None
    assert result.status == "ready"
    assert result.plan.field_mappings[0].target_field.value == "transaction_date"
    assert "api_key" not in requests[0]["init"]
    assert requests[1]["create"]["model"] == "glm-5.2"


@pytest.mark.asyncio
async def test_glm_file_mapping_waits_and_continues_after_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0
    delays: list[float] = []

    class RateLimitedGLMResponsesClient:
        def __init__(self, **_kwargs: Any) -> None:
            return None

        async def create(self, **_kwargs: Any) -> dict[str, Any]:
            nonlocal attempts
            attempts += 1
            if attempts <= 3:
                request = httpx.Request("POST", "https://api.z.ai/test")
                response = httpx.Response(429, request=request)
                raise httpx.HTTPStatusError(
                    "rate limited",
                    request=request,
                    response=response,
                )
            return {
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": (
                                    '{"chunk_index":0,"field_mappings":['
                                    '{"target_field":"transaction_date",'
                                    '"source_headers":["交易时间"],'
                                    '"strategy":"date_parse",'
                                    '"format_hint":"YYYY-MM-DD",'
                                    '"confidence":0.99,"evidence":{'
                                    '"source_headers":["交易时间"],'
                                    '"source_values":["2026-07-01 12:00:00"],'
                                    '"row_indexes":[0],'
                                    '"explanation":"交易时间列包含日期时间"}}],'
                                    '"warnings":[]}'
                                ),
                            }
                        ],
                    }
                ]
            }

        async def close(self) -> None:
            return None

    async def record_sleep(delay: float) -> None:
        delays.append(delay)

    monkeypatch.setattr(llm_module.settings, "llm_provider", "glm")
    monkeypatch.setattr(llm_module.settings, "glm_api_key", "glm-secret")
    monkeypatch.setattr(llm_module.settings, "csv_import_ai_enabled", True)
    monkeypatch.setattr(
        llm_module,
        "GLMResponsesClient",
        RateLimitedGLMResponsesClient,
    )
    monkeypatch.setattr("vestry.imports.ai_runtime.asyncio.sleep", record_sleep)
    profile = parse_csv(
        "交易时间,金额(元)\n2026-07-01 12:00:00,42.00\n".encode(),
        filename="微信账单.csv",
    )

    result = await analyze_csv_with_configured_ai(profile, {})

    assert attempts == 4
    assert delays == [15.0, 30.0, 60.0]
    assert result is not None


@pytest.mark.asyncio
async def test_configured_csv_runtime_uses_glm_for_second_layer_semantics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[dict[str, Any]] = []

    class FakeGLMResponsesClient:
        def __init__(self, **kwargs: Any) -> None:
            requests.append({"init": kwargs})

        async def create(self, **kwargs: Any) -> dict[str, Any]:
            requests.append({"create": kwargs})
            return {
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": (
                                    '{"decisions":[{"row_number":7,'
                                    '"classification":"credit_card_payment",'
                                    '"confidence":0.96,"reason":"Own-card repayment",'
                                    '"related_row_numbers":[],"source_account":"Wallet",'
                                    '"destination_account":"Visa 1234",'
                                    '"requires_user_confirmation":false}]}'
                                ),
                            }
                        ],
                    }
                ]
            }

        async def close(self) -> None:
            return None

    monkeypatch.setattr(llm_module.settings, "llm_provider", "glm")
    monkeypatch.setattr(llm_module.settings, "glm_api_key", "glm-secret")
    monkeypatch.setattr(llm_module.settings, "glm_model", "glm-5.2")
    monkeypatch.setattr(llm_module.settings, "csv_import_ai_enabled", True)
    monkeypatch.setattr(
        llm_module,
        "GLMResponsesClient",
        FakeGLMResponsesClient,
    )
    row = CsvImportRow(
        id=UUID(int=7),
        row_number=7,
        raw_data={"类型": "还款"},
        normalized_data={"description": "信用卡还款"},
        confidence=1.0,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )

    result = await analyze_csv_semantics_with_configured_ai(
        (row,),
        {},
        CsvImportAnalysisContext(
            accounts=(
                ExistingAccount("wallet", "Wallet", "HKD"),
                ExistingAccount("card", "Visa 1234", "HKD"),
            )
        ),
    )

    assert result is not None
    assert result.decisions[0].classification.value == "credit_card_payment"
    assert result.unresolved_row_numbers == ()
    assert requests[1]["create"]["model"] == "glm-5.2"


@pytest.mark.asyncio
async def test_repeated_semantic_rows_use_one_ai_representative(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests: list[dict[str, Any]] = []

    class FakeGLMResponsesClient:
        def __init__(self, **_kwargs: Any) -> None:
            return None

        async def create(self, **kwargs: Any) -> dict[str, Any]:
            requests.append(kwargs)
            return {
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": (
                                    '{"decisions":[{"row_number":7,'
                                    '"classification":"expense","confidence":0.96,'
                                    '"reason":"Peer transfer","related_row_numbers":[],'
                                    '"source_account":"Wallet",'
                                    '"destination_account":null,'
                                    '"requires_user_confirmation":false}]}'
                                ),
                            }
                        ],
                    }
                ]
            }

        async def close(self) -> None:
            return None

    monkeypatch.setattr(llm_module.settings, "llm_provider", "glm")
    monkeypatch.setattr(llm_module.settings, "glm_api_key", "glm-secret")
    monkeypatch.setattr(llm_module.settings, "csv_import_ai_enabled", True)
    monkeypatch.setattr(llm_module, "GLMResponsesClient", FakeGLMResponsesClient)
    rows = tuple(
        CsvImportRow(
            id=UUID(int=row_number),
            row_number=row_number,
            raw_data={"类型": "转账", "说明": "Transfer to Alice"},
            normalized_data={
                "description": "Transfer to Alice",
                "transaction_type": "expense",
                "currency": "HKD",
            },
            confidence=1.0,
            decision="include",
            issues=(),
            duplicate=None,
            relationship=None,
            fingerprint=None,
            transaction_id=None,
        )
        for row_number in (7, 8)
    )
    mapping: dict[str, Any] = {}

    result = await analyze_csv_semantics_with_configured_ai(
        rows,
        mapping,
        CsvImportAnalysisContext(),
    )

    assert result is not None
    assert [decision.row_number for decision in result.decisions] == [7, 8]
    assert len(requests) == 1
    assert mapping["semantic_compression_runs"][0]["ai_reviewed_rows"] == 1


@pytest.mark.asyncio
async def test_glm_semantic_batches_retry_transient_disconnects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    class FlakyGLMResponsesClient:
        def __init__(self, **_kwargs: Any) -> None:
            return None

        async def create(self, **_kwargs: Any) -> dict[str, Any]:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise ConnectionError("transient disconnect")
            return {
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": (
                                    '{"decisions":[{"row_number":7,'
                                    '"classification":"expense","confidence":0.96,'
                                    '"reason":"Peer transfer","related_row_numbers":[],'
                                    '"source_account":"Wallet",'
                                    '"destination_account":null,'
                                    '"requires_user_confirmation":false}]}'
                                ),
                            }
                        ],
                    }
                ]
            }

        async def close(self) -> None:
            return None

    monkeypatch.setattr(llm_module.settings, "llm_provider", "glm")
    monkeypatch.setattr(llm_module.settings, "glm_api_key", "glm-secret")
    monkeypatch.setattr(llm_module.settings, "csv_import_ai_enabled", True)
    monkeypatch.setattr(
        llm_module,
        "GLMResponsesClient",
        FlakyGLMResponsesClient,
    )
    row = CsvImportRow(
        id=UUID(int=7),
        row_number=7,
        raw_data={"类型": "转账"},
        normalized_data={"description": "Transfer to Alice"},
        confidence=1.0,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )

    result = await analyze_csv_semantics_with_configured_ai(
        (row,),
        {},
        CsvImportAnalysisContext(),
    )

    assert attempts == 2
    assert result is not None
    assert result.unresolved_row_numbers == ()
    assert result.decisions[0].classification.value == "expense"


@pytest.mark.asyncio
async def test_glm_semantic_batches_wait_and_continue_after_rate_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0
    delays: list[float] = []

    class RateLimitedGLMResponsesClient:
        def __init__(self, **_kwargs: Any) -> None:
            return None

        async def create(self, **_kwargs: Any) -> dict[str, Any]:
            nonlocal attempts
            attempts += 1
            if attempts <= 3:
                request = httpx.Request("POST", "https://api.z.ai/test")
                response = httpx.Response(
                    429,
                    headers={"Retry-After": "2"},
                    request=request,
                )
                raise httpx.HTTPStatusError(
                    "rate limited",
                    request=request,
                    response=response,
                )
            return {
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": (
                                    '{"decisions":[{"row_number":7,'
                                    '"classification":"expense","confidence":0.96,'
                                    '"reason":"Peer transfer","related_row_numbers":[],'
                                    '"source_account":"Wallet",'
                                    '"destination_account":null,'
                                    '"requires_user_confirmation":false}]}'
                                ),
                            }
                        ],
                    }
                ]
            }

        async def close(self) -> None:
            return None

    async def record_sleep(delay: float) -> None:
        delays.append(delay)

    monkeypatch.setattr(llm_module.settings, "llm_provider", "glm")
    monkeypatch.setattr(llm_module.settings, "glm_api_key", "glm-secret")
    monkeypatch.setattr(llm_module.settings, "csv_import_ai_enabled", True)
    monkeypatch.setattr(
        llm_module,
        "GLMResponsesClient",
        RateLimitedGLMResponsesClient,
    )
    monkeypatch.setattr("vestry.imports.ai_runtime.asyncio.sleep", record_sleep)
    row = CsvImportRow(
        id=UUID(int=7),
        row_number=7,
        raw_data={"类型": "转账"},
        normalized_data={"description": "Transfer to Alice"},
        confidence=1.0,
        decision="include",
        issues=(),
        duplicate=None,
        relationship=None,
        fingerprint=None,
        transaction_id=None,
    )

    result = await analyze_csv_semantics_with_configured_ai(
        (row,),
        {},
        CsvImportAnalysisContext(),
    )

    assert attempts == 4
    assert delays == [15.0, 30.0, 60.0]
    assert result is not None
    assert result.unresolved_row_numbers == ()
