# v10：恢复全屏遮罩 Shimmer

用户偏好回到此前的全屏处理画面。恢复历史 Thought 的99px字、-4px字距、1.48秒短语、0.95秒扫光与0.32秒双向遮罩切换。使用帧时钟，没有CSS异步动画。

发送后先保留真实消息24帧，再进入全屏处理；处理完成后接回回答与结果。三段分别为Thinking/定位账户/准备录入、匹配账户/准备三笔、比较假设/计算方案。保留v9的Evidence焦点修复。

2338帧 / 30fps / 77.933秒。相对于v9增加312帧全屏处理，后续画面和音效一起顺延。

| 时间 | 镜头 | 全屏处理时间 |
|---|---|---|
| 0.000–5.800s | Many tasks → one agent | — |
| 5.800–7.633s | Introduction | — |
| 7.633–10.833s | Promise | — |
| 10.833–13.033s | Simple entry title | — |
| 13.033–25.367s | Single entry: input → message → reply → approval | 17.033–21.500s |
| 25.367–26.800s | Recorded title | — |
| 26.800–29.000s | Batch title | — |
| 29.000–40.500s | Batch: input → message → reply → three entries | 33.533–36.500s |
| 40.500–43.033s | Analysis title | — |
| 43.033–62.600s | Analysis: question → assumptions → calculation → outcomes | 47.567–50.533s |
| 62.600–64.500s | Evidence title | — |
| 64.500–72.133s | Answer generates → native evidence → follow-up | — |
| 72.133–74.667s | Closing promise | — |
| 74.667–75.900s | Brand wordmark | — |
| 75.900–77.933s | Brand symbol | — |

三支参考、产品组件及原始适配边界沿用 [V8-SHOT-MAP.md](V8-SHOT-MAP.md)，本表替代旧时间码。当前配对播放器直接使用新时间点。
