import pytest
from tests.factories.domain import TransactionFactory
from tests.factories.schemas import QuantMetricsFactory, ExecutionPlanFactory
from vestry.domain.entities.transaction import TransactionType

class TestFactories:
    def test_transaction_factory(self):
        transaction = TransactionFactory.build()
        assert transaction.id is not None
        assert transaction.amount > 0
        assert transaction.currency in ["HKD", "USD", "CNY", "JPY"]
        
    def test_transaction_factory_customization(self):
        transaction = TransactionFactory.build(
            transaction_type=TransactionType.EXPENSE,
            currency="HKD"
        )
        assert transaction.transaction_type == TransactionType.EXPENSE
        assert transaction.currency == "HKD"

    def test_quant_metrics_factory(self):
        metrics = QuantMetricsFactory.build()
        assert metrics.burn_rate.mean is not None
        assert metrics.survival_runway.status in ["healthy", "caution", "critical"]
        
    def test_execution_plan_factory(self):
        plan = ExecutionPlanFactory.build()
        assert plan.intent_summary is not None
        assert plan.quant_config.analysis_mode in ["deep_scan", "specific_query", "simulation", "balance_check"]

if __name__ == "__main__":
    pytest.main([__file__, "-v"])

