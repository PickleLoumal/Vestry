"""
Tool Execution Scheduler.

Handles parallel and sequential execution of tools with dependency resolution
and automatic parameter injection.

Architecture:
    1. Build dependency graph from ToolCallSpec list
    2. Topologically sort tools into execution waves
    3. Execute each wave in parallel
    4. Inject outputs from completed tools into dependent tools
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import TYPE_CHECKING, Any, Callable, Literal

from vestry.logging import get_logger
from vestry.orchestrator.models import ToolCallRecord, ToolCallSpec

if TYPE_CHECKING:
    from vestry.orchestrator.tools import McpToolRouter

logger = get_logger(__name__)


class ToolScheduler:
    """
    Executes tools with dependency resolution and parameter injection.

    Features:
    - Parallel execution of independent tools
    - Sequential execution respecting dependencies
    - Automatic parameter injection from tool outputs
    - Cycle detection in dependency graph
    - Fine-grained event streaming for UI

    Usage:
        scheduler = ToolScheduler(tool_router)
        results, outputs = await scheduler.execute(tool_specs, on_event=emit)
    """

    def __init__(self, tool_router: McpToolRouter) -> None:
        self._router = tool_router

    async def execute(
        self,
        specs: list[ToolCallSpec],
        on_event: Callable[
            [
                Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
                str,
                Literal["init", "memory", "tools", "synthesis", "complete"],
                dict[str, Any] | None,
            ],
            None,
        ]
        | None = None,
    ) -> tuple[list[ToolCallRecord], dict[str, dict[str, Any]]]:
        """
        Execute tools respecting dependencies and injecting parameters.

        Args:
            specs: List of ToolCallSpec with optional dependencies
            on_event: Optional callback for streaming fine-grained events.
                      Signature: (agent, action, phase, metadata) -> None

        Returns:
            Tuple of:
            - List of ToolCallRecord (execution results)
            - Dict of tool_name -> output dict (for downstream use)

        Raises:
            ValueError: If circular dependency detected
        """
        if not specs:
            return [], {}

        # Build execution waves (topological sort)
        waves = self._build_execution_waves(specs)

        logger.info(
            "scheduler_execution_plan",
            total_tools=len(specs),
            wave_count=len(waves),
            waves=[[s.name for s in wave] for wave in waves],
        )

        all_results: list[ToolCallRecord] = []
        outputs: dict[str, dict[str, Any]] = {}

        for wave_idx, wave in enumerate(waves):
            logger.info(
                "scheduler_wave_start",
                wave_index=wave_idx,
                tools=[s.name for s in wave],
            )

            # Execute all tools in this wave in parallel
            tasks = [
                self._execute_single(spec, outputs, on_event)
                for spec in wave
            ]
            wave_results = await asyncio.gather(*tasks, return_exceptions=True)

            for spec, result in zip(wave, wave_results):
                if isinstance(result, Exception):
                    record = ToolCallRecord(
                        name=spec.name,
                        ok=False,
                        error=str(result),
                    )
                    logger.error(
                        "scheduler_tool_exception",
                        tool=spec.name,
                        error=str(result),
                    )
                    # Emit error event
                    if on_event:
                        agent = self._infer_agent_from_tool(spec.name)
                        on_event(
                            agent,
                            f"Failed: {spec.name.split('.')[-1]}",
                            "tools",
                            {"error": str(result)},
                        )
                else:
                    record = result
                    if record.ok and record.output:
                        outputs[spec.name] = record.output

                all_results.append(record)

            logger.info(
                "scheduler_wave_complete",
                wave_index=wave_idx,
                success_count=sum(1 for r in wave_results if not isinstance(r, Exception) and r.ok),
            )

        return all_results, outputs

    async def _execute_single(
        self,
        spec: ToolCallSpec,
        completed_outputs: dict[str, dict[str, Any]],
        on_event: Callable[
            [
                Literal["orchestrator", "scout", "quant", "guardian", "strategist"],
                str,
                Literal["init", "memory", "tools", "synthesis", "complete"],
                dict[str, Any] | None,
            ],
            None,
        ]
        | None = None,
    ) -> ToolCallRecord:
        """Execute a single tool with parameter injection."""
        # Build final arguments with injections
        final_args = dict(spec.arguments)

        for arg_name, source_path in spec.inject_from.items():
            value = self._extract_value(source_path, completed_outputs)
            if value is not None:
                final_args[arg_name] = value
                logger.debug(
                    "scheduler_param_injected",
                    tool=spec.name,
                    arg=arg_name,
                    source=source_path,
                    value_type=type(value).__name__,
                )
            else:
                logger.warning(
                    "scheduler_param_injection_failed",
                    tool=spec.name,
                    arg=arg_name,
                    source=source_path,
                    reason="source_not_found",
                )

        # Infer agent type from tool name for events
        agent = self._infer_agent_from_tool(spec.name)
        tool_short_name = spec.name.split(".")[-1]

        # Emit tool start event
        if on_event:
            on_event(
                agent,
                f"Starting {tool_short_name}",
                "tools",
                {"tool": spec.name, "args": list(final_args.keys())},
            )

        logger.debug(
            "scheduler_tool_call_start",
            tool=spec.name,
            arg_keys=list(final_args.keys()),
            has_injections=bool(spec.inject_from),
        )

        # Call tool with event callback for fine-grained internal events
        result = await self._router.call(spec.name, final_args, on_event)

        # Emit tool complete event
        if on_event:
            if result.ok:
                on_event(
                    agent,
                    f"Completed {tool_short_name}",
                    "tools",
                    {"tool": spec.name, "success": True},
                )
            else:
                on_event(
                    agent,
                    f"Failed {tool_short_name}: {result.error or 'unknown error'}",
                    "tools",
                    {"tool": spec.name, "success": False, "error": result.error},
                )

        return ToolCallRecord(
            name=spec.name,
            ok=result.ok,
            output=result.output if isinstance(result.output, dict) else None,
            error=result.error,
        )

    def _infer_agent_from_tool(
        self, tool_name: str
    ) -> Literal["orchestrator", "scout", "quant", "guardian", "strategist"]:
        """Infer agent type from tool name for event routing."""
        tool_lower = tool_name.lower()
        if "scout" in tool_lower:
            return "scout"
        if "quant" in tool_lower or "cashflow" in tool_lower or "risk" in tool_lower or "market" in tool_lower or "valuation" in tool_lower or "scoring" in tool_lower:
            return "quant"
        if "strategist" in tool_lower:
            return "strategist"
        if "guardian" in tool_lower:
            return "guardian"
        return "orchestrator"

    def _extract_value(
        self,
        source_path: str,
        outputs: dict[str, dict[str, Any]],
    ) -> Any:
        """
        Extract a value from completed tool outputs.

        Args:
            source_path: Path like "tool_name.field" or "tool_name.nested.field"
            outputs: Dict of tool_name -> output dict

        Returns:
            Extracted value or None if not found
        """
        parts = source_path.split(".", 1)
        if len(parts) < 2:
            return None

        tool_name, field_path = parts
        if tool_name not in outputs:
            return None

        output = outputs[tool_name]
        return self._get_nested_value(output, field_path)

    @staticmethod
    def _get_nested_value(data: dict[str, Any], path: str) -> Any:
        """Get a potentially nested value from a dict."""
        current = data
        for key in path.split("."):
            if isinstance(current, dict) and key in current:
                current = current[key]
            else:
                return None
        return current

    def _build_execution_waves(
        self,
        specs: list[ToolCallSpec],
    ) -> list[list[ToolCallSpec]]:
        """
        Build execution waves using topological sort.

        Tools in the same wave can run in parallel.
        Tools in later waves depend on earlier waves.

        Returns:
            List of waves, each wave is a list of ToolCallSpec

        Raises:
            ValueError: If circular dependency detected
        """
        spec_map = {s.name: s for s in specs}
        in_degree: dict[str, int] = defaultdict(int)
        dependents: dict[str, list[str]] = defaultdict(list)

        # Build the graph
        for spec in specs:
            in_degree.setdefault(spec.name, 0)
            for dep in spec.depends_on:
                if dep in spec_map:
                    in_degree[spec.name] += 1
                    dependents[dep].append(spec.name)

        # Kahn's algorithm for topological sort
        waves: list[list[ToolCallSpec]] = []
        remaining = set(spec_map.keys())

        while remaining:
            # Find all tools with no remaining dependencies
            ready = [name for name in remaining if in_degree[name] == 0]

            if not ready:
                # Circular dependency detected
                raise ValueError(
                    f"Circular dependency detected among tools: {remaining}"
                )

            wave = [spec_map[name] for name in ready]
            waves.append(wave)

            # Remove processed tools and update in-degrees
            for name in ready:
                remaining.remove(name)
                for dependent in dependents[name]:
                    in_degree[dependent] -= 1

        return waves
