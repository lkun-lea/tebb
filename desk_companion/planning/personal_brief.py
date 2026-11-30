"""Material for an owner's scheduled brief. All reads are local to the active account."""
from datetime import datetime, timedelta
from itertools import zip_longest

from desk_companion.memory.memory_selection import select


def personal_rows(state, project, now, slot, focused, keywords, hidden):
    from desk_companion.collaboration.service import message_time

    instant = now if now.tzinfo else now.astimezone()
    day = instant.replace(hour=0, minute=0, second=0, microsecond=0)
    since = day - timedelta(days=1) if slot == 'morning' else day
    chats = {c['id']: c for c in state.get('conversations', [])
             if c['id'] == 'dm-tebb' or project and c.get('project_id') == project}
    history = []
    for msg in reversed(state.get('messages', [])):
        cid = msg['conversation']
        if cid not in chats or msg['sender'] != 'user' or not msg.get('text', '').strip():
            continue
        stamp = message_time(msg)
        if stamp is None or not since.timestamp() <= stamp <= instant.timestamp():
            continue
        when = datetime.fromtimestamp(stamp, instant.tzinfo)
        history.append(dict(kind='history', source=msg['id'], conversation=cid, run=msg.get('run', ''),
                            time=stamp, title=f"{when:%m-%d %H:%M} 在{chats[cid]['title']}提到：{msg['text'].strip()[:120]}"))
    history.sort(key=lambda r:r['time'], reverse=True)
    agenda = []
    for uid, event in state.get('local_calendar_events', {}).items():
        try:
            start, end = (datetime.fromisoformat(event[key]) for key in ('start', 'end'))
        except (KeyError, TypeError, ValueError):
            # Undated legacy entries cannot be attributed to this report day.
            continue
        if (start.tzinfo is None or end.tzinfo is None or end <= start or end <= day or start >= day + timedelta(days=1)
                or (event.get('remote_snapshot') or {}).get('status') == 'cancelled'):
            continue
        start, end = start.astimezone(instant.tzinfo), end.astimezone(instant.tzinfo)
        agenda.append(dict(kind='calendar', source=uid, conversation='', time=start.timestamp(),
                           title=f"本地日程 {start:%m-%d %H:%M}–{end:%m-%d %H:%M} · {event['summary']}"))
    agenda.sort(key=lambda r:r['time'])
    scope = dict(conversation='dm-tebb', partner='tebb', project=project)
    memories = [dict(kind='memory', source=r['id'], conversation='', version=r['version'], updated=r.get('updated', ''),
                     title='已记住 · '+r['text']) for r in select(scope, now=instant)['selected']]
    terms = keywords.casefold().split()
    def eligible(rows):
        return [r for r in rows if r['source'] not in hidden and
                (not terms or any(word in r['title'].casefold() for word in terms))]
    # Give each available source a place before taking more from a busy conversation.
    return [row for group in zip_longest(*map(eligible, (focused, agenda, history, memories)))
            for row in group if row][:8]


def summary(rows):
    first = {}
    for row in rows:
        first.setdefault(row.get('kind', 'project'), row['title'])
    return '。'.join(text.rstrip('。') for text in first.values())
