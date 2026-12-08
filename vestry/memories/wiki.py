"""A maintained, cited Markdown wiki; derived indexes never own knowledge."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .local import LocalMemories
from .prompts import render

ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}/[a-z0-9][a-z0-9-]{0,79}$")
LINK = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
CITE = re.compile(r"\[cite:(\d+)\]")
CONTROL = ".knowledge-control.json"


def passage_text(path: str, text: str) -> str:
    """Expose a wiki passage without references scoped to the stored page."""
    return CITE.sub("", text) if path.startswith("knowledge/") else text


class WikiSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    label: str = Field(min_length=1, max_length=200)


class WikiMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=ID.pattern)
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(min_length=1, max_length=300)
    aliases: list[str] = Field(default_factory=list, max_length=20)
    sources: list[WikiSource] = Field(default_factory=list, max_length=100)


class WikiPage(WikiMetadata):
    body: str
    updated_at: str
    links: list[str] = Field(default_factory=list)
    backlinks: list[str] = Field(default_factory=list)


class WikiWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(min_length=1, max_length=300)
    group: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")
    body: str = Field(min_length=1, max_length=40000)
    aliases: list[str] = Field(default_factory=list, max_length=20)


class WikiOrganization(BaseModel):
    id: str
    progress: int | None = Field(
        default=None,
        ge=0,
        le=100,
        description="Measured completion percentage; null when total work is unknown.",
    )
    stage: Literal[
        "queued",
        "preparing",
        "organizing",
        "reviewing",
        "publishing",
        "completed",
        "failed",
        "cancelled",
    ] = "queued"
    detail: str | None = None
    commentary: str | None = Field(
        default=None,
        description="Latest public progress sentence emitted by the model.",
    )
    started_at: float | None = None
    updated_at: float | None = None
    model_responses: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    updated_topics: list[str] = Field(default_factory=list)
    failed_topics: dict[str, str] = Field(default_factory=dict)


class WikiRevisionReference(WikiSource):
    citation: int = Field(ge=1)
    added: bool = False


class WikiTopicChange(BaseModel):
    id: str
    title: str
    kind: Literal["added", "updated", "deleted"]
    diff: str
    sources_added: int = 0
    sources_removed: int = 0
    references: list[WikiRevisionReference] = Field(default_factory=list)
    body_before: str | None = None
    sources_before: list[WikiSource] = Field(default_factory=list)
    body_after: str | None = None
    sources_after: list[WikiSource] = Field(default_factory=list)


class WikiPageEdit(WikiPage):
    """Published edit evidence retained with the tool result, not model context."""

    changes: list[WikiTopicChange] = Field(default_factory=list)
    citation: WikiSource


class WikiDeleteOutput(BaseModel):
    id: str
    title: str
    changes: list[WikiTopicChange] = Field(default_factory=list)


class WikiOrganizationHistory(WikiOrganization):
    origin: Literal["organization", "published_revision"] = "organization"
    started_at: float
    updated_at: float
    changes: list[WikiTopicChange] = Field(default_factory=list)


class WikiCatalog(BaseModel):
    pages: list[WikiPage]
    state: Literal[
        "empty", "ready", "waiting", "updating", "failed", "migration_needed"
    ]
    updated_at: str | None = None
    learn_from_conversations: bool = True
    use_in_answers: bool = True
    organization: WikiOrganization | None = None


class WikiPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    learn_from_conversations: bool
    use_in_answers: bool


def preferences(root: Path) -> WikiPreferences:
    return WikiPreferences(
        **read_control(root).get(
            "preferences",
            {
                "learn_from_conversations": True,
                "use_in_answers": True,
            },
        )
    )


class WikiSaveArguments(WikiWrite):
    body: str = Field(
        min_length=1, max_length=40000, description=render("content.md").strip()
    )
    page_id: str | None = Field(default=None, pattern=ID.pattern)


class WikiDeleteArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page_id: str = Field(pattern=ID.pattern)


class WikiConflict(ValueError):
    pass


def read_control(root: Path) -> dict:
    path = root / CONTROL
    return json.loads(path.read_text()) if path.exists() else {"deleted": {}}


def write_control(root: Path, control: dict) -> None:
    (root / CONTROL).write_text(
        json.dumps(control, ensure_ascii=False, indent=2) + "\n"
    )


def page_path(root: Path, page_id: str) -> Path:
    if not ID.fullmatch(page_id):
        raise ValueError("invalid knowledge page id")
    return LocalMemories(root).scoped_path(f"knowledge/{page_id}.md")


def encode_page(meta: WikiMetadata, body: str) -> str:
    return "---\n" + meta.model_dump_json(indent=2) + "\n---\n\n" + body.strip() + "\n"


def decode_page(text: str) -> tuple[WikiMetadata, str]:
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        raise ValueError("knowledge page needs JSON front matter")
    header, body = text[4:].split("\n---\n", 1)
    meta = WikiMetadata.model_validate_json(header)
    if not body.strip():
        raise ValueError("knowledge page cannot be empty")
    return meta, body.strip()


def page_source(root: Path, page_id: str) -> WikiSource:
    """Citation coordinates from the exact saved document, not a later lookup."""
    content = page_path(root, page_id).read_text()
    metadata, _ = decode_page(content)
    lines = content.splitlines()
    first = lines.index("---", 1) + 1
    while first < len(lines) and not lines[first].strip():
        first += 1
    return WikiSource(
        path=f"knowledge/{page_id}.md",
        line_start=first + 1,
        line_end=len(lines),
        label=metadata.title,
    )


def pages(root: Path, *, errors: dict[str, str] | None = None) -> list[WikiPage]:
    control = read_control(root)
    result = []
    from .publication import topic_documents

    for relative, text, modified_at in topic_documents(root):
        try:
            meta, body = decode_page(text)
            if relative != f"knowledge/{meta.id}.md":
                raise ValueError("knowledge page id does not match its path")
        except ValueError as exc:
            if errors is None:
                raise
            errors[relative.removeprefix("knowledge/").removesuffix(".md")] = str(exc)
            continue
        if meta.id in control["deleted"]:
            continue
        result.append(
            WikiPage(
                **meta.model_dump(),
                body=body,
                updated_at=datetime.fromtimestamp(modified_at, UTC).isoformat(),
                links=sorted({match[0] for match in LINK.findall(body)}),
            )
        )
    ids = {item.id for item in result}
    for page in result:
        # Related topics may publish later; citations carry factual support.
        page.links = sorted(set(page.links) & ids)
        page.backlinks = sorted(other.id for other in result if page.id in other.links)
    return result


def page(root: Path, page_id: str) -> WikiPage:
    page_path(root, page_id)
    for item in pages(root):
        if item.id == page_id:
            return item
    raise FileNotFoundError(
        f"Knowledge page {page_id!r} does not exist. "
        "List knowledge/ to find its current ID, or omit page_id to create "
        "a new topic. No changes were published."
    )


def _name_key(value: str) -> str:
    return "".join(c for c in value.casefold() if c.isalnum())


def enforce_controls(root: Path, before: dict) -> None:
    """Keep the deletion log authoritative across background updates."""
    write_control(root, before)
    blocked_names = {
        (page_id.split("/")[0], _name_key(name))
        for page_id, entry in before["deleted"].items()
        for name in entry["names"]
    }
    from .publication import topic_documents

    for relative, text, _ in topic_documents(root):
        page_id = relative.removeprefix("knowledge/").removesuffix(".md")
        if page_id in before["deleted"]:
            LocalMemories(root).scoped_path(relative).unlink()
            continue
        try:
            meta, _ = decode_page(text)
        except ValueError:
            # The per-page reader reports malformed drafts for focused repair.
            continue
        if meta.id in before["deleted"] or any(
            (meta.id.split("/")[0], _name_key(name)) in blocked_names
            for name in [meta.title, *meta.aliases]
        ):
            LocalMemories(root).scoped_path(relative).unlink()


def validate_wiki(root: Path, changed_ids: set[str] | None = None) -> None:
    errors = {} if changed_ids is not None else None
    items = pages(root, errors=errors)
    if errors and (invalid := changed_ids & errors.keys()):
        raise ValueError("; ".join(f"{key}: {errors[key]}" for key in sorted(invalid)))
    names: dict[tuple[str, str], list[str]] = {}
    for item in items:
        key = (item.id.split("/")[0], _name_key(item.title))
        names.setdefault(key, []).append(item.id)
    for item in items:
        if changed_ids is not None and item.id not in changed_ids:
            continue
        key = (item.id.split("/")[0], _name_key(item.title))
        if len(names[key]) > 1:
            raise ValueError(f"duplicate knowledge topic: {item.title}")
        cited = {int(n) for n in CITE.findall(item.body)}
        if cited - set(range(1, len(item.sources) + 1)):
            raise ValueError(f"unresolved citation in {item.id}")
        if not item.sources or not cited:
            raise ValueError(f"generated page requires evidence: {item.id}")
        for source in item.sources:
            if not source.path.startswith(
                ("sessions/", "extensions/ad_hoc/notes/", "notes/user/")
            ):
                raise ValueError("page sources must reference original evidence")
            path = LocalMemories(root).scoped_path(source.path)
            if not path.is_file() or not source.line_start <= source.line_end <= len(
                path.read_text().splitlines()
            ):
                raise ValueError(f"unresolved evidence in {item.id}")


def rebuild_index(root: Path) -> None:
    items = pages(root)
    lines = [
        "# Knowledge index",
        "",
        (
            "Open only the pages relevant to the current question. "
            "Follow links and citations when needed."
        ),
        "",
    ]
    for group in sorted({p.id.split("/")[0] for p in items}):
        lines += [f"## {group.title()}", ""]
        lines += [
            f"- [{p.title}](knowledge/{p.id}.md) — {p.summary}"
            for p in items
            if p.id.startswith(group + "/")
        ]
        lines.append("")
    (root / "memory_summary.md").write_text("\n".join(lines))


def save_page(root: Path, request: WikiWrite, page_id: str | None = None) -> WikiPage:
    existing = page(root, page_id) if page_id else None
    if existing and not page_id.startswith(request.group + "/"):
        page_id = request.group + "/" + existing.id.split("/", 1)[1]
        if page_path(root, page_id).exists():
            raise WikiConflict("This topic already exists in the destination group.")
    if page_id is None:
        slug = re.sub(r"[^a-z0-9]+", "-", request.title.lower()).strip("-")[:60]
        if not slug:
            slug = "topic-" + uuid4().hex[:12]
        page_id = f"{request.group}/{slug}"
        if page_path(root, page_id).exists():
            raise WikiConflict("This topic already exists. Edit the existing page.")
    meta = WikiMetadata(
        id=page_id,
        title=request.title.strip(),
        summary=request.summary.strip(),
        aliases=request.aliases,
        sources=existing.sources if existing else [],
    )
    control = read_control(root)
    # An explicit save supersedes an earlier forget request. Background writers
    # still pass through enforce_controls and cannot recreate forgotten topics.
    for old_id, entry in list(control["deleted"].items()):
        if old_id == page_id or (
            old_id.split("/")[0] == request.group
            and _name_key(request.title) in {_name_key(n) for n in entry["names"]}
        ):
            del control["deleted"][old_id]
    # A direct edit is original evidence too, so it can evolve with later facts.
    source_name = datetime.now(UTC).strftime("%Y-%m-%dT%H-%M-%S-%f")
    source_path = f"notes/user/{source_name}.md"
    original = f"# {request.title}\n\n{request.body.strip()}\n"
    evidence = root / source_path
    evidence.parent.mkdir(parents=True, exist_ok=True)
    evidence.write_text(original)
    meta.sources.append(
        WikiSource(
            path=source_path,
            line_start=1,
            line_end=len(original.splitlines()),
            label="Edited by you",
        )
    )
    text = encode_page(meta, request.body + f"\n\n[cite:{len(meta.sources)}]")
    target = page_path(root, page_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    if existing and page_id != existing.id:
        page_path(root, existing.id).unlink()
        for item in pages(root):
            if existing.id in {match[0] for match in LINK.findall(item.body)}:
                meta, body = decode_page(page_path(root, item.id).read_text())
                body = LINK.sub(
                    lambda m: f"[[{page_id}|{m[2] or request.title}]]"
                    if m[1] == existing.id
                    else m[0],
                    body,
                )
                page_path(root, item.id).write_text(encode_page(meta, body))
    write_control(root, control)
    rebuild_index(root)
    return page(root, page_id)


class WikiRestore(BaseModel):
    page: WikiPage
    references: dict[str, tuple[str, str]] = Field(default_factory=dict)


class WikiDeletedEdit(WikiRestore):
    changes: list[WikiTopicChange] = Field(default_factory=list)


class WikiDeletion(BaseModel):
    status: Literal["deleted"] = "deleted"
    undo: WikiRestore


def restore_page(root: Path, snapshot: WikiRestore) -> WikiPage:
    target = page_path(root, snapshot.page.id)
    if target.exists():
        raise WikiConflict("This topic already exists. Undo would overwrite it.")
    control = read_control(root)
    if snapshot.page.id not in control["deleted"]:
        raise WikiConflict("This topic is no longer deleted.")
    meta = WikiMetadata(
        **snapshot.page.model_dump(include=set(WikiMetadata.model_fields))
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(encode_page(meta, snapshot.page.body))
    del control["deleted"][snapshot.page.id]
    write_control(root, control)
    for reference_id, (before, after) in snapshot.references.items():
        path = page_path(root, reference_id)
        if path.exists() and path.read_text() == after:
            path.write_text(before)
    rebuild_index(root)
    return page(root, snapshot.page.id)


def delete_page(root: Path, page_id: str) -> WikiRestore:
    existing = page(root, page_id)
    snapshot = WikiRestore(page=existing)
    control = read_control(root)
    control["deleted"][page_id] = {
        "names": [existing.title, *existing.aliases],
        "deleted_at": datetime.now(UTC).isoformat(),
    }
    page_path(root, page_id).unlink()
    write_control(root, control)
    # Turn references into plain prose without changing the linked knowledge.
    for item in pages(root):
        if page_id in {match[0] for match in LINK.findall(item.body)}:
            path = page_path(root, item.id)
            before = path.read_text()
            meta, body = decode_page(before)
            body = LINK.sub(
                lambda m: (m[2] or existing.title) if m[1] == page_id else m[0], body
            )
            text = encode_page(meta, body)
            snapshot.references[item.id] = (before, text)
            path.write_text(text)
    rebuild_index(root)
    return snapshot
