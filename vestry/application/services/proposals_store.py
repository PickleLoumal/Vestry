"""
Proposal store primitives for approval-gated ledger write intents.
"""

from __future__ import annotations

import asyncio
from copy import deepcopy
from typing import Protocol


class ProposalStore(Protocol):
    async def save(self, proposal: dict[str, object]) -> None: ...

    async def get(self, proposal_id: str) -> dict[str, object] | None: ...


class InMemoryProposalStore:
    """
    Lightweight process-local proposal store.

    The plan allows PostgreSQL or in-memory storage. In-memory is sufficient for
    local development and test flows, while keeping the lifecycle logic isolated
    behind an async store contract for future persistence upgrades.
    """

    def __init__(self) -> None:
        self._rows: dict[str, dict[str, object]] = {}
        self._lock = asyncio.Lock()

    async def save(self, proposal: dict[str, object]) -> None:
        proposal_id = proposal.get("proposal_id")
        if not isinstance(proposal_id, str) or not proposal_id:
            raise ValueError("proposal_id is required")

        async with self._lock:
            self._rows[proposal_id] = deepcopy(proposal)

    async def get(self, proposal_id: str) -> dict[str, object] | None:
        async with self._lock:
            row = self._rows.get(proposal_id)
            return deepcopy(row) if row is not None else None
