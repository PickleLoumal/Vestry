"""Export only route templates; never ship the full OpenAPI document to telemetry."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def route_templates() -> list[str]:
    paths = json.loads((ROOT / "frontend/src/shared/api/openapi.json").read_text())[
        "paths"
    ]
    return sorted(set(paths) | {"/", "/chat", "/settings", "/privacy", "/onboarding"})


if __name__ == "__main__":
    (ROOT / "vestry/desktop/sentry_routes.json").write_text(
        json.dumps(route_templates(), indent=2) + "\n"
    )
