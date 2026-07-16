"""Provider-neutral ordering policy for one agent rollout.

The runtime has two legitimate orders that must never be conflated:

* emission order is the live order observed by the UI;
* canonical order is the provider/call order used for model-visible history.

This module owns the small amount of state shared by those projections.  It
does not execute tools or emit assistant prose.  In particular, a deterministic
work update is a runtime-only status item and is never added to the model
transcript.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

WorkUpdateMode = Literal["off", "when_missing", "always_before_visible_batch"]


@dataclass(frozen=True, slots=True)
class WorkUpdatePolicy:
    """Policy for deterministic status items before visible tool batches."""

    mode: WorkUpdateMode = "when_missing"


@dataclass(frozen=True, slots=True)
class WorkUpdateDecision:
    """A runtime-only status decision produced by :class:`OrderedRollout`."""

    item_id: str
    provider_turn: int
    state: Literal["working"]
    label_key: Literal["working"]
    related_call_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OrderedRolloutSnapshot:
    """Serializable state required to resume deterministic update decisions."""

    run_id: str
    commentary_turns: tuple[int, ...] = ()
    work_update_turns: tuple[int, ...] = ()


class OrderedRollout:
    """Keep provider-turn ordering decisions behind one narrow interface."""

    def __init__(
        self,
        *,
        run_id: str,
        work_update_policy: WorkUpdatePolicy | None = None,
    ) -> None:
        normalized_run_id = run_id.strip()
        if not normalized_run_id:
            raise ValueError("OrderedRollout.run_id must not be blank")
        self._run_id = normalized_run_id
        self._policy = work_update_policy or WorkUpdatePolicy()
        self._commentary_turns: set[int] = set()
        self._work_update_turns: set[int] = set()

    def note_commentary(self, *, provider_turn: int, text: str) -> None:
        """Record meaningful model commentary without storing its content."""

        if text.strip():
            self._commentary_turns.add(provider_turn)

    def begin_visible_tool_batch(
        self,
        *,
        provider_turn: int,
        call_ids: tuple[str, ...],
    ) -> WorkUpdateDecision | None:
        """Return at most one fallback update for a provider tool turn."""

        visible_call_ids = tuple(
            dict.fromkeys(call_id for call_id in call_ids if call_id)
        )
        if not visible_call_ids or self._policy.mode == "off":
            return None
        if provider_turn in self._work_update_turns:
            return None
        if (
            self._policy.mode == "when_missing"
            and provider_turn in self._commentary_turns
        ):
            return None

        self._work_update_turns.add(provider_turn)
        return WorkUpdateDecision(
            item_id=f"{self._run_id}:work:provider-turn:{provider_turn}",
            provider_turn=provider_turn,
            state="working",
            label_key="working",
            related_call_ids=visible_call_ids,
        )

    def snapshot(self) -> OrderedRolloutSnapshot:
        return OrderedRolloutSnapshot(
            run_id=self._run_id,
            commentary_turns=tuple(sorted(self._commentary_turns)),
            work_update_turns=tuple(sorted(self._work_update_turns)),
        )

    @classmethod
    def restore(
        cls,
        snapshot: OrderedRolloutSnapshot,
        *,
        work_update_policy: WorkUpdatePolicy | None = None,
    ) -> OrderedRollout:
        rollout = cls(
            run_id=snapshot.run_id,
            work_update_policy=work_update_policy,
        )
        rollout._commentary_turns.update(snapshot.commentary_turns)
        rollout._work_update_turns.update(snapshot.work_update_turns)
        return rollout


__all__ = [
    "OrderedRollout",
    "OrderedRolloutSnapshot",
    "WorkUpdateDecision",
    "WorkUpdateMode",
    "WorkUpdatePolicy",
]
