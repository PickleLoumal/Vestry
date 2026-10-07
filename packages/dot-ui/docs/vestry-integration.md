# Vestry 接入映射

本次新增一个独立包和一个角色包装器，没有修改现有 ChatPage、输入框、流 reducer、队列、后端或审批链。整理的目的，是让接入边界可以逐项审查，并提供确实可构建的运行时入口。

## 现有所有者与处理方式

| Vestry 文件/契约 | Dot 对应能力 | 接入要求 |
|---|---|---|
| `frontend/src/pages/ChatPage/ChatPage.tsx` / `useChatPageController` | 房间与 controller | 保留 Vestry 会话、turn、投影和错误所有权；原包 controller 只能拥有展示层的原生 room 状态 |
| `types.ts` / `ChatMessage.clientUserMessageId` | message.id / requestId | 不另造发送身份；canonical user item 对账完成再确认交付 |
| `components/chat/chatTurnQueue.ts` / `ChatTurnSubmission` | 发送、pending、重试 | 保留模型、effort、当前 route、Mission intent、queue/steer、stop 与提交结算；Dot send 不能绕过队列 |
| `TranscriptRow.tsx` | 本人消息气泡 | 纯文本可投影；mentions、CSV、文件/图片、展开和编辑依赖保留原行 |
| `StructuredStrategistRow.tsx` / `AttributedAnswerRenderer` | 对方消息内容 | 必须保留 AnswerDocument、AttributionGraph、evidence、artifacts、揭示身份和验证状态；不退化成字符串 |
| `ToolPermissionCard` | 原 room 本身无等价审批契约 | 原 tool permission 服务及 run 生命周期继续拥有审批 |
| proposals 及 proposal-group API | 无等价原生 Dot 契约 | 记账审批是第二道门，与工具权限分开保留；group version/409 冲突仍按现有链处理 |
| `ChatInput.tsx` / `mentions/ChatComposer.tsx` | composer、输入、附件 | Vestry 使用 Lexical，Dot 使用原包编辑器；模型/预算、mentions、Mission、上传、IME 不可静默丢失 |
| 回答 feedback | Dot reaction picker | 两者语义不同；reaction 必须有独立真实能力，不能偷偷转成 feedback |
| 主题及 header | DotCharacter | 角色可独立先接；同源资源、尺寸、active/theme 和卸载先验收 |

## 已实现的准备接口

`projectVestryTranscript` 返回与输入同样长度、同样顺序的判别联合。每行都保留 `original` 对象；纯文本本人/系统行有 native message 投影；所有 strategist 行和带附加契约的行返回 `kind:'vestry'` 与明确 reasons。调用方必须处理这个分支，不能只 filter native 行后当完整聊天历史。

`toVestryTextSubmission` 保留 `requestId → clientUserMessageId`，输出 query/mentions 字段；attachment、reply context、page context 尚未有完整转换时抛明确错误。它不提交、不结算、不生成新的身份，也不代替现有 ChatTurnQueue。

`describeVestryActivity` 只整理语义优先级，工具权限和记账审批均映射 needs-input。该函数尚未驱动原包 activity frame；独立角色当前提供 idle、指针、drag 和 signature reaction。需要接入真实活动动画时，应完成原始 `CharacterActivityController` 的 turn/episode 协议和来源映射，不能编一个并行 turn 状态机。

## 接入顺序

1. **资源和独立角色。** 将 `dist/runtime` 作为同源静态目录挂在 `/dot-ui/`，在选定 Vestry header/profile 导入 `VestryDotCharacter`。先验证 engine、WASM、data、字体、主题、暂停、路由切换与卸载。
2. **消息身份与真实回执。** 在现有 controller/queue 边界实现 DotTransport，使用真实分页、订阅和 canonical user-item 对账。覆盖 pending、失败、unknown、重连与重试，不能依靠定时 fixture。
3. **完整展示契约。** 为结构化答案、引用、活动时间线、工具权限、提案和 artifacts 确定统一呈现策略。跨 iframe 不能传宿主 ReactNode；需要在 source 的 `renderMessageContent` / footer 边界用同一运行时实现契约渲染，或保留 Vestry transcript 并按源码证据移植交互。两种策略都必须先审查完整能力，不能靠覆盖文字完成。
4. **输入和附件。** 接上当前模型/effort、queue/steer、Mission、mentions、8/4 文件能力差异、上传/progress/取消、中文 IME 和拖放；对能力不相等的分支明确决策。
5. **账号、资料、活动和语音。** 逐个替换真实服务边界并验证所有原生状态；当前归档不把这些组件列为已接入。
6. **正式切换与回退。** 上述验收完成后再通过现有路由/功能开关切换。SDK 是独立包，角色包装器是新增文件，回退只需移除调用点；不需要恢复数据库或修改 canonical turn 历史。

这份顺序是接入依赖关系，当前包已经提供第 1 项的代码与资源构建入口，及第 2/3 项的接口和保留检查；正式 Vestry 挂载及真实服务对接尚未执行。

## 服务与打包条件

运行时必须与 Vestry 同源，不能把 dev server 的 URL 写进生产组件。静态服务应支持 `application/wasm`、`application/octet-stream`、JavaScript、CSS、woff2，并按原始相对路径提供 sidecars，错误资源返回 404，不能回落成 SPA HTML。

本地演示提供 COOP same-origin、COEP require-corp、CORP same-origin 和限制到 self 的 CSP（含 wasm-unsafe-eval / worker blob）。部署到 Web/Electron 时必须分别验证父页面和嵌套 iframe 的跨源隔离与 worker；只给子资源加 header 不会让不隔离的父页面自动支持 SharedArrayBuffer。不要在未验证跨域资源影响时直接改整个 Vestry 的 CSP/COEP。

资源生成目录不进 Git；应由应用构建/发布流程显式调用本包构建并复制整个 `dist/runtime`。现有 Vite/Electron 打包流程本次未改，避免把尚未验收的 SDK 自动塞进正式发行包。

## 正式接入验收

需覆盖：actor/session 切换没有旧消息和订阅残留；稳定 requestId 的 pending/失败/unknown/重试；历史 anchor/分页/滚动；流式 answer identity 与 canonical document 提交；引用、verification 和 artifacts；工具权限与记账审批各自完整；模型/Mission/queue/steer/stop；附件/mentions/IME；深浅色、窄宽布局、reduced motion；角色 WebGL/WASM 实际绘制；桌面和网页生产包相对路径。单独 SDK 的类型检查和测试不能替代这些验收。
