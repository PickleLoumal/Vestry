# 视频拆解方法与本轮证据

## 方法

1. 保存原帧率和时间码，先看整片叙事，再用每15帧总览定位候选事件。
2. PySceneDetect AdaptiveDetector 给出候选切点；它在白底 UI 中会漏掉语义切换，输入与滚动也会误报。人工镜头表是剪辑依据，候选 JSON 不是自动剪辑决策。
3. 对标题、输入、选区、菜单单独裁剪，事件之前保留约0.3秒；按原30fps细查。记录位置、宽高、停顿、字符生长、遮罩、前后对象是否同一对象。
4. 标题黑色像素边界用于测量字高及横向轨迹。主片标题字高约69源像素，不是整块缩放。轨迹的指数拟合仅描述观测，不能唯一推断 spring 参数。
5. 对主片f2130–2170用OpenCV金字塔Lucas–Kanade光流，前后跟踪误差小于0.8px，RANSAC相似变换排除离群点。局部放大由1到约1.4993。输出每帧scale及inliers。
6. 输入框暗像素覆盖增长只作为节奏代理，不能等价字符数；换行也会影响结果。Vestry使用相同非匀速曲线驱动内容，并从同一帧表生成键盘声音。
7. 以事件起点建立原片/实现配对。比较连续时间，不能只凭漂亮截图验收。每次发现版式跳动、浮层错误、重复结果，修正后重新渲染。

## 已采用的公开资料

- [动画逆向技能源码](https://github.com/scriptscrypt/animation-reverse-engineering)：取得素材、观察、局部拆解、实现、对照。查询时30 stars；适用性来自工作流，不来自热度。
- [PySceneDetect detectors](https://www.scenedetect.com/docs/latest/api/detectors.html)：自适应场景检测与候选切点。
- [OpenCV optical flow](https://docs.opencv.org/5.0/tutorials/others/optical_flow.html)：稀疏特征跨帧跟踪。
- [FFmpeg filters](https://ffmpeg.org/ffmpeg-filters.html)：精确选帧、音频统计及响度归一化。
- [Remotion spring](https://www.remotion.dev/docs/spring)、[Sequence](https://www.remotion.dev/docs/sequence)、[frame-driven properties](https://www.remotion.dev/docs/animating-properties)：由帧控制的可复现动画。

## 本轮完成与限度

- 生成15个连续、不重叠镜头，2026帧；全部三条输入在提交前完整出现；237个文字音效事件来自同一时间表。
- v7完整渲染后抽检输入、发出消息、生成、审批、表格滚入、代码、曲线、Evidence和标题；发现交易对象太小、Evidence第二层被原生定位覆盖、preview换行不一致；v8修正并重渲染。
- 成片音轨使用两遍loudnorm，目标-17.6 LUFS、-2 dBTP。测量见out/introducing-vestry/audio-mastering.json。
- 当前仓库TypeScript整体检查存在既有路径别名和旧合成文件错误；不能宣称全仓库类型检查通过。Remotion真实组件打包和全片渲染单独验证。
- Figma Motion / Computer Use依然可用于需要手调的几何或关键帧。本轮通过Remotion帧轨迹和原生组件完成，未使用Figma，也未声称Figma已验收。
- 未声称逐像素一比一、原曲还原或主观音质已通过；具体适配见镜头表。

## 审片页实测

- 原8767 SimpleHTTP服务器对视频Range请求返回200，成片seekable为0，无法正确跳段。新增本地8768字节范围服务器，返回206及正确Content-Range。
- 浏览器实测主片Evidence起点71秒，对应Vestry57.4667秒；两边均从各自起点连续播放。逐帧按钮从44.2前进到44.233333秒。
- 成片H.264 1920×1080 / 30fps；AAC 48kHz双声道。完整解码退出码0。黑场检测只在44.2秒深色代码入场检出0.233秒，人工关键帧确认属于深色代码背景。
- 补查正文最早生成帧，修正未闭合Markdown强强调造成的星号外露；实际原生渲染帧验证为加粗14.0。

## v9：Evidence 选中行四角灰块

用户指出 v8 四角有灰色残片，此前审片遗漏。定位帧 f1782。

实测选项按钮 `:focus-visible=true`，box-shadow 包含 2px zinc-300 ring；其父滚动容器 overflow:auto 裁切焦点环直边，圆角处留下四块灰色残片。来源是影片声明式打开 Radix 浮窗时的自动焦点，而当前镜头呈现鼠标操作。

修复在影片 NativeEvidenceOpen 中清理该浮窗内的合成焦点，不删除产品键盘焦点样式，不修改产品组件、不遮挡四角。原生 active 背景、圆角和浮窗阴影保留。f1782 PNG 前后对照已视觉确认。

## v10：用户要求恢复旧版全屏遮罩

从当前任务历史恢复旧版 Thought，保留字级扫光与短语横向遮罩参数。对三段处理中画面与返回产品的前后帧进行抽查，确认输入后进入全屏、处理后返回原消息并继续生成。新增312帧；时间表和音频237个文字事件同步顺延；审核和完成音由共享处理时长计算。类型检查未在IntroducingVestry/introducingMotion中报告错误，仓库旧类型错误仍存在。
