"""Slash command dispatchers for the curated memory layer (PR4).

Three commands, all wired into both the prompt-toolkit REPL and the
Textual TUI palette:

- ``/memory``                 — list active curated memories, grouped
                                 by type. Optional positional argument
                                 narrows by type (``user_profile``…).
- ``/forget <id-or-prefix>``  — delete a single memory. The id may be
                                 a full UUID or a unique prefix from
                                 ``/memory``'s output. Refuses
                                 ``user_profile`` deletes by default
                                 (matches the dream guardrail);
                                 ``--force`` overrides.
- ``/dream [--force]``        — manually trigger a consolidation pass.
                                 Returns a one-line summary; the
                                 actual run mirrors the background
                                 loop so single-flight gating still
                                 applies.

Each dispatcher returns a small ``SlashCommandResult`` so the calling
UI layer can render text + a status colour without re-implementing
formatting logic per surface.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

from vestry.config import Settings
from vestry.infrastructure.rag.curated import CuratedMemoryService
from vestry.infrastructure.rag.dream import DreamRunner
from vestry.infrastructure.rag.models import CuratedMemory
from vestry.logging import get_logger
from vestry.orchestrator.langgraph.providers.base import ProviderRegistry
from vestry.orchestrator.prompts.memory_taxonomy import MEMORY_TYPES
from vestry.runtime.dream_jobs import DreamJobService

logger = get_logger(__name__)


_FORCE_FLAG = "--force"
_PROTECTED_TYPES: frozenset[str] = frozenset({"user_profile"})


@dataclass(frozen=True, slots=True)
class SlashCommandResult:
    """Return type for the three dispatchers."""

    status: str  # "ok" | "error" | "warn" | "noop"
    message: str


# ---------------------------------------------------------------------------
# Argument parsing helpers
# ---------------------------------------------------------------------------


def _split_args(args: str) -> tuple[list[str], bool]:
    """Split ``args`` into positional tokens and a ``force`` flag."""
    raw = (args or "").strip().split()
    force = _FORCE_FLAG in raw
    positional = [t for t in raw if t != _FORCE_FLAG]
    return positional, force


def _resolve_memory_id(
    *, candidate: str, memories: Iterable[CuratedMemory]
) -> tuple[UUID | None, str | None]:
    """Resolve a full UUID or unique prefix to one of the user's
    memories. Returns ``(uuid, error_message)``: exactly one is
    non-None.

    A short prefix is convenient — ``/memory`` only renders the first
    8 characters of each id by default — but ambiguous prefixes must
    fail loudly rather than silently delete the first match.
    """
    candidate = candidate.strip().lower()
    if not candidate:
        return None, "missing memory id"
    try:
        return UUID(candidate), None
    except ValueError:
        pass

    matches = [m for m in memories if str(m.id).startswith(candidate)]
    if not matches:
        return None, f"no memory matches prefix {candidate!r}"
    if len(matches) > 1:
        sample = ", ".join(str(m.id)[:12] + "…" for m in matches[:4])
        return None, (
            f"prefix {candidate!r} is ambiguous ({len(matches)} matches: {sample})"
        )
    return matches[0].id, None


# ---------------------------------------------------------------------------
# /memory
# ---------------------------------------------------------------------------


async def cmd_memory(
    *,
    user_id: str,
    curated: CuratedMemoryService,
    args: str = "",
) -> SlashCommandResult:
    """List active curated memories for ``user_id``.

    Optional positional arg = a memory_type filter. Result is grouped
    by type so the operator can scan profile-level facts separately
    from playbooks. ID is rendered as the first 8 chars + ``…`` so
    the output stays readable; ``/forget`` accepts the same prefix.
    """
    positional, _force = _split_args(args)
    type_filter: str | None = None
    if positional:
        type_filter = positional[0]
        if type_filter not in MEMORY_TYPES:
            return SlashCommandResult(
                status="error",
                message=(
                    f"unknown memory_type {type_filter!r} — expected one of "
                    f"{', '.join(MEMORY_TYPES)}"
                ),
            )

    try:
        memories = await curated.list_for_user(
            user_id=user_id, memory_type=type_filter, limit=200
        )
    except Exception as exc:
        logger.warning(
            "slash_memory_list_failed", user_id=user_id, error=str(exc)
        )
        return SlashCommandResult(
            status="error", message=f"failed to list memories: {exc}"
        )

    if not memories:
        return SlashCommandResult(
            status="noop",
            message=(
                "(no curated memories)"
                if type_filter is None
                else f"(no memories of type {type_filter})"
            ),
        )

    groups: dict[str, list[CuratedMemory]] = {t: [] for t in MEMORY_TYPES}
    for m in memories:
        groups.setdefault(m.memory_type, []).append(m)

    lines: list[str] = []
    for mtype in MEMORY_TYPES:
        bucket = groups.get(mtype) or []
        if type_filter is not None and mtype != type_filter:
            continue
        if not bucket:
            continue
        lines.append(f"# {mtype} ({len(bucket)})")
        for m in bucket:
            id_short = str(m.id)[:8]
            title = (m.title or "").strip()
            lines.append(
                f"  {id_short}…  conf={m.confidence:.2f}  {title}"
            )
        lines.append("")

    return SlashCommandResult(
        status="ok", message="\n".join(lines).rstrip()
    )


# ---------------------------------------------------------------------------
# /forget
# ---------------------------------------------------------------------------


async def cmd_forget(
    *,
    user_id: str,
    curated: CuratedMemoryService,
    args: str,
) -> SlashCommandResult:
    """Delete a single curated memory by id (or unique prefix).

    Refuses to delete a ``user_profile`` row unless ``--force`` is
    supplied — matches the dream-runner guardrail. If you want to
    *correct* a profile fact rather than nuke it, use the agent's
    ``remember`` tool to write a corrected memory and let the dream
    job supersede the old one.
    """
    positional, force = _split_args(args)
    if not positional:
        return SlashCommandResult(
            status="error", message="usage: /forget <id-or-prefix> [--force]"
        )

    try:
        memories = await curated.list_for_user(user_id=user_id, limit=500)
    except Exception as exc:
        logger.warning(
            "slash_forget_list_failed", user_id=user_id, error=str(exc)
        )
        return SlashCommandResult(
            status="error", message=f"failed to enumerate memories: {exc}"
        )

    memory_id, err = _resolve_memory_id(
        candidate=positional[0], memories=memories
    )
    if memory_id is None:
        return SlashCommandResult(status="error", message=err or "id error")

    target = next((m for m in memories if m.id == memory_id), None)
    if target is None:
        return SlashCommandResult(
            status="error",
            message=f"memory {memory_id} is not active (already superseded?)",
        )
    if target.memory_type in _PROTECTED_TYPES and not force:
        return SlashCommandResult(
            status="warn",
            message=(
                f"refusing to delete {target.memory_type} memory "
                f"{str(memory_id)[:8]}… without --force; "
                "supersede it via `remember` or re-run with --force"
            ),
        )

    try:
        deleted = await curated.delete(user_id=user_id, memory_id=memory_id)
    except Exception as exc:
        logger.warning(
            "slash_forget_failed",
            user_id=user_id,
            memory_id=str(memory_id),
            error=str(exc),
        )
        return SlashCommandResult(
            status="error", message=f"delete failed: {exc}"
        )
    if not deleted:
        return SlashCommandResult(
            status="warn", message=f"no row removed for {memory_id}"
        )

    return SlashCommandResult(
        status="ok",
        message=(
            f"deleted {target.memory_type} memory "
            f"{str(memory_id)[:8]}…  ({target.title})"
        ),
    )


# ---------------------------------------------------------------------------
# /dream
# ---------------------------------------------------------------------------


async def cmd_dream(
    *,
    user_id: str,
    curated: CuratedMemoryService,
    runner: DreamRunner | None = None,
    job_service: DreamJobService | None = None,
    memory_service=None,
    provider_registry: ProviderRegistry | None = None,
    settings: Settings | None = None,
    args: str = "",
) -> SlashCommandResult:
    """Manually trigger a consolidation pass.

    Constructs a ``DreamJobService`` on demand if one is not supplied.
    ``--force`` bypasses the time + session minima inside the runner,
    while the job service records the run and prevents duplicate active
    execution across slash + loop callers.
    """
    _positional, force = _split_args(args)

    if job_service is None:
        if memory_service is None or provider_registry is None or settings is None:
            return SlashCommandResult(
                status="error",
                message=(
                    "dream job service not configured "
                    "(missing memory/provider/settings)"
                ),
            )
        job_service = DreamJobService(
            memory=memory_service,
            curated=curated,
            provider_registry=provider_registry,
            settings=settings,
            runner_factory=(
                (lambda **_kwargs: runner) if runner is not None else None
            ),
        )

    try:
        run = await job_service.execute_run(
            user_id=user_id,
            force=force,
            trigger="cli",
        )
    except Exception as exc:
        logger.warning("slash_dream_failed", user_id=user_id, error=str(exc))
        return SlashCommandResult(
            status="error", message=f"dream run raised: {exc}"
        )

    run_prefix = str(run.id)[:8]
    if run.status == "applied":
        return SlashCommandResult(
            status="ok",
            message=(
                f"run={run_prefix} applied {run.ops_applied}/{run.ops_proposed} ops "
                f"(superseded={len(run.superseded_ids)} "
                f"rewritten={len(run.rewritten_ids)} "
                f"deleted={len(run.deleted_ids)})"
            ),
        )
    if run.status == "no_op":
        return SlashCommandResult(
            status="noop",
            message=(
                f"run={run_prefix} no edits proposed (proposed={run.ops_proposed}); "
                "store is already coherent"
            ),
        )
    if run.status in {"skipped", "cancelled"}:
        reason = run.gate_detail or run.error or run.status
        return SlashCommandResult(
            status="warn",
            message=f"run={run_prefix} dream {run.status}: {reason}",
        )
    return SlashCommandResult(
        status="error",
        message=(
            f"run={run_prefix} dream failed: "
            f"{run.error or run.gate_detail or 'unknown'}"
        ),
    )


__all__ = [
    "SlashCommandResult",
    "cmd_dream",
    "cmd_forget",
    "cmd_memory",
]
