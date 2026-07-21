from polyfactory.factories.pydantic_factory import ModelFactory
from polyfactory import Use
import random
from vestry.presentation.schemas.quant import (
    QuantMetrics,
    QuantData,
    BurnRate,
    SurvivalRunway,
    CashFlowItem,
    ShockCase,
    Anomalies,
    ExpenseSpike,
    DuplicateTransaction,
    QuantMeta,
    NetWorth,
    MonteCarloResult,
    Rebalancing,
    RebalancingTarget,
)
from vestry.orchestrator.models import (
    ExecutionPlan,
    QuantDirectives,
    ScoutDirectives,
)
from vestry.agents.quant.models import (
    QuantReport,
    QuantMetrics as AgentQuantMetrics,
    BurnRate as AgentBurnRate,
    SurvivalRunway as AgentSurvivalRunway,
    CashFlowItem as AgentCashFlowItem,
    ShockCase as AgentShockCase,
    AnomalyReport,
    ExpenseSpike,
    DuplicateReviewGroup,
    NetWorth as AgentNetWorth,
    RebalancingResult,
    MonteCarloResult as AgentMonteCarloResult
)
from vestry.agents.scout.models import (
    IntelligencePayload,
    ScoutIntent,
    Signal,
    MarketDataSnapshot,
    SearchResult
)

# --- Helper Functions ---
def random_burn_volatility() -> str:
    return random.choice(["low", "medium", "high"])

def random_runway_status() -> str:
    return random.choice(["healthy", "caution", "critical"])

def random_rebalance_action() -> str:
    return random.choice(["Buy", "Sell", "Hold"])

def random_analysis_mode() -> str:
    return random.choice(["deep_scan", "specific_query", "simulation", "balance_check"])

def random_signal_type() -> str:
    return random.choice(["risk", "opportunity", "info"])

def random_signal_level() -> str:
    return random.choice(["low", "medium", "high"])

# --- Presentation Schema Factories ---

class BurnRateFactory(ModelFactory[BurnRate]):
    __model__ = BurnRate
    volatility = Use(random_burn_volatility)

class SurvivalRunwayFactory(ModelFactory[SurvivalRunway]):
    __model__ = SurvivalRunway
    status = Use(random_runway_status)

class RebalancingTargetFactory(ModelFactory[RebalancingTarget]):
    __model__ = RebalancingTarget
    action = Use(random_rebalance_action)

class RebalancingFactory(ModelFactory[Rebalancing]):
    __model__ = Rebalancing
    targets = Use(lambda: RebalancingTargetFactory.batch(3))

class QuantMetricsFactory(ModelFactory[QuantMetrics]):
    __model__ = QuantMetrics
    # Link nested factories explicitly for better control if needed
    burn_rate = Use(BurnRateFactory.build)
    survival_runway = Use(SurvivalRunwayFactory.build)
    rebalancing = Use(RebalancingFactory.build)

class QuantDataFactory(ModelFactory[QuantData]):
    __model__ = QuantData
    metrics = Use(QuantMetricsFactory.build)

class QuantDirectivesFactory(ModelFactory[QuantDirectives]):
    __model__ = QuantDirectives
    analysis_mode = Use(random_analysis_mode)

class ScoutDirectivesFactory(ModelFactory[ScoutDirectives]):
    __model__ = ScoutDirectives

class ExecutionPlanFactory(ModelFactory[ExecutionPlan]):
    __model__ = ExecutionPlan
    quant_config = Use(QuantDirectivesFactory.build)
    scout_config = Use(ScoutDirectivesFactory.build)

# --- Agent Model Factories ---

# Quant Agent
class AgentBurnRateFactory(ModelFactory[AgentBurnRate]):
    __model__ = AgentBurnRate
    # Agent models might have different structures/validation, but names align here
    # If AgentBurnRate doesn't strictly enforce 'volatility' string enum, it's still good to mock realistically

class AgentSurvivalRunwayFactory(ModelFactory[AgentSurvivalRunway]):
    __model__ = AgentSurvivalRunway
    status = Use(random_runway_status)

class AgentCashFlowItemFactory(ModelFactory[AgentCashFlowItem]):
    __model__ = AgentCashFlowItem

class AgentShockCaseFactory(ModelFactory[AgentShockCase]):
    __model__ = AgentShockCase

class AgentNetWorthFactory(ModelFactory[AgentNetWorth]):
    __model__ = AgentNetWorth

class ExpenseSpikeFactory(ModelFactory[ExpenseSpike]):
    __model__ = ExpenseSpike

class DuplicateReviewGroupFactory(ModelFactory[DuplicateReviewGroup]):
    __model__ = DuplicateReviewGroup

class AnomalyReportFactory(ModelFactory[AnomalyReport]):
    __model__ = AnomalyReport

class AgentQuantMetricsFactory(ModelFactory[AgentQuantMetrics]):
    __model__ = AgentQuantMetrics
    # Map sub-models
    burn_rate = Use(AgentBurnRateFactory.build)
    survival_runway = Use(AgentSurvivalRunwayFactory.build)

class QuantReportFactory(ModelFactory[QuantReport]):
    __model__ = QuantReport
    metrics = Use(AgentQuantMetricsFactory.build)

# Scout Agent
class ScoutIntentFactory(ModelFactory[ScoutIntent]):
    __model__ = ScoutIntent

class SignalFactory(ModelFactory[Signal]):
    __model__ = Signal
    type = Use(random_signal_type)
    level = Use(random_signal_level)

class MarketDataSnapshotFactory(ModelFactory[MarketDataSnapshot]):
    __model__ = MarketDataSnapshot

class SearchResultFactory(ModelFactory[SearchResult]):
    __model__ = SearchResult

class IntelligencePayloadFactory(ModelFactory[IntelligencePayload]):
    __model__ = IntelligencePayload
    intent = Use(ScoutIntentFactory.build)
    signals = Use(lambda: SignalFactory.batch(2))
