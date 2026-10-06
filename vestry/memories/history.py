"""Memory access to committed, thread-owned Vestry protocol history."""

import json
from pathlib import Path
from typing import TYPE_CHECKING

from vestry.attribution.anchors import VALUE_LINK_RE
from vestry.attribution.references import (
    MODEL_EVIDENCE_MARKER_RE,
    MODEL_EVIDENCE_REFERENCE_RE,
    ModelEvidenceReferenceIndex,
)
from vestry.orchestrator.tool_result_store import project_model_output
from vestry.runtime.chat_turn_control import PostgresChatTurnControl
from vestry.runtime.transcript_items import (
    AttributionFrontierItem,
    provider_input_from_response_items,
    validate_response_item,
)

from .config import THREAD_SCAN_LIMIT, MemoryConfig

if TYPE_CHECKING:
    from vestry.infrastructure.runtime_store.store import RuntimeStore


def _evidence_descriptions(value: object, references: dict[str, str]) -> None:
    if isinstance(value, dict):
        ref = value.get("ref", value.get("evidence_ref"))
        if (
            isinstance(ref, str)
            and MODEL_EVIDENCE_REFERENCE_RE.fullmatch(ref)
            and ("value_marker" in value or "citation_marker" in value)
        ):
            fields = dict(value)
            if value.get("display_value") is not None:
                fields["value"] = value["display_value"]
            if marker := VALUE_LINK_RE.fullmatch(value.get("value_marker", "")):
                fields["value"] = marker["label"]
            references[ref] = " · ".join(
                str(fields[key])
                for key in (
                    "label",
                    "key",
                    "value",
                    "currency",
                    "unit",
                    "temporal_scope",
                    "field",
                )
                if fields.get(key) is not None
            )
        for child in value.values():
            _evidence_descriptions(child, references)
    elif isinstance(value, list):
        for child in value:
            _evidence_descriptions(child, references)
    elif isinstance(value, str) and value.lstrip().startswith(("{", "[")):
        try:
            _evidence_descriptions(json.loads(value), references)
        except ValueError:
            pass


def _durable_evidence(
    value: object, references: dict[str, str], field: str = "", source=None
):
    """Discard authoring metadata, retaining the same values and source semantics.

    This is the Vestry-to-rollout adapter, not a change to Codex extraction.
    Only declared evidence cells/markers are interpreted; prose such as GPT v2
    and the user's original messages are never rewritten.
    """
    if isinstance(value, dict):
        ref = value.get("ref", value.get("evidence_ref"))
        cell = (
            isinstance(ref, str)
            and ref in references
            and ("value_marker" in value or "citation_marker" in value)
        )
        # Foreground authoring omits calculation copies. A memory observation
        # retains the original derivation, with durable input descriptions.
        if cell and isinstance(source, dict) and "calculation" in source:
            value = {**value, "calculation": source["calculation"]}
        omitted = (
            {"ref", "evidence_ref", "value_marker", "citation_marker"}
            if cell
            else set()
        )
        if isinstance(ref, str) and ref in references:
            omitted |= {"formula_value", "decimal_value"}
        projected = {
            key: _durable_evidence(
                child,
                references,
                key,
                source.get(key) if isinstance(source, dict) else None,
            )
            for key, child in value.items()
            if key not in omitted
        }
        if cell and "display_value" in value:
            projected["value"] = projected.pop("display_value")
        elif cell and (
            marker := VALUE_LINK_RE.fullmatch(value.get("value_marker", ""))
        ):
            projected["value"] = marker["label"]
        return projected
    if isinstance(value, list):
        return [
            _durable_evidence(
                child,
                references,
                field,
                source[index]
                if isinstance(source, list) and index < len(source)
                else None,
            )
            for index, child in enumerate(value)
        ]
    if not isinstance(value, str):
        return value
    if field in {"ref", "refs", "model_ref", "formula_ref", "evidence_ref"}:
        return references.get(value, value)
    if value.lstrip().startswith(("{", "[")):
        try:
            decoded = json.loads(value)
        except ValueError:
            pass
        else:
            original = json.loads(source) if isinstance(source, str) else source
            return json.dumps(
                _durable_evidence(decoded, references, source=original),
                ensure_ascii=False,
            )
    value = VALUE_LINK_RE.sub(
        lambda match: match["label"] if match["reference"] in references else match[0],
        value,
    )
    return MODEL_EVIDENCE_MARKER_RE.sub(
        lambda match: "; ".join(
            references.get(ref.strip(), ref.strip()) for ref in match["refs"].split(",")
        ),
        value,
    )


class MemoryHistory:
    def __init__(
        self,
        runtime: "RuntimeStore",
        control: PostgresChatTurnControl,
        user_id: str,
        home: Path,
    ) -> None:
        self.runtime, self.user_id, self.home = runtime, user_id, home
        self.control = control

    async def enabled_threads(
        self,
        *,
        current_thread: str | None = None,
        candidates: MemoryConfig | None = None,
    ) -> dict[str, dict]:
        conditions = ["meta.user_id=$1", "meta.memory_mode='enabled'"]
        parameters: list = [self.user_id]
        if candidates is not None:
            parameters.extend(
                [
                    current_thread,
                    candidates.max_rollout_age_days,
                    candidates.min_rollout_idle_hours,
                    THREAD_SCAN_LIMIT,
                ]
            )
            conditions.extend(
                [
                    "meta.session_id != $2",
                    "meta.archived_at IS NULL",
                    "COALESCE(meta.source_kind,'chat') = 'chat'",
                    "meta.automation_id IS NULL",
                    "meta.updated_at >= NOW() - $3 * INTERVAL '1 day'",
                    "meta.updated_at <= NOW() - $4 * INTERVAL '1 hour'",
                ]
            )
        query = (
            "SELECT meta.session_id, meta.updated_at "
            "FROM rag_session_meta AS meta WHERE " + " AND ".join(conditions)
        )
        query += " ORDER BY meta.updated_at DESC"
        if candidates is not None:
            query += " LIMIT $5"
        async with self.runtime._connection() as connection:
            rows = await connection.fetch(query, *parameters)
        return {
            row["session_id"]: {
                "thread_id": row["session_id"],
                "source_updated_at": int(row["updated_at"].timestamp()),
                "cwd": str(self.home),
                "git_branch": None,
                "rollout_path": str(
                    self.home / "rollouts" / f"{row['session_id']}.jsonl"
                ),
            }
            for row in rows
        }

    async def export(self, thread_id: str) -> list[dict]:
        records = await self.control.protocol_records(
            user_id=self.user_id,
            thread_id=thread_id,
        )
        # Tool history and memory consume the same immutable evidence frontier.
        # Index only the latest snapshot in each turn; handle order is stable.
        frontiers = {
            record.turn_id: record.payload["item"]
            for record in records
            if record.record_kind == "context_marker"
            and record.payload.get("markerKind") == "attribution_frontier"
        }
        evidence_by_turn = {
            turn_id: ModelEvidenceReferenceIndex.from_snapshot(
                AttributionFrontierItem.model_validate_json(
                    json.dumps(payload)
                ).snapshot
            ).evidence_by_reference
            for turn_id, payload in frontiers.items()
        }
        references_by_turn: dict[str, dict[str, str]] = {}
        projected_outputs: dict[int, str] = {}
        for position, record in enumerate(records):
            if (
                record.record_kind == "context_marker"
                and record.payload.get("markerKind") == "response_item"
            ):
                item = record.payload["item"]
                if item.get("type") == "function_call_output":
                    raw_output = item["output"]
                    try:
                        output = json.loads(raw_output)
                    except ValueError:
                        output = raw_output
                    output = project_model_output(
                        output,
                        "full",
                        canonical_evidence=evidence_by_turn.get(record.turn_id),
                    )
                    _evidence_descriptions(
                        output,
                        references_by_turn.setdefault(record.turn_id, {}),
                    )
                    projected_outputs[position] = (
                        output
                        if isinstance(output, str)
                        else json.dumps(output, ensure_ascii=False)
                    )
        items = []
        lines = []
        if records:
            from vestry import __version__

            timestamp = records[0].created_at.isoformat()
            lines.append(
                {
                    "timestamp": timestamp,
                    "type": "session_meta",
                    "payload": {
                        "id": thread_id,
                        "session_id": thread_id,
                        "timestamp": timestamp,
                        "cwd": str(self.home),
                        "originator": "vestry",
                        "cli_version": __version__,
                        "source": {"custom": "vestry"},
                        "model_provider": None,
                        "base_instructions": None,
                    },
                }
            )
        questions = set()
        for position, record in enumerate(records):
            if (
                record.record_kind != "context_marker"
                or record.payload.get("markerKind") != "response_item"
            ):
                continue
            item = validate_response_item(record.payload["item"])
            for message in provider_input_from_response_items([item]):
                if message["type"] == "message":
                    if message["role"] == "system":
                        # Vestry's historical system role is Codex's developer policy role.
                        message["role"] = "developer"
                    content = message["content"]
                    if isinstance(content, str):
                        message["content"] = [
                            {
                                "type": "output_text"
                                if message["role"] == "assistant"
                                else "input_text",
                                "text": content,
                            }
                        ]
                if (
                    message["type"] == "function_call"
                    and message.get("name") == "ask_user_question"
                ):
                    message["name"] = "request_user_input"
                    questions.add(message["call_id"])
                elif (
                    message["type"] == "function_call_output"
                    and message.get("call_id") in questions
                ):
                    output = json.loads(message["output"])
                    message["output"] = json.dumps(
                        {
                            "answers": {
                                record["question_id"]: {"answers": [record["answer"]]}
                                for record in output.get("answer_records", [])
                                if not record.get("skipped")
                            }
                        },
                        ensure_ascii=False,
                    )
                lines.append(
                    {
                        "timestamp": record.created_at.isoformat(),
                        "type": "response_item",
                        "payload": message,
                    }
                )
                # The raw transcript remains exact and auditable. Only the
                # extraction projection removes turn-local authoring metadata.
                extraction = message
                if (
                    message["type"] == "function_call_output"
                    and message.get("call_id") not in questions
                ):
                    extraction = {**message, "output": projected_outputs[position]}
                items.append(
                    _durable_evidence(
                        extraction,
                        references_by_turn.get(record.turn_id, {}),
                        source=message,
                    )
                    if extraction.get("role") not in {"user", "system", "developer"}
                    else extraction
                )
        directory = self.home / "rollouts"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{thread_id}.jsonl"
        path.write_text(
            "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
        )
        return items

    async def set_mode(self, thread_id: str, mode: str) -> bool:
        if mode not in {"enabled", "disabled", "polluted"}:
            raise ValueError("memory mode must be enabled, disabled or polluted")
        async with self.runtime._connection() as connection:
            changed = await connection.fetchval(
                """UPDATE rag_session_meta SET memory_mode=$3
                WHERE user_id=$1 AND session_id=$2 AND archived_at IS NULL
                RETURNING session_id""",
                self.user_id,
                thread_id,
                mode,
            )
        return changed is not None
