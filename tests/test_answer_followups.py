"""Follow-up metadata survives final verification and serialized publication."""

import json

import pytest

from tests.test_answer_verification import _context, _final_identity
from vestry.agents.guardian import GuardianAgent
from vestry.attribution.contracts import AttributedAnswer
from vestry.attribution.run import AttributionRun
from vestry.runtime.loop.execution import AnswerVerifier
from vestry.runtime.loop.models import AgentOutcome, ModelAnswer


@pytest.mark.asyncio
async def test_related_followups_survive_verification_and_publication_round_trip():
    context = _context("related-followups")
    labels = [
        "How does this compare with web search?",
        "Show another way to approach this.",
        "What changes when the sources disagree?",
    ]
    model_answer = ModelAnswer.model_validate_json(
        json.dumps(
            {
                "markdown": "Here is the completed explanation.",
                "suggested_actions": [
                    {"kind": "question", "label": label, "prompt": label}
                    for label in labels
                ],
            }
        )
    )
    outcome = await AnswerVerifier(guardian_agent=GuardianAgent())(
        context,
        AgentOutcome(
            draft_markdown=model_answer.markdown,
            draft_visibility="user",
            final_response_identity=_final_identity(),
            attribution_snapshot=AttributionRun.open(
                run_id=context.request.run_id,
                session_id=context.request.session_id,
            ).freeze(),
            suggested_actions=tuple(model_answer.suggested_actions),
        ),
    )
    restored = AttributedAnswer.model_validate_json(outcome.answer.model_dump_json())
    assert [action.label for action in restored.document.suggested_actions] == labels
    assert restored.document.digest == outcome.answer.document.digest
    assert restored.document.plain_text == model_answer.markdown
    assert all(label not in restored.document.plain_text for label in labels)
    assert context.emitter.events == ()
