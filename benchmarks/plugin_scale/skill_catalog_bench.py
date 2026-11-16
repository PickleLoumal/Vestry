"""Measure the real skill formatter's budget at synthetic catalog sizes.

No network, credentials, plugin installation, or product state is involved.
Run from the repository root with PYTHONPATH=.
"""

import json
import sys
from contextlib import redirect_stdout
from time import perf_counter

from vestry.runtime.skills.catalog_formatter import format_skill_catalog_markdown
from vestry.runtime.skills.constants import DEFAULT_SKILL_LISTING_CHAR_BUDGET
from vestry.runtime.skills.models import SkillManifest
from vestry.runtime.skills.registry import SkillRegistry


def main() -> None:
    for count in (100, 1000, 3000):
        manifests = {}
        for index in range(count):
            skill_id = f"vendor-{index:04d}-business-workflow"
            manifests[skill_id] = SkillManifest(
                id=skill_id,
                display_name=f"Workflow {index}",
                description="Analyze reports and execute authorized business workflows",
                when_to_use=(
                    "Use to analyze reports and execute the selected business workflow."
                ),
            )
        registry = SkillRegistry(manifests)
        started = perf_counter()
        # Keep diagnostic logging separate from the machine-readable samples.
        with redirect_stdout(sys.stderr):
            catalog = format_skill_catalog_markdown(registry)
        elapsed_ms = (perf_counter() - started) * 1000
        print(
            json.dumps(
                {
                    "skills": count,
                    "budget_chars": DEFAULT_SKILL_LISTING_CHAR_BUDGET,
                    "actual_chars": len(catalog),
                    "budget_ratio": round(
                        len(catalog) / DEFAULT_SKILL_LISTING_CHAR_BUDGET, 2
                    ),
                    "entries_with_description": sum(
                        ": " in line for line in catalog.splitlines()
                    ),
                    "formatter_ms": round(elapsed_ms, 2),
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
