import copy
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import nullcontext

from desk_companion.collaboration.agent_card_tools import specs
from desk_companion.collaboration.tebb_operations import execute
from desk_companion.planning import agent_cards as cards, learning


class AgentCardsTest(unittest.TestCase):
    def setUp(self):
        self.run = dict(id='r1', conversation='c1', input='从 Python 列表开始。资料 https://docs.python.org/3/tutorial/datastructures.html',
                        state='running', agent='tebb',kind='task',task='t1')
        self.state = dict(conversations=[dict(id='c1'),dict(id='c2')],messages=[],runs=[self.run])
        self.payload = dict(kind='comparison',title='课程比较',summary='先练习列表',
                            items=[dict(id='a',label='Python',detail='从列表开始',basis='Python 列表')])

    def save(self, **kwargs):
        return cards.save(self.state, self.run, kwargs or self.payload,'call')

    def test_identity_replay_lost_ack_and_revision(self):
        first=self.save()
        self.assertEqual(self.save(),first)
        self.assertEqual(cards.save(self.state,self.run,self.payload,'new-call'),first)
        follow={**self.run,'id':'r2'}
        self.assertEqual(cards.save(self.state,follow,self.payload,'retry'),first)
        with self.assertRaises(ValueError):cards.save(self.state,follow,{**self.payload,'summary':'变化'},'duplicate')
        change={**self.payload,'card_id':first['card_id'],'revision':1,'summary':'先练习 append'}
        self.assertEqual(cards.save(self.state,follow,change,'edit')['revision'],2)
        with self.assertRaises(ValueError):cards.save(self.state,follow,{**change,'summary':'过期'},'stale')
        self.assertTrue(cards.workspace(self.state)['cards'][0]['updated_at'].endswith('+00:00'))
        self.assertEqual(len(cards.workspace(self.state)['cards']),1)
        self.state['conversations'][0]['title'] = '学习讨论'
        shared = cards.shared_workspace(self.state, ['c1'])
        self.assertEqual([card['conversation_title'] for card in shared], ['学习讨论'])
        self.assertEqual(cards.shared_workspace(self.state,['c2']),[])
        self.assertEqual(cards.shared_workspace({**self.state,'conversations':[]},['c1']),[])
        with self.assertRaises(ValueError):cards.save(self.state,{**follow,'conversation':'c2'},change,'other')

    def test_contextual_revision_is_bound_to_observed_card_and_version(self):
        first = self.save()
        context = cards.routing_context(self.state, self.run)
        self.assertEqual([(c['id'], c['revision']) for c in context], [(first['card_id'], 1)])
        self.assertEqual(cards.routing_context(self.state, {**self.run, 'conversation': 'c2'}), [])
        target = dict(id=first['card_id'], revision=1)
        follow = {**self.run, 'id': 'r2', 'card_revision_target': target}
        change = {**self.payload, 'summary': '练习 append'}
        for extra in (dict(card_id='other'), dict(revision=2)):
            with self.assertRaises(ValueError):
                cards.save(self.state, follow, {**change, **extra}, 'wrong')
        receipt = cards.save(self.state, follow, change, 'right')
        self.assertEqual((receipt['card_id'], receipt['revision']), (first['card_id'], 2))
        self.assertEqual(cards.save(self.state, follow, change, 'right'), receipt)

    def test_no_claim_without_evidence_or_worker_identity(self):
        with self.assertRaises(ValueError):self.save(items=[dict(self.payload['items'][0],basis='完全没有的事实')],kind='comparison',title='x',summary='x')
        host=SimpleNamespace(collaboration=SimpleNamespace(lock=nullcontext(),path=None))
        with patch('desk_companion.collaboration.tebb_operations.transaction',return_value=nullcontext((self.state,None))):
            denied=execute(host,'r1','agent_card_save',dict(self.payload,_task_id='wrong',_call_id='untrusted'))
        self.assertFalse(denied['ok'])
        self.assertFalse(cards.workspace(self.state)['cards'])
        for bad in (dict(title='<script>alert(1)</script>'),dict(status='done')):
            with self.assertRaises(ValueError):self.save(**{**self.payload,**bad})

    def test_step_state_only_from_run_receipts(self):
        self.run['execution_steps']=[dict(calls=[])]
        self.save(**{**self.payload,'kind':'checklist','items':[dict(self.payload['items'][0],step_number=1)]})
        def status():return cards.workspace(self.state)['cards'][0]['items'][0]['status']
        self.assertEqual(status(),'pending')
        self.run['execution_steps'][0]['calls'].append(dict(state='failed'))
        self.assertEqual(status(),'failed')

    def test_learning_real_answer_and_revision_preserves_attempt(self):
        q=dict(id='first',prompt='哪个方法追加一个元素？',choices=['append','clear'],answer=0,hint='看追加操作',mastery='认识 append')
        node=dict(id='lists',title='列表',sources=[dict(id='python',title='Python',url=self.run['input'].split()[-1])],question=q,review=dict(q,id='review'))
        payload=dict(self.payload,kind='learning_route',definition=dict(title='列表',nodes=[node]))
        receipt=self.save(**payload)
        plan=learning.workspace(self.state)['plans'][0]
        self.assertEqual(receipt['plan_id'],plan['id'])
        self.assertEqual(cards.shared_workspace(self.state,['c1']),[])
        self.assertNotIn('answer',plan['nodes'][0]['question'])
        learning.apply(self.state,dict(type='answer',operation_id='answer',plan=plan['id'],node='lists',version=1,question='first',choice=0))
        self.assertTrue(next(learning.latest_evidence(self.state))[2]['passed'])
        new=copy.deepcopy(payload);new.update(card_id=receipt['card_id'],revision=1)
        new['definition']['nodes'].append(dict(node,id='second',title='第二关'))
        self.assertEqual(cards.save(self.state,self.run,new,'edit')['revision'],2)
        self.assertEqual(len(learning.workspace(self.state)['plans']),1)
        self.assertTrue(next(learning.latest_evidence(self.state))[2]['passed'])
        new['revision']=2;new['definition']['nodes'][0]['title']='改写已答题'
        with self.assertRaises(ValueError):cards.save(self.state,self.run,new,'unsafe')
        self.assertEqual(len(learning.workspace(self.state)['plans'][0]['attempts']),1)

    def test_web_basis_requires_a_real_body_and_preserves_the_source_link(self):
        from desk_companion.integrations.web.web_sources import source_catalog
        page=dict(kind='page',level='snippet',url='https://example.org/course',title='学习资料',text='仅有摘要')
        self.run['evidence']=[page]
        ref=source_catalog([page])[0]['id']
        payload={**self.payload,'items':[dict(self.payload['items'][0],basis=ref)]}
        with self.assertRaises(ValueError):self.save(**payload)
        page.update(level='body',text='实际读到的材料')
        self.save(**payload)
        item=cards.workspace(self.state)['cards'][0]['items'][0]
        self.assertEqual((item['basis'],item['source_url']),(ref,page['url']))

    def test_user_supplied_basis_is_not_a_world_state_or_a_new_card_on_retry(self):
        payload={**self.payload,'items':[dict(self.payload['items'][0],basis='user')]}
        first=self.save(**payload)
        repeat=cards.save(self.state,{**self.run,'id':'follow'},payload,'retry')
        self.assertEqual(repeat['card_id'],first['card_id'])
        item=cards.workspace(self.state)['cards'][0]['items'][0]
        self.assertEqual(item['basis'],'user')
        self.assertNotIn('status',item)

    def test_provider_textual_calls_cannot_become_a_final_card_receipt(self):
        from desk_companion.collaboration.collaboration_worker import is_tool_markup
        self.assertTrue(is_tool_markup(' <｜｜DSML｜｜ calls>\n<｜｜DSML｜｜ invoke name="agent_cards_list">'))
        self.assertFalse(is_tool_markup('已存入今日。'))
        self.assertFalse(is_tool_markup('示例：<｜｜DSML｜｜ calls>'))

    def test_request_to_keep_a_result_needs_execution_without_selecting_a_card_kind(self):
        from desk_companion.collaboration.execution_flow import explicit_retention
        self.assertTrue(explicit_retention('甲场八点，乙场九点。请留一份简短比较，之后我回来改。'))
        for message in ('不要留一份副本','怎么保存一份文件？','聊聊就好','留一份是什么意思？'):
            self.assertFalse(explicit_retention(message))

    def test_model_schema_excludes_authority_and_displays_basis(self):
        definitions=specs(dict(task_id='server-task'),lambda name,args:args)
        save=next(x for x in definitions if x['function']['name']=='agent_card_save')
        from jsonschema import Draft202012Validator
        validator=Draft202012Validator(save['function']['parameters'])
        schema_payload={**self.payload,'items':[dict(self.payload['items'][0],basis='user')]}
        validator.validate(schema_payload)
        self.assertTrue(list(validator.iter_errors(dict(self.payload,conversation='foreign'))))
        self.assertEqual(save['implementation'](dict(_task_id='spoof'))['_task_id'],'server-task')
