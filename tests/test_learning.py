import json
import copy
import hashlib
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
import unittest

from desk_companion.collaboration.store import read_snapshot, transaction
from desk_companion.planning.learning import apply, mobile_apply, mobile_workspace, workspace


class LearningTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "workspace.db"
        state = dict(selected="first", conversations=[dict(id="first", title="Origin"), dict(id="other")])
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE workspace(id INTEGER, data TEXT)")
            db.execute("INSERT INTO workspace VALUES(1,?)", (json.dumps(state),))
        self.create = dict(type="create", conversation="first", operation_id="create", template="ai-infra")
        self.plan = self.change(self.create)["plans"][0]
        self.base = dict(conversation="first", plan=self.plan["id"], version=1, node="cpu",
                         question="cpu-first", type="answer", operation_id="a", choice=0)

    def change(self, action):
        with transaction(self.path) as (state, _):
            return apply(state, action)

    def test_idempotent_concurrent_submissions_and_replay_after_removal(self):
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(self.change, [self.base]*2))
        self.assertEqual(responses[0], responses[1])
        attempt, = responses[0]["plans"][0]["attempts"]
        self.assertEqual(attempt["source_ids"], ["mit-video", "mit-slides"])
        corrected=self.change(dict(self.base, version=2, type="correct", operation_id="c",
                                   attempt="a", correction="需要重练", passed=False))
        self.assertTrue(corrected["plans"][0]["attempts"][0]["original_passed"])
        self.change(dict(self.base, version=3, type="remove", operation_id="r", attempt="a"))
        self.assertFalse(self.change(self.base)["plans"][0]["attempts"])
        with self.assertRaises(ValueError):
            self.change(dict(self.base, choice=1))

    def test_custom_plan_shared_materials_and_invalid_definition_rollback(self):
        question = dict(id="q", prompt="选甲", choices=["甲", "乙"], answer=0,
                        hint="请重读原文", mastery="能识别甲")
        source = dict(id="original", title="原文", url="https://example.org/lesson")
        node = dict(id="intro", title="入门", sources=[source],
                    question=question, review=dict(question, id="r", prompt="再次判断"))
        definition = dict(title="自定主题", nodes=[node, dict(node, id="advanced")])
        action = dict(type="create", definition=definition, operation_id="custom", conversation="other")
        plan = self.change(action)["plans"][-1]
        self.assertEqual(plan["nodes"][1]["sources"], [source])
        self.assertFalse(plan["attempts"])
        existing = read_snapshot(self.path)
        question["choices"] = ["a", " a "]
        with self.assertRaisesRegex(ValueError, "选项"):
            self.change(dict(action, operation_id="duplicate"))
        question["choices"] = ["甲", "乙"]
        definition["nodes"][1]["sources"] = [dict(source, url="https://example.org/different")]
        with self.assertRaises(ValueError):
            self.change(dict(action, operation_id="invalid"))
        self.assertEqual(read_snapshot(self.path), existing)

    def test_migrate_two_chat_buckets_and_replay_after_restart(self):
        self.change(self.base)
        old = read_snapshot(self.path)['learning']['plans'][0]
        legacy = {}
        for chat in ('first', 'other'):
            plan = copy.deepcopy(old)
            plan.update(id='plan-'+chat, conversation=chat)
            payload = dict(self.base, plan=plan['id'], conversation=chat)
            digest = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
            legacy[chat] = dict(plans=[plan], operations={'a':digest})
        with transaction(self.path) as (state, _):
            state['learning'] = legacy
        for chat in legacy:
            result=self.change(dict(self.base, plan='plan-'+chat, conversation=chat))
            self.assertEqual([p['attempts'] for p in result['plans']], [old['attempts']]*2)
            self.assertEqual([p['version'] for p in result['plans']], [2,2])
        global_plan=self.change(dict(type='create', operation_id='space', template='ai-infra'))['plans'][-1]
        self.assertFalse(global_plan['conversation'])
        reopened=read_snapshot(self.path)
        self.assertEqual(reopened['learning']['schema'], 2)
        self.assertEqual(len(workspace(reopened)['plans']), 3)
        self.assertFalse(workspace(dict(conversations=[]))['plans'])
        shared={global_plan['id']}
        self.assertEqual([p['id'] for p in mobile_workspace(reopened,shared)['plans']], list(shared))
        for payload in (dict(self.base, plan='plan-first'), dict(self.base, plan=global_plan['id'], type='correct')):
            with self.assertRaises(ValueError):
                mobile_apply(reopened,payload,shared)
        result=mobile_apply(reopened,dict(self.base, plan=global_plan['id']),shared)
        self.assertEqual(len(result['plans']),1)
        self.assertFalse(mobile_workspace(reopened,[])['plans'])

    def test_separate_account_database_with_same_chat_ids(self):
        other_path = self.path.with_name("another-space.sqlite3")
        with closing(sqlite3.connect(other_path)) as db, db:
            db.execute("CREATE TABLE workspace(id INTEGER, data TEXT)")
            db.execute("INSERT INTO workspace VALUES(1,?)",
                       (json.dumps(dict(selected="first", conversations=[dict(id="first")])),))
        self.assertFalse(workspace(read_snapshot(other_path))['plans'])
        with self.assertRaises(ValueError):
            with transaction(other_path) as (other, _):
                apply(other, self.base)
        self.assertFalse(workspace(read_snapshot(other_path))['plans'])
        self.assertEqual(workspace(read_snapshot(self.path))['plans'][0]['id'], self.plan['id'])

    def test_invalid_scope_version_and_review(self):
        self.assertEqual(workspace(read_snapshot(self.path),"other")["plans"][0]["id"], self.plan["id"])
        for change in [dict(version=2), dict(question="cpu-review"), dict(choice=-1)]:
            with self.assertRaises(ValueError):
                self.change(dict(self.base, **change))
        self.assertNotIn("answer", self.plan["nodes"][0]["question"])
        self.assertEqual(len(self.plan["nodes"]),4)
        self.assertEqual(self.plan["source_title"], "Origin")
        self.assertEqual(set(workspace(read_snapshot(self.path))), {"day","plans"})
        shared, = mobile_workspace(read_snapshot(self.path), [self.plan["id"]])["plans"]
        self.assertNotIn("conversation", shared)
        self.assertNotIn("source_title", shared)
        self.assertEqual(len(self.change(self.create)["plans"]),1)
        self.change(self.base)
        with self.assertRaises(ValueError):
            self.change(dict(self.base, operation_id="again", version=2))
        result = self.change(dict(self.base, operation_id="review", version=2, question="cpu-review", choice=2))
        self.assertTrue(result["plans"][0]["attempts"][-1]["passed"])


if __name__=="__main__":
    unittest.main()
