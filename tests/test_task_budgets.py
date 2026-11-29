import concurrent.futures
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from desk_companion.tasks.task_budgets import Ledger, BudgetExceeded


class RootBudgets(unittest.TestCase):
    def test_historical_root_does_not_gain_an_invented_time_reserve(self):
        from desk_companion.tasks.task_budgets import Scope
        with self.ledger.change(self.root)as root:
            root['version']=1;root['finish_reserve'].pop('time_ms');root['spent_ms']=181000
        with patch('desk_companion.tasks.task_budgets.Ledger',return_value=self.ledger):child=Scope('child')
        self.assertFalse(child.time_for_finish('collect'))
        view=self.ledger.view(self.root)
        self.assertEqual(view['policy_version'],1)
        self.assertEqual(view['finish_reserve']['time_ms'],0)

    def test_symbol_search_and_read_share_progress_and_repeated_navigation_stops(self):
        from desk_companion.tasks.task_budgets import installed, record_progress
        args=dict(path='mod.py')
        body=dict(ok=True,text='def foo(): pass',revision='a'*64)
        with patch('desk_companion.tasks.task_budgets.Ledger',return_value=self.ledger), installed('child'):
            ident,_=self.ledger.reserve_call('child',10)
            self.ledger.settle('child',ident,dict(prompt_tokens=10,completion_tokens=1))
            self.assertTrue(record_progress('workspace_search',args,body))
            self.assertEqual(self.ledger.read(self.root)['no_progress'],0)
            for tool,result in [('workspace_read_symbol',body),('workspace_search',body),('workspace_search',dict(ok=True,matches=[]))]:
                ident,_=self.ledger.reserve_call('child',10)
                self.ledger.settle('child',ident,dict(prompt_tokens=10,completion_tokens=1))
                self.assertFalse(record_progress(tool,args,result))
            with self.assertRaises(BudgetExceeded):self.ledger.reserve_call('child',10)
            self.assertEqual(self.ledger.read(self.root)['stop_reason']['code'],'budget_no_progress')

    def test_query_and_verified_note_use_existing_work_budget(self):
        from desk_companion.tasks.task_budgets import installed, record_progress
        with patch('desk_companion.tasks.task_budgets.Ledger', return_value=self.ledger), installed('parent') as scope:
            def model_turn():
                ident, _ = self.ledger.reserve_call('parent', 10)
                self.ledger.settle('parent', ident, dict(prompt_tokens=10, completion_tokens=1))

            model_turn()
            model_turn()
            snapshot = dict(ok=True, items=[], truncated=False)
            self.assertTrue(record_progress('work_item_query', {}, snapshot))
            model_turn()
            scope.tool(read_only=False, kind='personal_note_write')
            doc = dict(ok=True, session_id='s', note_id='n', revision='a'*64)
            self.assertFalse(record_progress('personal_note_write', {}, doc))
            self.assertTrue(record_progress('personal_note_write', {}, dict(doc, readback_verified=True)))
            self.assertFalse(record_progress('personal_note_read', {}, doc))
            self.assertFalse(record_progress('work_item_query', {}, dict(snapshot, receipt=None)))
            self.assertFalse(record_progress('work_item_query', {'request_id':'missing'}, snapshot))
            for n in range(3):
                model_turn()
                self.assertFalse(record_progress('work_item_query', {'query':str(n)}, snapshot))
            with self.assertRaises(BudgetExceeded):
                scope.tool(read_only=False, kind='personal_note_write')
            root = self.ledger.read(self.root)
            self.assertEqual(len(root['progress']), 2)
            self.assertEqual(root['tools'], 1)
            self.assertEqual(root['extensions'], [])

    def test_time_reserve_hands_collection_off_before_root_delivery(self):
        from desk_companion.tasks.task_budgets import Scope
        with patch('desk_companion.tasks.task_budgets.Ledger',return_value=self.ledger):
            parent=Scope('parent');child=Scope('child')
        with self.ledger.change(self.root)as root:
            root['spent_ms']=181000
        self.assertTrue(child.time_for_finish('collect'))
        self.assertFalse(parent.finishing())
        self.assertFalse(child.time_for_finish('deliver'))
        with self.ledger.change(self.root)as root:root['spent_ms']=271000
        self.assertTrue(parent.finishing())
        self.assertEqual(parent.phase(),'finish')
        self.assertEqual(self.ledger.view(self.root)['stop_reason']['dimension'],'finish_time')
        self.ledger.reserve_call('child',10,phase='finish')
        self.ledger.reserve_call('parent',10,phase='finish')
        self.assertEqual(self.ledger.view(self.root)['finish_reserve']['time_ms'],90000)

    def test_hard_deadline_does_not_record_an_ineffective_time_extension(self):
        root=self.ledger.create('hard-progress','research',300000);self.ledger.bind(root,'hard-progress')
        self.ledger.progress('hard-progress','body','source','v1')
        with self.ledger.change(root)as value:value['spent_ms']=300001
        self.assertEqual(self.ledger.time_expired(root)['dimension'],'time_ms')
        self.assertEqual(self.ledger.view(root)['extensions'],[])
        self.assertEqual(self.ledger.view(root)['limits']['model_calls'],16)

    def test_child_handoff_is_single_use_and_keeps_root_finish_reserve(self):
        first,_=self.ledger.reserve_call('child',10,phase='finish')
        self.ledger.settle('child',first,dict(prompt_tokens=10,completion_tokens=3))
        with self.assertRaises(BudgetExceeded):self.ledger.reserve_call('child',10,phase='finish')
        limits=self.ledger.view(self.root)
        self.assertEqual(limits['consumed']['model_calls'],1)
        self.assertEqual(limits['extensions'],[])
        self.ledger.reserve_call('parent',10,phase='finish')

    def test_native_command_progress_uses_receipt_and_edit_not_stdout_or_command_variants(self):
        from desk_companion.tasks.task_budgets import installed, record_workspace_check
        edits=[dict(path='storage.py',revision='a'*64)]
        observed=dict(state='succeeded',exit_code=0,output='ok')
        def count():return len(self.ledger.read(self.root)['progress'])
        with patch('desk_companion.tasks.task_budgets.Ledger',return_value=self.ledger), installed('child'):
            record_workspace_check(dict(output='{"state":"succeeded","exit_code":0}'),edits)
            record_workspace_check(dict(observed,state='running'),edits)
            self.assertEqual(count(),0)
            record_workspace_check(observed,edits)
            record_workspace_check(dict(observed,command='echo 2',output='new text'),edits)
            self.assertEqual(count(),1)
            record_workspace_check(dict(observed,state='failed',exit_code=1),edits)
            record_workspace_check(observed,[dict(path='storage.py',revision='b'*64)])
            self.assertEqual(count(),3)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.ledger=Ledger(Path(self.tmp.name)/'budget.sqlite3')
        self.root=self.ledger.create('goal','research')
        self.ledger.bind(self.root,'parent',root_member=True)
        self.ledger.bind(self.root,'child')

    def test_stage_loop_hint_uses_trusted_root_and_keeps_child_local_limit(self):
        from desk_companion.tasks.task_budgets import Scope
        with patch('desk_companion.tasks.task_budgets.Ledger',return_value=self.ledger):
            parent=Scope('parent');child=Scope('child')
        self.assertEqual(parent.stage_call_limit(12,'task'),16)
        self.assertEqual(parent.stage_call_limit(1000000,'task'),16)
        self.assertEqual(child.stage_call_limit(12,'task'),12)
        self.assertEqual(parent.stage_call_limit(2,'plan'),2)
        for i in range(13):
            call,_=self.ledger.reserve_call('parent',10,phase='control')
            self.ledger.settle('parent',call,dict(prompt_tokens=10,completion_tokens=1))
            self.ledger.progress('parent','read',str(i),str(i))
        self.assertEqual(parent.stage_call_limit(12,'task'),3)
        self.assertEqual(child.stage_call_limit(12,'task'),1)
        self.assertEqual(self.ledger.view(self.root)['limits']['model_calls'],16)
        self.assertEqual(self.ledger.view(self.root)['extensions'],[])
        self.ledger.finish(self.root)
        self.assertEqual(parent.stage_call_limit(12,'task'),0)
        self.assertEqual(child.stage_call_limit(12,'task'),0)
        self.ledger.resume(self.root)
        self.assertEqual(parent.stage_call_limit(12,'task'),3)

    def test_control_member_cannot_claim_root_task_loop_hint(self):
        from desk_companion.tasks.task_budgets import Scope
        self.ledger.bind(self.root,'planner',root_member=True,purpose='plan')
        with patch('desk_companion.tasks.task_budgets.Ledger',return_value=self.ledger):scope=Scope('planner')
        self.assertEqual(scope.stage_call_limit(2,'task'),2)

    def test_parallel_children_cannot_overspend_and_crashed_reservations_remain(self):
        with self.ledger.change(self.root)as root:
            root['limits'].update(output_tokens=1000000)
        def reserve(_):
            try:return self.ledger.reserve_call('child',100,phase='control')[0]
            except BudgetExceeded:return None
        with concurrent.futures.ThreadPoolExecutor(max_workers=20)as pool:
            calls=[c for c in pool.map(reserve,range(40))if c]
        self.assertEqual(len(calls),14)  # Root's final two calls cannot be borrowed.
        view=self.ledger.view(self.root)
        self.assertEqual(view['consumed']['model_calls'],14)
        self.assertEqual(view['consumed']['output_unknown_calls'],14)
        self.assertEqual(view['consumed']['output_occupied'],14*8192)
        self.assertIsNone(view['remaining']['input_tokens'])
        parent=self.ledger.reserve_call('parent',100,phase='feedback_review')[0]
        self.ledger.settle('parent',parent,dict(prompt_tokens=100,completion_tokens=20))
        self.assertEqual(self.ledger.view(self.root)['consumed']['model_calls'],15)

    def test_parent_and_resume_retain_spent_while_new_goal_is_separate(self):
        call,_=self.ledger.reserve_call('child',10,phase='control')
        self.ledger.settle('child',call,dict(prompt_tokens=10,completion_tokens=5))
        self.ledger.finish(self.root)
        with self.assertRaises(BudgetExceeded):self.ledger.reserve_call('child',10)
        self.ledger.resume(self.root)
        self.ledger.bind(self.root,'continued',root_member=True)
        self.ledger.reserve_call('continued',10,phase='control')
        self.assertEqual(self.ledger.create('goal','coding'),self.root)
        self.assertEqual(self.ledger.view(self.root)['consumed']['model_calls'],2)
        other=self.ledger.create('new goal','simple')
        self.assertNotEqual(other,self.root)
        self.assertEqual(self.ledger.view(other)['consumed']['model_calls'],0)

    def test_unknown_usage_is_not_refunded_but_zero_usage_is_known(self):
        first,_=self.ledger.reserve_call('child',None,phase='control')
        self.ledger.settle('child',first,None)
        second,_=self.ledger.reserve_call('parent',0,phase='feedback_review')
        self.ledger.settle('parent',second,dict(prompt_tokens=0,completion_tokens=0))
        self.ledger.settle('parent',second,dict(prompt_tokens=100,completion_tokens=100))
        used=self.ledger.view(self.root)['consumed']
        self.assertEqual(used['input_unknown_calls'],1)
        self.assertEqual(used['output_unknown_calls'],1)
        self.assertEqual(used['output_occupied'],8192)
        self.assertEqual(used['input_tokens'],0)

    def test_three_work_calls_without_new_progress_stop_but_review_is_available(self):
        for _ in range(3):
            call,_=self.ledger.reserve_call('child',10)
            self.ledger.settle('child',call,dict(prompt_tokens=10,completion_tokens=10))
        with self.assertRaises(BudgetExceeded)as raised:self.ledger.reserve_call('child',10)
        self.assertEqual(raised.exception.reason['dimension'],'no_progress')
        self.ledger.reserve_call('parent',10,phase='feedback_review')
        self.assertEqual(self.ledger.view(self.root)['extensions'],[])

    def test_distinct_progress_allows_only_one_finite_extension(self):
        self.ledger.progress('child','body','source','v1')
        self.ledger.progress('child','body','source','v1')
        self.assertEqual(len(self.ledger.read(self.root)['progress']),1)
        for _ in range(30):
            try:self.ledger.reserve_tool('child')
            except BudgetExceeded:break
        view=self.ledger.view(self.root)
        self.assertEqual(len(view['extensions']),1)
        self.assertEqual(view['consumed']['tool_calls'],30)
        with self.assertRaises(BudgetExceeded):self.ledger.reserve_tool('child')
        self.assertEqual(self.ledger.view(self.root)['limits']['tool_calls'],30)

    def test_wait_for_user_pauses_only_when_members_have_ended(self):
        with patch('desk_companion.tasks.task_budgets.time.time',return_value=100):self.ledger.start('child')
        with patch('desk_companion.tasks.task_budgets.time.time',return_value=102):
            self.ledger.waiting(self.root,True)
            self.assertEqual(self.ledger.view(self.root)['consumed']['time_ms'],2000)
            self.ledger.end('child')
        with patch('desk_companion.tasks.task_budgets.time.time',return_value=10000):
            self.assertEqual(self.ledger.view(self.root)['consumed']['time_ms'],2000)
            self.ledger.waiting(self.root,False)
        with patch('desk_companion.tasks.task_budgets.time.time',return_value=10001):
            self.assertEqual(self.ledger.view(self.root)['consumed']['time_ms'],3000)

    def test_hard_time_limit_never_extended_and_provider_violation_blocks(self):
        root=self.ledger.create('hard','simple',1000);self.ledger.bind(root,'hard')
        with patch('desk_companion.tasks.task_budgets.time.time',return_value=100):self.ledger.start('hard')
        self.ledger.progress('hard','body','s','1')
        with patch('desk_companion.tasks.task_budgets.time.time',return_value=102):
            with self.assertRaises(BudgetExceeded):self.ledger.reserve_call('hard',10)
        self.assertEqual(self.ledger.view(root)['limits']['time_ms'],1000)
        call,cap=self.ledger.reserve_call('child',10,enforced=True)
        self.ledger.settle('child',call,dict(prompt_tokens=10,completion_tokens=cap+1))
        with self.assertRaises(BudgetExceeded):self.ledger.reserve_tool('parent')

    def test_physical_task_cannot_switch_root_or_gain_finish_membership(self):
        other=self.ledger.create('other')
        with self.assertRaises(ValueError):self.ledger.bind(other,'child',root_member=True)
        self.ledger.bind(self.root,'child',root_member=True)
        self.assertFalse(self.ledger.member('child')['root_member'])

    def test_small_integer_quota_extension_never_exceeds_twenty_five_percent(self):
        root=self.ledger.create('clarify-limits','clarify');self.ledger.bind(root,'clarify')
        self.ledger.progress('clarify','body','source','first')
        for _ in range(5):self.ledger.reserve_tool('clarify')
        view=self.ledger.view(root)
        self.assertEqual(view['limits']['model_calls'],7)
        self.assertEqual(view['limits']['tool_calls'],5)
        self.assertEqual(len(view['extensions']),1)

    def test_seen_progress_remains_deduplicated_after_eighty_observations(self):
        for index in range(90):self.ledger.progress('child','body','source',str(index))
        self.ledger.progress('child','body','source','0')
        self.assertEqual(len(self.ledger.read(self.root)['progress']),90)
