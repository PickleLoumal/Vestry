"""
Response type enums for routing.
"""

from __future__ import annotations

from enum import Enum


class ResponseType(str, Enum):
    """Output response type for tool selection and logging."""

    TACTICAL_ACTION = "tactical_action"
    SIMULATION_MATRIX = "simulation_matrix"
    DEEP_CONTEXT = "deep_context"
    GENERAL_ADVICE = "general_advice"
