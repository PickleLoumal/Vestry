"""Structured multi-choice clarification tool (Claude-style AskUserQuestion pattern)."""

from __future__ import annotations

import hashlib
from typing import Any

ASK_USER_QUESTION_TOOL_NAME = "ask_user_question"
ASK_USER_QUESTION_SKIPPED_ANSWER = "__vestry_skipped__"


class ClarificationInputError(ValueError):
    """A repairable authored field error, before any question reaches the user."""

    def __init__(self, code: str, path: str, instruction: str) -> None:
        super().__init__(f"{path}: {instruction}")
        self.recovery = {
            "code": code,
            "validation_path": path,
            "instruction": instruction,
        }


def _required_text(value: object, *, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ClarificationInputError(
            "nonempty_text_required", path, "Provide a non-empty string for this field."
        )
    return value.strip()


def _stable_question_id(
    *,
    request_id: str | None,
    index: int,
    header: str,
    question: str,
) -> str:
    """Create an opaque replay-stable identity without exposing question text."""
    identity = "\x1f".join((request_id or "unscoped", str(index), header, question))
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
    return f"question_{digest}"


def _normalize_request_id(
    arguments: dict[str, Any],
    *,
    request_id: str | None,
) -> str | None:
    candidate: object = (
        request_id if request_id is not None else arguments.get("request_id")
    )
    if candidate is None:
        return None
    if not isinstance(candidate, str) or not candidate.strip():
        raise ClarificationInputError(
            "invalid_request_id", "$.request_id", "Provide a non-empty request ID."
        )
    normalized = candidate.strip()
    if len(normalized) > 512:
        raise ClarificationInputError(
            "invalid_request_id",
            "$.request_id",
            "Keep the request ID within 512 characters.",
        )
    return normalized


def _normalize_questions(
    raw: object,
    *,
    request_id: str | None,
) -> list[dict[str, Any]]:
    # Natural-language decision quality belongs to authoring instructions. Field
    # names, numbers and punctuation in prose cannot prove how many decisions
    # the user is being asked to make. Enforce only the interaction's data shape.
    if not isinstance(raw, list) or not 1 <= len(raw) <= 4:
        raise ClarificationInputError(
            "questions_required", "$.questions", "Provide between 1 and 4 questions."
        )
    seen_q: set[str] = set()
    out: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        path = f"$.questions[{index}]"
        if not isinstance(item, dict):
            raise ClarificationInputError(
                "object_required", path, "Provide a question object."
            )
        qtext = _required_text(item.get("question"), path=f"{path}.question")
        if qtext in seen_q:
            raise ClarificationInputError(
                "duplicate_question",
                f"{path}.question",
                "Remove this duplicate question or give each question distinct text.",
            )
        seen_q.add(qtext)
        header = _required_text(item.get("header"), path=f"{path}.header")
        multi = item.get("multiSelect", False)
        if not isinstance(multi, bool):
            raise ClarificationInputError(
                "boolean_required",
                f"{path}.multiSelect",
                "Use the boolean true or false.",
            )
        opts_raw = item.get("options")
        if not isinstance(opts_raw, list) or not 2 <= len(opts_raw) <= 4:
            raise ClarificationInputError(
                "option_count", f"{path}.options", "Provide between 2 and 4 options."
            )
        labels: set[str] = set()
        options: list[dict[str, str]] = []
        for opt_index, opt in enumerate(opts_raw):
            opt_path = f"{path}.options[{opt_index}]"
            if not isinstance(opt, dict):
                raise ClarificationInputError(
                    "object_required", opt_path, "Provide an option object."
                )
            label = _required_text(opt.get("label"), path=f"{opt_path}.label")
            if label in labels:
                raise ClarificationInputError(
                    "duplicate_option_label",
                    f"{opt_path}.label",
                    "Option labels must be unique within a question. "
                    "Remove the duplicate or use a distinct label.",
                )
            labels.add(label)
            desc = opt.get("description", "")
            if not isinstance(desc, str):
                raise ClarificationInputError(
                    "string_required",
                    f"{opt_path}.description",
                    "Provide a string; an empty hint is allowed.",
                )
            option_payload = {"label": label, "description": desc.strip()}
            preview = opt.get("preview")
            if preview is not None:
                if not isinstance(preview, str):
                    raise ClarificationInputError(
                        "string_required",
                        f"{opt_path}.preview",
                        "Provide a string or omit preview.",
                    )
                option_payload["preview"] = preview
            options.append(option_payload)
        out.append(
            {
                "question_id": _stable_question_id(
                    request_id=request_id,
                    index=index,
                    header=header,
                    question=qtext,
                ),
                "question": qtext,
                "header": header,
                "multiSelect": multi,
                "options": options,
            }
        )
    return out


def _normalize_annotations(raw: object) -> dict[str, dict[str, str]] | None:
    if not isinstance(raw, dict):
        return None
    out: dict[str, dict[str, str]] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key.strip() or not isinstance(value, dict):
            continue
        preview = value.get("preview")
        notes = value.get("notes")
        payload = {
            k: v
            for k, v in {
                "preview": preview if isinstance(preview, str) else None,
                "notes": notes if isinstance(notes, str) else None,
            }.items()
            if isinstance(v, str)
        }
        if payload:
            out[key.strip()] = payload
    return out or None


def _normalize_metadata(raw: object) -> dict[str, str] | None:
    if not isinstance(raw, dict):
        return None
    source = raw.get("source")
    if isinstance(source, str) and source.strip():
        return {"source": source.strip()}
    return None


def normalize_ask_user_question_arguments(
    arguments: dict[str, Any],
    *,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Validate and normalize tool arguments from the model (no user answers yet)."""
    normalized_request_id = _normalize_request_id(arguments, request_id=request_id)
    questions = _normalize_questions(
        arguments.get("questions"),
        request_id=normalized_request_id,
    )
    answers_in = arguments.get("answers")
    answers: dict[str, str] = {}
    if isinstance(answers_in, dict):
        for key, val in answers_in.items():
            if isinstance(key, str) and isinstance(val, str) and key.strip():
                answers[key.strip()] = val.strip()
    annotations = _normalize_annotations(arguments.get("annotations"))
    metadata = _normalize_metadata(arguments.get("metadata"))
    normalized: dict[str, Any] = {"questions": questions}
    if normalized_request_id is not None:
        normalized["request_id"] = normalized_request_id
    if answers:
        normalized["answers"] = answers
    if annotations:
        normalized["annotations"] = annotations
    if metadata:
        normalized["metadata"] = metadata
    return normalized


def merge_user_answers_into_arguments(
    arguments: dict[str, Any],
    answers: dict[str, str],
) -> dict[str, Any]:
    """Merge UI answers into pending tool arguments; validates against questions."""
    base = normalize_ask_user_question_arguments(arguments)
    questions = base["questions"]
    if not answers:
        raise ValueError("answers are required to approve ask_user_question")
    aliases: dict[str, str] = {}
    for question in questions:
        question_id = question["question_id"]
        aliases[question_id] = question_id
        aliases[question["question"]] = question_id

    canonical_answers: dict[str, str] = {}
    for key, value in answers.items():
        question_id = aliases.get(key)
        if question_id is None:
            raise ValueError(f"Unknown question key in answers: {key!r}")
        if question_id in canonical_answers:
            raise ValueError(f"Duplicate answer for question: {key!r}")
        canonical_answers[question_id] = value

    for q in questions:
        question_id = q["question_id"]
        qtext = q["question"]
        if question_id not in canonical_answers:
            raise ValueError(f"Missing answer for question: {qtext!r}")
        raw_answer = canonical_answers[question_id].strip()
        if not raw_answer:
            raise ValueError(f"Empty answer for question: {qtext!r}")
        if raw_answer == ASK_USER_QUESTION_SKIPPED_ANSWER:
            continue
        labels = {opt["label"] for opt in q["options"]}
        if q["multiSelect"]:
            parts = [p.strip() for p in raw_answer.split(",") if p.strip()]
            if not parts:
                raise ValueError(f"Multi-select answer empty for: {qtext!r}")
            for part in parts:
                if part not in labels:
                    raise ValueError(f"Invalid option {part!r} for: {qtext!r}")
        # Single-select accepts a non-empty custom answer from the UI.
    merged = {
        **base,
        "answers": {
            q["question_id"]: canonical_answers[q["question_id"]].strip()
            for q in questions
        },
    }
    return merged


async def ask_user_question_handler(arguments: dict[str, Any]) -> dict[str, Any]:
    """Return structured Q&A for the model and UI; runs after user approval."""
    normalized = normalize_ask_user_question_arguments(arguments)
    raw_answers = normalized.get("answers", {})
    if not raw_answers:
        raise ValueError("ask_user_question executed without answers")
    merged = merge_user_answers_into_arguments(normalized, raw_answers)
    answers_by_id = merged["answers"]
    answer_records = [
        {
            "question_id": question["question_id"],
            "question": question["question"],
            "answer": answers_by_id[question["question_id"]],
            **(
                {"skipped": True}
                if answers_by_id[question["question_id"]]
                == ASK_USER_QUESTION_SKIPPED_ANSWER
                else {}
            ),
        }
        for question in merged["questions"]
    ]
    # Keep the human-readable text-keyed map in provider output for backward
    # compatibility and model comprehension. UI/durable state use answers_by_id.
    answers = {record["question"]: record["answer"] for record in answer_records}
    skipped_question_ids = [
        record["question_id"] for record in answer_records if record.get("skipped")
    ]
    summary = (
        "User explicitly skipped the clarification prompt"
        if skipped_question_ids
        else "User answered the clarification"
    )
    return {
        "kind": "ask_user_question_result",
        "questions": merged["questions"],
        "answers": answers,
        "answers_by_id": answers_by_id,
        "answer_records": answer_records,
        "instruction": (
            "Apply these answers to the pending user request and continue it. "
            "This result only records clarification answers; it does not create "
            "a proposal, approve one, or change ledger data. For an unfinished "
            "action, call its tool before reporting it prepared or completed."
        ),
        **(
            {
                "skipped_question_ids": skipped_question_ids,
                "instruction": (
                    "Treat these questions as explicitly skipped. Continue without "
                    "asking them again; never interpret a skip as an answer or "
                    "permission to guess a required field. Complete only actions "
                    "whose inputs are known, and state what remains unresolved. "
                    "This clarification did not create or approve a proposal."
                ),
            }
            if skipped_question_ids
            else {}
        ),
        **({"request_id": merged["request_id"]} if "request_id" in merged else {}),
        **({"annotations": merged["annotations"]} if "annotations" in merged else {}),
        "summary": summary,
    }
