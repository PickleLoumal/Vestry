"""
Pipeline Resilience Tests.

Tests that the Pipeline can survive failures in individual components.
Critical for production stability.

NOTE: Tests use the new DI-based PipelineService architecture.
The legacy run_pipeline() shim is also tested for backward compatibility.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.factories.schemas import (
    ExecutionPlanFactory,
    IntelligencePayloadFactory,
    QuantReportFactory,
)
from vestry.application.services.pipeline import PipelineService, run_pipeline
from vestry.orchestrator.models import ExecutionPlan


class TestPipelineOrchestratorFailure:
    """
    Test Pipeline behavior when Orchestrator fails.

    CRITICAL: Orchestrator failure should NOT crash the entire system.
    """

    @pytest.mark.asyncio
    async def test_pipeline_survives_orchestrator_failure(self):
        """
        Test that Pipeline falls back to Deep Scan when Orchestrator fails.

        Scenario: LLM timeout, JSON parse error, etc.
        Expected: Pipeline returns valid result using fallback plan.
        """
        # Create mock agents
        mock_orch = MagicMock()
        mock_orch.plan = AsyncMock(side_effect=RuntimeError("LLM timeout"))
        mock_orch.close = AsyncMock()

        mock_quant = MagicMock()
        mock_quant.get_account_schema_summary = AsyncMock(
            return_value=["Expenses:Food"]
        )
        mock_quant.execute = AsyncMock(
            return_value=QuantReportFactory.build(focus="test")
        )

        mock_scout = MagicMock()
        mock_scout.execute = AsyncMock(
            return_value=IntelligencePayloadFactory.build()
        )
        mock_scout.close = AsyncMock()

        mock_guardian = MagicMock()
        mock_guardian.verify_expense_summary = MagicMock(return_value=[])
        mock_guardian.guard = MagicMock(return_value={"focus": "test", "issues": []})

        mock_strategist = MagicMock()
        mock_strategist.synthesize = AsyncMock(return_value={"status": "success"})
        mock_strategist.close = AsyncMock()

        # Create service with DI
        service = PipelineService(
            orchestrator=mock_orch,
            scout_agent=mock_scout,
            quant_agent=mock_quant,
            guardian_agent=mock_guardian,
            strategist_agent=mock_strategist,
        )

        # Execute pipeline
        result = await service.run(query="Test query")

        # ASSERT: Pipeline should return a result (not crash)
        assert result is not None
        assert "status" in result

    @pytest.mark.asyncio
    async def test_legacy_run_pipeline_still_works(self):
        """
        Test that legacy run_pipeline() shim works with mocked agents.

        Note: The legacy shim uses late imports, so we patch at the source modules.
        """
        with (
            patch("vestry.orchestrator.Orchestrator") as MockOrchestrator,
            patch("vestry.agents.scout.ScoutAgent") as MockScout,
            patch("vestry.agents.quant.QuantAgent") as MockQuant,
            patch("vestry.agents.guardian.GuardianAgent") as MockGuardian,
            patch("vestry.agents.strategist.StrategistAgent") as MockStrategist,
        ):
            # Mock Orchestrator to fail
            mock_orch_instance = MockOrchestrator.return_value
            mock_orch_instance.plan = AsyncMock(side_effect=RuntimeError("LLM timeout"))
            mock_orch_instance.close = AsyncMock()

            # Mock Quant to return schema and execute successfully
            mock_quant_instance = MockQuant.return_value
            mock_quant_instance.get_account_schema_summary = AsyncMock(
                return_value=["Expenses:Food"]
            )
            mock_quant_instance.execute = AsyncMock(
                return_value=QuantReportFactory.build(focus="test")
            )

            # Mock Scout
            mock_scout_instance = MockScout.return_value
            mock_scout_instance.execute = AsyncMock(
                return_value=IntelligencePayloadFactory.build()
            )
            mock_scout_instance.close = AsyncMock()

            # Mock Guardian
            mock_guardian_instance = MockGuardian.return_value
            mock_guardian_instance.verify_expense_summary = MagicMock(return_value=[])
            mock_guardian_instance.guard = MagicMock(
                return_value={"focus": "test", "issues": []}
            )

            # Mock Strategist
            mock_strategist_instance = MockStrategist.return_value
            mock_strategist_instance.synthesize = AsyncMock(
                return_value={"status": "success"}
            )
            mock_strategist_instance.close = AsyncMock()

            # Execute legacy pipeline
            result = await run_pipeline(query="Test query")

            # ASSERT: Pipeline should return a result (not crash)
            assert result is not None
            assert "status" in result


class TestPipelineAgentPartialFailure:
    """
    Test Pipeline behavior when individual agents fail.

    CRITICAL: One agent failure should not crash the entire pipeline.
    """

    @pytest.mark.asyncio
    async def test_pipeline_survives_scout_failure(self):
        """
        Test that Pipeline continues when Scout fails.

        Scenario: Search API down, network timeout.
        Expected: Pipeline returns Quant data only.
        """
        # Create mock agents
        mock_orch = MagicMock()
        mock_orch.plan = AsyncMock(return_value=ExecutionPlanFactory.build())
        mock_orch.close = AsyncMock()

        mock_quant = MagicMock()
        mock_quant.get_account_schema_summary = AsyncMock(return_value=[])
        mock_quant.execute = AsyncMock(
            return_value=QuantReportFactory.build(focus="test")
        )

        # Scout FAILS
        mock_scout = MagicMock()
        mock_scout.execute = AsyncMock(side_effect=RuntimeError("Search API down"))
        mock_scout.close = AsyncMock()

        mock_guardian = MagicMock()
        mock_guardian.verify_expense_summary = MagicMock(return_value=[])
        mock_guardian.guard = MagicMock(return_value={"focus": "test", "issues": []})

        mock_strategist = MagicMock()
        mock_strategist.synthesize = AsyncMock(
            return_value={"status": "partial_success"}
        )
        mock_strategist.close = AsyncMock()

        service = PipelineService(
            orchestrator=mock_orch,
            scout_agent=mock_scout,
            quant_agent=mock_quant,
            guardian_agent=mock_guardian,
            strategist_agent=mock_strategist,
        )

        result = await service.run(query="Test query")

        # ASSERT: Pipeline should still return a result
        assert result is not None
        # Strategist should have been called with empty scout data
        mock_strategist.synthesize.assert_called_once()

    @pytest.mark.asyncio
    async def test_pipeline_survives_quant_failure(self):
        """
        Test that Pipeline continues when Quant fails.

        Scenario: Database connection lost, Firefly API down.
        Expected: Pipeline returns Scout data only.
        """
        mock_orch = MagicMock()
        mock_orch.plan = AsyncMock(return_value=ExecutionPlanFactory.build())
        mock_orch.close = AsyncMock()

        # Quant FAILS
        mock_quant = MagicMock()
        mock_quant.get_account_schema_summary = AsyncMock(return_value=[])
        mock_quant.execute = AsyncMock(
            side_effect=RuntimeError("Firefly connection lost")
        )

        mock_scout = MagicMock()
        mock_scout.execute = AsyncMock(
            return_value=IntelligencePayloadFactory.build(summary="test")
        )
        mock_scout.close = AsyncMock()

        mock_guardian = MagicMock()
        mock_guardian.verify_expense_summary = MagicMock(return_value=[])
        mock_guardian.guard = MagicMock(
            return_value={"error": "Quant failed", "issues": []}
        )

        mock_strategist = MagicMock()
        mock_strategist.synthesize = AsyncMock(
            return_value={"status": "partial_success"}
        )
        mock_strategist.close = AsyncMock()

        service = PipelineService(
            orchestrator=mock_orch,
            scout_agent=mock_scout,
            quant_agent=mock_quant,
            guardian_agent=mock_guardian,
            strategist_agent=mock_strategist,
        )

        result = await service.run(query="Test query")

        # ASSERT: Pipeline should still return a result
        assert result is not None

    @pytest.mark.asyncio
    async def test_pipeline_survives_both_agents_failure(self):
        """
        Test that Pipeline handles catastrophic failure gracefully.

        Scenario: Both Scout and Quant fail.
        Expected: Pipeline returns error response (not crash).
        """
        mock_orch = MagicMock()
        mock_orch.plan = AsyncMock(return_value=ExecutionPlanFactory.build())
        mock_orch.close = AsyncMock()

        # Both FAIL
        mock_quant = MagicMock()
        mock_quant.get_account_schema_summary = AsyncMock(return_value=[])
        mock_quant.execute = AsyncMock(side_effect=RuntimeError("Quant down"))

        mock_scout = MagicMock()
        mock_scout.execute = AsyncMock(side_effect=RuntimeError("Scout down"))
        mock_scout.close = AsyncMock()

        mock_guardian = MagicMock()
        mock_guardian.verify_expense_summary = MagicMock(return_value=[])
        mock_guardian.guard = MagicMock(return_value={"error": "test", "issues": []})

        mock_strategist = MagicMock()
        mock_strategist.synthesize = AsyncMock(return_value={"status": "degraded"})
        mock_strategist.close = AsyncMock()

        service = PipelineService(
            orchestrator=mock_orch,
            scout_agent=mock_scout,
            quant_agent=mock_quant,
            guardian_agent=mock_guardian,
            strategist_agent=mock_strategist,
        )

        result = await service.run(query="Test query")

        # ASSERT: Should return a result (not crash)
        assert result is not None


class TestPipelineCleanup:
    """
    Test that Pipeline always cleans up resources.

    CRITICAL: Prevent resource leaks.
    """

    @pytest.mark.asyncio
    async def test_pipeline_closes_agents_on_success(self):
        """
        Test that agents are closed even when everything succeeds.
        """
        mock_orch = MagicMock()
        mock_orch.plan = AsyncMock(return_value=ExecutionPlanFactory.build())
        mock_orch.close = AsyncMock()

        mock_quant = MagicMock()
        mock_quant.get_account_schema_summary = AsyncMock(return_value=[])
        mock_quant.execute = AsyncMock(return_value=QuantReportFactory.build())

        mock_scout = MagicMock()
        mock_scout.execute = AsyncMock(return_value=IntelligencePayloadFactory.build())
        mock_scout.close = AsyncMock()

        mock_guardian = MagicMock()
        mock_guardian.verify_expense_summary = MagicMock(return_value=[])
        mock_guardian.guard = MagicMock(return_value={"issues": []})

        mock_strategist = MagicMock()
        mock_strategist.synthesize = AsyncMock(return_value={})
        mock_strategist.close = AsyncMock()

        service = PipelineService(
            orchestrator=mock_orch,
            scout_agent=mock_scout,
            quant_agent=mock_quant,
            guardian_agent=mock_guardian,
            strategist_agent=mock_strategist,
        )

        await service.run(query="Test")

        # ASSERT: All close methods should have been called
        mock_orch.close.assert_called_once()
        mock_scout.close.assert_called_once()
        mock_strategist.close.assert_called_once()


class TestDependencyInjection:
    """
    Test that the DI pattern works correctly.

    These tests validate that PipelineService can accept any implementation
    conforming to the interface protocols.
    """

    @pytest.mark.asyncio
    async def test_custom_mock_agents_work(self):
        """
        Test that completely custom mock agents can be injected.

        This demonstrates the power of DI: any conforming implementation works.
        """

        # Create highly customized mocks
        class CustomOrchestrator:
            async def plan(self, query, account_schema=None):
                return ExecutionPlanFactory.build(reasoning="Custom orchestrator")

            async def close(self):
                pass

        class CustomScout:
            async def execute(self, directives):
                # Use custom data but with correct schema structure if needed,
                # or just rely on dynamic duck typing since Strategist handles dicts
                # But to be safe and "correct", we return a valid object
                return IntelligencePayloadFactory.build(summary="custom scout")

            async def close(self):
                pass

            async def gather(self, task=None, portfolio=None):
                return IntelligencePayloadFactory.build()

        class CustomQuant:
            async def execute(self, directives):
                return QuantReportFactory.build(focus="custom quant")

            async def get_account_schema_summary(self):
                return ["Custom:Account"]

            async def perform_deep_scan(self, **kwargs):
                return QuantReportFactory.build()

            async def simulate_spending_plan(self, **kwargs):
                # Ideally return SpendingSimulationReportFactory.build()
                # For now mocking with MagicMock or expanding Factory coverage
                return MagicMock(model_dump=lambda: {})

        class CustomGuardian:
            def verify_expense_summary(self, rows):
                return []

            def guard(self, payload):
                payload["issues"] = []
                return payload

            async def audit(self, ctx, resp):
                return []

        class CustomStrategist:
            async def synthesize(self, scout, quant, issues, user_query=""):
                return {"status": "custom_success", "custom": True}

            async def close(self):
                pass

        service = PipelineService(
            orchestrator=CustomOrchestrator(),
            scout_agent=CustomScout(),
            quant_agent=CustomQuant(),
            guardian_agent=CustomGuardian(),
            strategist_agent=CustomStrategist(),
        )

        result = await service.run(query="Test with custom agents")

        assert result is not None
        assert result["status"] == "custom_success"
        assert result["custom"] is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
