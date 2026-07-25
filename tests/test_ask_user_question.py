"""Unit tests for ask_user_question tool argument normalization and merge."""

from __future__ import annotations

import pytest

from vestry.orchestrator.ask_user_question import (
    ASK_USER_QUESTION_SKIPPED_ANSWER,
    ask_user_question_handler,
    merge_user_answers_into_arguments,
    normalize_ask_user_question_arguments,
)


def _sample_questions_arg() -> dict:
    return {
        "questions": [
            {
                "header": "Account",
                "question": "Which account?",
                "multiSelect": False,
                "options": [
                    {"label": "A", "description": "First"},
                    {"label": "B", "description": "Second"},
                ],
            }
        ]
    }


def test_normalize_strips_and_requires_shape() -> None:
    normalized = normalize_ask_user_question_arguments(
        _sample_questions_arg(),
        request_id="call-question-1",
    )
    assert normalized["questions"][0]["question"] == "Which account?"
    assert normalized["request_id"] == "call-question-1"
    assert normalized["questions"][0]["question_id"].startswith("question_")
    assert "answers" not in normalized

    with pytest.raises(ValueError, match="non-empty questions array"):
        normalize_ask_user_question_arguments({"questions": []})


def test_normalize_assigns_stable_question_ids_scoped_to_request() -> None:
    first = normalize_ask_user_question_arguments(
        _sample_questions_arg(),
        request_id="call-question-1",
    )
    replay = normalize_ask_user_question_arguments(first)
    other_request = normalize_ask_user_question_arguments(
        _sample_questions_arg(),
        request_id="call-question-2",
    )

    assert replay == first
    assert (
        other_request["questions"][0]["question_id"]
        != first["questions"][0]["question_id"]
    )


def test_merge_requires_all_questions_and_valid_options() -> None:
    base = _sample_questions_arg()
    with pytest.raises(ValueError, match="answers are required"):
        merge_user_answers_into_arguments(base, {})

    with pytest.raises(ValueError, match="Empty answer"):
        merge_user_answers_into_arguments(base, {"Which account?": ""})

    with pytest.raises(ValueError, match="Unknown question"):
        merge_user_answers_into_arguments(base, {"Which account?": "A", "Other?": "x"})

    normalized = normalize_ask_user_question_arguments(
        base,
        request_id="call-question-1",
    )
    question_id = normalized["questions"][0]["question_id"]
    merged = merge_user_answers_into_arguments(normalized, {question_id: "A"})
    assert merged["answers"] == {question_id: "A"}

    legacy_merged = merge_user_answers_into_arguments(base, {"Which account?": "A"})
    legacy_question_id = legacy_merged["questions"][0]["question_id"]
    assert legacy_merged["answers"] == {legacy_question_id: "A"}


def test_merge_allows_free_text_for_single_select_other() -> None:
    base = _sample_questions_arg()
    merged = merge_user_answers_into_arguments(
        base,
        {"Which account?": "Custom corp card"},
    )
    question_id = merged["questions"][0]["question_id"]
    assert merged["answers"][question_id] == "Custom corp card"


@pytest.mark.asyncio
async def test_skip_is_an_explicit_answer_that_must_not_be_reasked() -> None:
    args = merge_user_answers_into_arguments(
        _sample_questions_arg(),
        {"Which account?": ASK_USER_QUESTION_SKIPPED_ANSWER},
    )

    out = await ask_user_question_handler(args)

    question_id = out["questions"][0]["question_id"]
    assert out["answers_by_id"] == {
        question_id: ASK_USER_QUESTION_SKIPPED_ANSWER,
    }
    assert out["skipped_question_ids"] == [question_id]
    assert "without asking them again" in out["instruction"]


def test_normalize_rejects_compound_question_text() -> None:
    with pytest.raises(ValueError, match="exactly one decision"):
        normalize_ask_user_question_arguments(
            {
                "questions": [
                    {
                        "header": "Txn 1",
                        "question": (
                            "吃饭105用了哪个账户支付？类别建议用「餐饮」合适吗？"
                        ),
                        "multiSelect": False,
                        "options": [
                            {"label": "汇财金卡(7486)", "description": "之前类似金额"},
                            {"label": "汇丰One(3197)", "description": "常用信用卡"},
                        ],
                    }
                ]
            }
        )


def test_normalize_rejects_bundled_multi_transaction_question() -> None:
    with pytest.raises(ValueError, match="one amount or line-item choice"):
        normalize_ask_user_question_arguments(
            {
                "questions": [
                    {
                        "header": "支付账户",
                        "question": (
                            "这些消费（吃饭105、下午茶120、中环喝酒300）主要是用哪个账户支付的？"
                        ),
                        "multiSelect": False,
                        "options": [
                            {"label": "汇丰One(3197)", "description": "常用信用卡"},
                            {"label": "现金 / 港纸", "description": "现金支付"},
                        ],
                    }
                ]
            }
        )


def test_normalize_rejects_comma_separated_amount_bundles() -> None:
    with pytest.raises(ValueError, match="one amount or line-item choice"):
        normalize_ask_user_question_arguments(
            {
                "questions": [
                    {
                        "header": "支付账户",
                        "question": "These charges (105, 120, 300) were paid from which account?",
                        "multiSelect": False,
                        "options": [
                            {"label": "Checking", "description": "Main"},
                            {"label": "Cash", "description": "Cash"},
                        ],
                    }
                ]
            }
        )


def test_normalize_allows_pairwise_amount_question() -> None:
    normalized = normalize_ask_user_question_arguments(
        {
            "questions": [
                {
                    "header": "金额",
                    "question": "这笔消费更像是 HKD 105 还是 HKD 120？",
                    "multiSelect": False,
                    "options": [
                        {"label": "HKD 105", "description": "较低金额"},
                        {"label": "HKD 120", "description": "较高金额"},
                    ],
                }
            ]
        }
    )
    assert normalized["questions"][0]["question"].startswith("这笔消费更像是")


def test_normalize_allows_budget_goal_with_contextual_amounts() -> None:
    normalized = normalize_ask_user_question_arguments(
        {
            "questions": [
                {
                    "header": "Goal",
                    "question": (
                        "基于月均收入 50000 和当前预算 20000，这次调整的首要目标是什么？"
                    ),
                    "multiSelect": False,
                    "options": [
                        {"label": "控制支出 (Recommended)", "description": "压支出"},
                        {"label": "提高储蓄", "description": "抬储蓄率"},
                    ],
                }
            ]
        }
    )
    assert "首要目标" in normalized["questions"][0]["question"]


def test_normalize_rejects_budget_tags_as_category_options() -> None:
    with pytest.raises(ValueError, match="budget tags as category options"):
        normalize_ask_user_question_arguments(
            {
                "questions": [
                    {
                        "header": "Category",
                        "question": "洗衣服25这笔的类别是什么？",
                        "multiSelect": False,
                        "options": [
                            {"label": "购物 / 生活 (Recommended)", "description": "洗衣等生活日常开支"},
                            {"label": "固定支出", "description": "较固定的生活费用"},
                        ],
                    }
                ]
            }
        )


def test_merge_multi_select_comma_separated_labels() -> None:
    arg = {
        "questions": [
            {
                "header": "Tags",
                "question": "Pick tags",
                "multiSelect": True,
                "options": [
                    {"label": "food", "description": ""},
                    {"label": "travel", "description": ""},
                ],
            }
        ]
    }
    merged = merge_user_answers_into_arguments(arg, {"Pick tags": "food, travel"})
    question_id = merged["questions"][0]["question_id"]
    assert merged["answers"] == {question_id: "food, travel"}

    skipped = merge_user_answers_into_arguments(
        arg,
        {"Pick tags": ASK_USER_QUESTION_SKIPPED_ANSWER},
    )
    assert skipped["answers"] == {
        skipped["questions"][0]["question_id"]: ASK_USER_QUESTION_SKIPPED_ANSWER,
    }

    with pytest.raises(ValueError, match="Invalid option"):
        merge_user_answers_into_arguments(arg, {"Pick tags": "food, bogus"})


@pytest.mark.asyncio
async def test_handler_requires_answers() -> None:
    with pytest.raises(ValueError, match="without answers"):
        await ask_user_question_handler(_sample_questions_arg())


@pytest.mark.asyncio
async def test_handler_returns_summary() -> None:
    args = merge_user_answers_into_arguments(
        _sample_questions_arg(),
        {"Which account?": "B"},
    )
    out = await ask_user_question_handler(args)
    assert out["kind"] == "ask_user_question_result"
    assert out["answers"] == {"Which account?": "B"}
    question_id = out["questions"][0]["question_id"]
    assert out["answers_by_id"] == {question_id: "B"}
    assert out["answer_records"] == [
        {
            "question_id": question_id,
            "question": "Which account?",
            "answer": "B",
        }
    ]
    assert out["summary"] == "Processing User's answer"
