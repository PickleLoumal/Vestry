"""Review changed knowledge against cited sources before publication."""

import json
import time
from contextlib import suppress
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseCompleted,
)
from vestry.infrastructure.clients.responses_types import (
    response_terminal_disposition as _response_terminal_disposition,
)

from .local import LocalMemories
from .rollout import redact_secrets
from .wiki import WikiOrganization, WikiPage


class KnowledgeReview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    commentary: str
    supported: bool
    issues: list[str]


async def verify_knowledge(
    *,
    root: Path,
    pages: list[WikiPage],
    client,
    model: str,
    organization: WikiOrganization | None = None,
) -> None:
    if not pages:
        return
    evidence = []
    sources = {}
    files = {}
    for page in pages:
        for source in page.sources:
            key = f"{source.path}:{source.line_start}-{source.line_end}"
            if key in sources:
                continue
            if source.path not in files:
                files[source.path] = (
                    LocalMemories(root)
                    .scoped_path(source.path)
                    .read_text()
                    .splitlines()
                )
            lines = files[source.path][source.line_start - 1 : source.line_end]
            if source.path.startswith("sessions/"):
                # JSONL and serialized tool JSON are transport encodings, not
                # additional evidence. Decode once instead of escaping them
                # again inside every page's review payload. Keep every field.
                records = []
                for line in lines:
                    record = json.loads(line, parse_float=str)
                    payload = record.get("payload", {})
                    output = (
                        payload.get("output") if isinstance(payload, dict) else None
                    )
                    if isinstance(output, str) and output.lstrip().startswith(
                        ("{", "[")
                    ):
                        with suppress(ValueError):
                            payload["output"] = json.loads(output, parse_float=str)
                    records.append(record)
                sources[key] = records
            else:
                sources[key] = "\n".join(lines)
        evidence.append(
            {
                "id": page.id,
                "title": page.title,
                "summary": page.summary,
                "aliases": page.aliases,
                "body": page.body,
                "sources": [source.model_dump() for source in page.sources],
            }
        )
    corrections = {
        p.name: p.read_text()
        for p in sorted((root / "extensions/ad_hoc/notes").glob("*.md"))
    }
    stream = await client.create(
        model=model,
        instructions=(
            "Review a personal knowledge wiki against its original evidence. "
            "Return supported=true only when every factual claim is supported "
            "by its cited source and later explicit user corrections have "
            "replaced contradicted older assertions. Distinguish a user "
            "statement from assistant speculation, quoted documents, other "
            "people's circumstances, and hypothetical cases. Assistant messages "
            "are context, not primary evidence of the user's circumstances or "
            "completed actions; those need direct user statements or original "
            "observations. Check qualifiers in titles and summaries as well as "
            "the body: isolated examples or a named list do not establish "
            "frequency, dominance, duration, exclusivity or completeness. "
            "Allow faithful paraphrases and direct logical consequences of the "
            "evidence; do not require verbatim wording or a separate source for "
            "an entailed explanation. Reject conclusions that need new assumptions. "
            "Identify unsupported claims or unresolved contradictions in issues. "
            "Assess the claims made, not whether every source fact is repeated. "
            "An omitted example is not a contradiction unless the page explicitly "
            "claims the list is exhaustive. Writing style and preferred topic "
            "coverage are not factual-support failures. "
            "Also return commentary: one short public sentence in the page's "
            "language naming the subject and the review finding. Do not expose "
            "raw records, private reasoning, paths or implementation details. "
            "Do not claim publication; the application has not saved the page yet."
        ),
        input=[
            {
                "type": "message",
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": json.dumps(
                            {
                                "changed_pages": evidence,
                                "source_records_by_path_and_lines": sources,
                                "explicit_corrections": corrections,
                            },
                            ensure_ascii=False,
                        ),
                    }
                ],
            }
        ],
        reasoning={"effort": "low"},
        max_output_tokens=None,
        stream=True,
        text={
            "format": {
                "type": "json_schema",
                "name": "knowledge_review",
                "strict": True,
                "schema": KnowledgeReview.model_json_schema(),
            }
        },
    )
    result, completion = "", None
    async for event in stream:
        if organization:
            organization.updated_at = time.time()
        if isinstance(event, ResponseAssistantMessageDelta):
            result += event.text
        elif isinstance(event, ResponseAssistantMessageDone) and not result:
            result = event.text
        elif isinstance(event, ResponseCompleted):
            if organization:
                organization.model_responses += 1
            completion = event
            break
    if completion is None or _response_terminal_disposition(completion) != "completed":
        raise RuntimeError("knowledge source review did not finish")
    try:
        review = KnowledgeReview.model_validate_json(result)
    except ValidationError as exc:
        # The caller persists failure messages; do not include raw model output.
        raise ValueError("invalid knowledge source review") from exc
    commentary = review.commentary
    if organization and commentary.strip():
        organization.commentary = redact_secrets(commentary.strip())
        organization.updated_at = time.time()
    if not review.supported or review.issues:
        raise ValueError("knowledge source review: " + "; ".join(review.issues))
