# Vestry Dot UI

面向 Vestry 接入的私有组件包，固定使用本地 Codex **26.928.20755 / build 12246** 解包得到的运行时。原始 React、聊天组件、编辑器、菜单、CSS、字体及角色 WASM 保留在隔离 iframe 内；Vestry 侧通过消息接口和生命周期接口接入。

当前交付包括可构建的 SDK、React 包装器、独立角色入口、消息传输契约、Vestry 数据映射、完整资源分发清单、演示和测试。Vestry 正式聊天页仍由现有 `ChatPage` / `useChatPageController` 管理。本包尚未替换正式聊天页，也没有连接 Codex 账号服务。

## 使用入口

| 入口 | 用途 |
|---|---|
| `@vestry/dot-ui` | 不依赖 React 的 `createDotFrame`、类型和错误契约 |
| `@vestry/dot-ui/react` | `DotChat`、`DotCharacter`、`DotSurface` |
| `@vestry/dot-ui/vestry` | 审视现有消息能否映射；保留结构化答案；生成纯文本提交身份字段 |
| `frontend/src/components/codex/VestryDotCharacter.tsx` | Vestry 可直接导入的独立角色包装器，尚未挂入正式路由 |

所有入口都使用调用方指定的 `runtimeUrl`，不依赖 `5198` 或 `5199`。`5199` 仅为本地演示默认端口。

## 构建与验证

从仓库根目录执行：

```sh
npm run build --prefix packages/dot-ui
npm test --prefix packages/dot-ui
npm run typecheck --prefix packages/dot-ui
npm run typecheck:vestry --prefix packages/dot-ui
npm run verify --prefix packages/dot-ui
npm run demo --prefix packages/dot-ui
```

演示地址：`http://127.0.0.1:5199/demo/index.html`。演示数据在 `examples/fixture.mjs`，不属于 SDK，不会隐式连接 Vestry 后端或 Codex 账号。失败按钮触发真实异常，让原包控制器选择 failed 分支；重试仍由原包控制器拥有。

默认构建复用 `.codex-analysis/codex-26.928.20755-dot`，没有重复解包。异机可先恢复同版本归档，再指定位置：

```sh
npm run build:sdk --prefix packages/dot-ui
node packages/dot-ui/scripts/build-runtime.mjs --archive /absolute/path/to/codex-26.928.20755-dot
```

生成文件位于 `dist/sdk` 与 `dist/runtime`，都被包内 `.gitignore` 忽略。运行时约 **486 MiB**：保留整个 webview assets 目录，包含未触发的懒加载模块，避免菜单、字体、头像 sidecar 在接入后失效。资源清单逐文件记录字节数和 SHA-256；以后做裁剪需要实际依赖证据与状态回归，不能只按首次打开的请求删文件。

## 接入示例

```tsx
import { DotChat } from '@vestry/dot-ui/react'
import type { DotTransport } from '@vestry/dot-ui'

// transport 必须是稳定的实例；消息和回执来自宿主的真实数据所有者。
function Conversation({ transport }: { transport: DotTransport }) {
  return (
    <div style={{ height: 640 }}>
      <DotChat
        runtimeUrl="/dot-ui/frame.html"
        transport={transport}
        options={{ roomId: 'room-id', accountUserId: 'actor-id', name: 'dot' }}
        onEvent={(event) => {
          if (event.type === 'error') console.error(event.message)
          // open-link 交给现有导航策略。
        }}
      />
    </div>
  )
}
```

角色可以独立使用，不需要聊天 transport：

```tsx
import { VestryDotCharacter } from '@/components/codex/VestryDotCharacter'

<VestryDotCharacter
  sessionId={sessionId}
  actorId={actorId}
  colorMode="light"
  style={{ width: 64, height: 64 }}
/>
```

宿主容器需给出尺寸。`appearance.state` 可传原始 `Uint8Array`，最大 65536 字节；不传时读取原引擎第一个内置预设。原始角色 iframe 自己拥有 WebGL、worker、WASM、指针交互和卸载。

## 接入资料

- [组件与源码所有者](docs/components.md)：可复用入口、组合边界、原语和依赖。
- [动画清单](docs/motion.md)：完整已追踪动画参数、触发条件、原始来源。
- [消息与生命周期接口](docs/transport.md)：分页、事件、回执、错误与清理。
- [Vestry 接入映射](docs/vestry-integration.md)：现有文件、契约、迁移顺序和验收条件。
- [状态与验收矩阵](docs/validation.md)：旧 live 实测与新 SDK 验证分开记录。
- [来源锁](provenance/source-lock.json)：ASAR 身份、原始哈希、五个精确 export 桥接。
- [机器可读组件清单](provenance/components.json)：所有者、状态、接入与阻塞项。

这不是恢复出的原始 TSX 工程。ASAR 没有 source map；运行时由原始 bundle 加窄 export 桥接构建，所有自定义代码只负责宿主边界。新的 SDK 浏览器实测尚未完成，不能把之前 `/live` 的实测结果等同于新封装已验收。
