"""CJK emphasis for the canonical answer's Markdown parser.

Matches the frontend's micromark-extension-cjk-friendly 2.0.2 delimiter rules:
https://github.com/tats-u/markdown-cjk-friendly/blob/main/specification.md
Only delimiter eligibility changes; markdown-it still owns tokenization,
escaping, code, links, pairing and nesting. Source text is never rewritten.
"""

from __future__ import annotations

import regex
from markdown_it import MarkdownIt
from markdown_it.rules_inline import StateInline, emphasis

_CJK = regex.compile(
    r"[\p{East_Asian_Width=Fullwidth}\p{East_Asian_Width=Halfwidth}"
    r"[\p{East_Asian_Width=Wide}--\p{Emoji_Presentation}]\p{Script=Hangul}]",
    regex.V1,
)
_PUNCTUATION = regex.compile(r"[\p{P}\p{S}]")
_SPACE = regex.compile(r"[\p{Zs}\t\n\v\f\r\u2028\u2029\ufeff]")


def _category(character: str) -> tuple[bool, bool, bool]:
    """Return whitespace, punctuation and CJK flags, as in micromark."""
    return (
        bool(_SPACE.fullmatch(character)),
        bool(_PUNCTUATION.fullmatch(character)),
        bool(_CJK.fullmatch(character)),
    )


def _cjk_emphasis(state: StateInline, silent: bool) -> bool:
    start = state.pos
    delimiter_start = len(state.delimiters)
    if not emphasis.tokenize(state, silent):
        return False

    previous = state.src[start - 1] if start else " "
    following = state.src[state.pos] if state.pos < state.posMax else " "
    before_space, before_punct, before_cjk = _category(previous)
    after_space, after_punct, after_cjk = _category(following)

    # An ideographic variation selector inherits CJK eligibility on the left.
    before_cjk |= "\U000e0100" <= previous <= "\U000e01ef"
    if "\ufe00" <= previous <= "\ufe0e" and start > 1:
        main = state.src[start - 2]
        main_space, main_punct, main_cjk = _category(main)
        if not main_space:
            before_space, before_punct, before_cjk = (
                main_space,
                main_punct,
                main_cjk
                or (previous == "\ufe01" and main in "\u2018\u2019\u201c\u201d"),
            )

    before_non_cjk_punct = before_punct and not before_cjk
    after_non_cjk_punct = after_punct and not after_cjk
    before_boundary = before_space or before_non_cjk_punct or previous in "*_"
    after_boundary = after_space or after_non_cjk_punct or following in "*_"
    can_open = not after_boundary or (
        after_non_cjk_punct and (before_boundary or before_cjk)
    )
    can_close = not before_boundary or (
        before_non_cjk_punct and (after_boundary or after_cjk)
    )
    if state.src[start] == "_":
        can_open, can_close = (
            can_open and (before_space or before_punct or not can_close),
            can_close and (after_space or after_punct or not can_open),
        )
    for delimiter in state.delimiters[delimiter_start:]:
        delimiter.open = can_open
        delimiter.close = can_close
    return True


def cjk_emphasis_plugin(markdown: MarkdownIt) -> None:
    """Opt in for this parser only, without patching global parser state."""
    markdown.inline.ruler.at("emphasis", _cjk_emphasis)
