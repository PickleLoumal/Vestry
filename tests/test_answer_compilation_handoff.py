"""The final owner compiles and validates once, retaining source conflict checks."""

from unittest.mock import Mock

import pytest

from tests.test_answer_authoring_loop import _snapshot
from tests.test_loop_execution import _execution_context, _final_identity
from vestry.agents.guardian import GuardianAgent
from vestry.runtime.loop import execution
from vestry.runtime.loop.models import AgentOutcome


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("draft", "expected_issue"),
    [
        ("Expense: [100 HKD](value:v1).", None),
        ("Expense: 100 HKD.", "BARE_QUANTITY"),
        ("Expense: [101 HKD](value:v1).", "VALUE_LABEL_MISMATCH"),
    ],
)
async def test_single_compilation_preserves_missing_and_conflicting_sources(
    monkeypatch, draft, expected_issue
):
    compiler = Mock(wraps=execution._compile_answer_for_delivery)
    monkeypatch.setattr(execution, "_compile_answer_for_delivery", compiler)
    guardian = Mock(wraps=GuardianAgent())
    agent = AgentOutcome(
        draft_markdown=draft,
        draft_visibility="user",
        attribution_snapshot=_snapshot(),
        final_response_identity=_final_identity(),
    )
    result = await execution.AnswerVerifier(guardian_agent=guardian)(
        _execution_context(), agent
    )
    assert compiler.call_count == 1
    guardian.validate.assert_called_once()
    codes = {issue.code for issue in result.record.issues}
    if expected_issue:
        assert expected_issue in codes
    else:
        assert not codes
