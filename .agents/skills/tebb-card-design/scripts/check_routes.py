"""Check a rendered batch against its route manifest in Chromium."""
import argparse
import json
import re
from pathlib import Path
from playwright.sync_api import expect, sync_playwright
from render import source_fields, source_target

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('input', type=Path)
parser.add_argument('output', type=Path)
parser.add_argument('--channel')
parser.add_argument('--allow-host', action='append', default=[])
args = parser.parse_args()
data = json.loads(args.input.read_text('utf-8-sig'))
sources = {source['id']: source for source in data['sources']}
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel=args.channel)
    page = browser.new_page()
    for card in data['cards']:
        if card['kind'] != 'route':
            continue
        page.goto((args.output / (card['id'] + '.html')).resolve().as_uri())
        tabs = page.get_by_role('tab')
        panel = page.get_by_role('tabpanel')
        expect(page.locator('#tab-' + card['current'])).to_have_attribute('aria-selected', 'true')
        for i, item in enumerate(card['items']):
            if i:
                tabs.nth(i-1).focus()
                page.keyboard.press('ArrowRight')
            else:
                tabs.first.click()
            expect(panel).to_contain_text(item['detail'])
            page.reload()
            expect(tabs.nth(i)).to_have_attribute('aria-selected', 'true')
            expect(panel.locator('.source')).to_have_count(len(set(item['source_ids'])))
            if not item['source_ids']:
                expect(panel).to_contain_text('此阶段暂无资料')
            for key in set(item['source_ids']):
                source = panel.locator(f'[data-source-id="{key}"]')
                target = source_target(sources[key], args.input.resolve().parent, args.output.resolve(), set(args.allow_host))
                _, description, _ = source_fields(sources[key])
                if description:
                    expect(source).to_contain_text(description)
                if target:
                    expect(source).to_have_attribute('href', target)
                    source.focus()
                    expect(source).to_be_focused()
                else:
                    expect(source).not_to_have_attribute('href', re.compile('.+'))
        count = len(card['items'])
        tabs.nth(min(1, count-1)).click()
        for key, index in [('End', count-1), ('Home', 0), ('ArrowRight', 1 % count), ('ArrowLeft', 0)]:
            page.keyboard.press(key)
            expect(tabs.nth(index)).to_be_focused()
            expect(tabs.nth(index)).to_have_attribute('aria-selected', 'true')
            expect(panel).to_contain_text(card['items'][index]['detail'])
        print('PASS', card['id'])
    browser.close()
