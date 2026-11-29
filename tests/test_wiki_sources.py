"""Public-space fixtures only; exercise pagination, local names and index lifecycle."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack, closing

from desk_companion.knowledge import wiki_sources as wiki


class WikiMirror(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.session = "session1"
        self.user = "person1"
        self.rows = {"1": [("n1", "d1")], "2": [("n2", "d2")]}
        self.bodies = {"d1": "旧的学习目标", "d2": "假期安排"}
        self.fail = False
        self.stack.enter_context(patch.object(wiki, "data_root", return_value=root))
        self.stack.enter_context(
            patch.object(wiki, "connection_id", side_effect=lambda: self.session)
        )
        self.stack.enter_context(
            patch.object(
                wiki,
                "verified_user_identity",
                side_effect=lambda: dict(
                    brand="feishu", app_id="app", open_id=self.user
                ),
            )
        )
        self.stack.enter_context(patch.object(wiki, "cli", side_effect=self.cli))
        self.stack.enter_context(
            patch.object(wiki, "body", side_effect=lambda token: self.bodies[token])
        )
        for attr in ["_status", "_catalog", "_next"]:
            self.stack.enter_context(patch.object(wiki, attr, {}))

    def cli(self, cfg, args, timeout):
        if self.fail:
            raise RuntimeError("network timeout")
        if "+space-list" in args:
            page = "--page-token" in args
            return dict(
                spaces=[dict(space_id="2" if page else "1", name="同名")],
                has_more=not page,
                page_token="second",
            )
        sid = args[args.index("--space-id") + 1]
        return dict(
            nodes=[
                dict(
                    node_token=n,
                    space_id=sid,
                    has_child=False,
                    node_type="origin",
                    obj_type="docx",
                    obj_token=t,
                    title=t,
                )
                for n, t in self.rows[sid]
            ],
            has_more=False,
        )

    def search(self, q):
        return wiki.operation(dict(action="wiki_search", query=q))["matches"]

    def test_sync_and_search(self):
        wiki.tick()
        self.assertEqual(len(wiki.operation(dict(action="wiki_list"))["spaces"]), 2)
        self.assertEqual(len(self.search("学习目标")), 1)
        wiki.operation(dict(action="wiki_label", space_id="1", label="备考", task="T1"))
        self.bodies["d1"] = "新的学习内容"
        self.rows["1"].append(("n3", "d3"))
        self.bodies["d3"] = "新增资料"
        self.rows["2"] = []
        wiki.tick(True)
        self.assertFalse(self.search("学习目标"))
        self.assertFalse(self.search("假期安排"))
        self.assertEqual(len(self.search("学习内容")), 1)
        self.assertEqual(len(self.search("新增资料")), 1)
        first = next(
            s
            for s in wiki.operation(dict(action="wiki_list"))["spaces"]
            if s["id"] == "1"
        )
        self.assertEqual(
            (first["title"], first["label"], first["task"], first["documents"]),
            ("同名", "备考", "T1", 2),
        )
        self.fail = True
        wiki.tick(True)
        self.assertFalse(self.search("学习内容"))
        self.session = ""
        self.assertFalse(wiki.operation(dict(action="wiki_list"))["spaces"])

    def test_identity_change_requires_reconnect(self):
        wiki.tick()
        self.user = "person2"
        with self.assertRaises(PermissionError):
            self.search("学习目标")
        self.session = "session2"
        self.assertFalse(self.search("学习目标"))

    def test_optional_pause_removes_only_selected_copy(self):
        wiki.tick(True)
        wiki.operation({"action": "wiki_pause", "space_id": "1"})
        self.assertFalse(self.search("学习目标"))
        self.assertEqual(len(self.search("假期安排")), 1)
        wiki.tick(True)
        self.assertFalse(self.search("学习目标"))
        wiki.operation({"action": "wiki_resume", "space_id": "1"})
        wiki.tick()
        self.assertEqual(len(self.search("学习目标")), 1)

    def test_unchanged_content_does_not_rewrite_search_rows(self):
        _, key = wiki.principal()
        with closing(wiki.database(key)) as db, db:
            wiki.sync(db)
            traced = []
            db.set_trace_callback(traced.append)
            wiki.sync(db)
        self.assertFalse(
            any(
                "INSERT INTO search" in query or "DELETE FROM search" in query
                for query in traced
            )
        )

    def test_pagination_failure_cannot_delete_previous_snapshot(self):
        wiki.tick(True)
        with patch.object(
            wiki,
            "cli",
            return_value={"spaces": [], "has_more": True, "page_token": "loop"},
        ):
            wiki.tick(True)
        self.assertFalse(self.search("学习目标"))
        _, key = wiki.principal()
        with closing(wiki.database(key)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM docs").fetchone()[0], 2)

    def test_doc_permission_loss_removes_body_but_keeps_other_docs(self):
        wiki.tick(True)

        def fetch(token):
            if token == "d1":
                raise RuntimeError("permission denied")
            return self.bodies[token]

        with patch.object(wiki, "body", side_effect=fetch):
            wiki.tick(True)
        self.assertFalse(self.search("学习目标"))
        self.assertTrue(self.search("假期安排"))
        self.assertEqual(wiki.operation({"action": "wiki_list"})["unreadable"], 1)

    def test_partial_node_page_never_counts_as_empty_catalog(self):
        wiki.tick(True)

        def broken(cfg, args, timeout):
            if "+node-list" in args:
                return {"has_more": False}
            return self.cli(cfg, args, timeout)

        with patch.object(wiki, "cli", side_effect=broken):
            wiki.tick(True)
        self.assertIn("字段不完整", wiki.operation({"action": "wiki_list"})["status"])
        self.assertFalse(self.search("假期安排"))

    def test_registered_agent_tool_retrieves_only_linked_task(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from desk_companion.collaboration import tebb_operations, tebb_tools

        wiki.tick(True)
        wiki.operation({"action": "wiki_label", "space_id": "1", "task": "T1"})
        run = {
            "id": "test-run",
            "agent": "tebb",
            "state": "running",
            "kind": "task",
            "task": "task",
        }
        host = SimpleNamespace(
            collaboration=SimpleNamespace(lock=nullcontext(), path="unused")
        )

        def dispatch(method, args):
            self.assertEqual(method, "tebb_operation")
            return tebb_operations.execute(
                host, args["run_id"], args["tool"], args["args"]
            )

        with (
            patch.object(
                tebb_operations,
                "transaction",
                return_value=nullcontext(({"runs": [run]}, None)),
            ),
            patch.object(tebb_tools, "call", side_effect=dispatch),
        ):
            tool = next(
                s
                for s in tebb_tools.specs(
                    {"collab_run": "test-run", "task_id": "task", "text": "查学习目标"}
                )
                if s["function"]["name"] == "wiki_source_search"
            )
            self.assertTrue(tool["read_only"])
            self.assertEqual(
                len(
                    tool["implementation"]({"query": "学习目标", "task": "T1"})[
                        "matches"
                    ]
                ),
                1,
            )
            self.assertFalse(
                tool["implementation"]({"query": "学习目标", "task": "T2"})["matches"]
            )
