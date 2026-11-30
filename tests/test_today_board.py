from datetime import datetime, timedelta
import unittest

from desk_companion.collaboration.store import transaction
from tests import test_execution_flow as fixtures


class TodayBoardTests(unittest.TestCase):
    def setUp(self):
        self.flow = fixtures.ExecutionFlowTests()
        self.flow.setUp()
        self.addCleanup(self.flow.tearDown)
        self.service = self.flow.service
        self.start = datetime(2026, 11, 26, 6)

    def test_dismissal_filters_persisted_report_without_resolving_task(self):
        run = self.flow.send('反馈测试')
        self.flow.finish(run['id'], [self.flow.control('request_clarification', question='需要多少分钟？')])
        now = self.start.replace(hour=9)
        self.service.today_board(scheduled=True, now=now)
        before = self.service.today_board(now=now)
        self.assertTrue(before['questions'])
        for reason in ('irrelevant', 'incorrect', 'duplicate'):
            self.service.today_board(feedback=dict(source=run['id'], reason=reason), now=now)
            board = self.service.today_board(now=now)
            self.assertFalse(board['questions'])
            self.assertFalse(any(row['source']==run['id'] for report in board['reports'] for row in report['rows']))
        with transaction(self.service.path) as (state, _):
            self.assertEqual(next(r for r in state['runs'] if r['id']==run['id'])['state'], 'needs_input')

    def test_adjust_preference_limit_counts_unicode_characters(self):
        now = self.start.replace(hour=9)
        source = now.date().isoformat()+':morning'
        def adjust(words):
            return self.service.today_board(now=now, feedback=dict(source=source, reason='adjust', words=words))
        words = '课🌙' * 1000
        self.assertEqual(adjust(words)['priority_words'], words)
        with self.assertRaisesRegex(ValueError, '2000'):
            adjust(words+'课')
        self.assertEqual(self.service.today_board(now=now)['priority_words'], words)
        self.assertEqual(adjust('')['priority_words'], '')

    def test_preferred_words_reorder_next_projection_and_new_report(self):
        from desk_companion.planning.today import project_board
        from desk_companion.planning.today import defaults
        config = defaults()
        config['morning']['focus'] = 'questions'
        state = dict(projects=[], runs=[dict(id='a'), dict(id='b')], today_board=dict(preferences=config))
        questions = [dict(run=key, conversation='chat', title=title, prompt=title)
                     for key, title in [('a','日常安排'), ('b','课程复习')]]
        before = self.start
        project_board(state, questions, None, False, before, dict(source='a', reason='adjust', words='课程'))
        project_board(state, questions, None, True, before.replace(hour=9))
        board = project_board(state, questions, None, False, before.replace(hour=9))
        self.assertEqual([q['run'] for q in board['questions']], ['b','a'])
        self.assertEqual([r['source'] for r in board['reports'][0]['rows']], ['b','a'])
    def test_scheduler_delivers_due_briefs_once_across_reopen(self):
        import time
        from unittest.mock import patch
        from desk_companion.collaboration.store import read_snapshot

        run = self.flow.send('简报调度验收')
        self.flow.finish(run['id'], [self.flow.control('request_clarification', question='要准备几份材料？')])
        config = self.service.today_board(now=self.start)['preferences']
        for slot, clock in [('morning', '07:05'), ('evening', '19:35')]:
            config[slot].update(enabled=True, time=clock, focus='questions')
        self.service.today_board(config, now=self.start)
        def cycle(now, expected):
            with patch('desk_companion.collaboration.service.datetime', wraps=datetime) as clock:
                clock.now.return_value = now.astimezone()
                service = type(self.service)(path=self.service.path, managers=self.service.managers, start=False)
                with patch.object(service, 'today_board', wraps=service.today_board) as scheduled:
                    service.thread.start()
                    try:
                        deadline = time.monotonic() + 5
                        while time.monotonic() < deadline and not scheduled.called:
                            time.sleep(.05)
                    finally:
                        service.stop.set()
                        service.thread.join(3)
                    scheduled.assert_called_with(scheduled=True)
            state = read_snapshot(self.service.path)
            delivered = [m for m in state['messages'] if m.get('brief')]
            self.assertEqual([m['brief']['slot'] for m in delivered], expected)
            for m in delivered:
                self.assertEqual(m['conversation'], 'dm-tebb')
                self.assertEqual(m['brief'], state['today_board']['reports'][m['id'][6:]])
        cycle(self.start.replace(hour=7, minute=4), [])
        cycle(self.start.replace(hour=7, minute=5), ['morning'])
        cycle(self.start.replace(hour=20), ['morning', 'evening'])
        cycle(self.start.replace(hour=21), ['morning', 'evening'])

    def test_generated_board_can_be_read_while_another_connection_holds_write_lock(self):
        due = self.start.replace(hour=21)
        self.service.today_board(scheduled=True, now=due)
        board = self.service.today_board(now=due)
        self.assertEqual(len(board["reports"]), 2)
        with transaction(self.service.path):
            self.assertEqual(self.service.today_board(now=due), board)
            self.assertIsNone(self.service.today_board(scheduled=True, now=due))

    def test_today_choices_match_versioned_chat_form_and_receipt(self):
        run = self.flow.send('确认会议时长')
        self.flow.finish(run['id'], [self.flow.control('request_clarification', question='安排多久？')])
        from desk_companion.collaboration.clarification import pause
        with transaction(self.service.path) as (state, _):
            pending = next(row for row in state['runs'] if row['id'] == run['id'])
            pause(pending, '安排多久？', [dict(id='duration', question='时长', options=[
                dict(id='short',label='15分钟',value='15'),dict(id='long',label='30分钟',value='30')])])
        q, = self.service.today_board()['questions']
        self.assertEqual(q['form'], self.service.execution_status(q['run'])['clarification_form'])
        action = dict(type='clarification_answer', id=q['run'], conversation=q['conversation'],
                      version=q['version'], answers={'duration': {'option_id': 'long'}})
        with self.assertRaises(ValueError):
            self.service.action(dict(action, version='stale', request_id='old-form'))
        self.service.action(dict(action, request_id='current-form'))
        after = self.service.today_board()
        self.assertEqual(after['questions'], [])
        self.assertEqual(after['receipt']['answer'], '补充信息：\n时长：30分钟')

    def test_reply_removes_both_projections_and_preserves_original_message(self):
        run = self.flow.send('今日隔离验收')
        self.flow.finish(run['id'], [self.flow.control('request_clarification', question='评审多久？')])
        with transaction(self.service.path) as (state, _):
            state['projects'].append(dict(id='project', name='项目'))
            next(c for c in state['conversations'] if c['id'] == 'dm-tebb')['project_id'] = 'project'
        config = self.service.today_board()['preferences']
        config['project'] = 'project'
        questions = self.service.today_board(config)['questions']
        self.assertEqual(questions, self.service.mobile_questions())
        q, = questions
        self.service.action(dict(type='send', conversation=q['conversation'], run=q['run'],
                                 question_version=q['version'], text='45min', request_id='today-test'))
        after = self.service.today_board()
        self.assertEqual(after['questions'], [])
        self.assertEqual(after['events'][0]['title'], '开始 · 今日隔离验收')
        receipt = after['receipt']
        self.assertEqual((receipt['run'], receipt['version'], receipt['title'], receipt['answer']),
                         (q['run'], q['version'], q['title'], '45min'))
        shared, = self.service.mobile_workspace([q['conversation']])['history']
        self.assertEqual(shared['today']['receipt'], dict(receipt, truncated=False))
        self.assertEqual(self.service.mobile_workspace([])['history'], [])
        next_day = datetime.fromtimestamp(receipt['accepted']) + timedelta(days=1)
        later = self.service.today_board(now=next_day)
        self.assertNotEqual(later['day'], later['receipt']['day'])
        history, = self.service.shared_history([q['conversation']])
        self.assertEqual(sum(row['text'] == '45min' for row in history['rows']), 1)

    def test_preference_scope_schedule_and_durable_same_day_reports(self):
        run = self.flow.send('可追溯的项目事件')
        with transaction(self.service.path) as (state, _):
            next(r for r in state['runs'] if r['id'] == run['id'])['created'] = self.start.timestamp()
            state['projects'].append(dict(id='p-demo', name='演示'))
            next(c for c in state['conversations'] if c['id']=='dm-tebb')['project_id']='p-demo'
        first = self.service.today_board(now=self.start)
        self.assertEqual(first['reports'], [])
        prefs = dict(first['preferences'], project='p-demo', morning=dict(time='07:00', focus='project'))
        board = self.service.today_board(prefs, now=self.start)
        self.assertEqual(board['events'][0]['source'], run['id'])
        with self.assertRaises(ValueError):
            self.service.today_board(prefs, now=self.start)
        due = self.start.replace(hour=8)
        self.service.today_board(scheduled=True, now=due)
        report = self.service.today_board(now=due)['reports'][0]
        self.assertEqual(report['rows'][0]['conversation'], 'dm-tebb')
        self.assertEqual(report, self.service.today_board(now=due+timedelta(seconds=5))['reports'][0])
        allowed = self.service.mobile_workspace(['dm-tebb'])['history'][0]
        self.assertEqual(allowed['today']['sections']['project'][0]['source'], run['id'])
        self.assertEqual(self.service.mobile_workspace([])['history'], [])
        self.assertNotIn('today_board', self.flow.state())


    def test_evening_keywords_and_empty_report(self):
        run = self.flow.send('项目讨论')
        self.flow.finish(run['id'], [self.flow.control('request_clarification', question='要准备几份材料？')])
        config = self.service.today_board(now=self.start)['preferences']
        config['morning'] = dict(time='07:00', focus='questions', keywords='场地')
        config['evening'] = dict(time='18:00', focus='both', keywords='材料 预算')
        self.service.today_board(config, now=self.start)
        evening = self.start.replace(hour=18)
        self.service.today_board(scheduled=True, now=evening)
        reports = self.service.today_board(now=evening)['reports']
        self.assertEqual(len(reports), 2)
        self.assertEqual(reports[0]['rows'], [])
        self.assertEqual([row['source'] for row in reports[1]['rows']], [run['id']])
        tomorrow = self.service.today_board(now=self.start + timedelta(days=1))
        self.assertEqual(tomorrow['reports'], [])

    def test_report_switch_remembers_schedule_and_long_preferences(self):
        config = self.service.today_board(now=self.start)['preferences']
        config['morning'].update(enabled=False, frequency='weekdays', time='08:45', keywords='测'*2000)
        morning = self.start.replace(hour=9)
        closed = self.service.today_board(config, now=morning)
        self.assertEqual(closed['reports'], [])
        saved = closed['preferences']
        self.assertEqual(saved['morning']['time'], '08:45')
        self.assertEqual(len(saved['morning']['keywords']), 2000)
        saved['morning']['enabled'] = True
        self.assertEqual(self.service.today_board(saved, now=morning)['reports'], [])
        self.service.today_board(scheduled=True, now=morning)
        reopened = self.service.today_board(now=morning)
        self.assertEqual([r['slot'] for r in reopened['reports']], ['morning'])

    def test_weekend_schedule_and_disabled_slot(self):
        config = self.service.today_board(now=self.start)['preferences']
        config['morning'].update(time='00:00', frequency='weekends')
        config['evening'].update(time='00:00', frequency='off')
        weekday = self.service.today_board(config, now=self.start)
        self.assertEqual(weekday['reports'], [])
        saturday = self.start + timedelta(days=2)
        self.service.today_board(scheduled=True, now=saturday)
        self.assertEqual([r['slot'] for r in self.service.today_board(now=saturday)['reports']], ['morning'])

    def test_personal_sources_have_independent_time_and_sharing_boundaries(self):
        from unittest.mock import patch
        from desk_companion.planning.today import attach_mobile_board, defaults, project_board
        from desk_companion.memory.memory_selection import select
        now = self.start.astimezone().replace(hour=16)
        chats = [dict(id=cid, title=cid, project_id=project)
                 for cid, project in [('dm-tebb',''), ('selected','p'), ('unselected','q')]]
        def msg(key, chat, days=0):
            return dict(id=key, sender='user', conversation=chat, text=key,
                        created=(now+timedelta(days=days)).timestamp())
        events = {key:dict(summary=key, start=(now+timedelta(days=days)).isoformat(),
                           end=(now+timedelta(days=days,hours=1)).isoformat())
                  for key, days in [('local-today',0),('local-tomorrow',1)]}
        events['undated'] = dict(summary='unknown date')
        config = defaults()
        config['project'] = 'p'
        state = dict(conversations=chats, projects=[dict(id='p',name='P')], runs=[], today_board=dict(preferences=config),
                     messages=[msg('owner','dm-tebb'),msg('yesterday','selected',-1),msg('future','selected',1),
                               msg('other','unselected'),msg('old','selected',-3)],local_calendar_events=events)
        facts = [dict(id='owner-fact', text='private owner fact', scope='user'),
                 dict(id='expired', text='expired', expires=(now-timedelta(days=1)).isoformat()),
                 dict(id='other-memory', text='other', scope='conversation', owner='unselected'),
                 dict(id='revoked', text='revoked', state='revoked')]
        before = project_board(state, [], None, False, now)
        self.assertEqual(before['reports'], [])
        with patch('desk_companion.planning.personal_brief.select',
                   side_effect=lambda scope,now:select(scope, now=now, items=facts)):
            project_board(state, [], None, True, now)
        report, = state['today_board']['reports'].values()
        self.assertEqual({r['source'] for r in report['rows']}, {'owner','yesterday','owner-fact','local-today'})
        self.assertEqual(state['messages'][-1]['brief'],report)
        mobile = [dict(id='selected')]
        attach_mobile_board(state,mobile,now)
        self.assertEqual([r['source'] for r in mobile[0]['today']['sections']['morning']],['yesterday'])
        self.assertNotIn('private owner fact',str(mobile))
        self.assertNotIn('local-today',str(mobile))
    def test_opt_out_keeps_existing_focus_without_reading_personal_sources(self):
        from unittest.mock import patch
        now = self.start.replace(hour=9)
        prefs = self.service.today_board(now=self.start)['preferences']
        prefs['morning']['personal_sources'] = False
        self.service.today_board(prefs, now=self.start)
        with patch('desk_companion.planning.personal_brief.personal_rows', side_effect=AssertionError('source read')):
            self.service.today_board(scheduled=True, now=now)
        report, = self.service.today_board(now=now)['reports']
        self.assertEqual(report['rows'], [])
        self.assertFalse(self.service.today_board(now=now)['preferences']['morning']['personal_sources'])
