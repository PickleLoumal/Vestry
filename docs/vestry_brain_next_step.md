# Vestry 下一步：Python-Brain 入场前的 Firefly 探针

在 Firefly-Headless (ledger_core + ledger_db) 已经跑通的基础上，先增加一个 Vestry 自用的探针脚本，验证 API 可访问并能读到账本数据。这是 Python-Brain/Quant/Guardian 上线前的最小闭环。

## 1. 准备

- 确保 `docker compose up -d` 已启动 `aifo-ledger-core` 和 `aifo-ledger-db`，浏览器可打开 `http://127.0.0.1:8080`。
- 在 `config/.env.local` 中填好：
  - `FIREFLY_API_URL`（默认 `http://localhost:8080`）
  - `FIREFLY_API_TOKEN`（Firefly Profile -> Personal Access Tokens）

## 2. 安装依赖

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 3. 运行探针

```bash
python -m vestry.firefly_probe
```

预期输出：

```
[vestry:probe] Firefly reachable.
[vestry:probe] Sample entry -> 2024-01-01 | Salary | amount=5000 USD
```

若账本为空，会提示空结果；若连接失败或 Token 错误，会直接返回错误并退出。

## 4. 接下来做什么

- 用这个探针做 CI/预检，确保 Firefly API 正常，再让 Python-Brain/Quant 调用。
- 后续将继续扩展：把 JSON 转换为 Beancount entries（参照 docs/fireflyIII_beancount.md），并在同一包下实现简单的 hydration 函数。
