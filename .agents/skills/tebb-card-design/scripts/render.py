"""Render a batch of tebb preview cards. HTML needs only the standard library."""
import argparse
import json
import os
from urllib.parse import quote, urlsplit
import re
from html import escape
from pathlib import Path

ARCHIVE_TYPES = {'.md', '.txt', '.pdf', '.png', '.jpg', '.jpeg'}
ASSETS = Path(__file__).resolve().parents[1] / 'assets'


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Expected nonempty text')
    return escape(value)


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9_-]*', value):
        raise ValueError(f'Invalid ID: {value!r}')
    return value


def indexed(rows):
    result = {}
    for row in rows:
        key = identifier(row['id'])
        if key in result:
            raise ValueError(f'Duplicate ID: {key}')
        result[key] = row
    return result


def source_fields(source):
    """Only a legacy leading archive locator followed by § is routing metadata."""
    evidence = source.get('evidence', '').strip()
    locator, marker, excerpt = evidence.partition(' § ')
    href = source.get('href')
    if (marker and locator.startswith('archive/') and Path(locator).suffix.lower() in ARCHIVE_TYPES
            and (href is None or href == locator)):
        href = locator
        evidence = excerpt.strip()
    description = source.get('description') or evidence
    context = evidence if evidence and description != evidence else ''
    return href, description, context


def source_target(source, input_dir, output_dir, hosts):
    target, _, _ = source_fields(source)
    if target is None:
        return None
    if not isinstance(target, str) or not target or any(ord(c) < 32 for c in target) or '\\' in target:
        raise ValueError('Invalid source target')
    url = urlsplit(target)
    if url.scheme in ('http', 'https') and url.hostname in hosts and not url.username and not url.password:
        return target
    if url.scheme or url.netloc or url.query or url.fragment or not target.startswith('archive/'):
        raise ValueError(f'Unauthorized source: {source["id"]}')
    file = (input_dir / target).resolve(strict=True)
    archive = input_dir / 'archive'
    if (not file.is_relative_to(archive) or not file.is_file()
            or file.suffix.lower() not in ARCHIVE_TYPES):
        raise ValueError(f'Invalid archive file: {source["id"]}')
    try:
        return quote(Path(os.path.relpath(file, output_dir)).as_posix())
    except ValueError:  # Windows volumes can differ.
        return file.as_uri()


def sources(ids, library):
    tiles = []
    for key in dict.fromkeys(ids):
        source = library[key]
        href = source.get('_target')
        _, description, context = source_fields(source)
        kind = source['kind']
        if '视频' in kind:
            icon = '<path d="m8 5 10 7-10 7z"/>'
        elif '记录' in kind:
            icon = '<circle cx="12" cy="12" r="8"/><path d="M12 7v5l3 2"/>'
        else:
            icon = '<path d="M6 3h8l4 4v14H6z M14 3v5h4 M9 12h6 M9 16h6"/>'
        glyph = f'<svg aria-hidden="true" viewBox="0 0 24 24">{icon}</svg>'
        content = (f'<span class="source-icon">{glyph}</span><span class="source-copy">'
                   f'<small>{text(kind)}</small><strong>{text(source["title"])}</strong>')
        if description:
            content += f'<span class="source-description">{text(description)}</span>'
        if context:
            content += f'<span class="source-context">{text(context)}</span>'
        content += '</span>'
        attrs = f'class="source" data-source-id="{key}"'
        if href:
            tiles.append(f'<a {attrs} href="{text(href)}" target="_blank" rel="noopener noreferrer">'
                         + content + '<span class="source-arrow" aria-hidden="true">↗</span></a>')
        else:
            tiles.append(f'<div {attrs}>' + content + '</div>')
    return '<div class="sources">' + ''.join(tiles) + '</div>' if tiles else ''


def feedback_menu():
    menu = '<details class="menu"><summary aria-label="卡片菜单">⋯</summary><div>'
    for icon, label in [('✎', '调整卡片'), ('−', '不感兴趣'), ('ⓘ', '信息有误'), ('⇄', '内容重复')]:
        menu += f'<button disabled><span aria-hidden="true">{icon}</span>　{label}' + ('<small>告诉 tebb 你希望怎么改</small>' if label == '调整卡片' else '') + '</button>'
    menu += '</div></details>'
    return menu


def semantic_status(card):
    return card['kind'] == 'status' and (card.get('palette') == 'semantic' or
                                         any('status' in row for row in card['items']))


def render(card, library):
    kind = card['kind']
    if kind in ('study-brief', 'version-brief'):
        from editorial import editorial
        return editorial(card, feedback_menu())
    if kind not in ('route', 'events', 'compare', 'status'):
        raise ValueError(f'Unknown layout: {kind}')
    rows = indexed(card['items'])
    if not rows:
        raise ValueError('A card needs at least one item')
    body = []
    if kind == 'route':
        current = card['current']
        if current not in rows:
            raise ValueError('Unknown current stage')
        tabs = []
        for key, row in rows.items():
            active = key == current
            tabs.append(f'<button role="tab" id="tab-{key}" aria-controls="stage-{key}" '
                        f'aria-selected="{str(active).lower()}" tabindex="{0 if active else -1}" '
                        f'class="{"current" if active else ""}">{text(row["label"])}</button>')
        body.append('<div class="track" role="tablist" aria-label="路线阶段">' + ''.join(tabs) + '</div>')
    for key, row in rows.items():
        panel = ''
        tiles = sources(row['source_ids'], library)
        if kind == 'route':
            panel = f' role="tabpanel" aria-labelledby="tab-{key}" id="stage-{key}" tabindex="0"'
            panel += '' if key == current else ' hidden'
            tiles = tiles or '<p class="empty">此阶段暂无资料。</p>'
        if kind == 'status' and 'status' in row:
            from editorial import badge
            body.append('<section class="status-entry"><div><b>'+text(row['label'])+'</b><p>'
                        +text(row['detail'])+'</p></div>'+badge(row['status'])+tiles+'</section>')
            continue
        body.append(f'<section{panel}><b>{text(row["label"])}</b><p>{text(row["detail"])}</p>'
                    + tiles + '</section>')
    menu = feedback_menu()
    actions = ''.join(f'<button disabled>{text(label)}</button>' for label in card.get('actions', []))
    article = '<article class="semantic">' if semantic_status(card) else '<article>'
    return (f'{article}{menu}<b class="tag">{text(card["category"])}</b><h1>{text(card["title"])}</h1>'
            f'<p>{text(card["summary"])}</p><div class="{kind}">{"".join(body)}</div>'
            f'<footer>{actions}</footer></article>')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--png', action='store_true')
    parser.add_argument('--channel', help='Installed Playwright channel, e.g. msedge')
    parser.add_argument('--allow-host', action='append', default=[], help='Authorized HTTP(S) source hostname')
    args = parser.parse_args()
    data = json.loads(args.input.read_text('utf-8-sig'))
    library = indexed(data['sources'])
    for source in library.values():
        source['_target'] = source_target(source, args.input.resolve().parent, args.output.resolve(),
                                          {host.lower() for host in args.allow_host})
    script = (ASSETS / 'route.js').read_text('utf-8')
    cards = indexed(data['cards'])
    if not cards:
        parser.error('Empty batch')
    css = (ASSETS / 'cards.css').read_text('utf-8-sig')
    css += (ASSETS / 'editorial.css').read_text('utf-8-sig')
    pages = {}
    for key, card in cards.items():
        for row in card.get('items', []):
            ids = row['source_ids']
            if not isinstance(ids, list) or any(i not in library for i in ids):
                raise ValueError(f'{key}: invalid source_ids')
        if card['kind'] == 'place-compare':
            from place import place_card
            content = place_card(card, args.input.resolve().parent, feedback_menu())
            sheet = (ASSETS / 'place.css').read_text('utf-8')
        else:
            content = render(card, library)
            sheet = css
            if card.get('palette') == 'semantic' or semantic_status(card):
                sheet += (ASSETS / 'semantic.css').read_text('utf-8')
        pages[key] = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                      '<meta name="viewport" content="width=device-width,initial-scale=1">'
                      f'<title>{text(card["title"])}</title><style>{sheet}</style>{content}<script>{script}</script></html>')
    args.output.mkdir(parents=True, exist_ok=True)
    for key, page in pages.items():
        (args.output / (key + '.html')).write_text(page, encoding='utf-8')
    if args.png:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel=args.channel)
            tab = browser.new_page(viewport={'width': 804, 'height': 920})
            for key in pages:
                size = {'place-compare':(1048,760),'study-brief':(1064,693),'version-brief':(1059,574)}.get(cards[key]['kind'],(804,920))
                tab.set_viewport_size(dict(zip(('width','height'),size)))
                tab.goto((args.output / (key + '.html')).resolve().as_uri())
                surface = tab.locator('.editorial' if cards[key]['kind'] in ('study-brief','version-brief') else 'article')
                surface.screenshot(path=args.output / (key + '.png'))
                tab.locator('.menu summary').click()
                surface.screenshot(path=args.output / (key + '.menu.png'))
                tab.locator('.menu summary').click()
                for stage in tab.get_by_role('tab').all():
                    stage.click()
                    panel = stage.get_attribute('aria-controls')
                    tab.locator('article').screenshot(path=args.output / (key + '.' + panel + '.png'))
            browser.close()


if __name__ == '__main__':
    main()
