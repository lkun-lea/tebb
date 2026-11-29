"""Original work-item observations explicitly referenced by the next desktop note request."""
import json
import re

from desk_companion.knowledge.personal_note_tools import available


def for_note(state, run, manager):
    if not available(state, run) or '笔记' not in run['input']:
        return []
    reference = r'(?:刚(?:刚|才)?|上一?轮|上一步|前一轮)(?:查(?:询)?(?:到|出|过)?|看到|读到|得到|的?(?:结果|事项|查询|标题|状态|清单))'
    if not re.search(reference, run['input']):
        return []
    # User-message order also accounts for intervening messages without a task.
    previous_id = None
    for message in state['messages']:
        if message['conversation'] != run['conversation'] or message['sender'] != 'user':
            continue
        if message.get('run') == run['id']:
            break
        previous_id = message.get('run')
    else:
        return []
    prior = next((r for r in state['runs'] if r['id'] == previous_id), None)
    if (not prior or prior['conversation'] != run['conversation'] or not available(state, prior)
            or prior['state'] != 'succeeded' or not prior.get('task')
            or (prior.get('workspace') or {}).get('project_id') != (run.get('workspace') or {}).get('project_id')):
        return []
    try:
        task = manager.get(prior['task'])
    except (KeyError, ValueError):
        return []
    if task['session'] != 'collab-' + prior['id']:
        return []
    receipts = []
    for event in task['events']:
        if event['kind'] != 'step_observation':
            continue
        observation = event['data']
        if observation.get('tool') != 'work_item_query':
            continue
        if event['ts'] > run['created']:
            continue
        try:
            result = json.loads(observation['result'])
            arguments = json.loads(observation['arguments'])
        except (KeyError, TypeError, ValueError):
            continue
        if (isinstance(result, dict) and result.get('ok') is True and isinstance(result.get('items'), list)
                and isinstance(arguments, dict) and observation.get('call_id')):
            receipts.append(dict(tool=observation['tool'], call_id=observation['call_id'],
                                 source_run=prior['id'], source_task=prior['task'], observed_at=event['ts'],
                                 arguments=arguments, result=result))
    return receipts
