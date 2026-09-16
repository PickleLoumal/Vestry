# Introducing Vestry — v8 镜头映射

2026-09-09。2026 帧 / 30fps / 67.533 秒。v5 的重复代码、独立 Thinking 和多次重复结果已移除；本文件替代 V5-SHOT-MAP.md。

主参考：[Introducing GPT-5](https://youtu.be/boJG84Jcf-4)。辅助参考：[Refreshed.](https://youtu.be/k3d_xeVxEOE)。第三参考：[Personal Finance in ChatGPT](https://www.youtube.com/watch?v=ksfHQLmV-Fg)。三者同时保留。

| Vestry 时间 | 内容 | 参考对应及适配 |
|---|---|---|
| 0.000–5.800s | Many tasks → one agent | 主片 0–5.8s 菜单展开、收拢 |
| 5.800–7.633s | Introduction | 主片 5.8–7.63s；原始横向轨迹、补字时点 |
| 7.633–10.833s | Promise | 主片 7.63–12.13s 独立标题 |
| 10.833–13.033s | Simple entry title | 主片 12.13–15.93s 能力独立成屏 |
| 13.033–20.900s | Single entry: input → message → reply → approval | 主片 15.93–19.13s 输入；第三片 20.8–30.5s 提交和生成；第三片 10.5–12.5s 对象展开 |
| 20.900–22.333s | Recorded title | 独立文案屏，产品文案适配 |
| 22.333–24.533s | Batch title | 主片 28.03–31.23s 能力标题 |
| 24.533–33.067s | Batch: input → message → reply → three entries | 第三片 10.5–12.5s 列表内部变化；真实消息及回答连续保留 |
| 33.067–35.600s | Analysis title | 主片 38.9–41.43s 能力标题 |
| 35.600–52.200s | Analysis: question → assumptions → calculation → outcomes | 主片 41.43–51.67s 输入、正文、滚动至代码；结果由 Vestry 三方案曲线承接 |
| 52.200–54.100s | Evidence title | 主片 63.8–67.63s 独立能力文案 |
| 54.100–61.733s | Answer generates → native evidence → follow-up | 主片 67.63–75.27s 正文、选择、推近、浮层及追问；原生 Evidence 替换浮层功能 |
| 61.733–64.267s | Closing promise | 主片 81.03–86.13s 独立收尾文案，删去冗余 CTA |
| 64.267–65.500s | Brand wordmark | 辅助片 47.5–55.5s 字形轮廓到实心的短时适配 |
| 65.500–67.533s | Brand symbol | 主片 86.13–89.4s 字标之后的中心符号 |

## 产品与叙事边界

- 直接导入仓库 ChatInput、TranscriptRow、AttributedAnswerRenderer、VestryDataTable、VestryLogo。保留 Inter、原生消息气泡与 Evidence 样式。影片以镜头缩放改变可见大小。
- 交易为动画抽象对象：单筆咖啡与三笔批量录入，明确审核按钮后才显示 Recorded。模拟数据和空事件处理，不写账本。
- 计算前只显示现金、支出、预留和收入假设。计算后显示 14.0 / 15.6 / 16.0 个月三个不同结果。使用 420000/30000、420000/27000、480000/30000，10% 指总支出下降3000，可由灵活支出承担。
- Evidence 使用原生二级详情；影片局部 CSS 修正相机缩放后的定位坐标，未修改产品组件。
- 文案独立成屏。表格仅为计算输入，不充当 Evidence。

## 一比一程度的实际限制

这是一版按参考片段适配的 Vestry 产品片，不是逐像素复制。总时长从主片89.4秒调整为67.53秒，以去除无新信息的重复。原生 Vestry 字号比例、不同长度的文案、交易审批、分析数据会导致布局与时点适配。标题横向位置使用原始采样；Evidence 镜头缩放用光流估计；输入使用文字覆盖变化代理，不能反推出真实按键或原作者动画参数。原声没有复制，配乐与键盘声为新合成素材。音频数值验证不等同于主观听感验收。
