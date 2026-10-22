"""Explicit release operations: python -m vestry.prompts.manage --help.

Uses only the documented Langfuse v2 prompt endpoints. Does not send traces,
user context or financial records, and never upgrades a subscription.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from urllib.parse import quote

import httpx

from vestry.config import get_settings
from vestry.prompts.registry import _read_prompt_source
from vestry.prompts.remote import (
    CONTRACT_VERSION,
    PromptBundle,
    PromptRevision,
    _https_url,
    managed_prompt_ids,
    managed_prompt_names,
    validate_bundle,
)


def revision(payload: dict) -> PromptRevision:
    if (
        payload.get("type") != "text"
        or payload.get("config", {}).get("vestry_contract") != CONTRACT_VERSION
    ):
        raise ValueError("Prompt type or compatibility contract is invalid")
    identities = {name: prompt_id for prompt_id, name in managed_prompt_names().items()}
    return PromptRevision(
        prompt_id=identities[payload["name"]],
        version=payload["version"],
        text=payload["prompt"],
    )


async def manage(args) -> dict:
    names = managed_prompt_names()
    if args.prompt in names.values():
        args.prompt = next(
            prompt_id for prompt_id, name in names.items() if name == args.prompt
        )
    settings = get_settings()
    if not settings.langfuse_public_key or not settings.langfuse_secret_key:
        raise ValueError("Langfuse project credentials are missing")
    host = _https_url(settings.langfuse_host)
    auth = (
        settings.langfuse_public_key,
        settings.langfuse_secret_key.get_secret_value(),
    )
    async with httpx.AsyncClient(
        base_url=host, auth=auth, timeout=15, follow_redirects=False
    ) as client:

        async def read(name, **params):
            response = await client.get(
                f"/api/public/v2/prompts/{quote(names[name], safe='')}", params=params
            )
            response.raise_for_status()
            return response.json()

        if args.operation == "seed":
            result = {}
            # Preflight all identities before creating anything. Existing online
            # content is authoritative; seed never overwrites or relabels it.
            missing = []
            for name in managed_prompt_ids():
                try:
                    existing = await read(name, label="latest")
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 404:
                        raise
                    missing.append(name)
                    continue
                revision(existing)
                result[name] = {"action": "kept", "version": existing["version"]}
            for name in missing:
                result[name] = {"action": "would_create"}
                if not args.apply:
                    continue
                response = await client.post(
                    "/api/public/v2/prompts",
                    json={
                        "name": names[name],
                        "type": "text",
                        "prompt": _read_prompt_source(name),
                        "config": {"vestry_contract": CONTRACT_VERSION},
                        "labels": [args.label],
                        "tags": ["vestry-managed"],
                        "commitMessage": "Register current Vestry runtime prompt",
                    },
                )
                response.raise_for_status()
                created = revision(await read(name, label=args.label))
                if created.text != _read_prompt_source(name):
                    raise ValueError("Seed read-back differs from bundled prompt")
                result[name] = {"action": "created", "version": created.version}
            return result

        if args.operation == "label":
            target = revision(await read(args.prompt, version=args.version))
            # Validate target together with the other current release prompts.
            prompts = []
            for name in managed_prompt_ids():
                prompts.append(
                    target
                    if name == args.prompt
                    else revision(await read(name, label=args.label))
                )
            validate_bundle(
                PromptBundle(
                    contract_version=CONTRACT_VERSION,
                    label=args.label,
                    prompts=tuple(prompts),
                ),
                args.label,
            )
            result = {
                "prompt": names[args.prompt],
                "prompt_id": args.prompt,
                "version": args.version,
                "label": args.label,
                "applied": False,
            }
            if args.apply:
                response = await client.patch(
                    f"/api/public/v2/prompts/{quote(names[args.prompt], safe='')}"
                    f"/versions/{args.version}",
                    json={"newLabels": [args.label]},
                )
                response.raise_for_status()
                actual = revision(await read(args.prompt, label=args.label))
                if actual != target:
                    raise ValueError("Label read-back does not match requested version")
                result["applied"] = True
            return result

        prompts = [
            revision(await read(name, label=args.label))
            for name in managed_prompt_ids()
        ]
        bundle = validate_bundle(
            PromptBundle(
                contract_version=CONTRACT_VERSION,
                label=args.label,
                prompts=tuple(prompts),
            ),
            args.label,
        )
        return {
            "label": args.label,
            "revision": bundle.revision,
            "prompts": [
                {
                    "name": names[p.prompt_id],
                    "prompt_id": p.prompt_id,
                    "version": p.version,
                    "sha256": p.digest,
                }
                for p in bundle.prompts
            ],
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["status", "seed", "label"])
    parser.add_argument("--label", default="production")
    parser.add_argument(
        "--prompt", choices=(*managed_prompt_ids(), *managed_prompt_names().values())
    )
    parser.add_argument("--version", type=int)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Perform the explicit seed or label mutation; otherwise validate only",
    )
    args = parser.parse_args()
    if args.label == "latest":
        parser.error("latest is managed by Langfuse; use a release label")
    if args.operation == "label" and (
        not args.prompt or not args.version or args.version < 1
    ):
        parser.error("label requires --prompt and a positive --version")
    try:
        result = asyncio.run(manage(args))
    except httpx.HTTPStatusError as exc:
        parser.exit(1, f"Langfuse request failed: HTTP {exc.response.status_code}\n")
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Prompt operation failed: {type(exc).__name__}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
