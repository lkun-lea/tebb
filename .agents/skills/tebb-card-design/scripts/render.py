"""Render a batch of tebb preview cards. HTML needs only the standard library."""
import argparse
import json
import re
from html import escape
from pathlib import Path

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


def sources(ids, library):
    tiles = []
    for key in dict.fromkeys(ids):
        source = library[key]
        tiles.append(f'<details class="source"><summary>▤　{text(source["title"])}'
                     f'<small>{text(source["kind"])}</small></summary><p>{text(source["evidence"])}</p></details>')
    return '<div class="sources">' + ''.join(tiles) + '</div>' if tiles else ''


def render(card, library):
    kind = card['kind']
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
        body.append('<div class="track">' + ''.join(
            f'<span class="{"current" if key == current else ""}">{text(row["label"])}</span>'
            for key, row in rows.items()) + '</div>')
        rows = {current: rows[current]}
    for row in rows.values():
        body.append(f'<section><b>{text(row["label"])}</b><p>{text(row["detail"])}</p>'
                    + sources(row['source_ids'], library) + '</section>')
    menu = '<details class="menu"><summary aria-label="卡片菜单">⋯</summary><div>'
    for icon, label in [('✎', '调整卡片'), ('−', '不感兴趣'), ('ⓘ', '信息有误'), ('⇄', '内容重复')]:
        menu += f'<button disabled><span aria-hidden="true">{icon}</span>　{label}' + ('<small>告诉 tebb 你希望怎么改</small>' if label == '调整卡片' else '') + '</button>'
    menu += '</div></details>'
    actions = ''.join(f'<button disabled>{text(label)}</button>' for label in card.get('actions', []))
    return (f'<article>{menu}<b class="tag">{text(card["category"])}</b><h1>{text(card["title"])}</h1>'
            f'<p>{text(card["summary"])}</p><div class="{kind}">{"".join(body)}</div>'
            f'<footer>{actions}</footer></article>')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--png', action='store_true')
    parser.add_argument('--channel', help='Installed Playwright channel, e.g. msedge')
    args = parser.parse_args()
    data = json.loads(args.input.read_text('utf-8-sig'))
    library = indexed(data['sources'])
    cards = indexed(data['cards'])
    if not cards:
        parser.error('Empty batch')
    css = (ASSETS / 'cards.css').read_text('utf-8-sig')
    pages = {}
    for key, card in cards.items():
        for row in card['items']:
            ids = row['source_ids']
            if not isinstance(ids, list) or any(i not in library for i in ids):
                raise ValueError(f'{key}: invalid source_ids')
        pages[key] = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
                      '<meta name="viewport" content="width=device-width,initial-scale=1">'
                      f'<title>{text(card["title"])}</title><style>{css}</style>{render(card, library)}</html>')
    args.output.mkdir(parents=True, exist_ok=True)
    for key, page in pages.items():
        (args.output / (key + '.html')).write_text(page, encoding='utf-8')
    if args.png:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel=args.channel)
            tab = browser.new_page(viewport={'width': 804, 'height': 920})
            for key in pages:
                tab.goto((args.output / (key + '.html')).resolve().as_uri())
                tab.locator('article').screenshot(path=args.output / (key + '.png'))
                tab.locator('.menu summary').click()
                tab.locator('article').screenshot(path=args.output / (key + '.menu.png'))
            browser.close()


if __name__ == '__main__':
    main()
