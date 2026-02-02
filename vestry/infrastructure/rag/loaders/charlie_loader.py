"""
Charlie knowledge loader for rag_knowledge.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from vestry.infrastructure.rag.knowledge_store import KnowledgeStore
from vestry.infrastructure.rag.models import KnowledgeEntry
from vestry.logging import get_logger

logger = get_logger(__name__)

_HEADING_RE = re.compile(r"^(#{2,3})\s+(.*)$")
_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "by",
    "for",
    "from",
    "in",
    "is",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
}


@dataclass
class _Section:
    title: str
    content: str
    section: str | None
    subsection: str | None


def _strip_front_matter(lines: list[str]) -> list[str]:
    if not lines:
        return lines
    if lines[0].strip() != "---":
        return lines
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            return lines[idx + 1 :]
    return lines


def _clean_content(lines: list[str]) -> str:
    return "\n".join(lines).strip()


def _tags_from_text(*parts: str, max_tags: int = 10) -> list[str]:
    tags: list[str] = []
    for part in parts:
        for word in re.findall(r"[A-Za-z0-9]+", part.lower()):
            if word in _STOPWORDS:
                continue
            if word not in tags:
                tags.append(word)
            if len(tags) >= max_tags:
                return tags
    return tags


def _slugify(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_") or "section"


def _extract_sections(markdown: str) -> list[_Section]:
    lines = _strip_front_matter(markdown.splitlines())

    sections: list[_Section] = []
    current_section_title: str | None = None
    current_section_lines: list[str] = []
    current_subsection_title: str | None = None
    current_subsection_lines: list[str] = []

    def flush_subsection() -> None:
        nonlocal current_subsection_title, current_subsection_lines
        content = _clean_content(current_subsection_lines)
        if current_subsection_title and content:
            sections.append(
                _Section(
                    title=current_subsection_title,
                    content=content,
                    section=current_section_title,
                    subsection=current_subsection_title,
                )
            )
        current_subsection_title = None
        current_subsection_lines = []

    def flush_section() -> None:
        nonlocal current_section_title, current_section_lines
        content = _clean_content(current_section_lines)
        if current_section_title and content:
            sections.append(
                _Section(
                    title=current_section_title,
                    content=content,
                    section=current_section_title,
                    subsection=None,
                )
            )
        current_section_title = None
        current_section_lines = []

    for line in lines:
        match = _HEADING_RE.match(line)
        if match:
            level = len(match.group(1))
            title = match.group(2).strip()
            if level == 2:
                flush_subsection()
                flush_section()
                current_section_title = title
            elif level == 3:
                flush_subsection()
                current_subsection_title = title
            continue

        if current_subsection_title:
            current_subsection_lines.append(line)
        elif current_section_title:
            current_section_lines.append(line)

    flush_subsection()
    flush_section()
    return sections


def _entry_from_section(file_name: str, section: _Section) -> KnowledgeEntry | None:
    if section.title.strip().lower() == "references":
        return None

    if section.section and section.subsection:
        display_title = f"{section.section}: {section.subsection}"
    else:
        display_title = section.title

    file_stem = Path(file_name).stem.replace("-", " ")
    tags = _tags_from_text(file_stem, display_title)

    section_slug = _slugify(section.section or section.title)
    subsection_slug = _slugify(section.subsection) if section.subsection else None
    file_slug = _slugify(Path(file_name).stem)
    entry_id = f"charlie:{file_slug}:{section_slug}"
    if subsection_slug:
        entry_id = f"{entry_id}:{subsection_slug}"

    metadata = {"file": file_name, "section": section.section or section.title}
    if section.subsection:
        metadata["subsection"] = section.subsection

    return KnowledgeEntry(
        id=entry_id,
        category="cfo",
        source="charlie",
        title=display_title,
        content=section.content,
        tags=tags,
        metadata=metadata,
    )


def build_charlie_entries(skill_dir: Path) -> list[KnowledgeEntry]:
    entries: list[KnowledgeEntry] = []
    files = [
        skill_dir / "SKILL.md",
        skill_dir / "references" / "metrics-benchmarks.md",
        skill_dir / "references" / "case-studies.md",
    ]

    for path in files:
        if not path.exists():
            logger.warning("charlie_knowledge_file_missing", path=str(path))
            continue
        content = path.read_text(encoding="utf-8")
        sections = _extract_sections(content)
        for section in sections:
            entry = _entry_from_section(path.name, section)
            if entry:
                entries.append(entry)

    return entries


def _find_charlie_dir(start: Path) -> Path:
    for parent in [start, *start.parents]:
        candidate = parent / ".agents" / "skills" / "charlie"
        if candidate.exists():
            return candidate
    raise FileNotFoundError("Could not locate .agents/skills/charlie directory.")


async def load_charlie_knowledge(store: KnowledgeStore, skill_dir: Path | None = None) -> int:
    """
    Parse Charlie CFO knowledge sources and upsert into rag_knowledge.
    """
    base_dir = skill_dir or _find_charlie_dir(Path(__file__).resolve())
    entries = build_charlie_entries(base_dir)
    if not entries:
        logger.warning("charlie_knowledge_no_entries")
        return 0

    indexed = await store.upsert(entries)
    logger.info("charlie_knowledge_indexed", count=indexed)
    return indexed


if __name__ == "__main__":
    import asyncio
    import sys

    # Add project root to path for direct script execution
    project_root = Path(__file__).resolve().parents[4]
    sys.path.insert(0, str(project_root))

    async def main():
        store = KnowledgeStore()
        await store.initialize()
        try:
            count = await load_charlie_knowledge(store)
            print(f"✅ Indexed {count} Charlie knowledge entries")
        finally:
            await store.close()

    asyncio.run(main())
