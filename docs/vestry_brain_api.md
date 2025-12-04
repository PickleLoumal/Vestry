# Vestry Brain (FastAPI) 使用说明 — 阶段二

Vestry Brain 将 Firefly 账本注水为 Beancount，并提供 BQL 查询接口，供前端/LLM Family 调用。

## 环境配置
- `config/.env.local` 需包含：
  - `FIREFLY_API_URL`、`FIREFLY_API_TOKEN`
  - 可选：`VESTRY_BRAIN_TOKEN`（若设置，则所有请求需携带 `Authorization: Bearer <token>`）

## 启动方式
本地开发：
```bash
source venv/bin/activate
uvicorn vestry.presentation.app:app --reload --port 8000
```

（可在 `docker-compose.yml` 中添加 `vestry_brain` 服务，端口建议映射 `127.0.0.1:8000:8000`。）

## API 列表
- `GET /health`  
  - 依赖：Bearer token（若配置）。  
  - 作用：快速检查服务与 Firefly API 可达性。

- `GET /transactions/raw?page=1&limit=50`  
  - 作用：原始 Firefly 交易 JSON，便于排查。

- `GET /beancount/entries?limit=500&max_pages=20&use_cache=true`  
  - 作用：返回 Beancount 文本（含 open 指令），用于下游计算。  
  - 返回字段：`beancount` 文本、`transactions` 数量、`generated_at`、`source`。

- `POST /beancount/query`  
  - 请求体：
    ```json
    { 
      "query": "SELECT account, sum(position) WHERE account ~ '^Expenses' GROUP BY account",
      "limit": 500,
      "max_pages": 20,
      "use_cache": true
    }
    ```
  - 返回：`headers`、`rows`、`generated_at`、`source`。Beancount 解析错误或 BQL 错误会返回 400。

## 缓存策略
- 内存缓存 Beancount 文本，TTL 120 秒，按 `(limit, max_pages)` 分键。`use_cache=false` 可强制刷新。

## 后续扩展口
- 预留 `/agents/deepscan` 等路由可在阶段三接入 LLM Family。
