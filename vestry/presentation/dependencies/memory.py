"""Current-user Dream profile dependencies."""
from vestry.application.services.dream_profile import DreamProfileFacade


def get_dream_profile_facade() -> DreamProfileFacade:
    from vestry.presentation.dependencies.providers import get_market_data_engine, get_runtime_store
    return DreamProfileFacade(market_data_provider=get_market_data_engine(), memory=get_runtime_store())
