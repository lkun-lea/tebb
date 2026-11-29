"""Account-space-owned study plans and evidence. Call apply inside a workspace transaction."""
import copy
from datetime import datetime
import hashlib
import json
from .ai_infra import AI_INFRA
import re
from urllib.parse import urlsplit
from uuid import uuid4


def _text(value, limit=600):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("学习内容为空或过长")
    return value.strip()


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[\w.-]{1,128}', value):
        raise ValueError("无效的学习标识")
    return value


def _question(raw):
    choices = raw['choices']
    answer = raw['answer']
    if (not isinstance(choices, list) or not 2 <= len(choices) <= 10 or
            type(answer) is not int or not 0 <= answer < len(choices)):
        raise ValueError("题目需要有效选项与答案")
    labels = [_text(c) for c in choices]
    if len(labels) != len(set(labels)):
        raise ValueError('答案选项文字不能重复')
    result = dict(id=_id(raw['id']), prompt=_text(raw['prompt']), choices=labels,
                  answer=answer, hint=_text(raw['hint']), mastery=_text(raw['mastery']))
    if 'branches' in raw:
        b = raw['branches']
        if not isinstance(b, list) or len(b) != 2 or not all(type(x) is int and 0 < x < 86400 for x in b):
            raise ValueError("无效的分支耗时")
        result['branches'] = b
    return result


def normalize_definition(raw):
    nodes = []
    bindings = {}
    if not isinstance(raw.get('nodes'), list) or not 1 <= len(raw['nodes']) <= 40:
        raise ValueError("学习计划需要 1 至 40 个节点")
    for item in raw['nodes']:
        sources = []
        if not isinstance(item['sources'], list) or not 1 <= len(item['sources']) <= 20:
            raise ValueError("每个节点需要固定资料")
        for src in item['sources']:
            url = _text(src['url'], 2048)
            parsed = urlsplit(url)
            if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("资料须为 HTTPS 原文链接")
            source = dict(id=_id(src['id']), title=_text(src['title']), url=url)
            if bindings.setdefault(source['id'], source) != source or source in sources:
                raise ValueError("资料标识重复或绑定不一致")
            sources.append(source)
        node = dict(id=_id(item['id']), title=_text(item['title']), sources=sources,
                    question=_question(item['question']), review=_question(item['review']))
        if node['question']['id'] == node['review']['id'] or any(n['id'] == node['id'] for n in nodes):
            raise ValueError("节点或题目标识重复")
        nodes.append(node)
    return dict(title=_text(raw['title']), nodes=nodes)


def _conversation(state, conversation):
    if not any(c['id'] == conversation for c in state['conversations']):
        raise ValueError("会话不存在")


def _catalog(state):
    raw = state.get('learning', {})
    if raw.get('schema') == 2:
        return raw
    catalog = dict(schema=2, plans=[], operations={}, legacy_operations={})
    for chat, bucket in raw.items():
        for plan in bucket['plans']:
            catalog['plans'].append(dict(plan, conversation=plan.get('conversation') or chat))
        catalog['legacy_operations'][chat] = dict(operations=bucket['operations'], plans=[p['id'] for p in bucket['plans']])
    return catalog


def migrate(state):
    state['learning'] = _catalog(state)
    return state['learning']


def latest_evidence(state):
    """Yield the last recorded answer for each plan/node, without copying the question bank."""
    for plan in _catalog(state)['plans']:
        latest = {attempt['node']: attempt for attempt in plan['attempts']}
        for node in plan['nodes']:
            attempt = latest.get(node['id'])
            if attempt is not None:
                yield plan, node, attempt


def workspace(state, conversation=None):
    titles = {c['id']: c.get('title') or c.get('name') for c in state.get('conversations', [])}
    return _public(_catalog(state)['plans'], titles)


def mobile_workspace(state, allowed_plan_ids):
    allowed = set(allowed_plan_ids)
    return _public(p for p in _catalog(state)['plans'] if p['id'] in allowed)


def _public(rows, titles=None):
    plans = copy.deepcopy(list(rows))
    for plan in plans:
        if titles is None:
            plan.pop('conversation', None)
        elif title := titles.get(plan.get('conversation')):
            plan['source_title'] = title
        for node in plan['nodes']:
            for q in (node['question'], node['review']):
                for field in ('answer','hint','mastery'):
                    q.pop(field)
    return dict(day=datetime.now().astimezone().date().isoformat(), plans=plans)


def _find(rows, key):
    for row in rows:
        if row['id'] == key:
            return row
    raise ValueError("学习记录已变化，请刷新")


def apply(state, payload):
    return _apply(state, payload, None)


def mobile_apply(state, payload, allowed_plan_ids):
    allowed = set(allowed_plan_ids)
    if payload.get('type') not in ('answer','defer') or payload.get('plan') not in allowed:
        raise ValueError("该设备未获此学习操作授权")
    return _apply(state, payload, allowed)


def _apply(state, payload, allowed):
    conversation = payload.get('conversation') or ''
    bucket = migrate(state)
    operation = _id(payload['operation_id'])
    digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    prior = bucket['legacy_operations'].get(conversation, {})
    legacy = prior.get('operations', {}) if payload.get('type') == 'create' or payload.get('plan') in prior.get('plans', []) else {}
    ledger = bucket['operations'].setdefault(payload.get('plan') or 'create', {})
    prev = legacy.get(operation) if operation in legacy else ledger.get(operation)
    if prev is not None:
        if prev != digest:
            raise ValueError("操作编号已被其他请求使用")
        return workspace(state) if allowed is None else mobile_workspace(state, allowed)
    action = payload['type']
    if action == 'create':
        if conversation:
            _conversation(state, conversation)
        raw = (AI_INFRA
               if payload.get('template') == 'ai-infra' else payload['definition'])
        plan = normalize_definition(raw)
        plan.update(id=uuid4().hex, conversation=conversation, version=1, attempts=[], deferred={})
        bucket['plans'].append(plan)
    else:
        plan = _find(bucket['plans'], payload['plan'])
        if type(payload.get('version')) is not int or payload['version'] != plan['version']:
            raise ValueError("学习计划已更新，请刷新")
        day = datetime.now().astimezone().date().isoformat()
        if action in ('answer','defer'):
            node = _find(plan['nodes'], payload['node'])
            if action == 'defer':
                plan['deferred'][node['id']] = day
            else:
                q = _find([node['question'],node['review']], payload['question'])
                attempts = [a for a in plan['attempts'] if a['node']==node['id'] and a['passed']]
                if q is node['review'] and not any(a['question']==node['question']['id'] for a in attempts):
                    raise ValueError("先完成本关，再复习")
                if any(a['question']==q['id'] and (q is node['question'] or a['date']==day) for a in attempts):
                    raise ValueError("这道题已经通过")
                choice = payload['choice']
                if type(choice) is not int or not 0 <= choice < len(q['choices']):
                    raise ValueError("请选择有效答案")
                passed = choice == q['answer']
                plan['attempts'].append(dict(id=operation, node=node['id'], question=q['id'], date=day,
                    choice=choice, passed=passed, feedback=q['mastery'] if passed else q['hint'],
                    source_ids=[s['id'] for s in node['sources']]))
                plan['deferred'].pop(node['id'], None)
        elif action == 'revise_definition':
            definition = normalize_definition(payload['definition'])
            used = {a['node'] for a in plan['attempts']} | set(plan['deferred'])
            if any(n not in definition['nodes'] for n in plan['nodes'] if n['id'] in used):
                raise ValueError('请保留已作答或已延期节点的题目与资料')
            plan.update(definition)
        elif action in ('correct','remove'):
            attempt = _find(plan['attempts'], payload['attempt'])
            if action == 'remove':
                plan['attempts'].remove(attempt)
            else:
                attempt['correction'] = _text(payload['correction'])
                if 'passed' in payload:
                    if type(payload['passed']) is not bool:
                        raise ValueError("无效的掌握状态")
                    attempt.setdefault('original_passed', attempt['passed'])
                    attempt['passed'] = payload['passed']
        else:
            raise ValueError("未知学习操作")
        plan['version'] += 1
    ledger[operation] = digest
    return workspace(state) if allowed is None else mobile_workspace(state, allowed)
