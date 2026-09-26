from __future__ import annotations

from vestry.infrastructure.clients.responses_types import (
    AssistantMessagePhase,
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseStreamEvent,
)


def assistant_message_events(
    *chunks: str,
    item_id: str = "test-assistant-message",
    phase: AssistantMessagePhase | None = None,
    output_index: int = 0,
) -> tuple[ResponseStreamEvent, ...]:
    """Build one complete canonical assistant-message lifecycle for a test stream."""

    return (
        ResponseAssistantMessageStart(
            item_id=item_id,
            phase=phase,
            output_index=output_index,
        ),
        *(
            ResponseAssistantMessageDelta(
                item_id=item_id,
                phase=phase,
                text=chunk,
                output_index=output_index,
            )
            for chunk in chunks
        ),
        ResponseAssistantMessageDone(
            item_id=item_id,
            phase=phase,
            text="".join(chunks),
            output_index=output_index,
        ),
    )


__all__ = ["assistant_message_events"]
