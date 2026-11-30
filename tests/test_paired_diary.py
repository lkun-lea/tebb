"""Paired diary reads are the intersection of the device grant and every source chat."""
import hashlib
import json
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from desk_companion.local_api.paired_workspace import apply_request
from desk_companion.memory import companion_diary


class PairedDiaryTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / 'workspace.sqlite3'
        self.enterContext(patch.object(companion_diary, 'workspace_path', return_value=self.path))
        messages = [dict(conversation=c, id='m', text=c+' 原话') for c in ('one', 'two')]
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE workspace(id INTEGER PRIMARY KEY, data TEXT)')
            db.execute('INSERT INTO workspace VALUES(1,?)', (json.dumps(dict(messages=messages)),))
        for i, chats in enumerate([['one'], ['one', 'two'], [], ['deleted']]):
            refs = [dict(conversation=c, message='m', quote=c+' 原话') for c in chats]
            materials = [dict(conversation=c, message='m', digest=hashlib.sha256((c+' 原话').encode()).hexdigest()) for c in chats]
            # Only the first chat was quoted, but both may have influenced the generated text.
            entry = dict(material_sources=materials, id=str(i), day=str(i), title='标题'+str(i), summary='摘要', body='完整正文', sources=refs[:1])
            with companion_diary._transaction(self.path) as db:
                db.execute('INSERT INTO days VALUES(?,NULL,0,?)', (str(i),json.dumps(entry)))

    def request(self, action, *, chats=('one',), grants=('note.list',), **payload):
        now = time.time()
        return apply_request(SimpleNamespace(path=self.path), 'device',
                             dict(id=str(uuid4()), time=now, action=action, **payload),
                             now, shared=chats, grants=grants)

    def test_list_and_detail_recheck_every_source(self):
        result = self.request('diary.list', offset=0)
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['rows'], [dict(id='0', day='0', title='标题0', summary='摘要')])
        self.assertEqual(self.request('diary.read', entry='0')['body'], '完整正文')
        self.assertEqual(self.request('diary.read', entry='1', chats=['one','two'])['quotes'], ['one 原话'])
        with self.assertRaises(PermissionError): self.request('diary.read', entry='1')
        self.assertEqual(self.request('diary.list', offset=0, chats=[])['rows'], [])
        with self.assertRaises(PermissionError): self.request('diary.read', entry='0', chats=[])
        with self.assertRaises(PermissionError): self.request('diary.list', offset=0, grants=[])

    def test_even_unquoted_material_must_still_match(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            state = json.loads(db.execute('SELECT data FROM workspace').fetchone()[0])
            state['messages'][1]['text'] = '已改写的材料'
            db.execute('UPDATE workspace SET data=?', (json.dumps(state),))
        result = self.request('diary.list', chats=['one','two'], offset=0)
        self.assertEqual([entry['id'] for entry in result['rows']], ['0'])
        with self.assertRaises(PermissionError): self.request('diary.read', entry='1', chats=['one','two'])
        with companion_diary._transaction(self.path) as db:
            old = json.loads(db.execute("SELECT entry FROM days WHERE day='0'").fetchone()[0])
            del old['material_sources']
            db.execute("UPDATE days SET entry=? WHERE day='0'", (json.dumps(old),))
        self.assertEqual(self.request('diary.list', offset=0)['rows'], [])

    def test_removed_or_edited_quote_cannot_be_read(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('UPDATE workspace SET data=?', (json.dumps(dict(messages=[dict(conversation='one', id='m',text='changed')])),))
        self.assertEqual(self.request('diary.list', offset=0)['rows'], [])
        with self.assertRaises(PermissionError): self.request('diary.read', entry='0')
