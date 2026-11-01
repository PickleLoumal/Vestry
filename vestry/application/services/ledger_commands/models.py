"""A prepared business command is independent of its delivery and approval UI."""

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class PreparedCommand:
    kind: str
    title: str
    summary: str
    entries: list[dict[str, Any]]

    @classmethod
    def single(
        cls,
        *,
        action_type,
        kind,
        title,
        summary,
        item_summary=None,
        payload,
        details,
        impact_snapshot,
    ):
        return cls(
            kind=kind,
            title=title,
            summary=summary,
            entries=[
                {
                    "action_type": action_type,
                    "summary": item_summary if item_summary is not None else title,
                    "payload": payload,
                    "details": details,
                    "impact_snapshot": impact_snapshot,
                }
            ],
        )


@dataclass(frozen=True, slots=True)
class CommandHandlers:
    executors: dict
    revision_builders: dict = field(default_factory=dict)
    payload_normalizers: dict = field(default_factory=dict)
    payload_patch_normalizers: dict = field(default_factory=dict)
    editable_fields: dict = field(default_factory=dict)
