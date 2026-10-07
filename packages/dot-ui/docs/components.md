# 组件与源码所有者

原始及格式化源码位于仓库 `.codex-analysis/codex-26.928.20755-dot`。下表行号指格式化副本，符号身份指原始 bundle；没有把一套组合组件拆成若干假独立组件。

| 组件组合 | 原始所有者与链路 | 复用方式 | 运行边界 |
|---|---|---|---|
| 完整消息区 | `native-room` `sf:6563 → $d:6091 → Kd:5867 → hd / Zu / Gu:4351` | `DotChat` | 原始 controller、React、Intl、Query、路由和 scope |
| 输入与发送 | `sp:7396 → cp:7480 → pl:2158`；`cc:193` | 随 `DotChat` 整体复用 | 原包富文本编辑器；宿主 transport；上传另需 media 服务 |
| typing / 接收入场 | `nd:5005`、`tf:6505`、`Ud:5758`、`Gd:5860` | 通过 transport 事件触发 | 原始列表与滚动准入逻辑，不另写 typing 动画 |
| 发送飞入 | `_f:6702`、`vf:6785`、`yf:6849`、`wf:6897` | 原始 composer 捕获几何与 observer | 真实 composer/消息 DOM，不能变成固定位移动画 |
| Reaction / 回复 | `Bu:4161`、`Gu:4351`、`Kd:5867`、`pl:2158` | 随 `DotChat` 复用 | 原始 portal、碰撞定位、选择/取消/键盘与传输回执 |
| 头部头像/名称 | `room-view lr:411 → Qn:265 / ir:381` | 在 `DotChat` 中挂原始头部 | 资料面板的账号/宿主服务未连接 |
| 独立角色 | `app-initial jUa:238354 → a12836782bb687ef/frame.html → frame.mjs → orbit-characters.mjs/.wasm/.data` | `DotCharacter` / `VestryDotCharacter` | 原始 appearance bytes、WebGL、worker、WASM |
| 外观选择器 | `aeon-appearance-picker`、`appearance-picker-button`、`app-initial uWa:238888` | 源码与资源归档，未作为已验收 SDK 入口导出 | 账号 appearance / 保存 / preview store 未连接 |
| 资料及任务面板 | `side-panel go:2601 / uo:2341 → Ino.Root / Dno:261329` | 源码与资源归档 | app-shell portal、任务/电脑/计划/通知服务未连接 |
| 语音/听写 | `side-panel go`、`panel-679f7fa9875e`、`cp` | 源码与资源归档 | 设备权限、voice host、真实 call/dictation 服务未连接 |
| Onboarding / 飞行 | `dot-onboarding-flight O:5`、`dot-onboarding-ring p:42` | 源码与参数归档 | 启动状态机、painted bounds、交接 store 尚未封装 |

## 底层所有者

`app-shared` 拥有原包 React/ReactDOM 单例、Intl、scope、router、Query/store 和通用原语。`app-initial` 拥有主题初始化、头像运行时、语义 token、宿主能力和错误类型。`native-room` 拥有消息状态、发送状态、滚动、输入和消息原语。`room-view` 拥有页面入口/启动生命周期与头部。`mcp-app-host-styles` 将原主题 token 映射成消息区所读的宿主语义变量。`aeon-appearance-colors` 提供原始 cyan preset 到发送按钮/气泡颜色的映射。

SDK 不把 bundle 中的 `Gu` / `sp` 直接导出给宿主 React。它们是同一组运行时里的内部原语；跨 React dispatcher 使用会破坏 hook/context，并丢失 composer → pending item 的几何关联。可复用边界是完整 `DotChat` 和独立 `DotCharacter`。

## CSS、字体及资源

CSS 顺序固定：`@layer theme, base, components, utilities`，随后 `app-shared-b42a855b3317.css`、`app-initial-a3898107ddbb.css`、`app-primary-547a6c7b4fb3.css`、`native-room-d4d6b457f4a3.css`、`room-view-a4c4ca0a85cc.css`。消息区的布局、圆角、颜色、字体、菜单与动画均由这些原始文件拥有。

OpenAI Sans 的常规、中等、半粗等字体文件及 KaTeX 字体保留在 `dist/runtime/assets`。SVG、图片、动态 chunks、角色帧、engine 模块、WASM、data 和 worker 相对路径一起保留。`distribution.json` 是分发文件的最终清单，不以 CSS 文件存在代替资源加载和渲染证据。

## 边界变换账本

| 边界变换 | 位置 | 原组件内部是否改动 |
|---|---|---|
| 原始声明末尾插入命名导出 | `provenance/source-lock.json` / `scripts/build-runtime.mjs`，5 个 chunk | 否；原文件移除插入块后逐字节相同 |
| 挂载原始 provider、原始 React root | `runtime/frame.mjs` | 否 |
| account/thread/route/composer scope 使用已追踪的本地值 | `runtime/frame.mjs` | 否；账号服务未伪装成已连接 |
| 用宿主 transport 实现 kc 的 client | `src/frame.ts` / `runtime/frame.mjs` | 否；状态、重试、动画仍由原始 controller 拥有 |
| 传输错误恢复成原包 `mq` 类型 | `runtime/frame.mjs` | 否；保留原始 status 与 unknown/retry 分支 |
| 原主题及消息语义变量初始化 | `runtime/frame.mjs` | 否 |
| 给孤立 viewport/角色容器尺寸 | `runtime/boundary.css` | 否；不修改组件后代样式 |
| 本地演示消息、控制按钮 | `examples/*` | 否；只在 SDK 外部调用接口 |
