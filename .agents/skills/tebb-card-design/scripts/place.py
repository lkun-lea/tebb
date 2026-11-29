"""Offline place/experience comparison for a local preview."""
import base64
from pathlib import Path
from editorial import label

MEDIA_TYPES = {'illustration': '场景示意', 'photo': '实景照片'}


def scene_image(scene, media_root):
    if not scene:
        return '', ''
    kind = MEDIA_TYPES[scene['type']]
    root = media_root.resolve()
    path = (root / scene['file']).resolve()
    if not path.is_relative_to(root) or root != media_root:
        raise ValueError('Image outside the batch media directory')
    if not path.is_file():
        return '', ''
    raw = path.read_bytes()
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):
        mime = 'image/png'
    elif raw.startswith(b'\xff\xd8\xff'):
        mime = 'image/jpeg'
    else:
        raise ValueError('Place images must be local PNG or JPEG files')
    encoded = base64.b64encode(raw).decode('ascii')
    return f'<img src="data:{mime};base64,{encoded}" alt="{label(scene["alt"])}">', kind


def place_card(card, input_dir, menu):
    places = card['places']
    if len(places) < 2 or len({p['id'] for p in places}) != len(places):
        raise ValueError('Provide at least two distinct places')
    images = [scene_image(p.get('scene'), input_dir / 'media') for p in places]
    kinds = {kind for _, kind in images}
    tiles = []
    for place, (image, kind) in zip(places, images):
        scene = (image or '<p class="missing">暂无场景图</p>') + '<span>'+label(place['name'])+'</span>'
        if len(kinds) > 1 and kind:
            scene += '<small class="media-kind">'+kind+'</small>'
        facts = []
        for fact in place.get('facts', []):
            value = label(fact['value'])
            if fact.get('label'):
                value = '<b>'+value+'</b> '+label(fact['label'])
            facts.append('<span>'+value+'</span>')
        tiles.append(f'<div class="place" data-place-id="{label(place["id"])}"><div class="scene">'+scene+'</div><div class="copy">'
                     '<h2>'+label(place['experience'])+'</h2><div class="meta">'+''.join(facts)+'</div></div></div>')
    window = card.get('window')
    when = (f'<div class="time">{label(window["label"])} <b>{label(window["value"])}</b></div>' if window else '')
    check = card.get('check')
    note = (f'<div class="check"><strong>{label(check["label"])}</strong>{label(check["text"])}</div>' if check else '')
    caption = [label(card['data_label'])] if card.get('data_label') else []
    if len(kinds) == 1 and images[0][1]:
        caption.append(images[0][1])
    return ('<article><header><div class="category"><i aria-hidden="true">◎</i>'+label(card['category'])
            +'</div>'+menu+'</header><h1>'+label(card['title'])+'</h1>'+when+'<div class="places">'
            +''.join(tiles)+'</div>'+note+'<footer>'+' · '.join(caption)+'</footer></article>')
