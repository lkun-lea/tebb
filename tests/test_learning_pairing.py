import json
import unittest
from unittest.mock import Mock
from uuid import uuid4

from desk_companion.local_api.paired_workspace import apply_request


class LearningShareTest(unittest.TestCase):
    def test_scope_and_filtered_receipts(self):
        svc = Mock()
        workspace = dict(
            day="2026-11-30",
            plans=[],
            conversations=[dict(id="private-id", title="secret-title")],
        )
        svc.mobile_learning_workspace.return_value = (
            svc.mobile_learning_action.return_value
        ) = workspace
        for op in ("list", "answer", "defer"):
            request = dict(id=str(uuid4()), time=30, action="learning.study", type=op)
            if op != "list":
                request.update(plan="p", node="n", version=1)
            if op == "answer":
                request.update(question="q", choice=0)
            for grants, allowed in [([], ["p"])] + (
                [(["learning.study"], [])] if op != "list" else []
            ):
                with self.assertRaises(PermissionError):
                    apply_request(
                        svc, "d", request, 30, grants=grants, shared_plans=allowed
                    )
            result = apply_request(
                svc, "d", request, 30, grants=["learning.study"], shared_plans=["p"]
            )
            self.assertEqual(set(result["learning"]), {"day", "plans"})
            self.assertNotIn("private-id", json.dumps(result))
            self.assertNotIn("secret-title", json.dumps(result))
        self.assertEqual(svc.mobile_learning_action.call_count, 2)
        svc.action.assert_not_called()

    def test_only_explicit_plans_visible_across_origins(self):
        from desk_companion.collaboration.store import transaction
        from tests.test_execution_flow import ExecutionFlowTests

        flow = ExecutionFlowTests()
        flow.setUp()
        self.addCleanup(flow.tearDown)
        with transaction(flow.service.path) as (state, _):
            state["conversations"].append(
                dict(id="other-origin", title="Private origin")
            )

        def create(origin):
            result = flow.service.learning_action(
                dict(
                    type="create",
                    template="ai-infra",
                    operation_id=str(uuid4()),
                    conversation=origin,
                )
            )
            return next(p for p in result["plans"] if p["conversation"] == origin)

        first, other = create("dm-tebb"), create("other-origin")

        def call(op, allowed):
            req = dict(id=str(uuid4()), time=1, action="learning.study", **op)
            return apply_request(
                flow.service,
                "phone",
                req,
                1,
                grants=["learning.study"],
                shared_plans=allowed,
            )

        shown = call({"type": "list"}, [first["id"]])["learning"]
        self.assertEqual([p["id"] for p in shown["plans"]], [first["id"]])
        self.assertNotIn(other["id"], json.dumps(shown))
        self.assertEqual(call({"type": "list"}, [])["learning"]["plans"], [])
        for p in (first, other):
            with self.assertRaises(PermissionError):
                call(dict(type="defer", plan=p["id"], version=1, node="cpu"), [])

    def test_change_one_plan_on_named_device_and_clear_old_ack(self):
        import tempfile
        import time
        from pathlib import Path
        from desk_companion.local_api.mobile_pairing import MobilePairing

        svc = Mock()
        svc.learning_workspace.return_value = {
            "plans": [{"id": "one", "title": "Only this plan"}]
        }
        with tempfile.TemporaryDirectory() as root:
            pair = MobilePairing(
                Path(root),
                "qa",
                lambda: True,
                lambda: svc,
                lambda: (bytes(32), time.time() + 600),
            )
            pair.record.write_text(
                json.dumps(
                    dict(
                        id="phone",
                        name="Phone",
                        account="qa",
                        relay_key="fixture",
                        write_grants=["learning.study"],
                        relay_ack={"learning": "obsolete"},
                    )
                )
            )
            with self.assertRaises(ValueError):
                pair.desktop("allow_learning_plan", "another-phone", plan_id="one")
            view = pair.desktop("allow_learning_plan", "phone", plan_id="one")
            self.assertEqual(view["shared_learning_plans"], ["one"])
            self.assertNotIn("relay_ack", json.loads(pair.record.read_text()))
            self.assertEqual(
                pair.desktop("revoke_learning_plan", "phone", plan_id="one")[
                    "shared_learning_plans"
                ],
                [],
            )
