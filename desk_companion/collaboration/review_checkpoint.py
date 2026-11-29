"""Conversation-scoped recovery after an independent review could not finish."""
import hashlib
import json
import os
from pathlib import Path
import re

from desk_companion.collaboration.feedback import operation_fact


def wants_resume(text):
    verb = r'(?:执行|处理|核对|核验|审阅|完成|做)'
    target = (r'(?:(?:上次|上轮|原来|刚才|之前|原)(?:的)?)?'
              r'(?:任务|清单|计划|未完成的部分|剩下的(?:步骤|部分)|剩余步骤)?')
    return bool(re.fullmatch(r'(?:请|麻烦)?(?:帮我)?(?:继续|接着|接续|恢复)'
                             + rf'(?:{verb}?{target}|{target}{verb}?)[吧。！!\s]*', text.strip()))


def wants_remaining_work(text):
    return wants_resume(text) and any(word in text for word in ('完成','执行','处理','做'))


def calendar_scope(path):
    canonical = os.path.normcase(str(Path(path).resolve()))
    return hashlib.sha256(canonical.encode('utf8')).hexdigest()


def missing_write_steps(steps):
    return [s['action'] for s in steps if s.get('effect') in {'write','send','schedule'}
            and not any(c.get('read_only') is False or c.get('receipt') for c in s.get('calls', []))]


def remaining_calendar(run):
    """Only a pre-dispatch deferral from the same root, revision and schedule step is executable."""
    if run.get('parent') or run.get('agent') != 'tebb' or run.get('learning_plan_ids') is not None:
        return []
    from desk_companion.collaboration.feedback import pending_operations
    if any(op['write_attempted'] for op in pending_operations(recovery_receipts(run))):
        return []
    eligible = []
    for number, step in enumerate(run.get('execution_steps', []), 1):
        writes = [c for c in step.get('calls', []) if c.get('read_only') is not True]
        if missing_write_steps(run['execution_steps'][:number-1]):
            break
        if step.get('effect') != 'schedule' or len(writes) != 1:
            continue
        call = writes[0]
        ticket = call.get('deferred_calendar', {})
        op = call.get('receipt', {}).get('result', {}).get('operation', {})
        proposal = ticket.get('proposal', {})
        if (op.get('state') == 'not_started' and op.get('id') and op['id'] == proposal.get('save_request_id')
                and call.get('tool') == 'calendar_create' and call.get('state') == 'not_started'
                and ticket.get('scope') and ticket.get('revision') == len(run.get('updates', []))
                and ticket.get('proposal', {}).get('source') == dict(task_id=call['task'],run_id=run['id'])):
            eligible.append(dict(step=number,call_id=call['call_id'],task=call['task'],scope=ticket['scope'],proposal=ticket['proposal']))
    return eligible


def compact_receipt(receipt):
    """Keep operation identity and outcome, without copying documents or tool arguments."""
    result = receipt.get('result')
    result = result if isinstance(result, dict) else {}
    compact = {k: result[k] for k in ('ok','state','change_state','request_id')
               if isinstance(result.get(k), (bool, str))}
    for field, keys in [('operation', ('id','state')), ('receipt', ('request_id',)),
                        ('error_details', ('outcome_unknown',))]:
        if isinstance(result.get(field), dict):
            compact[field] = {k: result[field][k] for k in keys
                              if isinstance(result[field].get(k), (bool, str))}
    labels = {'events':'日程', 'rules':'规则', 'items':'记录', 'rows':'记录'}
    counts = receipt.get('counts', {}) or {label: len(result[key]) for key, label in labels.items()
                                         if isinstance(result.get(key), list)}
    return dict(counts=counts, tool=receipt['tool'], call_id=receipt['call_id'], read_only=receipt['read_only'],
                status='failed' if compact.get('ok') is False else 'returned', result=compact)


def recovery_receipts(run):
    receipts = list(run.get('review_checkpoint', {}).get('receipts', []))
    known = {r['call_id'] for r in receipts}
    for step in run.get('execution_steps', []):
        for call in step.get('calls', []):
            if call['call_id'] in known or call.get('read_only',step.get('effect') == 'read'):
                continue
            # A persisted intent/return marker alone cannot confirm an external effect.
            receipts.append(call.get('receipt') or dict(tool=call['tool'],call_id=call['call_id'],
                            read_only=False,status='failed',result=dict(operation=dict(state='unknown'))))
            known.add(call['call_id'])
    return receipts


def restore_receipts(saved, observations):
    """Give the reviewer the same read results the resumed worker actually sees."""
    rows = {r['call_id']: dict(r) for r in saved}
    for obs in observations:
        try:
            arguments = json.loads(obs['arguments'])
            result = json.loads(obs['result'])
        except (ValueError, TypeError):
            continue
        saved_row = rows.get(obs['call_id'])
        if saved_row and (saved_row['tool'] != obs['tool'] or not saved_row['read_only']):
            continue
        rows[obs['call_id']] = dict(tool=obs['tool'], call_id=obs['call_id'], read_only=True,
                                    arguments=arguments, result=result)
    return list(rows.values())


def unavailable(run):
    return any(check.get('id') == 'review_unavailable'
               for check in run.get('feedback_check', {}).get('checks', []))


def operation_references(receipts):
    return [dict(tool=r['tool'], operation_id=fact['id'], unknown=fact['unclear'])
            for r in receipts if not r['read_only'] and (fact := operation_fact(r))['id']]


def summary(run):
    receipts = recovery_receipts(run)
    outstanding = [c.get('message','') for c in run.get('feedback_check', {}).get('checks', [])
                   if c.get('required', True) and c.get('status') != 'pass' and c.get('id') != 'review_unavailable']
    lines = ['本轮交付仍待核验。' if outstanding else '独立审阅尚未完成，以下是原任务已记录的进度。']
    matched = set()
    def describe(call, receipt):
        labels = {'calendar_query':'日历查询','read_local_calendar':'本地日历查询','automation_list':'自动化清单',
                  'calendar_create':'创建日程','calendar_change':'修改日程','work_item_query':'事项查询'}
        label = labels.get(call['tool'],call['tool'])
        if receipt:
            fact = operation_fact(receipt)
            result = receipt['result']
            if result.get('operation', {}).get('state') == 'not_started':
                return label + '：未执行'
            if fact['unclear']:
                return label + '：操作结果未知，须查原回执；查不到时，请确认原操作的对象、时间及是否已生效。'
            if receipt['status'] == 'failed' or result.get('ok') is False:
                return label + '：调用失败'
            if receipt['read_only']:
                counts = receipt.get('counts', {})
                detail = '，' + '、'.join(f'{n} 条{key}' for key, n in counts.items()) if counts else ''
                return label + '：已完成查询' + detail
            if fact['resolved']:
                return label + '：原操作回执 ' + str(result.get('operation', {}).get('state') or result.get('change_state') or '已返回')
        return label + '：' + {'returned':'工具已返回，业务结果待核验','running':'已发起，结果待核验',
                               'failed':'调用失败'}.get(call.get('state'), '结果待核验')
    by_id = {r['call_id']: r for r in receipts}
    for index, step in enumerate(run.get('execution_steps', []), 1):
        details = []
        for call in step.get('calls', []):
            matched.add(call['call_id'])
            details.append(describe(call, by_id.get(call['call_id'])))
        if not details and step.get('effect') in {'schedule','write','send'}:
            details.append('缺少执行回执，请先核对原操作编号；无法查明时需确认具体对象和当前状态。')
        lines.append(f"{index}. {step['action']} — " + ('；'.join(details) if details else '未记录执行回执'))
    for receipt in receipts:
        if receipt['call_id'] not in matched:
            lines.append('• ' + describe(receipt, receipt))
    if remaining_calendar(run):
        lines.append('已有明确未开始的本地日程步骤。回复“继续完成剩下的步骤”可按原时段执行。')
    lines.extend('待核验：' + message for message in outstanding if message)
    lines.append('整项交付待核验。回复“继续”可从原回执接续核对。' if not run.get('parent')
                 else '此项交付仍待核验。')
    return '\n'.join(lines)
