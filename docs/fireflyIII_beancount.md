作为您的技术顾问，我为您设计了一套 **"主从分离，按需转化"** 的协作模式。

在这种架构下，**Firefly III 是“数据库”（Source of Truth）**，而 **Beancount 是“计算运行时”（Runtime Environment）**。它们绝不是简单的同步关系，而是**数据源**与**分析引擎**的关系。

以下是它们配合的具体技术流（Pipeline）：

### 1\. 核心机制：即时“注水” (On-the-Fly Hydration)

为了避免数据冲突，我们**不维护**两份完全一样的永久账本。相反，当 **Quant (精算师)** 需要工作时，Python-Brain 会动态地将 Firefly 的数据“翻译”给 Beancount 吃。

#### 工作流步骤：

1.  [cite\_start]**Extract (提取)**: Quant 智能体通过 API (`GET /api/v1/transactions`) 从 **Firefly** 拉取特定时间段或账户的 JSON 数据 [cite: 169, 170]。
2.  **Transform (转化)**: Python-Brain 中的一个转换器函数（Adapter）将 Firefly 的 JSON 对象转化为 Beancount 的 Python 对象结构（或纯文本格式）。
      * *Firefly:* `{"amount": "100", "currency_code": "USD", "destination_name": "Apple Inc"}`
      * *Beancount:* `2025-11-30 * "Apple Inc" ... Assets:Cash -100 USD ... Expenses:Tech 100 USD`
3.  **Load & Compute (加载与计算)**: 这些数据被加载到内存中的 Beancount 上下文 (`entries`)。
4.  **Execute (执行)**: Quant 在内存中对这份 Beancount 数据运行 BQL (Bean Query Language) 或进行税务计算。
5.  **Discard (销毁)**: 计算完成后，内存释放，结果返回给 **Strategist**。Firefly 里的数据保持不变。

### 2\. 场景演示：它们如何处理复杂任务

#### 场景 A：投资组合深度分析 (The Portfolio Deep Dive)

**痛点**：Firefly 只能记录“花了多少钱买股票”，很难计算“这笔股票现在的精确收益率（XIRR）和每笔买入的成本基准（Cost Basis）”。

  * **配合流程**：
    1.  **Firefly** 记录资金流出：`2024-01-01 Transfer $10,000 to Interactive Brokers`.
    2.  [cite\_start]**Scout (搜集者)** 抓取最新的股票价格和拆股信息 [cite: 37, 230]。
    3.  **Python-Brain** 将 Firefly 的资金流记录转化为 Beancount 的 `pad` 和 `balance` 指令。
    4.  **Quant** 调用 **Beancount** 库特定的函数（如 `beancount.plugins.unrealized`），结合 Scout 抓回来的实时股价。
    5.  **输出**：Quant 生成一张包含未实现盈亏、税务负担的精确报表。

#### 场景 B：未来沙箱模拟 (What-If Simulation)

**用户提问**：“如果我明年辞职去创业，现金流能撑多久？”

  * **配合流程**：
    1.  **Quant** 从 **Firefly** 拉取过去 12 个月的真实支出数据（基准线）。
    2.  **Quant** 在内存中构建一个 Beancount 环境，**注入**假设的未来交易：
          * `2026-01-01 * "Quit Job" ... Income:Salary 0 USD`
          * `2026-02-01 * "Server Cost" ... Expenses:Hosting 200 USD`
    3.  **Beancount** 运行检查 (`bean-check`) 并按月推演余额。
    4.  **Quant** 找到余额变为负数的那个日期，返回给 **Strategist**。
    5.  **安全机制**：因为这是在 Beancount 的内存沙箱中进行的，**Firefly 中的真实账本完全不会被弄脏**。

### 3\. 代码层面的伪代码实现

这就是 **Python-Brain** 内部如何指挥两者配合的逻辑：

```python
# python_brain/agents/quant.py

import firefly_client
from beancount import loader
from beancount.query import query

class QuantAgent:
    def analyze_financial_health(self, user_id):
        # 1. 从 Firefly (左脑) 获取原始数据
        # 这是“绝对事实”
        raw_transactions = firefly_client.get_transactions(start_date="2024-01-01")
        
        # 2. 转化为 Beancount 格式 (内存中)
        # 这是为了让 Beancount 能读懂
        beancount_entries = self.transform_json_to_beancount(raw_transactions)
        
        # 3. 注入 Scout 搜集的市场数据 (如今日汇率、股价)
        market_prices = scout_agent.get_latest_prices()
        beancount_entries.extend(market_prices)
        
        # 4. 利用 Beancount (右脑工具) 进行复杂计算
        # 例如：计算不同币种下的总净资产
        bql_query = "SELECT sum(convert(position, 'USD'))"
        rtypes, rrows = query.run_query(beancount_entries, query_string)
        
        # 5. 返回结果，不写入 Firefly
        return rrows
```

### 总结

  * **Firefly III** 是 **仓库**：负责进货、出货、盘点（CRUD、API、持久化）。
  * **Beancount** 是 **加工车间**：负责把原材料拿出来进行精细加工、拆解、组装（复币种计算、模拟、税务分析）。
  * **Python-Brain** 是 **传送带**：负责把仓库的东西搬到车间，加工完再把报告送给老板（用户）。

这种配合既保留了 Firefly 的易用性和 API 优势，又完美利用了 Beancount 在您需要的 **Quant (量化)** 领域的强大计算能力。