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

需要 PNG 时，在同一 Python 环境运行 `python -m pip install playwright` 和 `python -m playwright install chromium`，再执行上述命令并追加 `--png`。已有 Edge 时可用 `--png --channel msedge`。每张卡输出以卡片 ID 命名的 HTML、默认 PNG 和展开菜单的 .menu.png。打开任一 HTML 可以展开资料或菜单；反馈和业务动作只展示预览状态。

## 内容约定

照 [批量样例](assets/example.json) 准备 UTF-8 JSON。顶层 sources 保存原始材料的 id、title、kind、evidence；cards 一次接收多张卡。每张卡包含 id、kind、category、title、summary、items，按需提供 actions。每个 item 有独立 id、label、detail、source_ids。ID 使用小写 ASCII 字母起始及字母、数字、短横线、下划线；沿用上游对象 ID 的稳定映射，排序和改标题时保持引用。资料可被多卡复用。evidence 写可核对的事实；保留出处名称或原文定位。资料不全时省略数字、日期、完成率，具体写出待核对处。示例数据不代表真实用户记录。

| 用户要判断什么 | kind 与排布 |
| --- | --- |
| 下一阶段学什么 | route；按学习顺序提供阶段，current 指向当前阶段 ID，下方展开该阶段的重点和资料。 |
| 怎样走到现在 | events；按证据支持的先后顺序列事件，时间未知时保留相对顺序。 |
| 两种或数种选项有何不同 | compare；同一比较维度的备选项并排，窄屏纵排。 |
| 哪些对象已有结果、哪些待处理 | status；逐项写对象及当前状态，证据放在对应行。 |

## 卡面与验收

同一张浅色玻璃面承载类别、结论标题、一句摘要、内容结构和可用动作。当前路线节点用强调色，资料块显示可辨识的标题和类别。次要反馈放在右上省略号菜单，依次为调整卡片、不感兴趣、信息有误、内容重复。保留“调整卡片”的补充说明。只在有相应业务语义时提供底部动作。

逐张打开默认和菜单 PNG，核对标题、当前节点、资料归属、菜单是否遮挡或裁边，再缩窄 HTML 检查长文本。生产端的按钮、焦点及菜单行为对照仓库的 docs/UI_DEVELOPMENT.md 和 docs/UI_CONTRACT.md；需要配置业务弹窗时使用同目录的 tebb-dialog-design 技能。
