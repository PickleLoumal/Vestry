"""Native scalar arrays retain their parent, position and replayable source."""

from dataclasses import replace

import pytest

from tests.support.vql_database import relational_session
from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import materialize
from vestry.application.services.vql import build_catalog
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_locator import resolve_source_locator_context
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.results import elements, result_observations


@pytest.mark.parametrize(
    "arrays", [[], [None, []], [["a", "a", "", None], [], None, ["b"]]]
)
def test_arrow_unnest_preserves_source_coordinates(arrays):
    data = {"items": [{"tags": tags} for tags in arrays]}
    expected = [
        (f"items.{parent}.tags.{index}", value)
        for parent, tags in enumerate(arrays)
        for index, value in enumerate(tags or [])
    ]
    assert list(elements(data, "items.*.tags")) == expected
    for path, value in elements(data, "items.*.tags"):
        assert resolve_source_locator_context(data, path).value == value


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "domain,root,key",
    [
        ("subscription", "subscriptions", "id"),
        ("installment", "items", "id"),
    ],
)
@pytest.mark.parametrize("size", [0, 2000])
async def test_native_tags_have_complete_evidence_without_model_binding(
    domain, root, key, size
):
    calls = []
    source = {
        root: [
            {key: f"record-{i}", "tags": ["设备", "Fixed Expenses", "设备"]}
            for i in range(size)
        ],
        "query_scope": {"ledger_id": "ledger", "as_of": "2026-10-15"},
    }

    async def read(parameters):
        calls.append(parameters)
        return source

    # The native relation and generic source binder are used unchanged. No
    # numeric extractor is needed for this literal-only source fixture.
    relation = replace(
        build_catalog(None).resolve(domain, "tags"), execute=read, extractors=()
    )
    service = DomainQueryEngine(Catalog([relation]), session_scope=relational_session)
    parameters = (
        {"as_of": "2026-10-15"} if domain in {"transaction", "subscription"} else {}
    )
    bundle = await service.execute(
        {
            "queries": [
                {
                    "name": "tags",
                    "domain": domain,
                    "view": "tags",
                    "parameters": parameters,
                }
            ],
            "outputs": ["tags"],
        }
    )
    assert len(calls) == 1
    assert bundle["sources"][0]["data"] == source
    assert len({row["key"] for row in bundle["items"]["tags"]["rows"]}) == size * 3
    values = scalar_datasets(bundle)["tags"]["rows"]
    assert [(row[f"{domain}_id"], row["tag"]) for row in values] == [
        (f"record-{i}", tag)
        for i in range(size)
        for tag in ["设备", "Fixed Expenses", "设备"]
    ]
    for row in bundle["items"]["tags"]["rows"]:
        assert set(row["cells"]) == {f"{domain}_id", "tag"}
        for path in row["cells"].values():
            resolve_source_locator_context(bundle, path)
    snapshot, model = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(model["items"]["tags"]["ref"],), evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=materialize_tool_evidence(
            "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
    )
    audit = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert audit.status == ("passed" if size else "not_applicable"), audit.model_dump(
        mode="json"
    )
    assert len(answer.document.blocks[0].rows) == size * 3
