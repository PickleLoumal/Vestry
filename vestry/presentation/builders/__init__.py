"""
Builders - Transform domain data into presentation contracts.

Builders are responsible for converting raw agent output (e.g., SpendingSimulationReport)
into structured contract schemas (e.g., StrategicSimulationMatrix) for frontend rendering.

Architecture Note:
- Builders sit in the Presentation layer
- They depend on Domain models and Contract schemas
- They DO NOT perform business logic - only data transformation
"""

from vestry.presentation.builders.simulation_builder import SimulationContractBuilder

__all__ = ["SimulationContractBuilder"]
