"""Account-local notebook tools for the user's desktop tebb chat."""
from hashlib import sha256
import json
from uuid import NAMESPACE_URL, uuid5

from desk_companion.knowledge import notebook


def available(state, run):
    # Paired chat requests carry a restricted learning scope. Their grants
    # cover a separate mobile notebook API, not the desktop owner's notebook.
    if (run.get('agent') != 'tebb' or run.get('parent') or 'learning_plan_ids' in run
            or run.get('kind') != 'task' or run.get('task_type') == 'workspace_question'):
        return False
    return any(chat['id'] == run['conversation'] and chat['kind'] == 'dm'
               for chat in state['conversations'])


def document(session_id, note):
    content = [note['question'], note['answer']]
    revision = sha256(json.dumps(content, ensure_ascii=False).encode()).hexdigest()
    return dict(session_id=session_id, note_id=note['id'], title=content[0],
                body=content[1], revision=revision)


def read(session_id, note_id):
    for session, note in notebook.saved_note_records():
        if (session, note['id']) == (session_id, note_id):
            return document(session, note)
    raise ValueError('本账号笔记中没有这个编号，请按标题查询')


def execute(tool, args, conversation):
    if tool == 'personal_note_find':
        term = args['query'].strip().casefold()
        if not term:
            raise ValueError('请提供笔记标题或关键词')
        hits = [dict(session_id=session, note_id=n['id'], title=n['question'])
                for session, n in notebook.saved_note_records() if term in n['question'].casefold()]
        return dict(ok=True, total=len(hits), items=hits[:30], truncated=len(hits)>30)
    session = args.get('session_id')
    ident = args.get('note_id')
    if tool == 'personal_note_read' and not (session or ident):
        title = args.get('title', '').strip()
        matches = [(s, n) for s, n in notebook.saved_note_records() if n['question'] == title]
        if len(matches) != 1:
            raise ValueError('未找到唯一的同名笔记，请用 personal_note_find 查询并确认目标')
        return dict(ok=True, **document(*matches[0]))
    editing = bool(session or ident or args.get('revision'))
    if tool == 'personal_note_read' or editing:
        old = read(session, ident)
        if tool == 'personal_note_read':
            return dict(ok=True, **old)
    title, body = args['title'].strip(), args['body'].strip()
    if not (0 < len(title) <= 240 and 0 < len(body) <= 12000):
        raise ValueError('请提供有效标题和正文')
    if editing:
        if not args.get('revision'):
            raise ValueError('修改前请先读取笔记版本')
        if (old['title'], old['body']) != (title, body) and args['revision'] != old['revision']:
            raise ValueError('笔记已变化，请重新读取再核对')
        previous = dict(title=old['title'], body=old['body'])
    else:
        ident = uuid5(NAMESPACE_URL, 'tebb-personal-note:'+conversation+':'+title).hex
        previous = None
    try:
        notebook.write_personal_note(ident, title, body, session or '', previous)
    except notebook.NotebookChangeError as exc:
        # The atomic write may already have landed even if the page refresh failed.
        if exc.details.get('change_state') != 'committed':
            raise ValueError(f'写入结果待核对，请读取 {session or "personal-notes"} / {ident}') from exc
    stored = read(session or 'personal-notes', ident)
    if (stored['title'], stored['body']) != (title, body):
        raise ValueError('保存后正文已变化，请重新读取核对')
    return dict(ok=True, readback_verified=True, **stored)
