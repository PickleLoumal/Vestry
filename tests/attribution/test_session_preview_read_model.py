from unittest.mock import AsyncMock

import pytest

from vestry.application.services.analysis import AnalysisService
from vestry.application.services.session_history import RuntimeSessionHistoryBackend


@pytest.mark.asyncio
async def test_navigation_preview_never_restores_history_or_hydrates_proposals():
    store = AsyncMock()
    store.retrieve_session_preview.return_value = [
        {"id": "turn", "preview_text": "Cash is 12.50 HKD."}
    ]
    proposals = AsyncMock()
    service = AnalysisService(
        RuntimeSessionHistoryBackend(store), proposal_service=proposals
    )
    result = await service.get_session_history("session", user_id="owner", preview=True)
    assert result == [{"id": "turn", "preview_text": "Cash is 12.50 HKD."}]
    store.retrieve_session_preview.assert_awaited_once_with("session", user_id="owner")
    store.retrieve_session_history.assert_not_called()
    store.get_posthoc_verifications.assert_not_called()
    proposals.get_group_document.assert_not_called()
