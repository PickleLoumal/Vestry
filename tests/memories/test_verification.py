"""Knowledge publication requires a valid, successful source review."""

import json

import pytest

from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseCompleted,
)
from vestry.memories.verification import verify_knowledge
from vestry.memories.wiki import WikiOrganization, WikiPage, WikiSource


@pytest.mark.asyncio
@pytest.mark.parametrize("issues", [None, False, 0, "", {}, [1]])
async def test_review_rejects_malformed_issues_before_updating_commentary(
    tmp_path, issues
):
    organization = WikiOrganization(id="review", commentary="Previous review")
    with pytest.raises(ValueError, match="invalid knowledge source review"):
        await run_review(
            tmp_path,
            {"commentary": "Approved", "supported": True, "issues": issues},
            organization,
        )
    assert organization.commentary == "Previous review"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "review",
    [
        {"supported": True, "issues": []},
        {"commentary": "Approved", "supported": "true", "issues": []},
        {"commentary": "Approved", "supported": True, "issues": [], "extra": 1},
    ],
)
async def test_review_rejects_invalid_contract(tmp_path, review):
    with pytest.raises(ValueError, match="invalid knowledge source review"):
        await run_review(tmp_path, review)


@pytest.mark.asyncio
async def test_review_accepts_supported_claims_without_issues(tmp_path):
    organization = WikiOrganization(id="review")
    await run_review(
        tmp_path,
        {"commentary": "Supported by source", "supported": True, "issues": []},
        organization,
    )
    assert organization.commentary == "Supported by source"
    assert organization.model_responses == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("supported", [True, False])
async def test_review_rejects_reported_issues(tmp_path, supported):
    with pytest.raises(ValueError, match="Unsupported claim"):
        await run_review(
            tmp_path,
            {
                "commentary": "Needs correction",
                "supported": supported,
                "issues": ["Unsupported claim"],
            },
        )


async def run_review(tmp_path, review, organization=None):
    source = tmp_path / "notes/user/fact.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("A fact\n")
    page = WikiPage(
        id="topics/fact",
        title="A fact",
        summary="A fact",
        body="A fact [cite:1]",
        sources=[
            WikiSource(
                path="notes/user/fact.md", line_start=1, line_end=1, label="User"
            )
        ],
        updated_at="2026-10-13",
    )

    class Client:
        async def create(self, **_kwargs):
            async def stream():
                yield ResponseAssistantMessageDelta(
                    "review", "final_answer", json.dumps(review), 0
                )
                yield ResponseCompleted("review", {})

            return stream()

    await verify_knowledge(
        root=tmp_path,
        pages=[page],
        client=Client(),
        model="test",
        organization=organization,
    )
