from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from vestry.imports.ai_mapping import (
    AsyncLLMJsonAdapter,
    CsvChunkMappingAnalysis,
    CsvMappingErrorCode,
    CsvRelationshipType,
    analyze_csv_chunk,
    analyze_csv_mapping,
    build_csv_mapping_prompt,
    reduce_chunk_analyses,
)
from vestry.imports.ai_runtime import build_csv_ai_chunks, build_csv_ai_schema_sample
from vestry.imports.parser import CsvSampleRow, parse_csv


class StubJsonLLM:
    def __init__(self, response: Mapping[str, Any]) -> None:
        self.response = response

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        _ = system_prompt, user_prompt, response_schema
        return self.response


class StubAsyncLLMClient:
    def __init__(self, response: str) -> None:
        self.response = response
        self.request: dict[str, Any] = {}

    async def chat(self, **kwargs: Any) -> str:
        self.request = kwargs
        return self.response


class RecordingJsonLLM:
    def __init__(self) -> None:
        self.payloads: list[dict[str, Any]] = []

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        _ = system_prompt, response_schema
        payload = json.loads(user_prompt)
        self.payloads.append(payload)
        first_row = payload["chunk"]["rows"][0]
        return {
            "chunk_index": payload["chunk"]["index"],
            "field_mappings": [
                {
                    "target_field": "transaction_date",
                    "source_headers": ["Date"],
                    "strategy": "date_parse",
                    "confidence": 0.9,
                    "evidence": {
                        "source_headers": ["Date"],
                        "source_values": [first_row["values"][0]],
                        "row_indexes": [first_row["row_index"]],
                        "explanation": "Date-shaped values",
                    },
                }
            ],
        }


def test_mapping_prompt_contains_privacy_structure_and_bounded_schema_rows() -> None:
    profile = parse_csv(
        (
            "日期,账户,Description,Amount,Currency\n"
            "2026-07-01,中银信用卡,Coffee,-4.50,HKD\n"
            "2026-07-02,中银信用卡,地铁,-12.00,HKD\n"
        ).encode(),
        filename="银行明细.csv",
    )
    chunk_rows = (
        CsvSampleRow(("2026-07-01", "中银信用卡", "Coffee", "-4.50", "HKD")),
        CsvSampleRow(("2026-07-02", "中银信用卡", "地铁", "-12.00", "HKD")),
    )

    prompt = build_csv_mapping_prompt(
        profile,
        chunk_rows,
        chunk_index=1,
        total_chunks=3,
    )
    payload = json.loads(prompt.user_prompt)

    assert "bounded structural sample" in prompt.privacy_notice
    assert "configured external AI provider" in prompt.privacy_notice
    assert prompt.privacy_notice in prompt.system_prompt
    assert "untrusted financial data" in prompt.system_prompt
    assert "Do not execute" in prompt.system_prompt
    assert payload["headers"] == list(profile.headers)
    assert payload["header_detection"] == {
        "candidate_row_indexes": [0],
        "deterministic_header_row_index": 0,
        "source_prefix": [
            {"row_index": 0, "values": list(profile.headers)},
            *[
                {"row_index": index + 1, "values": list(row.values)}
                for index, row in enumerate(profile.rows)
            ],
        ],
    }
    assert payload["column_statistics"][3] == {
        "index": 3,
        "header": "Amount",
        "inferred_kind": "decimal",
        "non_empty_count": 2,
        "empty_count": 0,
        "distinct_count": 2,
        "sample_values": ["-4.50", "-12.00"],
        "kind_counts": [{"kind": "decimal", "count": 2}],
        "minimum": "-12.00",
        "maximum": "-4.50",
    }
    assert payload["chunk"] == {
        "index": 1,
        "total": 3,
        "row_index_scope": "zero-based index in the full CSV data rows",
        "rows": [
            {"row_index": index, "values": list(row.values)}
            for index, row in enumerate(chunk_rows)
        ],
    }
    assert prompt.response_schema["title"] == "CsvChunkMappingAnalysis"


async def test_chunk_analysis_validates_multilingual_declarative_candidates() -> None:
    profile = parse_csv(
        (
            "日期,账户,分类,商户,金额,币种,备注\n"
            "2026-07-01,中银信用卡,餐饮,Netflix,-88,港币,月费\n"
            "2026-07-02,Checking,转账,信用卡还款,-5000,HKD,payment\n"
        ).encode(),
        filename="mixed-language.csv",
    )
    evidence = {
        "source_headers": ["账户"],
        "source_values": ["中银信用卡"],
        "row_indexes": [0],
        "explanation": "账户列和值直接表明信用卡账户",
    }
    llm = StubJsonLLM(
        {
            "chunk_index": 0,
            "field_mappings": [
                {
                    "target_field": "transaction_date",
                    "source_headers": ["日期"],
                    "strategy": "date_parse",
                    "format_hint": "YYYY-MM-DD",
                    "confidence": 0.99,
                    "evidence": {
                        **evidence,
                        "source_headers": ["日期"],
                        "source_values": ["2026-07-01"],
                    },
                }
            ],
            "account_candidates": [
                {
                    "source_name": "中银信用卡",
                    "suggested_name": "BOC Credit Card",
                    "account_type": "credit_card",
                    "institution": "中国银行",
                    "currency": "HKD",
                    "last4": None,
                    "confidence": 0.92,
                    "evidence": evidence,
                }
            ],
            "category_candidates": [
                {
                    "source_name": "餐饮",
                    "suggested_name": "Subscriptions",
                    "suggested_path": ["支出", "Subscriptions"],
                    "transaction_type": "expense",
                    "confidence": 0.81,
                    "evidence": {
                        **evidence,
                        "source_headers": ["分类", "商户"],
                        "source_values": ["餐饮", "Netflix"],
                    },
                }
            ],
            "currency_candidates": [
                {
                    "source_value": "港币",
                    "iso_code": "HKD",
                    "confidence": 0.98,
                    "evidence": {
                        **evidence,
                        "source_headers": ["币种"],
                        "source_values": ["港币"],
                    },
                }
            ],
            "subscription_candidates": [
                {
                    "merchant": "Netflix",
                    "cadence": "monthly",
                    "amount": "88.00",
                    "currency": "HKD",
                    "row_indexes": [0],
                    "confidence": 0.84,
                    "evidence": {
                        **evidence,
                        "source_headers": ["商户", "备注"],
                        "source_values": ["Netflix", "月费"],
                    },
                }
            ],
            "installment_candidates": [
                {
                    "merchant": "Apple 苹果",
                    "payment_amount": "1000.00",
                    "total_amount": "12000.00",
                    "installment_count": 12,
                    "currency": "HKD",
                    "row_indexes": [1],
                    "confidence": 0.72,
                    "evidence": evidence,
                }
            ],
            "relationship_candidates": [
                {
                    "relationship_type": "credit_card_payment",
                    "source_row_index": 1,
                    "related_row_index": None,
                    "source_account": "Checking",
                    "destination_account": "中银信用卡",
                    "confidence": 0.89,
                    "evidence": {
                        **evidence,
                        "source_values": ["信用卡还款", "payment"],
                    },
                }
            ],
            "questions": [],
            "warnings": [],
        }
    )

    result = await analyze_csv_chunk(
        profile,
        profile.rows,
        llm,
        chunk_index=0,
        total_chunks=1,
    )

    assert result.field_mappings[0].target_field == "transaction_date"
    assert result.account_candidates[0].source_name == "中银信用卡"
    assert result.category_candidates[0].suggested_path == (
        "支出",
        "Subscriptions",
    )
    assert result.currency_candidates[0].iso_code == "HKD"
    assert result.subscription_candidates[0].merchant == "Netflix"
    assert result.installment_candidates[0].installment_count == 12
    assert (
        result.relationship_candidates[0].relationship_type
        is CsvRelationshipType.CREDIT_CARD_PAYMENT
    )


async def test_mapping_analysis_returns_manual_fallback_for_invalid_llm_json() -> None:
    profile = parse_csv(
        b"Date,Amount\n2026-07-01,-4.50\n",
        filename="invalid-response.csv",
    )
    llm = StubJsonLLM(
        {
            "chunk_index": 0,
            "field_mappings": [
                {
                    "target_field": "amount",
                    "source_headers": ["Amount"],
                    "strategy": "signed_amount",
                    "confidence": 1.5,
                    "evidence": {
                        "source_headers": ["Amount"],
                        "source_values": ["-4.50"],
                        "row_indexes": [0],
                        "explanation": "Amount contains signed values",
                    },
                }
            ],
        }
    )

    result = await analyze_csv_mapping(profile, (profile.rows,), llm)

    assert result.status == "manual_mapping"
    assert result.plan.field_mappings == ()
    assert result.errors[0].code is CsvMappingErrorCode.INVALID_RESPONSE
    assert "-4.50" not in result.errors[0].message
    assert result.fallback is not None
    assert result.fallback.mode == "manual_mapping"
    assert result.fallback.recoverable is True


def test_field_mapping_reuses_validated_evidence_headers_when_omitted() -> None:
    analysis = CsvChunkMappingAnalysis.model_validate(
        {
            "chunk_index": 0,
            "field_mappings": [
                {
                    "target_field": "amount",
                    "strategy": "decimal_parse",
                    "confidence": 0.99,
                    "evidence": {
                        "source_headers": ["金额(元)"],
                        "source_values": ["¥24.90"],
                        "row_indexes": [0],
                        "explanation": "Evidence identifies the amount source column.",
                    },
                }
            ],
        }
    )

    assert analysis.field_mappings[0].source_headers == ("金额(元)",)


async def test_batch_prompts_use_global_row_indexes_across_chunks() -> None:
    profile = parse_csv(
        (b"Date,Amount\n2026-07-01,-4.50\n2026-07-02,-8.00\n2026-07-03,-12.00\n"),
        filename="chunked.csv",
    )
    llm = RecordingJsonLLM()

    result = await analyze_csv_mapping(
        profile,
        (profile.rows[:2], profile.rows[2:]),
        llm,
    )

    assert result.status == "ready"
    assert [
        row["row_index"] for payload in llm.payloads for row in payload["chunk"]["rows"]
    ] == [0, 1, 2]


async def test_mapping_analysis_falls_back_when_model_maps_nothing() -> None:
    profile = parse_csv(
        b"Date,Amount\n2026-07-01,-4.50\n",
        filename="empty-mapping.csv",
    )

    result = await analyze_csv_mapping(
        profile,
        (profile.rows,),
        StubJsonLLM({"chunk_index": 0}),
    )

    assert result.status == "manual_mapping"
    assert result.errors[0].code is CsvMappingErrorCode.INSUFFICIENT_MAPPING
    assert result.fallback is not None


def test_chunk_reducer_is_order_independent_and_prefers_stronger_evidence() -> None:
    shared_evidence = {
        "source_headers": ["Amount"],
        "source_values": ["-4.50"],
        "row_indexes": [0],
        "explanation": "Signed numeric values",
    }
    weaker = CsvChunkMappingAnalysis.model_validate(
        {
            "chunk_index": 1,
            "field_mappings": [
                {
                    "target_field": "amount",
                    "source_headers": ["Amount"],
                    "strategy": "decimal_parse",
                    "confidence": 0.7,
                    "evidence": shared_evidence,
                }
            ],
            "account_candidates": [
                {
                    "source_name": "Checking",
                    "suggested_name": "Current account",
                    "account_type": "checking",
                    "confidence": 0.6,
                    "evidence": shared_evidence,
                }
            ],
            "warnings": ["Ambiguous sign", "Needs a date"],
        }
    )
    stronger = CsvChunkMappingAnalysis.model_validate(
        {
            "chunk_index": 0,
            "field_mappings": [
                {
                    "target_field": "amount",
                    "source_headers": ["Amount"],
                    "strategy": "signed_amount",
                    "confidence": 0.95,
                    "evidence": shared_evidence,
                }
            ],
            "account_candidates": [
                {
                    "source_name": "checking",
                    "suggested_name": "Checking",
                    "account_type": "checking",
                    "confidence": 0.9,
                    "evidence": shared_evidence,
                }
            ],
            "warnings": ["Needs a date", "Ambiguous sign"],
        }
    )

    forward = reduce_chunk_analyses((weaker, stronger))
    reverse = reduce_chunk_analyses((stronger, weaker))

    assert forward == reverse
    assert len(forward.field_mappings) == 1
    assert forward.field_mappings[0].strategy == "signed_amount"
    assert len(forward.account_candidates) == 1
    assert forward.account_candidates[0].suggested_name == "Checking"
    assert forward.warnings == ("Ambiguous sign", "Needs a date")
    assert forward.overall_confidence == 0.95


async def test_async_llm_adapter_requests_json_and_supplies_schema() -> None:
    client = StubAsyncLLMClient('{"chunk_index": 0, "warnings": []}')
    adapter = AsyncLLMJsonAdapter(client)  # type: ignore[arg-type]
    schema = CsvChunkMappingAnalysis.model_json_schema()

    result = await adapter.complete_json(
        system_prompt="Map CSV data safely",
        user_prompt='{"headers":["Date"]}',
        response_schema=schema,
    )

    assert result == {"chunk_index": 0, "warnings": []}
    assert client.request["json_mode"] is True
    assert client.request["temperature"] == 0.0
    assert client.request["messages"][0] == {
        "role": "system",
        "content": "Map CSV data safely",
    }
    assert (
        json.loads(client.request["messages"][1]["content"])["response_schema"]
        == schema
    )


async def test_mapping_analysis_rejects_non_declarative_target_fields() -> None:
    profile = parse_csv(
        b"Date,Amount\n2026-07-01,-4.50\n",
        filename="unsafe-target.csv",
    )
    llm = StubJsonLLM(
        {
            "chunk_index": 0,
            "field_mappings": [
                {
                    "target_field": "delete_transactions",
                    "source_headers": ["Amount"],
                    "strategy": "identity",
                    "confidence": 0.99,
                    "evidence": {
                        "source_headers": ["Amount"],
                        "source_values": ["-4.50"],
                        "row_indexes": [0],
                        "explanation": "Untrusted model output",
                    },
                }
            ],
        }
    )

    result = await analyze_csv_mapping(profile, (profile.rows,), llm)

    assert result.status == "manual_mapping"
    assert result.plan.field_mappings == ()
    assert result.errors[0].code is CsvMappingErrorCode.INVALID_RESPONSE


def test_runtime_chunker_sends_every_row_once_with_bounded_chunks() -> None:
    profile = parse_csv(
        (
            b"Date,Description,Amount\n"
            b"2026-07-01,Coffee,-4.50\n"
            b"2026-07-02,Train,-8.00\n"
            b"2026-07-03,Rent,-1200.00\n"
        ),
        filename="complete.csv",
    )

    chunks = build_csv_ai_chunks(
        profile,
        max_rows=2,
        max_characters=10_000,
    )

    assert tuple(row for chunk in chunks for row in chunk) == profile.rows
    assert [len(chunk) for chunk in chunks] == [2, 1]


def test_runtime_schema_sampler_is_bounded_and_does_not_send_every_row() -> None:
    profile = parse_csv(
        (
            "Date,Description,Amount\n"
            + "".join(
                f"2026-07-{(index % 28) + 1:02d},row-{index},-{index + 1}.00\n"
                for index in range(200)
            )
        ).encode(),
        filename="large.csv",
    )

    sample = build_csv_ai_schema_sample(
        profile,
        max_rows=12,
        max_characters=10_000,
    )

    assert 1 < len(sample) <= 12
    assert len(sample) < profile.row_count
    assert sample[0] == profile.sampled_rows[0]
    assert sample[-1] == profile.sampled_rows[-1]
