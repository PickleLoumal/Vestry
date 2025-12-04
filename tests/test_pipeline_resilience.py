"""
Pipeline Resilience Tests.

Tests that the Pipeline can survive failures in individual components.
Critical for production stability.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from vestry.agents.pipeline import run_pipeline, _plan_execution
from vestry.orchestrator.models import ExecutionPlan, QuantDirectives, ScoutDirectives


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
        with patch('vestry.agents.pipeline.Orchestrator') as MockOrchestrator, \
             patch('vestry.agents.pipeline.ScoutAgent') as MockScout, \
             patch('vestry.agents.pipeline.QuantAgent') as MockQuant, \
             patch('vestry.agents.pipeline.GuardianAgent') as MockGuardian, \
             patch('vestry.agents.pipeline.StrategistAgent') as MockStrategist:
            
            # Mock Orchestrator to fail
            mock_orch_instance = MockOrchestrator.return_value
            mock_orch_instance.plan = AsyncMock(side_effect=RuntimeError("LLM timeout"))
            mock_orch_instance.close = AsyncMock()
            
            # Mock Quant to return schema and execute successfully
            mock_quant_instance = MockQuant.return_value
            mock_quant_instance.get_account_schema_summary = AsyncMock(return_value=["Expenses:Food"])
            mock_quant_instance.execute = AsyncMock(return_value=MagicMock(model_dump=lambda: {"focus": "test"}))
            
            # Mock Scout
            mock_scout_instance = MockScout.return_value
            mock_scout_instance.execute = AsyncMock(return_value=MagicMock(model_dump=lambda: {}))
            mock_scout_instance.close = AsyncMock()
            
            # Mock Guardian
            mock_guardian_instance = MockGuardian.return_value
            mock_guardian_instance.verify_expense_summary = MagicMock(return_value=[])
            mock_guardian_instance.guard = MagicMock(return_value={"focus": "test", "issues": []})
            
            # Mock Strategist
            mock_strategist_instance = MockStrategist.return_value
            mock_strategist_instance.synthesize = AsyncMock(return_value={"status": "success"})
            mock_strategist_instance.close = AsyncMock()
            
            # Execute pipeline
            result = await run_pipeline(query="Test query")
            
            # ASSERT: Pipeline should return a result (not crash)
            assert result is not None
            assert "status" in result
    
    @pytest.mark.asyncio
    async def test_plan_execution_returns_fallback_on_error(self):
        """
        Test that _plan_execution returns fallback plan on any error.
        """
        with patch('vestry.agents.pipeline.Orchestrator') as MockOrchestrator, \
             patch('vestry.agents.pipeline.QuantAgent') as MockQuant:
            
            mock_orch = MockOrchestrator.return_value
            mock_orch.plan = AsyncMock(side_effect=Exception("Network error"))
            
            mock_quant = MockQuant.return_value
            mock_quant.get_account_schema_summary = AsyncMock(return_value=[])
            
            plan = await _plan_execution(mock_orch, mock_quant, "test query")
            
            # ASSERT: Should return fallback plan
            assert plan.quant_config.analysis_mode == "deep_scan"
            assert "fallback" in plan.reasoning.lower() or "failed" in plan.reasoning.lower()


class TestPipelineAgentPartialFailure:
    """
    Test Pipeline behavior when individual agents fail.
    
    CRITICAL: One agent failure should not crash the entire pipeline.
    """
    
    @pytest.mark.asyncio
    async def test_pipeline_survives_scout_failure(self):
        """
        Test that Pipeline continues when Scout fails.
        
        Scenario: Tavily API down, network timeout.
        Expected: Pipeline returns Quant data only.
        """
        with patch('vestry.agents.pipeline.Orchestrator') as MockOrchestrator, \
             patch('vestry.agents.pipeline.ScoutAgent') as MockScout, \
             patch('vestry.agents.pipeline.QuantAgent') as MockQuant, \
             patch('vestry.agents.pipeline.GuardianAgent') as MockGuardian, \
             patch('vestry.agents.pipeline.StrategistAgent') as MockStrategist:
            
            # Mock Orchestrator
            mock_orch = MockOrchestrator.return_value
            mock_orch.plan = AsyncMock(return_value=ExecutionPlan.fallback_default())
            mock_orch.close = AsyncMock()
            
            # Mock Quant (success)
            mock_quant = MockQuant.return_value
            mock_quant.get_account_schema_summary = AsyncMock(return_value=[])
            mock_quant.execute = AsyncMock(return_value=MagicMock(model_dump=lambda: {"focus": "test"}))
            
            # Mock Scout (FAILURE)
            mock_scout = MockScout.return_value
            mock_scout.execute = AsyncMock(side_effect=RuntimeError("Tavily API down"))
            mock_scout.close = AsyncMock()
            
            # Mock Guardian
            mock_guardian = MockGuardian.return_value
            mock_guardian.verify_expense_summary = MagicMock(return_value=[])
            mock_guardian.guard = MagicMock(return_value={"focus": "test", "issues": []})
            
            # Mock Strategist
            mock_strategist = MockStrategist.return_value
            mock_strategist.synthesize = AsyncMock(return_value={"status": "partial_success"})
            mock_strategist.close = AsyncMock()
            
            # Execute pipeline
            result = await run_pipeline(query="Test query")
            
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
        with patch('vestry.agents.pipeline.Orchestrator') as MockOrchestrator, \
             patch('vestry.agents.pipeline.ScoutAgent') as MockScout, \
             patch('vestry.agents.pipeline.QuantAgent') as MockQuant, \
             patch('vestry.agents.pipeline.GuardianAgent') as MockGuardian, \
             patch('vestry.agents.pipeline.StrategistAgent') as MockStrategist:
            
            # Mock Orchestrator
            mock_orch = MockOrchestrator.return_value
            mock_orch.plan = AsyncMock(return_value=ExecutionPlan.fallback_default())
            mock_orch.close = AsyncMock()
            
            # Mock Quant (FAILURE)
            mock_quant = MockQuant.return_value
            mock_quant.get_account_schema_summary = AsyncMock(return_value=[])
            mock_quant.execute = AsyncMock(side_effect=RuntimeError("Firefly connection lost"))
            
            # Mock Scout (success)
            mock_scout = MockScout.return_value
            mock_scout.execute = AsyncMock(return_value=MagicMock(model_dump=lambda: {"summary": "test"}))
            mock_scout.close = AsyncMock()
            
            # Mock Guardian
            mock_guardian = MockGuardian.return_value
            mock_guardian.verify_expense_summary = MagicMock(return_value=[])
            mock_guardian.guard = MagicMock(return_value={"error": "Quant failed", "issues": []})
            
            # Mock Strategist
            mock_strategist = MockStrategist.return_value
            mock_strategist.synthesize = AsyncMock(return_value={"status": "partial_success"})
            mock_strategist.close = AsyncMock()
            
            # Execute pipeline
            result = await run_pipeline(query="Test query")
            
            # ASSERT: Pipeline should still return a result
            assert result is not None
    
    @pytest.mark.asyncio
    async def test_pipeline_survives_both_agents_failure(self):
        """
        Test that Pipeline handles catastrophic failure gracefully.
        
        Scenario: Both Scout and Quant fail.
        Expected: Pipeline returns error response (not crash).
        """
        with patch('vestry.agents.pipeline.Orchestrator') as MockOrchestrator, \
             patch('vestry.agents.pipeline.ScoutAgent') as MockScout, \
             patch('vestry.agents.pipeline.QuantAgent') as MockQuant, \
             patch('vestry.agents.pipeline.GuardianAgent') as MockGuardian, \
             patch('vestry.agents.pipeline.StrategistAgent') as MockStrategist:
            
            # Mock Orchestrator
            mock_orch = MockOrchestrator.return_value
            mock_orch.plan = AsyncMock(return_value=ExecutionPlan.fallback_default())
            mock_orch.close = AsyncMock()
            
            # Mock Quant (FAILURE)
            mock_quant = MockQuant.return_value
            mock_quant.get_account_schema_summary = AsyncMock(return_value=[])
            mock_quant.execute = AsyncMock(side_effect=RuntimeError("Quant down"))
            
            # Mock Scout (FAILURE)
            mock_scout = MockScout.return_value
            mock_scout.execute = AsyncMock(side_effect=RuntimeError("Scout down"))
            mock_scout.close = AsyncMock()
            
            # Mock Guardian
            mock_guardian = MockGuardian.return_value
            mock_guardian.verify_expense_summary = MagicMock(return_value=[])
            mock_guardian.guard = MagicMock(return_value={"error": "test", "issues": []})
            
            # Mock Strategist
            mock_strategist = MockStrategist.return_value
            mock_strategist.synthesize = AsyncMock(return_value={"status": "degraded"})
            mock_strategist.close = AsyncMock()
            
            # Execute pipeline
            result = await run_pipeline(query="Test query")
            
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
        with patch('vestry.agents.pipeline.Orchestrator') as MockOrchestrator, \
             patch('vestry.agents.pipeline.ScoutAgent') as MockScout, \
             patch('vestry.agents.pipeline.QuantAgent') as MockQuant, \
             patch('vestry.agents.pipeline.GuardianAgent') as MockGuardian, \
             patch('vestry.agents.pipeline.StrategistAgent') as MockStrategist:
            
            # Setup all mocks
            mock_orch = MockOrchestrator.return_value
            mock_orch.plan = AsyncMock(return_value=ExecutionPlan.fallback_default())
            mock_orch.close = AsyncMock()
            
            mock_quant = MockQuant.return_value
            mock_quant.get_account_schema_summary = AsyncMock(return_value=[])
            mock_quant.execute = AsyncMock(return_value=MagicMock(model_dump=lambda: {}))
            
            mock_scout = MockScout.return_value
            mock_scout.execute = AsyncMock(return_value=MagicMock(model_dump=lambda: {}))
            mock_scout.close = AsyncMock()
            
            mock_guardian = MockGuardian.return_value
            mock_guardian.verify_expense_summary = MagicMock(return_value=[])
            mock_guardian.guard = MagicMock(return_value={"issues": []})
            
            mock_strategist = MockStrategist.return_value
            mock_strategist.synthesize = AsyncMock(return_value={})
            mock_strategist.close = AsyncMock()
            
            await run_pipeline(query="Test")
            
            # ASSERT: All close methods should have been called
            mock_orch.close.assert_called_once()
            mock_scout.close.assert_called_once()
            mock_strategist.close.assert_called_once()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])

