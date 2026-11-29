from unittest.mock import patch
from desk_companion.knowledge import notebook
from desk_companion.knowledge.personal_note_tools import available, execute
from tests.test_notebook_service import NotebookFixture


class ChatPersonalNoteTests(NotebookFixture):
    def test_create_replay_and_versioned_update(self):
        def write(**kw):
            return execute('personal_note_write', kw, 'chat')
        original = write(title='验收', body='第一版')
        identity = {k:original[k] for k in ('session_id', 'note_id')}
        self.assertEqual(write(title='验收', body='第一版'), original)
        current = write(**identity, revision=original['revision'], title='验收', body='第二版')
        self.assertEqual(write(**identity, revision=original['revision'], title='验收', body='第二版'), current)
        with self.assertRaises(ValueError):
            write(**identity, revision=original['revision'], title='验收', body='过期变更')
        self.assertEqual(execute('personal_note_find', {'query':'验收'}, 'chat')['total'], 1)
        self.assertTrue(current['readback_verified'])
        self.assertEqual(execute('personal_note_read', identity, 'chat')['revision'], current['revision'])

    def test_unique_title_read_and_account_boundary(self):
        import os
        from tempfile import TemporaryDirectory

        payload = dict(title='同名笔记', body='第一条')
        first = execute('personal_note_write', payload, 'chat1')
        self.assertEqual(execute('personal_note_read', {'title':'同名笔记'}, 'chat1')['note_id'], first['note_id'])
        execute('personal_note_write', payload, 'chat2')
        with self.assertRaisesRegex(ValueError, '唯一'):
            execute('personal_note_read', {'title':'同名笔记'}, 'chat1')
        with TemporaryDirectory() as other, patch.dict(os.environ, DESK_COMPANION_DATA_DIR=other):
            self.assertEqual(execute('personal_note_find', {'query':'同名'}, 'chat2')['total'], 0)
            with self.assertRaises(ValueError):
                execute('personal_note_read', first, 'chat2')

    def test_native_post_commit_refresh_failure_can_be_verified(self):
        with patch.object(notebook, 'load_notebook', side_effect=OSError('refresh failed')):
            note = execute('personal_note_write', dict(title='回执',body='实际保存'), 'chat')
        self.assertEqual(note['body'], '实际保存')
        self.assertEqual(len(notebook.saved_note_records()), 1)

    def test_permissions_at_dispatch(self):
        state = dict(conversations=[dict(id='direct',kind='dm'),dict(id='team',kind='group')])
        run = dict(conversation='direct', kind='task', agent='tebb')
        self.assertTrue(available(state, run))
        for change in (dict(conversation='team'), dict(learning_plan_ids=[]), dict(parent='parent'),
                       dict(task_type='workspace_question'), dict(agent='coder')):
            self.assertFalse(available(state, {**run, **change}))
