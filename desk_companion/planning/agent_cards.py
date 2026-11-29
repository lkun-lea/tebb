"""Account-local Today cards. Call save while holding the collaboration transaction."""
import copy
from datetime import datetime, timezone
import hashlib
import json
import re
import time
from uuid import NAMESPACE_URL, uuid5

from desk_companion.planning import learning
from desk_companion.integrations.web.web_sources import evidence_sources, source_catalog, urls


KINDS = ('learning_route', 'comparison', 'checklist')


def workspace(state, conversation=None):
    rows = (c for c in state.get('agent_cards', {}).values()
            if conversation is None or c['conversation'] == conversation)
    cards = copy.deepcopy(sorted(rows, key=lambda c: c['updated_at'], reverse=True))
    runs = {r['id']: r for r in state.get('runs', [])}
    titles = {chat['id']: chat.get('title') for chat in state.get('conversations', [])}
    for card in cards:
        card['conversation_title'] = titles.get(card['conversation']) or ''
        card['updated_at'] = datetime.fromtimestamp(card['updated_at'], timezone.utc).isoformat()
        for item in card['items']:
            if 'step_number' not in item:
                continue
            steps = runs.get(item.pop('step_run'), {}).get('execution_steps', [])
            n = item['step_number']
            calls = steps[n-1].get('calls', []) if n <= len(steps) else []
            item['status'] = calls[-1]['state'] if calls else 'pending'
    return {'cards': cards}


def routing_context(state, run):
    if run['agent'] != 'tebb' or run.get('parent'):
        return []
    visible = workspace(state, run['conversation'])
    return [dict(id=c['id'], revision=c['revision'], title=c['title'], kind=c['kind'],
                 items=[dict(id=i['id'],label=i['label'],detail=i['detail'][:160]) for i in c['items']])
            for c in visible['cards'] if c['kind'] != 'learning_route' or run.get('learning_plan_ids') is None or c.get('plan_id') in run['learning_plan_ids']][:4]


def shared_workspace(state, allowed):
    # Learning definitions and attempts have their own per-plan grant.
    live = {chat['id'] for chat in state.get('conversations', [])}
    return [card for chat in dict.fromkeys(allowed) if chat in live
            for card in workspace(state, chat)['cards'] if card['kind'] != 'learning_route']


def text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or re.search(r'</?[a-zA-Z][^>]*>', value):
        raise ValueError('卡片字段需要长度合适的纯文本')
    return value.strip()


def evidence(state, run):
    inputs = [m.get('text', '') for m in state['messages']
              if m.get('conversation') == run['conversation'] and m.get('sender') == 'user']
    inputs.append(run['input'])
    documents = [r for r in evidence_sources(run.get('source_evidence', []) + run.get('evidence', []))
                 if r.get('level') == 'body']
    references = {r['id']: r for r in source_catalog(documents)}
    snippets = [r['text'] for r in documents if isinstance(r.get('text'), str)]
    return inputs, snippets, references



def save(state, run, payload, call_id):
    conversation = run['conversation']
    kind = payload['kind']
    if 'definition' in payload and re.search(r'</?[a-zA-Z][^<>"]*>', json.dumps(payload['definition'], ensure_ascii=False)):
        raise ValueError('学习卡只接受结构化题目与纯文本')
    if set(payload) - {'kind','title','summary','items','definition','card_id','revision'}:
        raise ValueError('卡片参数含未定义字段')
    if kind != 'learning_route' and 'definition' in payload:
        raise ValueError('只有学习卡支持题目定义')
    if kind not in KINDS or not call_id:
        raise ValueError('卡种或调用编号无效')
    target = run.get('card_revision_target')
    if target:
        if payload.get('card_id', target['id']) != target['id']:
            raise ValueError('本轮只允许修订路由已确认的当前会话卡片')
        if payload.get('revision', target['revision']) != target['revision']:
            raise ValueError('修订所依据的卡片版本已变化')
        payload = {**payload, 'card_id': target['id'], 'revision': target['revision']}
    card_id = payload.get('card_id') or uuid5(NAMESPACE_URL, f"tebb/card/{run['id']}/{kind}").hex
    cards = state.setdefault('agent_cards', {})
    old = cards.get(card_id)
    if payload.get('card_id') and (not old or old['conversation'] != conversation or old['kind'] != kind):
        raise ValueError('当前会话没有这张卡，请先查询')
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    ledger = state.setdefault('agent_card_operations', {})
    operation = run['id'] + ':' + call_id
    if operation in ledger:
        previous = ledger[operation]
        if previous['digest'] != digest:
            raise ValueError('同一调用编号的内容已变化')
        return previous['receipt']
    title, summary = text(payload['title'], 100), text(payload['summary'], 450)
    inputs, snippets, references = evidence(state, run)
    rows = payload['items']
    if not isinstance(rows, list) or not 1 <= len(rows) <= 12:
        raise ValueError('卡片需要 1 至 12 项')
    items = []
    for row in rows:
        if set(row) - {'id','label','detail','basis','step_number'}:
            raise ValueError('条目只能包含指定的文本与步骤引用')
        item = {k: text(row[k], lim) for k, lim in [('id',64),('label',100),('detail',450)]}
        if any(i['id'] == item['id'] for i in items):
            raise ValueError('卡内条目标识重复')
        basis = text(row.get('basis','user'),240)
        item['basis'] = basis
        source_id = basis.split()[0].strip('[]')
        if basis == 'user':
            item['basis_label'] = '本轮用户提供的信息'
        elif source_id in references:
            source = references[source_id]
            item.update(basis=source_id, basis_label=source.get('title') or source_id, source_url=source['url'])
        elif not any(basis in s for s in inputs + snippets):
            raise ValueError(f"条目 {item['id']} 缺少来源。用户提供的条件填 user，已读正文填真实来源编号。")
        if kind == 'checklist' and 'step_number' in row:
            n = row['step_number']
            steps = run.get('execution_steps', [])
            if type(n) is not int or not 1 <= n <= len(steps):
                raise ValueError('步骤编号没有当前执行清单依据')
            item['step_number'] = n
            item['step_run'] = run['id']
        items.append(item)
    content = dict(kind=kind, title=title, summary=summary, items=items)
    definition = None
    if kind == 'learning_route':
        stored = (next(p for p in learning.migrate(state)['plans'] if p['id'] == old['plan_id'])
                  if old else None)
        if 'definition' in payload:
            definition = learning.normalize_definition(payload['definition'])
        elif stored:
            definition = dict(title=title, nodes=stored['nodes'])
        else:
            raise ValueError('新学习卡需要提供含资料、练习与复习题的 definition')
        previous_urls = {src['url'] for n in stored['nodes'] for src in n['sources']} if stored else set()
        known_urls = previous_urls | {url for s in inputs for url in urls(s)} | {r['url'] for r in references.values()}
        if any(src['url'] not in known_urls
               for node in definition['nodes'] for src in node['sources']):
            raise ValueError('学习资料链接须来自本会话用户输入或已读原文')
    fingerprint = hashlib.sha256(json.dumps([content, definition], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if not old and not payload.get('card_id'):
        matches = [c for c in cards.values() if c['conversation'] == conversation and c['kind'] == kind and c['title'] == title]
        if matches:
            if len(matches) != 1 or state.get('agent_card_contents', {}).get(matches[0]['id']) != fingerprint:
                raise ValueError('本会话已有同名卡，请查询 card_id 和 revision 后更新')
            old = matches[0]
            card_id = old['id']
    same = old and state.get('agent_card_contents', {}).get(card_id) == fingerprint
    if old and not same and payload.get('revision') != old['revision']:
        raise ValueError('该卡已存在或已变化，请先查询 revision 再更新')
    if not same:
        card = dict(content, id=card_id, conversation=conversation, run=run['id'],
                    revision=old['revision']+1 if old else 1, updated_at=time.time())
        if definition:
            if old:
                plan = stored
                if plan['title'] != definition['title'] or plan['nodes'] != definition['nodes']:
                    learning.apply(state, dict(type='revise_definition', conversation=conversation,
                                   operation_id='revise-'+card_id+'-'+str(old['revision']), plan=plan['id'],
                                   version=plan['version'], definition=definition))
            else:
                view = learning.apply(state, dict(type='create', conversation=conversation,
                                      operation_id='card-'+card_id, definition=definition))
                plan = view['plans'][-1]
            card['plan_id'] = plan['id']
        cards[card_id] = card
        state.setdefault('agent_card_contents', {})[card_id] = fingerprint
    current = cards[card_id]
    receipt = dict(ok=True, card_id=card_id, revision=current['revision'], kind=kind, title=current['title'],
                   summary=current['summary'], items=[dict(id=i['id'],label=i['label'],detail=i['detail'])
                                                     for i in current['items']])
    if 'plan_id' in current:
        receipt['plan_id'] = current['plan_id']
        plan = next(p for p in learning.migrate(state)['plans'] if p['id'] == current['plan_id'])
        receipt['nodes'] = [dict(id=n['id'],title=n['title'],question=n['question']['prompt'],
                                 review=n['review']['prompt']) for n in plan['nodes']]
    ledger[operation] = dict(digest=digest, receipt=receipt)
    return receipt
