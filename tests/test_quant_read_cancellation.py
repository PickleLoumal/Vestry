"""A failed report owns and drains its concurrent reads."""

import asyncio
from datetime import date
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.agents.quant.agent import QuantAgent
from vestry.ledger.repositories.fx import MissingFxRatesError


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True])
async def test_quant_failure_or_cancellation_drains_sibling_reads(cancel):
    active = set()
    started = asyncio.Event()
    trigger = asyncio.Event()

    class Repo:
        async def connect(self):
            pass

        async def resolved_ledger_id(self):
            return str(uuid4())

        async def get_reporting_currency(self):
            return "USD"

        def __getattr__(self, name):
            async def read(*_args, **kwargs):
                task = asyncio.current_task()
                active.add(task)
                if len(active) == 6:
                    started.set()
                try:
                    if name == "get_cashflow_breakdowns" and kwargs.get("tag") is None:
                        await trigger.wait()
                        raise MissingFxRatesError([{"from": "HKD", "to": "USD"}])
                    await asyncio.Event().wait()
                finally:
                    active.remove(task)

            return read

    agent = QuantAgent(market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER)
    agent.sql_repo = Repo()
    report = asyncio.create_task(agent.perform_deep_scan(as_of=date(2026, 10, 9)))
    try:
        await asyncio.wait_for(started.wait(), 1)
        if cancel:
            report.cancel()
        else:
            trigger.set()
        with pytest.raises(asyncio.CancelledError if cancel else MissingFxRatesError):
            await report
        assert not active
    finally:
        for task in list(active):
            task.cancel()
        await asyncio.gather(*active, return_exceptions=True)
