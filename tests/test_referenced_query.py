import json
import unittest
from unittest.mock import Mock

from desk_companion.collaboration.referenced_query import for_note


class ReferencedQueryTests(unittest.TestCase):
    def setUp(self):
        run = dict(conversation='here', agent='tebb', kind='task', state='succeeded', workspace=dict(project_id='p'))
        self.prior = dict(run, id='before', task='original')
        self.current = dict(run, id='now', created=100, input='把刚才的结果存为笔记')
        self.state = dict(conversations=[dict(id='here', kind='dm')], runs=[self.prior, self.current],
                          messages=[dict(sender='user', conversation='here', run=r['id'])
                                    for r in [self.prior, self.current]])
        observation = dict(tool='work_item_query', call_id='call-1', arguments='{"query":"青禾"}',
                           result=json.dumps(dict(ok=True, items=[dict(title='青禾 427', state='todo')], truncated=False)))
        self.task = dict(session='collab-before', events=[dict(kind='step_observation', ts=10, data=observation)])
        self.manager = Mock()
        self.manager.get.return_value = self.task

    def test_preserves_original_observation_and_time(self):
        receipt, = for_note(self.state, self.current, self.manager)
        self.assertEqual((receipt['source_run'], receipt['source_task'], receipt['call_id'], receipt['observed_at']),
                         ('before', 'original', 'call-1', 10))
        self.assertEqual(receipt['result']['items'], [dict(title='青禾 427', state='todo')])
        self.assertEqual(receipt['arguments'], {'query':'青禾'})

    def test_new_task_and_intervening_turn_do_not_read_history(self):
        self.current['input'] = '查一下现在的事项并记笔记'
        self.assertEqual(for_note(self.state, self.current, self.manager), [])
        self.current['input'] = '把刚查到的标题记到笔记'
        self.state['messages'].insert(1, dict(sender='user', conversation='here', run='different'))
        self.assertEqual(for_note(self.state, self.current, self.manager), [])
        self.manager.get.assert_not_called()

    def test_other_conversation_project_and_mobile_scope_excluded(self):
        for key, value in [('conversation','other'), ('workspace',dict(project_id='q')), ('learning_plan_ids',[])]:
            with self.subTest(key=key):
                self.state['runs'][0] = {**self.prior, key:value}
                self.assertEqual(for_note(self.state, self.current, self.manager), [])
        self.manager.get.assert_not_called()

    def test_wrong_task_or_observation_after_followup_excluded(self):
        self.task['session'] = 'collab-unrelated'
        self.assertEqual(for_note(self.state, self.current, self.manager), [])
        self.task['session'] = 'collab-before'
        self.task['events'][0]['ts'] = 101
        self.assertEqual(for_note(self.state, self.current, self.manager), [])
