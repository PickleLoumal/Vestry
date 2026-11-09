"""VQL supplies facts; a normal final response owns the unrestricted analysis."""

import json
import shlex

import pytest

from tests.analysis_runtime.test_command_authoring import _run_prepared
from tests.analysis_runtime.test_command_authoring import runtime as _native_runtime
from tests.support.responses import assistant_message_events
from tests.support.vql_publication import NativeRuntime
from tests.test_answer_verification import _context, _final_identity
from tests.test_model_tool_loop import _FakeResponsesClient, _tool_snapshot
from tests.vql.test_domain_protocol import engine
from vestry.agents.guardian import GuardianAgent
from vestry.attribution.compiler import AnswerAttributor
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.orchestrator.tools.analysis_workspace import (
    _prepare_analysis_exec,
    _tool_output,
)
from vestry.runtime.loop.execution import AnswerVerifier
from vestry.runtime.loop.model_loop import (
    ModelToolLoop,
    RuntimeCompleted,
    RuntimeTextDelta,
)
from vestry.runtime.loop.models import AgentOutcome

native_runtime = _native_runtime


@pytest.mark.asyncio
async def test_ordinary_final_reply_is_the_only_chat_completion():
    text = "完整分析与建议保留,不要求运行代码来提交答案。"
    client = _FakeResponsesClient(
        streams=[
            [
                *assistant_message_events(text),
                ResponseCompleted(response_id="final", usage={}),
            ]
        ]
    )
    events = [
        e
        async for e in ModelToolLoop(
            client=client, tool_registry=_tool_snapshot({})
        ).run(model="test", input="全面分析我的财务状况")
    ]
    assert isinstance(events[-1], RuntimeCompleted)
    assert "".join(e.text for e in events if isinstance(e, RuntimeTextDelta)) == text
    assert len(client.create_calls) == 1


@pytest.mark.asyncio
async def test_code_query_retains_native_facts_without_answer_submission(
    native_runtime,
):
    native = NativeRuntime(engine(n=1)[0])
    native_runtime._domain_query = native.query
    code = """
import json
import ledger_client as lc
assert not hasattr(lc, 'answer')
result = lc.query({'queries':[{'name':'tx','domain':'transaction'}]})
table = result['items']['tx']
amount = lc.scalar(table, 'amount')
print(json.dumps({'ref':amount.ref, 'text':f'支出为{amount:,.2f}。完整分析保留。',
                  'name':str(table['rows'][0]['description']),
                  'table':table['answer_token']}))
"""
    prepared = await _prepare_analysis_exec(
        {"cmd": "python3 -c " + shlex.quote(code), "yield_time_ms": 10000},
        native.context,
    )
    result = await _run_prepared(native_runtime, prepared)
    assert result.status == "succeeded", result.stderr.text
    returned = json.loads(result.stdout.text)
    assert "_answer_submitted" not in _tool_output(
        result, chat_session_id="native-session"
    )
    source = native.run.reference_index().evidence_for_reference(returned["ref"])
    answer = AnswerAttributor.compile(
        raw_markdown=returned["text"],
        evidence=native.run.freeze(),
    )
    assert answer.attribution.evidence[0].evidence_id == source.evidence_id
    assert answer.attribution.evidence[0].quantity.decimal_value == 1
    assert "完整分析保留。" in answer.document.plain_text
    description = AnswerAttributor.compile(
        raw_markdown=returned["name"], evidence=native.run.freeze()
    )
    assert description.document.plain_text == "Meal 0"
    assert description.attribution.edges[0].bindings
    table = AnswerAttributor.compile(
        raw_markdown=returned["table"], evidence=native.run.freeze()
    )
    assert any(block.type == "table" for block in table.document.blocks)


@pytest.mark.asyncio
async def test_verifier_uses_native_identities_without_a_second_model(monkeypatch):
    native = NativeRuntime(engine(n=1)[0])
    result = await native.query({"queries": [{"name": "tx", "domain": "transaction"}]})
    from vestry.vql.sdk.ledger_client import _decode_result, scalar

    table = _decode_result(result.result)["items"]["tx"]
    text = (
        f"这笔支出为{scalar(table, 'amount')}。" + "建议结合预算与实际用途判断。" * 21
    )
    context = _context(native.run.run_id)

    async def unexpected(**_kwargs):
        pytest.fail("Publishing native values must not call a source-selection model")

    monkeypatch.setattr(context.provider.client, "create", unexpected)
    result = await AnswerVerifier(guardian_agent=GuardianAgent())(
        context,
        AgentOutcome(
            draft_markdown=text,
            draft_visibility="user",
            final_response_identity=_final_identity(),
            attribution_snapshot=native.run.freeze(),
        ),
    )
    assert result.answer.document.plain_text.count("建议结合预算与实际用途判断。") == 21
    assert result.record.checked_mention_count == 1


@pytest.mark.asyncio
async def test_bare_equal_number_is_never_given_an_inferred_source():
    native = NativeRuntime(engine(n=1)[0])
    await native.query({"queries": [{"name": "tx", "domain": "transaction"}]})
    text = "支出1 HKD。完整解释和建议都必须留下。"
    result = await AnswerVerifier(guardian_agent=GuardianAgent())(
        _context(native.run.run_id),
        AgentOutcome(
            draft_markdown=text,
            draft_visibility="user",
            final_response_identity=_final_identity(),
            attribution_snapshot=native.run.freeze(),
        ),
    )
    assert result.answer.document.plain_text == text
    assert not result.answer.attribution.edges
    assert result.record.status == "flagged"
