import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from datetime import date
from vestry.infrastructure.repositories.firefly_db import FireflySQLRepository
from vestry.config import settings

@pytest.fixture
def mock_pool():
    """Mock aiomysql pool and cursor."""
    pool = AsyncMock()
    conn = AsyncMock()
    cursor = AsyncMock()
    
    # Setup context managers
    pool.acquire.return_value.__aenter__.return_value = conn
    conn.cursor.return_value.__aenter__.return_value = cursor
    
    return pool, cursor

@pytest.mark.asyncio
async def test_get_net_worth_success(mock_pool):
    pool, cursor = mock_pool
    
    # Mock data: (name, type, currency_code, balance)
    # Assets: 1000 HKD (Base), 100 USD (Rate 7.8)
    # Liabilities: 500 HKD (Base)
    cursor.fetchall.return_value = [
        ("Bank HKD", "Asset", "HKD", 1000.0),
        ("US Stock", "Asset", "USD", 100.0),
        ("Credit Card", "Liability", "HKD", 500.0),
    ]

    with patch("vestry.infrastructure.repositories.firefly_db.aiomysql.create_pool", return_value=pool):
        repo = FireflySQLRepository()
        
        # Override rates for deterministic testing
        repo._rates = {"HKD": 1.0, "USD": 7.8}
        
        result = await repo.get_net_worth()
        
        # Expected:
        # Assets = 1000 * 1.0 + 100 * 7.8 = 1780.0
        # Liabilities = 500 * 1.0 = 500.0
        # Net Worth = 1280.0
        
        assert result["total_assets"] == 1780.0
        assert result["total_liabilities"] == 500.0
        assert result["net_worth"] == 1280.0
        
        # Check breakdown structure
        breakdown = result["assets_breakdown"]
        assert len(breakdown) == 2
        assert breakdown[0]["name"] == "US Stock" or breakdown[0]["name"] == "Bank HKD"
        assert sum(item["allocation"] for item in breakdown) == pytest.approx(1.0)

@pytest.mark.asyncio
async def test_get_net_worth_negative_asset(mock_pool):
    pool, cursor = mock_pool
    
    # Negative asset should be treated as liability
    cursor.fetchall.return_value = [
        ("Bank HKD", "Asset", "HKD", -200.0),
    ]

    with patch("vestry.infrastructure.repositories.firefly_db.aiomysql.create_pool", return_value=pool):
        repo = FireflySQLRepository()
        result = await repo.get_net_worth()
        
        assert result["total_assets"] == 0.0
        assert result["total_liabilities"] == 200.0
        assert result["net_worth"] == -200.0

@pytest.mark.asyncio
async def test_get_monthly_cashflow(mock_pool):
    pool, cursor = mock_pool
    
    # Mock data: (month, currency_code, income_raw, expense_raw)
    cursor.fetchall.return_value = [
        ("2024-01", "HKD", 50000.0, 20000.0),  # Net +30000
        ("2024-01", "USD", 0.0, 100.0),        # Expense 780 HKD
        ("2023-12", "HKD", 40000.0, 45000.0),  # Net -5000
    ]

    with patch("vestry.infrastructure.repositories.firefly_db.aiomysql.create_pool", return_value=pool):
        repo = FireflySQLRepository()
        repo._rates = {"HKD": 1.0, "USD": 7.8}
        
        result = await repo.get_monthly_cashflow(months=12)
        
        # Should return 2 entries (sorted desc by month)
        assert len(result) == 2
        
        # Jan 2024
        jan = result[0]
        assert jan["period"] == "2024-01"
        assert jan["income"] == 50000.0
        assert jan["expense"] == 20000.0 + (100.0 * 7.8) # 20780.0
        assert jan["net"] == 50000.0 - 20780.0
        
        # Dec 2023
        dec = result[1]
        assert dec["period"] == "2023-12"
        assert dec["net"] == -5000.0

@pytest.mark.asyncio
async def test_get_category_breakdown(mock_pool):
    pool, cursor = mock_pool
    
    cursor.fetchall.return_value = [
        ("Food", "HKD", 1000.0),
        ("Rent", "HKD", 15000.0),
        ("Software", "USD", 20.0), # 156 HKD
    ]
    
    with patch("vestry.infrastructure.repositories.firefly_db.aiomysql.create_pool", return_value=pool):
        repo = FireflySQLRepository()
        repo._rates = {"HKD": 1.0, "USD": 7.8}
        
        result = await repo.get_category_breakdown("Expense")
        
        # Should be sorted by amount desc
        assert result[0][0] == "Rent"
        assert result[1][0] == "Food"
        assert result[2][0] == "Software"
        
        # Verify formatting
        assert "15,000.00 HKD" in result[0][1]

