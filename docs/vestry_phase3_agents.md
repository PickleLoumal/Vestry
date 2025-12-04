# Vestry 阶段三（LLM Family 接入）说明

本阶段交付最小“生成→验证”闭环：Scout/Guardian/Quant/Strategist，并在 FastAPI 中暴露 `/agents/deepscan` 占位接口。

## 目录结构
- `vestry/agents/scout.py`：情报搜集占位（返回 mock 新闻/价格，可未来接 Tavily/OpenBB）。
- `vestry/agents/guardian.py`：基础校验（检查费用汇总行、缺失字段），可扩展为对抗式验证。
- `vestry/agents/quant/`：Quant 包（loader/analytics/simulations/reports/agent），拉取 Firefly → Beancount → BQL 费用/收入汇总，计算月度现金流、burn rate、runway，并提供 shock 场景模拟。
- `vestry/agents/strategist.py`：聚合输出，生成建议状态与摘要。
- `vestry/agents/pipeline.py`：封装 Scout→Quant→Guardian→Strategist 流程。
- `vestry/brain/main.py`：新增 `/agents/deepscan` 路由调用 pipeline。

## 使用方式
1) 启动 vestry-brain（确保 `.env.local` 有 Firefly API 配置）：
   ```bash
   source venv/bin/activate
   uvicorn vestry.presentation.app:app --reload --port 8000
   ```
2) 调用占位接口：
   ```bash
   curl -X POST "http://127.0.0.1:8000/agents/deepscan" \
     -H "Authorization: Bearer <VESTRY_BRAIN_TOKEN>" \
     -H "Content-Type: application/json" \
     -d '{"portfolio":["AAPL","0700.HK"]}'
   ```
   返回包含 `scout`（mock）、`quant.metrics`（费用/收入、现金流、burn/runway/shock），`issues`（Guardian 校验）和 `status/advice`。

## 设计取舍与扩展点
- **mock Scout**：避免外部依赖，后续可接搜索/行情源。
- **Guardian 简化**：仅做结构/非空校验，后续可引入 DeepEval、自定义规则、对比权威行情。
- **Quant 数据量**：默认 `limit=1000`、`max_pages=50`，可根据账本规模调整。
- **缓存沿用**：Beancount 注水仍走 `hydrate_beancount` 缓存机制，减少 Firefly 调用。
- **鉴权**：沿用 `VESTRY_BRAIN_TOKEN` Bearer 校验，未设置则本地开发放行。

## 验收
- `docker compose up vestry_brain` 后，调用 `/agents/deepscan` 能返回含 `quant.expenses` 的结果。
- Guardian 能在刻意造假（如非 Expenses 前缀）时返回 issues。

## 后续路线（阶段四/五参考）
- 替换 mock Scout 为真实数据源；Quant 增加更多 BQL/风险计算；Guardian 引入对抗验证。
- Strategist 接入 LLM 生成自然语言报告并附带审计引用。 
