"""Jev decision runtime and proposal-only CSV confirmation boundary."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.imports.review_actions import CsvReviewAction, ReviewRequiredInput
from vestry.imports.review_capabilities import ReviewToolFamily
from vestry.infrastructure.clients.typesafe import TypeSafeClient

CSV_RESOLUTION_AGENT_PROMPT_VERSION = "csv-resolution-jev-2026-09-24-v2"
CSV_RESOLUTION_AGENT_TOOL_CONTRACT_VERSION = "csv-review-proposal-tools-v3"
_MAX_EVIDENCE_CHARS = 240
_ATOMIC_TOOL_FAMILIES = frozenset(
    {
        ReviewToolFamily.TRANSFER_GROUP,
        ReviewToolFamily.MAPPING_RESOLUTION,
        ReviewToolFamily.ENTITY_CONFIRMATION,
        ReviewToolFamily.NEEDS_USER_OUTCOME,
    }
)


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CsvResolutionActionOutcome(_StrictModel):
    """One validator-accepted proposal action; applying it remains user-gated."""

    kind: Literal["action"] = "action"
    outcome_id: Annotated[str, Field(min_length=1)]
    row_aliases: Annotated[tuple[str, ...], Field(min_length=1)]
    action: CsvReviewAction
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    evidence: Annotated[str, Field(min_length=1, max_length=_MAX_EVIDENCE_CHARS)]

    @model_validator(mode="after")
    def _rows_are_unique(self) -> CsvResolutionActionOutcome:
        if len(self.row_aliases) != len(set(self.row_aliases)):
            raise ValueError("Action outcome rows must be unique")
        return self


class CsvResolutionNeedsUserOutcome(_StrictModel):
    """Terminal clarification result; deliberately not a writable action."""

    kind: Literal["needs_user"] = "needs_user"
    outcome_id: Annotated[str, Field(min_length=1)]
    row_aliases: Annotated[tuple[str, ...], Field(min_length=1)]
    required_input: ReviewRequiredInput
    evidence: Annotated[str, Field(min_length=1, max_length=_MAX_EVIDENCE_CHARS)]

    @model_validator(mode="after")
    def _rows_are_unique(self) -> CsvResolutionNeedsUserOutcome:
        if len(self.row_aliases) != len(set(self.row_aliases)):
            raise ValueError("Needs-user outcome rows must be unique")
        return self


type CsvResolutionAcceptedOutcome = Annotated[
    CsvResolutionActionOutcome | CsvResolutionNeedsUserOutcome,
    Field(discriminator="kind"),
]


class CsvResolutionValidationError(_StrictModel):
    row_aliases: tuple[str, ...] = ()
    code: Annotated[str, Field(min_length=1)]
    message: str | None = None


class CsvResolutionValidationResult(_StrictModel):
    """The sole callback result accepted by the review coordinator."""

    accepted_outcomes: tuple[CsvResolutionAcceptedOutcome, ...] = ()
    completed_aliases: tuple[str, ...] = ()
    errors: tuple[CsvResolutionValidationError, ...] = ()

    @model_validator(mode="after")
    def _completed_rows_are_unique(self) -> CsvResolutionValidationResult:
        if len(self.completed_aliases) != len(set(self.completed_aliases)):
            raise ValueError("Completed row aliases must be unique")
        return self


class CsvResolutionToolResult(_StrictModel):
    contract_version: Literal[CSV_RESOLUTION_AGENT_TOOL_CONTRACT_VERSION] = (
        CSV_RESOLUTION_AGENT_TOOL_CONTRACT_VERSION
    )
    ok: bool
    accepted_outcome_ids: tuple[str, ...]
    completed_rows: tuple[str, ...]
    errors: tuple[CsvResolutionValidationError, ...]


@dataclass(frozen=True, slots=True)
class CsvResolutionTerminal:
    """One durable terminal projection for one row or one atomic row group."""

    row_aliases: tuple[str, ...]
    outcomes: tuple[CsvResolutionAcceptedOutcome, ...]


@dataclass(frozen=True, slots=True)
class CsvResolutionAgentResult:
    outcomes: tuple[CsvResolutionAcceptedOutcome, ...]
    terminals: tuple[CsvResolutionTerminal, ...]
    trajectory: tuple[dict[str, Any], ...]
    needs_user_reasons: Mapping[str, str]
    incomplete_aliases: tuple[str, ...]
    token_usage: Mapping[str, int]


ProposalValidator = Callable[
    [ReviewToolFamily, tuple[dict[str, Any], ...]],
    CsvResolutionValidationResult,
]
ResolutionSink = Callable[[CsvResolutionTerminal], Awaitable[None]]


Submission = Callable[
    [ReviewToolFamily, tuple[dict[str, Any], ...]], Awaitable[dict[str, Any]]
]


class CsvResolutionRuntime(Protocol):
    provider: str
    model: str
    mode: str

    async def resolve(
        self,
        *,
        rows: Mapping[str, Mapping[str, Any]],
        catalogs: Mapping[str, Sequence[Mapping[str, Any]]],
        transfer_groups: Mapping[str, Sequence[Mapping[str, Any]]],
        submit: Submission,
        metadata: Mapping[str, str],
    ) -> tuple[dict[str, int], list[dict[str, Any]]]: ...


class ConfiguredCsvResolutionRuntime:
    """Native TypeSafe binding pinned when the review run is created."""

    def __init__(
        self,
        *,
        provider: str,
        model: str,
        mode: str,
        client: TypeSafeClient | None = None,
    ) -> None:
        if provider != "typesafe" or mode != "jev_choice" or model != "jev-1.13.0":
            raise ValueError(
                "CSV Intelligence Resolve requires TypeSafe Jev. Start a new "
                "review run."
            )
        self.provider, self.model, self.mode = provider, model, mode
        self._client = client or TypeSafeClient(timeout=30.0)

    async def close(self) -> None:
        await self._client.aclose()

    async def resolve(
        self, **kwargs: Any
    ) -> tuple[dict[str, int], list[dict[str, Any]]]:
        from vestry.imports.review_resolution_jev import resolve_with_jev

        return await resolve_with_jev(client=self._client, model=self.model, **kwargs)


class CsvResolutionCoordinator:
    """Validate code-composed decisions and publish each terminal exactly once."""

    def __init__(
        self,
        *,
        runtime: CsvResolutionRuntime,
        row_requests: Mapping[str, Mapping[str, Any]],
        catalogs: Mapping[str, Sequence[Mapping[str, Any]]],
        transfer_groups: Mapping[str, Sequence[Mapping[str, Any]]],
        tool_families: Sequence[ReviewToolFamily | str],
        validate_proposals: ProposalValidator,
        on_terminal: ResolutionSink | None = None,
    ) -> None:
        self._runtime = runtime
        self._rows = {
            str(alias): dict(request) for alias, request in row_requests.items()
        }
        self._catalogs = {
            str(name): tuple(dict(item) for item in values)
            for name, values in catalogs.items()
        }
        self._transfer_groups = {
            str(group): tuple(dict(item) for item in values)
            for group, values in transfer_groups.items()
        }
        self._tool_families = frozenset(
            family if isinstance(family, ReviewToolFamily) else ReviewToolFamily(family)
            for family in tool_families
        )
        if not self._tool_families:
            raise ValueError("At least one routed CSV review tool family is required")
        self._validate_proposals = validate_proposals
        self._on_terminal = on_terminal
        self._outcomes_by_id: dict[str, CsvResolutionAcceptedOutcome] = {}
        self._outcome_ids_by_alias: dict[str, list[str]] = {
            alias: [] for alias in self._rows
        }
        self._terminal_aliases: set[str] = set()
        self._terminals: list[CsvResolutionTerminal] = []
        self._trajectory: list[dict[str, Any]] = []
        self._started = False

    async def resolve(
        self,
        *,
        aliases: Sequence[str],
        metadata: Mapping[str, str] | None = None,
    ) -> CsvResolutionAgentResult:
        if self._started:
            raise RuntimeError("CsvResolutionCoordinator is single-use")
        self._started = True
        pending = tuple(dict.fromkeys(aliases))
        unknown = set(pending) - self._rows.keys()
        if unknown:
            raise ValueError(
                "Unknown selected row aliases: " + ", ".join(sorted(unknown))
            )
        usage: dict[str, int] = {}
        if pending:
            usage, trajectory = await self._runtime.resolve(
                rows={alias: self._rows[alias] for alias in pending},
                catalogs=self._catalogs,
                transfer_groups=self._transfer_groups,
                submit=self._submit,
                metadata=metadata or {},
            )
            self._trajectory.extend(trajectory)
        outcomes = tuple(self._outcomes_by_id.values())
        return CsvResolutionAgentResult(
            outcomes=outcomes,
            terminals=tuple(self._terminals),
            trajectory=tuple(self._trajectory),
            needs_user_reasons={
                alias: outcome.required_input.reason_code
                for outcome in outcomes
                if isinstance(outcome, CsvResolutionNeedsUserOutcome)
                for alias in outcome.row_aliases
            },
            incomplete_aliases=tuple(
                alias for alias in pending if alias not in self._terminal_aliases
            ),
            token_usage=usage,
        )

    async def _submit(
        self,
        family: ReviewToolFamily,
        proposals: tuple[dict[str, Any], ...],
    ) -> dict[str, Any]:
        if family not in self._tool_families:
            raise ValueError(
                f"Review family {family.value} is not authorized for this selection"
            )
        result = self._validate_proposals(family, proposals)
        if not isinstance(result, CsvResolutionValidationResult):
            raise TypeError(
                "CSV review validator must return CsvResolutionValidationResult"
            )
        if (
            family == ReviewToolFamily.TRANSFER_GROUP
            and result.accepted_outcomes
            and set(result.completed_aliases) != {p["row"] for p in proposals}
        ):
            raise ValueError(
                "A transfer-group validator must complete every member atomically"
            )
        return await self._commit_validation(family, result)

    async def _commit_validation(
        self,
        family: ReviewToolFamily,
        result: CsvResolutionValidationResult,
    ) -> dict[str, Any]:
        known_aliases = set(self._rows)
        for error in result.errors:
            unknown = set(error.row_aliases) - known_aliases
            if unknown:
                raise ValueError(
                    "Validator error references unknown rows: "
                    + ", ".join(sorted(unknown))
                )
        for outcome in result.accepted_outcomes:
            unknown = set(outcome.row_aliases) - known_aliases
            if unknown:
                raise ValueError(
                    "Validator outcome references unknown rows: "
                    + ", ".join(sorted(unknown))
                )
            existing = self._outcomes_by_id.get(outcome.outcome_id)
            if existing is not None:
                if existing != outcome:
                    raise ValueError(
                        f"Outcome id {outcome.outcome_id!r} changed across retries"
                    )
                continue
            already_terminal = set(outcome.row_aliases) & self._terminal_aliases
            if already_terminal:
                raise ValueError(
                    "A completed row cannot accept a new outcome: "
                    + ", ".join(sorted(already_terminal))
                )
            self._outcomes_by_id[outcome.outcome_id] = outcome
            for alias in outcome.row_aliases:
                self._outcome_ids_by_alias[alias].append(outcome.outcome_id)

        completed = tuple(dict.fromkeys(result.completed_aliases))
        unknown_completed = set(completed) - known_aliases
        if unknown_completed:
            raise ValueError(
                "Validator completed unknown rows: "
                + ", ".join(sorted(unknown_completed))
            )
        completion_groups = (
            (completed,)
            if completed and family in _ATOMIC_TOOL_FAMILIES
            else tuple((alias,) for alias in completed)
        )
        committed_aliases: list[str] = []
        for group in completion_groups:
            terminal_members = set(group) & self._terminal_aliases
            if terminal_members:
                if terminal_members == set(group):
                    continue
                raise ValueError("A terminal completion overlaps a prior atomic group")
            missing_outcomes = tuple(
                alias for alias in group if not self._outcome_ids_by_alias[alias]
            )
            if missing_outcomes:
                raise ValueError(
                    "A row cannot complete without an accepted outcome: "
                    + ", ".join(missing_outcomes)
                )
            outcome_ids = tuple(
                dict.fromkeys(
                    outcome_id
                    for alias in group
                    for outcome_id in self._outcome_ids_by_alias[alias]
                )
            )
            terminal = CsvResolutionTerminal(
                row_aliases=group,
                outcomes=tuple(self._outcomes_by_id[value] for value in outcome_ids),
            )
            if self._on_terminal is not None:
                await self._on_terminal(terminal)
            self._terminal_aliases.update(group)
            self._terminals.append(terminal)
            committed_aliases.extend(group)
            self._trajectory.append(
                {
                    "kind": "resolution_terminal",
                    "tool_family": family.value,
                    "rows": list(group),
                    "outcome_ids": list(outcome_ids),
                    "prompt_version": CSV_RESOLUTION_AGENT_PROMPT_VERSION,
                }
            )

        for error in result.errors:
            self._trajectory.append(
                {
                    "kind": "proposal_validation",
                    "tool_family": family.value,
                    "rows": list(error.row_aliases),
                    "valid": False,
                    "error_code": error.code,
                }
            )
        tool_result = CsvResolutionToolResult(
            ok=not result.errors,
            accepted_outcome_ids=tuple(
                outcome.outcome_id for outcome in result.accepted_outcomes
            ),
            completed_rows=tuple(committed_aliases),
            errors=result.errors,
        )
        return tool_result.model_dump(mode="json", exclude_none=True)
