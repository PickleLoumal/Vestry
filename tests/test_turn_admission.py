"""Admission preserves routing without a second model or skill selector."""

from types import SimpleNamespace

import pytest

from vestry.runtime.loop.admission import plan_turn
from vestry.runtime.loop.models import TurnExecutionKind, TurnRequest, TurnRoute
from vestry.runtime.providers.contracts import ProviderName


def request(query, **metadata):
    return TurnRequest(
        run_id="admission",
        query=query,
        provider=ProviderName.DEEPSEEK,
        metadata=metadata,
    )


@pytest.mark.parametrize(
    "query",
    [
        "晚餐100 @卡",
        "好了",
        "done",
        "okay",
        "Just checking in with you",
        "全面分析我的财务状况",
        "我想建一个goal",
    ],
)
def test_non_greetings_use_the_active_agent(query):
    assert plan_turn(request(query)).route is TurnRoute.AGENTIC


@pytest.mark.parametrize("query", ["你好!", "你好，谢谢。", "Hello, thank you!"])  # noqa: RUF001
def test_standalone_greetings_are_direct(query):
    assert plan_turn(request(query)).route is TurnRoute.DIRECT


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize(
    "metadata",
    [
        {"financial_mission_mode": "required"},
        {"turn_execution_kind": "financial_mission"},
    ],
)
def test_explicit_mission_and_resumed_execution_kind(monkeypatch, enabled, metadata):
    monkeypatch.setattr(
        "vestry.runtime.loop.admission.get_settings",
        lambda: SimpleNamespace(financial_missions_enabled=enabled),
    )
    plan = plan_turn(request("Assess my cash safety", **metadata))
    assert plan.route is TurnRoute.AGENTIC
    assert plan.execution_kind is (
        TurnExecutionKind.FINANCIAL_MISSION if enabled else TurnExecutionKind.CHAT
    )


def test_invalid_durable_execution_kind_is_rejected():
    with pytest.raises(ValueError):
        plan_turn(request("continue", turn_execution_kind="invalid"))
