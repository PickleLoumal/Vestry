"""UTF-8 middle truncation, ported from codex-rs/utils/string/src/truncate.rs."""


def truncate_text(text: str, budget: int, *, tokens: bool = False) -> str:
    if not text:
        return ""
    raw = text.encode("utf-8")
    limit = budget * 4 if tokens else budget
    if limit > 0 and len(raw) <= limit:
        return text
    left_limit = limit // 2
    right_start = len(raw) - (limit - left_limit)
    prefix, suffix, removed = [], [], 0
    offset = 0
    for char in text:
        end = offset + len(char.encode("utf-8"))
        if end <= left_limit:
            prefix.append(char)
        elif offset >= right_start:
            suffix.append(char)
        else:
            removed += 1
        offset = end
    count = (max(0, len(raw) - limit) + 3) // 4 if tokens else removed
    unit = "tokens" if tokens else "chars"
    return f"{''.join(prefix)}…{count} {unit} truncated…{''.join(suffix)}"
