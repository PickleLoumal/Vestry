from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import Integer, String, column, select, values

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine, materialize
from tests.vql.test_evidence_reuse import reuse
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.postgres_relations import PostgresRelations
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program
from vestry.vql.native_plan import NativeSource
from vestry.vql.text_match import TextFeatures, text_similarity

WIDE_TEXT = "７－Ｅｌｅｖｅｎ 酸奶"  # noqa: RUF001 — intentional NFKC equivalent


@pytest.mark.asyncio
@pytest.mark.parametrize("filter_source", [True, False])
async def test_text_similarity_on_relational_fields_ranks_and_replays(
    monkeypatch, filter_source
):
    service, _ = engine()
    texts = values(
        column("id", Integer), column("description", String), name="offered"
    ).data(
        [
            (1, WIDE_TEXT),
            (2, WIDE_TEXT),
            (3, "insurance"),
            (4, None),
            (5, "excluded"),
            (6, "7-eleven 酸奶 321"),
        ]
    )

    async def read(_parameters):
        return NativeSource(select(texts), ("id",), lambda rows: {"items": rows})

    service.catalog = Catalog(
        [
            replace(
                service.catalog.resolve("transaction"),
                execute=read,
                extractors=(),
                columns={
                    "id": {"type": "integer"},
                    "description": {"type": "string", "nullable": True},
                },
                keys=("id",),
                default_columns=("description",),
            )
        ]
    )
    program = {
        "queries": [{"name": "items", "domain": "transaction"}],
        "views": [
            {
                "name": "matches",
                "source": "items",
                "derive": [
                    {
                        "name": "score",
                        "op": "text_similarity",
                        "query": "7-eleven 酸奶",
                        "field": "description",
                    }
                ],
                "where": [{"field": "id", "op": "lt", "value": 5}]
                if filter_source
                else [],
                "columns": ["id", "description", "score"],
                "order_by": [{"field": "score", "descending": True}, {"field": "id"}],
            },
            {
                "name": "top",
                "source": "matches",
                "where": [{"field": "score", "op": "gte", "value": 0.7}],
                "group_by": ["description"],
                "aggregates": [{"name": "n", "op": "count"}],
            },
        ],
        "outputs": ["matches", "top"],
    }
    ranked = program["views"][0]
    program["views"].append(
        {
            "name": "other",
            "source": ranked["source"],
            "where": ranked["where"],
            "derive": [
                dict(ranked["derive"][0], name="same"),
                dict(ranked["derive"][0], name="alternative", query="insurance"),
            ],
            "columns": ["description", "same", "alternative"],
            "order_by": [{"field": "alternative", "descending": True}],
        }
    )
    program["outputs"].append("other")
    dictionary_reads = []
    stream = PostgresRelations.stream_results

    async def traced_stream(postgres, session, expressions, **options):
        if any(name.startswith("terms_") for name in expressions):
            dictionary_reads.append(tuple(expressions))
        async for item in stream(postgres, session, expressions, **options):
            yield item

    evaluations = []

    def traced(query, candidate):
        evaluations.append((query.text, candidate.text))
        return text_similarity(query, candidate)

    with monkeypatch.context() as patch:
        patch.setattr("vestry.vql.text_match.text_similarity", traced)
        patch.setattr(PostgresRelations, "stream_results", traced_stream)
        bundle = await service.execute(program)
    assert len(dictionary_reads) == 1
    assert len(set(evaluations)) == len(evaluations) == (4 if filter_source else 8)
    assert any("321" in candidate for _, candidate in evaluations) == (
        not filter_source
    )
    expected = Decimal(
        str(
            text_similarity(
                TextFeatures.from_text("7-eleven 酸奶"),
                TextFeatures.from_text(WIDE_TEXT),
            ).score
        )
    )
    data = scalar_datasets(bundle)
    rows = data["matches"]["rows"]
    assert Decimal(rows[0]["score"]) == expected == Decimal(rows[1]["score"])
    assert [row["description"] for row in rows[:2]] == [WIDE_TEXT, WIDE_TEXT]
    assert len(rows) == (4 if filter_source else 6)
    assert data["other"]["rows"][0]["description"] == "insurance"
    assert rows[-1]["score"] is None
    assert any(
        r["description"] == WIDE_TEXT and int(r["n"]) == 2 for r in data["top"]["rows"]
    )
    snapshot, projection = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(projection["items"]["matches"]["ref"],), evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=bundle,
    )
    verified = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert verified.status == "passed", verified.model_dump_json()

    with monkeypatch.context() as patch:
        patch.setattr(
            "vestry.vql.text_match.text_similarity",
            lambda *_: pytest.fail(
                "replayed stored scores must retain their source evidence"
            ),
        )
        again = await reuse(
            service,
            snapshot,
            {"query": proof},
            {
                "reuse": [
                    {
                        "name": "saved",
                        "result_id": projection["items"]["matches"]["result_id"],
                    }
                ],
                "views": [
                    {
                        "name": "selected",
                        "source": "saved",
                        "where": [{"field": "score", "op": "gte", "value": 0.7}],
                    }
                ],
                "outputs": ["selected"],
            },
        )
    assert len(again["items"]["selected"]["rows"]) == (2 if filter_source else 3)


def test_similarity_requires_text_input_before_execution():
    service, reads = engine()
    with pytest.raises(ValueError, match="text_similarity requires a text field"):
        service.prepare(
            Program.model_validate(
                {
                    "queries": [{"name": "items", "domain": "transaction"}],
                    "views": [
                        {
                            "name": "ranked",
                            "source": "items",
                            "derive": [
                                {
                                    "name": "score",
                                    "op": "text_similarity",
                                    "field": "amount",
                                    "query": "49",
                                }
                            ],
                        }
                    ],
                }
            )
        )
    assert not reads


@pytest.mark.asyncio
async def test_numeric_merchant_names_keep_their_digits_in_ranked_results():
    service, _ = engine(n=2)
    relation = service.catalog.resolve("transaction")

    async def merchants(parameters):
        data = await relation.execute(parameters)
        for row, name in zip(data["items"], ("759", "711"), strict=True):
            row["description"] = name
        return data

    service.catalog = Catalog([replace(relation, execute=merchants)])
    bundle = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "merchants",
                    "source": "tx",
                    "derive": [
                        {
                            "name": "score",
                            "op": "text_similarity",
                            "field": "description",
                            "query": "711",
                        }
                    ],
                    "order_by": [{"field": "score", "descending": True}],
                    "columns": ["description", "score"],
                }
            ],
            "outputs": ["merchants"],
        }
    )
    first, second = scalar_datasets(bundle)["merchants"]["rows"]
    assert (first["description"], second["description"]) == ("711", "759")
    assert Decimal(first["score"]) > Decimal(second["score"])
