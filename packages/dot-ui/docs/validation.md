# 验证与边界

验证分成三个对象：原 ASAR 归档、之前运行的 `/live`、本次新增 SDK。旧 live 的浏览器证据不能直接证明新 iframe/RPC 封装已经运行正确。

| 检查 | 归档/旧 live 证据 | 新 SDK 结果 |
|---|---|---|
| ASAR 身份、packed/unpacked 核对 | 归档 `manifest/artifact.json` / `verification.json` | 同版本和原始 hash 锁定；无重复解包 |
| 五个 export bridge 原文件正文 | 旧 `manifest/live-runtime.json` | 构建前核对原 hash；移除插入块后正文完全相同；新增原错误类型导出 |
| 全量分发资源 | 旧角色 sidecar HTTP/hash 证据 | 19642 文件逐项字节数与 SHA-256 核对通过；最终数以 distribution.json 为准 |
| 新 SDK 静态 HTTP | 不适用 | 10 项 frame/SDK/CSS/font/character 资源 HTTP 200、MIME、字节数与分发哈希匹配 |
| SDK 类型与语法 | 不适用 | 包级 typecheck / build；独立新增前端包装器按范围 typecheck 和浏览器目标 bundle 构建通过 |
| RPC 并发、错误、取消、超时、清理 | 不适用 | 14 项自动测试全部通过（含 iframe/fixture/Vestry 映射） |
| iframe 同源、source/origin、订阅释放 | 不适用 | DOM 单元测试通过；不是实际浏览器动画测试 |
| 真实角色帧/WASM/data 请求与绘制 | 旧 live ready、可见原角色、native reaction | 新 SDK 浏览器实测待授权 |
| 中文多行、原输入、发送/接收/typing | 旧 live 已实测 | 新 SDK 浏览器实测待授权 |
| Reaction 常用/More/选择/移除 | 旧 live 已实测 | 新 SDK 浏览器实测待授权 |
| Reply 及取消/quoted send | 旧 live 已实测 | 新 SDK 浏览器实测待授权 |
| light/dark | 旧 live 已实测语义变量 | 新 SDK 浏览器实测待授权 |
| active pause/replay/destroy | 旧 live replay 实测；源码拥有清理 | 新边界取消/订阅清理单元测试通过；浏览器回归待授权 |
| 发送 failure/retry 与 unknown | 源码状态已追踪 | demo 提供 failure/retry 触发；错误字段跨边界测试通过；UI 尚未实测 |
| 历史/overflow/窄屏/IME/reduced motion | 源码状态已追踪；旧 live 未完整验收 | 自动分页测试通过；视觉与输入矩阵未验收 |
| 资料/voice/上传/plugins/file search | 原文件/原状态归档；真实服务未连接 | 不作为已完成接入导出；没有假成功状态 |
| Vestry canonical answer/attribution/两种审批 | 当前代码契约已阅读 | 投影保留原行、顺序与引用；纯文本映射拒绝丢失上下文；正式 UI 未切换 |

## 原 live 的实测范围

旧 live 曾实测：原包优化发送动画 600 ms，接收 opacity 250 ms；原输入发送与 optimistic pending→delivered；incoming/outgoing 正确气泡；三点 typing；Reaction 常用及 More、选择/移除；回复/取消；中文多行及 quoted send；light/dark 原语义 token；原角色 iframe ready、原始 mesh 与 signature reaction；原 Plus 菜单在真实 Query/Auth provider 下打开。原账号服务未接，插件/file search 的 loading 并不代表这些服务可用。

证据位置为归档 `evidence/LIVE.md`、`live-browser-validation.json`、`live-http-validation.json`。该范围不包含完整账号 app 的同 viewport/DPR 对照、全量键盘/IME/响应式/错误/附件状态，也没有完整像素对比。

## 当前 SDK 浏览器限制

自动审批拒绝浏览器工具访问新地址 `http://127.0.0.1:5199`，理由是新增本地 origin 的访问权限未获明确授权。静态 HTTP 和资源检查可继续，源 iframe 的浏览器实测尚未执行。没有换端口/浏览器/隐式路径绕过这个拒绝。

因此本次可确认的是整理、可构建封装、接口契约和上述自动检查；尚不能宣布新的运行时封装或整套账号页面已达到一比一验收。
