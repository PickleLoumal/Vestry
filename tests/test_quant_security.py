"""Security regression for request-scoped Quant ledger tenancy."""

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.agents.quant.agent import QuantAgent
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.orchestrator.runtime_context import set_runtime_identity


class TestQuantAgentSecurity:
    """Quant resolves the ledger repository from the active runtime identity."""

    def test_sql_repo_resolves_from_runtime_identity_without_agent_mutation(self):
        agent = QuantAgent(
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        )
        default_repo = agent.sql_repo

        with ledger_owner_scope("demo-user"):
            ledger_scoped_repo = agent.sql_repo

        with set_runtime_identity(user_id="chat-user", session_id="sess-1"):
            runtime_scoped_repo = agent.sql_repo

        assert default_repo is agent.sql_repo
        assert ledger_scoped_repo.owner_user_id == "demo-user"
        assert runtime_scoped_repo.owner_user_id == "chat-user"
        assert agent.sql_repo is default_repo
