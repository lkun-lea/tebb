from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from desk_companion.memory import companion_diary as diary


class DiaryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'workspace.sqlite3'
        self.now = datetime(2026,11,30,22,5,tzinfo=timezone(timedelta(hours=8)))
        self.grant = self.now - timedelta(hours=2)
        self.state = dict(conversations=[
            dict(id=c,title=c,kind='dm' if c!='group' else 'group',members=['tebb'])
            for c in ('own','private','group','execution-cron-id')], messages=[])
        self.enterContext(patch.object(diary,'workspace_path',return_value=self.path))
        self.write()

    def write(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS workspace(id INTEGER PRIMARY KEY,data TEXT)')
            db.execute('INSERT OR REPLACE INTO workspace VALUES(1,?)',(json.dumps(self.state),))

    def add(self, chat, key, stamp, **extra):
        row=dict(id=key,conversation=chat,sender='user',created=stamp.timestamp(),text='今天读完了并行调度讲义。')
        row.update(extra)
        self.state['messages'].append(row)
        self.write()

    def draft(self, rows, check):
        check()
        m,=rows
        self.assertEqual(m['message'],'eligible')
        return dict(title='读并行调度讲义',summary='今天读完了并行调度讲义。',body='今天，你提到读完了并行调度讲义。',
                    sources=[dict(conversation=m['conversation'],message=m['message'],quote=m['text'])])

    def test_opt_in_and_local_day_boundaries(self):
        self.assertEqual(diary.granted_conversations(),[])
        self.assertEqual({c['id'] for c in diary.consent_options()},{'own','private'})
        with self.assertRaises(ValueError):diary.set_consent('group',True)
        diary.set_consent('own',True,self.grant)
        for chat in ('private','group','execution-cron-id'):self.add(chat,chat,self.now)
        self.add('own','before',self.grant-timedelta(seconds=1))
        self.add('own','assistant',self.now,sender='tebb')
        self.add('own','cloud',self.now,origin='cloud')
        self.add('own','future',self.now+timedelta(days=1))
        with patch.object(diary,'_generate',side_effect=self.draft) as model:
            self.assertIsNone(diary.run_due(self.now))
            self.add('own','eligible',self.now-timedelta(minutes=20))
            self.assertIsNone(diary.run_due(self.now-timedelta(minutes=15)))
            entry=diary.run_due(self.now+timedelta(hours=9))
            self.assertEqual(entry['day'],'2026-11-30')
            self.assertEqual(diary.list_entries(),[entry])
            self.assertIsNone(diary.run_due(self.now+timedelta(hours=9)))
            model.assert_called_once()

    def test_concurrent_claim_and_revoke_regrant_fences_inflight_result(self):
        diary.set_consent('own',True,self.grant)
        self.add('own','eligible',self.now)
        started=threading.Event();resume=threading.Event()
        def generate(rows,check):
            result=self.draft(rows,check)
            started.set()
            self.assertTrue(resume.wait(8))
            return result
        with patch.object(diary,'_generate',side_effect=generate), ThreadPoolExecutor(2) as pool:
            pending=pool.submit(diary.run_due,self.now)
            try:
                self.assertTrue(started.wait(8))
                self.assertIsNone(diary.run_due(self.now))
                diary.set_consent('own',False,self.now)
                diary.set_consent('own',True,self.now)
            finally:resume.set()
            self.assertIsNone(pending.result())
        self.assertFalse(diary.list_entries())

    def test_unverified_quote_backoff_and_crash_recovery(self):
        diary.set_consent('own',True,self.grant)
        self.add('own','eligible',self.now)
        def invalid(rows,check):
            draft=self.draft(rows,check)
            draft['sources'][0]['quote']='凭空添加'
            return draft
        with patch.object(diary,'_generate',side_effect=invalid), self.assertRaises(RuntimeError):
            diary.run_due(self.now)
        with patch.object(diary,'_generate',side_effect=self.draft) as model:
            self.assertIsNone(diary.run_due(self.now))
            with diary._transaction(self.path) as db:
                db.execute("UPDATE days SET token='crashed',retry=0")
            self.assertEqual(diary.run_due(self.now)['day'],'2026-11-30')
            self.assertIsNone(diary.run_due(self.now))
            model.assert_called_once()

    def test_dst_catchup_uses_offset_at_message_time(self):
        from zoneinfo import ZoneInfo
        zone=ZoneInfo('America/New_York')
        before=datetime(2026,3,7,22,0,tzinfo=zone)
        after=datetime(2026,3,9,5,0,tzinfo=zone)
        diary.set_consent('own',True,before)
        self.add('own','too-early',before.replace(hour=23,minute=35))
        self.add('own','eligible',datetime(2026,3,8,0,5,tzinfo=zone))
        with patch.object(diary,'_generate',side_effect=self.draft):
            entry=diary.run_due(after)
        self.assertEqual(entry['day'],'2026-03-08')

    def test_empty_cache_and_account_switch(self):
        diary.set_consent('own',True,self.grant)
        with patch.object(diary,'_state',wraps=diary._state) as read:
            self.assertIsNone(diary.run_due(self.now))
            self.assertIsNone(diary.run_due(self.now))
            read.assert_called_once()
        self.add('own','eligible',self.now)
        active=True
        def generate(rows,check):
            nonlocal active
            entry=self.draft(rows,check)
            active=False
            return entry
        with patch.object(diary,'_generate',side_effect=generate):
            self.assertIsNone(diary.run_due(self.now,active=lambda:active))
        self.assertFalse(diary.list_entries())
        with patch.object(diary,'_generate',side_effect=self.draft):
            self.assertTrue(diary.run_due(self.now))
        with patch.object(diary,'_state',side_effect=AssertionError('unnecessary read')):
            self.assertIsNone(diary.run_due(self.now))

    def test_lightweight_model_checks_citations_and_semantic_support(self):
        from unittest.mock import MagicMock
        messages=[dict(conversation='own',message='eligible',text='我读了并行讲义')]
        entry=self.draft(messages, lambda:None)
        def response(name, args):
            obj=MagicMock()
            obj.choices[0].message.model_dump.return_value={'tool_calls':[dict(function={
                'name':name,'arguments':json.dumps(args)})]}
            obj.usage=None
            return obj
        client=MagicMock()
        create=client.__enter__.return_value.chat.completions.create
        create.side_effect=[response('write_diary',entry),response('check_diary',{'supported':False})]
        model=dict(id='m',model='unit-model',base_url='https://unit.invalid/v1',api_key='fixture',network_mode='inherit')
        with (
            patch('desk_companion.models.model_catalog.require_active', return_value=model),
            patch('desk_companion.models.model_network.openai_client', return_value=client),
            patch('desk_companion.models.model_generation.connection_probe_limit', return_value={'max_completion_tokens':8}),
            patch('desk_companion.observability.usage_observer.ModelAttempt') as observer,
            self.assertRaisesRegex(ValueError, '依据'),
        ):
            diary._generate(messages,lambda:None)
        self.assertEqual(observer.call_count,2)
        self.assertEqual([c.kwargs['max_completion_tokens'] for c in create.call_args_list],[2400,1200])
