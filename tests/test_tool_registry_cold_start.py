from __future__ import annotations

import subprocess
import sys
from textwrap import dedent


def test_tool_definition_registry_does_not_import_quant_runtime() -> None:
    probe = dedent(
        """
        import sys

        from vestry.presentation.dependencies.providers import (
            get_tool_definition_registry,
        )

        registry = get_tool_definition_registry()
        assert registry.get("quant_deep_scan") is not None
        assert "vestry.agents.quant.agent" not in sys.modules
        assert "vestry.agents.scout.agent" not in sys.modules
        assert "matplotlib" not in sys.modules
        """
    )

    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr or result.stdout


def test_quant_router_schema_import_does_not_load_financial_engines() -> None:
    probe = dedent(
        """
        import sys

        import vestry.presentation.routers.quant

        assert "vestry.agents.quant.engines.risk_model" not in sys.modules
        assert "riskfolio" not in sys.modules
        assert "matplotlib" not in sys.modules
        """
    )

    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr or result.stdout


def test_application_import_does_not_load_quant_financial_engines() -> None:
    probe = dedent(
        """
        import sys

        import vestry.presentation.app

        assert "vestry.agents.quant.agent" not in sys.modules
        assert "vestry.agents.quant.engines.risk_model" not in sys.modules
        assert "riskfolio" not in sys.modules
        assert "matplotlib" not in sys.modules
        """
    )

    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr or result.stdout
