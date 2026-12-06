"""Project the work history stored alongside an interaction's attributed answer."""

from collections.abc import Iterable
from typing import Any

from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    RunCompletedEvent,
    RuntimeStreamEvent,
)


def interaction_history_steps(
    events: Iterable[RuntimeStreamEvent],
) -> list[dict[str, Any]]:
    steps = []
    for event in events:
        if event.event in {
            "assistant_message_delta",
            "evidence_frontier_updated",
            "reasoning_window_started",
            "reasoning_window_completed",
            "reasoning_delta",
        }:
            continue
        if isinstance(event, AnswerDocumentEvent):
            step = event.model_dump(
                mode="json", exclude_none=True, exclude={"document", "attribution"}
            )
            step["document_id"] = event.document.document_id
            step["revision"] = event.document.revision
            step["graph_hash"] = event.attribution.graph_hash
        elif isinstance(event, RunCompletedEvent):
            # Keep the terminal receipt, including duration, usage and provider
            # accounting. The interaction owns the validated document and graph.
            step = event.model_dump(
                mode="json",
                exclude_none=True,
                exclude={"output": {"document", "attribution"}},
            )
        else:
            step = event.model_dump(mode="json", exclude_none=True)
        steps.append(step)
    return steps
