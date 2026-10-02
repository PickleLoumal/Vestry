# Runtime 故障定位：第二轮 Sentry 审视与实现

审视日期：2026-09-28。范围：桌面 Electron 主进程、renderer、Python sidecar，重点为 chat / VestryLoop / 模型请求 / 工具执行。本文记录本地实现与验证；不代表已发布，也不代表 Sentry 云端已接收这些事件。

## 目标与发现

排查目标是：用户反馈某次工具失败后，能通过 session / call ID 找到原始错误、同一次 runtime 的上下文、失败的模型或工具调用、实现位置与发布版本。

第一轮补齐了错误发生次数：已捕获但被恢复的工具失败也会进入 Issues。第二轮发现剩余问题：

1. 只有孤立错误，缺少一次运行内部各阶段的时间与父子关系。
2. 普通结构化日志被格式化为文本，无法稳定关联每个工具调用。
3. provider 原生 web search 不经过本地 ToolScheduler，存在独立的观测缺口。
4. 反馈只进入 hosted feedback service，没有 Sentry User Feedback 的结构化排查入口。
5. 仅有 release 名称不足以保证回到出错版本的源码，需要 commits、Source Maps 和 Python code mappings 配合。
6. 新日志接入若通过 `sentry_sdk.logger` 的隐式包属性访问，会依赖其他模块的导入顺序。独立 Python 进程中该属性不存在，日志本身可以终止对话。

## 实现后的信息结构

```text
session_id（同一会话，多次运行）
  run_id → trace_id（同一运行及其恢复片段）
    invoke_agent Vestry
      admission / retrieval / model_loop / verification
      chat <requested model>（每次请求/重试分别记录）
      execute_tool <tool>（每次调用分别记录）
        Error event ↔ tool span ↔ structured logs
```

模型请求和工具调用各自计时；异步 provider pump 和并发工具分别建立 scope，避免一个工具覆盖另一个工具的活动 Span。一个 runtime 最后成功，并不抹去中途工具失败或 provider 重试。

| 能力 | 实际接入 | 排查用途 |
| --- | --- | --- |
| Issues / Error Monitoring | Python WARNING 及以上、所有失败工具结果、renderer 传输/协议故障；错误采样 100% | 查看失败原因、次数、栈、cause chain、版本、用户与工具身份 |
| Agent Tracing / Traces | `gen_ai.invoke_agent`、`gen_ai.chat`、`gen_ai.execute_tool`；同意诊断时 runtime 采样 100% | 查看哪个阶段或工具慢、哪次模型请求失败、之后是否恢复 |
| AI usage | provider、请求模型、response ID、provider turn、retry attempt；仅记录 provider 明确报告的输入/输出/cache/reasoning tokens | 对比失败、重试和 token 开销；不伪造实际响应模型或未报告用量 |
| Conversations 关联 | 使用现有 session ID 设置 conversation ID | 将同一会话里的多次运行关联起来；不上传完整聊天内容 |
| Structured Logs | structlog 在字符串化前接入一次；关闭 SDK 的重复 stdlib Logs 转发 | 按 trace、run、session、call、tool、error code 检索运行细节 |
| Breadcrumbs | 保留已有操作历史；每次 runtime 清理继承的旧 breadcrumbs | 错误前的局部上下文；更长时间线通过 Logs 查询 |
| User Feedback | 用户提交反馈且勾选 diagnostics、启用 crash reporting 后，向 Sentry 发送反馈副本与引用 | 从用户原话进入 session / tool 排查；hosted outbox 重试不重复镜像 |
| Source / Releases | 保留 JS Debug IDs、原始栈、source context；工具记录源码文件/函数/行号；Vite 发布添加自动 commit 关联 | 跳到对应代码；云端 source mappings 和发布上传仍需实际验证 |
| Metrics | 复用原有 product / AI aggregates，仍由 product analytics 选项控制 | 趋势观察；不把高基数 call ID 塞进聚合维度 |

输入/输出 token 为 provider 的总数；cache 与 reasoning 是子集，不再次加到总数中。Sentry 能否计算价格取决于它是否支持相应模型价格；本地测试不证明云端费用准确性。

### 一个失败工具携带什么

- `user.id`：可验证的账户 UUID；不会把开发模式 bearer principal 当用户 ID 上传。
- `runtime`、`provider`、`model`、`session_id`、`run_id`、`call_id`、`tool_name`、`provider_turn`。
- 原始异常类型、message、stack、cause chain；返回失败则保留 outcome / error code / error message / exit code / execution ID 等实际存在的字段。
- `code.file.path`、`code.function.name`、`code.line.number`：可解析的 handler 源码位置；没有 Python code object 的 callable 不伪造位置。
- 对应 Trace / Span、时长、成功/失败状态、release / environment。
- `error.type` 使用错误码或异常类，避免每条错误内容生成一种统计分类。

返回式失败没有原始 thrown exception 时，不伪造异常栈；sidecar 的 `attach_stacktrace` 可提供报告位置，handler code location 提供执行入口。真实异常保留原始栈。

### 原生工具与反馈

Provider 原生 `web_search` 的 start / complete / failed 事件，由现有 model-loop 生命周期 owner 创建工具 Span。显式失败和 provider 重试时关闭未完成搜索，都经过同一诊断出口。不会复制查询内容到 Logs。

Chat 点踩消息只有一个失败工具时，反馈携带该工具的 call ID/name；多个失败工具时只附会话/interaction 信息，避免猜错关联。Sentry feedback 不使用全局 `lastEventId()` 猜测关联事件；只有显式传入 event ID 才做原生 event association。当前 chat 后端错误不会自动把 sidecar event ID 跨进程回传，排查通过引用标签完成。

### 日志故障不能再中断业务

保留 `from sentry_sdk import logger as sentry_logger` 的显式子模块导入。structlog → Sentry Logs 的唯一桥接入口隔离 SDK 异常，在原有本地日志记录 `sentry_log_error`，不递归上报、不改变工具返回结果。

移除额外的 `runtime.started` SDK 直调：起点已经由 root Span 表达，结束由现有结构化日志记录。Sentry 反馈副本捕获失败同样不能阻止原有 hosted feedback 提交。

## 操作示例：用户说 analysis_exec 失败

1. 打开 Sentry Feedback，读取反馈中的 `session_id`，如果有则读取 `call_id` / `tool_name`。用户仅在外部聊天中描述故障时，先按账户 ID、时间和 release 缩小范围。
2. 在 Issues / events 里搜索：

   ```text
   log_event:tool_invocation_completed tool_name:analysis_exec
   session_id:<session-id> call_id:<call-id>
   ```

   这些是自定义标签。跨项目查询时同时选择 sidecar、renderer、desktop 项目；不要沿用排除 warning 的 saved filter。
3. 打开具体 event occurrence，读取 outcome、`contexts.log.details`、异常栈及 source location。Issue 是分组，一次调用是 occurrence；同一 Issue 下仍能有多次失败。
4. 从 event 的 trace context 进入 Trace，检查对应工具 Span、前一轮模型请求、retry attempt、后续恢复与验证。Logs 用 `trace:<trace-id>` 查询，或通过 run/session/call 自定义属性筛选。
5. 用 release 关联的提交及 source map/code mapping 打开源码；结合原始错误修复。用户数据相关错误可能仍需要明确的复现输入，日志并不自动构成可执行复现案例。
6. 用针对性测试验证后发布，再检查同一 release 的故障是否消失。关闭 Issue 或出现新 suspect commit 都不能单独证明根因已修复。

## 云端与发布配置：尚未执行的具体项

本地 Sentry CLI 可用，但 `sentry-cli info` 返回需要 auth token；当前进程无 `SENTRY_AUTH_TOKEN`。本轮没有读取云端项目设置、创建告警、上传 source maps 或投递生产测试事件。

| 项目 | 应配置/验证的内容 | 验收证据 |
| --- | --- | --- |
| 项目访问与数据摄取 | 三个项目的 DSN、region、环境筛选、Logs/Tracing 配额和服务端过滤 | 指定 release 的测试 event/log/trace 在目标项目可检索 |
| GitHub Integration | 连接实际仓库；启用 commit tracking / stack trace linking | 真实 event 栈链接跳到该 release 对应提交 |
| Python Code Mappings | 根据打包后真实 frame filename 设置 Stack Trace Root 和仓库 Source Code Root | sidecar 的实际 frame 可跳到 `vestry/…` 对应行；不能用 JS sourcemap 代替 |
| JavaScript Source Maps | 保持 existing Vite plugin / desktop CLI 的 Debug ID inject + upload；先上传再发布 | 生产 renderer 与 main 错误还原为原始 TS/TSX 文件和行号 |
| Release commits | Vite `setCommits.auto`；首次 release 可无上一个 release，后续验证比较范围 | Release 页面列出预期提交，不仅名称一致 |
| Issues 告警 | 新 issue / 回归 issue；覆盖 `tool_invocation_completed` 和恢复型 WARNING；不要只依赖崩溃告警 | 测试失败触发预期通知，重试警告可被检索 |
| 故障趋势 | 按 tool / model / release 查看错误数、受影响用户、错误率与持续时间；用 Trace 的成功调用作为分母 | 工具失败后整轮成功的情况仍计入工具错误 |
| Retention / quota | 核对当前计划支持的保留期、预算、rate limits、discarded events | 项目 Usage 与客户端错误无未解释的缺口 |

这 5 位内测用户适合先使用已授权诊断的完整 runtime 采样。业务量上升后按实际配额与请求量调整；Sentry 服务端配额/限流不受客户端 `sample_rate=1` 保证。

## 有意未开启的功能

Replay、截图、native minidumps、局部变量和全量 prompt/tool payload 未开启；当前诊断授权及文案不包括这些数据。Profiling 用于已确认的性能热点定位，Crons 用于独立调度任务，Release Health 的自动 session 统计也未在本轮启用。它们不是本次 runtime 工具失败定位所必需的，不能把“使用完整功能”当作开启所有采集开关。

既有 consent、凭证过滤、业务写入授权、工具权限和取消语义保持。实验应删除造成信息丢失的冗余路径，同时保留有行为反例的边界。

仍有物理限制：无网络、进程被强杀、未被记录/抛出的错误、SDK 事件大小限制、云端过滤与配额，都可能造成不可见。当前没有持久化离线 Sentry envelopes。前端传输错误以 IDs 跨项目关联，本轮没有注入跨进程分布式 tracing headers。

## 验证与消融证据

实际 Python SDK 使用内存 Transport，不向云端发送测试内容：

- 两个用户、两个 runtime、每轮并行成功/失败工具：error / span / logs 的 Trace 和 call identity 一致，用户隔离；工具失败后整轮仍能成功。
- 关闭诊断：无事件；运行完成前撤回诊断：没有 transaction 或 gen_ai child span 发出。
- 原生 web search 失败：存在失败工具 Span 与对应 error event；模型请求仍可成功，真实 token 子集正确。
- Provider 失败后重试：请求逐次记录，恢复警告保留实际 exception。
- SDK logger 故障消融：未隔离桥接会抛错中断；隔离后工具完成，故障原因进入本地日志。
- 独立进程显式 logger 导入验证，避免同进程其他测试预先导入子模块掩盖问题。
- 前端验证授权/撤回、Logs 过滤、反馈精确引用、SDK feedback 故障、hosted outbox 重试不重复镜像。

可重跑测试：

```sh
source venv/bin/activate
pytest tests/test_sentry_logger_import.py tests/test_sentry_runtime_telemetry.py tests/test_model_tool_loop.py tests/test_model_tool_input_recovery.py tests/test_vestry_loop_engine.py tests/test_sentry_diagnostics.py tests/orchestrator/test_tool_diagnostics.py tests/orchestrator/test_tool_scheduler.py tests/test_desktop_serve.py tests/test_desktop_release_contract.py -q
node --test desktop/test/sentry.test.cjs
```

本轮证据保存在 `artifacts/sentry-runtime-20260928/`。上一轮错误捕获消融、已证明的前端历史失败，见 [SENTRY_CHAT_COVERAGE.md](SENTRY_CHAT_COVERAGE.md)。未进行真实 Electron UI 操作、构建、发布、线上注入或重新运行用户的真实 DeepSeek/沙箱任务。

本轮验证结果：

- 合并当前并行改动后：后端 **232 passed / 1 failed**。失败为 `test_financial_mission_commit_continues_same_turn_with_full_catalog` 导入已被另一工作删除的 `FinancialMissionBinding`；没有修改该并行重构或旧测试。此前快照同组测试为 231 passed，之后增加了两个诊断测试用例。
- 前端针对性测试 **74 passed**；Electron shared scrubber **5 passed**。
- Renderer desktop-release 与 Electron TypeScript 检查通过；本轮核心 Python 文件 lint 通过，相关 diff whitespace 检查通过。
- `tests/test_sentry_logger_import.py` 与 `tests/test_sentry_runtime_telemetry.py` 合计 **9 passed**，包含 SDK 导入、故障消融、并发身份、native search、重试用量及撤回诊断。

并行工作区不是冻结快照。上述失败属于检查时实际观察到的状态，后续其他 agent 完成其重构后应按最新源码重新确认；不能把历史通过数写成当前全量通过。

## 官方依据

- [Python Agent Tracing：手动接入](https://docs.sentry.io/platforms/python/agent-tracing/manual-instrumentation/)：runtime/model/tool span 结构、错误状态、token 子集及工具错误。
- [Python Logs](https://docs.sentry.io/platforms/python/logs/)：结构化日志与 Trace 关联。本地同时核对安装的 SDK 2.65.0 实现，确认 `before_send_log` 收到普通 attributes，wire typed attributes 在之后转换。
- [Python 自定义 Tracing](https://docs.sentry.io/platforms/python/tracing/instrumentation/custom-instrumentation/)：手动 transaction/span 生命周期。
- [GitHub Integration](https://docs.sentry.io/organization/integrations/source-code-mgmt/github/)：commit tracking 与 stack trace code mappings；没有提交关联时可能只跳默认分支。
- [Source Maps 排错](https://docs.sentry.io/platforms/javascript/guides/hono/sourcemaps/troubleshooting_js/)：Debug IDs 对齐和事件发生前上传。

另核对安装版本 `@sentry/core/react` 10.65 与 `@sentry/electron` 7.15.0 的 feedback、Logs、scope 和 integration 实现。这里的离线验证证明 SDK 输出结构，不等同于 SaaS 页面、计费模型或通知投递验收。
