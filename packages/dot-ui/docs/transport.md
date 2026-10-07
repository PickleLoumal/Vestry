# 消息与生命周期接口

完整类型见 `src/contracts.ts`。接口来源为原始 `kc` / `mc` / `cc` / `_c`，不假设它与 Vestry 的 session API 等价。

## 传输方法

| 方法 | 输入/输出 | 所有者约定 |
|---|---|---|
| `getRoom` | roomId → `{room,page?}` | 返回真实成员/状态；不存在用 status 403/404 错误让原包选择 unavailable 分支 |
| `messages` | roomId、`before/after/cursor/limit` → `{messages,before,after}` | cursor 是不透明值；`null` 才表示结束；不能用空页静默掩盖未知 cursor |
| `send` | `SendRequest`、`{retry?}` → 真实 `DotMessage` | `requestId` 是幂等身份；原包先插 pending；宿主回执确认 canonical user item 后才能返回 delivered 消息 |
| `markRead` | roomId → void | 由真实读状态所有者处理；原包负责 UI unread 状态 |
| `sendTyping` | roomId、typing → void | 原包 `_c.edit` 发出的请求表示正在编辑；当前 source 不发 stop 请求 |
| `react` | roomId、messageId、emoji/null → reaction 列表 | null 表示移除；返回服务器真实聚合结果，不把 reaction 当 Vestry 回答 feedback |
| `subscribe` | update 回调、connected 回调 → unsubscribe | 重连/断连需要调用 connected；卸载会调用 unsubscribe |

每个异步方法都有 `{signal}`。取消或卸载会中止宿主操作。宿主若忽略 signal，已执行的外部操作仍需要自己的幂等及对账；SDK 不把取消解释成撤销已提交的写入。

## 消息与事件

普通 Dot 对话里，两侧消息均为 `role:'user'`；`self:true` 是本人，`self:false` 加 Dot 的 `senderAeonId` 是对方。`role:'assistant'` 走原包另一种 ChatGPT 内容分支，不能用它替代 Dot 气泡。此字段差异已在原 `/live` 中实测。

消息包含稳定 id、roomId、sender identity、createdAt、attachments、reactions、replyTo 与 delivery state。实际附件结构保留为原始数据对象，但本版不连接上传/media API，不宣称附件接入完成。

`typing` 事件必须有 roomId、accountUserId、typing 和 `receivedAt` 毫秒时间。原包检查成员、当前 room、时间、可见性并管理过期。`message-added` 触发增量拉取；`message` / `room` 触发快照刷新；`resync` 用于订阅重连；`typing-reset` 清理 typing。宿主不能直接修改源 iframe DOM 或重做消息列表状态。

## 错误与回执

宿主可抛 `DotTransportError(message,{status,deliveryUnknown,retryWithSameRequest})`。RPC 保留这三个字段，iframe 转成原包 `mq`，让 source `cc` 的 `instanceof` 判断继续成立。网络超时有 delivery unknown 的风险；没有明确 same-request retry 许可时，SDK 不自动重发。

API 的 `sendDraft()` 只调用原包 composer。原包捕获发送异常并在消息行显示 failed/unknown，因此这个调用结束不等于后端已确认交付；交付状态需要读真实 transport/会话状态。

## 挂载、更新和卸载

`createDotFrame` 验证 runtime 同源、handshake 的 `event.source` 与 `event.origin`，再用专用 `MessageChannel` 隔离请求。`ready` 表示原包 root 已提交，`character-ready` 才表示角色的原生 frame ready。

`update` 可更新 colorMode、active 和 character；room/account 身份变化应重新挂载。React 包装器自动按身份重新挂载，StrictMode 清理不会继续触发已销毁实例的 `onMount`。

`active:false` 调用原控制器 stop 和角色 inactive。`replay` 重建 source session，读取宿主当前历史，不会清空宿主真实会话。`destroy` 清理事件监听、订阅、RPC 待处理请求、宿主 AbortSignal，删除整个 iframe；页面自身的 pagehide 再卸载 source root、Query、controller 和媒体监听。引擎及 worker 由原角色 frame 生命周期释放。

宿主 `onEvent` 接收 ready、character-ready、error 和 open-link。open-link 需交给 Vestry 的现有链接策略；SDK 不自行导航或调用 Electron shell。
