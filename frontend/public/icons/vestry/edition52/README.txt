Vestry 图标全套 · Edition52

内容
- 234 个基础图标，含 1 个标记为历史待重做的旧 Car（ID: transport）
- 2 个独立可选雾蓝变体：卡夹 wallet_vertical_unified_stroke、咖啡杯 coffee-starbucks-aligned-c02
- 5 种渲染模式 × 明暗两种外观，每组 234 基础 + 2 变体，共 2,360 份 SVG
- 同源可交互 HTML、13 页 PDF、完整源 JSON、渲染器及重新导出脚本

从哪里开始
1. 当前默认配色：svg/multicolor/light/（236 份）
2. 打开 html/Vestry-Icons-Edition52.html，可搜索、分类、切换模式、明暗、字重和变体，并导出所选 SVG
3. pdf/Vestry-Icon-Book-Edition52.pdf 是彩色600 Gradient图鉴
4. manifest.json 列出每个文件、图标ID、变体父ID、模式、外观和SHA256

静态 SVG 的确切设置
- 600 Semibold，24px 光学尺寸，100% Medium，Gradient，Outline，无底板、背景透明
- 模式目录：automatic、monochrome、hierarchical、palette、multicolor
- 外观目录：light、dark；请分别放在浅色和深色背景上查看
- Tertiary 已选择：浅色 #959189，深色 #99958d
- Multicolor 使用图标各层已设计的颜色组合，Tertiary 不会把这些颜色替换为灰色
- Palette 保留当前两色 #555451 / #8c8982；两种背景下均保留这些手选颜色，深色背景需要时可在HTML手动调亮
- Automatic 按图标能力解析，不保证与 Multicolor 相同
- 两款雾蓝变体为可选项，基础文件保持原线框；Monochrome 模式仍为真正单色

数量说明
PDF 展示 233 个基础 + 2 个变体。旧 Car 尚待重做，因此从图鉴排除，但为保持完整的正式库与稳定ID，仍在HTML、源JSON和SVG导出中保留，并在清单中标记 historical=true。滑雪保留此前正式版本；本轮仅其余10个运动图标更新至获批版本。

复现与编辑
无需第三方依赖，安装 Node.js 后在本目录运行：node export-svg.cjs
脚本读取本包固定源及HTML内同版渲染器，重新生成全部2,360份SVG和manifest.json。需要不同字重/尺寸时，在HTML中选择并导出，或修改脚本的state；本包现成静态SVG不是可随意调字重的可变字体。不要只改CSS线宽来冒充不同光学尺寸或字重。
独立SVG文件可直接使用<img>或导入设计工具。若把同款SVG的多个版本直接内联到同一DOM，请为其gradient/mask/clipPath资源ID与引用添加实例前缀，避免跨实例冲突；本包HTML已处理此问题。

Figma
本包SVG可导入Figma，但本次交付不代表在线Figma文件已同步，也未附无法核验的Figma链接。
HTML为可离线打开的文件。本包不包含未经验证的公开发布URL。

版本校验
源JSON SHA256：f3050ac6d7e7c6f95c517ab287d40a1630115ce4941b97cc664726e5ab10214d
此包只包含Edition52正式记录及其2个获批变体。SVG结构、文件数量、唯一ID、资源引用和ZIP完整性已检查；不宣称进行了真实浏览器全页验证。
