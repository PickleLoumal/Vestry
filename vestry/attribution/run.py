"""Per-run evidence ingestion ledger."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager

from vestry.attribution.contracts import (
    AttributionRunSnapshot,
    DecimalExpressionFormulaRecord,
    EvidenceAuthorityClass,
    EvidenceDraft,
    EvidenceHandle,
    EvidenceIdentity,
    EvidenceItem,
    EvidenceSpan,
    FormulaRecord,
    SourceRecord,
    StructuredEvidenceSpan,
    TextEvidenceSpan,
)
from vestry.attribution.identity import (
    derived_source_content_hash,
    evidence_content_fingerprint,
    formula_record_id,
    source_record_id,
)
from vestry.canonical_json import canonical_json_hash


class EvidenceIdentityConflict(ValueError):
    """Raised when a retry reuses an identity for a different assertion."""


class DerivationResolutionError(ValueError):
    """Raised when a claimed calculation recipe cannot be bound uniquely."""


class AttributionRun:
    """Owns canonical evidence identity and run-local synthesis aliases."""

    def __init__(self, *, run_id: str, session_id: str) -> None:
        if not run_id.strip() or not session_id.strip():
            raise ValueError("run_id and session_id must not be blank")
        self._run_id = run_id
        self._session_id = session_id
        self._by_id: dict[str, EvidenceItem] = {}
        self._handle_by_id: dict[str, EvidenceHandle] = {}
        self._evidence_id_by_alias: dict[str, str] = {}
        self._evidence_ids_by_call_locator: dict[tuple[str, str], list[str]] = {}
        self._ordered_ids: list[str] = []
        self._sources_by_id: dict[str, SourceRecord] = {}
        self._spans_by_id: dict[str, EvidenceSpan] = {}
        self._formulas_by_id: dict[str, FormulaRecord] = {}
        self._formula_id_by_output: dict[str, str] = {}
        self._transaction_depth = 0
        self._snapshot: AttributionRunSnapshot | None = None
        self._frontier_hash: str | None = None
        self._reference_by_id: dict[str, str] = {}

    @classmethod
    def open(cls, *, run_id: str, session_id: str) -> AttributionRun:
        return cls(run_id=run_id, session_id=session_id)

    @classmethod
    def from_snapshot(cls, snapshot: AttributionRunSnapshot) -> AttributionRun:
        run = cls(run_id=snapshot.run_id, session_id=snapshot.session_id)
        run.import_snapshot(
            snapshot,
            evidence_ids=tuple(item.evidence_id for item in snapshot.evidence),
        )
        return run

    @property
    def run_id(self) -> str:
        return self._run_id

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def evidence_count(self) -> int:
        """Return the append-only evidence frontier size in constant time."""

        return len(self._ordered_ids)

    def display_for_alias(self, alias: str) -> str | None:
        """Resolve a run-local synthesis alias to its evidence display value."""
        item = self.evidence_for_alias(alias)
        return item.display_value if item is not None else None

    def evidence_for_alias(self, alias: str) -> EvidenceItem | None:
        """Resolve a run-local alias to its canonical evidence item."""
        evidence_id = self._evidence_id_by_alias.get(alias)
        return self._by_id.get(evidence_id) if evidence_id is not None else None

    def evidence_for_id(self, evidence_id: str) -> EvidenceItem:
        return self._by_id[evidence_id]

    def reference_for_evidence_id(self, evidence_id: str) -> str | None:
        return self._reference_by_id.get(evidence_id)

    def _invalidate_snapshot(self) -> None:
        self._snapshot = None
        self._frontier_hash = None

    def frontier_hash(self) -> str:
        if self._frontier_hash is None:
            payload = json.dumps(
                self.freeze().model_dump(mode="json", exclude_none=True),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            self._frontier_hash = hashlib.sha256(payload).hexdigest()
        return self._frontier_hash

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Rollback all run-local attribution state if an atomic operation fails."""

        is_outermost = self._transaction_depth == 0
        # The owner only appends immutable identities. A rollback needs the
        # append frontier, not a copy of every previous evidence record.
        stores = (
            self._by_id,
            self._handle_by_id,
            self._evidence_id_by_alias,
            self._sources_by_id,
            self._spans_by_id,
            self._formulas_by_id,
            self._formula_id_by_output,
            self._reference_by_id,
        )
        previous_state = (
            (
                tuple(len(store) for store in stores),
                len(self._ordered_ids),
                self._snapshot,
                self._frontier_hash,
            )
            if is_outermost
            else None
        )
        self._transaction_depth += 1
        try:
            yield
        except Exception:
            if previous_state is not None:
                lengths, frontier, snapshot, frontier_hash = previous_state
                removed = set(self._ordered_ids[frontier:])
                for evidence_id in removed:
                    item = self._by_id[evidence_id]
                    key = (item.origin_call_id, item.locator)
                    ids = self._evidence_ids_by_call_locator.get(key)
                    if ids is not None:
                        ids[:] = [item_id for item_id in ids if item_id not in removed]
                        if not ids:
                            del self._evidence_ids_by_call_locator[key]
                del self._ordered_ids[frontier:]
                for store, length in zip(stores, lengths, strict=True):
                    while len(store) > length:
                        store.popitem()
                self._snapshot, self._frontier_hash = snapshot, frontier_hash
            raise
        finally:
            self._transaction_depth -= 1

    def ingest_tool_result(
        self,
        *,
        call_id: str,
        tool_name: str,
        drafts: list[EvidenceDraft] | tuple[EvidenceDraft, ...],
    ) -> tuple[EvidenceHandle, ...]:
        with self.transaction():
            return self._ingest_tool_result(
                call_id=call_id,
                tool_name=tool_name,
                drafts=drafts,
            )

    def _ingest_tool_result(
        self,
        *,
        call_id: str,
        tool_name: str,
        drafts: list[EvidenceDraft] | tuple[EvidenceDraft, ...],
    ) -> tuple[EvidenceHandle, ...]:
        handles: list[EvidenceHandle] = []
        output_ids: list[str] = []
        for ordinal, draft in enumerate(drafts):
            if (draft.kind == "calculation") != (draft.derivation is not None):
                raise ValueError(
                    "Calculation evidence and formulas require one-to-one closure"
                )
            identity = EvidenceIdentity.from_parts(
                run_id=self._run_id,
                call_id=call_id,
                ordinal=ordinal,
            )
            existing = self._by_id.get(identity.evidence_id)
            source_authority = draft.source_authority or _default_source_authority(
                tool_name=tool_name,
                draft=draft,
            )
            evidence_fields = {
                "evidence_id": identity.evidence_id,
                "origin_run_id": self._run_id,
                "origin_call_id": call_id,
                "tool_name": tool_name,
                "source": draft.source,
                "kind": draft.kind,
                "label": draft.label,
                "display_value": draft.display_value,
                "quantity": draft.quantity,
                "literal": draft.literal,
                "source_revision": draft.source_revision,
                "locator": draft.locator,
                "captured_at": draft.captured_at,
                "confidence": draft.confidence,
                "source_authority": source_authority,
                "presentations": draft.presentations,
                "source_span_ids": (f"{identity.evidence_id}:source-span:1",),
                # The execution proves a source, not a different execution for
                # every output value. Keep the complete receipt on SourceRecord;
                # each value reaches it through its authenticated source span.
                "metadata": {
                    key: value
                    for key, value in draft.metadata.items()
                    if not (
                        key == "execution_receipt"
                        and draft.source == "calc"
                        and draft.metadata.get("provenance_kind") == "execution_receipt"
                        # An already-persisted value keeps its original hash
                        # and receipt owner when the same call is replayed.
                        and not (
                            existing is not None
                            and "execution_receipt" in existing.metadata
                        )
                    )
                },
            }
            candidate = EvidenceItem(
                **evidence_fields,
                fingerprint=evidence_content_fingerprint(evidence_fields),
            )
            output_ids.append(candidate.evidence_id)
            if existing is not None and existing != candidate:
                raise EvidenceIdentityConflict(
                    f"Evidence identity {candidate.evidence_id} changed across retries"
                )
            if (
                existing is not None
                and draft.source == "calc"
                and draft.metadata.get("provenance_kind") == "execution_receipt"
                and "execution_receipt" not in existing.metadata
                and self._sources_by_id[
                    self._spans_by_id[existing.source_span_ids[0]].source_id
                ].metadata.get("execution_receipt")
                != draft.metadata.get("execution_receipt")
            ):
                raise EvidenceIdentityConflict(
                    f"Execution source {candidate.evidence_id} changed across retries"
                )
            if existing is None:
                self._materialize_candidate(
                    candidate=candidate,
                    draft=draft,
                    tool_name=tool_name,
                )
            handles.append(self._handle_by_id[candidate.evidence_id])

        # Resolve only after every item from this result is materialized so
        # derivations may point at inputs that appear later in the payload.
        for output_id, draft in zip(output_ids, drafts, strict=True):
            self._bind_derivation(output_id=output_id, draft=draft)
        return tuple(handles)

    def _materialize_candidate(
        self,
        *,
        candidate: EvidenceItem,
        draft: EvidenceDraft,
        tool_name: str,
    ) -> None:
        supplied_content_hash = draft.metadata.get("source_content_hash")
        content_hash = (
            supplied_content_hash
            if isinstance(supplied_content_hash, str)
            and len(supplied_content_hash) == 64
            and all(
                character in "0123456789abcdef" for character in supplied_content_hash
            )
            else derived_source_content_hash(
                run_id=self._run_id,
                origin_call_id=candidate.origin_call_id,
                source_kind=draft.source,
                source_revision=draft.source_revision,
                tool_name=tool_name,
            )
        )
        source_fields = {
            "source_kind": draft.source,
            "title": (
                str(draft.metadata.get("source_title"))
                if draft.metadata.get("source_title")
                else ("User query" if draft.source == "user" else tool_name)
            ),
            "source_revision": draft.source_revision,
            "captured_at": draft.captured_at,
            "uri": (
                draft.metadata.get("url")
                if isinstance(draft.metadata.get("url"), str)
                else None
            ),
            "content_hash": content_hash,
            "metadata": {
                "tool_name": tool_name,
                "origin_run_id": self._run_id,
                "origin_call_id": candidate.origin_call_id,
                "canonicalization_version": draft.metadata.get(
                    "source_canonicalization_version"
                ),
                **(
                    {"execution_receipt": draft.metadata["execution_receipt"]}
                    if draft.source == "calc"
                    and draft.metadata.get("provenance_kind") == "execution_receipt"
                    and "execution_receipt" in draft.metadata
                    else {}
                ),
            },
        }
        source_id = source_record_id(source=source_fields)
        self._sources_by_id.setdefault(
            source_id,
            SourceRecord(
                source_id=source_id,
                **source_fields,
            ),
        )
        value_payload = (
            draft.quantity.model_dump(mode="json")
            if draft.quantity is not None
            else (
                draft.literal.model_dump(mode="json")
                if draft.literal is not None
                else draft.display_value
            )
        )
        value_hash = canonical_json_hash(value_payload)
        span_id = candidate.source_span_ids[0]
        source_quote = draft.metadata.get("source_quote")
        source_start = draft.metadata.get("source_start_byte")
        source_end = draft.metadata.get("source_end_byte")
        if (
            draft.source == "user"
            and isinstance(source_quote, str)
            and source_quote
            and isinstance(source_start, int)
            and isinstance(source_end, int)
        ):
            self._spans_by_id[span_id] = TextEvidenceSpan(
                span_id=span_id,
                source_id=source_id,
                source_revision=draft.source_revision,
                start_byte=source_start,
                end_byte=source_end,
                quote=source_quote,
                quote_hash=hashlib.sha256(source_quote.encode("utf-8")).hexdigest(),
            )
        else:
            self._spans_by_id[span_id] = StructuredEvidenceSpan(
                span_id=span_id,
                source_id=source_id,
                source_revision=draft.source_revision,
                locator=draft.locator,
                record_key=(
                    str(
                        draft.metadata.get("source_record_key")
                        or draft.metadata.get("transaction_id")
                    )
                    if (
                        draft.metadata.get("source_record_key")
                        or draft.metadata.get("transaction_id")
                    )
                    else None
                ),
                value_hash=value_hash,
            )
        self._by_id[candidate.evidence_id] = candidate
        self._ordered_ids.append(candidate.evidence_id)
        self._reference_by_id[candidate.evidence_id] = f"v{len(self._ordered_ids)}"
        self._invalidate_snapshot()
        handle = EvidenceHandle.create(
            evidence_id=candidate.evidence_id,
            display_value=candidate.display_value,
        )
        self._ensure_alias_available(handle)
        self._handle_by_id[candidate.evidence_id] = handle
        self._evidence_id_by_alias[handle.alias] = candidate.evidence_id
        locator_key = (candidate.origin_call_id, candidate.locator)
        self._evidence_ids_by_call_locator.setdefault(locator_key, []).append(
            candidate.evidence_id
        )

    def _bind_derivation(self, *, output_id: str, draft: EvidenceDraft) -> None:
        derivation = draft.derivation
        if derivation is None:
            return
        input_ids: list[str] = []
        for reference in derivation.inputs:
            if reference.alias is not None:
                evidence_id = self._evidence_id_by_alias.get(reference.alias)
                matches = (
                    [evidence_id]
                    if evidence_id is not None and evidence_id != output_id
                    else []
                )
                description = f"alias {reference.alias!r}"
            else:
                output_call_id = self._by_id[output_id].origin_call_id
                matches = [
                    evidence_id
                    for evidence_id in self._evidence_ids_by_call_locator.get(
                        (output_call_id, reference.locator or ""),
                        (),
                    )
                    if evidence_id != output_id
                ]
                description = (
                    f"call-local locator {reference.locator!r} in {output_call_id!r}"
                )
            if len(matches) != 1:
                raise DerivationResolutionError(
                    f"Derivation input {description} resolved to {len(matches)} "
                    "evidence items; exactly one is required"
                )
            input_ids.append(matches[0])
        formula: FormulaRecord = DecimalExpressionFormulaRecord(
            formula_id="pending",
            output_evidence_id=output_id,
            input_evidence_ids=tuple(input_ids),
            expression=derivation.expression,
            precision=derivation.precision,
            rounding_mode=derivation.rounding_mode,
        )
        formula = formula.model_copy(update={"formula_id": formula_record_id(formula)})
        existing_id = self._formula_id_by_output.get(output_id)
        if existing_id is not None and existing_id != formula.formula_id:
            raise EvidenceIdentityConflict(
                f"Calculation evidence {output_id} changed formula across retries"
            )
        existing = self._formulas_by_id.get(formula.formula_id)
        if existing is not None and existing != formula:
            raise EvidenceIdentityConflict(
                f"Formula identity {formula.formula_id} changed across retries"
            )
        if existing is None:
            # The previous frontier is closed. Only a path from this formula's
            # inputs back to its output can introduce a new cycle.
            pending = list(input_ids)
            visited: set[str] = set()
            while pending:
                evidence_id = pending.pop()
                if evidence_id == output_id:
                    raise ValueError("formula dependency graph contains a cycle")
                if evidence_id in visited:
                    continue
                visited.add(evidence_id)
                input_formula = self._formula_id_by_output.get(evidence_id)
                if input_formula is not None:
                    pending.extend(
                        self._formulas_by_id[input_formula].input_evidence_ids
                    )
            self._formulas_by_id[formula.formula_id] = formula
            self._formula_id_by_output[output_id] = formula.formula_id
            self._invalidate_snapshot()

    def import_snapshot(
        self,
        snapshot: AttributionRunSnapshot,
        *,
        evidence_ids: tuple[str, ...],
    ) -> tuple[EvidenceHandle, ...]:
        """Attach selected prior-session evidence without changing its identity.

        Imported evidence receives a run-local synthesis alias, while its
        globally unambiguous ``evidence_id`` and original source revision stay
        unchanged. This is the only supported cross-turn citation mechanism.
        """

        with self.transaction():
            return self._import_snapshot(snapshot, evidence_ids=evidence_ids)

    def _import_snapshot(
        self,
        snapshot: AttributionRunSnapshot,
        *,
        evidence_ids: tuple[str, ...],
    ) -> tuple[EvidenceHandle, ...]:
        if snapshot.session_id != self._session_id:
            raise ValueError("Cross-session evidence import is forbidden")
        evidence_index = {item.evidence_id: item for item in snapshot.evidence}
        span_index = {span.span_id: span for span in snapshot.evidence_spans}
        source_index = {source.source_id: source for source in snapshot.sources}
        formula_by_output = {
            formula.output_evidence_id: formula for formula in snapshot.formulas
        }
        requested_ids = tuple(dict.fromkeys(evidence_ids))
        import_ids = list(requested_ids)
        import_id_set = set(import_ids)
        index = 0
        while index < len(import_ids):
            formula = formula_by_output.get(import_ids[index])
            if formula is not None:
                for input_id in formula.input_evidence_ids:
                    if input_id not in import_id_set:
                        import_ids.append(input_id)
                        import_id_set.add(input_id)
            index += 1

        for evidence_id in import_ids:
            item = evidence_index.get(evidence_id)
            if item is None:
                raise ValueError(f"Unknown imported evidence id {evidence_id}")
            existing = self._by_id.get(evidence_id)
            if existing is not None and existing != item:
                raise EvidenceIdentityConflict(
                    f"Imported evidence identity {evidence_id} has conflicting content"
                )
            if existing is None:
                for span_id in item.source_span_ids:
                    span = span_index.get(span_id)
                    if span is None:
                        raise ValueError(
                            f"Imported evidence {evidence_id} lacks source span "
                            f"{span_id}"
                        )
                    source = source_index.get(span.source_id)
                    if source is None:
                        raise ValueError(
                            f"Imported source span {span_id} lacks source "
                            f"{span.source_id}"
                        )
                    existing_source = self._sources_by_id.get(source.source_id)
                    if existing_source is not None and existing_source != source:
                        raise EvidenceIdentityConflict(
                            f"Imported source {source.source_id} has "
                            "conflicting content"
                        )
                    existing_span = self._spans_by_id.get(span.span_id)
                    if existing_span is not None and existing_span != span:
                        raise EvidenceIdentityConflict(
                            f"Imported source span {span.span_id} has "
                            "conflicting content"
                        )
                    self._sources_by_id[source.source_id] = source
                    self._spans_by_id[span.span_id] = span
                self._by_id[evidence_id] = item
                self._ordered_ids.append(evidence_id)
                self._reference_by_id[evidence_id] = f"v{len(self._ordered_ids)}"
                self._invalidate_snapshot()
                handle = EvidenceHandle.create(
                    evidence_id=evidence_id,
                    display_value=item.display_value,
                )
                self._ensure_alias_available(handle)
                self._handle_by_id[evidence_id] = handle
                self._evidence_id_by_alias[handle.alias] = evidence_id
                locator_key = (item.origin_call_id, item.locator)
                self._evidence_ids_by_call_locator.setdefault(locator_key, []).append(
                    evidence_id
                )

        for output_id in import_ids:
            formula = formula_by_output.get(output_id)
            if formula is None:
                continue
            if any(
                input_id not in self._by_id for input_id in formula.input_evidence_ids
            ):
                raise ValueError(
                    f"Imported formula {formula.formula_id} lacks an input dependency"
                )
            existing_id = self._formula_id_by_output.get(output_id)
            if existing_id is not None and existing_id != formula.formula_id:
                raise EvidenceIdentityConflict(
                    f"Imported calculation {output_id} has conflicting formulas"
                )
            existing = self._formulas_by_id.get(formula.formula_id)
            if existing is not None and existing != formula:
                raise EvidenceIdentityConflict(
                    f"Imported formula {formula.formula_id} has conflicting content"
                )
            if existing is None:
                self._formulas_by_id[formula.formula_id] = formula
                self._formula_id_by_output[output_id] = formula.formula_id
                self._invalidate_snapshot()

        return tuple(self._handle_by_id[evidence_id] for evidence_id in requested_ids)

    def _ensure_alias_available(self, candidate: EvidenceHandle) -> None:
        evidence_id = self._evidence_id_by_alias.get(candidate.alias)
        if evidence_id is not None and evidence_id != candidate.evidence_id:
            raise EvidenceIdentityConflict(
                f"Evidence alias collision between {evidence_id} "
                f"and {candidate.evidence_id}"
            )

    def freeze(self, *, validate: bool = False) -> AttributionRunSnapshot:
        if self._snapshot is not None and not validate:
            return self._snapshot
        self._snapshot = AttributionRunSnapshot(
            run_id=self._run_id,
            session_id=self._session_id,
            sources=tuple(self._sources_by_id.values()),
            evidence=tuple(
                self._by_id[evidence_id] for evidence_id in self._ordered_ids
            ),
            evidence_spans=tuple(self._spans_by_id.values()),
            handles=tuple(
                self._handle_by_id[evidence_id] for evidence_id in self._ordered_ids
            ),
            formulas=tuple(self._formulas_by_id.values()),
        )
        if validate:
            self._frontier_hash = None
        return self._snapshot


def _default_source_authority(
    *,
    tool_name: str,
    draft: EvidenceDraft,
) -> EvidenceAuthorityClass:
    normalized = tool_name.strip().casefold()
    if normalized.startswith("dream_profile") or normalized.startswith("memory:"):
        return "historical_profile"
    if normalized == "user_input":
        return "user_current_turn"
    if draft.kind == "calculation" or normalized == "deterministic_formula_resolver":
        return "current_run_derivation"
    return "current_run_live"


__all__ = [
    "AttributionRun",
    "DerivationResolutionError",
    "EvidenceIdentityConflict",
]
