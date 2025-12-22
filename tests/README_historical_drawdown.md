# Historical Drawdown Analysis - Test Documentation

## 概述

历史回撤分析功能的完整链路测试，验证从 QuantAgent 到 RiskModelEngine 的整个调用流程。

## 测试架构

```
┌─────────────────────────────────────────────────────────────────┐
│                    Test Flow                                     │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  1. Mock FireflySQLRepository                                   │
│     └─> Returns mock net_worth data (200万资产, 100万流动性)      │
│                                                                  │
│  2. Mock MarketDataEngine                                       │
│     └─> Returns mock historical crisis returns (2020/2008)      │
│                                                                  │
│  3. QuantAgent.analyze_historical_drawdown()                    │
│     ├─> Extracts portfolio holdings from net_worth              │
│     └─> Delegates to RiskModelEngine                             │
│                                                                  │
│  4. RiskModelEngine.analyze_historical_drawdown()               │
│     ├─> Fetches crisis data from MarketDataEngine              │
│     ├─> Calculates portfolio returns                            │
│     ├─> Uses Riskfolio-Lib for CVaR, MaxDD, VaR                │
│     └─> Returns HistoricalDrawdownAnalysis (纯数字)               │
│                                                                  │
│  5. Verify Results                                               │
│     ├─> Structure validation (no advice fields)                 │
│     ├─> Numerical accuracy                                      │
│     └─> Error handling                                          │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

## 运行测试

### 方式 1: 使用 pytest (推荐)

```bash
# 运行所有历史回撤测试
pytest tests/test_historical_drawdown_integration.py -v -s

# 运行特定测试
pytest tests/test_historical_drawdown_integration.py::TestHistoricalDrawdownFullChain::test_full_chain_2020_covid -v -s

# 运行并显示详细输出
pytest tests/test_historical_drawdown_integration.py -v -s --tb=short
```

### 方式 2: 使用独立脚本

```bash
# 直接运行脚本 (不需要 pytest)
python scripts/test_drawdown_chain.py
```

## 测试用例

### 1. `test_full_chain_2020_covid`
**目的**: 测试 2020 年 COVID 危机的完整分析流程

**验证点**:
- ✅ 正确提取投资组合持仓 (AAPL, TSLA, SPY, BTC-USD)
- ✅ 获取历史危机数据
- ✅ 计算回撤指标 (~35% peak-to-trough)
- ✅ 计算流动性蒸发 (~35万)
- ✅ 返回纯数字数据 (无建议文本)

**预期输出**:
```
📊 Current Net Worth: 1,500,000
💧 Current Liquid Assets: 1,000,000
📉 Peak-to-Trough Loss: 35.0% (525,000)
💸 Worst Month Loss: 400,000
💧 Liquidity Evaporated: 35.0% (350,000)
```

### 2. `test_full_chain_2008_gfc`
**目的**: 测试 2008 年金融危机的完整分析流程

**验证点**:
- ✅ 更深的回撤 (~57%)
- ✅ 更长的危机期 (6个月)
- ✅ 正确的场景元数据

### 3. `test_empty_portfolio_fallback`
**目的**: 测试无投资组合时的降级处理

**验证点**:
- ✅ 只有现金账户时返回零损失
- ✅ 不会崩溃

### 4. `test_portfolio_holdings_extraction`
**目的**: 测试从 net_worth 数据中提取投资组合持仓

**验证点**:
- ✅ 正确识别投资账户 (排除现金)
- ✅ 正确提取 ticker 符号
- ✅ 权重归一化 (总和 = 1.0)

### 5. `test_error_handling_sql_failure`
**目的**: 测试 SQL 失败时的优雅降级

**验证点**:
- ✅ 不抛出异常
- ✅ 返回空分析结果

### 6. `test_error_handling_market_data_unavailable`
**目的**: 测试市场数据不可用时的回退机制

**验证点**:
- ✅ 使用回退估算
- ✅ 返回有效结果

### 7. `test_model_has_no_advice_fields`
**目的**: 验证模型结构符合职责分离原则

**验证点**:
- ✅ 不包含 `verifiable_advice` 字段
- ✅ 只包含数值字段
- ✅ 符合 Quant 层职责 (数据，不解释)

## Mock 数据说明

### Mock Net Worth Data
```python
{
    "total_assets": 2000000.0,      # 200万总资产
    "net_worth": 1500000.0,         # 150万净资产
    "assets_breakdown": [
        {"name": "Assets:Brokerage:IBKR AAPL", "value": 500000.0},
        {"name": "Assets:Brokerage:IBKR TSLA", "value": 300000.0},
        {"name": "Assets:Brokerage:IBKR SPY", "value": 400000.0},
        {"name": "Assets:Crypto:BTC-USD", "value": 200000.0},
        {"name": "Assets:Bank:HSBC", "value": 600000.0},  # 现金 (应排除)
    ],
    "financial_structure": {
        "liquid_assets": 1000000.0,  # 100万流动性
    }
}
```

### Mock Crisis Returns (2020 COVID)
- **日期范围**: 2020-02-19 → 2020-03-23
- **回撤**: -34% peak-to-trough
- **最差单日**: -12% (Mar 16, 2020)
- **资产相关性**: AAPL, TSLA, SPY, BTC-USD (不同波动率)

### Mock Crisis Returns (2008 GFC)
- **日期范围**: 2008-09-15 → 2009-03-09
- **回撤**: -57% peak-to-trough
- **持续时间**: 6个月
- **更深的危机**: 模拟雷曼兄弟倒闭影响

## 验证清单

运行测试后，检查以下内容：

- [ ] ✅ 所有测试通过
- [ ] ✅ 返回的数据结构正确 (`HistoricalDrawdownAnalysis`)
- [ ] ✅ 不包含建议文本字段 (职责分离)
- [ ] ✅ 数值计算正确 (回撤、流动性蒸发)
- [ ] ✅ 错误处理优雅 (SQL失败、数据缺失)
- [ ] ✅ 投资组合提取正确 (排除现金账户)
- [ ] ✅ Riskfolio 指标计算正确 (CVaR, MaxDD, VaR)

## 预期输出示例

```
======================================================================
  Testing 2020_COVID Scenario
======================================================================
======================================================================
  Historical Drawdown Analysis Results
======================================================================
📅 Scenario: 2020_covid
📅 Period: 2020-02-19 → 2020-03-23
📅 Duration: 1 months

💰 Current State:
  Net Worth: 1,500,000
  Liquid Assets: 1,000,000

📉 Crisis Impact:
  Peak-to-Trough Loss: 35.0%
  Peak-to-Trough Amount: 525,000
  Worst Month Return: -12.0%
  Worst Month Loss: 180,000

💧 Liquidity Impact:
  Liquid Assets at Trough: 650,000
  Liquidity Evaporated: 350,000
  Liquidity Evaporated %: 35.0%

📊 Risk Metrics (Riskfolio):
  Max Drawdown: 35.0%
  Volatility (Annualized): 45.2%
  CVaR 95%: -15.3%

📈 Portfolio Holdings:
  AAPL: 35.7%
  TSLA: 21.4%
  SPY: 28.6%
  BTC-USD: 14.3%

✅ Model Structure Check:
  ✓ Contains only numerical data
  ✓ No advice/interpretation fields (Quant layer responsibility)
======================================================================
```

## 故障排查

### 问题: ImportError
**解决**: 确保安装了所有依赖
```bash
pip install -r requirements.txt
```

### 问题: Mock 数据不匹配
**解决**: 检查 `mock_net_worth_data` 和 `mock_crisis_returns` 的数据结构

### 问题: Riskfolio 计算失败
**解决**: 检查 `riskfolio-lib` 是否正确安装
```bash
pip install riskfolio-lib
```

## 下一步

测试通过后，这些数据将流向：
1. **Pipeline** → 接收 `HistoricalDrawdownAnalysis`
2. **Strategist** → 解读数据含义 ("这有多严重？")
3. **Presenter** → 生成最终建议 ("虽然你净资产200万，但在2020年这种行情下，你一个月会蒸发40万流动性")

