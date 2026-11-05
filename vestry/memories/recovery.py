"""Memory job recovery using its SQLite lease and existing Git/model frontiers."""

from contextlib import aclosing
from pathlib import Path

from vestry.config import settings
from vestry.infrastructure.ai_pricing import estimate_ai_cost_usd_ticks
from vestry.infrastructure.ai_usage import normalize_ai_usage
from vestry.infrastructure.clients.responses_types import ResponseCompleted
from vestry.infrastructure.credit_costs import provider_request_guard
from vestry.runtime.online_session import require_online_token

from .publication import checkout, materialize
from .store import PHASE2
from .workspace import _git, _snapshot_index


def save_workspace(root: Path, store, token: str, payload: dict) -> None:
    """Persist blobs before atomically publishing the matching loop checkpoint.

    Draft commits stay in the private staging clone; they never move the
    published memory ref. Each lease uses its own clone, fencing stale writers.
    """
    index = root / ".git/recovery-index"
    _snapshot_index(root, index)
    tree = _git(root, "write-tree", index=index).decode().strip()
    commit = (
        _git(
            root,
            "commit-tree",
            tree,
            "-p",
            payload["base"],
            input=b"Unpublished memory checkpoint\n",
        )
        .decode()
        .strip()
    )
    _git(root, "update-ref", "refs/memory/checkpoint", commit)
    store.save_checkpoint(
        token, {**payload, "workspace": root.parent.name, "commit": commit}
    )


def restore_workspace(home: Path, root: Path, payload: dict) -> None:
    name = payload["workspace"]
    if Path(name).name != name or not name.startswith(".memory-consolidate-"):
        raise ValueError("Invalid memory recovery workspace")
    checkout(home / name / "memories", root, rev=payload["commit"])
    # Materialize the exact committed frontier, not writes from interrupted tools.
    from .publication import entries

    for name in entries(root):
        materialize(root, name)
    _git(root, "repack", "-a", "-d")
    (root / ".git/objects/info/alternates").unlink(missing_ok=True)
    _git(root, "update-ref", "HEAD", payload["base"])
    _git(root, "read-tree", payload["base"])


class MemoryClient:
    """Apply a job's admission to every adapter retry and retain observed usage."""

    def __init__(self, client, *, store, kind, key, token, config, provider):
        self.client, self.store = client, store
        self.kind, self.key, self.token = kind, key, token
        self.config, self.provider = config, provider

    def __getattr__(self, name):
        return getattr(self.client, name)

    def reserve(self):
        self.store.reserve_request(
            self.kind,
            self.key,
            self.token,
            max_requests=(
                self.config.max_consolidation_requests
                if self.kind == PHASE2
                else self.config.max_extraction_requests
            ),
            max_tokens=self.config.max_job_tokens,
            max_cost=self.config.max_job_cost_usd_ticks,
        )

    async def create(self, **kwargs):
        # Admission must happen after login readiness, so waiting for the
        # renderer's token refresh cannot consume the job's request budget.
        if settings.inference_mode == "managed" and settings.inference_gateway_url:
            require_online_token()
        kwargs["max_output_tokens"] = min(
            kwargs.get("max_output_tokens") or self.config.max_request_output_tokens,
            self.config.max_request_output_tokens,
        )
        # Supported Memory adapters reserve inside start_provider_usage_attempt,
        # including HTTP/stream retries. A failed/cancelled request stays counted.
        with provider_request_guard(self.reserve):
            stream = await self.client.create(**kwargs)

        async def events():
            async with aclosing(stream):
                while True:
                    try:
                        with provider_request_guard(self.reserve):
                            event = await anext(stream)
                    except StopAsyncIteration:
                        return
                    if isinstance(event, ResponseCompleted):
                        usage = normalize_ai_usage(event.usage)
                        cost = event.cost_usd_ticks
                        if cost is None:
                            cost = estimate_ai_cost_usd_ticks(
                                provider=self.provider,
                                model=kwargs["model"],
                                input_tokens=usage.input_tokens,
                                cached_input_tokens=usage.cached_input_tokens,
                                output_tokens=usage.output_tokens,
                                reasoning_tokens=usage.reasoning_tokens,
                            )
                        if cost is None:
                            if event.usage:
                                raise ValueError("Unknown Memory model pricing")
                            cost = 0
                        self.store.account_response(
                            self.kind,
                            self.key,
                            self.token,
                            response_id=event.response_id,
                            tokens=usage.input_tokens + usage.output_tokens,
                            cost=cost,
                        )
                    yield event

        return events()
