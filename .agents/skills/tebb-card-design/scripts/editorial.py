"""Composable blocks for editorial Today cards."""
from html import escape


def label(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected nonempty block label")
    return escape(value)


def badge(value):
    if isinstance(value, str):
        return '<span>'+label(value)+'</span>'
    marks = {'current': '●', 'pending': '!', 'positive': '✓', 'neutral': ''}
    role = value['role']
    if role not in marks:
        raise ValueError(f'Unknown badge role: {role}')
    mark = f'<i aria-hidden="true">{marks[role]}</i>' if marks[role] else ''
    return f'<span class="feedback-badge" data-tone="{role}">{mark}{label(value["label"])}</span>'


def blocks(items):
    result = []
    for block in items:
        kind = block['type']
        if kind in ('tags', 'dates'):
            caption = '<small>'+label(block['label'])+'</small>' if block.get('label') else ''
            body = caption + ''.join(badge(t) for t in block['values'])
        elif kind == 'feedback':
            body = ''.join('<div class="feedback-row"><div><b>'+label(item['title'])+
                           '</b><p>'+label(item['detail'])+'</p></div>'+badge(item['status'])+'</div>'
                           for item in block['values'])
        elif kind == 'metrics':
            body = ''.join('<div><small>'+label(r['label'])+'</small><strong>'+label(r['value'])+'</strong></div>'
                           for r in block['values'])
        elif kind == 'streak':
            body = ('<header><b>'+label(block['label'])+'</b><b>'+label(block['status'])+'</b></header><div class="segments">'
                    + ''.join('<i class="filled"></i>' if flag is True else '<i></i>' for flag in block['days'])
                    + '</div><div class="ends"><small>'+label(block['start'])+'</small><small>'+label(block['end'])+'</small></div>')
        elif kind == 'timeline':
            body = ''.join('<div><i class="'+('pending' if r.get('pending') else '')+'"></i><small>'+label(r['date'])
                           +'</small><b>'+label(r['title'])+'</b></div>' for r in block['values'])
        elif kind == 'contrast':
            body = ''.join('<div><small>'+label(r['label'])+'</small><b>'+label(r['title'])
                           +'</b><p>'+label(r['detail'])+'</p></div>' for r in block['values'])
        elif kind in ('paragraph', 'caption'):
            body = label(block['text'])
        else:
            raise ValueError(f'Unknown editorial block: {kind}')
        result.append(f'<div class="ed-{kind}">{body}</div>')
    return ''.join(result)


def editorial(card, menu):
    theme = card['kind']
    glyph = ('<circle cx="10" cy="10" r="8"/><path d="m13 7-2 5-5 2 2-5z"/>' if theme=='study-brief'
             else '<circle cx="5" cy="15" r="2.5"/><circle cx="15" cy="4" r="2.5"/><path d="M5 12V2m0 10q0-8 7-8"/>')
    if card.get('category_icon') == 'microphone':
        glyph = '<rect x="7" y="2" width="6" height="10" rx="3"/><path d="M4 9a6 6 0 0 0 12 0m-6 6v3"/>'
    if card.get('palette') == 'semantic':
        theme += ' semantic'
    category = '<svg aria-hidden="true" viewBox="0 0 20 20">'+glyph+'</svg>'+label(card['category'])
    actions = ''.join('<button type="button">'+label(action)+'</button>' for action in card.get('actions', []))
    return (f'<main class="editorial {theme}"><article>{menu}<div class="ed-category">{category}</div>'
            f'<h1>{label(card["title"])}</h1>{blocks(card["blocks"])}<footer>{actions}</footer>'
            '<output aria-live="polite"></output></article></main>')
