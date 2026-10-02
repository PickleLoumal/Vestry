"""V2 memory citations and usage identities (without the retired thread_ids alias)."""

from pydantic import BaseModel, ConfigDict
import re
from uuid import UUID


class MemoryCitationEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    path: str
    line_start: int
    line_end: int
    note: str


class MemoryCitation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    entries: list[MemoryCitationEntry]
    rollout_ids: list[str]

    def thread_ids(self) -> list[str]:
        result = []
        for identifier in self.rollout_ids:
            try:
                result.append(str(UUID(identifier)))
            except ValueError:
                continue
        return result


def _block(text: str, name: str) -> str | None:
    _, found, suffix = text.partition(f"<{name}>")
    body, closed, _ = suffix.partition(f"</{name}>")
    return body if found and closed else None


def parse_citations(blocks: list[str]) -> MemoryCitation | None:
    entries, ids = [], []
    for block in blocks:
        for line in (_block(block, "citation_entries") or "").splitlines():
            try:
                location, note = line.strip().rsplit("|note=[", 1)
                if not note.endswith("]"):
                    continue
                path, lines = location.rsplit(":", 1)
                start, end = lines.split("-", 1)
                if not all(re.fullmatch(r"\+?[0-9]+", part.strip()) for part in (start, end)):
                    continue
                start, end = int(start.strip()), int(end.strip())
                if not (0 <= start <= 2**32 - 1 and 0 <= end <= 2**32 - 1):
                    continue
                entries.append(MemoryCitationEntry(path=path.strip(), line_start=start, line_end=end, note=note[:-1].strip()))
            except ValueError:
                continue
        for line in (_block(block, "rollout_ids") or "").splitlines():
            identifier = line.strip()
            if identifier and identifier not in ids:
                ids.append(identifier)
    return MemoryCitation(entries=entries, rollout_ids=ids) if entries or ids else None


def split_citation(text: str) -> tuple[str, MemoryCitation | None]:
    visible, blocks = [], []
    while "<oai-mem-citation>" in text:
        prefix, _, rest = text.partition("<oai-mem-citation>")
        block, closed, suffix = rest.partition("</oai-mem-citation>")
        visible.append(prefix)
        if not closed:
            # An incomplete metadata block is not visible assistant text.
            text = ""
            break
        blocks.append(block)
        text = suffix
    visible.append(text)
    return "".join(visible), parse_citations(blocks)


def visible_stream_text(text: str, *, completed: bool = False) -> str:
    visible, _ = split_citation(text)
    if not completed:
        opener = "<oai-mem-citation>"
        for length in range(min(len(opener) - 1, len(visible)), 0, -1):
            if visible.endswith(opener[:length]):
                return visible[:-length]
    return visible
