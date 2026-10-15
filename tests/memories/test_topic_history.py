import pytest

from vestry.memories.publication import topic_revision_history
from vestry.memories.workspace import _git


def test_topic_git_history_is_scoped_paginated_and_pinned(tmp_path):
    _git(tmp_path, "init")
    topic = tmp_path / "knowledge/finance/subscriptions.md"
    topic.parent.mkdir(parents=True)

    def commit(message, target=topic):
        target.write_text(message)
        _git(tmp_path, "add", ".")
        _git(tmp_path, "commit", "-m", message)

    commit("Created subscription memory")
    commit("Unrelated", topic.with_name("other.md"))
    commit("Updated subscription memory")
    commit("Another unrelated change", topic.with_name("other.md"))
    commit("Newest unrelated change", topic.with_name("other.md"))
    first = topic_revision_history(tmp_path, "finance/subscriptions", limit=1)
    assert first["items"][0]["message"] == "更新内容"
    assert first["items"][0]["author"] == "Vestry"
    assert first["items"][0]["additions"] == 1
    assert first["items"][0]["deletions"] == 1
    assert _git(tmp_path, "log", "-1", "--format=%an|%cn").strip() == b"Vestry|Vestry"
    assert first["next_offset"] == 1
    commit("New publication")
    second = topic_revision_history(
        tmp_path, "finance/subscriptions", offset=1, limit=1, head=first["head"]
    )
    assert second["items"][0]["message"] == "补充内容"
    assert second["items"][0]["additions"] == 1
    assert second["items"][0]["deletions"] == 0
    assert second["next_offset"] is None
    assert second["head"] == first["head"]
    topic.unlink()
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "Removed topic")
    assert (
        topic_revision_history(tmp_path, "finance/subscriptions")["items"][0]["message"]
        == "删减内容"
    )
    with pytest.raises(ValueError):
        topic_revision_history(tmp_path, "../private")
    with pytest.raises(ValueError):
        topic_revision_history(tmp_path, "finance/subscriptions", head="--all")


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        ("## 支付渠道\n旧卡\n", "## 支付渠道\n新卡\n", "更新「支付渠道」"),
        ("**订阅变动**\n原有\n", "**订阅变动**\n原有\n新增\n", "补充「订阅变动」"),
        ("## 原有\n内容\n", "## 原有\n内容\n## 储蓄目标\n新内容\n", "新增「储蓄目标」"),
        ("## 原有\n内容\n## 储蓄目标\n新内容\n", "## 原有\n内容\n", "删除「储蓄目标」"),
        (
            '---\n{"summary":"旧","sources":[]}\n---\n正文\n',
            '---\n{"summary":"新","sources":[]}\n---\n正文\n',
            "更新摘要",
        ),
        (
            '---\n{"sources":[]}\n---\n正文\n',
            '---\n{"sources":[{"label":"来源"}]}\n---\n正文\n',
            "调整引用来源",
        ),
        (
            "## 代码\n```\n# 假标题\na\n```\n",
            "## 代码\n```\n# 假标题\nb\n```\n",
            "更新「代码」",
        ),
        ("支付渠道\n====\n旧卡\n", "支付渠道\n====\n新卡\n", "更新「支付渠道」"),
    ],
)
def test_activity_describes_changed_sections_and_metadata(before, after, expected):
    from difflib import unified_diff

    from vestry.memories.publication import topic_diff_activity

    patch = "".join(
        unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile="a/topic.md",
            tofile="b/topic.md",
            n=10000,
        )
    )
    activity = topic_diff_activity(patch)
    assert activity["message"] == expected
    assert activity["additions"] >= 0
    assert activity["deletions"] >= 0


def test_history_cache_is_revision_scoped_and_does_not_share_mutable_results(
    tmp_path, monkeypatch,
):
    from vestry.memories import publication

    _git(tmp_path, 'init')
    path = tmp_path / 'knowledge/finance/topic.md'
    path.parent.mkdir(parents=True)
    path.write_text('first\n')
    _git(tmp_path, 'add', '.')
    _git(tmp_path, 'commit', '-m', 'first')
    calls = []
    original = publication._git

    def traced(root, *args, **kwargs):
        calls.append(args)
        return original(root, *args, **kwargs)

    monkeypatch.setattr(publication, '_git', traced)
    first = publication.topic_revision_history(tmp_path, 'finance/topic')
    first['items'][0]['message'] = 'mutated by caller'
    second = publication.topic_revision_history(tmp_path, 'finance/topic')
    assert second['items'][0]['message'] != 'mutated by caller'
    assert sum(args[0] == 'log' for args in calls) == 1
    path.write_text('second\n')
    _git(tmp_path, 'add', '.')
    _git(tmp_path, 'commit', '-m', 'second')
    latest = publication.topic_revision_history(tmp_path, 'finance/topic')
    assert latest['head'] != second['head']
    assert len(latest['items']) == 2
    assert sum(args[0] == 'log' for args in calls) == 2


def test_activity_retains_all_change_descriptions():
    from difflib import unified_diff

    from vestry.memories.publication import topic_diff_activity

    after = "".join(f"## Section {i}\nContent\n" for i in range(5))
    patch = "".join(unified_diff([], after.splitlines(keepends=True), n=10000))
    activity = topic_diff_activity(patch)
    assert len(activity["changes"]) == 5
    assert activity["changes"][-1] == "新增「Section 4」"
    assert "等 5 处" in activity["message"]
