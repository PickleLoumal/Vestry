"""Structured multi-choice clarification tool (Claude-style AskUserQuestion pattern)."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from vestry.ledger.tag_query import (
    CANONICAL_BUSINESS_TAGS,
    CANONICAL_LEDGER_TAGS,
    long_business_tag_label,
)

ASK_USER_QUESTION_TOOL_NAME = "ask_user_question"
ASK_USER_QUESTION_SKIPPED_ANSWER = "__vestry_skipped__"

_QUESTION_MARK_RE = re.compile(r"[?？]")
_AMOUNT_TOKEN_RE = re.compile(r"(?<![\d.])(?:\d+\.\d+|\d{2,6})(?![\d.])")
_COMMA_SEPARATED_AMOUNTS_RE = re.compile(
    r"(?<![\d.])(?:\d+\.\d+|\d{2,6})(?![\d.])\s*[,，]\s*(?<![\d.])(?:\d+\.\d+|\d{2,6})(?![\d.])",
)
_PARENTHETICAL_AMOUNT_LIST_RE = re.compile(
    r"[（(][^)）]*\d[^)）]*[,，、][^)）]*\d[^)）]*[)）]",
)
_AMOUNT_ENUMERATION_CUE_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"这些消费|这些开支|这些账单|这些花费"),
    re.compile(
        r"\bthese\s+(?:charges|spends|expenses|transactions|purchases)\b",
        re.IGNORECASE,
    ),
)
_PAIRWISE_MARKER_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bvs\b", re.IGNORECASE),
    re.compile(r"\bversus\b", re.IGNORECASE),
    re.compile(r"\bor\b", re.IGNORECASE),
    re.compile(r"\beither\b", re.IGNORECASE),
)
_PAIRWISE_MARKER_SUBSTRINGS: tuple[str, ...] = ("还是", "或者", "亦或")
_QUESTION_DIMENSIONS: dict[str, tuple[str, ...]] = {
    "account": ("account", "accounts", "账户", "帐户", "bank account", "credit card"),
    "category": ("category", "categories", "分类", "类别"),
    "amount": ("amount", "金额", "数额"),
    "date": ("date", "日期", "哪天", "何时", "什么时候"),
    "merchant": ("merchant", "payee", "商户", "商家", "收款方"),
    "tag": ("tag", "tags", "标签", "memo", "备注", "note"),
}
_RECOMMENDED_SUFFIX_RE = re.compile(r"\s*\(recommended\)\s*$", re.IGNORECASE)
_ALL_BUSINESS_TAG_LABELS = frozenset(CANONICAL_BUSINESS_TAGS) | frozenset(CANONICAL_LEDGER_TAGS)
_COMPOUND_DECISION_ERROR = (
    "Each question must ask exactly one decision; "
    "split compound clarifications into separate questions"
)
_AMOUNT_ENUMERATION_ERROR = (
    "Each question must ask about one amount or line-item choice only; "
    "split bundled enumerations into separate questions, "
    "or use a true A-vs-B comparison"
)


def _has_pairwise_marker(lowered: str) -> bool:
    if any(marker in lowered for marker in _PAIRWISE_MARKER_SUBSTRINGS):
        return True
    return any(rx.search(lowered) for rx in _PAIRWISE_MARKER_RES)


def _has_bundled_amount_enumeration(qtext: str, lowered: str) -> bool:
    """True only for enumerated spend/amount lists — not contextual dual numbers."""
    amount_hits = _AMOUNT_TOKEN_RE.findall(qtext)
    if len(amount_hits) < 2 or _has_pairwise_marker(lowered):
        return False
    if _COMMA_SEPARATED_AMOUNTS_RE.search(qtext):
        return True
    if "、" in qtext:
        return True
    if _PARENTHETICAL_AMOUNT_LIST_RE.search(qtext):
        return True
    return any(rx.search(qtext) for rx in _AMOUNT_ENUMERATION_CUE_RES)


def _validate_atomic_question_text(qtext: str) -> None:
    question_mark_count = len(_QUESTION_MARK_RE.findall(qtext))
    if question_mark_count > 1:
        raise ValueError(_COMPOUND_DECISION_ERROR)

    lowered = qtext.casefold()
    if _has_bundled_amount_enumeration(qtext, lowered):
        raise ValueError(_AMOUNT_ENUMERATION_ERROR)

    matched_dimensions = {
        dimension
        for dimension, keywords in _QUESTION_DIMENSIONS.items()
        if any(keyword in lowered for keyword in keywords)
    }
    if len(matched_dimensions) > 1:
        raise ValueError(_COMPOUND_DECISION_ERROR)


def _is_category_question(header: str, question: str) -> bool:
    lowered = f"{header} {question}".casefold()
    return any(keyword in lowered for keyword in _QUESTION_DIMENSIONS["category"])


def _base_option_label(label: str) -> str:
    return _RECOMMENDED_SUFFIX_RE.sub("", label).strip()


def _validate_option_semantics(*, header: str, question: str, label: str) -> None:
    if not _is_category_question(header, question):
        return
    base_label = _base_option_label(label)
    canonical_label = long_business_tag_label(base_label)
    if base_label in _ALL_BUSINESS_TAG_LABELS or canonical_label in CANONICAL_LEDGER_TAGS:
        raise ValueError(
            "Category questions must not use budget tags as category options",
        )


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
        raise ValueError("ask_user_question request_id must be a non-empty string")
    normalized = candidate.strip()
    if len(normalized) > 512:
        raise ValueError("ask_user_question request_id is too long")
    return normalized


def _normalize_questions(
    raw: object,
    *,
    request_id: str | None,
) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        raise ValueError("ask_user_question requires a non-empty questions array")
    seen_q: set[str] = set()
    out: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError("Each question must be an object")
        qtext = str(item.get("question", "")).strip()
        if not qtext:
            raise ValueError("Each question must have non-empty question text")
        _validate_atomic_question_text(qtext)
        if qtext in seen_q:
            raise ValueError("Question texts must be unique")
        seen_q.add(qtext)
        header = str(item.get("header", "")).strip()
        if not header:
            raise ValueError("Each question must have a non-empty header")
        multi = bool(item.get("multiSelect", False))
        opts_raw = item.get("options")
        if not isinstance(opts_raw, list) or len(opts_raw) < 2:
            raise ValueError("Each question needs at least 2 options")
        labels: set[str] = set()
        options: list[dict[str, str]] = []
        for opt in opts_raw:
            if not isinstance(opt, dict):
                raise ValueError("Each option must be an object")
            label = str(opt.get("label", "")).strip()
            desc = str(opt.get("description", "")).strip()
            preview = opt.get("preview")
            if not label:
                raise ValueError("Each option needs a non-empty label")
            _validate_option_semantics(header=header, question=qtext, label=label)
            if label in labels:
                raise ValueError("Option labels must be unique within a question")
            labels.add(label)
            option_payload: dict[str, str] = {"label": label, "description": desc}
            if isinstance(preview, str):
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
        else:
            if raw_answer not in labels and not raw_answer.strip():
                raise ValueError(f"Empty or invalid answer for: {qtext!r}")
            # If not a known label, treat as UI "Other" free-text (non-empty).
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
        else "Processing User's answer"
    )
    return {
        "kind": "ask_user_question_result",
        "questions": merged["questions"],
        "answers": answers,
        "answers_by_id": answers_by_id,
        "answer_records": answer_records,
        **(
            {
                "skipped_question_ids": skipped_question_ids,
                "instruction": (
                    "Treat these questions as explicitly skipped. Continue without "
                    "asking them again; never interpret a skip as a missing answer."
                ),
            }
            if skipped_question_ids
            else {}
        ),
        **({"request_id": merged["request_id"]} if "request_id" in merged else {}),
        **({"annotations": merged["annotations"]} if "annotations" in merged else {}),
        "summary": summary,
    }
