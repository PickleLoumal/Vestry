"""Masked account identifiers need source identity, not a number exception."""

from decimal import Decimal

import pytest

from vestry.agents.guardian import GuardianAgent
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import (
    CanonicalLiteral,
    CanonicalQuantity,
    EvidenceDraft,
    LiteralSemanticKey,
)
from vestry.attribution.quantity_parser import (
    parse_visible_quantities,
    source_entity_names,
    source_entity_spans,
)
from vestry.attribution.run import AttributionRun
from vestry.attribution.validation import binding_target_analysis
from vestry.runtime.loop.execution import _compile_answer_for_delivery


def _snapshot(*, last4="5678", network=None, literal_name=False):
    run = AttributionRun.open(
        run_id="masked-entity", session_id="masked-entity-session"
    )
    run.ingest_tool_result(
        call_id="account-source",
        tool_name="ledger",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Account balance",
                display_value="100.00 HKD",
                quantity=CanonicalQuantity(
                    decimal_value=Decimal("100"),
                    dimension="currency",
                    canonical_unit="HKD",
                    currency="HKD",
                ),
                source_revision="account-source-v1",
                locator="account.balance",
                metadata={
                    "account_name": "Example Card",
                    "card_last4": last4,
                    "card_network": network,
                },
            ),
        ),
    )
    if literal_name:
        run.ingest_tool_result(
            call_id="account-name-source",
            tool_name="ledger",
            drafts=(
                EvidenceDraft(
                    source="ledger",
                    kind="fact",
                    label="Account name",
                    display_value="Example Card",
                    literal=CanonicalLiteral(
                        datatype="string",
                        lexical_value="Example Card",
                        semantic_key=LiteralSemanticKey(
                            field_id="name", entity_id="account:example"
                        ),
                    ),
                    source_revision="account-source-v1",
                    locator="account.name",
                    metadata={
                        "account_name": "Example Card",
                        "card_last4": last4,
                        "card_network": network,
                    },
                ),
            ),
        )
    return run.freeze()


@pytest.mark.parametrize("table", [False, True])
@pytest.mark.parametrize(
    ("suffix", "bare"),
    [
        ("\uff08…5678\uff09", ()),
        ("\uff08…9012\uff09", ("9012",)),
        ("\uff08…5678\uff09 paid 100 HKD", ("100 HKD",)),
        ("\uff08…5678\uff09 paid -15 HKD and 15%", ("-15 HKD", "15%")),
        ("\uff08…5678 HKD\uff09", ("5678 HKD",)),
        (".\n\n\uff08…5678\uff09", ("5678",)),
    ],
)
def test_source_identity_crosses_inline_leaves_but_not_claims(table, suffix, bare):
    snapshot = _snapshot(literal_name=True)
    text = f"[Example Card](value:v2){suffix}"
    if table:
        # A newline starts a distinct row/claim rather than extending the name.
        text = "| Account |\n| --- |\n| " + text.replace(".\n\n", " |\n| ") + " |"
    answer = _compile_answer_for_delivery(
        draft=text, snapshot=snapshot, visibility="user"
    )
    issues, quantities = binding_target_analysis(
        document=answer.document, attribution=answer.attribution
    )
    assert tuple(q.surface for values in quantities.values() for q in values) == bare
    assert [i for i in issues if i.code == "BARE_QUANTITY"] == [
        i for i in GuardianAgent().validate(answer).issues if i.code == "BARE_QUANTITY"
    ]


@pytest.mark.parametrize(
    "name",
    [
        "Example Card(…5678)",
        "Example Card (…5678)",
        "Example Card\uff08…5678\uff09",
        "Example Card(...5678)",
        "Example Card (••5678)",
        "Example Card (**** 5678)",
        "Example Card (5678)",
        "Example Card\uff085678\uff09",
    ],
)
def test_masked_name_retains_its_witness_through_graph_closure(name):
    snapshot = _snapshot()
    draft = f"Paid with {name}."
    assert not parse_visible_quantities(
        draft, entity_names=source_entity_names(snapshot.evidence)
    )
    answer = AnswerAttributor.compile(raw_markdown=draft, evidence=snapshot)
    # No value reference is necessary for a name, but replay needs the same
    # source-backed lexical identity used before graph pruning.
    assert answer.attribution.evidence == snapshot.evidence
    assert "BARE_QUANTITY" not in {
        issue.code for issue in GuardianAgent().validate(answer).issues
    }


@pytest.mark.parametrize(
    ("text", "surfaces"),
    [
        ("Other Card(…5678)", ("5678",)),
        ("Example Card(…9012)", ("9012",)),
        ("Example Card(5678 HKD)", ("5678 HKD",)),
        ("Example Card(…5678 HKD)", ("5678 HKD",)),
        ("Example Card(…5678\uff09", ("5678",)),
        ("Example Card(…5678) charged 5678 HKD", ("5678 HKD",)),
        ("Example Card(…5678) charged -15 HKD and 15%", ("-15 HKD", "15%")),
    ],
)
def test_mask_recognition_does_not_hide_unproven_identifiers_or_money(text, surfaces):
    names = source_entity_names(_snapshot().evidence)
    assert (
        tuple(q.surface for q in parse_visible_quantities(text, entity_names=names))
        == surfaces
    )


@pytest.mark.parametrize("last4", [None, "", "123", "12345", "ABCD", 5678])
def test_mask_requires_a_canonical_source_last4_string(last4):
    names = source_entity_names(_snapshot(last4=last4).evidence)
    assert tuple(
        q.surface
        for q in parse_visible_quantities("Example Card(…5678)", entity_names=names)
    ) == ("5678",)


@pytest.mark.parametrize("quote", [("「", "」"), ("『", "』"), ('"', '"'), ("“", "”")])
def test_quoted_source_name_fragment_is_not_a_financial_number(quote):
    names = ("Reconciliation · Example Card(5678)",)
    text = f"{quote[0]}Example Card(5678){quote[1]} changed by 5678 HKD."
    assert tuple(
        q.surface for q in parse_visible_quantities(text, entity_names=names)
    ) == ("5678 HKD",)
    for different in ("Other Card(5678)", "Example Card(9012)", "5678 HKD", "5678"):
        assert parse_visible_quantities(
            f"{quote[0]}{different}{quote[1]}", entity_names=names
        )


def test_quoted_name_fragment_retains_the_same_source_witness_after_closure():
    run = AttributionRun.open(run_id="qualified-name", session_id="qualified-name")
    run.ingest_tool_result(
        call_id="source",
        tool_name="vql",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Account name",
                display_value="Reconciliation · Example Card(5678)",
                source_revision="source",
                locator="account.name",
                literal=CanonicalLiteral(
                    datatype="string",
                    lexical_value="Reconciliation · Example Card(5678)",
                    semantic_key=LiteralSemanticKey(
                        field_id="name", entity_id="account"
                    ),
                ),
                metadata={"account_name": "Reconciliation · Example Card(5678)"},
            ),
        ),
    )
    answer = AnswerAttributor.compile(
        raw_markdown="The label contains 「Example Card(5678)」.", evidence=run.freeze()
    )
    assert answer.attribution.evidence
    assert not GuardianAgent().validate(answer).issues


@pytest.mark.parametrize("text", ["Other Card(...5678)", "Other Card(••5678)"])
def test_known_entity_mask_matcher_does_not_grant_an_unknown_account_identity(text):
    # Generic ASCII-dot/card-mask token handling predates this source matcher.
    # It must not invent a source witness for an unknown account.
    assert not source_entity_spans(text, source_entity_names(_snapshot().evidence))


@pytest.mark.parametrize(
    "name",
    [
        "Example Card(Visa •5678)",
        "Example Card (visa …5678)",
        "Example Card\uff08VISA •5678\uff09",
        "Example Card (Visa •••• 5678)",
        "Example Card (Visa 5678)",
        "Example Card\uff08visa 5678\uff09",
        "Example Card (•5678)",
    ],
)
def test_known_network_mask_keeps_same_source_witness_after_closure(name):
    snapshot = _snapshot(network="visa")
    answer = AnswerAttributor.compile(
        raw_markdown=f"Paid with {name}.", evidence=snapshot
    )
    assert answer.attribution.evidence == snapshot.evidence
    assert not GuardianAgent().validate(answer).issues


@pytest.mark.parametrize(
    ("name", "network"),
    [
        ("Example Card(Mastercard •5678)", "visa"),
        ("Example Card(Visa •5678)", None),
        ("Example Card(Visa •5678)", "generic"),
        ("Other Card(Visa •5678)", "visa"),
        ("Example Card(Visa •9012)", "visa"),
        ("Example Card(Mastercard 5678)", "visa"),
        ("Example Card(Visa 5678)", None),
        ("Example Card(Visa 5678)", "generic"),
        ("Other Card(Visa 5678)", "visa"),
        ("Example Card(Visa 9012)", "visa"),
        ("Example Card(Visa 5678 HKD)", "visa"),
        ("Example Card(5678 HKD)", "visa"),
        ("Example Card(Visa •5678 HKD)", "visa"),
    ],
)
def test_network_identity_requires_same_source_name_network_and_last4(name, network):
    names = source_entity_names(_snapshot(network=network).evidence)
    assert not source_entity_spans(name, names)
    assert parse_visible_quantities(name, entity_names=names)


@pytest.mark.parametrize("table", [False, True])
@pytest.mark.parametrize(
    ("suffix", "bare"),
    [
        ("\uff08visa 5678\uff09", ()),
        ("\uff08visa …5678\uff09", ()),
        ("\uff08mastercard 5678\uff09", ("5678",)),
        ("\uff08visa 9012\uff09", ("9012",)),
        ("\uff085678\uff09", ()),
        ("\uff08visa 5678 HKD\uff09", ("5678 HKD",)),
        ("\uff08visa 5678\uff09 paid 100 HKD", ("100 HKD",)),
        (".\n\n\uff08visa 5678\uff09", ("5678",)),
    ],
)
def test_network_identity_across_value_leaf_has_exact_source_scope(table, suffix, bare):
    snapshot = _snapshot(network="visa", literal_name=True)
    text = f"[Example Card](value:v2){suffix}"
    if table:
        text = "| Account |\n| --- |\n| " + text.replace(".\n\n", " |\n| ") + " |"
    answer = _compile_answer_for_delivery(
        draft=text, snapshot=snapshot, visibility="user"
    )
    _, quantities = binding_target_analysis(
        document=answer.document, attribution=answer.attribution
    )
    assert tuple(q.surface for values in quantities.values() for q in values) == bare
    assert sum(len(edge.bindings) for edge in answer.attribution.edges) == 1
    if not bare:
        assert all(
            binding.role == "premise"
            for edge in answer.attribution.edges
            for binding in edge.bindings
        )


@pytest.mark.parametrize(
    ("text", "bare"),
    [
        ("Studio 18", ()),
        ("Studio 18 HKD", ("18 HKD",)),
        ("Studio 18%", ("18%",)),
        ("Studio 18 and 180 HKD", ("180 HKD",)),
    ],
)
def test_source_entity_range_must_contain_the_whole_quantity(text, bare):
    run = AttributionRun.open(run_id="entity-range", session_id="entity-range-session")
    run.ingest_tool_result(
        call_id="merchant-source",
        tool_name="ledger",
        drafts=(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Merchant status",
                display_value="Posted",
                source_revision="merchant-v1",
                locator="merchant.status",
                metadata={"merchant_name": "Studio 18"},
            ),
        ),
    )
    snapshot = run.freeze()
    answer = AnswerAttributor.compile(raw_markdown=text, evidence=snapshot)
    _, quantities = binding_target_analysis(
        document=answer.document, attribution=answer.attribution
    )
    assert tuple(q.surface for values in quantities.values() for q in values) == bare
    assert (
        tuple(
            q.surface
            for q in parse_visible_quantities(
                text, entity_names=source_entity_names(snapshot.evidence)
            )
        )
        == bare
    )


def _same_name_accounts(*, include_other=True, owner_metadata=True):
    run = AttributionRun.open(run_id="account-owners", session_id="account-owners")
    accounts = [("a", "1111"), *(([("b", "2222")]) if include_other else [])]
    run.ingest_tool_result(
        call_id="accounts-proof",
        tool_name="ledger",
        drafts=tuple(
            EvidenceDraft(
                source="ledger",
                kind="fact",
                label="Account name",
                display_value="Example Card",
                literal=CanonicalLiteral(
                    datatype="string",
                    lexical_value="Example Card",
                    semantic_key=LiteralSemanticKey(
                        field_id="account_name", entity_id=f"account:{account}"
                    ),
                ),
                source_revision="accounts-v1",
                locator=f"accounts.{account}.name",
                metadata={
                    "account_name": "Example Card",
                    "account_id": account,
                    "card_network": "visa",
                    "card_last4": last4,
                }
                if account != "a" or owner_metadata
                else {},
            )
            for account, last4 in accounts
        ),
    )
    return run.freeze()


@pytest.mark.parametrize("include_other", [False, True])
@pytest.mark.parametrize("prefix", ["", "…", "visa ", "visa …"])
@pytest.mark.parametrize("tail", ["1111", "2222", "3333"])
def test_account_value_leaf_cannot_borrow_another_same_name_source(
    include_other, prefix, tail
):
    snapshot = _same_name_accounts(include_other=include_other)
    answer = _compile_answer_for_delivery(
        draft=f"[Example Card](value:v1)({prefix}{tail})",
        snapshot=snapshot,
        visibility="user",
    )
    _, quantities = binding_target_analysis(
        document=answer.document, attribution=answer.attribution
    )
    assert tuple(q.surface for values in quantities.values() for q in values) == (
        () if tail == "1111" else (tail,)
    )
    assert sum(
        i.code == "BARE_QUANTITY" for i in GuardianAgent().validate(answer).issues
    ) == (0 if tail == "1111" else 1)
    assert all(edge.relation == "insufficient" for edge in answer.attribution.edges)


@pytest.mark.parametrize("owner_metadata", [False, True])
@pytest.mark.parametrize("prefix", ["", "visa "])
def test_other_same_claim_account_cannot_authorize_wrong_or_missing_owner(
    owner_metadata,
    prefix,
):
    snapshot = _same_name_accounts(owner_metadata=owner_metadata)
    answer = _compile_answer_for_delivery(
        draft=f"[Example Card](value:v1)({prefix}2222) and "
        f"[Example Card](value:v2)({prefix}2222)",
        snapshot=snapshot,
        visibility="user",
    )
    _, quantities = binding_target_analysis(
        document=answer.document, attribution=answer.attribution
    )
    assert tuple(q.surface for values in quantities.values() for q in values) == (
        "2222",
    )
    assert all(edge.relation == "insufficient" for edge in answer.attribution.edges)


@pytest.mark.parametrize("include_other", [False, True])
@pytest.mark.parametrize(
    "text",
    [
        "[Example Card](value:v1)(2222) and continue",
        "[Example Card](value:v1)\uff082222\uff09 and continue",
        "[Example Card](value:v1)**(2222) and continue**",
        "[Example Card](value:v1) **\uff082222\uff09 and continue**",
    ],
)
def test_inline_ordinal_shape_is_not_a_real_line_start(include_other, text):
    snapshot = _same_name_accounts(include_other=include_other)
    answer = _compile_answer_for_delivery(
        draft=text, snapshot=snapshot, visibility="user"
    )
    _, quantities = binding_target_analysis(
        document=answer.document, attribution=answer.attribution
    )
    assert tuple(q.surface for values in quantities.values() for q in values) == (
        "2222",
    )


@pytest.mark.parametrize(
    "text",
    [
        "(1) Continue with the review",
        "\uff081\uff09 Continue with the review",
        "**(1) Continue with the review**",
        "[Example Card](value:v1)\n(1) Continue with the review",
        "[Example Card](value:v1)  \n\uff081\uff09 Continue with the review",
        "[Example Card](value:v1)\n  **(1) Continue with the review**",
    ],
)
def test_actual_line_start_ordinals_survive_inline_and_break_context(text):
    snapshot = _same_name_accounts()
    answer = _compile_answer_for_delivery(
        draft=text, snapshot=snapshot, visibility="user"
    )
    _, quantities = binding_target_analysis(
        document=answer.document, attribution=answer.attribution
    )
    assert not quantities


@pytest.mark.parametrize(
    "text",
    ["(2222) and text\n(1) Next", "\uff082222\uff09 and text\n\uff081\uff09 Next"],
)
def test_quantity_parser_context_affects_only_the_initial_line(text):
    assert tuple(
        q.surface for q in parse_visible_quantities(text, at_line_start=False)
    ) == ("2222",)
    assert parse_visible_quantities(text) == ()
    assert parse_visible_quantities("第2期", at_line_start=False) == ()
