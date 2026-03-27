from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
import vestry

from vestry.domain.health import DataHealthReport

_root = Path(vestry.__file__).resolve().parent


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        msg = f"cannot load {path}"
        raise RuntimeError(msg)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_quant_tools_mod = _load_module(
    "_test_vestry_agents_quant_tools",
    _root / "agents" / "quant" / "tools.py",
)
quant_deep_scan_impl = _quant_tools_mod.quant_deep_scan_impl


class _StubReport:
    def __init__(self) -> None:
        self.meta = {"transactions_analyzed": -1}

    def model_dump(self) -> dict[str, object]:
        return {
            "metrics": {
                "survival_runway": {
                    "months": 6.7,
                    "status": "Warning",
                    "recommendation": "Reduce burn",
                }
            },
            "meta": dict(self.meta),
        }


class _StubAgent:
    def __init__(self) -> None:
        self.directives = None

    async def execute_with_health(self, directives):
        self.directives = directives
        return SimpleNamespace(
            report=_StubReport(),
            health=DataHealthReport.healthy(),
        )


@pytest.mark.asyncio
async def test_quant_deep_scan_impl_emits_meta_for_fact_context() -> None:
    agent = _StubAgent()

    result = await quant_deep_scan_impl(agent=agent, cash_flow_months=6)

    assert result["report"]["meta"]["query_type"] == "deep_scan"
    assert result["report"]["meta"]["cash_flow_months"] == 6
    assert result["summary"]["runway_months"] == 6.7
