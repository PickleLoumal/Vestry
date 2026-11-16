# Plugin Platform

Vestry 通过 manifest 或 ZIP 接入 MCP 工具和打包 skills。插件安装、账号连接、能力目录、模型当前可见工具和调用授权分别管理；增加一个标准插件不需要新增宿主 registry 分支、服务专属 router 或页面。

本文是通用插件平台的架构与使用说明。内置 Gmail、Messages、PDF、Spreadsheets、Goal、Budget 使用各自的原生适配，并接入同一工具执行内核。通用平台支持大目录的按需发现与有界声明；实际容量需要分别测量安装数、工具数、活跃声明数、存活连接数和运行负载。

## 架构与身份

```mermaid
flowchart TD
    PACKAGE[Manifest / ZIP] --> REVISION[不可变包 revision]
    REVISION --> INSTALL[Actor installation / generation]
    INSTALL --> BINDING[Connector binding]
    BINDING --> CONNECTION[Connection / revision / 凭据引用 / 工具策略]
    CONNECTION --> CATALOG[持久化工具目录 / catalog revision]
    CATALOG --> REGISTRY[Actor 当前 ToolRegistry]
    REGISTRY --> SEARCH[请求准入 / 搜索 / 有界声明]
    SEARCH --> EXECUTION[审批 / Snapshot / Scheduler / 持久化执行]
    EXECUTION --> ADAPTER[MCP adapter / 物理发送前复检]
    ADAPTER --> TRANSPORT[按需私有会话 / 连接与入口预算]
    TRANSPORT --> RESULT[Typed outcome / 结果 / Evidence]
    INSTALL --> SKILLS[Actor 当前 SkillRegistry]
    SKILLS --> LOAD[有界目录 / Skill search / 正文与 companion 按需读取]
```

| 实体 | 身份与职责 |
| --- | --- |
| Package | 发布者的稳定 `package_id`；规范 manifest 和文件内容共同形成不可变 revision |
| Installation | actor 与 scope 下的安装实例；持有当前包 revision、启用状态和 generation |
| Connector binding | 将安装中的 connector component 绑定到一个 actor 所有的 connection |
| Connection | 账号标签、完整目标配置、加密凭据引用、工具策略和 revision；可以被兼容安装共享 |
| Capability | 包、connector、远端工具名及 installation/connection 实例组成内部身份；`tool_ref` 固定契约版本 |
| Wire name | 为 provider 生成的短工具名；独立于内部身份，最长 64 字符，同名远端工具可以并存 |
| Session | 每个聊天的私有 MCP 协议会话；不可变目录可以共享，会话状态和调用身份保持隔离 |

代码入口是 [models.py](vestry/plugins/platform/models.py)、[store.py](vestry/plugins/platform/store.py)、[runtime.py](vestry/plugins/platform/runtime.py)、[adapter.py](vestry/plugins/platform/adapter.py) 和 [transport.py](vestry/plugins/platform/transport.py)。加密凭据由共享的 [credentials.py](vestry/infrastructure/credentials.py) 提供，平台不依赖任何单一插件的实现。

### 目录与缓存

安装列表和聊天准备读取已保存的能力元数据，不启动全部 connectors。首次目录通过显式 refresh 获取；实际调用按需建立连接，并确认当前远端目录仍匹配调用固定的契约。

运行时异步准备 actor 的有效 registry，将必要的目录读取、索引构建和静态编译放到工作线程。每个 actor/scope 保留当前有效视图，并核对 base registry 身份；按连接绑定和目录 revision 复用冻结工具定义，未变化定义沿用已通过的静态校验。请求自己的 handler wrapper 按首次使用创建，搜索实例绑定本次请求，索引和不可变 schema 共享。动态启用条件、审批和撤权仍在调用路径检查。

目录失效按 actor、连接和内容版本传播；同内容的新聊天发现不应使其他 actor 的 registry 失效。Skill registry 同样保留当前 actor 视图，并按安装 revision 固定来源。目录、派生视图、连接指纹和持久状态分别有数量或字节预算；字节计量用于缓存淘汰，不等于对 Python 进程 RSS 的硬限制。运行中的已固定快照可以在共享缓存淘汰后继续存在，其执行仍受撤权检查约束。

目录对象淘汰后，有界摘要账本仍记录已发现的版本，磁盘旧目录不能覆盖该版本。已知目录暂时缺失时不缓存不完整视图，同版本元数据恢复后即可重建。视图发布核对构建开始时的控制平面版本，配置并发变更会重新准备，不能将旧能力标为新配置。

已编译组件按绑定、配置指纹和已知目录版本直接复用，目录对象淘汰不会迫使未变化组件重新读盘。配置指纹统一超时数值表示，避免 `10` 与 `10.0` 分裂为两个连接配置。工具 handler 只持有所需版本，不额外保留完整远端目录。搜索索引随有效视图重建；冷构建和大目录更新仍有 CPU 与 Python 垃圾回收开销，工作线程不代表事件循环绝无停顿。

### 发现与上下文

`tool_search` 在排序和分页前执行本次请求的准入规则，包括 automation allowlist、provider 兼容性、禁用列表、动态可用条件和 readiness。连接的工具策略先构成有效目录，再由执行授权复检。搜索保留包名、安装、connector、connection 和账号标签，支持 `package_id`、`installation_id`、`connector_id`、`connection_id` 精确过滤及 `namespace`、`exact` 查询。

发现记录与当前模型声明分开。searchable 工具默认最多激活 64 项，schema 总量最多 128 KiB；直接暴露的宿主核心工具另行保留。活跃选择优先保留最近发现，恢复时保留发现顺序。此前发现但本步未声明的能力需要重新搜索激活，不能仅凭历史记录执行。

Skill 初始目录遵守字符硬预算，未展示条目可以通过 `Skill(action="search")` 查找。正文和同目录 Markdown companion 按需读取；活动技能记录绑定版本，暂停恢复后不能把一个 revision 的正文与另一个 revision 的 companion 混用。一个插件 mention 会呈现全部技能入口和适用的工具 namespace，mention 本身不授予调用权限。

MCP 初始化元数据随 catalog 保存并参与版本。server instructions 按 UTF-8 截至 4,096 bytes，在匹配连接的搜索结果中去重展示，并标明外部来源；不会全量加入 system prompt。要求 `taskSupport="required"` 的工具在当前宿主不具备任务生命周期时不进入可调用目录；支持普通调用的同目录工具仍可投影。

### 授权与执行

MCP 工具投影为普通 `ToolDef`，进入既有参数校验、权限策略、审批、snapshot、scheduler、结果存储与归因流程。远端 `readOnlyHint`、`destructiveHint` 等 annotations 不授予权限，通用外部工具保守地按外部写操作处理。

审批和调用绑定 actor、session、installation generation、connection revision、远端工具及 catalog revision。排队、初始化和刷新结束后，物理发送前再次检查绑定、策略与目录 epoch；`listChanged` 增加变更 epoch，只有对应新目录发布后才完成刷新。旧调用不能在排队期间静默切换账号或工具契约。

发送前的连接、配置或目录错误产生 `NOT_STARTED`，没有远端副作用。发送后的通信丢失、超时、超限或无效结构化输出可能意味着操作已完成，保留 typed uncertain outcome。调度状态、checkpoint 和持久执行记录保存同一操作的不确定性，阻止后续模型回合或恢复过程盲目重发；成功完成的普通重复读取不因此被永久去重。需要核对外部状态的未知结果不等于任意远端服务的 exactly-once 保证。

## 安装与运行配置

默认数据目录为 `$VESTRY_DATA_HOME/plugins/platform`；未设置时使用 `~/.vestry/plugins/platform`。packages 保存不可变包内容，actors 保存安装和连接状态，secrets 保存加密凭据，catalogs 保存绑定到 actor、connection 和 revision 的目录。

| 配置 | 行为 |
| --- | --- |
| `VESTRY_DATA_HOME` | 应用数据根目录 |
| `VESTRY_CREDENTIAL_KEY` | Base64 编码的 32 字节 AES-GCM 密钥；由应用统一提供给插件凭据存储 |
| `VESTRY_PLUGIN_HTTP_HOSTS` | 托管后端允许的 HTTPS 主机名，逗号分隔、精确匹配 |
| `VESTRY_PLUGIN_ENV_ALLOWLIST` | `env_refs` 允许读取的宿主变量名，逗号分隔、区分大小写 |
| `VESTRY_DESKTOP_BUILD_ID` / `VESTRY_DESKTOP_DEV` | 桌面启动器提供的运行模式标识，用于本地执行 gate |

例如 `VESTRY_PLUGIN_HTTP_HOSTS=mcp.example.com,tools.example.net`。此处填写主机名，不使用 URL、通配符或域名后缀。托管连接要求 HTTPS；HTTP 重定向被拒绝。凭据密钥由部署 secret 管理或桌面安全存储提供，重启后须保持稳定；没有有效密钥时拒绝保存 token。

stdio 命令以 Vestry 后端进程的操作系统权限运行，只适用于用户选择并信任的桌面本地程序。这条路径没有 analysis_exec 的操作系统沙箱隔离。安装包不会执行安装脚本、运行 npm/pip 或自动下载命令。

### HTTP manifest

```json
{
  "schema_version": 1,
  "package_id": "example.records",
  "name": "Records",
  "version": "1.0.0",
  "description": "Search and manage records through an MCP server.",
  "publisher": "Example",
  "connectors": [
    {
      "id": "records",
      "transport": "http",
      "url": "https://mcp.example.com/mcp",
      "startup_timeout_seconds": 10,
      "call_timeout_seconds": 60
    }
  ],
  "skills": []
}
```

`version` 是发布者的版本文本；实际 revision 由内容摘要确定。一个包可以声明多个 connectors 和 skills，每类组件的 ID 在包内唯一。

桌面 stdio connector 可以使用以下配置替换 HTTP connector：

```json
{
  "id": "records",
  "transport": "stdio",
  "command": "/opt/vestry-connectors/records/bin/records-mcp",
  "args": ["--stdio"],
  "env": {"RECORDS_REGION": "eu"},
  "env_refs": {"RECORDS_API_TOKEN": "VESTRY_RECORDS_TOKEN"}
}
```

程序需独立安装。示例环境引用还要求 `VESTRY_PLUGIN_ENV_ALLOWLIST=VESTRY_RECORDS_TOKEN` 且宿主进程实际拥有该变量。manifest 声明引用不构成授权；不要把 token 放入普通 URL、参数或 `env`。

### Skill 包

ZIP 根目录直接包含 `plugin.json`，例如：

```text
plugin.json
skills/research/SKILL.md
skills/research/workflow.md
```

完整 manifest 的 `skills` 字段声明：

```json
[
  {
    "id": "research",
    "path": "skills/research/SKILL.md",
    "name": "Records research",
    "description": "Investigate a business question using records."
  }
]
```

`SKILL.md` 必须具有有效 frontmatter 和非空正文：

```markdown
---
name: records-research
description: Investigate a question using the selected records connector.
---

Confirm the intended account and time range. Discover authorized records
capabilities and cite the results used. Read workflow.md when needed.
```

安装准备阶段验证全部本地技能及 companion，之后原子激活包。路径穿越、绝对路径、符号链接、重复路径、缺少组件和资源超限会拒绝安装；失败保留之前的有效 revision。有 skills 的 manifest 必须连同文件通过 ZIP 提供。运行时技能 ID 为 `plugin:<installation_id>:<skill_id>`，名称和别名不会占用宿主全局技能别名，读取时验证包文件摘要及当前安装授权。

## API 与账号生命周期

API 位于 `/plugins`，使用应用的 `Authorization: Bearer <token>`。安装、连接操作的 ID 和并发版本来自最新 API 响应。`PluginView.generation` 表示 installation generation，`ConnectorView.revision` 和连接列表中的 `revision` 表示 connection revision。

| 操作 | 方法与路径 | 输入要点 |
| --- | --- | --- |
| 分页目录 | `GET /plugins/catalog?q=&offset=0&limit=50&scope=all` | scope 为 `all`、`personal`、`builtin`；limit 最大 100 |
| 安装 manifest | `POST /plugins/installations` | `{"manifest": <完整 manifest>}` |
| 安装 ZIP | `POST /plugins/packages` | 原始 ZIP bytes，`Content-Type: application/zip` |
| 查看安装 | `GET /plugins/installations/{installation_id}` | 当前版本、generation、组件、连接状态 |
| 账号列表 | `GET /plugins/connections?connector_id=records&offset=0&limit=50` | 可按账号标签 `q` 查询；不返回凭据 |
| 创建/更新/绑定连接 | `PUT /plugins/installations/{installation_id}/connectors/{connector_id}` | 下述 `action` 判别联合 |
| 刷新目录 | `POST /plugins/installations/{installation_id}/refresh` | 显式连接并发现目录 |
| 启用/停用 | `PATCH /plugins/installations/{installation_id}` | `enabled`、`expected_generation` |
| 回滚 | `POST /plugins/installations/{installation_id}/rollback` | `expected_generation` |
| 卸载 | `DELETE /plugins/installations/{installation_id}?expected_generation=N` | 保留可被其他安装使用的 connection |
| 断开连接 | `DELETE /plugins/connections/{connection_id}?expected_revision=N` | 禁用连接并使相关执行绑定失效 |

### 创建连接

`action="create"` 总是提交当前可见的完整目标配置和预期 installation generation。示例中的版本值应替换为实际响应值：

```json
{
  "action": "create",
  "expected_installation_generation": 1,
  "config": {
    "id": "records",
    "transport": "http",
    "url": "https://mcp.example.com/mcp"
  },
  "account_label": "Work account",
  "access_token": "<provider-issued-token>",
  "approval_mode": "prompt",
  "tool_policy": {
    "enabled_tools": ["records.search", "records.update"],
    "disabled_tools": ["records.delete"],
    "tool_approval_modes": {"records.search": "approve"}
  }
}
```

`config.id` 必须等于路径中的 connector ID。创建另一个账号也使用 `create`，提交该账号的完整目标；新 connection 获得独立 ID，当前 component 切换到新连接，旧连接保留供重新绑定。同一 installation 的同一 connector component 同时只有一个活跃绑定。

### 更新与复用

更新使用 `action="update"`，在完整配置请求中增加 `connection_id` 和该连接的 `expected_revision`，并继续提供 `expected_installation_generation`。不提供新 `access_token` 时保留原凭据；不提供 `tool_policy` 时保留原策略。修改共享连接影响所有使用它的安装，并增加 connection revision。

仅绑定已有连接使用：

```json
{
  "action": "bind",
  "expected_installation_generation": 2,
  "connection_id": "<actor-owned-connection-id>",
  "expected_revision": 3
}
```

bind 不接受目标配置或凭据；connection 的 actor、connector ID 和 transport 必须匹配。陈旧 generation/revision 被拒绝，调用方需要读取最新状态后形成新的操作意图。

配置修改先写入不可变加密凭据，再在同一 actor 状态事务中提交完整 config、secret reference、connection revision 和 binding。失败或重启后只能观察完整旧状态或完整新状态。跨进程写锁和版本检查防止并发配置互相覆盖；提交后回收旧凭据与失效目录。

### 工具策略与审批

策略使用远端原始工具名，不使用 provider wire name。`enabled_tools=null` 不额外限制允许集合，空数组不允许任何工具；`disabled_tools` 优先拒绝。`tool_approval_modes` 可覆盖单工具审批模式，否则使用连接的 `approval_mode`。

`prompt` 要求审批。通用工具当前按外部写操作处理，因此 `writes` 也要求审批。`approve` 是用户明确选择的持续允许设置。automation 仍需本身的能力 allowlist 和授权，不从聊天连接配置自动获得权限。

停用、断连、换绑、策略修改和安装变更使旧绑定失效；本地撤权不能撤回已经发送到外部的操作。包回滚只切换包 revision，不恢复历史外部账号或凭据。不兼容 connector transport 的升级会移除原绑定，需要重新配置。

### 状态与错误

连接返回 `status`、`error_code` 和 `next_action`，账号列表与安装组件使用相同状态信息。`configured` 表示配置完成但尚未 ready，`ready` 表示目录已发现，`disconnected`、`error`、`unsupported` 给出相应下一步；安装另外可为 `needs_connection`、`disabled`、`quarantined` 或 `unavailable`。`ready` 不替代实际调用时的在线检查和权限检查。

常见错误包括目标不在 allowlist、环境引用未授权、加密存储不可用、目录变化、配置版本冲突、包组件校验失败和必需任务协议不受支持。应根据当前错误重新配置、刷新或升级，不盲目重发已经处于 unknown outcome 的外部操作。

## 资源边界与回收

| 边界 | 当前默认预算 |
| --- | --- |
| 当前 searchable 声明 | 64 项、128 KiB schema；宿主 direct 工具另计 |
| `tool_search` 返回 | 16,000 bytes metadata；还需满足后续 schema 预算 |
| 初始 Skill 目录 | 8,000 字符；省略项通过搜索读取 |
| 活跃 MCP 连接 | 总计 16；默认单 actor 上限也为 16 |
| 同一账号连接 | 并发 4、在途及排队预算 32；跨私有聊天 session 共享 |
| 空闲连接 / manager catalog TTL | 300 / 1,800 秒 |
| manager 目录缓存 | 1,024 项、累计计量 64 MiB；指纹记录也有数量上限 |
| 当前工具视图 / 组件定义缓存 | 32 项、256 MiB / 4,096 项、128 MiB 计量预算 |
| 当前 Skill 视图缓存 | 32 项、16 MiB 计量预算 |
| 单 server 目录 / 单工具结果 | 4,096 工具且 16 MiB / 8 MiB |
| 初始化 server instructions | 4,096 UTF-8 bytes |
| 单工具 schema | 96 KiB、深度 32；拒绝外部 schema 引用 |
| startup / discovery / call | 默认 10 / 20 / 60 秒 |
| ZIP 请求 / 展开内容 | 32 MiB / 20 MiB；单文件 5 MiB，最多 1,000 entries |
| 单 manifest | 64 connectors、256 skills |
| 单 actor 持久状态 | 最多 2,000 installations、2,000 connections；actor record 32 MiB |
| 单 actor 包 / 磁盘目录 | 可达包累计 256 MiB / 目录累计 64 MiB |
| 单 actor 加密凭据 | 累计 8 MiB |
| 安装回滚历史 | 最多 3 个先前 revision |

具体参数在 [transport.py](vestry/plugins/platform/transport.py)、[wire.py](vestry/plugins/platform/wire.py)、[packages.py](vestry/plugins/platform/packages.py)、[store.py](vestry/plugins/platform/store.py) 及工具/skill 常量中定义；它们不全部是环境变量。

HTTP 解压后的 JSON 响应、SSE 单事件和 stdio 单帧在 SDK 解析前受入口预算约束，解析后仍验证工具目录和结果的语义限额。超限关闭相应连接；已经发出的调用保持结果不确定，避免把截断响应解释为未执行。

包和凭据回收按可达性处理：当前安装、保留的回滚 revision 和共享连接仍保留必要文件；不可达包、轮换旧凭据及失效目录被清理。目录按累计预算淘汰，后续需要时重新刷新。卸载 installation 与断开共享 connection 是独立操作。

## 支持范围与未支持能力

| 领域 | 当前边界 |
| --- | --- |
| 认证 | 静态 bearer token、显式 allowlist 环境引用；没有通用 OAuth 动态注册、浏览器 OAuth 或 token 自动刷新。Gmail 原生 OAuth 独立存在 |
| 分发 | 本地 manifest/ZIP 导入；没有 marketplace 下载器、远程自动更新或签名信任体系 |
| 执行隔离 | 桌面可信 stdio 与托管 HTTP 分开 gate；第三方 stdio 没有专用 OS 沙箱 |
| MCP | 支持 tools、Streamable HTTP、stdio、目录变更和初始化元数据；未实现 task 生命周期，required task 工具拒绝投影 |
| 其他组件 | 支持打包 Markdown skills；没有完整 resources/prompts 产品界面、统一文件上传下载桥接或任意 `mcpServers` 格式导入 |
| 组织管理 | 持久层有 scope；不表示已提供企业 workspace 分发、组织授权或集中管理产品 |
| 调度 | 有连接、并发、等待、超时和入口预算；没有完整 provider 级公平队列或跨服务自动故障恢复 |
| 一致性 | 不确定操作持久阻止盲目重发；没有任意第三方服务的 exactly-once 或通用远端幂等协议 |
| 容量 | 合成目录与本地回归不能证明 1,000 个真实服务的并发、长期内存或生产 p95 |

## 回归与基准

正式回归位于 [tests/plugins](tests/plugins)、[test_plugin_discovery_runtime.py](tests/orchestrator/test_plugin_discovery_runtime.py)、[test_plugin_scale_runtime.py](tests/orchestrator/test_plugin_scale_runtime.py)、[test_plugin_skill_discovery.py](tests/test_plugin_skill_discovery.py) 和 [test_plugin_mentions.py](tests/test_plugin_mentions.py)。它们覆盖事务故障、包校验、actor 隔离、传输入口与变更竞态、权限发现、复合 mention、版本恢复和声明预算；执行结果以实际测试运行输出为准。

```bash
source venv/bin/activate
pytest -q tests/plugins tests/orchestrator/test_plugin_discovery_runtime.py \
  tests/orchestrator/test_plugin_scale_runtime.py tests/test_plugin_skill_discovery.py \
  tests/test_plugin_mentions.py tests/test_runtime_skills_alias_version.py
```

可重复基准及测量范围见 [benchmarks/plugin_scale/README.md](benchmarks/plugin_scale/README.md)。目录编译 microbenchmark、真实平台缓存路径和外部服务负载应分别报告；性能结论须附对应代码版本、运行环境和实际测量输出。

## 官方对照依据

设计参考以下公开行为与源码；Perplexity 产品文档仅用于公开组件和连接语义，不能推断其内部连接池或索引实现。

- [Codex MCP 配置](https://developers.openai.com/codex/mcp/)：连接、工具级策略、审批与超时。
- [Codex tool search](https://github.com/openai/codex/blob/b7056f3408522716b6643c8b3e23ce7c9b53b041/codex-rs/core/src/tools/handlers/tool_search.rs)：共享索引和按需能力发现。
- [Codex catalog publication](https://github.com/openai/codex/blob/b7056f3408522716b6643c8b3e23ce7c9b53b041/codex-rs/codex-mcp/src/tool_catalog_cache.rs) 与 [connection pool](https://github.com/openai/codex/blob/b7056f3408522716b6643c8b3e23ce7c9b53b041/codex-rs/codex-mcp/src/connection_pool.rs)：内容版本发布和连接共享身份。
- [Codex PluginsManager](https://github.com/openai/codex/blob/b7056f3408522716b6643c8b3e23ce7c9b53b041/codex-rs/core-plugins/src/manager.rs)、[插件包规范](https://developers.openai.com/plugins/build/plugins.md) 和 [Skill 渲染](https://github.com/openai/codex/blob/b7056f3408522716b6643c8b3e23ce7c9b53b041/codex-rs/ext/skills/src/render.rs)：包生命周期、配置身份和目录预算。
- MCP 2025-11-25 的 [Tools](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)、[Cancellation](https://modelcontextprotocol.io/specification/2025-11-25/basic/utilities/cancellation) 和 [Tasks](https://modelcontextprotocol.io/specification/2025-11-25/basic/utilities/tasks)：列表变化、撤销边界和工具级任务能力协商。
- Perplexity [插件、connector 与 skill](https://www.perplexity.ai/help-center/en/articles/2026100701-what-are-plugins) 及 [卸载与共享连接](https://www.perplexity.ai/help-center/en/articles/2026100803-troubleshooting-plugins)：复合插件和账号生命周期的公开产品契约。
