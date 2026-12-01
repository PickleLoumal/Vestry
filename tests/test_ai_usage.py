from __future__ import annotations

from datetime import date, datetime, timezone
from uuid import UUID, uuid4

import pytest
import sentry_sdk

from vestry.infrastructure import ai_usage as ai_usage_module
from vestry.infrastructure.ai_pricing import (
    estimate_ai_cost_usd_ticks,
    estimate_voyage_embedding_cost_usd_ticks,
    safe_ai_telemetry_dimensions,
)
from vestry.infrastructure.ai_usage import (
    NormalizedAiUsage,
    compare_usage_metric,
    format_usage_model_label,
    normalize_ai_usage,
    normalize_usage_page,
    range_start,
    reported_active_context_tokens,
    resolve_reasoning_effort,
    resolve_usage_comparison_bounds,
    resolve_usage_date_bounds,
    summarize_usage_group,
)
from vestry.infrastructure.credit_costs import (
    CreditCostReceiptDraft,
    CreditReceiptConflictError,
    ProviderBillingStatementDraft,
    ProviderStatementLineDraft,
    persist_credit_cost_receipt,
    usd_ticks_to_credit_microcredits,
)
from vestry.presentation.routers.ai_usage import AiUsageResponse


def test_normalize_ai_usage_reads_zai_cache_details() -> None:
    usage = normalize_ai_usage(
        {
            "prompt_tokens": 120,
            "completion_tokens": 30,
            "prompt_tokens_details": {"cached_tokens": 80},
            "completion_tokens_details": {"reasoning_tokens": 5},
        }
    )

    assert usage.input_tokens == 120
    assert usage.cached_input_tokens == 80
    assert usage.output_tokens == 30
    assert usage.reasoning_tokens == 5


def test_normalize_ai_usage_reads_gemini_cache_details() -> None:
    usage = normalize_ai_usage(
        {
            "promptTokenCount": 240,
            "cachedContentTokenCount": 160,
            "candidatesTokenCount": 40,
            "thoughtsTokenCount": 12,
        }
    )

    assert usage.input_tokens == 240
    assert usage.cached_input_tokens == 160
    assert usage.output_tokens == 40
    assert usage.reasoning_tokens == 12


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"total_tokens": 155}, 155),
        ({"totalTokenCount": 292}, 292),
        ({"prompt_tokens": 10, "completion_tokens": 5}, None),
    ],
)
def test_reported_active_context_tokens_uses_only_provider_total(
    raw: object,
    expected: int | None,
) -> None:
    assert reported_active_context_tokens(raw) == expected


def test_reported_active_context_tokens_reads_sdk_usage_objects() -> None:
    class Usage:
        total_tokens = 91

    assert reported_active_context_tokens(Usage()) == 91


def test_normalize_ai_usage_reads_xai_responses_cache_details() -> None:
    usage = normalize_ai_usage(
        {
            "input_tokens": 90,
            "input_tokens_details": {"cached_tokens": 45},
            "output_tokens": 20,
            "output_tokens_details": {"reasoning_tokens": 8},
        }
    )

    assert usage.input_tokens == 90
    assert usage.cached_input_tokens == 45
    assert usage.output_tokens == 20
    assert usage.reasoning_tokens == 8


def test_normalize_ai_usage_and_cost_read_deepseek_v4_cache_details() -> None:
    usage = normalize_ai_usage(
        {
            "prompt_tokens": 100,
            "prompt_cache_hit_tokens": 80,
            "completion_tokens": 30,
        }
    )

    assert usage.cached_input_tokens == 80
    assert (
        estimate_ai_cost_usd_ticks(
            provider="deepseek",
            model="deepseek-v4-flash-vision-exp",
            input_tokens=usage.input_tokens,
            cached_input_tokens=usage.cached_input_tokens,
            output_tokens=usage.output_tokens,
            reasoning_tokens=usage.reasoning_tokens,
            occurred_at=datetime(2026, 10, 11, tzinfo=timezone.utc),
        )
        == 212_400
    )


def test_ai_telemetry_dimensions_only_expose_known_rate_card_models() -> None:
    assert safe_ai_telemetry_dimensions(
        provider="GLM",
        model=" GLM-5.2 ",
    ) == ("glm", "glm-5.2")
    assert safe_ai_telemetry_dimensions(
        provider="xai",
        model="private override sk-secret",
    ) == ("other", "other")


def test_ai_usage_metrics_require_consent_and_emit_only_bounded_dimensions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    from sentry_sdk.transport import Transport

    from vestry.desktop.serve import _init_sentry

    prefs = tmp_path / "preferences.json"
    monkeypatch.setenv("VESTRY_RUNTIME_MODE", "local_app")
    monkeypatch.setenv("VESTRY_TELEMETRY_PREFERENCES_FILE", str(prefs))
    monkeypatch.setenv("SENTRY_DSN", "https://public@example.invalid/1")
    options = {}
    with monkeypatch.context() as setup:
        setup.setattr(sentry_sdk, "is_initialized", lambda: False)
        setup.setattr(sentry_sdk, "init", lambda **kwargs: options.update(kwargs))
        _init_sentry()
    sent = []

    class Capture(Transport):
        def capture_envelope(self, envelope):
            sent.extend(envelope.items)

    options.update(transport=Capture, default_integrations=False)
    kwargs = {
        "provider": "xai",
        "model": "private override sk-secret",
        "scenario": "chat",
        "reasoning_effort": "high",
        "usage_kind": "inference",
        "input_type": None,
        "usage": NormalizedAiUsage(input_tokens=12, output_tokens=3),
        "total_tokens": 15,
        "duration_ms": 250,
        "cost_usd_ticks": 100_000,
        "cost_source": "estimated",
    }

    user_id = str(uuid4())
    run_id = uuid4()
    with sentry_sdk.init(**options), sentry_sdk.isolation_scope() as scope:
        scope.set_user(
            {
                "id": user_id,
                "username": "synthetic-user",
                "email": "test@example.invalid",
            }
        )
        scope.set_attribute("run_id", str(run_id))
        scope.set_attribute("session_id", "session-secret")
        scope.set_attribute("user.email", "explicit@example.invalid")
        scope.set_attribute("server.address", "private-workstation")
        scope.set_tag("run_id", str(run_id))
        with sentry_sdk.start_transaction(
            name="run", sampled=True, trace_id=run_id.hex
        ):
            # The old path sent a metric directly from this diagnostic scope.
            with monkeypatch.context() as baseline:
                baseline.setitem(
                    sentry_sdk.get_client().options, "before_send_metric", None
                )
                sentry_sdk.metrics.count("control", 1)
            ai_usage_module._capture_ai_usage_metrics(**kwargs)
            prefs.write_text('{"consentGranted":true,"productAnalytics":true}')
            ai_usage_module._capture_ai_usage_metrics(**kwargs)
            prefs.write_text(
                '{"consentGranted":true,"productAnalytics":true,"crashReports":true}'
            )
            sentry_sdk.capture_message("diagnostic association")
        sentry_sdk.flush()

    metrics = [
        row
        for item in sent
        if item.type == "trace_metric"
        for row in item.payload.json["items"]
    ]
    baseline, *usage = metrics
    assert baseline["trace_id"] == run_id.hex
    assert baseline["span_id"]
    assert baseline["attributes"]["run_id"]["value"] == str(run_id)
    assert baseline["attributes"]["session_id"]["value"] == "session-secret"
    assert baseline["attributes"]["user.email"]["value"] == "explicit@example.invalid"
    assert baseline["attributes"]["server.address"]["value"] == "private-workstation"
    assert len(usage) == 8
    assert {r["name"]: r["value"] for r in usage} == {
        "vestry.ai.request": 1,
        "vestry.ai.request.input_tokens": 12,
        "vestry.ai.request.cached_input_tokens": 0,
        "vestry.ai.request.output_tokens": 3,
        "vestry.ai.request.reasoning_tokens": 0,
        "vestry.ai.request.total_tokens": 15,
        "vestry.ai.request.duration": 250,
        "vestry.ai.request.cost": 100_000 / ai_usage_module.USD_TICKS_PER_DOLLAR,
    }
    trace_ids = {r["trace_id"] for r in usage}
    assert len(trace_ids) == 1
    assert trace_ids != {run_id.hex}
    assert UUID(trace_ids.pop()).version == 4
    dimensions = {
        "provider": "other",
        "model": "other",
        "scenario": "chat",
        "reasoning_effort": "high",
        "usage_kind": "inference",
        "input_type": "unspecified",
        "cost_source": "estimated",
    }
    sdk_metadata = {
        "sentry.environment",
        "sentry.release",
        "sentry.sdk.name",
        "sentry.sdk.version",
        "sentry.is_localhost",
    }
    for row in usage:
        assert "span_id" not in row
        attributes = row["attributes"]
        assert attributes.keys() <= dimensions.keys() | sdk_metadata
        assert {key: attributes[key]["value"] for key in dimensions} == dimensions
        assert {"sentry.sdk.name", "sentry.sdk.version"} <= attributes.keys()
    [diagnostic] = [item.get_event() for item in sent if item.type == "event"]
    assert diagnostic["user"]["id"] == user_id
    assert diagnostic["tags"]["run_id"] == str(run_id)
    assert diagnostic["contexts"]["trace"]["trace_id"] == run_id.hex


def test_range_start_is_inclusive() -> None:
    today = date(2026, 7, 18)

    assert range_start("7d", today=today) == date(2026, 7, 12)
    assert range_start("30d", today=today) == date(2026, 6, 19)
    assert range_start("all", today=today) is None


def test_resolve_usage_date_bounds_prefers_explicit_dates() -> None:
    today = date(2026, 7, 18)

    assert resolve_usage_date_bounds(
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 30),
        selected_range="30d",
        today=today,
    ) == (date(2026, 6, 1), date(2026, 6, 30), None)
    assert resolve_usage_date_bounds(
        selected_range="30d",
        today=today,
    ) == (date(2026, 6, 19), date(2026, 7, 18), "30d")
    assert resolve_usage_date_bounds(
        start_date=date(2026, 7, 10),
        end_date=date(2026, 7, 1),
        today=today,
    ) == (date(2026, 7, 1), date(2026, 7, 10), None)


def test_usage_comparison_uses_immediately_preceding_equal_length_window() -> None:
    assert resolve_usage_comparison_bounds(
        date(2026, 7, 1),
        date(2026, 7, 31),
    ) == (date(2026, 5, 31), date(2026, 6, 30))
    assert resolve_usage_comparison_bounds(
        date(2026, 7, 18),
        date(2026, 7, 18),
    ) == (date(2026, 7, 17), date(2026, 7, 17))
    assert resolve_usage_comparison_bounds(None, date(2026, 7, 18)) == (None, None)


def test_usage_metric_comparison_is_backend_owned_and_zero_safe() -> None:
    assert compare_usage_metric(150, 100) == {"percent": 50.0, "direction": "up"}
    assert compare_usage_metric(25, 100) == {"percent": 75.0, "direction": "down"}
    assert compare_usage_metric(100, 100) == {"percent": 0.0, "direction": "flat"}
    assert compare_usage_metric(10, 0) == {"percent": None, "direction": None}


def test_glm_cost_estimate_applies_cached_input_rate() -> None:
    assert (
        estimate_ai_cost_usd_ticks(
            provider="glm",
            model="glm-5.2",
            input_tokens=120,
            cached_input_tokens=80,
            output_tokens=30,
            reasoning_tokens=5,
        )
        == 2_088_000
    )


def test_gemini_cost_estimate_bills_thinking_as_output() -> None:
    assert (
        estimate_ai_cost_usd_ticks(
            provider="gemini",
            model="gemini-3.5-flash",
            input_tokens=240,
            cached_input_tokens=160,
            output_tokens=40,
            reasoning_tokens=12,
        )
        == 6_120_000
    )


def test_free_and_unknown_model_costs_remain_distinct() -> None:
    assert (
        estimate_ai_cost_usd_ticks(
            provider="glm",
            model="glm-4.7-flash",
            input_tokens=1_000,
            cached_input_tokens=500,
            output_tokens=200,
            reasoning_tokens=0,
        )
        == 0
    )
    assert (
        estimate_ai_cost_usd_ticks(
            provider="unknown",
            model="custom-model",
            input_tokens=1_000,
            cached_input_tokens=0,
            output_tokens=200,
            reasoning_tokens=0,
        )
        is None
    )


def test_voyage_cost_and_credit_conversion_use_fixed_point_units() -> None:
    cost_ticks = estimate_voyage_embedding_cost_usd_ticks(
        model="voyage-finance-2",
        total_tokens=250,
    )

    assert cost_ticks == 300_000
    assert usd_ticks_to_credit_microcredits(cost_ticks) == 12_000
    assert usd_ticks_to_credit_microcredits(25_000_000) == 1_000_000


def test_credit_receipt_payload_is_stable_and_scope_is_explicit() -> None:
    kwargs = {
        "provider": "voyage",
        "provider_account_id": "voyage-platform-default",
        "provider_request_id": "voyage:req-1",
        "provider_occurred_at": datetime(2026, 7, 23, tzinfo=timezone.utc),
        "attempt_id": str(uuid4()),
        "model": "voyage-finance-2",
        "usage_kind": "embedding",
        "input_type": "query",
        "total_tokens": 250,
        "cost_usd_ticks": 300_000,
        "provider_pricing_version": "voyage-finance-2-2026-07-23",
        "user_id": "user-1",
        "scenario": "voyage_embedding",
        "run_id": "run-1",
        "session_id": "session-1",
        "ai_usage_event_id": str(uuid4()),
    }
    first = CreditCostReceiptDraft.create(**kwargs)
    second = CreditCostReceiptDraft.create(
        **{**kwargs, "ai_usage_event_id": str(uuid4())}
    )

    assert first.payload_hash == second.payload_hash
    assert first.billing_scope == "user"
    assert first.credit_microcredits == 12_000


def test_deepseek_credit_receipt_is_platform_funded() -> None:
    receipt = CreditCostReceiptDraft.create(
        provider="deepseek",
        provider_account_id="deepseek-platform-default",
        provider_request_id="deepseek:req-1",
        provider_occurred_at=datetime(2026, 7, 25, tzinfo=timezone.utc),
        attempt_id=str(uuid4()),
        model="deepseek-v4-pro",
        usage_kind="inference",
        input_type=None,
        total_tokens=1_000,
        cost_usd_ticks=870_000,
        provider_pricing_version="deepseek-v4-usd-2026-07-25",
        user_id="user-1",
        scenario="chat",
        run_id="run-1",
        session_id="session-1",
        ai_usage_event_id=str(uuid4()),
    )

    assert receipt.provider == "deepseek"
    assert receipt.billing_scope == "user"
    assert receipt.credit_microcredits == 34_800


@pytest.mark.asyncio
async def test_credit_receipt_insert_is_idempotent_and_rejects_request_id_reuse() -> (
    None
):
    class Result:
        def __init__(self, row):
            self.row = row

        def mappings(self):
            return self

        def one_or_none(self):
            return self.row

        def one(self):
            assert self.row is not None
            return self.row

    class Session:
        def __init__(self) -> None:
            self.rows: dict[tuple[str, str, str], dict] = {}

        async def execute(self, statement, params):
            sql = str(statement)
            key = (
                params["provider"],
                params["provider_account_id"],
                params["provider_request_id"],
            )
            if "INSERT INTO credit_cost_receipts" in sql:
                if key in self.rows:
                    return Result(None)
                row = {
                    "id": params["id"],
                    "provider": params["provider"],
                    "provider_account_id": params["provider_account_id"],
                    "provider_request_id": params["provider_request_id"],
                    "ai_usage_event_id": params["ai_usage_event_id"],
                    "credit_microcredits": params["credit_microcredits"],
                    "cost_usd_ticks": params["cost_usd_ticks"],
                    "payload_hash": params["payload_hash"],
                    "created_at": None,
                }
                self.rows[key] = row
                return Result(row)
            return Result(self.rows[key])

    base = {
        "provider": "glm",
        "provider_account_id": "glm-platform-default",
        "provider_request_id": "glm:req-1",
        "provider_occurred_at": datetime(2026, 7, 23, tzinfo=timezone.utc),
        "attempt_id": str(uuid4()),
        "model": "glm-5.2",
        "usage_kind": "inference",
        "input_type": None,
        "total_tokens": 150,
        "cost_usd_ticks": 2_088_000,
        "provider_pricing_version": "zai-on-demand-2026-07-18",
        "user_id": "user-1",
        "scenario": "chat",
        "run_id": "run-1",
        "session_id": "session-1",
    }
    session = Session()
    first = await persist_credit_cost_receipt(
        session,  # type: ignore[arg-type]
        CreditCostReceiptDraft.create(
            **base,
            ai_usage_event_id=str(uuid4()),
        ),
    )
    retry = await persist_credit_cost_receipt(
        session,  # type: ignore[arg-type]
        CreditCostReceiptDraft.create(
            **base,
            ai_usage_event_id=str(uuid4()),
        ),
    )

    assert first.inserted is True
    assert retry.inserted is False
    assert retry.id == first.id

    with pytest.raises(CreditReceiptConflictError):
        await persist_credit_cost_receipt(
            session,  # type: ignore[arg-type]
            CreditCostReceiptDraft.create(
                **{**base, "total_tokens": 151},
                ai_usage_event_id=str(uuid4()),
            ),
        )


def test_provider_statement_keeps_free_allowance_separate_from_shadow_price() -> None:
    statement = ProviderBillingStatementDraft.create(
        provider="voyage",
        provider_account_id="voyage-platform-default",
        billing_timezone="UTC",
        period_start=date(2026, 7, 1),
        period_end=date(2026, 7, 31),
        external_statement_id="voyage-july-2026",
        revision=1,
        source_digest="a" * 64,
        lines=[
            ProviderStatementLineDraft.create(
                external_line_id="invoice-total",
                gross_cost_usd_ticks=1_200_000_000,
                provider_credit_usd_ticks=1_000_000_000,
                net_cost_usd_ticks=200_000_000,
            )
        ],
    )

    assert statement.gross_cost_usd_ticks == 1_200_000_000
    assert statement.provider_credit_usd_ticks == 1_000_000_000
    assert statement.net_cost_usd_ticks == 200_000_000


def test_format_usage_model_label_includes_effort() -> None:
    assert format_usage_model_label("glm-5.2", "none") == "glm-5.2-none"
    assert format_usage_model_label("glm-5.2", "max") == "glm-5.2-max"
    assert format_usage_model_label("glm-5.2", None) == "glm-5.2"
    assert (
        format_usage_model_label("gemini-3.5-flash", "high") == "gemini-3.5-flash-high"
    )


def test_resolve_reasoning_effort_from_provider_options() -> None:
    assert (
        resolve_reasoning_effort(
            metadata={"provider_options": {"thinking": False}},
        )
        == "none"
    )
    assert (
        resolve_reasoning_effort(
            explicit="max",
            metadata={
                "provider_options": {
                    "thinking": True,
                    "reasoning_effort": "low",
                }
            },
        )
        == "max"
    )
    assert resolve_reasoning_effort(metadata={}) is None


def test_normalize_usage_page_clamps_and_defaults() -> None:
    assert normalize_usage_page(page=1, page_size=100, total=603) == (1, 100)
    assert normalize_usage_page(page=9, page_size=100, total=603) == (7, 100)
    # Invalid page size falls back to 100; with total=40 that is a single page.
    assert normalize_usage_page(page=2, page_size=17, total=40) == (1, 100)
    assert normalize_usage_page(page=2, page_size=25, total=40) == (2, 25)


def test_ai_usage_response_accepts_native_database_uuid() -> None:
    event_id = uuid4()

    payload = {
        "monthly_token_limit": 1_000_000,
        "range": None,
        "start_date": "2026-06-19",
        "end_date": "2026-07-18",
        "timezone": "Asia/Hong_Kong",
        "available_months": ["2026-07"],
        "models": [],
        "totals": {
            "requests": 1,
            "input_tokens": 120,
            "cached_input_tokens": 80,
            "output_tokens": 30,
            "reasoning_tokens": 5,
            "total_tokens": 150,
            "cost_usd_ticks": 2_088_000,
            "costed_requests": 1,
            "shadow_credit_microcredits": 83_520,
            "shadow_cost_usd_ticks": 2_088_000,
            "glm_credit_microcredits": 83_520,
            "voyage_credit_microcredits": 0,
            "deepseek_credit_microcredits": 0,
        },
        "comparison": {
            "start_date": "2026-05-20",
            "end_date": "2026-06-18",
            "requests": {"percent": 12.5, "direction": "up"},
            "total_tokens": {"percent": 8.0, "direction": "down"},
            "shadow_credit_microcredits": {"percent": 0.0, "direction": "flat"},
            "shadow_cost_usd_ticks": {"percent": None, "direction": None},
        },
        "daily": [],
        "recent": [
            {
                "id": event_id,
                "created_at": "2026-07-18T04:17:00+00:00",
                "scenario": "chat",
                "provider": "glm",
                "provider_request_id": "glm-provider-request-1",
                "model": "glm-5.2",
                "model_label": "glm-5.2-max",
                "reasoning_effort": "max",
                "input_tokens": 120,
                "cached_input_tokens": 80,
                "output_tokens": 30,
                "reasoning_tokens": 5,
                "total_tokens": 150,
                "cost_usd_ticks": 2_088_000,
                "cost_source": "estimated",
                "duration_ms": 250,
                "run_id": "run-1",
                "session_id": "session-1",
                "credit_receipt_id": uuid4(),
                "credit_microcredits": 83_520,
                "usage_kind": "inference",
                "input_type": None,
                "credit_pricing_version": "vestry-credit-usd-0.0025-v1",
                "provider_pricing_version": "zai-on-demand-2026-07-18",
                "billing_scope": "user",
            }
        ],
        "recent_total": 1,
        "page": 1,
        "page_size": 100,
    }
    raw = payload["recent"][0]
    payload["recent"] = [summarize_usage_group(event_id, [raw])]
    response = AiUsageResponse.model_validate(payload)

    assert response.monthly_token_limit == 1_000_000
    assert response.recent[0].id == event_id
    assert response.recent[0].model_label == "glm-5.2-max"
    assert response.page_size == 100
    assert response.model_dump(mode="json")["recent"][0]["id"] == str(event_id)
    assert response.recent[0].requests[0].cost_source == "estimated"
    assert response.recent[0].cost_usd_ticks == 2_088_000
    assert response.totals.deepseek_credit_microcredits == 0
    assert response.comparison.requests.direction == "up"
    assert response.comparison.total_tokens.percent == 8.0
