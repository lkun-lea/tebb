---
name: tebb-card-design
description: 为 tebb 设计和批量渲染有资料依据的学习路线、事件流、对比和状态卡，生成统一卡面与反馈菜单的独立 HTML 和单卡 PNG 供审稿。
---

# tebb 资料卡

从用户要做的判断起稿。先把原始资料整理成带稳定 ID 的清单，再让模型输出结构化卡片。卡面由同一渲染器排版。当前入口生成独立预览；生产接入须另按业务权限与审稿结果处理。

## 从仓库根目录复现

使用 Python 3.9 或更高版本。生成四种示例卡的 HTML：

```sh
python .agents/skills/tebb-card-design/scripts/render.py .agents/skills/tebb-card-design/assets/example.json output/card-preview
```

需要 PNG 时，在同一 Python 环境运行 `python -m pip install playwright` 和 `python -m playwright install chromium`，再执行上述命令并追加 `--png`。已有 Edge 时可用 `--png --channel msedge`。每张卡输出以卡片 ID 命名的 HTML、默认 PNG 和展开菜单的 .menu.png。路线还导出每个阶段的 .stage-ID.png。打开任一 HTML 可以切换节点、打开原文或展开菜单；反馈和业务动作只展示预览状态。

## 内容约定

照 [批量样例](assets/example.json) 准备 UTF-8 JSON。顶层 sources 保存原始材料的 id、title、kind、evidence；cards 一次接收多张卡。每张卡包含 id、kind、category、title、summary、items，按需提供 actions。每个 item 有独立 id、label、detail、source_ids。ID 使用小写 ASCII 字母起始及字母、数字、短横线、下划线；沿用上游对象 ID 的稳定映射，排序和改标题时保持引用。资料可被多卡复用。href 存放经授权的原文地址。description 可写一句有依据的读者说明，evidence 保存证据或原文上下文；二者相同只显示一次。没有说明或证据时只显示已有字段。资料不全时省略数字、日期、完成率，具体写出待核对处。示例数据不代表真实用户记录。

| 用户要判断什么 | kind 与排布 |
| --- | --- |
| 下一阶段学什么 | route；按学习顺序提供阶段，current 指向当前阶段 ID，下方展开该阶段的重点和资料。 |
| 怎样走到现在 | events；按证据支持的先后顺序列事件，时间未知时保留相对顺序。 |
| 两种或数种选项有何不同 | compare；同一比较维度的备选项并排，窄屏纵排。 |
| 哪些对象已有结果、哪些待处理 | status；逐项写对象及当前状态，证据放在对应行。 |

## 卡面与验收

同一张浅色玻璃面承载类别、结论标题、一句摘要、内容结构和可用动作。当前路线节点用强调色，资料行用类型图标和小字标示类别，标题加粗，证据说明另起一行；原文入口使用右侧箭头和可见的键盘焦点。次要反馈放在右上省略号菜单，依次为调整卡片、不感兴趣、信息有误、内容重复。保留“调整卡片”的补充说明。只在有相应业务语义时提供底部动作。

逐张打开默认和菜单 PNG，核对标题、当前节点、资料归属、菜单是否遮挡或裁边，再缩窄 HTML 检查长文本。生产端的按钮、焦点及菜单行为对照仓库的 docs/UI_DEVELOPMENT.md 和 docs/UI_CONTRACT.md；需要配置业务弹窗时使用同目录的 tebb-dialog-design 技能。
## 节点和归档资料

路线的每个阶段都可以点击。Tab 聚焦当前阶段，左右方向键切换，Home/End 到首尾。链接片段记录正在查看的阶段，刷新保留选择；从无片段地址打开时使用输入中的 current。切换只浏览详情，空阶段显示“此阶段暂无资料”。浏览资料不会调整路线、替换已选资料或提交反馈，替换须由用户明确指定后才修改输入。

资料的可选 href 是稳定的原文位置。对本地文件使用相对输入 JSON 的 archive/ 路径，支持 Markdown、文本、PDF 和常用静态图片。保留输入与归档的目录关系；移动输出到另一台机器时重新生成。兼容独立复测输入的 “archive/文件.md § 段落说明” 定位格式。HTTP(S) 链接仅在用户授权后通过可重复的 `--allow-host 主机名` 放行。本地归档须存在，越界路径及未授权目标会使该批次校验失败。有地址的资料整行可点击，Tab 聚焦后按 Enter 打开原文。有证据但没有地址的资料直接显示正文，省略跳转箭头。技术资料正文里的目录、命令和 § 原样保留。
生成后可用同一 Python 环境执行 `python .agents/skills/tebb-card-design/scripts/check_routes.py 输入.json 输出目录 --channel msedge`，核对每个节点的键盘选择、刷新、详情、空材料及重复打开的来源地址。生成时授权的主机名也传给检查脚本。
## 重点简报与版本回顾

有一项明确结论并需结合多个事实判断时，使用 study-brief 或 version-brief。两种卡沿用反馈菜单和双动作区，正文按 blocks 的顺序组合。tags 放主题或待处理事项，metrics 并列指标，streak 逐段显示已记录的天数，dates 放日期胶囊；timeline 排时间点，contrast 对照前后口径，paragraph 和 caption 分别承载解释和次要上下文。各块可删减、重排。缺数据时省略对应块；把未知天数当作未打卡也会误导。逐步阅读资料且需键盘切换节点时继续使用 route。

[公开结构样例](assets/editorial-example.json) 使用虚构内容和 tebb。将该文件作为同一个 render.py 的输入，加 --png 可连背景导出。HTML 中保留真实文本、列表项和原生菜单；主按钮仅在本地回显预览动作。审稿用的私人文案与参考图存于仓库外。


### 位图对稿时校准文字

给旧版和候选版使用相同 Edge 版本、操作系统、视口、页面缩放、DPR 和截取范围。用 CDP 的 CSS.getPlatformFontsForNode 分别读取拉丁字、中文及混排样本，记录实际 family、PostScript 名和 glyphCount；CSS 声明只说明候选顺序。分别量胶囊边缘、可见字形墨迹和文本行的宽度。对浅底灰字，可对同一墨迹边缘取 RGB 最大减最小的均值来比较彩边，彩色字体须采用另一基线。保留修改前截图，至少跨两张卡比较短标签、混排标签与整句，并换一组文案确认换行、焦点、点击及窄屏布局。

当前 Windows Edge 实测中，简报卡面的独立合成层减少了文字彩边；标签使用系统 UI 字体和内容自适应内边距。其他平台或浏览器更新后要重新核对。参考 PNG 无法证明原作者的字体文件、操作系统、字号、ClearType 设置或采样过程，不能据此宣称已恢复原渲染环境。

## 地点与体验选择

当用户在几个地点之间做选择，先找真正改变选择的现场差异，例如设施或同行体验。差异能在场景中看清时用 `place-compare`：桌面并排、窄屏顺序排列；名称贴景，体验标题紧随图面，集合时间、路线距离等事实就近呈现。标题直接帮助选择，共同的待核实项集中在底部一处。若起决定作用的是可用时间与集合先后，按同一时间尺度表达；只有时间信息时不为填充画面而使用地点卡。

从仓库根目录将 [地点示例](assets/place-example/input.json) 传给同一个 scripts/render.py。输入可与其他 kind 混批。places 至少有两个唯一 id，各自提供 name、experience，按需提供 facts 和 scene；facts 按输入顺序呈现，每项有 value，可附 label。window、check、data_label 均可省略。未核实的开放情况、实际耗时不从距离换算。

插画和获授权的照片预先放入输入 JSON 旁专用的 media/ 目录，scene.file 相对该目录，scene.alt 描述画面，scene.type 为 illustration 或 photo。只放本批可使用的素材，使用前核对来源及授权。渲染器将本地 PNG/JPEG 嵌入输出 HTML，预览离线打开即可；不会检索网络或代为判断版权。全卡同类素材的性质在卡尾标明，混用时逐图标明。没有合适素材就省略 scene，缺失文件显示“暂无场景图”，仍可按已核实的文字选择。示例内两幅图为获选 A 稿的演示插画，不作为真实地点照片。

### 反馈与状态的颜色

重点简报可显式指定 `palette: "semantic"`。类别与当前项用青绿，主操作用蓝，待确认或需补充用琥珀，确有结果的正反馈用绿，其余信息保持中性。按事实挑选角色，同状态可连续出现。用简短状态词配合符号（如“! 待补充”“✓ 已通过”），让去色后仍能区分。类别颜色不表示学习完成。浅色预览的正文及按钮文字与实际底色至少 4.5:1，键盘焦点始终可见。

[面试反馈输入](assets/interview-example.json) 可直接交给同一 render.py。study-brief、version-brief 的 tags 支持字符串或带 role、label 的标签；feedback 块每行提供 title、detail 和 status。角色为 neutral、current、pending、positive。已有字符串标签和未指定配色的简报继续沿用原样式。独立交互预览可内嵌 [同一份色板](assets/semantic.css)，在 semantic 容器内按真实状态设置 data-tone。

通用 status 卡可只给有依据的 item 加 status 对象，使用同一组 role、label；资料仍按 source_ids 归入原条目。未标注的条目保留普通排版。参见[出发前清单](assets/status-example.json)。
