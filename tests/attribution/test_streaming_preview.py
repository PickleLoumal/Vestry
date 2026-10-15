from __future__ import annotations

from decimal import Decimal

import pytest

from vestry.attribution.authoring import EvidenceAuthoringResolver
from vestry.attribution.contracts import CanonicalQuantity, EvidenceDraft
from vestry.attribution.run import AttributionRun
from vestry.attribution.streaming import SafeEvidencePreviewStream


@pytest.fixture
def resolver() -> EvidenceAuthoringResolver:
    run = AttributionRun.open(run_id="preview", session_id="preview-session")
    run.ingest_tool_result(
        call_id="call_actual_1",
        tool_name="ledger_get_balance",
        drafts=[
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Balance",
                display_value="HKD 10.00",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("10"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="revision",
                locator="balance",
            )
        ],
    )
    return EvidenceAuthoringResolver.from_snapshot(run.freeze())


def _split_results(resolver: EvidenceAuthoringResolver, raw: str) -> set[str]:
    results: set[str] = set()
    for split in range(len(raw) + 1):
        stream = SafeEvidencePreviewStream(resolver)
        results.add(
            stream.feed(raw[:split]) + stream.feed(raw[split:]) + stream.finish()
        )
    stream = SafeEvidencePreviewStream(resolver)
    results.add("".join(stream.feed(char) for char in raw) + stream.finish())
    return results


def test_first_prose_is_published_before_completion(resolver) -> None:
    stream = SafeEvidencePreviewStream(resolver)
    assert stream.feed("The balance is ") == "The balance is "
    assert stream.feed("[val") == ""
    alias = resolver.canonical_alias_for_reference("v1")
    assert stream.feed("ue:v1]. More prose") == f"[value:{alias}]. More prose"
    assert stream.finish() == ""


@pytest.mark.parametrize(
    "raw",
    [
        "中文正文，不需要等到段落完成。English prose streams immediately.",  # noqa: RUF001
        "# Title\n\n**bold** and _emphasis_\n\n- [x] Done\n- [ ] Pending",
        "Product v1 and API v2; unknown field v999 stays.",
        "[source](https://example.com/doc?q=one&v=2) and ![alt](file:///tmp/img.png)",
        "[nested [label]](https://example.com/a_(b))",
        "[version](https://example.com/v1) [source](file:///tmp/ledger_get_balance.py)",
        "Some [ordinary brackets] and unmatched [bracket ending",
        "```python\nprint('ordinary code')\n```\nInline `code`.",
        "A < B and [ plus a final <",
    ],
)
def test_ordinary_markdown_has_no_text_loss_at_any_chunk_boundary(
    resolver, raw
) -> None:
    assert _split_results(resolver, raw) == {raw}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("[value:v1]", "[value:{alias}]"),
        ("[HKD -99.00](value:v1)", "[HKD -99.00](value:{alias})"),
        ("[source](cite:v1)", "source[cite:{alias}]"),
        ("[cite:v1]", "[cite:{alias}]"),
        ("[citation:v1]", "[cite:{alias}]"),
        ("[cite:v1,v999]", "[cite:{alias}]"),
        ("[value:v999]", ""),
        ("[HKD -99](value:v999)", "HKD -99"),
        ("[cite:v999]", ""),
        ("`[value:v1]`", "`HKD 10.00`"),
        ("```text\n[value:v1] [cite:v1]\n```", "```text\nHKD 10.00 \n```"),
        ("~~~text\n[value:v1]\n~~~", "~~~text\nHKD 10.00\n~~~"),
        (
            "Use ledger_get_balance and call_actual_1.",
            "Use the calculation and the calculation.",
        ),
        ("通过ledger_get_balance读取。", "通过公式计算读取。"),
        (
            "Using v1, evidence is selected.",
            "Using [cite:{alias}], evidence is selected.",
        ),
    ],
)
def test_reference_identity_and_labels_are_chunk_invariant(
    resolver, raw, expected
) -> None:
    alias = resolver.canonical_alias_for_reference("v1")
    assert _split_results(resolver, raw) == {expected.format(alias=alias)}


def test_partial_private_identity_never_escapes(resolver) -> None:
    for identity in (
        "ledger_get_balance",
        "call_actual_1",
        "v1",
        *resolver.internal_metadata.aliases,
    ):
        for split in range(1, len(identity)):
            stream = SafeEvidencePreviewStream(resolver)
            assert stream.feed("Using ") == "Using "
            assert stream.feed(identity[:split]) == ""
            output = stream.feed(identity[split:] + " done.") + stream.finish()
            assert "ledger_get_balance" not in output
            assert "call_actual_1" not in output
            assert "v1" not in output


@pytest.mark.parametrize(
    "raw", ["[val", "[cite:v1", "[value:v1", "<oai-mem-citation>private"]
)
def test_incomplete_internal_syntax_is_hidden(resolver, raw) -> None:
    assert _split_results(resolver, "Prose " + raw) == {"Prose "}


def test_memory_citations_never_flash_and_following_prose_survives(resolver) -> None:
    raw = "Before <oai-mem-citation>\nprivate/path:1\n</oai-mem-citation> After"
    assert _split_results(resolver, raw) == {"Before  After"}


def test_memory_block_retains_only_possible_close_prefix(resolver) -> None:
    stream = SafeEvidencePreviewStream(resolver)
    assert stream.feed("Before <oai-mem-citation>") == "Before "
    for _ in range(20):
        assert stream.feed("private metadata " * 1000) == ""
        assert stream.pending_characters < len("</oai-mem-citation>")
    assert stream.feed("</oai-mem-citation>After") == "After"


def test_long_ordinary_markdown_link_is_not_discarded(resolver) -> None:
    for raw in (
        "[" + "ordinary label " * 800 + "](https://example.com/v1)",
        "[source](https://example.com/" + "long/" * 2000 + "v1) trailing prose",
    ):
        for step in (1, 127, 8192):
            stream = SafeEvidencePreviewStream(resolver)
            parts = []
            for start in range(0, len(raw), step):
                parts.append(stream.feed(raw[start : start + step]))
                assert stream.pending_characters <= stream.MAX_PENDING
            parts.append(stream.finish())
            assert "".join(parts) == raw


def test_unclosed_marker_buffer_is_bounded_and_next_line_survives(resolver) -> None:
    stream = SafeEvidencePreviewStream(resolver)
    assert stream.feed("Before [cite:" + "v1," * 5000) == "Before "
    assert stream.pending_characters <= stream.MAX_PENDING
    assert stream.feed("\nAfter prose") == "\nAfter prose"


def test_finished_stream_is_idempotent_and_cannot_accept_more(resolver) -> None:
    stream = SafeEvidencePreviewStream(resolver)
    stream.feed("hello")
    stream.finish()
    assert stream.finish() == ""
    with pytest.raises(RuntimeError):
        stream.feed("more")


def test_preview_does_not_compile_or_normalize_whole_draft(
    resolver, monkeypatch
) -> None:
    def forbidden(*_args, **_kwargs):
        raise AssertionError(
            "Preview must not compile/normalize the accumulated answer"
        )

    monkeypatch.setattr(EvidenceAuthoringResolver, "normalize_draft", forbidden)
    stream = SafeEvidencePreviewStream(resolver)
    assert stream.feed("Prose ") == "Prose "
    assert stream.feed("[HKD -99](value:v1).")


def test_escaped_backtick_does_not_enter_code_mode(resolver) -> None:
    alias = resolver.canonical_alias_for_reference("v1")
    raw = r"An escaped \` delimiter. [value:v1]"
    expected = r"An escaped \` delimiter. " + f"[value:{alias}]"
    assert _split_results(resolver, raw) == {expected}


@pytest.mark.parametrize("raw", ["```js\n[1,2", "`[code", r"\[ordinary text"])
def test_unclosed_ordinary_code_and_escaped_brackets_keep_streaming(
    resolver, raw
) -> None:
    stream = SafeEvidencePreviewStream(resolver)
    assert stream.feed(raw) == raw
    assert stream.pending_characters == 0


@pytest.mark.parametrize(
    "raw",
    [
        "https://example.com/v1/report",
        "<https://example.com/v1/report>",
        "`https://example.com/v1`",
        "file:///tmp/ledger_get_balance.py",
        "<file:///tmp/ledger_get_balance.py>",
        "```text\nhttps://example.com/v1/report\n```",
        "[https://example.com/v1](https://example.com/v1)",
        "Sources: https://example.com/v1/report and file:///tmp/ledger_get_balance.py.",
        "https://example.com/" + "v1/" * 1500,
    ],
)
def test_bare_autolink_and_code_urls_are_opaque_at_every_split(resolver, raw) -> None:
    assert _split_results(resolver, raw) == {raw}


def test_url_context_ends_before_private_prose_and_code_closer(resolver) -> None:
    alias = resolver.canonical_alias_for_reference("v1")
    raw = (
        "`https://example.com/v1` Using v1; "
        "<file:///tmp/ledger_get_balance.py> call_actual_1"
    )
    expected = (
        "`https://example.com/v1` Using " + f"[cite:{alias}]; "
        "<file:///tmp/ledger_get_balance.py> the calculation"
    )
    assert _split_results(resolver, raw) == {expected}


def test_public_preview_fixture_matches_consumer_contract(resolver) -> None:
    """Frontend renders this same lexer output, including canonical aliases."""
    import json
    from pathlib import Path

    fixture_path = Path(__file__).parents[1] / "fixtures/evidence_preview_consumer.json"
    fixture = json.loads(fixture_path.read_text())
    assert _split_results(resolver, fixture["raw"]) == {fixture["normalized"]}
    entry = fixture["evidence"][0]
    assert entry["handle"]["alias"] == resolver.canonical_alias_for_reference("v1")
    evidence = resolver.evidence_for_reference("v1")
    assert entry["item"]["evidence_id"] == evidence.evidence_id
