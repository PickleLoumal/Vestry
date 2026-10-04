#!/usr/bin/env python3
"""Read a complete Sentry occurrence and every native attachment; no redaction."""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

from dotenv import dotenv_values


def get(url: str, token: str) -> tuple[bytes, str]:
    request = Request(url, headers={"Authorization": f"Bearer {token}"})
    with urlopen(request, timeout=30) as response:
        return response.read(), response.headers.get("Link", "")


def download_event(
    *, base_url: str, org: str, project: str, event_id: str, output: Path, token: str
) -> Path:
    root = (
        f"{base_url.rstrip('/')}/api/0/projects/{quote(org, safe='')}/"
        f"{quote(project, safe='')}/events/{quote(event_id, safe='')}"
    )
    raw, _ = get(root + "/", token)
    event = json.loads(raw)
    output.mkdir(parents=True, exist_ok=True)
    # Preserve entries (frames, request, breadcrumbs), contexts and all fields.
    (output / "event.json").write_bytes(raw)
    attachments = []
    next_url = root + "/attachments/"
    while next_url:
        payload, links = get(next_url, token)
        for attachment in json.loads(payload):
            attachment_id = str(attachment["id"])
            content, _ = get(
                root + f"/attachments/{quote(attachment_id, safe='')}/?download=1",
                token,
            )
            filename = attachment_id + "-" + Path(attachment["name"]).name
            (output / filename).write_bytes(content)
            attachments.append({**attachment, "local_file": filename})
        match = re.search(r'<([^>]+)>;\s*rel="next";\s*results="true"', links)
        next_url = match[1] if match else ""
    (output / "attachments.json").write_text(
        json.dumps(attachments, ensure_ascii=False, indent=2)
    )
    print(
        json.dumps(
            {
                "event_id": event.get("eventID", event_id),
                "path": str(output.resolve()),
                "attachments": len(attachments),
            }
        )
    )
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", default=os.environ.get("SENTRY_ORG", "vestry-gl"))
    parser.add_argument("--project")
    parser.add_argument("--event-id")
    parser.add_argument("--issue-url", help="Issue link from the Sentry alert email")
    parser.add_argument(
        "--url", default=os.environ.get("SENTRY_URL", "https://sentry.io")
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    token = os.environ.get("SENTRY_AUTH_TOKEN") or dotenv_values(".env").get(
        "SENTRY_AUTH_TOKEN"
    )
    if not token:
        parser.error(
            "Set SENTRY_AUTH_TOKEN locally with project:read; "
            "do not paste it into chat."
        )
    project, event_id, org = args.project, args.event_id, args.org
    if args.issue_url:
        parsed = urlparse(args.issue_url)
        match = re.search(r"/issues/(\d+)", parsed.path)
        if not match:
            parser.error("The issue URL must contain /issues/<numeric ID>/")
        if parsed.hostname and parsed.hostname.endswith(".sentry.io"):
            org = parsed.hostname.removesuffix(".sentry.io")
        issue_id = match[1]
        raw, _ = get(
            args.url.rstrip("/")
            + f"/api/0/organizations/{quote(org, safe='')}/issues/{issue_id}/",
            token,
        )
        issue = json.loads(raw)
        project = issue["project"]["slug"]
        raw, _ = get(
            args.url.rstrip("/")
            + f"/api/0/organizations/{quote(org, safe='')}/"
            + f"issues/{issue_id}/events/latest/",
            token,
        )
        event_id = json.loads(raw)["eventID"]
    if not project or not event_id:
        parser.error("Provide --issue-url, or both --project and --event-id.")
    download_event(
        base_url=args.url,
        org=org,
        project=project,
        event_id=event_id,
        output=args.output or Path("artifacts/sentry-events") / event_id,
        token=token,
    )


if __name__ == "__main__":
    main()
