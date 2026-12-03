"""Per-run evidence ingestion ledger."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from itertools import islice

from vestry.attribution.contracts import (
    AttributionRunSnapshot,
    DateBucketFormulaRecord,
    DecimalExpressionFormulaRecord,
    DistinctValueFormulaRecord,
    DomainFunctionFormulaRecord,
    EvidenceAuthorityClass,
    EvidenceDraft,
    EvidenceHandle,
    EvidenceIdentity,
    EvidenceItem,
    EvidenceReference,
    EvidenceSpan,
    FormulaRecord,
    LiteralExtremumFormulaRecord,
    PeriodEquivalentFormulaRecord,
    SourceRecord,
    StructuredEvidenceSpan,
    TextEvidenceSpan,
    TextSimilarityFormulaRecord,
)
from vestry.attribution.dependencies import EvidenceDependencies
from vestry.attribution.identity import (
    derived_source_content_hash,
    formula_record_id,
    source_record_id,
)
from vestry.attribution.publication import PublishedAttribution, RecordPrefix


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
        self._evidence_by_source_identity: dict[str, str] = {}
        self._ordered_ids: list[str] = []
        self._sources_by_id: dict[str, SourceRecord] = {}
        self._spans_by_id: dict[str, EvidenceSpan] = {}
        self._formulas_by_id: dict[str, FormulaRecord] = {}
        self._formula_id_by_output: dict[str, str] = {}
        self._in_transaction = False
        self._published_records: dict[str, list] = {}

    @classmethod
    def open(cls, *, run_id: str, session_id: str) -> AttributionRun:
        return cls(run_id=run_id, session_id=session_id)

    @classmethod
    def from_snapshot(cls, snapshot: AttributionRunSnapshot) -> AttributionRun:
        """Restore the same run's owned identities without importing it again."""
        run = cls(run_id=snapshot.run_id, session_id=snapshot.session_id)
        run._by_id = {item.evidence_id: item for item in snapshot.evidence}
        handles = {handle.evidence_id: handle for handle in snapshot.handles}
        run._handle_by_id = {key: handles[key] for key in run._by_id}
        run._sources_by_id = {source.source_id: source for source in snapshot.sources}
        run._spans_by_id = {span.span_id: span for span in snapshot.evidence_spans}
        run._formulas_by_id = {
            formula.formula_id: formula for formula in snapshot.formulas
        }
        run._rebuild_indexes()
        return run

    def _index_item(self, item: EvidenceItem) -> None:
        if source_identity := item.metadata.get("source_identity"):
            self._evidence_by_source_identity[source_identity] = item.evidence_id
        self._evidence_ids_by_call_locator.setdefault(
            (item.origin_call_id, item.locator), []
        ).append(item.evidence_id)

    def _rebuild_indexes(self) -> None:
        self._ordered_ids = list(self._by_id)
        self._formula_id_by_output = {
            formula.output_evidence_id: formula.formula_id
            for formula in self._formulas_by_id.values()
        }
        self._evidence_id_by_alias = {
            handle.alias: handle.evidence_id for handle in self._handle_by_id.values()
        }
        self._evidence_by_source_identity.clear()
        self._evidence_ids_by_call_locator.clear()
        for item in self._by_id.values():
            self._index_item(item)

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

    def evidence_since(self, offset: int) -> tuple[EvidenceItem, ...]:
        """Read new records directly from the append-only publication frontier."""
        return tuple(self._by_id[key] for key in self._ordered_ids[offset:])

    def display_for_alias(self, alias: str) -> str | None:
        """Resolve a run-local synthesis alias to its evidence display value."""
        item = self.evidence_for_alias(alias)
        return item.display_value if item is not None else None

    def evidence_for_alias(self, alias: str) -> EvidenceItem | None:
        """Resolve a run-local alias to its canonical evidence item."""
        evidence_id = self._evidence_id_by_alias.get(alias)
        return self._by_id.get(evidence_id) if evidence_id is not None else None

    def evidence_id_for_source(self, source_identity: str) -> str | None:
        """Resolve an immutable producer capture without rematerializing it."""
        return self._evidence_by_source_identity.get(source_identity)

    def evidence_for_id(self, evidence_id: str) -> EvidenceItem:
        return self._by_id[evidence_id]

    def handle_for_id(self, evidence_id: str) -> EvidenceHandle:
        return self._handle_by_id[evidence_id]

    def reference_index(self):
        """A read view of current identities; no full attribution snapshot is made."""
        from vestry.attribution.references import ModelEvidenceReferenceIndex

        return ModelEvidenceReferenceIndex.from_records(
            self._by_id.values(), self._handle_by_id.values()
        )

    @property
    def source_ids(self) -> set[str]:
        return set(self._sources_by_id)

    def source_ids_for_evidence(self, evidence_ids) -> set[str]:
        return {
            self._spans_by_id[span_id].source_id
            for evidence_id in evidence_ids
            for span_id in self._by_id[evidence_id].source_span_ids
        }

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Rollback all run-local attribution state if an atomic operation fails."""

        if self._in_transaction:
            yield
            return
        # Each immutable record is appended in ordinal order.
        # Save only the cursors. Rebuild indexes only when rolling back.
        tables = (
            self._by_id,
            self._handle_by_id,
            self._sources_by_id,
            self._spans_by_id,
            self._formulas_by_id,
        )
        counts = tuple(map(len, tables))
        self._in_transaction = True
        try:
            yield
        except BaseException:
            for table, count in zip(tables, counts, strict=True):
                while len(table) > count:
                    table.popitem()
            self._rebuild_indexes()
            raise
        finally:
            self._in_transaction = False

    def ingest_tool_result(
        self,
        *,
        call_id: str,
        tool_name: str,
        drafts: list[EvidenceDraft | EvidenceReference]
        | tuple[EvidenceDraft | EvidenceReference, ...],
    ) -> tuple[EvidenceHandle, ...]:
        with self.transaction():
            return self._ingest_tool_result(
                call_id=call_id,
                tool_name=tool_name,
                drafts=drafts,
            )

    def _reuse_captured_sources(self, drafts, *, call_id):
        """Reuse immutable source coordinates, keeping original proof ownership."""
        bindings = {}
        selected = []
        source_ids = self._evidence_by_source_identity
        for ordinal, draft in enumerate(drafts):
            evidence_id = (
                source_ids.get(draft.metadata.get("source_identity"))
                if isinstance(draft, EvidenceDraft)
                else draft.evidence_id
            )
            if evidence_id is not None:
                original = self._by_id.get(evidence_id)
                if original is None or (
                    original.origin_call_id != call_id
                    or original.locator != draft.locator
                ):
                    bindings[draft.locator] = evidence_id
                selected.append(
                    EvidenceReference(locator=draft.locator, evidence_id=evidence_id)
                )
            else:
                selected.append(draft)
                if source_identity := draft.metadata.get("source_identity"):
                    # A coding execution can return several queries together.
                    # Reserve the first occurrence's normal identity so later
                    # bundles refer to it before materialization begins.
                    evidence_id = EvidenceIdentity.from_parts(
                        run_id=self._run_id, call_id=call_id, ordinal=ordinal
                    ).evidence_id
                    source_ids[source_identity] = evidence_id
        if not bindings:
            return selected
        for index, draft in enumerate(selected):
            if isinstance(draft, EvidenceReference):
                continue
            updates = {}
            if manifest := draft.metadata.get("vql_result"):
                updates["metadata"] = {
                    **draft.metadata,
                    "vql_result": {
                        **manifest,
                        "evidence_bindings": {
                            **manifest.get("evidence_bindings", {}),
                            **{
                                path: bindings[path]
                                for row in manifest["rows"]
                                for path in row["cells"].values()
                                if path in bindings
                            },
                        },
                    },
                }
            if draft.derivation:
                updates["derivation"] = draft.derivation.model_copy(
                    update={
                        "inputs": tuple(
                            operand.model_copy(
                                update={
                                    "locator": None,
                                    "evidence_id": bindings[operand.locator],
                                }
                            )
                            if operand.locator in bindings
                            else operand
                            for operand in draft.derivation.inputs
                        )
                    }
                )
            if updates:
                selected[index] = draft.model_copy(update=updates)
        return selected

    def _ingest_tool_result(
        self,
        *,
        call_id: str,
        tool_name: str,
        drafts: list[EvidenceDraft | EvidenceReference]
        | tuple[EvidenceDraft | EvidenceReference, ...],
    ) -> tuple[EvidenceHandle, ...]:
        drafts = self._reuse_captured_sources(drafts, call_id=call_id)
        handles: list[EvidenceHandle] = []
        output_ids: list[str] = []
        previous_source: tuple[dict, str] | None = None
        for ordinal, draft in enumerate(drafts):
            if isinstance(draft, EvidenceReference):
                handles.append(self._handle_by_id[draft.evidence_id])
                output_ids.append(draft.evidence_id)
                continue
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
                "structured": draft.structured,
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
                    if key
                    not in {
                        "source_content_hash",
                        "source_canonicalization_version",
                    }
                    and not (
                        key == "execution_receipt"
                        and draft.source == "calc"
                        and draft.metadata.get("provenance_kind") == "execution_receipt"
                        # A persisted value keeps its original receipt owner
                        # when the same call is replayed.
                        and not (
                            existing is not None
                            and "execution_receipt" in existing.metadata
                        )
                    )
                },
            }
            if (
                existing is not None
                and len(existing.presentations) == len(draft.presentations)
                and all(
                    previous.model_copy(update={"transform_id": current.transform_id})
                    == current
                    for previous, current in zip(
                        existing.presentations, draft.presentations, strict=True
                    )
                )
            ):
                # Old snapshots used content hashes for these item-local IDs.
                # Preserve their IDs on replay after matching every operation.
                evidence_fields["presentations"] = existing.presentations
            candidate = EvidenceItem(**evidence_fields)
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
                previous_source = self._materialize_candidate(
                    candidate=candidate,
                    draft=draft,
                    tool_name=tool_name,
                    previous_source=previous_source,
                )
            handles.append(self._handle_by_id[candidate.evidence_id])

        # Resolve only after every item from this result is materialized so
        # derivations may point at inputs that appear later in the payload.
        for output_id, draft in zip(output_ids, drafts, strict=True):
            if isinstance(draft, EvidenceDraft):
                self._bind_derivation(output_id=output_id, draft=draft)
        return tuple(handles)

    def _materialize_candidate(
        self,
        *,
        candidate: EvidenceItem,
        draft: EvidenceDraft,
        tool_name: str,
        previous_source: tuple[dict, str] | None,
    ) -> tuple[dict, str]:
        supplied_content_hash = draft.metadata.get("source_content_hash")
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
            "content_hash": supplied_content_hash,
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
        if previous_source is not None and previous_source[0] == source_fields:
            source_id = previous_source[1]
        else:
            content = {
                **source_fields,
                "content_hash": supplied_content_hash
                if supplied_content_hash is not None
                else derived_source_content_hash(
                    run_id=self._run_id,
                    origin_call_id=candidate.origin_call_id,
                    source_kind=draft.source,
                    source_revision=draft.source_revision,
                    tool_name=tool_name,
                ),
            }
            source_id = source_record_id(source=content)
            if source_id not in self._sources_by_id:
                self._sources_by_id[source_id] = SourceRecord(
                    source_id=source_id, **content
                )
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
            )
        self._by_id[candidate.evidence_id] = candidate
        self._ordered_ids.append(candidate.evidence_id)
        handle = EvidenceHandle.create(
            ordinal=len(self._ordered_ids),
            evidence_id=candidate.evidence_id,
            display_value=candidate.display_value,
        )
        self._handle_by_id[candidate.evidence_id] = handle
        self._evidence_id_by_alias[handle.alias] = candidate.evidence_id
        self._index_item(candidate)
        return source_fields, source_id

    def _bind_derivation(self, *, output_id: str, draft: EvidenceDraft) -> None:
        derivation = draft.derivation
        if derivation is None:
            return
        input_ids: list[str] = []
        for reference in derivation.inputs:
            if reference.evidence_id is not None:
                evidence_id = reference.evidence_id
                matches = (
                    [evidence_id]
                    if evidence_id in self._by_id and evidence_id != output_id
                    else []
                )
                description = f"evidence_id {evidence_id!r}"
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
        recipe = derivation.model_dump(exclude={"inputs"})
        record = (
            DateBucketFormulaRecord
            if derivation.kind == "date_bucket"
            else TextSimilarityFormulaRecord
            if derivation.kind == "text_similarity"
            else PeriodEquivalentFormulaRecord
            if derivation.kind == "period_equivalent"
            else LiteralExtremumFormulaRecord
            if derivation.kind == "literal_extremum"
            else DistinctValueFormulaRecord
            if derivation.kind == "distinct_value"
            else DomainFunctionFormulaRecord
            if derivation.kind == "domain_function"
            else DecimalExpressionFormulaRecord
        )
        formula: FormulaRecord = record(
            formula_id="pending",
            output_evidence_id=output_id,
            input_evidence_ids=tuple(input_ids),
            **recipe,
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
        self._formulas_by_id[formula.formula_id] = formula
        self._formula_id_by_output[output_id] = formula.formula_id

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
        graph = EvidenceDependencies(snapshot.evidence, snapshot.formulas)
        evidence_index = graph.evidence
        span_index = {span.span_id: span for span in snapshot.evidence_spans}
        source_index = {source.source_id: source for source in snapshot.sources}
        requested_ids = tuple(dict.fromkeys(evidence_ids))
        import_ids = graph.closure(requested_ids)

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
                handle = EvidenceHandle.create(
                    ordinal=len(self._ordered_ids),
                    evidence_id=evidence_id,
                    display_value=item.display_value,
                )
                self._handle_by_id[evidence_id] = handle
                self._evidence_id_by_alias[handle.alias] = evidence_id
                self._index_item(item)

        for output_id in import_ids:
            formula = graph.formulas.get(output_id)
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
            self._formulas_by_id[formula.formula_id] = formula
            self._formula_id_by_output[output_id] = formula.formula_id

        return tuple(self._handle_by_id[evidence_id] for evidence_id in requested_ids)

    def publish_records(self) -> PublishedAttribution:
        """Publish a stable prefix, copying only newly committed ordinals."""

        if self._in_transaction:
            raise RuntimeError(
                "Evidence can only be published after its transaction commits"
            )

        def publish(kind, records):
            published = self._published_records.setdefault(kind, [])
            count = len(records) - len(published)
            if count:
                published.extend(
                    reversed(list(islice(reversed(records.values()), count)))
                )
            return RecordPrefix(published, range(len(published)))

        return PublishedAttribution(
            self._run_id,
            self._session_id,
            sources=publish("sources", self._sources_by_id),
            evidence=publish("evidence", self._by_id),
            evidence_spans=publish("evidence_spans", self._spans_by_id),
            handles=publish("handles", self._handle_by_id),
            formulas=publish("formulas", self._formulas_by_id),
        )

    def freeze(self) -> AttributionRunSnapshot:
        return AttributionRunSnapshot.from_records(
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
