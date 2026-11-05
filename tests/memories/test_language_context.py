from vestry.memories import wiki
from vestry.memories.config import MemoryConfig
from vestry.memories.service import Memories


def test_language_context_reads_current_actor_knowledge_and_respects_controls(tmp_path):
    service = Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )
    root = service.files("alice").root
    page = wiki.save_page(
        root,
        wiki.WikiWrite(
            title="称呼与语言",
            summary="交流偏好",
            group="preferences",
            body="用户要求中文回复。",
        ),
    )
    travel = wiki.save_page(
        root,
        wiki.WikiWrite(
            title="Travel",
            summary="Holiday plans",
            group="travel",
            body="Norway",
        ),
    )
    assert service.language_context("alice") == [
        {"title": page.title, "text": page.body}
    ]
    assert service.language_context("bob") == []
    control = wiki.read_control(root)
    control["preferences"] = {"use_in_answers": False, "learn_from_conversations": True}
    wiki.write_control(root, control)
    assert service.language_context("alice") == []
    control["preferences"]["use_in_answers"] = True
    wiki.write_control(root, control)
    wiki.delete_page(root, page.id)
    assert service.language_context("alice") == [
        {"title": travel.title, "text": travel.summary}
    ]


def test_language_context_uses_chinese_memory_without_a_language_page(tmp_path):
    service = Memories(
        root=tmp_path, runtime=None, control=None, providers=None, config=MemoryConfig()
    )
    wiki.save_page(
        service.files("alice").root,
        wiki.WikiWrite(
            title="工作安排",
            summary="用户计划在家办公。",
            group="work",
            body="其他工作细节不需要传给洞察语言上下文。",
        ),
    )
    assert service.language_context("alice") == [
        {"title": "工作安排", "text": "用户计划在家办公。"}
    ]
    assert service.language_context("bob") == []
