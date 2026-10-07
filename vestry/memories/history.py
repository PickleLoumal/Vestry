"""Memory access to committed, thread-owned Vestry protocol history."""

import json
from pathlib import Path
from typing import TYPE_CHECKING

from vestry.runtime.chat_turn_control import PostgresChatTurnControl
from vestry.runtime.json_types import thaw_json_value
from vestry.runtime.transcript_items import (
    provider_input_from_response_items,
    validate_response_item,
)

from .config import THREAD_SCAN_LIMIT, MemoryConfig

if TYPE_CHECKING:
    from vestry.infrastructure.runtime_store.store import RuntimeStore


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
                "source_updated_at": row["updated_at"].timestamp(),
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
        # Personal knowledge starts from conversational assertions. Tool evidence
        # remains exact in the source transcript and is read on demand during review.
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
        for record in records:
            if (
                record.record_kind != "context_marker"
                or record.payload.get("markerKind") != "response_item"
            ):
                continue
            original = record.payload["item"]
            if original.get("type") == "message":
                # This is a source export, not a new chat turn. Preserve historical
                # message parts even when the current replay contract has changed.
                messages = [
                    {
                        key: thaw_json_value(original[key])
                        for key in ("type", "role", "content", "phase")
                        if key in original
                    }
                ]
            else:
                messages = provider_input_from_response_items(
                    [validate_response_item(original)]
                )
            for message in messages:
                if message["type"] == "message":
                    if message["role"] == "system":
                        # Vestry's historical system role is
                        # Codex's developer policy role.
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
                if (
                    message["type"] == "message"
                    and message.get("role") in {"user", "assistant"}
                ) or message.get("call_id") in questions:
                    items.append({**message, "source_line": len(lines)})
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
