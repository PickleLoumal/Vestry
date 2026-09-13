# Introducing Vestry

当前审片版：`out/introducing-vestry/Introducing-Vestry-Review-v10.mp4`，1920×1080 / 30fps / 77.933秒。之前v3、v5、v7均为保留的中间输出。

本地审片：`research/review.html`（支持范围请求的审片服务器 http://127.0.0.1:8768/review.html）。对应参考及适配：`research/V10-SHOT-MAP.md`。拆解方法和验证限制：`research/METHOD-AND-QA.md`。

从repository root执行：

```sh
node vestry-demo-assets/remotion/scripts/export-film-cues.cjs
source venv/bin/activate
python vestry-demo-assets/remotion/scripts/introducing-sound-design.py
```

在remotion目录执行 `npx remotion render IntroducingVestry out/introducing-vestry/Introducing-Vestry-v10.mp4 --codec=h264 --crf=17 --concurrency=4`。最后从repository root调用 `python vestry-demo-assets/remotion/scripts/master-introducing.py <input.mp4> <output.mp4>`。

真实产品组件只读复用；没有修改产品业务流程；模拟数据不会写入账本。本轮将源码纳入 Git；未发布。

启动审片服务器：`source venv/bin/activate && python vestry-demo-assets/remotion/scripts/serve-review.py`。原研究服务器8767仍保留。

v9 修复 Evidence 自动焦点环被裁切成四角灰色残片，镜头时长、声音和其余设计保持 v8。

v10 根据用户偏好恢复三段全屏大字遮罩shimmer。


## Git 素材边界（2026-09-14）

纳入当前 v10 合成、共享帧表、测量 JSON、声音生成与后期脚本、审片页面，以及播放必需的本地音频。原始参考视频、接触表、旧成片、压缩包和输出截图保留在本地，不随源码提交；审片页面中的参考片与成片 URL 需要本地相应文件。

源码使用随附 OFL 许可证的 Inter（regular/medium）和 Libre Caslon Text。此前 OpenAI Sans 字体文件保持本地原样，未纳入 Git。Inter 替换后尚未重新渲染或视觉验收，旧 v10 MP4 不能证明新字体的排版结果。

当前声音：pulse.wav 与 typing.wav 为原创确定性合成、48kHz 双声道、77.933秒；mouse-click、whoosh、ui-switch 是研究中记录的 Remotion CC0 音效。未使用参考影片原曲。旧 score.wav 未被当前合成使用，不随提交收录。

本轮只执行类型/语法、资源引用、连续帧表与音频长度检查；未执行渲染或发布。
