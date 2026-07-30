"""Run-indexed terminal answer authoring with explicit evidence references."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from vestry.attribution.compiler import AnswerAttributor, AttributionContractError
from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.attribution.references import (
    MODEL_EVIDENCE_RECORD_REFERENCE_RE,
    MODEL_EVIDENCE_REFERENCE_RE,
    ModelEvidenceRecord,
    ModelEvidenceRecordIndex,
    ModelEvidenceReferenceIndex,
)
from vestry.attribution.run import AttributionRun
from vestry.attribution.validation import validate_attribution
from vestry.orchestrator.tool_contract import (
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolHandler,
    ToolResultSpec,
)

SUBMIT_ATTRIBUTED_ANSWER_TOOL_NAME = "submit_attributed_answer"

_EVIDENCE_MARKER_PREFIX_RE = re.compile(r"\[(?:value|cite):", re.IGNORECASE)
_CANONICAL_ALIAS_RE = re.compile(r"\be_[a-f0-9]{20}\b")
_ELLIPSIS_RE = re.compile(r"(?:…|\.{3})")
_TEMPLATE_TOKEN_RE = re.compile(r"\{\{(?P<body>[^{}\n]+)\}\}")
_RAW_MODEL_REFERENCE_RE = re.compile(r"\bv[1-9][0-9]*\b")
_RAW_MODEL_RECORD_REFERENCE_RE = re.compile(r"\br[1-9][0-9]*\b")
_CITE_TOKEN_BODY_RE = re.compile(
    r"cite:(?P<refs>v[1-9][0-9]*(?:,v[1-9][0-9]*)*)"
)
_MINIMUM_CLAIM_COVERAGE = Decimal("0.95")
_MAX_ANSWER_MARKDOWN_CHARS = 64_000
_MAX_ANSWER_PLACEHOLDERS = 4_096
_MAX_ANSWER_BLOCKS = 128
_MAX_RECORDS_PER_TABLE = 512

_ATTRIBUTED_ANSWER_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "blocks": {
            "type": "array",
            "minItems": 1,
            "maxItems": _MAX_ANSWER_BLOCKS,
            "description": (
                "The complete final answer as shallow blocks in reader order. "
                "Use kind=markdown for natural delexicalized prose and "
                "kind=record_table to select and place producer records atomically."
            ),
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["markdown", "record_table"],
                    },
                    "template": {
                        "type": "string",
                        "maxLength": _MAX_ANSWER_MARKDOWN_CHARS,
                        "description": (
                            "Natural Markdown prose. Insert {{vN}} at every exact "
                            "producer quantity or typed-field position and "
                            "{{cite:vN,vM}} at a qualitative claim boundary. Never "
                            "copy producer values, canonical aliases, server evidence "
                            "markers, rN refs, or table tokens."
                        ),
                    },
                    "record_refs": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": _MAX_RECORDS_PER_TABLE,
                        "description": (
                            "Current-run producer rN records selected and placed by "
                            "this record_table block. The server expands every "
                            "producer-declared child field with its canonical binding."
                        ),
                        "items": {
                            "type": "string",
                            "pattern": r"^r[1-9][0-9]*$",
                        },
                    },
                },
                "required": ["kind"],
            },
        },
    },
    "required": ["blocks"],
}


async def _unbound_attributed_answer_handler(
    _arguments: dict[str, Any],
) -> dict[str, Any]:
    raise RuntimeError("attributed answer handler is not bound to a run")


def attributed_answer_tool_def() -> ToolDef:
    """Return the provider-facing terminal answer contract."""

    return ToolDef(
        name=SUBMIT_ATTRIBUTED_ANSWER_TOOL_NAME,
        input_schema=_ATTRIBUTED_ANSWER_INPUT_SCHEMA,
        handler=_unbound_attributed_answer_handler,
        description_builder=(
            "After all source and formula calls are complete, submit the entire "
            "final answer exactly once through this tool. This is the publishable "
            "answer, not a plan. Write ordered shallow blocks. In a markdown block, "
            "insert the current-run {{vN}} placeholder at every exact producer "
            "value position instead of copying the value. When tool results expose "
            "producer-owned rN records, select and place them in a record_table "
            "block; never rewrite their child fields individually. At each "
            "qualitative factual "
            "claim boundary insert {{cite:vN,vM}} with only the needed refs. The "
            "server realizes canonical values and citations and validates their "
            "identities. A successful submission ends the run without another "
            "prose turn."
        ),
        results=ToolResultSpec(
            max_result_chars=96_000,
            persist_above_chars=48_000,
            model_view="full",
        ),
        display=ToolDisplaySpec(
            user_facing_name="Evidence-bound answer",
            group="verification",
            search_hint="Submit the final answer with current-run evidence.",
            capability_kind="analysis",
            collapse_kind="read",
            result_kind="document",
            transparent_wrapper=True,
            result_summary=lambda context: (
                "Prepared the evidence-bound answer."
                if isinstance(context.get("output"), Mapping)
                and context["output"].get("status") == "accepted"
                else "The answer evidence structure needs revision."
            ),
            error_summary=lambda _context: (
                "The answer evidence structure needs revision."
            ),
        ),
        catalog=ToolCatalogSpec(
            contract_version="5",
            exposure="direct",
            permission_class="read",
        ),
    )


def _rejected(
    *,
    code: str,
    instruction: str,
    details: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "kind": "attributed_answer_submission",
        "status": "rejected",
        "summary": "The answer evidence structure needs revision.",
        "issues": [{"code": code}],
        "instruction": instruction,
    }
    if details:
        result["details"] = dict(details)
    return result


def _invalid_plain_template_text(text: str) -> bool:
    return bool(
        _EVIDENCE_MARKER_PREFIX_RE.search(text)
        or _CANONICAL_ALIAS_RE.search(text)
        or _RAW_MODEL_REFERENCE_RE.search(text)
        or _RAW_MODEL_RECORD_REFERENCE_RE.search(text)
        or "{{" in text
        or "}}" in text
    )


def _record_signature(
    record: ModelEvidenceRecord,
) -> tuple[tuple[str, str], ...]:
    return tuple(
        (field.field_id, field.field_label)
        for field in record.fields
    )


def _parse_record_block(
    raw_references: Any,
    *,
    records: ModelEvidenceRecordIndex,
    block_index: int,
    selected_references: set[str],
) -> tuple[tuple[ModelEvidenceRecord, ...], dict[str, Any] | None]:
    if not isinstance(raw_references, list) or not raw_references:
        return (), _rejected(
            code="RECORD_TABLE_BLOCK_INVALID",
            instruction=(
                "A record_table block requires at least one current-run rN record ref."
            ),
            details={"block_index": block_index},
        )
    if len(raw_references) > _MAX_RECORDS_PER_TABLE:
        return (), _rejected(
            code="TOO_MANY_RECORDS_IN_TABLE",
            instruction="Split the selected records across smaller record_table blocks.",
            details={
                "block_index": block_index,
                "record_count": len(raw_references),
                "maximum": _MAX_RECORDS_PER_TABLE,
            },
        )
    if any(
        not isinstance(reference, str)
        or MODEL_EVIDENCE_RECORD_REFERENCE_RE.fullmatch(reference) is None
        for reference in raw_references
    ):
        return (), _rejected(
            code="INVALID_RECORD_REF",
            instruction="Select only current-run rN record refs.",
            details={"block_index": block_index},
        )
    duplicate_references = [
        reference
        for reference, count in Counter(raw_references).items()
        if count > 1 or reference in selected_references
    ]
    if duplicate_references:
        return (), _rejected(
            code="DUPLICATE_RECORD_REF",
            instruction="Select each rN record at most once in the complete answer.",
            details={
                "block_index": block_index,
                "references": sorted(duplicate_references),
            },
        )

    selected: list[ModelEvidenceRecord] = []
    for reference in raw_references:
        assert isinstance(reference, str)
        record = records.record_for_reference(reference)
        if record is None:
            return (), _rejected(
                code="UNKNOWN_CURRENT_RUN_RECORD_REF",
                instruction="Select an rN record from the current run only.",
                details={"block_index": block_index, "reference": reference},
            )
        selected.append(record)
    schema_ids = {record.schema_id for record in selected}
    signatures = {_record_signature(record) for record in selected}
    if len(schema_ids) != 1 or len(signatures) != 1:
        return (), _rejected(
            code="MIXED_RECORD_TABLE_SCHEMA",
            instruction=(
                "One record_table block may contain only producer records with "
                "the same schema."
            ),
            details={"block_index": block_index},
        )
    selected_references.update(raw_references)
    return tuple(selected), None


def _render_record_table(records: tuple[ModelEvidenceRecord, ...]) -> str:
    first = records[0]
    header = "| " + " | ".join(
        field.field_label for field in first.fields
    ) + " |"
    separator = "| " + " | ".join("---" for _field in first.fields) + " |"
    rows = [
        "| "
        + " | ".join(f"[value:{field.handle.alias}]" for field in record.fields)
        + " |"
        for record in records
    ]
    return "\n".join((header, separator, *rows))


def _unbound_literal_reference(
    text: str,
    *,
    snapshot: AttributionRunSnapshot,
    references: ModelEvidenceReferenceIndex,
) -> str | None:
    if not text:
        return None
    candidates = sorted(
        (
            (item.literal.lexical_value, item.evidence_id)
            for item in snapshot.evidence
            if item.literal is not None
        ),
        key=lambda candidate: len(candidate[0]),
        reverse=True,
    )
    for lexical_value, evidence_id in candidates:
        if lexical_value not in text:
            continue
        return references.reference_for_evidence_id(evidence_id)
    return None


def _render_markdown_block(
    template: Any,
    *,
    snapshot: AttributionRunSnapshot,
    references: ModelEvidenceReferenceIndex,
    block_index: int,
) -> tuple[str | None, int, dict[str, Any] | None]:
    if not isinstance(template, str) or not template.strip():
        return (
            None,
            0,
            _rejected(
                code="MARKDOWN_BLOCK_INVALID",
                instruction="A markdown block requires one non-empty template.",
                details={"block_index": block_index},
            ),
        )
    if len(template) > _MAX_ANSWER_MARKDOWN_CHARS:
        return (
            None,
            0,
            _rejected(
                code="ANSWER_MARKDOWN_TOO_LARGE",
                instruction="Shorten the answer without dropping requested evidence.",
                details={
                    "block_index": block_index,
                    "character_count": len(template),
                    "maximum": _MAX_ANSWER_MARKDOWN_CHARS,
                },
            ),
        )
    if _ELLIPSIS_RE.search(template):
        return (
            None,
            0,
            _rejected(
                code="ELLIPSIS_NOT_ALLOWED",
                instruction=(
                    "Use a value placeholder or explicit model-authored wording; "
                    "never use an ellipsis as a value placeholder."
                ),
                details={"block_index": block_index},
            ),
        )

    rendered: list[str] = []
    cursor = 0
    placeholder_count = 0
    for match in _TEMPLATE_TOKEN_RE.finditer(template):
        plain = template[cursor : match.start()]
        if _invalid_plain_template_text(plain):
            return (
                None,
                placeholder_count,
                _rejected(
                    code="INVALID_TEMPLATE_TEXT",
                    instruction=(
                        "Keep raw vN refs, canonical aliases, evidence markers, and "
                        "template braces out of prose; use only declared placeholders."
                    ),
                    details={
                        "block_index": block_index,
                        "placeholder_index": placeholder_count,
                    },
                ),
            )
        unbound_literal_ref = _unbound_literal_reference(
            plain,
            snapshot=snapshot,
            references=references,
        )
        if unbound_literal_ref is not None:
            return (
                None,
                placeholder_count,
                _rejected(
                    code="UNBOUND_EXACT_LITERAL",
                    instruction=(
                        "Replace the copied producer field with its current-run "
                        "{{vN}} placeholder."
                    ),
                    details={
                        "block_index": block_index,
                        "placeholder_index": placeholder_count,
                        "reference": unbound_literal_ref,
                    },
                ),
            )
        rendered.append(plain)
        body = match.group("body")
        if MODEL_EVIDENCE_REFERENCE_RE.fullmatch(body) is not None:
            reference = body
            evidence = references.evidence_for_reference(reference)
            handle = references.handle_for_reference(reference)
            if evidence is None or handle is None:
                return (
                    None,
                    placeholder_count,
                    _rejected(
                        code="UNKNOWN_CURRENT_RUN_REF",
                        instruction="Select a vN ref from the current run only.",
                        details={
                            "block_index": block_index,
                            "placeholder_index": placeholder_count,
                            "reference": reference,
                        },
                    ),
                )
            if evidence.quantity is None and evidence.literal is None:
                return (
                    None,
                    placeholder_count,
                    _rejected(
                        code="VALUE_REF_HAS_NO_CANONICAL_VALUE",
                        instruction=(
                            "Use {{vN}} only for canonical quantity or typed literal "
                            "evidence; use {{cite:vN}} for contextual evidence."
                        ),
                        details={
                            "block_index": block_index,
                            "placeholder_index": placeholder_count,
                            "reference": reference,
                        },
                    ),
                )
            rendered.append(f"[value:{handle.alias}]")
        else:
            citation_match = _CITE_TOKEN_BODY_RE.fullmatch(body)
            if citation_match is None:
                return (
                    None,
                    placeholder_count,
                    _rejected(
                        code="INVALID_TEMPLATE_TOKEN",
                        instruction=(
                            "Use only {{vN}} or {{cite:vN,vM}} placeholders in a "
                            "markdown block. Place records with a record_table block."
                        ),
                        details={
                            "block_index": block_index,
                            "placeholder_index": placeholder_count,
                        },
                    ),
                )
            selected: list[str] = []
            for reference in dict.fromkeys(citation_match.group("refs").split(",")):
                handle = references.handle_for_reference(reference)
                if handle is None:
                    return (
                        None,
                        placeholder_count,
                        _rejected(
                            code="UNKNOWN_CURRENT_RUN_REF",
                            instruction="Select vN refs from the current run only.",
                            details={
                                "block_index": block_index,
                                "placeholder_index": placeholder_count,
                                "reference": reference,
                            },
                        ),
                    )
                selected.append(handle.alias)
            rendered.append(f"[cite:{','.join(selected)}]")
        placeholder_count += 1
        cursor = match.end()

    trailing = template[cursor:]
    if _invalid_plain_template_text(trailing):
        return (
            None,
            placeholder_count,
            _rejected(
                code="INVALID_TEMPLATE_TEXT",
                instruction=(
                    "Keep raw vN refs, canonical aliases, evidence markers, and "
                    "template braces out of prose; use only declared placeholders."
                ),
                details={
                    "block_index": block_index,
                    "placeholder_index": placeholder_count,
                },
            ),
        )
    unbound_literal_ref = _unbound_literal_reference(
        trailing,
        snapshot=snapshot,
        references=references,
    )
    if unbound_literal_ref is not None:
        return (
            None,
            placeholder_count,
            _rejected(
                code="UNBOUND_EXACT_LITERAL",
                instruction=(
                    "Replace the copied producer field with its current-run "
                    "{{vN}} placeholder."
            ),
            details={
                "block_index": block_index,
                "placeholder_index": placeholder_count,
                "reference": unbound_literal_ref,
            },
            ),
        )
    rendered.append(trailing)
    rendered_markdown = "".join(rendered).strip()
    if not rendered_markdown:
        return (
            None,
            placeholder_count,
            _rejected(
                code="MARKDOWN_BLOCK_EMPTY",
                instruction="A rendered markdown block must contain user-facing content.",
                details={"block_index": block_index},
            ),
        )
    return rendered_markdown, placeholder_count, None


def _render_answer_template(
    arguments: Mapping[str, Any],
    *,
    snapshot: AttributionRunSnapshot,
) -> tuple[str | None, int, dict[str, Any] | None]:
    raw_blocks = arguments.get("blocks")
    if not isinstance(raw_blocks, list) or not raw_blocks:
        return (
            None,
            0,
            _rejected(
                code="ANSWER_BLOCKS_REQUIRED",
                instruction="Submit one non-empty ordered blocks array.",
            ),
        )
    if len(raw_blocks) > _MAX_ANSWER_BLOCKS:
        return (
            None,
            0,
            _rejected(
                code="TOO_MANY_ANSWER_BLOCKS",
                instruction="Reduce the number of answer blocks.",
                details={
                    "block_count": len(raw_blocks),
                    "maximum": _MAX_ANSWER_BLOCKS,
                },
            ),
        )

    references = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    record_references = ModelEvidenceRecordIndex.from_snapshot(snapshot)
    selected_record_references: set[str] = set()
    rendered_blocks: list[str] = []
    placeholder_count = 0
    template_character_count = 0
    for block_index, raw_block in enumerate(raw_blocks):
        if not isinstance(raw_block, Mapping):
            return (
                None,
                placeholder_count,
                _rejected(
                    code="ANSWER_BLOCK_INVALID",
                    instruction=(
                        "Each answer block must be an object with kind=markdown or "
                        "kind=record_table."
                    ),
                    details={"block_index": block_index},
                ),
            )
        kind = raw_block.get("kind")
        if kind == "markdown":
            if set(raw_block) != {"kind", "template"}:
                return (
                    None,
                    placeholder_count,
                    _rejected(
                        code="MARKDOWN_BLOCK_INVALID",
                        instruction=(
                            "A markdown block contains exactly kind and template."
                        ),
                        details={"block_index": block_index},
                    ),
                )
            template = raw_block.get("template")
            if isinstance(template, str):
                template_character_count += len(template)
            if template_character_count > _MAX_ANSWER_MARKDOWN_CHARS:
                return (
                    None,
                    placeholder_count,
                    _rejected(
                        code="ANSWER_MARKDOWN_TOO_LARGE",
                        instruction=(
                            "Shorten the answer without dropping requested evidence."
                        ),
                        details={
                            "character_count": template_character_count,
                            "maximum": _MAX_ANSWER_MARKDOWN_CHARS,
                        },
                    ),
                )
            rendered, increment, rejection = _render_markdown_block(
                template,
                snapshot=snapshot,
                references=references,
                block_index=block_index,
            )
            if rejection is not None:
                return None, placeholder_count + increment, rejection
            assert rendered is not None
            rendered_blocks.append(rendered)
            placeholder_count += increment
        elif kind == "record_table":
            if set(raw_block) != {"kind", "record_refs"}:
                return (
                    None,
                    placeholder_count,
                    _rejected(
                        code="RECORD_TABLE_BLOCK_INVALID",
                        instruction=(
                            "A record_table block contains exactly kind and record_refs."
                        ),
                        details={"block_index": block_index},
                    ),
                )
            records, rejection = _parse_record_block(
                raw_block.get("record_refs"),
                records=record_references,
                block_index=block_index,
                selected_references=selected_record_references,
            )
            if rejection is not None:
                return None, placeholder_count, rejection
            rendered_blocks.append(_render_record_table(records))
            placeholder_count += sum(len(record.fields) for record in records)
        else:
            return (
                None,
                placeholder_count,
                _rejected(
                    code="ANSWER_BLOCK_KIND_INVALID",
                    instruction=(
                        "Use only kind=markdown or kind=record_table answer blocks."
                    ),
                    details={"block_index": block_index},
                ),
            )

        if placeholder_count > _MAX_ANSWER_PLACEHOLDERS:
            return (
                None,
                placeholder_count,
                _rejected(
                    code="TOO_MANY_ANSWER_PLACEHOLDERS",
                    instruction=(
                        "Reduce placeholder count without dropping requested evidence."
                    ),
                    details={
                        "placeholder_count": placeholder_count,
                        "maximum": _MAX_ANSWER_PLACEHOLDERS,
                    },
                ),
            )

    answer_markdown = "\n\n".join(rendered_blocks).strip()
    if not answer_markdown:
        return (
            None,
            placeholder_count,
            _rejected(
                code="ANSWER_BLOCKS_EMPTY",
                instruction="The rendered answer must contain user-facing content.",
            ),
        )
    if len(answer_markdown) > _MAX_ANSWER_MARKDOWN_CHARS:
        return (
            None,
            placeholder_count,
            _rejected(
                code="ANSWER_MARKDOWN_TOO_LARGE",
                instruction="Shorten the answer without dropping requested evidence.",
                details={
                    "character_count": len(answer_markdown),
                    "maximum": _MAX_ANSWER_MARKDOWN_CHARS,
                },
            ),
        )
    return answer_markdown, placeholder_count, None


def validate_attributed_answer(
    arguments: Mapping[str, Any],
    *,
    snapshot: AttributionRunSnapshot,
) -> dict[str, Any]:
    """Validate the publishable surface without semantic or numeric recovery."""

    answer_markdown, placeholder_count, rejection = _render_answer_template(
        arguments,
        snapshot=snapshot,
    )
    if rejection is not None:
        return rejection
    assert answer_markdown is not None

    try:
        attributed = AnswerAttributor.compile(
            raw_markdown=answer_markdown,
            evidence=snapshot,
            binding_mode="explicit",
        )
    except AttributionContractError:
        return _rejected(
            code="ATTRIBUTION_CONTRACT_INVALID",
            instruction=(
                "Revise the template placeholders; do not invent or reuse a ref "
                "from another run."
            ),
        )

    issue_counts = Counter(issue.code for issue in attributed.attribution.issues)
    if issue_counts:
        claims_by_id = {
            claim.claim_id: claim.claim_text
            for claim in attributed.attribution.claims
        }
        diagnostics = tuple(
            {
                "code": issue.code,
                "message": issue.message,
                "claim_text": claims_by_id.get(issue.claim_id),
            }
            for issue in attributed.attribution.issues
        )
        affected_claims = tuple(
            dict.fromkeys(
                claims_by_id[issue.claim_id]
                for issue in attributed.attribution.issues
                if issue.claim_id in claims_by_id
            )
        )
        return _rejected(
            code="ATTRIBUTION_ISSUES_REMAIN",
            instruction=(
                "Revise only the listed diagnostic spans. Use the current-run "
                "{{vN}} placeholder for a producer-owned quantity. If a numeric "
                "qualifier has no current-run ref, rewrite only that qualifier "
                "without digits; never invent evidence or guess a binding."
            ),
            details={
                "issue_counts": dict(sorted(issue_counts.items())),
                "affected_claims": list(affected_claims[:12]),
                "diagnostics": list(diagnostics[:24]),
            },
        )

    validation = validate_attribution(
        document=attributed.document,
        attribution=attributed.attribution,
    )
    if not validation.is_valid:
        guardian_issue_counts = Counter(issue.code for issue in validation.issues)
        return _rejected(
            code="GUARDIAN_VALIDATION_FAILED",
            instruction=(
                "The deterministic Guardian rejected the attributed answer. "
                "Use only producer evidence whose typed quantities and formulas "
                "validate in the current run."
            ),
            details={
                "issue_counts": dict(sorted(guardian_issue_counts.items())),
            },
        )

    claim_coverage = next(
        (
            metric
            for metric in attributed.attribution.metrics
            if metric.name == "claim_coverage"
        ),
        None,
    )
    if claim_coverage is not None and claim_coverage.value < _MINIMUM_CLAIM_COVERAGE:
        supported_claim_ids = {
            edge.claim_id
            for edge in attributed.attribution.edges
            if edge.relation == "supports"
        }
        unsupported_claims = [
            {
                "claim_id": claim.claim_id,
                "claim_text": claim.claim_text,
            }
            for claim in attributed.attribution.claims
            if claim.verifiability == "verifiable"
            and claim.claim_id not in supported_claim_ids
        ]
        return _rejected(
            code="CLAIM_COVERAGE_BELOW_THRESHOLD",
            instruction=(
                "For each listed unsupported claim, bind directly relevant "
                "current-run {{vN}} values inside that claim or remove the claim. "
                "A citation without a deterministic value binding does not count "
                "as verified support."
            ),
            details={
                "numerator": claim_coverage.numerator,
                "denominator": claim_coverage.denominator,
                "coverage": format(claim_coverage.value, "f"),
                "minimum": format(_MINIMUM_CLAIM_COVERAGE, "f"),
                "unsupported_claim_count": len(unsupported_claims),
                "unsupported_claims": unsupported_claims[:12],
            },
        )

    if (
        claim_coverage is None
        or claim_coverage.denominator == 0
        or placeholder_count == 0
    ):
        return _rejected(
            code="ATTRIBUTION_BINDING_REQUIRED",
            instruction=(
                "A factual answer must contain current-run exact value refs or "
                "supported citations; prose-only output cannot be published as "
                "fully attributed."
            ),
            details={
                "claim_count": len(attributed.attribution.claims),
                "placeholder_count": placeholder_count,
                "coverage_denominator": (
                    claim_coverage.denominator
                    if claim_coverage is not None
                    else 0
                ),
            },
        )

    mention_ids = {
        mention_id
        for edge in attributed.attribution.edges
        for binding in edge.bindings
        for mention_id in binding.value_mention_ids
    }
    raw_blocks = arguments.get("blocks", [])
    accepted_blocks = raw_blocks if isinstance(raw_blocks, list) else []
    accepted_record_tables = [
        raw_block
        for raw_block in accepted_blocks
        if isinstance(raw_block, Mapping)
        and raw_block.get("kind") == "record_table"
    ]
    selected_record_count = sum(
        len(raw_block.get("record_refs", []))
        for raw_block in accepted_record_tables
        if isinstance(raw_block.get("record_refs"), list)
    )
    answer_sha256 = hashlib.sha256(answer_markdown.encode("utf-8")).hexdigest()
    return {
        "kind": "attributed_answer_submission",
        "status": "accepted",
        "summary": "Prepared the evidence-bound answer.",
        "answer_markdown": answer_markdown,
        "answer_sha256": answer_sha256,
        "validation": {
            "binding_mode": "explicit",
            "authoring_contract": "atomic_typed_blocks_v1",
            "placeholder_count": placeholder_count,
            "answer_block_count": len(accepted_blocks),
            "record_table_count": len(accepted_record_tables),
            "selected_record_count": selected_record_count,
            "claim_coverage": (
                format(claim_coverage.value, "f")
                if claim_coverage is not None
                else "1"
            ),
            "claim_count": len(attributed.attribution.claims),
            "evidence_value_mention_count": len(mention_ids),
            "issue_count": 0,
            "ellipsis_count": 0,
        },
    }


def make_attributed_answer_handler(
    attribution_run: AttributionRun,
) -> ToolHandler:
    """Bind terminal authoring to the live run-owned evidence snapshot."""

    async def _handler(arguments: dict[str, Any]) -> dict[str, Any]:
        return validate_attributed_answer(
            arguments,
            snapshot=attribution_run.freeze(),
        )

    return _handler


def bind_attributed_answer_handler(
    handlers: Mapping[str, ToolHandler],
    *,
    attribution_run: AttributionRun,
) -> dict[str, ToolHandler]:
    """Replace the catalog placeholder with one run-bound strict handler."""

    bound = dict(handlers)
    bound[SUBMIT_ATTRIBUTED_ANSWER_TOOL_NAME] = make_attributed_answer_handler(
        attribution_run
    )
    return bound


__all__ = [
    "SUBMIT_ATTRIBUTED_ANSWER_TOOL_NAME",
    "attributed_answer_tool_def",
    "bind_attributed_answer_handler",
    "make_attributed_answer_handler",
    "validate_attributed_answer",
]
