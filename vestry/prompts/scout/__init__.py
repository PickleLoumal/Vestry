"""Scout prompt compatibility exports backed by local registry ids."""

from vestry.prompts.scout.planner import SCOUT_PLANNER
from vestry.prompts.scout.synthesizer import SCOUT_SYNTHESIZER

__all__ = [
    "SCOUT_PLANNER",
    "SCOUT_SYNTHESIZER",
]
