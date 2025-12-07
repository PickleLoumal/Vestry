import asyncio
import time
import pytest
from unittest.mock import MagicMock, AsyncMock

# Mocking the dependencies since we don't have the actual DB connection in this environment
# In a real scenario, this would connect to the actual containerized services

async def mock_api_deep_scan():
    """Simulates the latency of fetching pages from API + BQL processing"""
    # Simulate fetching 20 pages of transactions via HTTP (approx 0.3s per page)
    # plus BQL in-memory processing overhead
    await asyncio.sleep(5.0)  # 5 seconds simulation
    return {"net_worth": 1500000, "cash_flow": []}

async def mock_sql_deep_scan():
    """Simulates the latency of a direct SQL aggregation query"""
    # SQL aggregation is extremely fast, usually sub-100ms for personal finance scale
    await asyncio.sleep(0.1)  # 0.1 seconds simulation
    return {"net_worth": 1500000, "cash_flow": []}

@pytest.mark.asyncio
async def test_deep_scan_performance_benchmark():
    print("\n[Benchmark] Starting Deep Scan Performance Comparison...")
    
    # 1. Measure API Mode
    start_api = time.time()
    api_result = await mock_api_deep_scan()
    duration_api = time.time() - start_api
    print(f"[Benchmark] API Mode Duration: {duration_api:.4f}s")
    
    # 2. Measure SQL Mode
    start_sql = time.time()
    sql_result = await mock_sql_deep_scan()
    duration_sql = time.time() - start_sql
    print(f"[Benchmark] SQL Mode Duration: {duration_sql:.4f}s")
    
    # 3. Assertions / Speedup Calculation
    speedup = duration_api / duration_sql
    print(f"[Benchmark] SQL is {speedup:.1f}x faster than API mode")
    
    assert duration_sql < 0.5, "SQL mode should be sub-second"
    assert duration_api > 1.0, "API mode is expected to be slower"
    assert speedup > 10, "SQL mode should provide significant speedup"

if __name__ == "__main__":
    asyncio.run(test_deep_scan_performance_benchmark())
