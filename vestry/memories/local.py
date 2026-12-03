"""Port of codex-rs/ext/memories/src/local and its filesystem contracts."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .contracts import ListArguments, ReadArguments, SearchArguments


class LocalMemories:
    def __init__(self, root: Path) -> None:
        self.root = root

    def scoped_path(self, relative: str | None = None) -> Path:
        if self.root.is_symlink():
            raise ValueError("memory root must not be a symlink")
        if relative is None:
            return self.root
        path = Path(relative)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(f"path '{relative}' must stay within the memories root")
        if any(part.startswith(".") for part in path.parts):
            raise FileNotFoundError(f"path '{relative}' was not found")
        current = self.root
        for index, part in enumerate(path.parts):
            current /= part
            if current.is_symlink():
                raise ValueError(f"path '{relative}' must not be a symlink")
            if (
                current.exists()
                and index + 1 < len(path.parts)
                and not current.is_dir()
            ):
                raise ValueError(
                    f"path '{relative}' traverses a non-directory component"
                )
        from .publication import materialize

        materialize(self.root, relative)
        return current

    @staticmethod
    def _page(items: list, cursor: str | None, limit: int) -> tuple[list, str | None]:
        if cursor is not None and not re.fullmatch(r"\+?[0-9]+", cursor):
            raise ValueError(f"cursor '{cursor}' must be a non-negative integer")
        try:
            start = 0 if cursor is None else int(cursor)
        except ValueError as exc:
            raise ValueError(
                f"cursor '{cursor}' must be a non-negative integer"
            ) from exc
        if start < 0 or start > 2**64 - 1:
            raise ValueError(f"cursor '{cursor}' must be a non-negative integer")
        if start > len(items):
            raise ValueError(f"cursor '{cursor}' exceeds result count")
        end = min(start + limit, len(items))
        return items[start:end], str(end) if end < len(items) else None

    @staticmethod
    def _entries(path: Path) -> list[Path]:
        try:
            return sorted(path.iterdir())
        except FileNotFoundError:
            return []

    def list(self, args: ListArguments) -> dict[str, Any]:
        relative = args.path if args.path is not None else "knowledge"
        start = self.scoped_path(relative)
        if args.path is not None and not start.exists():
            raise FileNotFoundError(f"path '{args.path or ''}' was not found")
        paths = [start] if start.is_file() else self._entries(start)
        entries = [
            {
                "path": path.relative_to(self.root).as_posix(),
                "entry_type": "directory" if path.is_dir() else "file",
            }
            for path in paths
            if not path.name.startswith(".")
            and not path.is_symlink()
            and (path.is_dir() or path.is_file())
        ]
        if relative.rstrip("/") == "sessions":
            from .publication import progress

            # Use the update included in the published snapshot, not file mtime
            # or the conversation's creation date.
            updated = progress(self.root)["sources"]
            for entry in entries:
                stamp = updated.get(Path(entry["path"]).stem)
                entry["updated_at"] = (
                    datetime.fromtimestamp(stamp, UTC).isoformat()
                    if stamp is not None
                    else None
                )
            entries.sort(
                key=lambda entry: (
                    -updated.get(Path(entry["path"]).stem, 0),
                    entry["path"],
                )
            )
        limit = (
            2000 if args.max_results is None else max(1, min(args.max_results, 2000))
        )
        entries, cursor = self._page(entries, args.cursor, limit)
        return {
            "path": relative,
            "entries": entries,
            "next_cursor": cursor,
            "truncated": cursor is not None,
        }

    def read(self, args: ReadArguments) -> dict[str, Any]:
        path = self.scoped_path(args.path)
        if not path.exists():
            raise FileNotFoundError(f"path '{args.path}' was not found")
        if not path.is_file():
            raise ValueError(f"path '{args.path}' is not a file")
        # newline='' preserves CRLF exactly, as Rust's read_to_string does.
        with path.open(encoding="utf-8", newline="") as stream:
            text = stream.read()
        offset = args.line_offset or 1
        starts = [0, *(index + 1 for index, char in enumerate(text) if char == "\n")]
        if offset > len(starts):
            raise ValueError("line_offset exceeds file length")
        start = starts[offset - 1]
        end_index = (
            offset - 1 + args.max_lines if args.max_lines is not None else len(starts)
        )
        end = starts[end_index] if end_index < len(starts) else len(text)
        selected = text[start:end]
        title = None
        references = {}
        if args.path.startswith("knowledge/") and text.startswith(("---\n", "---\r\n")):
            from .wiki import decode_page

            try:
                document = text.replace("\r\n", "\n")
                metadata, _ = decode_page(document)
                title = metadata.title
                references["wiki_references"] = {
                    "body_start": document[: document.index("\n---\n", 4) + 5].count(
                        "\n"
                    )
                    + 1,
                    "paths": [source.path for source in metadata.sources],
                }
            except ValueError:
                pass  # Preserve raw reads of pages with invalid metadata.
        if title is None:
            heading = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
            title = heading.group(1).strip() if heading else None
        return {
            "path": args.path,
            "title": title,
            "start_line_number": offset,
            **references,
            "content": selected,
            "truncated": end < len(text),
        }

    def search(self, args: SearchArguments) -> dict[str, Any]:
        queries = [query.strip() for query in args.queries]
        if (not queries and args.role is None) or any(not query for query in queries):
            raise ValueError(
                "provide queries or a conversation role; "
                "queries cannot contain empty strings"
            )
        case_sensitive = True if args.case_sensitive is None else args.case_sensitive

        def prepare(text: str) -> str:
            text = text if case_sensitive else text.lower()
            return (
                "".join(char for char in text if char.isalnum())
                if args.normalized
                else text
            )

        prepared = [prepare(query) for query in queries]
        if any(not query for query in prepared):
            raise ValueError("queries must not be empty or contain empty strings")
        paths = args.path if isinstance(args.path, list) else [args.path or "knowledge"]
        if not paths:
            raise ValueError("path must include at least one source")
        if args.role is not None and any(
            path.rstrip("/") != "sessions" and not path.startswith("sessions/")
            for path in paths
        ):
            raise ValueError("role is only supported for sessions/ sources")
        starts = [self.scoped_path(path) for path in dict.fromkeys(paths)]
        for start in starts:
            if args.path is not None and not start.exists():
                raise FileNotFoundError(
                    f"path '{start.relative_to(self.root)}' was not found"
                )
        mode = args.match_mode.model_dump() if args.match_mode else {"type": "any"}
        pending = [start for start in starts if start.is_dir()]
        files = [start for start in starts if start.is_file()]
        while pending:
            for path in self._entries(pending.pop()):
                if path.name.startswith(".") or path.is_symlink():
                    continue
                if path.is_dir():
                    pending.append(path)
                elif path.is_file():
                    files.append(path)
        matches = []
        for path in dict.fromkeys(files):
            try:
                with path.open(encoding="utf-8", newline="") as stream:
                    text = stream.read()
            except UnicodeDecodeError:
                continue
            # Rust str::lines splits only LF/CRLF and drops one trailing empty line.
            lines = text.split("\n")
            lines = [
                line.removesuffix("\r") if index < len(lines) - 1 else line
                for index, line in enumerate(lines)
            ]
            if lines and lines[-1] == "":
                lines.pop()
            references = {}
            header_end = None
            if (
                path.is_relative_to(self.root / "knowledge")
                and lines
                and lines[0] == "---"
            ):
                try:
                    header_end = lines.index("---", 1)
                except ValueError:
                    continue
                header_text = "\n".join(lines[1:header_end])
                # Preserve source line numbers while excluding provenance metadata.
                lines[: header_end + 1] = [""] * (header_end + 1)
            flags = [[query in prepare(line) for query in prepared] for line in lines]
            selected = {}
            if args.role is not None:
                from vestry.runtime.transcript_items import model_message_text

                for index, line in enumerate(lines):
                    try:
                        payload = json.loads(line).get("payload", {})
                    except (ValueError, AttributeError):
                        continue
                    if isinstance(payload, dict) and payload.get("role") == args.role:
                        selected[index] = model_message_text(payload.get("content", []))
                flags = [
                    [query in prepare(selected.get(index, "")) for query in prepared]
                    for index in range(len(lines))
                ]
            windows = []
            for first, row in enumerate(flags):
                if args.role is not None and first not in selected:
                    continue
                if not queries:
                    windows.append((first, first, []))
                    continue
                if (mode["type"] == "any" and any(row)) or (
                    mode["type"] == "all_on_same_line" and all(row)
                ):
                    windows.append((first, first, row))
                elif mode["type"] == "all_within_lines" and any(row):
                    found = [False] * len(queries)
                    for last in range(
                        first, min(len(lines), first + mode["line_count"])
                    ):
                        found = [
                            a or b for a, b in zip(found, flags[last], strict=True)
                        ]
                        if all(found):
                            windows.append((first, last, found))
                            break
            if windows and header_end is not None:
                from .wiki import WikiMetadata

                try:
                    metadata = WikiMetadata.model_validate_json(header_text)
                    references["wiki_references"] = {
                        "body_start": header_end + 2,
                        "paths": [source.path for source in metadata.sources],
                    }
                except ValueError:
                    pass
            for index, (first, last, matched) in enumerate(windows):
                if mode["type"] == "all_within_lines" and any(
                    index != other
                    and first <= left
                    and last >= right
                    and (first, last) != (left, right)
                    for other, (left, right, _) in enumerate(windows)
                ):
                    continue
                content_start = max(0, first - (args.context_lines or 0))
                content_end = min(len(lines), last + (args.context_lines or 0) + 1)
                matches.append(
                    {
                        "path": path.relative_to(self.root).as_posix(),
                        "match_line_number": first + 1,
                        **references,
                        "content_start_line_number": content_start + 1,
                        "content": "\n".join(lines[content_start:content_end]),
                        "matched_queries": [
                            query
                            for query, found in zip(queries, matched, strict=True)
                            if found
                        ],
                    }
                )
        matches.sort(key=lambda item: (item["path"], item["match_line_number"]))
        limit = 200 if args.max_results is None else max(1, min(args.max_results, 200))
        matches, cursor = self._page(matches, args.cursor, limit)
        return {
            "queries": queries,
            "match_mode": mode,
            "path": args.path,
            "role": args.role,
            "matches": matches,
            "next_cursor": cursor,
            "truncated": cursor is not None,
        }
