# Dot 聊天页交互动画参数

以下数值来自安装包源码，单位按原实现换算为 ms。它们是源码事实，不是运行时测量。每项归属于实际 owning component，发送/接收/typing/面板保持各自的组件边界。

## 发送飞入

触发：检测 .message-row.self.pending；从 composer 实测 rect 移动到消息 body。

参数：600 ms；X/Y squish 18/4 px；overshoot 3 px；回执延后 200 ms；scale 的 offset 为 0、1/3、0.9、1。

曲线：平移由 stiffness=140 的 spring 生成，damping 根据移动距离和 overshoot 计算；压缩 cubic-bezier(.65,0,.35,1)，回弹 cubic-bezier(.19,0,.48,1)。

条件与清理：cp 的 reduced-motion 分支不安装发送 observer；dispose/完成取消动画、移除临时背景和属性。

源码：[wf](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:6897>) / [vf](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:6785>) / [native-room-1f624f1690af.js](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:7545>)。

## 发送背景/文本拉伸

触发：yf 用实际圆角拆为三个背景 span，保持圆角与文本宽度。

参数：190/600 × durationMs；默认 190 ms。

曲线：cubic-bezier(.73,.42,.54,1)

条件与清理：与平移动画统一 startTime；完成撤销临时 DOM/CSS。

源码：[yf](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:6849>) / [bf](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:6890>) / [native-room-d4d6b457f4a3.css](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-d4d6b457f4a3.css:286>)。

## 无 typing 时接收

触发：新 assistant/aeon 消息；展开行高/间距并淡入上移。

参数：默认 300 ms；上移 min(50%,96px)，并计入布局前后位置差。

曲线：cubic-bezier(.32,.72,0,1)

条件与清理：只在 visible、nearBottom、非 inert、非 reduced-motion 等准入条件满足时运行。

源码：[Hd](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:5714>) / [Ud](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:5758>) / [Gd](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:5860>) / [Kd](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:5867>)。

## typing 到消息过渡

触发：Ud 检测 .typing-indicator 占位，测量 typing bubble 与最终气泡是否贴近。

参数：typing 占位固定 400 ms；typing opacity 在 175/400 offset 到 0；消息淡入 250 ms。

曲线：linear；测量短气泡的行高/内边距，位置差容差 16 px。

条件与清理：data-replacing 避免 CSS 高度 transition 干扰；完成删除标记。

源码：[Ud](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:5758>)。

## 首批欢迎消息节奏

触发：initialMessageEntrance=ready；pendingIds/revealedIds 顺序揭示首批回复。

参数：首条等待 1500 ms；后续 600 ms；handoff 400 ms。

曲线：等待 timer 与接收动画分别拥有。

条件与清理：reduced-motion 跳过等待序列；隐藏文档停止 timer，恢复可见时重新计时。

源码：[$d](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:6091>) / [tf](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:6505>)。

## 三个 typing dots

触发：data-active=true，仅文档 visible 且 visible prop 为 true。

参数：8 s，steps(160,end)，无限；点 8×8 px、gap 4 px；phase offsets 0/.25/.5。

曲线：CSS @property --messaging-typing-phase；mod/cos 计算 opacity，保留原公式。

条件与清理：reduced-motion 无循环；forced-colors 使用 canvas/canvastext。

源码：[nd](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:5005>) / [native-room-d4d6b457f4a3.css](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-d4d6b457f4a3.css:1569>) / [native-room-d4d6b457f4a3.css](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-d4d6b457f4a3.css:1646>)。

## typing 显隐/占位

触发：data-visible 改变气泡 opacity、scale 和外层高度。

参数：气泡隐藏态 transition 100 ms，显示态 180 ms；scale .85→1；外层 height/padding 180 ms。

曲线：opacity ease-out；scale cubic-bezier(.2,.8,.2,1)；外层 cubic-bezier(.32,.72,0,1)。

条件与清理：reduced-motion 关闭 transition、scale=1。

源码：[native-room-d4d6b457f4a3.css](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-d4d6b457f4a3.css:1574>) / [native-room-d4d6b457f4a3.css](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-d4d6b457f4a3.css:1524>)。

## typing 文字 shimmer

触发：typing-label 显示。

参数：2 s 无限。

曲线：背景位置 -100%→200%。

条件与清理：只在 no-preference 且 forced-colors:none 运行。

源码：[native-room-d4d6b457f4a3.css](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-d4d6b457f4a3.css:1561>)。

## 姓名/活动背景尺寸

触发：Qn 测量内容宽高并更新 motion values、clip-path。

参数：宽高 300 ms；活动文字淡入淡出 150 ms；clip radius 14 px。

曲线：tween；shared.Zw=[.23,1,.32,1]。

条件与清理：首次 width=0 或 reduced-motion 时 jump；卸载 stop motion values。

源码：[Qn](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/room-view-eed2cf4d9c5c.js:265>) / [rr](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/room-view-eed2cf4d9c5c.js:372>) / [app-shared-5d8e744d1fa1.js](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/app-shared-5d8e744d1fa1.js:235170>)。

## 资料开关时头像/标题

触发：profile open 时 header 隐藏；保持真实按钮、aria 与 inert。

参数：150 ms；opacity 1↔0，scale 1↔.92。

曲线：tween；cubic-bezier(.23,1,.32,1)

条件与清理：reduced-motion duration=0；按压仅 motion-safe:active:scale-95。

源码：[lr](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/room-view-eed2cf4d9c5c.js:411>) / [room-view-eed2cf4d9c5c.js](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/room-view-eed2cf4d9c5c.js:550>)。

## 聊天头部占位

触发：--orbit-messaging-header-progress 在 profile 开闭时改变；消息 inset 随该变量计算。

参数：header inset=calc(var(--spacing)*28*progress)；使用 initial.tPn=fS 的 spring duration .5 s / bounce .1。

曲线：spring；由 source motion runtime 实现。

条件与清理：reduced-motion 使用 duration=0；该处转场与 lr 的 300 ms LayoutGroup 是独立层。

源码：[br](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/room-view-eed2cf4d9c5c.js:895>) / [hS](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/app-initial-74096abaa6b3.js:47633>)。

## 资料面板开闭与布局

触发：go/uo → Ino.Root=Dno；默认宽 300 px，profile maxHeight=80%。

参数：floating spring 300 ms / bounce .01；隐藏态 translateX=100%、scale=.8、opacity=0。

曲线：spring；显示态 translateX=0、scale=1、opacity=1。

条件与清理：reduced-motion 或对应即时隐藏条件 duration=0；使用 app-shell portal/anchor。

源码：[go](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/side-panel-5d7608ad82a1.js:2601>) / [Dno](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/app-initial-74096abaa6b3.js:261329>) / [Rno](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/app-initial-74096abaa6b3.js:261709>) / [lr](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/room-view-eed2cf4d9c5c.js:411>)。

## 回复面板/目标高亮

触发：打开 reply-chain、定位被回复消息。

参数：reply-chain transform 200 ms；reply highlight 1200 ms。

曲线：面板 cubic-bezier(.32,.72,0,1)；高亮 ease-out。

条件与清理：保留原装 reply-chain DOM、class 与焦点逻辑。

源码：[native-room-d4d6b457f4a3.css](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-d4d6b457f4a3.css:1409>) / [native-room-d4d6b457f4a3.css](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-d4d6b457f4a3.css:783>)。

## 附件加载/拖入

触发：上传 spinner；drag-active 文件遮罩。

参数：spinner 800 ms 无限；拖入 overlay opacity/visibility 120 ms。

曲线：spinner linear。

条件与清理：spinner reduced-motion animation:none；上传仍受 room/capability/disabled gate 控制。

源码：[native-room-d4d6b457f4a3.css](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-d4d6b457f4a3.css:727>) / [native-room-d4d6b457f4a3.css](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-d4d6b457f4a3.css:1372>) / [pl](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/native-room-1f624f1690af.js:2158>)。

## 电脑授权状态

触发：side-panel Ma 的 confirm/pending/failed/connected 状态。

参数：状态淡变 150 ms；pending 分段 delay 步长 2 s；连接态等待闪烁周期 2 s。

曲线：来源 easing He；按连接/撤销方向排列 5 段。

条件与清理：reduced-motion duration=0、delay=0，停止闪烁。

源码：[Ma](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/side-panel-5d7608ad82a1.js:1456>)。

## Dot 到聊天头像的飞行

触发：handoff phase=flying 且源/目标 painted bounds 已获得。

参数：650 ms；无 destination 的结束 timer 为 1050+800 ms。

曲线：cubic-bezier(.77,0,.175,1)；同时改变位移、scale 与颜色。

条件与清理：reduced-motion flight=0；resize/visibilitychange finish；卸载 cancel/clear timer。

源码：[O](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/dot-onboarding-flight-c09757761bbd.js:5>) / [p](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/dot-onboarding-ring-9f4fcae118bb.js:42>)。

## Onboarding 共用参数

触发：ring 中定义的参数供 setup 页和 handoff 使用；不同阶段选择对应参数。

参数：grow 650；hole 400 / delay 250；welcome exit 240；step exit 280；flight delay 80；long flight 1050；birth delay 140；reveal 800 / stagger 100 ms。

曲线：easeEnter [.23,1,.32,1]；easeMove [.65,0,.35,1]；fade [.37,0,.63,1]；settle [.22,1,.36,1]。

条件与清理：这些是配置值，不能等同于每次聊天路由都会运行全部阶段。

源码：[p](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/dot-onboarding-ring-9f4fcae118bb.js:42>) / [l](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/dot-onboarding-ring-9f4fcae118bb.js:3>) / [app-shared-5d8e744d1fa1.js](<../../../../.codex-analysis/codex-26.928.20755-dot/formatted/webview/assets/app-shared-5d8e744d1fa1.js:235170>)。

## 头像指针平滑恢复

触发：frame.mjs 中恢复 deferredHover，将指针映射到 engine。

参数：恢复前 300 ms 等待；200 ms 从中心插值到 clamped pointer。

曲线：smoothstep：p*p*(3-2*p)。

条件与清理：reduced-motion progress=1；WASM 内部骨骼/动作时序不由 ASAR JS 常量表完整描述。

源码：[frame.mjs](<../../../../.codex-analysis/codex-26.928.20755-dot/raw/extracted/webview/assets/orbit-character-361454329b588d31/a12836782bb687ef/frame.mjs:213>)。

## 发送 spring 的计算

`distance=hypot(dx,dy)`；`h=distance===0?0:min(3/distance,.99)`；`ratio=h===0?1:-log(h)/hypot(pi,-log(h))`；`damping=2*ratio*sqrt(140)`。运行库将该 spring 转为 WAAPI easing。移动距离、zoom、实际 body rect 会影响结果，不能用固定 cubic-bezier 替代。

所有 CSS keyframe/selector 的完整声明与 media 条件都已写入 source-index.json。源码中显式 reduced-motion、document visibility、inert、动画 cancel、observer/listener/timer cleanup 分支一并保留。
