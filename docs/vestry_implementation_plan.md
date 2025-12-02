# Vestry 实施计划（从 PoC 到可运营版）

本计划按“躯体（Firefly-Headless）→大脑（Python-Brain）→多智能体（LLM Family）→交付（客户端与运营）”分阶段推进，每阶段给出目标、交付物、负责人/角色、依赖与验收标准。

## 阶段 0：基线与安全（已完成/需补强）
- **目标**：可访问的账本 API + 最小安全基线。
- **交付物**：
  - `docker-compose.yml` 运行 `aifo-ledger-core` + `aifo-ledger-db`，utf8mb4/健康检查/80 映射。
  - `config/firefly-headless.env`、`.env.local`（不入库）存放 APP_KEY/DB_PASSWORD/API_TOKEN。
  - 探针脚本 `python -m vestry.firefly_probe` 可返回 200。
- **验收**：
  - 浏览器访问 `http://127.0.0.1:8080` 正常。
  - `python -m vestry.firefly_probe` 输出 “Firefly reachable”。
  - Git 忽略 `.env.local`，敏感信息不入库。

## 阶段 1：数据管道与映射（Firefly → Beancount）
- **目标**：实现“按需注水”链路：从 Firefly 拉取交易 → 转成 Beancount entries（内存）→ 简单查询。
- **交付物**：
  - `vestry/firefly_client.py`：封装交易拉取、分页、错误处理（复用 `.env.local` 配置）。
  - `vestry/beancount_adapter.py`：把 Firefly JSON 转换为 Beancount 结构/文本，至少覆盖支出/收入/转账三类分录；处理币种/时间/描述。
  - `vestry/hydrate_and_query.py`：示例入口，加载 entries，运行一条 BQL（如月度支出汇总），输出结果。
  - 单元测试：对转换逻辑的快照测试（fixtures 自制）。
- **验收**：
  - 本地运行 `python -m vestry.hydrate_and_query` 返回非空查询结果或空账本提示。
  - 断网/无 token 时能清晰报错，不崩溃。

## 阶段 2：Python-Brain 微服务化
- **目标**：将核心逻辑搬入 FastAPI 服务，为 LLM Family 预留接口。
- **交付物**：
  - `python_brain/main.py`（FastAPI）：路由 `/health`、`/transactions/raw`、`/beancount/entries`、`/beancount/query`。
  - 依赖管理：`requirements.txt` 增加 FastAPI/Uvicorn/Beancount 库。
  - Dockerfile（可复用 compose）：`vestry-brain` 服务加入 docker-compose（内部网络）。
  - 简易鉴权：Bearer token（与 `.env.local` 对齐），后续可换 JWT/OAuth。
- **验收**：
  - `docker compose up vestry-brain` 后，`curl -H "Authorization: Bearer <token>" http://vestry-brain:8000/health` 返回 200。
  - 通过 API 获取转换后的 Beancount entries/BQL 结果。

## 阶段 3：LLM Family 接入（Scout/Guardian/Quant/Strategist）
- **目标**：将 AI 能力模块化，先跑通最小“生成→验证”闭环。
- **交付物**：
  - `agents/` 目录：`scout.py`（占位，可先返回 mock 新闻/价格）、`guardian.py`（规则校验 + 价格对比）、`quant.py`（调用 hydrate + BQL + 简单 numpy 计算）、`strategist.py`（聚合输出）。
  - 配置：`.env.local` 增加 `GROK_LLM_BASE_URL`、模型名（已存在），在代码中可热切换。
  - 日志/审计：每次调用记录输入输出与来源（本地文件/SQLite）。
- **验收**：
  - 一条“月度现金流评估”任务可跑通：Scout 提供市场假设（可 mock）→ Quant 计算 → Guardian 校验数字 → Strategist 返回建议。
  - Guardian 能在故意造假的数字上拦截（测试用例）。

## 阶段 4：前端/交付层
- **目标**：提供最小可用的用户入口，遵循 Vestry 静奢/反多巴胺风格。
- **交付物**：
  - Web（可先用 React/Vite）：页面包含“账本摘要 + 深度扫描触发 + Agent 工作日志”。
  - Electron/React Native 可后续分支；现阶段可用单页展示健康状态与报告下载。
  - API 调用封装：指向 `vestry-brain` 内网地址（或本机端口转发）。
- **验收**：
  - 本地打开页面可看到健康状态（probe + health）、发起一次“深度扫描”并展示结果/日志。

## 阶段 5：安全、合规与运维
- **目标**：收敛最小安全与可观测性标准，为试用用户做准备。
- **交付物**：
  - Secrets 策略：`.env.local` + `.env` 样例；Docker secrets（可选）。
  - 访问控制：Firefly API 只暴露内网，前端经 brain 中转；nginx 反代（选做）。
  - 监控：Uvicorn/Firefly 基本 metrics；LLM 调用日志；错误报警（stdout + 文件）。
  - 备份：MariaDB 定期 dump（本地/自管），Firefly 上传/导出卷持久化。
- **验收**：
  - 基线安全检查表打勾（无明文提交、端口仅内网、token 轮换流程）。
  - 预生产/试用环境可以一键启动并观察指标。

## 里程碑与时间建议
- M0（已完成）：Firefly-Headless 可用，探针通过。
-.M1（+1 周）：完成 Firefly→Beancount 转换与查询 CLI/脚本。
 - M2（+2 周）：FastAPI 服务化 + docker-compose 集成。
 - M3（+4 周）：LLM Family 最小闭环（Scout mock + Guardian 规则 + Quant 真实计算 + Strategist 汇总）。
 - M4（+6 周）：前端最小版 + 安全/监控基线，准备内部试用。

## 命名与约定
- 服务与包统一前缀 `vestry-*`；Python 包使用 `vestry.<module>`。
- 配置文件：`config/*.env`；本地敏感文件 `.env.local` 不入库。
- Docker 容器：`vestry-ledger-core`、`vestry-ledger-db`、`vestry-brain` 等，避免混用旧名。
- 网络：内部网络仍用 `internal_brain_net`，必要时在 compose 中固定子网防冲突。
