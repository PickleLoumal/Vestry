"""
Legacy Pipeline Module - Backward Compatibility Shim.

DEPRECATED: Use vestry.application.services.pipeline.PipelineService instead.

This module exists only for backward compatibility.
All functionality has been moved to the Application layer with proper DI.
"""

from __future__ import annotations

import warnings
from typing import Any

from vestry.application.services.pipeline import PipelineService

# Re-export the legacy function from its new home
from vestry.application.services.pipeline import run_pipeline as _run_pipeline


async def run_pipeline(
    portfolio: list[str] | None = None,
    query: str = "Portfolio and macro watch",
) -> dict[str, Any]:
    """
    Legacy pipeline entry point.

    DEPRECATED: Use PipelineService with dependency injection for new code.

    Example of new usage:
        from vestry.application.services.pipeline import PipelineService
        from vestry.domain.interfaces import (
            IOrchestrator, IScoutAgent, IQuantAgent,
            IGuardianAgent, IStrategistAgent
        )

        service = PipelineService(
            orchestrator=my_orchestrator,
            scout_agent=my_scout,
            quant_agent=my_quant,
            guardian_agent=my_guardian,
            strategist_agent=my_strategist,
        )
        result = await service.run(query="...")
    """
    warnings.warn(
        "run_pipeline() is deprecated. Use PipelineService with DI instead.",
        DeprecationWarning,
        stacklevel=2,
    )
    return await _run_pipeline(portfolio=portfolio, query=query)


# Legacy pipeline for extra backward compatibility
async def run_pipeline_legacy(
    portfolio: list[str] | None = None,
    query: str = "Portfolio and macro watch",
) -> dict[str, Any]:
    """
    Legacy Scout-first pipeline.

    DEPRECATED: This exists only for extreme backward compatibility.
    """
    warnings.warn(
        "run_pipeline_legacy() is deprecated and will be removed.",
        DeprecationWarning,
        stacklevel=2,
    )
    # Fall back to the new pipeline implementation
    return await _run_pipeline(portfolio=portfolio, query=query)


__all__ = ["PipelineService", "run_pipeline", "run_pipeline_legacy"]
