"""Project the public summary parts shared by Responses API streams."""

from collections.abc import Iterator
from typing import Any

from vestry.infrastructure.clients.responses_types import ResponseReasoningDelta


class ResponsesSummaryStream:
    """Track the provider's displayable reasoning parts within one model request."""

    def __init__(self) -> None:
        self._parts: dict[tuple[str, int], tuple[int, list[str]]] = {}

    def append_part(
        self, item_id: object, part_index: object, text: object, *, snapshot: bool
    ) -> Iterator[ResponseReasoningDelta]:
        if (
            not isinstance(item_id, str)
            or not item_id
            or type(part_index) is not int
            or part_index < 0
            or not isinstance(text, str)
            or not text
        ):
            return
        key = (item_id, part_index)
        index, chunks = self._parts.setdefault(key, (len(self._parts), []))
        if snapshot:
            # Text-done, part-done, item-done and terminal output can all
            # repeat the same text. Only publish an actual extension.
            prior = "".join(chunks)
            if not text.startswith(prior):
                return
            text = text[len(prior) :]
        if text:
            chunks.append(text)
            yield ResponseReasoningDelta(text=text, summary_index=index)

    def event(self, event: dict[str, Any]) -> Iterator[ResponseReasoningDelta]:
        kind = event.get("type")
        item_id = event.get("item_id")
        part_index = event.get("summary_index", 0)
        if kind == "response.reasoning_summary_text.delta":
            yield from self.append_part(
                item_id, part_index, event.get("delta"), snapshot=False
            )
        elif kind == "response.reasoning_summary_text.done":
            yield from self.append_part(
                item_id, part_index, event.get("text"), snapshot=True
            )
        elif kind == "response.reasoning_summary_part.done":
            part = event.get("part")
            if isinstance(part, dict) and part.get("type") == "summary_text":
                yield from self.append_part(
                    item_id, part_index, part.get("text"), snapshot=True
                )
        elif kind == "response.output_item.done":
            yield from self.item(event.get("item"))

    def item(self, item: Any) -> Iterator[ResponseReasoningDelta]:
        if not isinstance(item, dict) or item.get("type") != "reasoning":
            return
        summary = item.get("summary")
        if isinstance(summary, list):
            for index, part in enumerate(summary):
                if isinstance(part, dict) and part.get("type") == "summary_text":
                    yield from self.append_part(
                        item.get("id"), index, part.get("text"), snapshot=True
                    )
