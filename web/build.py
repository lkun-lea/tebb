"""生成可部署在任意子路径下的免登录官方站。运行 python web/build.py。"""
import shutil
import engineering
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "dist"
REPO = "https://github.com/lkun-lea/tebb"
VERSION = "0.5.0"
DOWNLOAD = f"{REPO}/releases/download/v{VERSION}/tebb-{VERSION}-windows-x64.zip"
POSTS = engineering.POSTS + [
    ("review-duration", "产品故事", "一次方案评审，为什么要等你选 45 分钟？", "看 Windows 开发版怎样把一个缺少条件的任务带回原会话。", [
        ("先交代要做的事", "示例任务是安排一次方案评审，并留出讨论时间。评审时长会影响安排，伙伴在原会话里追问，任务进入等待补充的状态。"),
        ("在今日里补上条件", "打开今日，看板列出原问题和 30、45、60 分钟三个选项。需要留三刻钟时，选 45 分钟，再点「回复原任务」。也可以自行填写时长和理由。"),
        ("回到原会话核对", "通过「查看上下文」回到发起评审的对话，核对原问题和补充内容。选择后还需提交，Windows 收到时才会更新原任务。")], "blob/main/docs/TODAY_BOARD.md"),
    ("project-companions", "产品故事", "给一个项目，留一位熟悉它的伙伴", "从打开文件夹开始，把讨论、资料和下一次行动留在同一个项目里。", [
        ("从一个具体问题开始", "假设你在准备一场方案评审。打开项目文件夹，把已有的说明文档附在聊天中，问研究助手：“这份方案有哪些结论还缺少依据？”先确认它看到了哪些材料，再决定接下来要补哪一段。"),
        ("让不同的伙伴分工", "需要一起讨论时，可以创建协作群，用 @ 指定研究或写作伙伴。研究伙伴核对资料，写作伙伴根据已确认的结论整理提纲。群里的往来和项目私聊分别保留，方便回到原话题。"),
        ("给下一次工作留个起点", "有用的答复可以收藏为笔记，下次再作为资料加入聊天。需要改文件时，先给项目授权，再核对实际差异和命令结果。重新打开同一文件夹，可以沿着项目中的会话继续。")], "blob/main/docs/FOLDER_PROJECTS.md"),
    ("getting-started", "使用指南", "在 Windows 上开始第一段对话", "下载、解压、连接自己的模型，然后用一份文档试试伙伴聊天。", [
        ("完整解压便携包", "下载 Windows x64 ZIP，在 Windows 10 或 11 上完整解压，保留 tebb.exe 旁的 runtime 文件夹，再启动 tebb.exe。客户端需要 WebView2 Runtime，便携包已包含 Python 运行环境。"),
        ("连接自己的模型", "在模型设置中填写模型服务地址、模型 ID 和该服务签发的 API Key，保存后选为聊天模型。先发一条普通问题确认可以收到回复。要让伙伴调用工具，请选用支持工具调用的模型。"),
        ("试一次有来源的提问", "打开伙伴聊天，附上一份你愿意交给所选模型处理的说明文档，问：“请列出这份说明中提到的三个步骤。”对照原文看看答案，再追问其中一个步骤。只有确实需要读写目录时，再授权对应的项目。")], "blob/main/docs/GETTING_STARTED.md"),
    ("release-0-5-0", "版本手记", "v0.5.0，从学习计划到每日回顾", "把学习阶段排进日程，让陪伴留下记录，按自己的时间收到早晚报。", [
        ("把学习安排进日程", "在主聊或伙伴入口生成学习路线卡片，把每个学习阶段排进日程。关掉窗口再打开，仍能回看当初的安排。"),
        ("留住陪伴的记录", "在陪伴日记里打开自动记录，随时查看内容来源。刷新页面或重启后，已经记下的片段仍在。"),
        ("按时收到早晚报", "按自己的时间和内容偏好设置早晚报。Windows 在后台运行时，到点汇总获准使用的本地资料，送到你的主聊，同一期不会重复投递。电脑关机或后台退出时无法到点执行；飞书外发需要另行授权。"),
        ("升级前先备份", "Windows 10 / 11 x64 需要 WebView2 Runtime。安装版运行 setup.exe，便携版完整解压 ZIP 后启动 tebb.exe。升级前退出旧版并备份数据目录，默认数据位于 %LOCALAPPDATA%/DeskCompanion。安装版与便携包的 SHA256 见正式 Release 随附清单。")], "releases/tag/v0.5.0"),
    ("release-0-4-1", "版本手记", "v0.4.1，让对话更清晰", "新对话先保留为草稿，流式回复保留已收到的片段，飞书连接由你确认。", [
        ("先写草稿，发送时建立会话", "点击新对话后可以先写下想法，普通对话在首次发送时进入列表。暂时切页后可以回到当前窗口继续写；关闭窗口前，仍建议先保存重要内容。"),
        ("看得见回复的真实进度", "这一版修复了流式正文被后续刷新覆盖的问题。已经收到的片段会保留，中断时可以看到实际状态，再决定是否继续。"),
        ("升级后核对外部连接", "先退出旧版并备份本地数据目录，再解压替换程序文件。需要使用飞书日程等能力时，在连接页面核对账号并明确连接。完整改动和校验文件可在正式 Release 中查看。")], "releases/tag/v0.4.1"),
]


def page(title, description, body, prefix, section):
    def nav(label, url, active):
        current = ' aria-current="page"' if active else ''
        return f'<a href="{url}"{current}>{label}</a>'
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · tebb.</title><meta name="description" content="{escape(description)}">
<link rel="icon" href="{prefix}assets/pet.svg"><link rel="stylesheet" href="{prefix}assets/site.css"></head><body>
<a class="skip" href="#main">跳到正文</a><header><div class="bar"><a class="brand" href="{prefix}index.html" aria-label="tebb 首页">tebb<span>.</span></a><nav aria-label="主导航">
{nav("产品",prefix+"index.html",section=="product")}{nav("博客",prefix+"blog/index.html",section=="blog")}<a href="{REPO}">GitHub ↗</a></nav></div></header>
<main id="main">{body}</main><footer><a class="brand" href="{prefix}index.html">tebb<span>.</span></a><a href="{REPO}/issues">反馈问题 ↗</a></footer></body></html>"""


def cards(posts, prefix):
    result = []
    for slug, category, title, summary, _, _ in posts:
        if slug in engineering.STEPS:
            label = 'Android · Windows · ECS' if slug == 'android-super-agent' else 'POST → SSE'
            visual = f'<div class="tech-cover">{label}</div>'
        elif slug == "release-0-5-0":
            visual = f'<img src="{prefix}assets/release-0-5-0.webp" alt="" loading="lazy">'
        elif slug == "release-0-4-1":
            visual = f'<img src="{prefix}assets/release.webp" alt="" loading="lazy">'
        elif slug == "getting-started":
            visual = f'<img src="{prefix}assets/notes-1.webp" alt="" loading="lazy">'
        else:
            visual = f'<div class="pet-cover"><img src="{prefix}assets/pet.svg" alt=""></div>'
        result.append(f'<a class="story" href="{prefix}blog/{slug}/index.html"><div class="cover">{visual}</div><small>{category}</small><h3>{title}</h3><p>{summary}</p></a>')
    return '<div class="stories">' + ''.join(result) + '</div>'


def write(path, content):
    target = OUT / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def build():
    shutil.copytree(ROOT / "assets", OUT / "assets", dirs_exist_ok=True)
    hero = f"""<section class="hero"><div class="wrap"><div class="intro">
<p class="eyebrow"><img src="assets/pet.svg" width="34" height="34" alt="">tebb 桌面伙伴</p>
<h1>一个更了解你的Personal agent</h1>
<div class="actions"><a class="primary" href="{DOWNLOAD}">↓ 下载 Windows 版</a><a class="secondary" href="{REPO}">查看源码 ↗</a></div><p class="meta">v{VERSION} · Windows 10 / 11 x64 · 便携 ZIP · 113 MiB</p></div>
<figure class="scene"><a id="zoom" href="assets/notes-1.webp" aria-label="放大当前实机画面"><img id="demo" src="assets/notes-1.webp" width="1440" height="927" fetchpriority="high" alt="Windows v0.5.0 实机 · 学习路线排进日程"></a><figcaption><span>Windows v0.5.0 实机 · <span id="step">学习路线排进日程</span></span><span class="controls"><button hidden id="play">播放演示</button><button hidden id="next">下一帧</button></span></figcaption></figure><script defer src="assets/demo.js"></script></div></section>"""
    home = hero + '<section class="section"><h2>在项目里，伙伴能做什么？</h2><div class="features">' + ''.join(
        f'<div><h3>{title}</h3><p>{desc}</p></div>' for title, desc in [
            ("把学习排进日程", "生成学习路线卡片，把每个阶段安排进日程，随时回看原来的安排。"),
            ("留住陪伴记录", "让伙伴自动记下陪伴片段，查看来源，刷新和重启后仍能回看。"),
            ("按时收到早晚报", "按自己的时间和内容偏好，在后台到点汇总本地资料送到主聊。")]
    ) + '</div></section><section class="section"><div class="heading"><h2>官方博客</h2><a href="blog/index.html">全部文章 →</a></div>' + cards(POSTS[:2] + [POSTS[-2]], '') + '</section>'
    write("index.html", page("产品介绍", "tebb 本地优先的 AI 伙伴工作区，下载 Windows 版或查看开源代码。", home, "", "product"))
    categories = [("全部文章", ""), ("工程笔记", "engineering"), ("产品故事", "stories"), ("使用指南", "guides"), ("版本手记", "releases")]
    for category, key in categories:
        prefix = "../../" if key else "../"
        links = ''.join(f'<a href="{prefix}blog/{route+"/" if route else ""}index.html"'+(' aria-current="page"' if route==key else '')+f'>{label}</a>' for label, route in categories)
        body = '<section class="section archive"><p class="eyebrow">tebb. / 编辑部</p><h1>官方博客</h1><nav class="filters" aria-label="文章栏目">'+links+'</nav>'+cards([p for p in POSTS if not key or p[1]==category],prefix)+'</section>'
        write("blog/"+(key+"/" if key else "")+"index.html",page(category+" · 官方博客", "产品故事、使用指南与版本手记。",body,prefix,"blog"))
    for slug, category, title, summary, sections, source in POSTS:
        body = f'<article><a href="../index.html">← 官方博客</a><p class="eyebrow">tebb 官方 · {category}</p><h1>{title}</h1><p class="lead">{summary}</p>'
        if slug in engineering.STEPS:
            rows = ''.join(f'<li><strong>{route}</strong><span>{action}</span><code>{ids}</code></li>' for route, action, ids in engineering.STEPS[slug])
            body += f'<figure class="diagram"><figcaption>消息与回执的传递顺序</figcaption><ol>{rows}</ol></figure>'
        if slug == "getting-started":
            body += f'<div class="actions"><a class="primary" href="{DOWNLOAD}">下载 v{VERSION} 便携包</a></div>'
        if slug == "release-0-5-0":
            body += '<img class="poster" src="../../assets/release-0-5-0.webp" alt="tebb v0.5.0 官方版本插画">'
        if slug == "release-0-4-1":
            body += '<img class="poster" src="../../assets/release.webp" alt="tebb v0.4.1 官方版本插画">'
        shots = ["notes-1.webp", "notes-2.webp", "notes-3.webp"] if slug == "release-0-5-0" else []
        parts = []
        for i, (heading, text) in enumerate(sections):
            parts.append(f'<h2>{heading}</h2><p>{text}</p>')
            if i < len(shots):
                parts.append(f'<figure class="article-shot"><img src="../../assets/{shots[i]}" alt="Windows v0.5.0 实机 · {heading}" loading="lazy"><figcaption>Windows v0.5.0 实机 · {heading}</figcaption></figure>')
        body += ''.join(parts)
        if slug in engineering.SOURCES:
            links = ''.join(f'<li><a href="{REPO}/blob/{engineering.REV}/{path}">{label} ↗</a></li>' for label, path in engineering.SOURCES[slug])
            body += f'<h2>对照源码</h2><ul>{links}</ul>'
        body += f'<hr><a href="{REPO}/{source}">查看项目原文 ↗</a></article>'
        write(f"blog/{slug}/index.html",page(title,summary,body,"../../","blog"))


if __name__ == "__main__":
    build()
